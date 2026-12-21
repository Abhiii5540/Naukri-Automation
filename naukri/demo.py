"""Generate fictional reports offline with the same publisher as the live app."""
from __future__ import annotations

import re
from pathlib import Path
from tempfile import TemporaryDirectory

from .__main__ import publish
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
_LISTINGS = (
    ("Acorn", "Java Developer", "sent"),
    ("Birch", "Senior Software Engineer", "years"),
    ("Cedar", "Full Stack Developer", "external"),
    ("Dune", "Backend Engineer", "sent"),
    ("Elm", "Java Trainer", "role"),
    ("Fern", "Software Developer", "pay"),
    ("Grove", "Junior Developer", "years"),
    ("Hazel", "Technical Consultant", "form"),
    ("Indigo", "Full Stack Engineer", "sent"),
    ("Juniper", "Java Developer", "repeat"),
    ("Kite", "Senior Backend Developer", "years"),
    ("Linden", "Java Developer", "external"),
    ("Maple", "Automation Tester", "role"),
    ("Nimbus", "Java Developer", "pay"),
    ("Orchid", "Technical Consultant", "sent"),
    ("Pebble", "Lead Software Engineer", "years"),
    ("Quartz", "Java Engineer", "external"),
    ("Reed", "Java Developer", "pay"),
    ("Spruce", "Java Support Analyst", "role"),
    ("Thyme", "Backend Developer", "years"),
    ("Umber", "Java Developer", "repeat"),
    ("Violet", "Test Engineer", "role"),
    ("Willow", "Full Stack Developer", "years"),
    ("Zephyr", "Software Engineer", "sent"),
)


def _sample(day, suffix, count):
    items = []
    for i, (name, title, result) in enumerate(_LISTINGS[:count]):
        source = f"Recommended / {_SOURCES[i // 3]}" if i < 15 else "Java Developer"
        status, reason = _RESULTS[result]
        ident = day.replace("-", "") + f"{i:02d}"
        items.append(dict(
            # The publisher expects canonical listing IDs. Replace all links before export.
            url=f"https://www.naukri.com/job-listings-demo-{ident}",
            company=f"{name} {suffix}", title=title, status=status, reason=reason, source=source,
            location=("Pune", "Remote", "Bengaluru", "Hyderabad")[i % 4],
            posted=f"{i+1}h ago", salary="8–10 LPA" if result == "pay" else
            ("Not disclosed", "15–22 LPA", "18–24 LPA")[i % 3],
            experience=("0–1 years" if name == "Grove" else "6–9 years") if result == "years" else "3–5 years",
            attempted=result in ("sent", "form"), history_verified=result == "sent",
        ))
    return dict(day=day, mode="daily", state="complete", resume="verified",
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
        text = text.replace("Check Naukri history ↗", "Applications CSV")
        text = text.replace("Check Naukri Application History", "Applications CSV")
        text = text.replace("Open Naukri ↗", "Decisions CSV")
        return text.encode("utf-8")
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
