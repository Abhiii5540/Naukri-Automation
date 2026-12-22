"""Plain values shared between the site, matcher and worker."""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Job:
    url: str = ""
    title: str = ""
    company: str = ""
    location: str = ""
    experience: str = ""
    salary: str = ""
    description: str = ""
    skills: str = ""
    status: str = ""
    # A relative age can tick over between reading a job and verifying it before Apply.
    posted: str = field(default="", compare=False)
    # A changed walk-in schedule must invalidate a previously checked listing.
    event: str = ""


@dataclass(frozen=True)
class Decision:
    action: str
    reason: str
    score: int = 0


@dataclass(frozen=True)
class Outcome:
    status: str
    reason: str
    answered: int = 0


class SiteError(RuntimeError):
    """The page cannot be interpreted with confidence."""


class Blocked(SiteError):
    """Account, website or security issue. Stop the whole run."""


class LoginRequired(Blocked):
    """The saved session cannot be used. Only the user can sign in again."""
