from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .defaults import REVIEW_OUTPUT_PATH
from .services import (
    answer_question,
    build_application_packet,
    create_session_plan,
    export_dashboard,
    export_dashboard_html,
    export_browser_profile,
    export_fit_report,
    export_intake_template,
    export_readiness_report,
    export_review_insights,
    export_shortlist_for_browser,
    clear_job_history,
    import_external_profile,
    import_intake_bundle,
    initialize_workspace,
    load_answers,
    load_job_history,
    load_pending_questions,
    load_profile,
    load_session_log,
    load_session_plan,
    mark_job_history,
    remove_job_history,
    record_pending_question,
    review_jobs,
    run_auto_apply,
    run_jobhunt,
    run_onboarding,
    set_resume,
    update_session_job,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="JobHunt Assistant CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("init", help="Create default local config files")
    run_parser = subparsers.add_parser(
        "run",
        help="Search jobs, review matches, build a session, refresh browser data, and open outputs",
    )
    run_parser.add_argument("--provider", choices=["remoteok", "arbeitnow", "adzuna"], default="remoteok")
    run_parser.add_argument("--pages", type=int, default=3)
    run_parser.add_argument("--limit", type=int, default=None)
    run_parser.add_argument("--allow-external", action="store_true")
    run_parser.add_argument("--remote-only", action="store_true")
    run_parser.add_argument("--no-open", action="store_true")
    onboard_parser = subparsers.add_parser("onboard", help="Interactive first-run setup")
    onboard_parser.add_argument("--resume-path", default=None)
    intake_import_parser = subparsers.add_parser(
        "import-intake-bundle",
        help="Import candidate, preferences, answers, and resume from one JSON bundle",
    )
    intake_import_parser.add_argument("bundle_path")

    set_resume_parser = subparsers.add_parser("set-resume", help="Store a resume path")
    set_resume_parser.add_argument("resume_path")

    review_parser = subparsers.add_parser("review-jobs", help="Score jobs from a JSON file")
    review_parser.add_argument("job_file")
    review_parser.add_argument("--limit", type=int, default=None)
    review_parser.add_argument("--include-handled", action="store_true")
    review_parser.add_argument("--allow-external", action="store_true")

    record_question_parser = subparsers.add_parser(
        "record-question",
        help="Store a newly discovered application question",
    )
    record_question_parser.add_argument("question")

    answer_parser = subparsers.add_parser("answer-question", help="Save an answer for a question")
    answer_parser.add_argument("question")
    answer_parser.add_argument("answer")

    packet_parser = subparsers.add_parser(
        "build-packet",
        help="Create an application packet for a reviewed job id",
    )
    packet_parser.add_argument("job_id")
    fit_parser = subparsers.add_parser(
        "export-fit-report",
        help="Export a human-readable fit report for a reviewed job id",
    )
    fit_parser.add_argument("job_id")

    subparsers.add_parser("list-pending", help="Show unanswered questions")
    subparsers.add_parser("list-answers", help="Show saved answers")
    session_parser = subparsers.add_parser("create-session", help="Create a queued session from eligible reviewed jobs")
    session_parser.add_argument("--limit", type=int, default=None)
    update_session_parser = subparsers.add_parser("update-session-job", help="Update the status of a job in the current session")
    update_session_parser.add_argument("job_id")
    update_session_parser.add_argument("status")
    update_session_parser.add_argument("--note", default="")
    mark_history_parser = subparsers.add_parser("mark-job-history", help="Record a handled job in persistent history")
    mark_history_parser.add_argument("job_id")
    mark_history_parser.add_argument("status")
    mark_history_parser.add_argument("--note", default="")
    remove_history_parser = subparsers.add_parser("remove-job-history", help="Remove one job from handled history")
    remove_history_parser.add_argument("job_id")
    subparsers.add_parser("clear-job-history", help="Clear handled job history")
    subparsers.add_parser("show-session", help="Print the current session plan")
    subparsers.add_parser("show-session-log", help="Print the session audit log")
    subparsers.add_parser("show-job-history", help="Print handled job history")
    subparsers.add_parser("export-browser-profile", help="Export data for the browser assistant")
    shortlist_parser = subparsers.add_parser(
        "export-shortlist",
        help="Export eligible reviewed jobs for the browser assistant",
    )
    shortlist_parser.add_argument("--limit", type=int, default=None)
    subparsers.add_parser("export-questionnaire-template", help="Export a reusable application questionnaire template")
    subparsers.add_parser("export-review-insights", help="Export aggregate review insights and tuning suggestions")
    subparsers.add_parser("export-readiness-report", help="Export a profile and session readiness audit")
    subparsers.add_parser("export-intake-template", help="Export a reusable intake bundle template")
    subparsers.add_parser("export-dashboard", help="Export a consolidated dashboard JSON")
    subparsers.add_parser("export-dashboard-html", help="Export a local HTML dashboard")
    subparsers.add_parser("show-profile", help="Print the active profile")

    auto_apply_parser = subparsers.add_parser(
        "auto-apply",
        help="Prepare LinkedIn Easy Apply forms for manual review and submission",
    )
    auto_apply_parser.add_argument("--min-daily", type=int, default=80, help="Minimum daily application target")
    auto_apply_parser.add_argument("--max-daily", type=int, default=100, help="Maximum daily application target")
    auto_apply_parser.add_argument("--chrome-profile", default=None, help="Path to Chrome user data directory for persistent login")
    auto_apply_parser.add_argument("--resume", default=None, help="Path to resume file to upload")

    import_profile_parser = subparsers.add_parser(
        "import-profile",
        help="Import profile.json and answers.json from external paths into the workspace",
    )
    import_profile_parser.add_argument("--profile", default=None, help="Path to external profile.json")
    import_profile_parser.add_argument("--answers", default=None, help="Path to external answers.json")

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args(["run"] if len(sys.argv) == 1 else None)

    if args.command == "init":
        created = initialize_workspace()
        if created:
            print("Created:")
            for path in created:
                print(f"  - {path}")
        else:
            print("Workspace already initialized.")
        return

    if args.command == "run":
        output = run_jobhunt(
            provider=args.provider,
            pages=args.pages,
            limit=args.limit,
            allow_external=args.allow_external,
            remote_only=args.remote_only,
            open_outputs=not args.no_open,
        )
        print(json.dumps(output, indent=2))
        return

    if args.command == "onboard":
        output = run_onboarding(args.resume_path)
        print(json.dumps(output, indent=2))
        return

    if args.command == "import-intake-bundle":
        output = import_intake_bundle(Path(args.bundle_path))
        print(json.dumps(output, indent=2))
        return

    if args.command == "set-resume":
        set_resume(args.resume_path)
        print(f"Stored resume path: {args.resume_path}")
        return

    if args.command == "review-jobs":
        output = review_jobs(
            Path(args.job_file),
            limit=args.limit,
            include_handled=args.include_handled,
            allow_external=args.allow_external,
        )
        print(json.dumps(output, indent=2))
        print(f"\nSaved review output to {REVIEW_OUTPUT_PATH}")
        return

    if args.command == "record-question":
        record_pending_question(args.question)
        print(f"Saved pending question: {args.question}")
        return

    if args.command == "answer-question":
        answer_question(args.question, args.answer)
        print(f"Saved answer for: {args.question}")
        return

    if args.command == "build-packet":
        output = build_application_packet(args.job_id)
        print(json.dumps(output, indent=2))
        return

    if args.command == "export-fit-report":
        output = export_fit_report(args.job_id)
        print(json.dumps(output, indent=2))
        return

    if args.command == "list-pending":
        print(json.dumps(load_pending_questions(), indent=2))
        return

    if args.command == "list-answers":
        print(json.dumps(load_answers(), indent=2))
        return

    if args.command == "create-session":
        output = create_session_plan(limit=args.limit)
        print(json.dumps(output, indent=2))
        return

    if args.command == "update-session-job":
        output = update_session_job(args.job_id, args.status, note=args.note)
        print(json.dumps(output, indent=2))
        return

    if args.command == "mark-job-history":
        output = mark_job_history(args.job_id, args.status, note=args.note)
        print(json.dumps(output, indent=2))
        return

    if args.command == "remove-job-history":
        output = remove_job_history(args.job_id)
        print(json.dumps(output, indent=2))
        return

    if args.command == "clear-job-history":
        output = clear_job_history()
        print(json.dumps(output, indent=2))
        return

    if args.command == "show-session":
        print(json.dumps(load_session_plan(), indent=2))
        return

    if args.command == "show-session-log":
        print(json.dumps(load_session_log(), indent=2))
        return

    if args.command == "show-job-history":
        print(json.dumps(load_job_history(), indent=2))
        return

    if args.command == "export-browser-profile":
        output = export_browser_profile()
        print(json.dumps(output, indent=2))
        return

    if args.command == "export-shortlist":
        output = export_shortlist_for_browser(limit=args.limit)
        print(json.dumps(output, indent=2))
        return

    if args.command == "export-questionnaire-template":
        from .services import export_questionnaire_template

        output = export_questionnaire_template()
        print(json.dumps(output, indent=2))
        return

    if args.command == "export-review-insights":
        output = export_review_insights()
        print(json.dumps(output, indent=2))
        return

    if args.command == "export-readiness-report":
        output = export_readiness_report()
        print(json.dumps(output, indent=2))
        return

    if args.command == "export-intake-template":
        output = export_intake_template()
        print(json.dumps(output, indent=2))
        return

    if args.command == "export-dashboard":
        output = export_dashboard()
        print(json.dumps(output, indent=2))
        return

    if args.command == "export-dashboard-html":
        export_dashboard_html()
        print("Exported dashboard HTML to .jobhunt/dashboard.html")
        return

    if args.command == "show-profile":
        print(json.dumps(load_profile(), indent=2))
        return

    if args.command == "auto-apply":
        resume = args.resume
        if not resume:
            from .services import load_resume
            resume = load_resume().get("resume_path", "")
        output = run_auto_apply(
            min_daily=args.min_daily,
            max_daily=args.max_daily,
            chrome_profile_dir=args.chrome_profile,
            resume_path=resume,
        )
        print(json.dumps(output, indent=2))
        return

    if args.command == "import-profile":
        output = import_external_profile(
            profile_path=args.profile,
            answers_path=args.answers,
        )
        print(json.dumps(output, indent=2))
        return

    parser.error("Unknown command")


if __name__ == "__main__":
    main()
