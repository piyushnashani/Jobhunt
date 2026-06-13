from __future__ import annotations

import html
import json
import os
import re
from dataclasses import asdict
from typing import Any
from urllib.parse import quote_plus, urlencode
from urllib.request import Request, urlopen

from .models import JobPosting


TAG_RE = re.compile(r"<[^>]+>")
SPACE_RE = re.compile(r"\s+")


def _request_json(url: str) -> Any:
    request = Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "JobHuntAssistant/0.2",
        },
    )
    with urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def _plain_text(value: str) -> str:
    without_tags = TAG_RE.sub(" ", html.unescape(value or ""))
    return SPACE_RE.sub(" ", without_tags).strip()


def fetch_arbeitnow(pages: int = 3, remote_only: bool = False) -> list[JobPosting]:
    jobs: list[JobPosting] = []
    for page in range(1, max(1, pages) + 1):
        payload = _request_json(f"https://www.arbeitnow.com/api/job-board-api?page={page}")
        for item in payload.get("data", []):
            if remote_only and not item.get("remote", False):
                continue
            location = item.get("location", "")
            if item.get("remote", False):
                location = f"Remote - {location}" if location else "Remote"
            jobs.append(
                JobPosting(
                    id=str(item.get("slug", "")),
                    title=item.get("title", ""),
                    company=item.get("company_name", ""),
                    location=location,
                    salary_text="",
                    easy_apply=False,
                    description=_plain_text(item.get("description", "")),
                    url=item.get("url", ""),
                    source="arbeitnow",
                    application_mode="external",
                )
            )
    return jobs


def fetch_adzuna(
    profile: dict,
    pages: int = 2,
    results_per_page: int = 50,
    country: str = "us",
) -> list[JobPosting]:
    app_id = os.environ.get("ADZUNA_APP_ID", "").strip()
    app_key = os.environ.get("ADZUNA_APP_KEY", "").strip()
    if not app_id or not app_key:
        raise ValueError("ADZUNA_APP_ID and ADZUNA_APP_KEY are required for the Adzuna provider.")

    preferences = profile.get("preferences", {})
    titles = preferences.get("target_titles", [])
    query = titles[0] if titles else ""
    locations = preferences.get("locations", [])
    location = next((item for item in locations if item.lower() != "remote"), "")
    minimum_salary = int(preferences.get("minimum_salary", 0) or 0)
    minimum_salary_currency = str(preferences.get("minimum_salary_currency", "") or "").upper()

    jobs: list[JobPosting] = []
    for page in range(1, max(1, pages) + 1):
        params = {
            "app_id": app_id,
            "app_key": app_key,
            "results_per_page": min(max(results_per_page, 1), 50),
            "what": query,
            "content-type": "application/json",
        }
        if location:
            params["where"] = location
        if minimum_salary and minimum_salary_currency in {"", "USD"}:
            params["salary_min"] = minimum_salary
        url = f"https://api.adzuna.com/v1/api/jobs/{country}/search/{page}?{urlencode(params)}"
        payload = _request_json(url)
        for item in payload.get("results", []):
            salary_min = item.get("salary_min")
            salary_max = item.get("salary_max")
            salary_text = ""
            if salary_min is not None:
                salary_text = f"{int(salary_min)}"
                if salary_max is not None:
                    salary_text += f" - {int(salary_max)}"
            jobs.append(
                JobPosting(
                    id=str(item.get("id", "")),
                    title=item.get("title", ""),
                    company=item.get("company", {}).get("display_name", ""),
                    location=item.get("location", {}).get("display_name", ""),
                    salary_text=salary_text,
                    salary_currency="USD" if country == "us" else "",
                    easy_apply=False,
                    description=_plain_text(item.get("description", "")),
                    url=item.get("redirect_url", ""),
                    source="adzuna",
                    application_mode="external",
                )
            )
    return jobs


def fetch_remoteok(remote_only: bool = False) -> list[JobPosting]:
    payload = _request_json("https://remoteok.com/api")
    jobs: list[JobPosting] = []
    for item in payload:
        if not item.get("id"):
            continue
        tags = " ".join(item.get("tags", []))
        description = _plain_text(f"{item.get('description', '')} {tags}")
        salary_min = int(item.get("salary_min", 0) or 0)
        salary_max = int(item.get("salary_max", 0) or 0)
        salary_text = ""
        if salary_min:
            salary_text = str(salary_min)
            if salary_max:
                salary_text += f" - {salary_max}"
        location = item.get("location", "")
        location = f"Remote - {location}" if location else "Remote"
        jobs.append(
            JobPosting(
                id=str(item.get("id", "")),
                title=item.get("position", ""),
                company=item.get("company", ""),
                location=location,
                salary_text=salary_text,
                salary_currency="USD",
                easy_apply=False,
                description=description,
                url=item.get("url") or item.get("apply_url", ""),
                source="Remote OK",
                application_mode="external",
            )
        )
    return jobs


def fetch_jobs(provider: str, profile: dict, pages: int, remote_only: bool = False) -> list[JobPosting]:
    if provider == "remoteok":
        return fetch_remoteok(remote_only=remote_only)
    if provider == "arbeitnow":
        return fetch_arbeitnow(pages=pages, remote_only=remote_only)
    if provider == "adzuna":
        return fetch_adzuna(profile=profile, pages=pages)
    raise ValueError(f"Unsupported provider: {provider}")


def build_linkedin_search_urls(profile: dict) -> list[str]:
    preferences = profile.get("preferences", {})
    locations = preferences.get("locations", []) or [""]
    titles = preferences.get("target_titles", []) or [""]
    urls: list[str] = []
    for title in titles:
        location = locations[0] if locations else ""
        params = {
            "keywords": title,
            "location": location,
            "f_AL": "true",
            "sortBy": "DD",
        }
        urls.append(f"https://www.linkedin.com/jobs/search/?{urlencode(params, quote_via=quote_plus)}")
    return urls


def serialize_jobs(jobs: list[JobPosting]) -> list[dict]:
    return [asdict(job) for job in jobs]
