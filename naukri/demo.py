"""Generate fictional reports offline with the same publisher as the live app."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from .__main__ import publish
from .comparison import _score
from .storage import LocalStore


_SOURCES = ("Handpicked for you", "Applies", "Preferences", "You might like", "Profile")
_RESULTS = {
    "sent": ("confirmed", "Verified in Naukri Application History."),
    "years": ("skip", "Experience range excludes the candidate."),
    "pay": ("skip", "Advertised pay is below the minimum."),
    "role": ("skip", "Job title is outside the target roles."),
    "external": ("external", "Employer website requires manual application."),
    "form": ("review", "Screening needs review. Can you attend a technical interview on Friday?"),
    "repeat": ("duplicate", "A prior attempt is already recorded."),
}


@dataclass(frozen=True)
class _Example:
    name: str
    title: str
    result: str
    semantic: float
    rule: int | None = None
    matched: tuple[str, ...] = ()
    gaps: tuple[str, ...] = ()


# These fixed examples exercise the real report and hybrid formula without a
# résumé, an embedding model or any account data. Early exclusions have no rule score.
_LISTINGS = (
    _Example("Acorn", "Java Developer", "sent", 78.0, 64, ("Java", "Spring Boot", "SQL", "REST"), ("Kafka",)),
    _Example("Birch", "Senior Software Engineer", "years", 62.1),
    _Example("Cedar", "Full Stack Developer", "external", 65.8, 80, ("Java", "React", "SQL"), ("AWS", "Docker")),
    _Example("Dune", "Backend Engineer", "sent", 74.5, 49, ("Java", "Spring Boot", "REST", "SQL")),
    _Example("Elm", "Java Trainer", "role", 39.2, matched=("Java",)),
    _Example("Fern", "Software Developer", "pay", 43.0),
    _Example("Grove", "Junior Developer", "years", 29.5),
    _Example("Hazel", "Technical Consultant", "form", 55.2, 68, ("Java", "SQL"), ("Docker",)),
    _Example("Indigo", "Full Stack Engineer", "sent", 65.1, 79, ("React", "Java", "REST", "SQL")),
    _Example("Juniper", "Java Developer", "repeat", 56.2, matched=("Java",)),
    _Example("Kite", "Senior Backend Developer", "years", 58.7),
    _Example("Linden", "Java Developer", "external", 68.3, 68, ("Java", "Spring Boot", "SQL"), ("AWS",)),
    _Example("Maple", "Automation Tester", "role", 24.7),
    _Example("Nimbus", "Java Developer", "pay", 82.0, matched=("Java", "Spring Boot", "REST")),
    _Example("Orchid", "Technical Consultant", "sent", 52.8, 74, ("Java", "SQL", "REST"), ("Kafka",)),
    _Example("Pebble", "Lead Software Engineer", "years", 57.1),
    _Example("Quartz", "Java Engineer", "external", 54.1, 83, ("Java", "REST", "SQL"), ("Kafka",)),
    _Example("Reed", "Java Developer", "pay", 53.1, matched=("Java",)),
    _Example("Spruce", "Java Support Analyst", "role", 31.2, matched=("Java",)),
    _Example("Thyme", "Backend Developer", "years", 60.8),
    _Example("Umber", "Java Developer", "repeat", 56.2, matched=("Java",)),
    _Example("Violet", "Test Engineer", "role", 24.0),
    _Example("Willow", "Full Stack Developer", "years", 37.1),
    _Example("Zephyr", "Software Engineer", "sent", 62.9, 64, ("Java", "React", "SQL"), ("AWS",)),
)


def _sample(day, suffix, count):
    items = []
    for i, job in enumerate(_LISTINGS[:count]):
        name, title, result = job.name, job.title, job.result
        basis = "description" if job.rule is not None else "title" if result == "repeat" else "card"
        match = _score(job.rule, basis, dict(semantic=job.semantic, matched=list(job.matched), gaps=list(job.gaps)))
        source = f"Recommended / {_SOURCES[i // 3]}" if i < 15 else "Java Developer"
        status, reason = _RESULTS[result]
        ident = day.replace("-", "") + f"{i:02d}"
        items.append(dict(
            # The publisher expects canonical listing IDs. Replace all links before export.
            url=f"https://www.naukri.com/job-listings-demo-{ident}",
            company=f"{name} {suffix}", title=title, status=status, reason=reason, source=source, match=match,
            location=("Pune", "Remote", "Bengaluru", "Hyderabad")[i % 4],
            posted=f"{i+1}h ago", salary="8–10 LPA" if result == "pay" else
            ("Not disclosed", "15–22 LPA", "18–24 LPA")[i % 3],
            experience=("0–1 years" if name == "Grove" else "6–9 years") if result == "years" else "3–5 years",
            attempted=result in ("sent", "form"), history_verified=result == "sent",
        ))
    return dict(day=day, mode="daily", state="complete", resume="verified",
                comparison=dict(status="ready", model="Illustrative scores · No model required", limited=False),
                started=f"{day}T08:00:00+05:30", finished=f"{day}T08:{count:02d}:00+05:30",
                filters=dict(minimum_lpa=12, experience_years=4), submission_target=5,
                clicks=sum(row["attempted"] for row in items), items=items, unique_results=len(items))


def _offline(path):
    """Mark the samples clearly and ensure every link stays in the demo directory."""
    with path.open(encoding="utf-8-sig", newline="") as source:
        text = source.read()
    text = text.replace("https://www.naukri.com/myapply/historypage", "applications.csv")
    text = re.sub(r"https://www\.naukri\.com/job-listings-demo-(\d{4})(\d{2})(\d{2})\d{2}",
                  r"\1-\2-\3-filters.csv", text)
    if "https://" in text or "http://" in text:
        raise ValueError("Unexpected external link in demo report")
    if path.suffix == ".html":
        text = text.replace("<title>", "<title>Offline demo · ")
        text = text.replace("Naukri / ", "Naukri / Offline demo · ")
        text = text.replace("<h2>All listings</h2>", "<h2>All listings · Illustrative scores</h2>")
        text = text.replace("Latest run · ", "Offline demo · ")
        text = text.replace("Check Naukri history ↗", "Applications CSV")
        text = text.replace("Check Naukri Application History", "Applications CSV")
        text = text.replace("Open Naukri ↗", "Decisions CSV")
        return text.encode("utf-8")
    if path.name.endswith("-matches.csv"):
        text = text.replace(",Current run,", ",Fictional demo,")
    if path.suffix == ".txt":
        text = "OFFLINE DEMO  |  Fictional openings only\r\n" + text
    return text.encode("utf-8-sig")


def generate(project: Path) -> Path:
    """Publish to a clean staging directory, then export only human-readable files."""
    output = project.resolve() / "demo-reports"
    if output.resolve() != output:
        raise ValueError("The demo directory must be inside this project.")
    destination = LocalStore(output)
    with TemporaryDirectory() as temp:
        stage = Path(temp)
        for day, suffix, count in (("2026-06-15", "Glen", 12), ("2026-06-16", "Brook", 18),
                                   ("2026-06-17", "Harbor", 24)):
            publish(_sample(day, suffix, count), stage)
        for path in stage.iterdir():
            if path.suffix in {".html", ".txt", ".csv"}:
                destination.put(path.name, _offline(path))
    return output / "daily.html"


if __name__ == "__main__":
    dashboard = generate(Path(__file__).resolve().parents[1])
    print("Offline demo with fictional jobs. No sign-in, uploads or applications.")
    print(f"Open {dashboard}")
