# JobHunt Assistant

`JobHunt Assistant` is a reusable Python CLI for preparing and reviewing Easy Apply style job opportunities. It helps a user:

- run an interactive first-time setup that asks for resume and job preferences
- store a resume path centrally
- define job preferences and restricted companies
- score jobs against role, salary, experience, and keyword preferences
- reuse answers to common application questions
- track unanswered questions discovered during applications
- export a browser-helper profile for in-page assistance

## Important boundary

This project intentionally does **not** implement stealthy bulk auto-submission, sleep-based detection evasion, or any workflow meant to bypass platform safeguards. Those behaviors can put user accounts at risk and may violate job platform terms.

The current design is a safer assistant:

- it filters for likely Easy Apply jobs
- it prepares application data
- it creates a review queue for the user
- it records missing answers so future applications are faster

## Quick start

1. Make sure Python is available through `py`.
2. From this folder run:

```powershell
py -m pip install -e .
```

3. Run first-time onboarding:

```powershell
py -m jobhunt_assistant.cli onboard --resume-path ".\Resume\Piyush_Prakash_Nashani__Resume___June_2026.pdf"
```

4. Start the program:

```powershell
py -m jobhunt_assistant.cli
```

With no command, the program now runs the complete search workflow: it fetches Remote OK listings, reviews them, creates a session, refreshes browser-assistant data, generates the dashboard, and opens LinkedIn Easy Apply searches based on the configured target titles.

On Windows, you can also double-click `run_jobhunt.bat` or run:

```powershell
.\run_jobhunt.bat
```

Public API results are labeled as external applications. To include those in the active session:

```powershell
py -m jobhunt_assistant.cli run --allow-external
```

To launch the supervised LinkedIn Easy Apply helper:

```powershell
py -m pip install -e .
py -m jobhunt_assistant.cli auto-apply
```

The helper searches and evaluates LinkedIn jobs, fills known fields, uploads
the configured resume, and pauses for unanswered questions. It never clicks
the final Submit button; review and submission remain manual.

For US-focused Adzuna searches, set `ADZUNA_APP_ID` and `ADZUNA_APP_KEY`, then run:

```powershell
py -m jobhunt_assistant.cli run --provider adzuna --allow-external
```

5. If you want the raw config files without prompts, you can still initialize them directly:

```powershell
py -m jobhunt_assistant.cli init
```

6. Edit the generated files in `.jobhunt/`:

- `.jobhunt/profile.json`
- `.jobhunt/answers.json`

7. Review jobs from a JSON, JSONL, or CSV file:

```powershell
py -m jobhunt_assistant.cli review-jobs .\examples\sample_jobs.json
```

## Job input format

`review-jobs` accepts `.json`, `.jsonl`, or `.csv`.

JSON array example:

```json
[
  {
    "id": "job-123",
    "title": "Senior Data Engineer",
    "company": "Example Corp",
    "location": "Remote - United States",
    "salary_text": "$130,000 - $160,000",
    "salary_currency": "USD",
    "easy_apply": true,
    "description": "Looking for Python, SQL, Spark and cloud experience.",
    "url": "https://example.com/jobs/123"
  }
]
```

You can also limit the review batch:

```powershell
py -m jobhunt_assistant.cli review-jobs .\examples\sample_jobs.csv --limit 20
```

Salary preferences are annual amounts with an explicit currency. For a minimum of 40 lakh INR:

```json
{
  "minimum_salary": 4000000,
  "minimum_salary_currency": "INR"
}
```

When a listing uses another currency, the tool reports the mismatch and does not make a false numeric comparison.

## Commands

- `run`: search jobs, review matches, create a session, refresh browser data, and open the dashboard/searches
- `run --allow-external`: include public job-board results that redirect to employer application pages
- `run --provider remoteok`: use Remote OK's API; every result retains its Remote OK source URL as required by its API terms
- `run --provider arbeitnow`: use Arbeitnow's no-key European jobs API
- `run --provider adzuna`: search Adzuna using `ADZUNA_APP_ID` and `ADZUNA_APP_KEY`
- `init`: create local config files
- `onboard [--resume-path <path>]`: interactive setup for candidate info, preferences, and resume
- `import-intake-bundle <path>`: import candidate, preferences, answers, and resume from one JSON bundle
- `set-resume <path>`: store the resume path used for applications
- `review-jobs <json-file>`: score and filter jobs
- `review-jobs <file> [--limit N] [--include-handled]`: score and filter jobs from JSON, JSONL, or CSV
- `record-question "<question>"`: save a newly discovered unanswered question
- `answer-question "<question>" "<answer>"`: save or update a reusable answer
- `list-pending`: print unanswered questions that still need user input
- `list-answers`: print the saved answer bank
- `create-session [--limit N]`: create a queued session from eligible reviewed jobs
- `update-session-job <job-id> <status> [--note "..."]`: record progress for a session job; `applied`, `skipped`, and `rejected` also sync into handled-job history
- `mark-job-history <job-id> <status> [--note "..."]`: record a handled job so future reviews can skip it
- `show-session`: print the current session plan
- `show-session-log`: print the session audit log
- `show-job-history`: print handled job history
- `build-packet <job-id>`: create an application packet with resume, candidate data, answers, and missing items
- `export-fit-report <job-id>`: export a human-readable fit report for one reviewed job
- `export-shortlist [--limit N]`: export eligible reviewed jobs for the browser helper
- `export-browser-profile`: export `.jobhunt/browser_profile.json` for the browser helper
- `export-questionnaire-template`: export `.jobhunt/questionnaire_template.json`
- `export-review-insights`: export aggregate review insights and tuning suggestions
- `export-readiness-report`: export a readiness audit for profile, answers, and session setup
- `export-intake-template`: export a reusable intake bundle template
- `export-dashboard`: export a consolidated dashboard JSON
- `export-dashboard-html`: export a local HTML dashboard
- `show-profile`: print the active profile

## Suggested workflow

1. Run `onboard` and provide the resume path.
2. Tune `.jobhunt/profile.json` for target roles, salary, locations, and restricted companies.
3. Feed jobs into `review-jobs`.
4. Use `build-packet <job-id>` for a job you want to pursue.
5. Create a working batch with `create-session --limit 20`.
6. As you work through jobs, record outcomes with `update-session-job`.
7. Mark jobs as handled with `mark-job-history`, or simply set a session job to `applied`, `skipped`, or `rejected`, so later review runs do not keep resurfacing it.
8. If a new application question appears, save it with `record-question`.
9. Later, answer it with `answer-question`.
10. Export browser data when you want in-page help:

```powershell
py -m jobhunt_assistant.cli create-session --limit 20
py -m jobhunt_assistant.cli export-shortlist --limit 20
py -m jobhunt_assistant.cli export-browser-profile
Copy-Item .jobhunt\browser_profile.json browser_assistant\data\profile.json -Force
```

11. Load the extension from `browser_assistant/`.
12. The extension can now show saved answers, reviewed match context, and current session jobs.
13. Export the questionnaire template if you want to fill in missing application answers in one place:

```powershell
py -m jobhunt_assistant.cli export-questionnaire-template
```

14. If you want a clearer explanation of one job or one review batch:

```powershell
py -m jobhunt_assistant.cli export-fit-report job-001
py -m jobhunt_assistant.cli export-review-insights
```

15. If you want one local view that combines review, session, and pending-answer state:

```powershell
py -m jobhunt_assistant.cli export-dashboard
py -m jobhunt_assistant.cli export-dashboard-html
```

This writes `.jobhunt/dashboard.json` and `.jobhunt/dashboard.html`.

16. If you want a quick "am I ready to start applying?" audit:

```powershell
py -m jobhunt_assistant.cli export-readiness-report
```

17. If you want another user to set everything up from one file:

```powershell
py -m jobhunt_assistant.cli export-intake-template
py -m jobhunt_assistant.cli import-intake-bundle .\my_bundle.json
```

## What still needs to be added

- richer browser-side field mapping for more application UIs
- optional LLM summarization through a provider chosen by the user
- importers for exported or scraped job listings, subject to platform rules
- encrypted local secrets if remote APIs are added

## Account risk factors to avoid

- submitting applications too quickly or in large unattended bursts
- automating actions specifically to imitate human behavior and avoid detection
- interacting with pages outside the visible user workflow
- reusing stale or inaccurate answers across applications
- applying to restricted employers or conflicts of interest
- ignoring captcha, MFA, consent prompts, or platform warnings
- storing resumes or personal data insecurely
