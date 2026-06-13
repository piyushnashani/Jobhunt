# Design notes

## Product direction

The assistant is intentionally designed as a preparation and decision-support tool, not an unattended mass-application bot.

## Core modules

- `profile.json`: stores candidate details, role preferences, salary floor, location targets, and restricted companies
- `answers.json`: reusable question-answer memory for common application fields
- `pending_questions.json`: captures new unanswered questions for later completion
- `resume.json`: stores the active resume path
- `application_packet.json`: stores the prep bundle for one selected job
- `fit_report.json`: stores a readable fit explanation for one selected job
- `browser_profile.json`: exports a reduced data bundle for the browser helper
- `review_insights.json`: stores aggregate review tuning insights
- `readiness_report.json`: stores a profile/session readiness audit before a work session
- `intake_template.json`: stores a reusable single-file setup template for a new user
- `job_history.json`: stores handled jobs so repeated reviews can skip duplicates
  Session outcomes like `applied`, `skipped`, and `rejected` can feed this automatically.
- `dashboard.json`: stores a consolidated operational view across review, session, and questions
- `dashboard.html`: stores a simple local report for browsing current status
- `session_plan.json`: stores the active reviewed batch for a working session
- `session_log.json`: stores session status updates and notes
- `review-jobs`: evaluates jobs and saves a ranked queue to `.jobhunt/last_review.json`
- `onboard`: guides the user through first-run setup

## Matching rules

- reject restricted companies exactly and early
- prefer Easy Apply jobs
- require target role alignment
- require mandatory keywords
- reward preferred keywords
- reject excluded keywords
- check location and salary when available
- provide a concise summary for quick review

## Safe future extensions

- browser extension that highlights eligible jobs while the user is logged in
- assisted form filling triggered by explicit user action
- optional remote LLM summarization with user-provided API credentials
- encrypted local storage for sensitive profile fields
- audit logs for every action taken in the browser

## Intentionally excluded

- captcha bypass
- anti-detection timing logic
- unattended multi-hour apply sessions
- hidden browser automation that submits applications without active user review
- platform evasion guidance
