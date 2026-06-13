from __future__ import annotations


DEFAULT_PROFILE = {
    "candidate": {
        "name": "",
        "email": "",
        "phone": "",
        "location": "",
        "years_experience_total": 0,
    },
    "preferences": {
        "target_titles": [
            "Data Engineer",
            "Senior Data Engineer",
            "Software Engineer",
        ],
        "target_description_keywords": ["data pipeline", "etl", "distributed systems"],
        "required_keywords": ["python", "sql"],
        "preferred_keywords": ["spark", "aws", "airflow"],
        "excluded_keywords": ["unpaid", "commission only"],
        "minimum_salary": 0,
        "minimum_salary_currency": "",
        "minimum_experience_years": 0,
        "locations": ["Remote", "United States"],
        "job_types": ["full-time"],
        "easy_apply_only": True,
        "daily_review_limit": 25,
    },
    "restricted_companies": [
        "Example Restricted Company",
    ],
}


DEFAULT_ANSWERS = {
    "work authorization": "Yes",
    "require visa sponsorship": "No",
    "current company": "",
    "notice period": "",
    "linkedin profile": "",
    "portfolio": "",
    "github": "",
    "years of python experience": "",
    "years of sql experience": "",
    "years of spark experience": "",
    "expected salary": "",
}


DEFAULT_PENDING = {
    "questions": []
}


DEFAULT_RESUME = {
    "resume_path": "",
}


DEFAULT_BROWSER_PROFILE = {
    "candidate": {
        "name": "",
        "email": "",
        "phone": "",
        "location": "",
    },
    "resume_path": "",
    "answers": {},
    "restricted_companies": [],
    "shortlisted_jobs": [],
}


DEFAULT_SESSION_LOG = {
    "events": []
}


DEFAULT_JOB_HISTORY = {
    "jobs": []
}
