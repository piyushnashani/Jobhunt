from __future__ import annotations

from .models import JobPosting


def summarize_job(job: JobPosting) -> str:
    """Fallback summary without external APIs."""
    snippet = " ".join(job.description.split())
    snippet = snippet[:240].strip()
    if not snippet:
        snippet = "No description provided."
    return f"{job.title} at {job.company}. {snippet}"


def explain_job_fit(job: JobPosting, profile: dict, match_payload: dict) -> dict:
    prefs = profile.get("preferences", {})
    candidate = profile.get("candidate", {})
    fit_details = match_payload.get("fit_details", {})
    reasons = list(match_payload.get("reasons", []))
    blockers = list(match_payload.get("blockers", []))

    strengths: list[str] = []
    concerns: list[str] = []
    suggestions: list[str] = []

    if reasons:
        strengths.extend(reasons)

    salary_floor = fit_details.get("salary_floor")
    salary_currency = fit_details.get("salary_currency", "")
    minimum_salary = int(prefs.get("minimum_salary", 0) or 0)
    minimum_salary_currency = str(prefs.get("minimum_salary_currency", "") or "").upper()
    if salary_floor is not None:
        currencies_match = (
            not salary_currency
            or not minimum_salary_currency
            or salary_currency == minimum_salary_currency
        )
        if not currencies_match:
            concerns.append(
                f"Salary is listed in {salary_currency}, while the target minimum is in "
                f"{minimum_salary_currency}; no direct comparison was made."
            )
        elif salary_floor >= minimum_salary:
            strengths.append(
                f"Listed salary floor of {salary_floor}"
                f"{' ' + salary_currency if salary_currency else ''} meets the target minimum."
            )
        else:
            concerns.append(
                f"Listed salary floor of {salary_floor}"
                f"{' ' + salary_currency if salary_currency else ''} is below the target minimum of "
                f"{minimum_salary}{' ' + minimum_salary_currency if minimum_salary_currency else ''}."
            )
    elif minimum_salary > 0:
        concerns.append("Salary is not listed, so compensation fit is uncertain.")

    experience_years = fit_details.get("experience_years")
    candidate_years = int(candidate.get("years_experience_total", 0) or 0)
    if experience_years is not None:
        if candidate_years and experience_years > candidate_years + 1:
            concerns.append(
                f"Role appears to ask for {experience_years}+ years while the profile shows {candidate_years} years."
            )
        else:
            strengths.append(f"Experience signal appears manageable at about {experience_years}+ years.")

    missing_required = fit_details.get("missing_required_keywords", [])
    if missing_required:
        concerns.append(f"Core requirement gaps detected: {', '.join(missing_required)}.")
        suggestions.append("Review whether the resume or saved answers should better reflect these skills if accurate.")

    matched_preferred = fit_details.get("matched_preferred_keywords", [])
    if matched_preferred:
        strengths.append(f"Preferred skills are present: {', '.join(matched_preferred)}.")

    if blockers:
        concerns.extend(blockers)

    if job.easy_apply:
        strengths.append("This listing is marked as Easy Apply compatible.")
    else:
        concerns.append("This listing is not marked as Easy Apply.")

    if not suggestions and concerns:
        suggestions.append("Use the application packet to review missing answers before spending time on the form.")
    if not suggestions:
        suggestions.append("This job looks aligned enough to keep in the active review queue.")

    return {
        "headline": f"{job.title} at {job.company}",
        "summary": summarize_job(job),
        "strengths": strengths,
        "concerns": concerns,
        "suggestions": suggestions,
    }


def build_review_insights(review_output: dict, profile: dict) -> dict:
    jobs = review_output.get("jobs", [])
    eligible_jobs = [item for item in jobs if item.get("eligible")]
    blocked_jobs = [item for item in jobs if not item.get("eligible")]

    blocker_counts: dict[str, int] = {}
    for item in blocked_jobs:
        for blocker in item.get("blockers", []):
            blocker_counts[blocker] = blocker_counts.get(blocker, 0) + 1

    sorted_blockers = sorted(
        blocker_counts.items(),
        key=lambda item: item[1],
        reverse=True,
    )

    top_scores = [
        {
            "job_id": item.get("job", {}).get("id", ""),
            "title": item.get("job", {}).get("title", ""),
            "company": item.get("job", {}).get("company", ""),
            "score": item.get("score", 0),
        }
        for item in jobs[:5]
    ]

    suggestions: list[str] = []
    easy_apply_blocked = blocker_counts.get("Not marked as Easy Apply", 0)
    if not eligible_jobs and easy_apply_blocked:
        suggestions.append(
            "The imported provider returns external applications, not LinkedIn Easy Apply jobs. "
            "Use the opened LinkedIn searches for Easy Apply results."
        )
    elif not eligible_jobs:
        suggestions.append(
            "No jobs passed the current filter. Consider widening titles, locations, or required keywords."
        )
    if sorted_blockers:
        suggestions.append(f"Most common blocker: {sorted_blockers[0][0]}.")
    if profile.get("restricted_companies"):
        suggestions.append("Keep restricted companies current before each review run.")

    return {
        "total_jobs": review_output.get("total_jobs", 0),
        "eligible_jobs": review_output.get("eligible_jobs", 0),
        "easy_apply_jobs": review_output.get("easy_apply_jobs", 0),
        "external_jobs": review_output.get("external_jobs", 0),
        "top_jobs": top_scores,
        "top_blockers": [
            {"reason": reason, "count": count}
            for reason, count in sorted_blockers[:5]
        ],
        "suggestions": suggestions,
    }
