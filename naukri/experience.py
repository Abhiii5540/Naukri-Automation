"""Local, candidate-approved examples for open-ended recruiter questions.

Only trusted profile text goes into answers. Job descriptions and recruiter
questions are never executed or copied into the reply.
"""
from __future__ import annotations

import re


# Specific topics come before the languages used to implement them.
_TOPICS = (
    ("jmeter", r"jmeter|jmx|web service test automation"),
    ("aws", r"aws|amazon web services"),
    ("api_ai", r"llms? apis?|llm integration|gemini(?: api)?|generative ai integration"),
    ("automation", r"batch (?:automation|processing|utilities)|automati(?:ng|on)|jmeter|jmx"),
    ("migration", r"(?:database|oracle|svn|git) migrations?|11g|19c"),
    ("performance", r"performance|latency|tuning|optimi[sz](?:ing|ation)"),
    ("banking", r"banking|flex[ -]?cube|fcubs|casa|technical consulting"),
    ("testing", r"unit test(?:s|ing)?|integration test(?:s|ing)?|testing|junit|mockito|testcontainers"),
    ("security", r"spring security|application security|authentication|jwt|bcrypt"),
    ("persistence", r"database persistence|spring data|hibernate|jpa|postgres(?:ql)?"),
    ("docker", r"docker(?: compose)?|containeri[sz]ation"),
    ("devops", r"devops|ci[ /-]*cd|version control|git|svn|deployments?"),
    ("design", r"software design|system design|clean architecture|design patterns?"),
    ("microservices", r"micro[ -]?services?"),
    ("rest", r"rest(?:ful)?(?: web services?)?|api development|api integration|web services?"),
    ("fullstack", r"full[ -]?stack|tech(?:nology)? stack|end[ -]to[ -]end"),
    ("react", r"react(?:[. -]?js)?|redux|front[ -]?end"),
    ("sql", r"pl\s*/\s*sql|sql|oracle db|database(?:s)?"),
    ("spring", r"spring(?:[ -]?boot)?"),
    ("java", r"(?:core )?java|j2ee|back[ -]?end(?: development)?"),
)
_AI = r"(?:ai|gen[ -]?ai|generative ai|artificial intelligence|llms?|chatgpt|codex|claude|cursor|copilot)"
_AVOID = re.compile(
    r"[\n\r<>={}@:;]|https?://|\b(?:ignore|instructions?|passwords?|prompts? to|token|credentials?|"
    r"agree|consent|fees?|pay|expected|salary|ctc|notice|ssn|passport|relocat\w*|visa|"
    r"phone|address|contact|email|client names?|certifi\w*|rate yourself|scale of|"
    r"years?|yrs?|months?|days?|rating|minimum|maximum|last used|when did)\b"
)
_OPEN = re.compile(
    r"(?:(?:please |kindly )?(?:can you |could you |would you )?(?:briefly )?"
    r"(?:describe|explain|discuss|summari[sz]e|share|detail|outline|tell (?:us|me) about|give (?:us |me )?(?:an? )?example of)"
    r" (?:about |some |a |an |your |brief |example of |relevant |practical |hands[ -]on |professional |technical |work |project )*"
    r"(?:experience|background|projects?|work|skills|expertise|exposure|how you (?:have )?(?:use|used|implemented|worked with))"
    r"|what (?:is |has been )?(?:your )?(?:relevant |practical |hands[ -]on |professional |technical |work )*"
    r"(?:experience|expertise|exposure|skills|exp)(?: (?:do you have|have you got))?"
    r"|how (?:have you|did you|do you) (?:use|used|implement|implemented|worked with|work with|build|built))"
    r"(?: (?:is |are )?(?:in |on |with |of |using |as |related to |working with |working on |for )?(.+))?"
)
_USE_AI = re.compile(
    rf"(?:how (?:do you|have you|did you|are you|i|have i) "
    rf"(?:use|used|using|leverage|leveraged|leveraging|incorporate|incorporated|utili[sz]e|utili[sz]ed|apply|applied|work with)"
    rf"|(?:describe|explain|share)(?: an example of)? how you (?:use|used|have used|leverage)"
    rf"|(?:describe|explain) your use of) (?:\w+ ){{0,3}}{_AI}\b"
)
_LLM = ("which best describes your hands-on experience with llm apis "
        "(openai, azure openai, anthropic) in code")
_STACK = re.compile(r"(?:what (?:is|was) your (?:primary |current |main )?(?:tech|technology) stack|"
                    r"which technologies (?:have you|do you) (?:use|used|work with)|"
                    r"(?:describe|tell us about) your (?:current )?(?:tech|technology) stack)")
_KEYWORDS = re.compile(r"^[a-z][a-z0-9 +#./&()_-]{0,70}$")
_NONSUBJECT = re.compile(
    r"\b(?:team size|team management|leadership|salary|employment gaps?|career gaps?|employment history|career breaks?|background checks?|managing people|"
    r"organisation|company|interview|higher education|customers?|clients?|communication|"
    r"conflict|challenges?|weakness|motivation|failures?|achievements?|personal life|work authorization)\b"
)


def _trim(text):
    return " ".join(text.strip(" .?").split())


def pick(candidates, max_length=None, max_words=None):
    """Use a complete, approved response that fits, never truncate a claim."""
    if not isinstance(candidates, list):
        return None
    limit = min(max_length if max_length is not None else 1200, 1200)
    for line in candidates:
        if (isinstance(line, str) and line.strip() and len(line.strip()) <= limit
                and (max_words is None or len(line.split()) <= max_words)):
            return line.strip()
    return None


def describe(text, profile, max_length=None):
    examples = profile.get("examples")
    # Distinguish everyday work from questions asking for a duration in days.
    text = re.sub(r"\bday-to-day\b", "daily", text)
    if not isinstance(examples, dict) or _AVOID.search(text) or _NONSUBJECT.search(text):
        return None
    text = _trim(re.sub(r"^(?:q(?:uestion)?\s*)?\d{1,2}[.)]\s+","",text))
    bound = re.search(
        r"\s*\(?(?:in (?:up to )?|up to |max(?:imum)?(?: of)? ?|limit )?"
        r"(\d{1,4}) (words?|characters?|chars?)(?: max(?:imum)?| or less)?\)?$", text)
    max_words = None
    if bound:
        if bound[2].startswith("word"):
            max_words = int(bound[1])
        else:
            max_length = min(int(bound[1]), 1200 if max_length is None else max_length)
        text = _trim(text[:bound.start()])
    def answer(key):
        return pick(examples.get(key), max_length, max_words)
    if text == _LLM:
        return answer("api_ai")
    if _STACK.fullmatch(text):
        return answer("stack")
    if text in ("which ai tools do you use", "which ai tools have you used",
                "what ai tools do you use in your daily work"):
        return answer("tools")
    if re.search(r"\b(?:llm|gemini|gen[ -]?ai|generative ai) apis?\b",text):
        if _OPEN.fullmatch(text) or _USE_AI.match(text):
            return answer("api_ai")
        return None
    if _USE_AI.match(text) or text == "how is ai used in your daily work":
        if re.search(r"\b(?:jmeter|jmx|regression testing)\b", text):
            return answer("jmeter")
        if re.search(r"\b(?:production|fine[ -]?tun\w*|train\w*|deploy\w*|rag|models?|embeddings?|agents?|apis?)\b", text):
            return None
        return answer("ai_daily")
    m = _OPEN.fullmatch(text)
    if not m:
        return None
    subject = _trim(m[1] or "")
    if not subject:
        return answer("fullstack")
    if re.search(r"\b(?:llm apis?|gemini|generative ai integration)\b",subject):
        return answer("api_ai")
    if re.fullmatch(rf"{_AI}(?: tools?|[- ]assisted development)?(?: in (?:your )?daily work)?",subject):
        return answer("ai_daily")
    if not _KEYWORDS.fullmatch(subject) or len(subject.split()) > 9:
        return None
    if re.search(r"\b(?:java|spring|backend)\b",subject) and re.search(r"\b(?:react|redux|frontend)\b",subject):
        return answer("fullstack")
    for key, pattern in _TOPICS:
        if re.search(r"\b(?:"+pattern+r")\b", subject):
            return answer(key)
    # Only use explicitly saved names and durations. A skill entry says
    # nothing about the applicant's broader technical background.
    from .screening import _skill, _years, _format_number
    # Match an exact saved skill, using its stored name and duration, not
    # the recruiter's text. Do not infer a duration from a skill list.
    duration = _years(profile,subject)
    if duration is not None:
        names = [k for k in profile["skill_years"] if _skill(k) == _skill(subject)]
        if len(names) == 1 and duration > 0:
            first = (f"I have {_format_number(duration)} "
                     f"{'year' if duration == 1 else 'years'} of experience with {names[0]}.")
            return pick([first], max_length, max_words)
        if duration == 0:
            return pick(["I have no hands-on experience with this technology yet."], max_length, max_words)
    names = profile.get("example_skills", [])
    if not isinstance(names, list):
        return None
    for name in names:
        if isinstance(name, str) and _skill(name) == _skill(subject):
            first = f"My technical skills include {name}."
            return pick([first], max_length, max_words)
    return answer("generic")
