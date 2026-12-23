"""Determine eligibility from the vacancy's own salary and experience fields.

A review decision never authorizes an application. Undisclosed pay and
bands reaching the minimum qualify. A clear shortfall disqualifies a job.
External matches always require manual action. Scores rank results only.
"""

import re
from decimal import Decimal

from .locations import is_india_remote, location_rank
from .models import Decision, Job


def _clean(value: str) -> str:
    return " ".join(re.sub("[‐‑‒–—−]", "-", value or "").casefold().split())


# Separate salary evidence from job eligibility. The report still indicates
# when a salary is undisclosed or the lower end of a range misses the target.
_NUM = r"(?:\d{1,3}(?:,\d{2})+,\d{3}|\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_MONEY = rf"(?:₹|inr|rs\.?)?\s*({_NUM})\s*(lpa|lacs?|lakhs?|l|k)?"
_YEARLY = r"p\.?\s*a\.?|per annum|per year|annually|yearly|/year|/yr"
_MONTHLY = r"p\.?\s*m\.?|per month|monthly|/month|/mo"
_QUALIFIER = r"up to|upto|max(?:imum)?|at least|min(?:imum)?|from|below|less than|under|<"
_PAY = re.compile(
    rf"(?:(?:ctc|salary|annual ctc)\s*[:\-]?\s*)?"
    rf"({_QUALIFIER})?\s*"
    rf"{_MONEY}\s*(?:(?:-|to)\s*{_MONEY})?\s*(\+|onwards)?\s*"
    rf"({_YEARLY}|{_MONTHLY})?"
)
_DESCRIPTION_PAY = re.compile(
    r"(?<!current )(?<!previous )(?<!expected )(?<!last )(?<!average )"
    r"(?:\b(?:budget|ctc|salary|package|compensation|pay)\s*[:=-]?\s*(?:is\s+)?"
    r"(?:(?:capped at|range|between|of)\s*[:=-]?\s*)?|"
    r"\b(?=(?:up to|upto|max(?:imum)?|below|less than|under)\s*(?:₹|inr|rs\.?|\d)))"
    rf"(?P<amount>(?:(?:{_QUALIFIER})\s*)?{_MONEY}\s*(?:(?:-|to|and)\s*{_MONEY})?"
    rf"\s*(?:{_YEARLY}|{_MONTHLY})?\s*(?:\+|onwards)?)(?=\W|$)"
)


def _salary(text: str, minimum: Decimal) -> tuple[Decision | None, Decimal]:
    """Return a pay flag and amount in LPA. An apply flag preserves a nonblocking caveat."""
    if not re.search(r"\d", text) or re.search(r"\b(?:estimated|ambitionbox)\b", text):
        return Decision("apply", "Annual pay is undisclosed."), Decimal(0)
    text = re.sub(r"(?<=\d)\s*\+\s*lpa$", " lpa+", text)
    text = re.sub(r"\s*\(negotiable\)$", "", text)
    match = _PAY.fullmatch(text)
    unclear = Decision("review", "Check the advertised salary format or currency.")
    if not match:
        return unclear, Decimal(0)
    qualifier, low, unit, high, high_unit, plus, period = match.groups()
    monthly = bool(period and re.fullmatch(_MONTHLY, period))
    if monthly and ("lpa" in (unit, high_unit) or text.startswith("annual ctc")):
        return unclear, Decimal(0)
    if not (period or unit or high_unit or text.startswith("annual ctc")):
        return unclear, Decimal(0)
    if (qualifier and (high or plus)) or (high and plus):
        return unclear, Decimal(0)
    def amount(value, suffix):
        scale = Decimal(100 if suffix == "k" else 1 if suffix else 100000)
        return Decimal(value.replace(",", "")) * (12 if monthly else 1) / scale
    floor = amount(low, unit or high_unit)
    ceiling = amount(high or low, high_unit or unit)
    if not Decimal(0) < floor <= ceiling < 1000:
        return unclear, Decimal(0)
    exclusive_ceiling = qualifier in ("below", "less than", "under", "<")
    if exclusive_ceiling or qualifier in ("up to", "upto", "max", "maximum"):
        if ceiling < minimum or (exclusive_ceiling and ceiling == minimum):
            return Decision("skip", "Salary ceiling is below the minimum."), floor
        return Decision("apply", "Only a salary ceiling is shown."), floor
    if floor < minimum:
        if ceiling >= minimum or plus or qualifier:
            return Decision("apply", "Salary starts below the preferred minimum."), floor
        return Decision("skip", "Advertised pay is below the minimum."), floor
    return None, floor


_YEARS = r"(?:years?|yrs?|yoe)\.?"
_MINIMUM = r"(?:min(?:imum)?\.?(?: of)?|at least|more than|over)(?: (?:experience|exp))?"
_PLUS = r"(?:\+|(?:or|and) (?:more|above|higher|greater|up)\b)"
_LABEL = r"(?:experience|exp\.?|yoe)\s*:(?:\s*exactly)?"
_LABELLED_MINIMUM = re.compile(rf"\b{_LABEL}\s*(\d{{1,2}}(?:\.\d+)?)\s*\+(?!\d)")
_BAND = re.compile(
    rf"(?:{_LABEL}\s*)?(?:(?:{_MINIMUM}|exactly)\s*:?\s*)?(\d{{1,2}}(?:\.\d+)?)"
    rf"\s*{_PLUS}?\s*(?:{_YEARS}\s*)?(?:(?:-|to)\s*(\d{{1,2}}(?:\.\d+)?)\s*(?:{_YEARS})?)?"
    rf"(?:\s*{_PLUS})?(?:\s+(?:of )?(?:experience|exp\.?))?"
)
_REQUIREMENT = re.compile(
    rf"(?<![\d.])(?:({_MINIMUM}|exactly|must have|requires?|required|{_LABEL}|"
    rf"up to|at most|max(?:imum)?(?: of)?|no more than|less than|under|below)"
    rf"\s*:?\s*)?(\d{{1,2}}(?:\.\d+)?)\s*(?:({_PLUS})|(?:{_YEARS}\s*)?(?:-|to)\s*(\d{{1,2}}(?:\.\d+)?))?\s*{_YEARS}\b"
    rf"(?:\s+(?:(?:of|in|with)\s+)?(?:(?:relevant|professional|total|hands[ -]on|practical|core)\s+){{0,3}}"
    rf"(experience|exp|required|mandatory|minimum|java|spring|react|oracle|flexcube|development)\b)?"
)
_COMPANY_AGE = re.compile(
    r"\b(?:we (?:have|bring)|our (?:company|team) has|company with) (?:over |more than )?$"
)
_NON_EXPERIENCE_PREFIX = re.compile(
    r"\b(?:age(?:d| limit| group)?|notice period|contract duration)\s*[:=-]?\s*$"
)
_AFTER_YEARS = re.compile(rf"\s*(?:{_PLUS}|minimum\b|mandatory\b|at least\b)")
_SKILL_YEARS = re.compile(
    r"\s+(?:of|in|with|using|on)\s+(?:core )?(?:java(?:script)?|spring|react|oracle|flexcube|"
    r"sql|python|aws|angular|kafka|microservices|node|hibernate|docker|kubernetes)\b"
)


def _allowed_exact(lo: str, hi: str | None, filters: dict) -> bool:
    """A single number or equal endpoints. Never round the candidate's experience."""
    return float(lo) in filters.get("allow_exact_years", []) and (not hi or float(hi) == float(lo))


def _includes_experience(lo: float, hi: float, filters: dict, *,
                         strict_min: bool = False, strict_max: bool = False) -> bool:
    """Extra search years affect advertised bands only, never screening answers."""
    points = (float(filters["experience_years"]), *filters.get("range_years", ()))
    return any((lo < y if strict_min else lo <= y) and
               (y < hi if strict_max else y <= hi) for y in points)


def experience_excluded(field: str, filters: dict) -> bool:
    """Skip only an unequivocal numeric mismatch. Leave ambiguous bands for review."""
    match = _BAND.fullmatch(_clean(field))
    if not match:
        return False
    mismatch = _band_check(match, filters)
    return bool(mismatch and mismatch.action == "skip")


def _band_check(match: re.Match, filters: dict) -> Decision | None:
    lo, hi = match.groups()
    years = float(filters["experience_years"])
    lower, upper = float(filters["target_min_years"]), float(filters["target_max_years"])
    minimum, maximum = float(lo), float(hi) if hi else float("inf")
    if ("allow_exact_years" in filters and (not hi or minimum == maximum)
            and not re.search(rf"{_MINIMUM}|{_PLUS}", match[0])):
        if minimum == years or _allowed_exact(lo, hi, filters):
            return None
        return Decision("skip", "Experience range excludes the candidate or target band.")
    if minimum > maximum:
        return Decision("review", "Reversed experience range.")
    strict = bool(filters.get("range_years") and re.search(r"\b(?:more than|over)\b", match[0]))
    if not _includes_experience(minimum, maximum, filters, strict_min=strict):
        return Decision("skip", "Experience range excludes the candidate or target band.")
    if filters.get("allow_wider_experience") is True:
        return None
    if minimum < lower:
        return Decision("review", "Experience range starts below the target band.")
    if hi and maximum > upper:
        return Decision("review", "Experience range extends beyond the target maximum.")
    return None


def _experience(field: str, details: str, filters: dict) -> tuple[Decision | None, int]:
    match = _BAND.fullmatch(field)
    if match:
        mismatch = _band_check(match, filters)
        if mismatch:
            return mismatch, 0
    explicit_overall = False
    # A broad card can still hide a stricter requirement in the full description.
    extra = bool(filters.get("range_years"))
    wider = filters.get("allow_wider_experience") is True
    conflict = Decision("review", "Experience requirement conflicts with the listing summary.")
    if extra:
        # Short headings like "Exp: 5+" still matter. "Java 8+" is a version.
        for heading in _LABELLED_MINIMUM.finditer(details):
            if not _includes_experience(float(heading[1]), float("inf"), filters):
                return conflict, 0
    for item in _REQUIREMENT.finditer(details):
        prefix, count, plus, limit, suffix = item.groups()
        before = details[max(0, item.start() - 48):item.start()]
        following = details[item.end():]
        if _COMPANY_AGE.search(before):
            continue
        if extra and (_NON_EXPERIENCE_PREFIX.search(before) or
                      re.match(r"\s+(?:of age|old\b|of notice\b)", following)):
            continue
        if not limit and prefix in {"up to", "at most", "max", "maximum", "maximum of", "max of",
                                     "no more than", "under", "below", "less than"}:
            if not _includes_experience(0, float(count), filters,
                                        strict_max=prefix in {"under", "below", "less than"}):
                return conflict, 0
            continue
        open_minimum = plus or _AFTER_YEARS.match(following)
        labelled = prefix and re.fullmatch(_LABEL, prefix)
        overall = labelled or item[0].endswith("yoe") or suffix in ("experience", "exp")
        skill = _SKILL_YEARS.match(following)
        if (_allowed_exact(count, limit, filters) and not open_minimum
                and (not prefix or labelled or prefix in {"exactly", "require", "requires", "required"})
                and suffix in (None, "experience", "exp", "required") and not skill):
            if overall:
                explicit_overall = True
            continue
        if prefix or overall or open_minimum or limit or suffix or skill:
            strict = bool(extra and prefix and re.match(r"(?:more than|over)\b", prefix))
            if not _includes_experience(float(count), float(limit) if limit else float("inf"),
                                        filters, strict_min=strict):
                return conflict, 0
            if extra and overall and not skill and (limit or open_minimum):
                explicit_overall = True
        if limit and float(limit) > filters["target_max_years"] and not wider:
            return Decision("review", "Listing gives a wider experience range than requested."), 0
    if not match:
        if not field and explicit_overall:
            return None, 0
        return Decision("review", "Experience requirement is unclear."), 0
    lo, hi = match.groups()
    if hi and float(lo) >= filters["target_min_years"] and float(hi) <= filters["target_max_years"]:
        return None, 10 if float(hi) <= filters.get("preferred_max_years", 4) else 5
    return None, 0


_INDIA = re.compile(
    r"\b(?:india|bharat|bengaluru|bangalore|hyderabad|secunderabad|pune|noida|delhi|ncr|"
    r"gurgaon|gurugram|dehradun|mumbai|bombay|chennai|kolkata|ahmedabad|cochin|kochi|"
    r"trivandrum|thiruvananthapuram|coimbatore|mysore|mysuru|indore|chandigarh|vadodara|"
    r"surat|jaipur|lucknow|kanpur|nagpur|patna|varanasi|bhopal|faridabad|ghaziabad|"
    r"gandhinagar|rajkot|goa|thane|nashik|mohali|visakhapatnam|vizag|vijayawada|"
    r"bhubaneswar|mangalore|mangaluru|madurai|nagercoil|ranchi|raipur|guwahati|udaipur|jodhpur|"
    r"kerala|karnataka|maharashtra|telangana|tamil nadu|andhra pradesh|west bengal|"
    r"gujarat|punjab|haryana|uttar pradesh|uttarakhand|rajasthan|madhya pradesh|odisha|"
    r"assam|jharkhand|bihar|chhattisgarh|himachal pradesh|puducherry)\b"
)
_FOREIGN = re.compile(
    r"\b(?:usa?|u\.s(?:\.a)?|united states|uk|united kingdom|london|europe|germany|australia|"
    r"singapore|canada|dubai|uae|united arab emirates|qatar|riyadh|saudi arabia|malaysia|"
    r"japan|ireland|netherlands|pakistan|bangladesh|nepal|sri lanka|philippines)\b"
)
_RESIDENCE = re.compile(
    rf"(?:{_FOREIGN.pattern}[ -]+(?:residents?|citizens?|candidates?) only\b|"
    rf"\bonly {_FOREIGN.pattern}[ -]+(?:residents?|citizens?|candidates?)\b|"
    rf"\bmust (?:be based|reside|live|be located) in (?:the )?{_FOREIGN.pattern})"
)


def _location(text: str, preferred: list[str], *, restricted: bool = False) -> tuple[Decision | None, bool]:
    if re.search(r"\b(?:outside|excluding|except|not in)\s+india\b", text):
        return Decision("skip", "Listing excludes India."), False
    domestic = bool(_INDIA.search(text))
    if _FOREIGN.search(text):
        if domestic:
            return Decision("review", "Mixed India and overseas locations."), False
        return Decision("skip", "Overseas location."), False
    rank = location_rank(text, preferred)
    if restricted:
        if rank is None:
            return Decision("skip", "Location is outside the approved work locations."), False
        # A user can explicitly select an Indian city missing from the built-in list.
        return None, True
    if not domestic and not is_india_remote(text):
        return Decision("review", "Could not verify an India location."), False
    if rank is not None:
        return None, True
    aliases = {"bangalore": "bengaluru", "gurgaon": "gurugram", "secunderabad": "hyderabad",
               "wfh": "remote", "work from home": "remote"}
    for old, new in aliases.items():
        text = text.replace(old, new)
    for name in preferred:
        for token in re.split(r"\s*/\s*", _clean(name)):
            if token and re.search(r"\b" + re.escape(aliases.get(token, token)) + r"\b", text):
                return None, True
    return None, False


# Older cards can join two labels into "Java ScriptType Script". Do not
# interpret the first token as Java, even with no boundary after "Script".
_JAVA = r"\b(?:java(?![ .-]*script)(?:\s*\d+)?|j2ee|j2se)\b"
_SPRING = r"\bspring[\s-]*boot\b"
_REACT = r"\breact(?:[. -]?js)?\b(?![\s-]+native)"
_NODE = r"\bnode[. -]?js\b"
_MERN = r"\bmern\b"
_OTHER_BACKEND = r"\b(?:dotnet|django|php|ruby|golang|python|laravel|rails)\b|\.net\b"
_DEVELOPER = r"\b(?:developers?|engineers?|programmers?|sde|swe)\b"
_DEFAULT_SKILLS = (
    "Java", "Spring Boot", "Microservices", "System Design", "High-Level Design",
    "Low-Level Design", "SQL", "NoSQL", "FLEXCUBE", "Kafka", "AI", "React",
    "Node.js", "Hibernate", "REST", "PL/SQL", "Docker", "AWS", "Kubernetes",
)
_ALIASES = {
    "java": _JAVA, "spring boot": _SPRING, "springboot": _SPRING,
    "microservices": r"\bmicro[\s-]*services?\b",
    "high level design": r"\b(?:hld|high[ -]level design)\b",
    "low level design": r"\b(?:lld|low[ -]level design)\b",
    "nosql": r"\bno[ -]?sql\b",
    "flexcube": r"\b(?:flex[ -]?cube|fcubs)\b",
    "ai": r"\b(?:ai|genai|artificial intelligence|generative ai)\b",
    "react": _REACT, "react.js": _REACT, "reactjs": _REACT,
    "node.js": _NODE, "nodejs": _NODE, "pl/sql": r"\bpl\s*/?\s*sql\b",
    "rest": r"\brest(?:ful)?\b", "rest apis": r"\brest(?:ful)?[ -]+apis?\b",
}


def _skill_score(details: str, filters: dict) -> int:
    """Rank by distinct preferred skills. Skills never override eligibility."""
    patterns = set()
    for skill in filters.get("preferred_skills", _DEFAULT_SKILLS):
        name = _clean(skill).replace("-", " ")
        if name:
            patterns.add(_ALIASES.get(name, r"(?<!\w)" + re.escape(name) + r"(?!\w)"))
    return min(20, sum(bool(re.search(pattern, details)) for pattern in patterns))


def _secondary(text: str, technology: str) -> bool:
    """Detect explicit exceptions to a technology match in tags or prose."""
    label = r"(?:optional|bonus|nice to have|good to have|not required)"
    return bool(re.search(
        rf"\b{label}\s*[:\-]?\s*(?:(?:skills?|knowledge of|experience (?:with|in))[: ]+)?(?:{technology})|"
        rf"\bno (?:prior )?(?:(?:experience|knowledge) (?:in|with|of) )?"
        rf"(?:(?:react|node[. -]?js|java|spring[ -]?boot) (?:or|and) )?(?:{technology})|"
        rf"(?:{technology})\s+(?:(?:experience|skills?|knowledge) )?(?:(?:is|are) )?{label}\b",
        text,
    ))


# The title and the requirements are different sources of evidence. In particular,
# "JavaScript" is not Java and an employer's name is not a qualification.
_JAVA_STACK = re.compile(rf"(?:{_JAVA}|\b(?:hibernate|spring(?:[ -]*boot(?:[ -]*\d+)?|mvc)?)\b)")
_BACKEND_TERMS = re.compile(
    r"\b(?:micro[ -]?services?|kafka|apis?|rest(?:ful)?[ -]*apis?|restful|rest(?=[ -]+(?:services?|endpoints?)))\b"
)
_STACK_ITEM = rf"(?:{_JAVA_STACK.pattern}|{_BACKEND_TERMS.pattern})"
_STACK_LIST = rf"{_STACK_ITEM}(?:(?:, ?(?:and |or )?| and | or |/){_STACK_ITEM})*"
_NEGATED_STACK = re.compile(
    rf"\b(?:no|not|without|excluding|non)[ -]+(?:prior )?(?:(?:experience|knowledge) (?:in|of|with) )?{_STACK_LIST}"
    rf"|{_STACK_LIST} (?:experience |skills? )?(?:(?:is|are) )?not (?:used|required|needed|accepted)\b"
)
_FULL_STACK = re.compile(r"\bfull[ -]*stack\b")
_TECH_CONSULTANT = re.compile(r"\b(?:technical|tech|techno[ -]?functional)\s+consultants?\b")
_SPECIALIST = re.compile(r"\b(?:salesforce|sap|servicenow|workday|fusion|ebs|hcm|dynamics)\b")
_SOFTWARE_TITLE = re.compile(
    r"\b(?:sde|swe)(?:\s*[- ]?\d+)?\b|"
    r"\bsoftware\b.{0,50}\b(?:developers?|engineers?|development|programmers?|devs?)\b|"
    r"\b(?:back[ -]?end|server[ -]?side|api|micro[ -]?services?)\b.{0,45}"
    r"\b(?:engineers?|developers?|development|programmers?|devs?)\b|"
    r"\b(?:developers?|engineers?|programmers?)\b.{0,45}\b(?:back[ -]?end|software)\b"
)


def _expanded_title_exclusion(title: str) -> Decision | None:
    if re.search(r"\b(?:automation test(?:er|ing)?|quality assurance|technical training|instructor|"
                 r"selenium automation|testng|sdet|automation qa)\b", title):
        return Decision("skip", "Job title is outside the target roles.")
    if re.search(r"\b(?:front[ -]?end|data engineer|devops (?:engineer|specialist|consultant)|"
                 r"site reliability)\b", title) and not _FULL_STACK.search(title):
        return Decision("skip", "Job title is outside the target roles.")
    consulting = _TECH_CONSULTANT.search(title)
    if consulting and _SPECIALIST.search(title):
        return Decision("review", "Consulting role names another specialist platform.")
    return None


def _expanded_role(title: str, requirements: str) -> Decision | None:
    consulting = _TECH_CONSULTANT.search(title)
    if _JAVA_STACK.search(_NEGATED_STACK.sub(" ", title)):
        return None
    # Keep alternatives such as "Java or Python". Remove an entire negated list
    # so "no Java or Spring" does not turn into a positive Spring match.
    positive = _NEGATED_STACK.sub(" ", requirements)
    java = _JAVA_STACK.search(positive)
    if java and re.search(rf"{_JAVA_STACK.pattern} (?:is )?not (?:used|accepted)\b", requirements):
        return Decision("review", "The listed skills conflict with the job description.")
    if _FULL_STACK.search(title) or (re.search(_MERN, title) and re.search(_DEVELOPER, title)):
        if java:
            return None
        details = title + " " + requirements
        if re.search(_OTHER_BACKEND, title):
            return Decision("review", "Full-stack title specifies another backend stack.")
        front = [p for p in (_REACT, _NODE, _MERN) if re.search(p, details)]
        if front and all(_secondary(details, p) for p in front):
            return Decision("review", "Full-stack technologies appear optional or negated.")
        if front:
            return None
        return Decision("skip", "Full-stack role lacks Java, Spring, React, Node.js or MERN evidence.")
    if consulting or _SOFTWARE_TITLE.search(title):
        if java or _BACKEND_TERMS.search(positive):
            return None
        if consulting and re.search(r"\b(?:flex[ -]*cube|fcubs|pl\s*/?\s*sql|oracle sql)\b",
                                    title + " " + requirements):
            return None
        return Decision("skip", "No qualifying Java or backend technology in the job requirements.")
    if java and not _SPECIALIST.search(title) and re.search(r"\b(?:developers?|programmers?|application engineers?)\b", title):
        return None
    return Decision("skip", "No matching role and technology combination.")


def _role(title: str, skills: str, details: str, *, expanded_requirements: str | None = None,
          java_filters: dict | None = None) -> Decision | None:
    if not title:
        return Decision("review", "Missing job title.")
    if re.search(r"\b(?:intern|internship|trainee|fresher|trainer|qa|sdet|test(?:ing)?|"
                 r"sales|recruiter|manager|architect|support|android|ios|flutter|tester|"
                 r"security engineer|machine learning|business development|designer|faculty)\b", title):
        return Decision("skip", "Job title is outside the target roles.")
    if expanded_requirements is not None:
        exclusion = _expanded_title_exclusion(title)
        if exclusion:
            return exclusion
        if java_filters is not None:
            from .java_policy import strict_java_role
            return strict_java_role(title, expanded_requirements, java_filters, tags=skills)
        return _expanded_role(title, expanded_requirements)
    has_java = re.search(_JAVA, details)
    has_spring = re.search(_SPRING, details)
    java_consultant = (re.search(r"\bconsultant\b", title) and re.search(_JAVA, title)
                       and re.search(_SPRING, title) and not re.search(r"\bfull[\s-]*stack\b", title))
    if re.search(r"\btechnical\s+consultant\b", title) or java_consultant:
        if has_java or has_spring or re.search(r"\b(?:flex[\s-]*cube|fcubs|pl\s*/?\s*sql|oracle sql)\b", details):
            if java_consultant and (re.search(_OTHER_BACKEND, title) or _secondary(details, _JAVA)
                                    or _secondary(details, _SPRING)):
                return Decision("review", "Consulting role has conflicting primary skills.")
            if re.search(r"\b(?:salesforce|sap|servicenow|workday|fusion|ebs|hcm|dynamics)\b", title):
                return Decision("review", "Consulting role names another specialist platform.")
            return None
        return Decision("skip", "Technical consulting role lacks relevant stack evidence.")
    if re.search(r"\bfull[\s-]*stack\b", title) or (re.search(_MERN, title) and re.search(_DEVELOPER, title)):
        if re.search(_OTHER_BACKEND, title):
            return Decision("review", "Full-stack title specifies another backend stack.")
        technologies = [pattern for pattern in (_REACT, _NODE, _MERN) if re.search(pattern, details)]
        if technologies and all(_secondary(details, pattern) for pattern in technologies):
            return Decision("review", "Full-stack technologies appear optional or negated.")
        if technologies:
            return None
        return Decision("skip", "Full-stack role lacks React, Node.js or MERN evidence.")
    dev_title = re.search(_DEVELOPER, title)
    generic = re.search(r"\b(?:software|sde|swe)\b", title)
    backend = re.search(r"\bback[\s-]*end\b", title)
    java_title = re.search(_JAVA, title) or re.search(_SPRING, title)
    if dev_title and (generic or backend or java_title):
        if (re.search(r"\b(?:front[\s-]*end|data engineer|devops|javascript|angular|android)\b", title)
                or re.search(_OTHER_BACKEND, title) or re.search(_NODE, title)):
            return Decision("skip", "Title indicates a different primary stack.")
        if _secondary(details, _JAVA) or _secondary(details, _SPRING):
            return Decision("review", "Java or Spring Boot appears optional or negated.")
        if generic:
            if not (has_java and has_spring):
                return Decision("skip", "Software role requires both Java and Spring Boot as core skills.")
            primary = title + " " + skills
            if not (re.search(_JAVA, primary) and re.search(_SPRING, primary)):
                # A pair appearing alongside unrelated language options does not
                # establish the role's primary stack.
                if (re.search(_OTHER_BACKEND, details) or re.search(_NODE, details)
                        or re.search(r"\b(?:optional|nice to have|good to have|bonus)\b", details)):
                    return Decision("review", "Could not verify Java and Spring Boot as primary skills.")
            return None
        if java_title or (backend and (has_java or has_spring)):
            return None
    return Decision("skip", "No matching role and technology combination.")


_NOTICE = re.compile(
    r"\b(?:(?:notice period|np)\s*(?=[:=-]|\d|immediate|within|of\b|is\b|up ?to|"
    r"maximum|max\b|must\b|should\b|less than|under\b|<)|"
    r"(?:(?:must|can|able to|should) )?join(?:ing)? (?:in|within)\b|"
    r"(?:joining (?:time|period|timeline))\s*(?=[:=-]|\d))"
)
_DEADLINE = re.compile(
    r"\s*[:=-]?\s*(?:(?:is|of|must be|should be|maximum|max\.?|up ?to|within|<=)\s*[:=-]?\s*)*"
    r"(?:(?:immediate(?: joiners?)?|\d{1,3}(?:\s*days?)?)\s*(?:-|to|or|/)\s*(?:within )?)?"
    r"(?P<end>\d{1,3})\s*(?P<unit>days?|weeks?)\b(?!\s*(?:or less than|or fewer than))"
)


def _notice_review(details: str, filters: dict) -> bool:
    """Only accept an explicit window that accommodates the official notice period."""
    days = filters.get("official_notice_days")
    if days is None:
        return bool(re.search(
            r"\b(?:immediate joiners? only|only immediate joiners?|"
            r"must (?:be able to )?join (?:immediately|(?:in|within) \d+ (?:days?|weeks?))|"
            r"notice period\s*[:\-]\s*(?:immediate|\d+))\b", details))
    if re.search(r"\b(?:currently serving (?:a |their )?notice|serving (?:notice period|np) only|"
                 r"(?:must be|only(?: candidates)?) serving (?:a |their )?(?:notice|np)|"
                 r"immediate joiners? only|only immediate joiners?|join immediately)\b", details):
        return True
    # A negotiable notice period is not a promise to start sooner.
    for item in _NOTICE.finditer(details):
        deadline = _DEADLINE.match(details, item.end())
        if not deadline:
            return True
        unit = 7 if deadline["unit"].startswith("week") else 1
        if int(deadline["end"]) * unit < days:
            return True
    for item in re.finditer(r"((?:\bless than|\bunder|<)\s*)?\b(\d{1,3})[ -]*(days?|weeks?)[ -]+notice\b", details):
        maximum = int(item[2]) * (7 if item[3].startswith("week") else 1)
        if maximum < days or (item[1] and maximum == days):
            return True
    for item in re.finditer(r"\bimmediate (?:joiners?|joining)\b", details):
        alternative = re.match(r"\s*(?:to|or|-|/)\s*(?:within )?(\d{1,3})\s*days?\b", details[item.end():])
        if not alternative or int(alternative[1]) < days:
            return True
    return False


def _listed_salary(text: str, minimum: Decimal, filters: dict) -> tuple[Decision | None, Decimal]:
    """Interpret short bare ranges only in the configured Naukri salary field."""
    if (filters.get("bare_salary_ranges_lpa") is True and
            re.fullmatch(r"\d{1,2}(?:\.\d+)?\s*(?:-|to)\s*\d{1,2}(?:\.\d+)?", text)):
        text += " lpa"
    return _salary(text, minimum)


def _term_pattern(term):
    name = _clean(term)
    suffix = r"(?![ .-]*script)" if name == "java" else ""
    return r"(?<!\w)" + re.escape(name) + suffix + r"(?!\w)"


def _contains_any(text, terms):
    return any(re.search(_term_pattern(term), text) for term in terms)


def _custom_skills_match(text, filters):
    matches = (re.search(_term_pattern(term), text) for term in filters["custom_skills"])
    return all(matches) if filters.get("custom_skill_match") == "all" else any(matches)


def role_evidence(job: Job, filters: dict) -> tuple[str, str]:
    """Use the same job title and requirements for eligibility and priority."""
    title = _clean((job.title or "").replace("_", " "))
    # Ignore an exact employer suffix such as "- Example Software - Hyderabad"
    # when classifying a Java Developer. Keep actual Software Developer titles.
    company = _clean(job.company)
    role_title = title
    if (("software" in company.split() or filters.get("broad_role_matching") or filters.get("require_java"))
            and len(company.split()) > 1):
        role_title = re.sub(r"(?:\s+at\s+|\s+for\s+|\s*[-|@]\s*)" + re.escape(company)
                            + r"(?=$|\s*[-|,()])", " ", title)
    custom = filters.get("custom_titles")
    strict = filters.get("require_java") and not custom
    mode = filters.get("skill_evidence", "requirements" if strict else "full_listing")
    if not (strict or custom):
        mode = "full_listing"  # Preserve the broad built-in role policy.
    text = job.description or ""
    if mode != "requirements" and job.skills:
        text = job.skills + "\n" + text
    if strict:
        return role_title, text  # Preserve lines for Java section and preference parsing.
    requirements = _clean(text.replace("_", " ").replace("\n", " . "))
    if custom and filters.get("custom_skills") and mode != "full_listing":
        from .technology import sections
        terms = "|".join(_term_pattern(term) for term in filters["custom_skills"])
        core, preferred = sections(requirements, rf"(?:{terms})")
        requirements = core + " . " + preferred
    return role_title, requirements


def _evaluate(job: Job, filters: dict, *, external: bool) -> Decision:
    title = _clean((job.title or "").replace("_", " "))
    details = _clean(" ".join((title, job.skills or "", job.description or "")))
    role_title, requirements = role_evidence(job, filters)
    strict = filters.get("require_java") is True and not filters.get("custom_titles")
    expanded = strict or filters.get("broad_role_matching") is True
    if _contains_any(role_title, filters.get("exclude_titles", [])):
        role = Decision("skip", "Job title is outside the target roles.")
    elif filters.get("custom_titles"):
        role = None
        if not _contains_any(role_title, filters["custom_titles"]):
            role = Decision("skip", "Job title is outside the target roles.")
        elif filters.get("custom_skills") and not _custom_skills_match(role_title + " " + requirements, filters):
            role = Decision("skip", "The listing did not meet the configured custom skill requirements.")
    else:
        role = _role(role_title, _clean(job.skills), details,
                     expanded_requirements=requirements if expanded else None,
                     java_filters=filters if strict else None)
    location, preferred = _location(_clean(job.location), filters.get("preferred_locations", []),
                                    restricted=filters.get("restrict_locations") is True)
    experience, experience_points = _experience(_clean(job.experience), details, filters)
    minimum = Decimal(str(filters["minimum_lpa"]))
    salary, floor = _listed_salary(_clean(job.salary), minimum, filters)
    if not location and _RESIDENCE.search(details):
        location = Decision("review", "The description restricts where applicants can live.")
    # An actual budget in the job description can rule out a role even when
    # Naukri's pay field is empty. Do not treat a spanning range as a conflict.
    for mention in _DESCRIPTION_PAY.finditer(details):
        note, _ = _salary(mention["amount"].strip().replace(" and ", "-"), minimum)
        if note and note.action == "skip":
            if external or not floor or (salary and salary.action == "skip"):
                return note
            salary = Decision("review", "The stated budget and advertised salary conflict.")
            break
    for check in (location, experience, salary, role):
        if check and check.action == "skip":
            return check
    for check in (role, location, experience):
        if check:
            return Decision("skip", check.reason) if external else check
    target = Decimal(str(filters["preferred_lpa"]))
    high = Decimal(str(filters.get("preferred_max_lpa", 21)))
    salary_points = (5 if floor else 0) if salary else (20 if target <= floor <= high else 15 if floor > high else 10)
    score = 40 + 10 * preferred + experience_points + salary_points + _skill_score(details, filters)
    if expanded and not filters.get("custom_titles"):
        if _JAVA_STACK.search(role_title):
            score += 4
        if _FULL_STACK.search(role_title) and any(re.search(p, details) for p in (_REACT, _NODE, _MERN)):
            score += 5
    issues = [salary.reason] if salary and (external or salary.action == "review") else []
    if (_notice_review(details, filters)
            or (filters.get("official_notice_days", 0) and re.search(r"\b(?:immd|immed|imdt)\b", title))):
        issues.append("Joining availability needs confirmation.")
    if external:
        issues.append("Employer website requires manual application.")
    if issues:
        return Decision("review", " ".join(issues), score)
    if salary:
        return Decision("apply", "Role, location and experience match. " + salary.reason, score)
    return Decision("apply", "Role, location, experience and advertised salary match.", score)


def evaluate(job: Job, filters: dict) -> Decision:
    """Return apply only when all mandatory checks pass, even for high scores."""
    return _evaluate(job, filters, external=False)


def evaluate_external(job: Job, filters: dict) -> Decision:
    """Keep only relevant employer-site listings as review. Never return apply.

    Role, location and experience must all qualify. Clear subminimum pay is
    excluded. Unknown, ceiling-only or crossing pay is flagged for verification.
    """
    return _evaluate(job, filters, external=True)
