from __future__ import annotations

import re

from .llm import summarize_job
from .models import JobPosting, MatchResult


SALARY_RE = re.compile(r"(\d[\d,]*)")
YEARS_RE = re.compile(r"(\d+)\+?\s+years")
COMPANY_SUFFIX_RE = re.compile(r"\b(inc|llc|ltd|corp|corporation|technologies|technology|solutions|systems)\b")


def _lower_list(values: list[str]) -> list[str]:
    return [value.lower() for value in values]


def _normalize_company_name(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9\s]", " ", value.lower())
    normalized = COMPANY_SUFFIX_RE.sub("", normalized)
    return " ".join(normalized.split())


def _extract_salary_floor(salary_text: str) -> int | None:
    numbers = [int(match.group(1).replace(",", "")) for match in SALARY_RE.finditer(salary_text or "")]
    if not numbers:
        return None
    lowered = (salary_text or "").lower()
    if "lakh" in lowered or "lac" in lowered:
        return min(numbers) * 100000
    return min(numbers)


def _extract_salary_currency(salary_text: str, declared_currency: str = "") -> str:
    if declared_currency:
        return declared_currency.strip().upper()
    lowered = (salary_text or "").lower()
    if "₹" in salary_text or "inr" in lowered or "lakh" in lowered or "lac" in lowered:
        return "INR"
    if "$" in salary_text or "usd" in lowered:
        return "USD"
    if "€" in salary_text or "eur" in lowered:
        return "EUR"
    if "£" in salary_text or "gbp" in lowered:
        return "GBP"
    return ""


def _contains_any(text: str, values: list[str]) -> bool:
    return any(value in text for value in values)


def evaluate_job(job: JobPosting, profile: dict) -> MatchResult:
    prefs = profile.get("preferences", {})
    restricted_companies = [_normalize_company_name(value) for value in profile.get("restricted_companies", [])]
    title = (job.title or "").lower()
    description = (job.description or "").lower()
    combined_text = f"{title} {description}"
    company = _normalize_company_name(job.company or "")
    location = (job.location or "").lower()

    reasons: list[str] = []
    blockers: list[str] = []
    score = 0

    if company in restricted_companies:
        blockers.append(f"Restricted company: {job.company}")

    if prefs.get("easy_apply_only", True) and not job.easy_apply:
        blockers.append("Not marked as Easy Apply")

    target_titles = _lower_list(prefs.get("target_titles", []))
    if target_titles and _contains_any(title, target_titles):
        score += 35
        reasons.append("Title matches a target role")
    elif target_titles:
        blockers.append("Title does not match target roles")

    target_description_keywords = _lower_list(prefs.get("target_description_keywords", []))
    matched_target_context = [
        keyword for keyword in target_description_keywords if keyword in combined_text
    ]
    if matched_target_context:
        score += min(15, len(matched_target_context) * 5)
        reasons.append(f"Description aligns with target work: {', '.join(matched_target_context)}")

    required_keywords = _lower_list(prefs.get("required_keywords", []))
    matched_required = [keyword for keyword in required_keywords if keyword in combined_text]
    missing_required = [keyword for keyword in required_keywords if keyword not in combined_text]
    if missing_required:
        blockers.append(f"Missing required keywords: {', '.join(missing_required)}")
    elif required_keywords:
        score += 20
        reasons.append("Contains all required keywords")

    preferred_keywords = _lower_list(prefs.get("preferred_keywords", []))
    matched_preferred = [keyword for keyword in preferred_keywords if keyword in combined_text]
    if matched_preferred:
        score += min(20, len(matched_preferred) * 5)
        reasons.append(f"Preferred keywords matched: {', '.join(matched_preferred)}")

    excluded_keywords = _lower_list(prefs.get("excluded_keywords", []))
    matched_excluded = [keyword for keyword in excluded_keywords if keyword in combined_text]
    if matched_excluded:
        blockers.append(f"Excluded keywords matched: {', '.join(matched_excluded)}")

    locations = _lower_list(prefs.get("locations", []))
    if locations and any(value.lower() in location for value in locations):
        score += 10
        reasons.append("Location matches preference")
    elif locations:
        blockers.append("Location does not match preference")

    salary_floor = _extract_salary_floor(job.salary_text)
    salary_currency = _extract_salary_currency(job.salary_text, job.salary_currency)
    minimum_salary = int(prefs.get("minimum_salary", 0) or 0)
    minimum_salary_currency = str(prefs.get("minimum_salary_currency", "") or "").upper()
    if salary_floor is not None:
        currencies_match = (
            not minimum_salary_currency
            or not salary_currency
            or minimum_salary_currency == salary_currency
        )
        if not currencies_match:
            reasons.append(
                f"Salary listed in {salary_currency}; target minimum is in {minimum_salary_currency}"
            )
        elif salary_floor >= minimum_salary:
            score += 10
            reasons.append("Salary meets minimum preference")
        else:
            salary_label = f" {salary_currency}" if salary_currency else ""
            minimum_label = f" {minimum_salary_currency}" if minimum_salary_currency else ""
            blockers.append(
                f"Salary floor {salary_floor}{salary_label} is below minimum "
                f"{minimum_salary}{minimum_label}"
            )
    elif minimum_salary > 0:
        reasons.append("Salary not listed")

    minimum_experience_years = int(prefs.get("minimum_experience_years", 0) or 0)
    extracted_experience_years = None
    if minimum_experience_years:
        experience_match = YEARS_RE.search(combined_text)
        if experience_match:
            extracted_experience_years = int(experience_match.group(1))
        if experience_match and int(experience_match.group(1)) > minimum_experience_years + 2:
            blockers.append("Role appears to require substantially more experience")
        else:
            score += 5
            reasons.append("Experience requirement is within range or unclear")
    else:
        experience_match = YEARS_RE.search(combined_text)
        if experience_match:
            extracted_experience_years = int(experience_match.group(1))

    summary = summarize_job(job)
    eligible = not blockers
    return MatchResult(
        eligible=eligible,
        score=score,
        reasons=reasons,
        blockers=blockers,
        summary=summary,
        extracted_salary_floor=salary_floor,
        extracted_salary_currency=salary_currency,
        extracted_experience_years=extracted_experience_years,
        matched_required_keywords=matched_required,
        missing_required_keywords=missing_required,
        matched_preferred_keywords=matched_preferred,
        matched_target_description_keywords=matched_target_context,
    )
