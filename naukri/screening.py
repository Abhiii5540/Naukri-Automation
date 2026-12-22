"""Answer a single known screening question from explicitly confirmed facts.

No search keywords, résumé guesses or model-generated answers. An unknown field,
combined question or ambiguous choice always leaves the application for review.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import re

from .locations import location_label, location_rank, state_label, valid_location


def _clean(text: str) -> str:
    text = re.sub("[‐‑‒–—−]", "-", text.casefold())
    return " ".join(text.split()).strip(" *?.:")


def _number(value, maximum: int) -> Decimal | None:
    if type(value) not in (int, float):
        return None
    number = Decimal(str(value))
    return number if number.is_finite() and 0 <= number <= maximum else None


def _skill(text: str) -> str:
    # Treat spelling variants as aliases, but keep JavaScript distinct from Java.
    name = _clean(text)
    if len(name) > 2 and name.startswith('"') and name.endswith('"') and name.count('"') == 2:
        name = name[1:-1].strip()
    for pattern, canonical in (
        (r"spring[ -]?boot", "spring boot"),
        (r"(?:apache )?kafka", "kafka"),
        (r"aws|amazon web services(?: \(aws\))?", "aws"),
        (r"azure dev[ -]?ops", "azure devops"),
        (r"rhel|red hat enterprise linux(?: \(rhel\))?", "rhel"),
        (r"jsp(?:\s*/\s*| (?:and |& )?)servlets?", "jsp servlets"),
        (r"core java|java coding|java development|java programming|java developer", "java"),
        (r"full[ -]?stack(?: development)?", "full stack development"),
        (r"node[ .-]?js(?: developer)?", "node.js"),
        (r"react(?:[ .-]?js)?", "react"),
        (r"micro[ -]?services?", "microservices"),
        (r"java[ -]?script|js", "javascript"),
        (r"c#|c[ -]?sharp", "c#"),
        (r"ai solutions?", "ai solutions"),
        (r"back[ -]?end development", "backend development"),
        (r"hibernate\s*/\s*jpa", "hibernate / jpa"),
        (r"(?:oracle )?flex[ -]?cube", "oracle flexcube"),
        (r"sdlc|software development life cycle", "software development life cycle"),
        (r"(?:oracle )?obma", "oracle obma"),
        (r"apis?|api development", "api development"),
        (r"html", "html"),
        (r"(?:software )?coding", "coding"),
        (r"spring[ -]?mvc", "spring mvc"),
        (r"unit[ -]?testing", "unit testing"),
        (r"design patterns?", "design patterns"),
        (r"data structures? (?:and|&) algorithms?|dsa", "data structures and algorithms"),
        (r"spring[ -]?boot *3 (?:with )?java|java (?:with |and |& )?spring[ -]?boot *3", "spring boot 3 java"),
        (r"spring[ -]?boot (?:&|and|with) rest(?: apis?)?", "spring boot and rest"),
        (r"node[ .-]?js (?:and|&|with) express(?:[ .-]?js)?", "node.js and express.js"),
        (r"docker (?:and|&|with) (?:kubern(?:e|a)tes|k8s)", "docker and kubernetes"),
        (r"full[ -]?stack(?: development)?\s*\(react(?:[ .-]?js)?\s*/\s*typescript\s*/\s*angular\)",
         "fullstack (react js/typescript/angular)"),
        (r"messaging systems?\s*\(kafka\s*/\s*jms\)", "messaging systems (kafka/jms)"),
    ):
        if re.fullmatch(pattern, name):
            return canonical
    return name


def _years(profile, skill: str | None) -> Decimal | None:
    total = _number(profile.get("total_years"), 80)
    if not skill:
        return total
    skills = profile.get("skill_years")
    if not isinstance(skills, dict):
        return None
    values = [_number(value, 80) for key, value in skills.items()
              if isinstance(key, str) and _skill(key) == _skill(skill)]
    if len(values) != 1 or values[0] is None:
        return None
    return values[0] if total is None or values[0] <= total else None


def _experience(text: str, profile: dict):
    text = re.sub(r"\bexprience\b", "experience", text)
    # "How many years of Docker and Kubernates experience do you have?"
    text = re.sub(r"^(how many years of )hands[- ]on experience ", r"\1experience ", text)
    text = re.sub(r"^(how many years of )experience do you have as (?:an? )?node[ .-]?js developer$",
                  r"\1experience in node.js", text)
    text = re.sub(r"\bexperience (?:do you have )?as (?:a )?full[ -]?stack (?:developer|develpoer)$",
                  "experience in full stack development", text)
    text = re.sub(r"\bexperience (?:do you have )?as (?:an? )?(?:backend |back-end )?java developer$",
                  "experience in java", text)
    text = re.sub(r"^(?:how many|how much|(?:the )?(?:number|no\.?) of) ", "", text)
    text = re.sub(r"\b(?:yrs?|year)\b", "years", text)
    text = re.sub(r"\b(?:mos?|month)\b", "months", text)
    text = re.sub(r"\bexp\b\.?", "experience", text)
    units = set(re.findall(r"\b(years|months)\b", text))
    if len(units) > 1:
        return None
    unit = next(iter(units), "years")
    text = re.sub(r"\s*\(?(?:in )?(years|months)\)?$", "", text)
    text = re.sub(r"^(?:total|overall) ", "", text)
    text = re.sub(r"^(?:years|months) (?:of )?", "", text)
    text = re.sub(r"^(?:total|overall) ", "", text)
    m = re.fullmatch(r"have you (?:worked|been working) (?:with|on|in|using) (.+)", text)
    if m and units:
        skill = m[1]
    else:
        m = re.fullmatch(
            r"(?:(.+?) )?experience(?: (?:do you have|you have|have you got))?"
            r"(?: (?:working )?(?:in|with|on|using) (.+?))?(?: do you have)?", text)
        if not m:
            return None
        prefix, skill = m.groups()
        if prefix in ("work", "working", "professional", "professional work"):
            prefix = None
        elif prefix in ("hands-on", "hands on", "relevant", "practical"):
            if not skill:
                return None
            prefix = None
        if prefix and skill:
            return None
        skill = skill or prefix
    years = _years(profile, skill)
    if years is None:
        return None
    if unit == "months":
        months = years * 12
        return (months, unit) if months == months.to_integral_value() else None
    return years, unit


_OFFICE = (r"(?:(?:are you )?open to work(?:ing)? (?:from (?:the )?)?(?:all )?(?:5|five) days "
           r"(?:(?:a|per) week )?(?:in (?:the )?|from (?:the )?)?office)")
_SHIFT = r"(?:(?:are you |would you be )?open to work(?:ing)?(?: in)? (?:a )?24/7 (?:rotational )?shifts?(?: rotation)?)"
_IMMEDIATE = r"(?:can you join|are you available to join) (?:immediately|immedately)"
_BREAK = r"(?:are you (?:currently )?(?:on|taking) (?:a )?career break|currently on (?:a )?career break)"
_SERVING = (
    r"(?:(?:are you|are u) )?(?:currently )?(?:serving|on|in) "
    r"(?:(?:a|your|the) )?notice period"
)
_NEGOTIABLE = r"(?:is (?:your |the )?)?(?:official )?notice period (?:is )?negotiable"
_OFFER = (
    r"(?:(?:do you (?:currently )?(?:have|hold)|have you got|are you (?:currently )?holding|"
    r"are you having) (?:(?:any|an|a) )?(?:other )?(?:job )?offers?(?: in hand)?|offers? in hand)"
)
_NOTICE = (
    r"(?:(?:how many days is|how long is) (?:your |the )?)?"
    r"(?:(?:official|contractual|current) )?notice period"
    r"(?: (?:in|at|with) (?:your )?(?:current|present) (?:company|organi[sz]ation|employer))?"
    r"(?:\s*\(?(?:in )?(?:(?:number|no\.?) of )?days?\)?)?"
)
_PAY = (
    r" (?:annual )?(?:ctc|salary|compensation|cost to company)"
    r"(?:\s*\(?(?:in )?(lpa|lakhs?|lacs?|inr|rupees|rs\.?)(?: per annum)?\)?)?"
)


# Match the scope of each request. A city preference, an interview in the
# candidate's home city and an interview on a particular day are distinct.
_PROMPT_FLAGS = (
    (r"are you (?:currently )?using ai[ -]assisted development", "ai_assisted_development"),
    (r"are you (?:ready|willing|open) to (?:wfo|work from (?:the )?office) in "
     r"andheri(?:, ?| )mumbai", "andheri_office"),
    (r"are you (?:available|willing) to attend (?:an? )?(?:in[ -]person|face[ -]to[ -]face|f2f) "
     r"interview (?:at|in) hyderabad\s*/\s*chennai(?: location)?", "f2f_hyderabad_chennai"),
)
_GAP_MONTHS = (
    r"(?:how many months (?:of )?(?:career|employment) gap (?:do )?you have|"
    r"(?:total )?(?:career|employment) gap\s*\(?(?:in )?months\)?|"
    r"how many months (?:is|was) your (?:total )?(?:career|employment) gap)"
)
_LLM_PROMPT = (r"which best describes your hands[ -]on experience with llm apis "
               r"\(openai, azure openai, anthropic\) in code")
_CTC_BOTH = (r"current (?:annual )?(?:salary|ctc) (?:and|&) (?:your )?expected "
             r"(?:annual )?(?:salary|ctc)(?:\s*\(?(?:in )?(?:lpa|lakhs?|lacs?)\)?)?")


_IST = timezone(timedelta(hours=5, minutes=30))
_MONTHS = {m: i for i, m in enumerate(
    "january february march april may june july august september october november december".split(),1)}
_MONTHS.update({m[:3]: i for m, i in _MONTHS.items()})
_MONTHS["sept"] = 9
_FACE = r"(?:face[ -]to[ -]face(?: \(f2f\))?|in[ -]person|f2f)"
_INTERVIEW = (rf"(?:{_FACE}(?: (?:interview|round))?|(?:a |an )?(?:(?:virtual|online|technical) )?"
              rf"(?:interview|interview round|round \d+ (?:virtual )?interview))")
_DATE_QUESTION = re.compile(
    rf"(?:(?:are you|will you be) available (?:for |to attend )|can you attend )"
    rf"(?:an? )?{_INTERVIEW} on (.+?)(?: at (?:[01]?\d|2[0-3])(?::[0-5]\d)?(?: ?[ap]m)?(?: ist)?)?"
)


def _interview_date(value: str) -> date | None:
    """Require a full calendar date. An ambiguous numerical date stays manual."""
    try:
        if re.fullmatch(r"\d{4}-\d\d-\d\d", value):
            return date.fromisoformat(value)
        m = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?[ -]+([a-z]+)\.?[,]?[ -]+(\d{4})", value)
        if m and m[2] in _MONTHS:
            return date(int(m[3]), _MONTHS[m[2]], int(m[1]))
        m = re.fullmatch(r"([a-z]+)\.? (\d{1,2})(?:st|nd|rd|th)?,? (\d{4})", value)
        if m and m[1] in _MONTHS:
            return date(int(m[3]), _MONTHS[m[1]], int(m[2]))
        m = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", value)
        if m and int(m[1]) > 12:
            return date(int(m[3]), int(m[2]), int(m[1]))
    except ValueError:
        pass
    return None


def _interview(text: str, profile: dict):
    # The date and venue belong to this exact question. An answer to it cannot
    # commit the applicant to any other date or location.
    dated = _DATE_QUESTION.fullmatch(text)
    if dated:
        proposed = _interview_date(dated[1])
        if (proposed and profile.get("decline_past_interview_dates") is True
                and proposed < datetime.now(_IST).date()):
            return "No", "choice"
        return None
    allowed = profile.get("f2f_only_city")
    if not isinstance(allowed, str) or not re.fullmatch(r"[A-Za-z ]{2,45}", allowed):
        return None
    from .matching import _INDIA
    m = re.fullmatch(
        rf"(?:(?:are you|would you be) (?:willing|available|open|ready) to attend|can you attend|"
        rf"are you (?:available for|comfortable with)) (?:an? )?(?:one round of (?:the )?interview )?{_FACE}"
        rf"(?: interview| round)?(?: at| in) ([a-z ]+?)(?: location)?", text)
    if m and _INDIA.fullmatch(m[1]):
        return ("Yes" if _same_city(m[1], allowed) else "No"), "choice"
    if re.fullmatch(
        rf"(?:(?:are you|would you be) (?:willing|open|ready|available) to attend|can you attend) "
        rf"(?:(?:any )?one round of (?:the )?interview {_FACE}|(?:an? )?{_FACE} (?:interview|round))", text):
        if profile.get("require_interview_venue") is True:
            return None
        return f"I can attend an in-person interview in {allowed} only.", "conditional_interview"
    return None


def _format_number(value: Decimal) -> str:
    return format(value.normalize(), "f")


def _salary_answer(text: str, profile: dict):
    text = re.sub(r"\s*\(short answer\)$", "", text).rstrip(" .?:")
    if re.fullmatch(_CTC_BOTH, text):
        current = _number(profile.get("current_lpa"), 1000)
        expected = _number(profile.get("expected_lpa"), 1000)
        if current and expected:
            return (f"Current CTC {_format_number(current)} LPA, "
                    f"expected CTC {_format_number(expected)} LPA", "text")
        return None
    for prefix, key in (("expected", "expected_lpa"), ("current", "current_lpa")):
        match = re.fullmatch(prefix + _PAY, text)
        if match:
            pay = _number(profile.get(key), 1000)
            if not pay:
                return None
            if match[1] in ("inr", "rupees", "rs", "rs."):
                return pay * 100000, "rupees"
            return pay, "lpa" if match[1] else "pay"
    return None


def _question_text(question: str) -> str:
    text = _clean(question)
    text = re.sub(r"^(?:q(?:uestion)?\s*)?\d{1,2}[.):]\s+", "", text)
    text = re.sub(r"\s*\((?:enter |please enter )?(?:numeric values? only|numbers? only)\)$", "", text).rstrip(" ?.:" )
    text = re.sub(r"\s*\(mandatory\)$", "", text).rstrip(" ?.:")
    text = re.sub(r"^(?:please|kindly) ", "", text)
    text = re.sub(r"^(?:enter|mention|select|provide|specify|share|tell us) ", "", text)
    text = re.sub(r"^(?:what is|what['’]s) ", "", text)
    return re.sub(r"^(?:your|the) ", "", text)


def _allowed(profile: dict, *, move: bool = False) -> dict[str, str]:
    """Intersect the location filter with separately approved recruiter answers."""
    locations = profile.get("allowed_work_locations")
    if not isinstance(locations, list) or not all(valid_location(x) for x in locations):
        return {}
    key = "relocation_cities" if move else "work_cities"
    if move and profile.get("relocate_india") is not True:
        return {}
    # A previously approved India-wide move may only be narrowed by this filter.
    saved = profile.get(key, [x for x in locations if location_label(x) in _CITIES] if move else [])
    if not isinstance(saved, list) or not all(valid_location(x) for x in saved):
        return {}
    approved = {location_label(x): x for x in saved}
    names = (location_label(x) for x in locations)
    return {name: approved[name] for name in names if name in approved
            and not (move and name == "remote")}


_MOVE_PROMPT = "which of these locations are you willing to relocate to"
_CITY_PROMPT = "city you are currently residing or willing to relocate to"


def restricted_choices(question: str, profile: dict, options: list[str]) -> list[int]:
    """Limit a recognized city control to explicit work or relocation preferences."""
    text = _question_text(question)
    if text not in {_MOVE_PROMPT, _CITY_PROMPT, "preferred location"} or not 1 <= len(options) <= 60:
        return []
    cities = [location_label(x) for x in options]
    work = _allowed(profile)
    moves = _allowed(profile, move=True)
    current = location_label(str(profile.get("current_city", "")))
    allowed = profile.get("allowed_work_locations")
    if not isinstance(allowed, list) or not all(valid_location(x) for x in allowed):
        return []
    filtered = {location_label(x) for x in allowed}
    known = _CITIES | filtered | {"remote", "greater noida", "delhi ncr"}
    if len(set(cities)) != len(cities) or any(not c or c not in known for c in cities):
        return []
    if text == _MOVE_PROMPT:
        return [i for i, city in enumerate(cities) if city in moves]
    if text == _CITY_PROMPT:
        if current in cities and current in filtered and current != "remote":
            return [cities.index(current)]
        return [cities.index(c) for c in work if c in cities and c in moves][:1]
    return [cities.index(c) for c in work if c in cities][:1]


def _answer(question: str, profile: dict):
    text = _question_text(question)
    restricted = profile.get("restrict_locations") is True
    if text == "notice period or last working day" and profile.get("serving_notice") is False:
        text = "official notice period"
    if text == "preferred location":
        # For text inputs use only a saved preference that the vacancy offers.
        offered = str(profile.get("_job_location") or "").strip()
        choices = profile.get("work_cities")
        if restricted:
            choices = list(_allowed(profile).values())
            if offered:
                index = location_rank(offered, choices)
                return (choices[index], "city") if index is not None else None
        if not isinstance(choices, list) or not choices or not all(
                isinstance(city, str) and city.strip() for city in choices):
            return None
        if not offered:
            return choices[0], "city"
        offered = re.sub(r"^hybrid\s*-\s*", "", offered, flags=re.I)
        locations = re.split(r"[,;/]", offered)
        for pref in choices:
            if any(_same_city(pref, item.strip()) for item in locations):
                return pref, "city"
        return None
    interview = _interview(text, profile)
    if interview:
        return interview
    if re.fullmatch(_GAP_MONTHS, text):
        months = _number(profile.get("career_gap_months"), 600)
        return (months, "months") if months is not None and months == months.to_integral_value() else None
    for pattern, key in _PROMPT_FLAGS:
        if re.fullmatch(pattern, text):
            flag = profile.get(key)
            if restricted and key == "andheri_office" and flag is True and (
                    location_rank("Mumbai", profile.get("allowed_work_locations", [])) is None):
                return None
            return ("Yes" if flag else "No", "choice") if type(flag) is bool else None
    # Using an assistant and integrating its API require separate evidence.
    if re.fullmatch(_LLM_PROMPT, text) and "llm_prompt_statement" in profile:
        reply = profile["llm_prompt_statement"]
        return (reply.strip(), "approved_statement") if isinstance(reply, str) and 1 <= len(reply.strip()) <= 400 else None
    if text in ("which ai tools do you use", "which ai tools have you used"):
        reply = profile.get("ai_tools_statement")
        if isinstance(reply, str) and 1 <= len(reply.strip()) <= 400:
            return reply.strip(), "approved_statement"
        return None
    if text == ("are you an immediate joiner ? if not, please specify your official notice period "
                "and remaining days, if serving.(in days)") and profile.get("serving_notice") is False and (
                    profile.get("immediate_joining") is False):
        days = _number(profile.get("official_notice_days"), 365)
        if days is not None and days == days.to_integral_value():
            return days, "days"
    if text == "how would you rate yourself on a scale of 1 to 10 in data structures and algorithms":
        rating = profile.get("algorithms_rating_10")
        if type(rating) is int and 1 <= rating <= 10:
            return str(rating), "rating"
    if text in ("reason for job change", "reason for change", "why are you looking for a job change"):
        reason = profile.get("change_reason")
        if isinstance(reason, str) and 1 <= len(reason.strip()) <= 240:
            return reason.strip(), "text"
    city_name = profile.get("current_city")
    if (text == "are you currently located in bengaluru and comfortable with 4 days work from office + f2f interviews in bengaluru"
            and isinstance(city_name, str) and _same_city(city_name, "Bengaluru")
            and (not restricted or location_rank("Bengaluru", profile.get("allowed_work_locations", [])) is not None)
            and profile.get("bengaluru_four_office_days_and_in_person_interviews") is True):
        return "Yes", "choice"
    if isinstance(city_name, str) and re.fullmatch(r"[A-Za-z ]{2,50}", city_name):
        if (text == "were you stay in mumbai" and profile.get("ever_lived_in_mumbai") is False
                and _clean(city_name) not in ("mumbai", "bombay", "navi mumbai")):
            return "No", "choice"
        if text == "city you are currently residing or willing to relocate to":
            if restricted and location_rank(city_name, profile.get("allowed_work_locations", [])) is None:
                return None
            return city_name, "city"
        if re.fullmatch(r"current (?:city|location|city of residence)|where (?:are you currently "
                        r"(?:based|located|living|residing)|do you currently live)", text):
            return city_name, "city"
        residence = re.fullmatch(r"are you (?:currently )?(?:living|based|located|residing) in ([a-z ]+)", text)
        if residence and _same_city(residence[1], city_name):
            return "Yes", "choice"
        if residence:
            source, destination = _city_label(city_name), _city_label(residence[1])
            if source in _CITIES and destination in _CITIES:
                return ("Yes" if source == destination else "No"), "choice"
    if profile.get("relocate_india") is True:
        from .matching import _INDIA
        def may_move(place, state=None):
            if restricted:
                return location_label(place) in _allowed(profile, move=True) and (not state or state_label(state))
            return _INDIA.fullmatch(place) and (not state or _INDIA.fullmatch(state))
        if text == "are you living or willing to relocation to gurgaon/gurugram":
            return ("Yes", "choice") if may_move("gurugram") else None
        # Willingness never establishes current residence or a relocation date.
        relocation = re.fullmatch(
            r"(?:(?:are you |would you be )?(?:(?:currently )?(?:living|based|located|residing) in or )?"
            r"(?:willing|open|ready) to (?:relocate|relocating|move)|can you relocate) "
            r"(?:to |anywhere in )?([a-z ]+?)(?: location)?", text)
        paired = re.fullmatch(
            r"are you (?:currently )?(?:residing|based|living|located) in ([a-z ]+?)(?:, ([a-z ]+?))?"
            r" or (?:willing|ready|open) to (?:relocate|relocating) to ([a-z ]+?)(?:, ([a-z ]+?))?", text)
        if (paired and paired[1] == paired[3] and paired[2] == paired[4]
                and may_move(paired[1], paired[2])):
            return "Yes", "choice"
        if relocation and may_move(relocation[1]):
            return "Yes", "choice"
    # Only accept general work-location willingness for named and approved
    # cities. Relocation dates, specific shifts and onsite schedules are separate.
    city = re.fullmatch(r"(?:can you|are you (?:willing|open) to) work (?:at|in|from) (?:the )?([a-z ]{2,50}?)(?: location)?", text)
    if city:
        if restricted:
            return ("Yes", "choice") if location_label(city[1]) in _allowed(profile) else None
        if profile.get("relocate_india") is True and _INDIA.fullmatch(city[1]):
            return "Yes", "choice"
        places = profile.get("work_cities")
        if isinstance(places, list) and any(isinstance(place, str) and _same_city(place, city[1]) for place in places):
            return "Yes", "choice"
    for pattern, key in ((_OFFICE, "office_five_days"), (_SHIFT, "shift_24_7"), (_IMMEDIATE, "immediate_joining"),
                         (_BREAK, "career_break"), (_SERVING, "serving_notice"), (_OFFER, "offer_in_hand"),
                         (_NEGOTIABLE, "notice_negotiable")):
        if re.fullmatch(pattern + r"(?:\s*\(yes\s*/\s*no\))?", text):
            fact = profile.get(key)
            if type(fact) is bool:
                return ("Yes" if fact else "No"), "choice"
            return None
    if re.fullmatch(_NOTICE, text):
        if "current notice period" in text and profile.get("serving_notice") is not False:
            return None  # A remaining notice period may differ from the official one.
        days = _number(profile.get("official_notice_days"), 365)
        return (days, "days") if days is not None and days == days.to_integral_value() else None
    if re.fullmatch(r"(?:when is (?:your )?)?(?:last working (?:day|date)|lwd)", text):
        if profile.get("serving_notice") is not True:
            return None
        try:
            day = date.fromisoformat(profile.get("last_working_day"))
        except (TypeError, ValueError):
            return None
        return (day.isoformat(), "date") if day >= date.today() else None
    return _salary_answer(text, profile) or _experience(text, profile)


_UNITS = {
    "years": r"(?:years?|yrs?)",
    "months": r"(?:months?|mos?)",
    "days": r"days?",
    "rupees": r"(?:inr|rupees|rs\.?)",
    "lpa": r"(?:lpa|lakhs?|lacs?)",
}
_N = r"(\d{1,9}(?:\.\d{1,5})?)"


_CITY_ALIASES = {
    "bangalore": "bengaluru", "bangalore/bengaluru": "bengaluru", "bengaluru/bangalore": "bengaluru",
    "gurgaon": "gurugram", "gurgaon/gurugram": "gurugram", "gurugram/gurgaon": "gurugram",
    "hyderabad/secunderabad": "hyderabad", "new delhi": "delhi", "delhi/ncr": "delhi",
    "bombay": "mumbai", "mysuru": "mysore", "mangaluru": "mangalore", "vizag": "visakhapatnam",
}
# Full city labels only. Country and state names, instructions and "Other"
# cannot establish a current residence or an approved city.
_CITIES = frozenset("""
    bengaluru hyderabad secunderabad pune noida delhi gurugram dehradun mumbai chennai kolkata
    ahmedabad kochi trivandrum coimbatore mysore indore chandigarh vadodara surat jaipur
    lucknow kanpur nagpur patna varanasi bhopal faridabad ghaziabad gandhinagar rajkot thane
    nashik mohali visakhapatnam vijayawada bhubaneswar mangalore madurai
    nagercoil ranchi raipur guwahati udaipur jodhpur
""".split())


def _city_label(label: str) -> str:
    normalized = re.sub(r"\s*/\s*", "/", _clean(label))
    return _CITY_ALIASES.get(normalized, normalized)


def _same_city(a, b):
    return _city_label(a) == _city_label(b)


def _matches(label, value, unit):
    if unit in ("approved_statement", "conditional_interview"):
        return label == _clean(value)
    if unit == "rating":
        return label == value
    if unit == "text":
        return False
    if unit == "city":
        return _same_city(label, value)
    if unit in ("choice", "date"):
        return label == _clean(value)
    if unit == "pay":
        # A bare CTC prompt does not establish the units of numeric options.
        if not re.search(_UNITS["lpa"], label):
            return False
        unit = "lpa"
    if unit == "years":
        combined = re.fullmatch(r"(\d+) (?:years?|yrs?) (?:and )?(\d+) months?", label)
        if combined:
            return int(combined[2]) < 12 and value * 12 == int(combined[1]) * 12 + int(combined[2])
    if unit == "days" and label in ("immediate", "immediately"):
        return value == 0
    quantity = _N + rf"(?:\s*{_UNITS[unit]})?"
    if m := re.fullmatch(quantity, label):
        return value == Decimal(m[1])
    if m := re.fullmatch(quantity + r"\s*(?:-|to)\s*" + quantity, label):
        return Decimal(m[1]) <= value <= Decimal(m[2])
    if m := re.fullmatch(_N + rf"\s*\+\s*(?:{_UNITS[unit]})?", label):
        return value >= Decimal(m[1])
    if m := re.fullmatch(r"(?:less than|under|below|<)\s*" + quantity, label):
        return value < Decimal(m[1])
    if m := re.fullmatch(r"(?:more than|above|over|>)\s*" + quantity, label):
        return value > Decimal(m[1])
    if m := re.fullmatch(r"(?:up to|upto|<=)\s*" + quantity, label):
        return value <= Decimal(m[1])
    return False


def resolve(question: str, profile: dict, options: list[str] | None = None, *,
            max_length: int | None = None) -> str | None:
    """Return an exact confirmed answer, the sole matching original option, or None."""
    if not isinstance(question, str) or not isinstance(profile, dict) or not 0 < len(question) <= 300:
        return None
    if max_length is not None and (type(max_length) is not int or max_length < 1):
        return None
    if options is not None and profile.get("restrict_locations") is True:
        if not isinstance(options, (list, tuple)) or any(not isinstance(s, str) for s in options):
            return None
        prompt = _question_text(question)
        if prompt == _MOVE_PROMPT:
            return None  # A multi-select prompt cannot be reduced to one answer.
        if prompt in {"preferred location", _CITY_PROMPT}:
            indices = restricted_choices(question, profile, options)
            return options[indices[0]] if len(indices) == 1 else None
    from .experience import describe
    # A user-approved answer for the exact recruiter question takes priority over
    # general project examples. Never infer a vendor or level from tool use.
    exact = "llm_prompt_statement" in profile and re.fullmatch(_LLM_PROMPT, _clean(question))
    example = None if exact else describe(_clean(question), profile, max_length)
    answer = (example, "approved_statement") if example else _answer(question, profile)
    if answer is None:
        return None
    value, unit = answer
    if options is not None:
        if not isinstance(options, (list, tuple)) or any(not isinstance(s, str) for s in options):
            return None
        if unit == "conditional_interview":
            # A plain Yes could promise travel. Only select a choice that
            # preserves the candidate's explicit location restriction.
            city = profile["f2f_only_city"]
            matches = [s for s in options if _clean(s) == _clean(value) or
                       (_clean(s).endswith(" only") and _same_city(_clean(s)[:-5], city))]
        else:
            matches = [s for s in options if _matches(_clean(s), value, unit)]
        return matches[0] if len(matches) == 1 else None
    if isinstance(value, str):
        response = value
    else:
        numeric = _format_number(value)
        response = numeric + " LPA" if unit == "pay" else numeric
    return response if max_length is None or len(response) <= max_length else None
