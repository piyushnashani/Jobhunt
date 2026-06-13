from __future__ import annotations

import copy
import csv
import json
import shutil
import webbrowser
from pathlib import Path

from .defaults import (
    ANSWERS_PATH,
    APPLICATION_PACKET_PATH,
    APP_DIR,
    BROWSER_EXPORT_PATH,
    DASHBOARD_HTML_PATH,
    DASHBOARD_PATH,
    FETCHED_JOBS_PATH,
    FIT_REPORT_PATH,
    INTAKE_TEMPLATE_PATH,
    JOB_HISTORY_PATH,
    PENDING_QUESTIONS_PATH,
    PROFILE_PATH,
    READINESS_REPORT_PATH,
    RESUME_PATH,
    REVIEW_INSIGHTS_PATH,
    REVIEW_OUTPUT_PATH,
    RUN_REPORT_PATH,
    SESSION_LOG_PATH,
    SESSION_PLAN_PATH,
    SHORTLIST_EXPORT_PATH,
)
from .llm import build_review_insights, explain_job_fit
from .matcher import evaluate_job
from .models import JobPosting
from .providers import build_linkedin_search_urls, fetch_jobs, serialize_jobs
from .storage import read_json, write_json, write_text
from .templates import (
    DEFAULT_ANSWERS,
    DEFAULT_BROWSER_PROFILE,
    DEFAULT_PENDING,
    DEFAULT_PROFILE,
    DEFAULT_RESUME,
    DEFAULT_JOB_HISTORY,
    DEFAULT_SESSION_LOG,
)


def _parse_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


def _job_from_dict(item: dict, fallback_index: int) -> JobPosting:
    return JobPosting(
        id=str(item.get("id") or item.get("job_id") or item.get("url") or fallback_index),
        title=item.get("title", ""),
        company=item.get("company", ""),
        location=item.get("location", ""),
        salary_text=item.get("salary_text") or item.get("salary", ""),
        salary_currency=item.get("salary_currency", ""),
        easy_apply=_parse_bool(item.get("easy_apply", False)),
        description=item.get("description", ""),
        url=item.get("url", ""),
        source=item.get("source", ""),
        application_mode=item.get("application_mode", "unknown"),
    )


def initialize_workspace() -> list[Path]:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    created: list[Path] = []
    for path, default in (
        (PROFILE_PATH, DEFAULT_PROFILE),
        (ANSWERS_PATH, DEFAULT_ANSWERS),
        (PENDING_QUESTIONS_PATH, DEFAULT_PENDING),
        (RESUME_PATH, DEFAULT_RESUME),
        (SESSION_LOG_PATH, DEFAULT_SESSION_LOG),
        (JOB_HISTORY_PATH, DEFAULT_JOB_HISTORY),
    ):
        if not path.exists():
            write_json(path, default)
            created.append(path)
    return created


def set_resume(resume_path: str) -> None:
    data = read_json(RESUME_PATH, DEFAULT_RESUME)
    data["resume_path"] = str(Path(resume_path).expanduser())
    write_json(RESUME_PATH, data)


def load_profile() -> dict:
    return read_json(PROFILE_PATH, DEFAULT_PROFILE)


def save_profile(profile: dict) -> None:
    write_json(PROFILE_PATH, profile)


def load_answers() -> dict:
    return read_json(ANSWERS_PATH, DEFAULT_ANSWERS)


def save_answers(answers: dict) -> None:
    write_json(ANSWERS_PATH, answers)


def load_resume() -> dict:
    return read_json(RESUME_PATH, DEFAULT_RESUME)


def load_job_history() -> dict:
    return read_json(JOB_HISTORY_PATH, DEFAULT_JOB_HISTORY)


def _job_history_key(job: JobPosting) -> str:
    return "|".join(
        [
            job.id.strip().lower(),
            job.url.strip().lower(),
            job.title.strip().lower(),
            job.company.strip().lower(),
        ]
    )


def clear_job_history() -> dict:
    data = {"jobs": []}
    write_json(JOB_HISTORY_PATH, data)
    return data


def remove_job_history(job_id: str) -> dict:
    history = load_job_history()
    jobs = history.get("jobs", [])
    remaining = [item for item in jobs if str(item.get("job_id")) != str(job_id)]
    removed = len(jobs) - len(remaining)
    output = {"removed": removed, "jobs": remaining}
    write_json(JOB_HISTORY_PATH, {"jobs": remaining})
    return output


def export_intake_template() -> dict:
    template = {
        "candidate": DEFAULT_PROFILE.get("candidate", {}),
        "preferences": DEFAULT_PROFILE.get("preferences", {}),
        "restricted_companies": DEFAULT_PROFILE.get("restricted_companies", []),
        "answers": DEFAULT_ANSWERS,
        "resume_path": "",
    }
    write_json(INTAKE_TEMPLATE_PATH, template)
    return template


def import_intake_bundle(bundle_path: Path) -> dict:
    initialize_workspace()
    bundle = read_json(bundle_path, {})
    profile = load_profile()
    answers = load_answers()

    candidate_bundle = bundle.get("candidate", {})
    if isinstance(candidate_bundle, dict):
        profile["candidate"] = {
            **profile.get("candidate", {}),
            **{key: value for key, value in candidate_bundle.items() if value is not None},
        }

    preferences_bundle = bundle.get("preferences", {})
    if isinstance(preferences_bundle, dict):
        profile["preferences"] = {
            **profile.get("preferences", {}),
            **{key: value for key, value in preferences_bundle.items() if value is not None},
        }

    restricted_bundle = bundle.get("restricted_companies")
    if isinstance(restricted_bundle, list):
        profile["restricted_companies"] = restricted_bundle

    answers_bundle = bundle.get("answers", {})
    if isinstance(answers_bundle, dict):
        answers = {
            **answers,
            **{str(key).strip().lower(): value for key, value in answers_bundle.items() if value is not None},
        }

    resume_path = str(bundle.get("resume_path", "")).strip()
    if resume_path:
        set_resume(resume_path)

    save_profile(profile)
    save_answers(answers)
    remaining_pending = reconcile_pending_questions()
    export_browser_profile()

    result = {
        "imported_candidate_fields": sorted(candidate_bundle.keys()) if isinstance(candidate_bundle, dict) else [],
        "imported_preference_fields": sorted(preferences_bundle.keys()) if isinstance(preferences_bundle, dict) else [],
        "imported_answer_fields": sorted(
            [str(key).strip().lower() for key in answers_bundle.keys()]
        ) if isinstance(answers_bundle, dict) else [],
        "restricted_companies_count": len(profile.get("restricted_companies", [])),
        "resume_path": load_resume().get("resume_path", ""),
        "remaining_pending_questions": remaining_pending,
    }
    return result


def mark_job_history(job_id: str, status: str, note: str = "") -> dict:
    review = read_json(REVIEW_OUTPUT_PATH, {"jobs": []})
    selected = None
    for item in review.get("jobs", []):
        job = item.get("job", {})
        if str(job.get("id")) == str(job_id):
            selected = job
            break

    if selected is None:
        raise ValueError(f"Job id not found in review output: {job_id}")

    history = load_job_history()
    jobs = history.setdefault("jobs", [])
    posting = JobPosting(**selected)
    history_key = _job_history_key(posting)
    entry = {
        "job_id": posting.id,
        "history_key": history_key,
        "title": posting.title,
        "company": posting.company,
        "url": posting.url,
        "status": status,
        "note": note,
    }

    updated = False
    for index, item in enumerate(jobs):
        if item.get("history_key") == history_key:
            jobs[index] = entry
            updated = True
            break
    if not updated:
        jobs.append(entry)

    write_json(JOB_HISTORY_PATH, history)
    return entry


def load_jobs(job_file: Path) -> list[JobPosting]:
    suffix = job_file.suffix.lower()
    if suffix == ".json":
        raw_jobs = read_json(job_file, [])
    elif suffix == ".jsonl":
        raw_jobs = [
            json.loads(line)
            for line in job_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    elif suffix == ".csv":
        with job_file.open("r", encoding="utf-8-sig", newline="") as handle:
            raw_jobs = list(csv.DictReader(handle))
    else:
        raise ValueError(f"Unsupported job file format: {job_file.suffix}")

    jobs: list[JobPosting] = []
    seen: set[str] = set()
    for index, item in enumerate(raw_jobs, start=1):
        job = _job_from_dict(item, index)
        dedupe_key = "|".join(
            [
                job.id.strip().lower(),
                job.url.strip().lower(),
                job.title.strip().lower(),
                job.company.strip().lower(),
            ]
        )
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        jobs.append(job)
    return jobs


def review_jobs(
    job_file: Path,
    limit: int | None = None,
    include_handled: bool = False,
    allow_external: bool = False,
) -> dict:
    profile = copy.deepcopy(load_profile())
    if allow_external:
        profile.setdefault("preferences", {})["easy_apply_only"] = False
    jobs = load_jobs(job_file)
    handled_keys = {
        item.get("history_key", "")
        for item in load_job_history().get("jobs", [])
    }
    reviewed = []
    for job in jobs:
        if not include_handled and _job_history_key(job) in handled_keys:
            continue
        result = evaluate_job(job, profile)
        reviewed.append(
            {
                "job": job.__dict__,
                "eligible": result.eligible,
                "score": result.score,
                "reasons": result.reasons,
                "blockers": result.blockers,
                "summary": result.summary,
                "fit_details": {
                    "salary_floor": result.extracted_salary_floor,
                    "salary_currency": result.extracted_salary_currency,
                    "experience_years": result.extracted_experience_years,
                    "matched_required_keywords": result.matched_required_keywords,
                    "missing_required_keywords": result.missing_required_keywords,
                    "matched_preferred_keywords": result.matched_preferred_keywords,
                    "matched_target_description_keywords": result.matched_target_description_keywords,
                },
            }
        )

    reviewed.sort(key=lambda item: (item["eligible"], item["score"]), reverse=True)
    effective_limit = limit or int(profile.get("preferences", {}).get("daily_review_limit", 25) or 25)
    shortlisted = reviewed[:effective_limit] if effective_limit > 0 else reviewed
    output = {
        "total_jobs": len(reviewed),
        "eligible_jobs": sum(1 for item in reviewed if item["eligible"]),
        "easy_apply_jobs": sum(
            1 for item in reviewed if item.get("job", {}).get("easy_apply", False)
        ),
        "external_jobs": sum(
            1 for item in reviewed if not item.get("job", {}).get("easy_apply", False)
        ),
        "review_limit": effective_limit,
        "include_handled": include_handled,
        "allow_external": allow_external,
        "jobs": shortlisted,
    }
    write_json(REVIEW_OUTPUT_PATH, output)
    return output


def run_jobhunt(
    provider: str = "remoteok",
    pages: int = 3,
    limit: int | None = None,
    allow_external: bool = False,
    remote_only: bool = False,
    open_outputs: bool = False,
) -> dict:
    initialize_workspace()
    profile = load_profile()
    jobs = fetch_jobs(
        provider=provider,
        profile=profile,
        pages=pages,
        remote_only=remote_only,
    )
    write_json(FETCHED_JOBS_PATH, serialize_jobs(jobs))

    review = review_jobs(
        FETCHED_JOBS_PATH,
        limit=limit,
        include_handled=False,
        allow_external=allow_external,
    )
    session = create_session_plan(limit=limit)
    shortlist = export_shortlist_for_browser(limit=limit)
    export_browser_profile()
    extension_profile = Path("browser_assistant") / "data" / "profile.json"
    if extension_profile.parent.exists():
        shutil.copyfile(BROWSER_EXPORT_PATH, extension_profile)

    export_dashboard()
    export_dashboard_html()
    insights = export_review_insights()
    linkedin_urls = build_linkedin_search_urls(profile)
    easy_apply_only = bool(profile.get("preferences", {}).get("easy_apply_only", True))
    imported_easy_apply_jobs = review.get("easy_apply_jobs", 0)
    source_mismatch = (
        easy_apply_only
        and not allow_external
        and imported_easy_apply_jobs == 0
        and len(jobs) > 0
    )

    report = {
        "provider": provider,
        "fetched_jobs": len(jobs),
        "reviewed_jobs": review.get("total_jobs", 0),
        "eligible_jobs": review.get("eligible_jobs", 0),
        "imported_easy_apply_jobs": imported_easy_apply_jobs,
        "imported_external_jobs": review.get("external_jobs", 0),
        "session_jobs": len(session.get("jobs", [])),
        "shortlist_jobs": shortlist.get("count", 0),
        "allow_external": allow_external,
        "linkedin_searches_opened": len(linkedin_urls) if open_outputs else 0,
        "linkedin_easy_apply_searches": linkedin_urls,
        "top_blockers": insights.get("top_blockers", []),
        "status": "linkedin_searches_ready" if source_mismatch else "review_complete",
        "notice": (
            f"{provider} supplied external listings only. They cannot enter an Easy Apply session. "
            "The LinkedIn Easy Apply searches were opened separately, but LinkedIn results are not "
            "imported into the local dashboard."
            if source_mismatch
            else ""
        ),
        "dashboard_path": str(DASHBOARD_HTML_PATH),
        "browser_profile_path": str(extension_profile),
    }
    write_json(RUN_REPORT_PATH, report)

    if open_outputs:
        for url in linkedin_urls:
            webbrowser.open_new_tab(url)
        webbrowser.open_new_tab(DASHBOARD_HTML_PATH.resolve().as_uri())

    return report


def record_pending_question(question: str) -> None:
    data = read_json(PENDING_QUESTIONS_PATH, DEFAULT_PENDING)
    questions = data.setdefault("questions", [])
    if question not in questions:
        questions.append(question)
    write_json(PENDING_QUESTIONS_PATH, data)


def answer_question(question: str, answer: str) -> None:
    normalized = question.strip().lower()
    answers = load_answers()
    answers[normalized] = answer
    save_answers(answers)

    pending = read_json(PENDING_QUESTIONS_PATH, DEFAULT_PENDING)
    pending["questions"] = [
        item for item in pending.get("questions", []) if item.strip().lower() != normalized
    ]
    write_json(PENDING_QUESTIONS_PATH, pending)


def load_pending_questions() -> list[str]:
    data = read_json(PENDING_QUESTIONS_PATH, DEFAULT_PENDING)
    return list(data.get("questions", []))


def reconcile_pending_questions() -> list[str]:
    pending = load_pending_questions()
    if not pending:
        return []

    profile = load_profile()
    candidate = profile.get("candidate", {})
    remaining: list[str] = []
    for question in pending:
        normalized = question.strip().lower()
        if normalized in candidate and str(candidate.get(normalized, "")).strip():
            continue
        if find_answer(normalized) is not None:
            continue
        remaining.append(question)

    write_json(PENDING_QUESTIONS_PATH, {"questions": remaining})
    return remaining


def find_answer(question: str) -> str | None:
    normalized = question.strip().lower()
    answers = load_answers()
    if normalized in answers and str(answers[normalized]).strip():
        return answers[normalized]

    for key, value in answers.items():
        if key in normalized and str(value).strip():
            return value
    return None


def build_application_packet(job_id: str) -> dict:
    review = read_json(REVIEW_OUTPUT_PATH, {"jobs": []})
    jobs = review.get("jobs", [])
    selected = None
    for item in jobs:
        job = item.get("job", {})
        if str(job.get("id")) == str(job_id):
            selected = item
            break

    if selected is None:
        raise ValueError(f"Job id not found in review output: {job_id}")

    profile = load_profile()
    answers = load_answers()
    resume = load_resume()

    suggested_questions = [
        "name",
        "email",
        "phone",
        "location",
        "work authorization",
        "require visa sponsorship",
        "notice period",
        "expected salary",
    ]

    resolved_answers = {}
    missing_questions = []
    candidate = profile.get("candidate", {})
    for question in suggested_questions:
        if question in candidate and str(candidate[question]).strip():
            resolved_answers[question] = candidate[question]
            continue

        answer = find_answer(question)
        if answer is None:
            missing_questions.append(question)
            record_pending_question(question)
        else:
            resolved_answers[question] = answer

    packet = {
        "job": selected.get("job", {}),
        "eligible": selected.get("eligible", False),
        "score": selected.get("score", 0),
        "summary": selected.get("summary", ""),
        "fit_details": selected.get("fit_details", {}),
        "fit_analysis": explain_job_fit(
            JobPosting(**selected.get("job", {})),
            profile,
            selected,
        ),
        "resume_path": resume.get("resume_path", ""),
        "candidate": candidate,
        "answers": resolved_answers,
        "missing_questions": missing_questions,
        "restricted_companies": profile.get("restricted_companies", []),
    }
    write_json(APPLICATION_PACKET_PATH, packet)
    return packet


def create_session_plan(limit: int | None = None) -> dict:
    review = read_json(REVIEW_OUTPUT_PATH, {"jobs": []})
    profile = load_profile()
    preferences = profile.get("preferences", {})
    session_limit = limit or int(preferences.get("daily_review_limit", 25) or 25)
    eligible_jobs = [item for item in review.get("jobs", []) if item.get("eligible")]
    selected_jobs = eligible_jobs[:session_limit] if session_limit > 0 else eligible_jobs

    plan_jobs = []
    for order, item in enumerate(selected_jobs, start=1):
        job = item.get("job", {})
        plan_jobs.append(
            {
                "order": order,
                "job_id": job.get("id", ""),
                "title": job.get("title", ""),
                "company": job.get("company", ""),
                "url": job.get("url", ""),
                "score": item.get("score", 0),
                "status": "queued",
                "fit_details": item.get("fit_details", {}),
                "missing_questions": [],
            }
        )

    output = {
        "session_limit": session_limit,
        "eligible_jobs_considered": len(eligible_jobs),
        "jobs": plan_jobs,
    }
    write_json(SESSION_PLAN_PATH, output)
    return output


def update_session_job(job_id: str, status: str, note: str = "") -> dict:
    session = read_json(SESSION_PLAN_PATH, {"jobs": []})
    updated = None
    for item in session.get("jobs", []):
        if str(item.get("job_id")) == str(job_id):
            item["status"] = status
            if note:
                item["note"] = note
            packet = build_application_packet(job_id)
            item["missing_questions"] = packet.get("missing_questions", [])
            updated = item
            break

    if updated is None:
        raise ValueError(f"Job id not found in session plan: {job_id}")

    write_json(SESSION_PLAN_PATH, session)
    if status.strip().lower() in {"applied", "skipped", "rejected"}:
        mark_job_history(job_id, status=status, note=note)
    log_session_event(job_id=job_id, status=status, note=note)
    return updated


def log_session_event(job_id: str, status: str, note: str = "") -> dict:
    log = read_json(SESSION_LOG_PATH, DEFAULT_SESSION_LOG)
    events = log.setdefault("events", [])
    event = {
        "job_id": job_id,
        "status": status,
        "note": note,
    }
    events.append(event)
    write_json(SESSION_LOG_PATH, log)
    return event


def load_session_plan() -> dict:
    return read_json(SESSION_PLAN_PATH, {"jobs": []})


def load_session_log() -> dict:
    return read_json(SESSION_LOG_PATH, DEFAULT_SESSION_LOG)


def export_browser_profile() -> dict:
    profile = load_profile()
    resume = load_resume()
    answers = load_answers()

    payload = DEFAULT_BROWSER_PROFILE.copy()
    payload["candidate"] = profile.get("candidate", {})
    payload["resume_path"] = resume.get("resume_path", "")
    payload["answers"] = answers
    payload["restricted_companies"] = profile.get("restricted_companies", [])
    payload["shortlisted_jobs"] = read_json(SHORTLIST_EXPORT_PATH, {"jobs": []}).get("jobs", [])
    payload["session_jobs"] = load_session_plan().get("jobs", [])
    write_json(BROWSER_EXPORT_PATH, payload)
    return payload


def export_shortlist_for_browser(limit: int | None = None) -> dict:
    review = read_json(REVIEW_OUTPUT_PATH, {"jobs": []})
    jobs = review.get("jobs", [])
    eligible_jobs = [item for item in jobs if item.get("eligible")]
    if limit is not None and limit > 0:
        eligible_jobs = eligible_jobs[:limit]

    shortlist = []
    for item in eligible_jobs:
        job = item.get("job", {})
        shortlist.append(
            {
                "id": job.get("id", ""),
                "title": job.get("title", ""),
                "company": job.get("company", ""),
                "url": job.get("url", ""),
                "summary": item.get("summary", ""),
                "score": item.get("score", 0),
                "fit_details": item.get("fit_details", {}),
            }
        )

    output = {
        "count": len(shortlist),
        "jobs": shortlist,
    }
    write_json(SHORTLIST_EXPORT_PATH, output)
    return output


def export_fit_report(job_id: str) -> dict:
    review = read_json(REVIEW_OUTPUT_PATH, {"jobs": []})
    profile = load_profile()
    selected = None
    for item in review.get("jobs", []):
        if str(item.get("job", {}).get("id")) == str(job_id):
            selected = item
            break

    if selected is None:
        raise ValueError(f"Job id not found in review output: {job_id}")

    job = JobPosting(**selected.get("job", {}))
    report = explain_job_fit(job, profile, selected)
    payload = {
        "job_id": job_id,
        "report": report,
    }
    write_json(FIT_REPORT_PATH, payload)
    return payload


def export_review_insights() -> dict:
    review = read_json(REVIEW_OUTPUT_PATH, {"jobs": []})
    profile = load_profile()
    insights = build_review_insights(review, profile)
    write_json(REVIEW_INSIGHTS_PATH, insights)
    return insights


def export_readiness_report() -> dict:
    profile = load_profile()
    candidate = profile.get("candidate", {})
    preferences = profile.get("preferences", {})
    answers = load_answers()
    resume = load_resume()
    pending_questions = load_pending_questions()
    review = read_json(REVIEW_OUTPUT_PATH, {"jobs": []})
    session = load_session_plan()

    candidate_required = ["name", "email", "phone", "location"]
    candidate_missing = [field for field in candidate_required if not str(candidate.get(field, "")).strip()]

    recommended_answer_keys = [
        "work authorization",
        "require visa sponsorship",
        "notice period",
        "linkedin profile",
        "expected salary",
    ]
    missing_answers = [
        key for key in recommended_answer_keys if not str(answers.get(key, "")).strip()
    ]

    preference_warnings: list[str] = []
    if not preferences.get("target_titles"):
        preference_warnings.append("Target titles are empty.")
    if not preferences.get("required_keywords"):
        preference_warnings.append("Required keywords are empty.")
    if not preferences.get("locations"):
        preference_warnings.append("Location preferences are empty.")
    if not profile.get("restricted_companies"):
        preference_warnings.append("Restricted companies list is empty.")

    readiness_score = 100
    readiness_score -= len(candidate_missing) * 10
    readiness_score -= len(missing_answers) * 6
    readiness_score -= len(pending_questions) * 3
    readiness_score -= len(preference_warnings) * 8
    if not str(resume.get("resume_path", "")).strip():
        readiness_score -= 20
    readiness_score = max(0, readiness_score)

    ready_to_review = readiness_score >= 60
    ready_to_apply = readiness_score >= 75 and len(pending_questions) <= 3 and not candidate_missing

    actions: list[str] = []
    if not str(resume.get("resume_path", "")).strip():
        actions.append("Set a resume path before starting an application session.")
    if candidate_missing:
        actions.append(f"Complete candidate fields: {', '.join(candidate_missing)}.")
    if missing_answers:
        actions.append(f"Fill recommended saved answers: {', '.join(missing_answers)}.")
    if pending_questions:
        actions.append("Review pending application questions to reduce skipped forms.")
    if not review.get("jobs"):
        actions.append("Run a review pass on a job list before creating a session.")
    if review.get("jobs") and not session.get("jobs"):
        actions.append("Create a session from eligible reviewed jobs before starting a batch.")
    if not actions:
        actions.append("Profile looks ready for a reviewed application session.")

    report = {
        "readiness_score": readiness_score,
        "ready_to_review": ready_to_review,
        "ready_to_apply": ready_to_apply,
        "resume_configured": bool(str(resume.get("resume_path", "")).strip()),
        "candidate_missing_fields": candidate_missing,
        "missing_saved_answers": missing_answers,
        "pending_questions": pending_questions,
        "preference_warnings": preference_warnings,
        "review_snapshot": {
            "review_total": review.get("total_jobs", 0),
            "review_eligible": review.get("eligible_jobs", 0),
            "session_jobs": len(session.get("jobs", [])),
        },
        "actions": actions,
    }
    write_json(READINESS_REPORT_PATH, report)
    return report


def export_dashboard() -> dict:
    profile = load_profile()
    review = read_json(REVIEW_OUTPUT_PATH, {"jobs": []})
    session = load_session_plan()
    session_log = load_session_log()
    job_history = load_job_history()
    pending_questions = load_pending_questions()
    answers = load_answers()
    insights = build_review_insights(review, profile)
    readiness = export_readiness_report()

    eligible_jobs = [item for item in review.get("jobs", []) if item.get("eligible")]
    blocked_jobs = [item for item in review.get("jobs", []) if not item.get("eligible")]
    answered_count = sum(1 for value in answers.values() if str(value).strip())

    dashboard = {
        "candidate": profile.get("candidate", {}),
        "preferences": profile.get("preferences", {}),
        "restricted_companies": profile.get("restricted_companies", []),
        "resume": load_resume(),
        "summary": {
            "review_total": review.get("total_jobs", 0),
            "review_eligible": review.get("eligible_jobs", 0),
            "imported_easy_apply_jobs": review.get("easy_apply_jobs", 0),
            "imported_external_jobs": review.get("external_jobs", 0),
            "linkedin_searches": len(build_linkedin_search_urls(profile)),
            "session_jobs": len(session.get("jobs", [])),
            "session_events": len(session_log.get("events", [])),
            "handled_jobs": len(job_history.get("jobs", [])),
            "answered_questions": answered_count,
            "pending_questions": len(pending_questions),
        },
        "top_eligible_jobs": eligible_jobs[:5],
        "top_blocked_jobs": blocked_jobs[:5],
        "session": session,
        "session_log": session_log,
        "job_history": job_history,
        "pending_questions": pending_questions,
        "review_insights": insights,
        "readiness": readiness,
    }
    write_json(DASHBOARD_PATH, dashboard)
    return dashboard


def export_dashboard_html() -> str:
    dashboard = export_dashboard()
    summary = dashboard.get("summary", {})
    insights = dashboard.get("review_insights", {})
    session_jobs = dashboard.get("session", {}).get("jobs", [])
    pending_questions = dashboard.get("pending_questions", [])
    top_jobs = dashboard.get("top_eligible_jobs", [])
    top_blockers = insights.get("top_blockers", [])

    def render_job_cards() -> str:
        cards = []
        for item in top_jobs:
            job = item.get("job", {})
            cards.append(
                f"""
                <article class="card">
                  <h3>{job.get("title", "")}</h3>
                  <p class="meta">{job.get("company", "")} | Score {item.get("score", 0)}</p>
                  <p>{item.get("summary", "")}</p>
                </article>
                """
            )
        return "\n".join(cards) or '<p class="empty">No eligible jobs in the current review.</p>'

    def render_session_rows() -> str:
        rows = []
        for item in session_jobs:
            rows.append(
                f"""
                <tr>
                  <td>{item.get("order", "")}</td>
                  <td>{item.get("title", "")}</td>
                  <td>{item.get("company", "")}</td>
                  <td>{item.get("status", "")}</td>
                  <td>{", ".join(item.get("missing_questions", [])) or "-"}</td>
                </tr>
                """
            )
        return "\n".join(rows) or '<tr><td colspan="5">No session jobs yet.</td></tr>'

    def render_blockers() -> str:
        items = []
        for blocker in top_blockers:
            items.append(f'<li>{blocker.get("reason", "")} ({blocker.get("count", 0)})</li>')
        return "\n".join(items) or "<li>No blockers recorded.</li>"

    def render_pending() -> str:
        items = [f"<li>{question}</li>" for question in pending_questions]
        return "\n".join(items) or "<li>No pending questions.</li>"

    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>JobHunt Dashboard</title>
  <style>
    :root {{
      --bg: #f4efe7;
      --ink: #1e2a36;
      --panel: #fffdf8;
      --line: #d7c8b4;
      --accent: #145c52;
      --accent-soft: #d8eee8;
      --warn: #8a3b2e;
      --warn-soft: #f7dfd8;
    }}
    body {{
      margin: 0;
      font-family: Georgia, "Times New Roman", serif;
      background: radial-gradient(circle at top, #fffaf0 0%, var(--bg) 55%, #eadfce 100%);
      color: var(--ink);
    }}
    main {{
      max-width: 1100px;
      margin: 0 auto;
      padding: 32px 20px 48px;
    }}
    .hero {{
      display: grid;
      gap: 18px;
      margin-bottom: 28px;
    }}
    .hero h1 {{
      margin: 0;
      font-size: clamp(2rem, 5vw, 3.5rem);
      line-height: 0.95;
    }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
      gap: 14px;
      margin: 18px 0 0;
    }}
    .stat, .panel, .card {{
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 18px;
      box-shadow: 0 10px 24px rgba(30, 42, 54, 0.08);
    }}
    .stat {{
      padding: 16px;
    }}
    .stat strong {{
      display: block;
      font-size: 1.8rem;
      color: var(--accent);
    }}
    .layout {{
      display: grid;
      gap: 18px;
      grid-template-columns: 1.2fr 0.8fr;
      align-items: start;
    }}
    .panel {{
      padding: 18px;
    }}
    .cards {{
      display: grid;
      gap: 12px;
    }}
    .card {{
      padding: 16px;
    }}
    .meta {{
      color: #5d6b78;
      font-size: 0.95rem;
    }}
    ul {{
      margin: 0;
      padding-left: 18px;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 0.95rem;
    }}
    th, td {{
      text-align: left;
      padding: 10px 8px;
      border-bottom: 1px solid var(--line);
      vertical-align: top;
    }}
    .empty {{
      color: #6e7a86;
    }}
    .note {{
      background: var(--accent-soft);
      color: var(--accent);
      padding: 10px 12px;
      border-radius: 12px;
    }}
    .warn {{
      background: var(--warn-soft);
      color: var(--warn);
      padding: 10px 12px;
      border-radius: 12px;
    }}
    @media (max-width: 820px) {{
      .layout {{
        grid-template-columns: 1fr;
      }}
    }}
  </style>
</head>
<body>
  <main>
    <section class="hero">
      <div>
        <p class="meta">JobHunt Assistant Dashboard</p>
        <h1>Review, session, and question status in one place.</h1>
      </div>
      <div class="grid">
        <div class="stat"><strong>{summary.get("review_total", 0)}</strong><span>Reviewed provider jobs</span></div>
        <div class="stat"><strong>{summary.get("imported_easy_apply_jobs", 0)}</strong><span>Imported Easy Apply jobs</span></div>
        <div class="stat"><strong>{summary.get("linkedin_searches", 0)}</strong><span>LinkedIn searches</span></div>
        <div class="stat"><strong>{summary.get("session_jobs", 0)}</strong><span>Session jobs</span></div>
      </div>
    </section>
    <section class="layout">
      <div class="panel">
        <h2>Top Eligible Jobs</h2>
        <div class="cards">
          {render_job_cards()}
        </div>
      </div>
      <div class="panel">
        <h2>Review Insights</h2>
        <div class="note">{" ".join(insights.get("suggestions", [])) or "No review insights yet."}</div>
        <h3>Top Blockers</h3>
        <ul>{render_blockers()}</ul>
        <h3>Restricted Companies</h3>
        <div class="warn">{", ".join(dashboard.get("restricted_companies", [])) or "None configured."}</div>
      </div>
    </section>
    <section class="panel">
      <h2>Session Queue</h2>
      <table>
        <thead>
          <tr>
            <th>#</th>
            <th>Role</th>
            <th>Company</th>
            <th>Status</th>
            <th>Missing Questions</th>
          </tr>
        </thead>
        <tbody>
          {render_session_rows()}
        </tbody>
      </table>
    </section>
    <section class="layout">
      <div class="panel">
        <h2>Pending Questions</h2>
        <ul>{render_pending()}</ul>
      </div>
      <div class="panel">
        <h2>Candidate Snapshot</h2>
        <p><strong>Name:</strong> {dashboard.get("candidate", {}).get("name", "") or "-"}</p>
        <p><strong>Email:</strong> {dashboard.get("candidate", {}).get("email", "") or "-"}</p>
        <p><strong>Location:</strong> {dashboard.get("candidate", {}).get("location", "") or "-"}</p>
        <p><strong>Resume:</strong> {dashboard.get("resume", {}).get("resume_path", "") or "-"}</p>
      </div>
    </section>
  </main>
</body>
</html>
"""
    write_text(DASHBOARD_HTML_PATH, html)
    return html


def export_questionnaire_template() -> dict:
    candidate = load_profile().get("candidate", {})
    answers = load_answers()
    pending = load_pending_questions()
    template = {
        "candidate_snapshot": candidate,
        "known_answers": answers,
        "pending_questions": pending,
        "recommended_questions": [
            "Full legal name",
            "Email",
            "Phone",
            "Current location",
            "Work authorization",
            "Visa sponsorship required",
            "Current employer",
            "Notice period",
            "LinkedIn profile",
            "GitHub profile",
            "Portfolio URL",
            "Expected salary",
            "Years of experience in Python",
            "Years of experience in SQL",
            "Years of experience in Spark",
        ],
    }
    output_path = APP_DIR / "questionnaire_template.json"
    write_json(output_path, template)
    return template


def run_onboarding(resume_path: str | None = None) -> dict:
    initialize_workspace()
    profile = load_profile()
    answers = load_answers()

    candidate = profile.setdefault("candidate", {})
    preferences = profile.setdefault("preferences", {})

    print("JobHunt Assistant setup")
    print("Press Enter to keep any existing value.\n")

    def prompt(message: str, current: str = "") -> str:
        suffix = f" [{current}]" if current else ""
        return input(f"{message}{suffix}: ").strip()

    candidate["name"] = prompt("Full name", str(candidate.get("name", ""))) or candidate.get("name", "")
    candidate["email"] = prompt("Email", str(candidate.get("email", ""))) or candidate.get("email", "")
    candidate["phone"] = prompt("Phone", str(candidate.get("phone", ""))) or candidate.get("phone", "")
    candidate["location"] = prompt("Location", str(candidate.get("location", ""))) or candidate.get("location", "")

    years_value = prompt(
        "Total years of experience",
        str(candidate.get("years_experience_total", 0)),
    )
    if years_value:
        try:
            candidate["years_experience_total"] = int(years_value)
        except ValueError:
            pass

    titles_value = prompt(
        "Target job titles (comma separated)",
        ", ".join(preferences.get("target_titles", [])),
    )
    if titles_value:
        preferences["target_titles"] = [item.strip() for item in titles_value.split(",") if item.strip()]

    required_value = prompt(
        "Required keywords (comma separated)",
        ", ".join(preferences.get("required_keywords", [])),
    )
    if required_value:
        preferences["required_keywords"] = [
            item.strip().lower() for item in required_value.split(",") if item.strip()
        ]

    preferred_value = prompt(
        "Preferred keywords (comma separated)",
        ", ".join(preferences.get("preferred_keywords", [])),
    )
    if preferred_value:
        preferences["preferred_keywords"] = [
            item.strip().lower() for item in preferred_value.split(",") if item.strip()
        ]

    restricted_value = prompt(
        "Restricted companies (comma separated)",
        ", ".join(profile.get("restricted_companies", [])),
    )
    if restricted_value:
        profile["restricted_companies"] = [
            item.strip() for item in restricted_value.split(",") if item.strip()
        ]

    salary_value = prompt(
        "Minimum salary",
        str(preferences.get("minimum_salary", 0)),
    )
    if salary_value:
        try:
            preferences["minimum_salary"] = int(salary_value)
            answers["expected salary"] = str(preferences["minimum_salary"])
        except ValueError:
            pass

    salary_currency_value = prompt(
        "Minimum salary currency (for example INR or USD)",
        str(preferences.get("minimum_salary_currency", "")),
    )
    if salary_currency_value:
        preferences["minimum_salary_currency"] = salary_currency_value.upper()

    resume_current = load_resume().get("resume_path", "")
    resume_value = resume_path or prompt("Resume path", resume_current)
    if resume_value:
        set_resume(resume_value)

    save_profile(profile)
    save_answers(answers)
    export_browser_profile()
    return {
        "profile": profile,
        "resume_path": load_resume().get("resume_path", ""),
    }


def import_external_profile(
    profile_path: str | None = None,
    answers_path: str | None = None,
) -> dict:
    """Import profile.json and/or answers.json from external paths into .jobhunt/."""
    initialize_workspace()
    result: dict = {"imported": []}

    if profile_path:
        ext_profile = read_json(Path(profile_path), {})
        if ext_profile:
            current = load_profile()
            # Merge candidate
            if "candidate" in ext_profile:
                current["candidate"] = {
                    **current.get("candidate", {}),
                    **{k: v for k, v in ext_profile["candidate"].items() if v is not None},
                }
            # Merge preferences
            if "preferences" in ext_profile:
                current["preferences"] = {
                    **current.get("preferences", {}),
                    **{k: v for k, v in ext_profile["preferences"].items() if v is not None},
                }
            # Replace restricted companies
            if "restricted_companies" in ext_profile:
                current["restricted_companies"] = ext_profile["restricted_companies"]
            save_profile(current)
            result["imported"].append("profile")
            result["profile"] = current

    if answers_path:
        ext_answers = read_json(Path(answers_path), {})
        if ext_answers:
            current_answers = load_answers()
            for key, value in ext_answers.items():
                normalized = key.strip().lower()
                if value is not None and str(value).strip():
                    current_answers[normalized] = str(value)
            save_answers(current_answers)
            result["imported"].append("answers")
            result["answers_count"] = len(current_answers)

    export_browser_profile()
    return result


def run_auto_apply(
    min_daily: int = 80,
    max_daily: int = 100,
    chrome_profile_dir: str | None = None,
    resume_path: str = "",
) -> dict:
    """Run supervised LinkedIn Easy Apply preparation."""
    import logging

    if min_daily < 1 or max_daily < min_daily or max_daily > 100:
        return {
            "error": "Session limits must satisfy 1 <= min_daily <= max_daily <= 100."
        }

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    initialize_workspace()
    profile = load_profile()
    answers = load_answers()

    if not resume_path:
        resume_path = load_resume().get("resume_path", "")

    # Validate profile
    prefs = profile.get("preferences", {})
    titles = prefs.get("target_titles", [])
    if not titles:
        return {"error": "No target_titles configured in profile. Run 'onboard' or 'import-profile' first."}

    restricted = profile.get("restricted_companies", [])
    print(f"\nJobHunt Supervised Easy Apply")
    print(f"============================")
    print(f"Target roles: {', '.join(titles)}")
    print(f"Restricted companies: {', '.join(restricted) if restricted else 'none'}")
    print(f"Resume: {resume_path or 'not set'}")
    print(f"Session limit: {min_daily}-{max_daily} user-confirmed submissions")
    print("Final review and submission always remain under your control.")
    print()

    from .linkedin_automator import LinkedInAutomator

    automator = LinkedInAutomator(
        profile=profile,
        answers=answers,
        resume_path=resume_path,
        chrome_profile_dir=chrome_profile_dir,
        daily_min=min_daily,
        daily_max=max_daily,
    )

    try:
        try:
            stats = automator.run()
        except Exception as exc:
            from selenium.common.exceptions import WebDriverException

            if isinstance(exc, WebDriverException):
                return {
                    "error": "Chrome could not start for the supervised session.",
                    "details": str(exc).splitlines()[0],
                    "action": (
                        "Close Chrome windows using the same automation profile, "
                        "then run the command again."
                    ),
                }
            raise
    finally:
        automator.close()

    # Save new questions
    for question in set(stats.new_questions):
        record_pending_question(question)

    # Save results to file
    session_results = {
        "submitted_by_user": stats.submitted,
        "skipped": stats.skipped,
        "blocked": stats.blocked,
        "failed": stats.failed,
        "total_processed": stats.total_processed,
        "new_questions": list(set(stats.new_questions)),
        "results": [
            {
                "job_id": r.job_id,
                "title": r.title,
                "company": r.company,
                "url": r.url,
                "status": r.status,
                "reason": r.reason,
                "score": r.score,
            }
            for r in stats.results
        ],
    }
    write_json(APP_DIR / "auto_apply_session.json", session_results)
    return session_results
