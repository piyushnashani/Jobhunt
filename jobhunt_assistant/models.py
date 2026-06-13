from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class JobPosting:
    id: str
    title: str
    company: str
    location: str = ""
    salary_text: str = ""
    salary_currency: str = ""
    easy_apply: bool = False
    description: str = ""
    url: str = ""
    source: str = ""
    application_mode: str = "unknown"


@dataclass
class MatchResult:
    eligible: bool
    score: int
    reasons: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    summary: str = ""
    extracted_salary_floor: int | None = None
    extracted_salary_currency: str = ""
    extracted_experience_years: int | None = None
    matched_required_keywords: list[str] = field(default_factory=list)
    missing_required_keywords: list[str] = field(default_factory=list)
    matched_preferred_keywords: list[str] = field(default_factory=list)
    matched_target_description_keywords: list[str] = field(default_factory=list)
