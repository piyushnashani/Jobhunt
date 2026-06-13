import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from jobhunt_assistant.matcher import evaluate_job
from jobhunt_assistant.models import JobPosting
from jobhunt_assistant.providers import fetch_arbeitnow, fetch_remoteok
from jobhunt_assistant.services import (
    answer_question,
    build_application_packet,
    clear_job_history,
    create_session_plan,
    export_dashboard,
    export_dashboard_html,
    export_browser_profile,
    export_fit_report,
    export_intake_template,
    export_questionnaire_template,
    export_readiness_report,
    export_review_insights,
    export_shortlist_for_browser,
    import_intake_bundle,
    initialize_workspace,
    load_answers,
    load_job_history,
    load_jobs,
    load_profile,
    load_session_log,
    load_session_plan,
    mark_job_history,
    remove_job_history,
    record_pending_question,
    review_jobs,
    run_jobhunt,
    set_resume,
    update_session_job,
)
from jobhunt_assistant.templates import DEFAULT_PROFILE


class MatcherTests(unittest.TestCase):
    def test_restricted_company_is_blocked(self) -> None:
        job = JobPosting(
            id="1",
            title="Senior Data Engineer",
            company="Example Restricted Company",
            location="Remote - United States",
            salary_text="$140,000 - $160,000",
            easy_apply=True,
            description="Python SQL Spark AWS Airflow 5+ years",
        )

        result = evaluate_job(job, DEFAULT_PROFILE)
        self.assertFalse(result.eligible)
        self.assertTrue(any("Restricted company" in blocker for blocker in result.blockers))

    def test_good_match_scores_as_eligible(self) -> None:
        job = JobPosting(
            id="2",
            title="Senior Data Engineer",
            company="Northwind Data",
            location="Remote - United States",
            salary_text="$140,000 - $160,000",
            easy_apply=True,
            description="Python SQL Spark AWS Airflow 5+ years",
        )

        result = evaluate_job(job, DEFAULT_PROFILE)
        self.assertTrue(result.eligible)
        self.assertGreater(result.score, 0)
        self.assertEqual(result.extracted_salary_floor, 140000)
        self.assertEqual(result.extracted_experience_years, 5)
        self.assertIn("python", result.matched_required_keywords)

    def test_salary_in_different_currency_is_not_falsely_blocked(self) -> None:
        profile = {
            **DEFAULT_PROFILE,
            "preferences": {
                **DEFAULT_PROFILE["preferences"],
                "minimum_salary": 4000000,
                "minimum_salary_currency": "INR",
            },
        }
        job = JobPosting(
            id="currency-1",
            title="Senior Data Engineer",
            company="Northwind Data",
            location="Remote - United States",
            salary_text="140000 - 160000",
            salary_currency="USD",
            easy_apply=True,
            description="Python SQL Spark AWS Airflow 5+ years",
        )

        result = evaluate_job(job, profile)
        self.assertTrue(result.eligible)
        self.assertTrue(any("target minimum is in INR" in reason for reason in result.reasons))

    def test_lakh_salary_text_is_normalized_to_inr(self) -> None:
        profile = {
            **DEFAULT_PROFILE,
            "preferences": {
                **DEFAULT_PROFILE["preferences"],
                "minimum_salary": 4000000,
                "minimum_salary_currency": "INR",
            },
        }
        job = JobPosting(
            id="currency-2",
            title="Senior Data Engineer",
            company="Northwind Data",
            location="Remote - India",
            salary_text="40 lakhs per annum",
            easy_apply=True,
            description="Python SQL Spark AWS Airflow 5+ years",
        )

        result = evaluate_job(job, profile)
        self.assertTrue(result.eligible)
        self.assertEqual(result.extracted_salary_floor, 4000000)
        self.assertEqual(result.extracted_salary_currency, "INR")

    def test_arbeitnow_remote_jobs_are_normalized_as_remote(self) -> None:
        payload = {
            "data": [
                {
                    "slug": "remote-data-engineer",
                    "company_name": "Northwind Data",
                    "title": "Data Engineer",
                    "description": "<p>Python and SQL</p>",
                    "remote": True,
                    "url": "https://example.com/jobs/1",
                    "location": "Berlin",
                }
            ]
        }
        with patch("jobhunt_assistant.providers._request_json", return_value=payload):
            jobs = fetch_arbeitnow(pages=1, remote_only=True)

        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].location, "Remote - Berlin")
        self.assertEqual(jobs[0].application_mode, "external")

    def test_remoteok_jobs_are_normalized_with_source_attribution(self) -> None:
        payload = [
            {"legal": "Attribution required"},
            {
                "id": "42",
                "position": "Senior Data Engineer",
                "company": "Northwind Data",
                "description": "<p>Python SQL pipelines</p>",
                "tags": ["spark", "aws"],
                "location": "United States",
                "salary_min": 140000,
                "salary_max": 170000,
                "url": "https://remoteok.com/remote-jobs/42",
            },
        ]
        with patch("jobhunt_assistant.providers._request_json", return_value=payload):
            jobs = fetch_remoteok()

        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].source, "Remote OK")
        self.assertEqual(jobs[0].location, "Remote - United States")
        self.assertEqual(jobs[0].salary_text, "140000 - 170000")


class WorkflowTests(unittest.TestCase):
    def test_build_packet_uses_saved_answers_and_resume(self) -> None:
        with TemporaryDirectory() as tmpdir:
            original_cwd = Path.cwd()
            try:
                os.chdir(tmpdir)
                initialize_workspace()
                set_resume("C:\\resume.pdf")
                answer_question("notice period", "2 weeks")

                job_file = Path("jobs.json")
                job_file.write_text(
                    """
                    [
                      {
                        "id": "job-1",
                        "title": "Senior Data Engineer",
                        "company": "Northwind Data",
                        "location": "Remote - United States",
                        "salary_text": "$140,000 - $160,000",
                        "easy_apply": true,
                        "description": "Python SQL Spark AWS Airflow 5+ years"
                      }
                    ]
                    """.strip(),
                    encoding="utf-8",
                )

                review_jobs(job_file)
                packet = build_application_packet("job-1")
                self.assertEqual(packet["resume_path"], "C:\\resume.pdf")
                self.assertEqual(packet["answers"]["notice period"], "2 weeks")
                self.assertIn("email", packet["missing_questions"])
                self.assertIn("fit_details", packet)
                self.assertIn("fit_analysis", packet)
            finally:
                os.chdir(original_cwd)

    def test_answer_question_removes_pending_entry(self) -> None:
        with TemporaryDirectory() as tmpdir:
            original_cwd = Path.cwd()
            try:
                os.chdir(tmpdir)
                initialize_workspace()
                record_pending_question("work authorization")
                answer_question("work authorization", "Yes")

                pending_path = Path(".jobhunt/pending_questions.json")
                pending_text = pending_path.read_text(encoding="utf-8")
                self.assertNotIn("work authorization", pending_text.lower())
            finally:
                os.chdir(original_cwd)

    def test_export_browser_profile_contains_answers(self) -> None:
        with TemporaryDirectory() as tmpdir:
            original_cwd = Path.cwd()
            try:
                os.chdir(tmpdir)
                initialize_workspace()
                set_resume("C:\\resume.pdf")
                answer_question("portfolio", "https://portfolio.example")

                exported = export_browser_profile()
                self.assertEqual(exported["resume_path"], "C:\\resume.pdf")
                self.assertEqual(exported["answers"]["portfolio"], "https://portfolio.example")
            finally:
                os.chdir(original_cwd)

    def test_load_jobs_supports_csv_and_dedupes(self) -> None:
        with TemporaryDirectory() as tmpdir:
            original_cwd = Path.cwd()
            try:
                os.chdir(tmpdir)
                csv_path = Path("jobs.csv")
                csv_path.write_text(
                    "\n".join(
                        [
                            "id,title,company,location,salary_text,easy_apply,description,url",
                            'job-1,Senior Data Engineer,Northwind Data,Remote - United States,"$140,000 - $160,000",true,"Python SQL Spark",https://example.com/jobs/job-1',
                            'job-1,Senior Data Engineer,Northwind Data,Remote - United States,"$140,000 - $160,000",true,"Python SQL Spark",https://example.com/jobs/job-1',
                        ]
                    ),
                    encoding="utf-8",
                )

                jobs = load_jobs(csv_path)
                self.assertEqual(len(jobs), 1)
                self.assertTrue(jobs[0].easy_apply)
            finally:
                os.chdir(original_cwd)

    def test_company_normalization_blocks_suffix_variants(self) -> None:
        job = JobPosting(
            id="3",
            title="Senior Data Engineer",
            company="Example Restricted Company",
            location="Remote - United States",
            salary_text="$140,000 - $160,000",
            easy_apply=True,
            description="Python SQL Spark AWS Airflow 5+ years",
        )

        result = evaluate_job(job, DEFAULT_PROFILE)
        self.assertFalse(result.eligible)
        self.assertTrue(any("Restricted company" in blocker for blocker in result.blockers))

    def test_review_jobs_honors_limit(self) -> None:
        with TemporaryDirectory() as tmpdir:
            original_cwd = Path.cwd()
            try:
                os.chdir(tmpdir)
                initialize_workspace()
                job_file = Path("jobs.json")
                job_file.write_text(
                    """
                    [
                      {"id":"1","title":"Senior Data Engineer","company":"A","location":"Remote - United States","salary_text":"$140,000","easy_apply":true,"description":"Python SQL Spark AWS Airflow"},
                      {"id":"2","title":"Senior Data Engineer","company":"B","location":"Remote - United States","salary_text":"$140,000","easy_apply":true,"description":"Python SQL Spark AWS Airflow"}
                    ]
                    """.strip(),
                    encoding="utf-8",
                )
                output = review_jobs(job_file, limit=1)
                self.assertEqual(output["review_limit"], 1)
                self.assertEqual(len(output["jobs"]), 1)
            finally:
                os.chdir(original_cwd)

    def test_export_questionnaire_template_includes_recommended_questions(self) -> None:
        with TemporaryDirectory() as tmpdir:
            original_cwd = Path.cwd()
            try:
                os.chdir(tmpdir)
                initialize_workspace()
                template = export_questionnaire_template()
                self.assertIn("recommended_questions", template)
                self.assertIn("Work authorization", template["recommended_questions"])
            finally:
                os.chdir(original_cwd)

    def test_export_shortlist_for_browser_contains_eligible_jobs(self) -> None:
        with TemporaryDirectory() as tmpdir:
            original_cwd = Path.cwd()
            try:
                os.chdir(tmpdir)
                initialize_workspace()
                job_file = Path("jobs.json")
                job_file.write_text(
                    """
                    [
                      {"id":"1","title":"Senior Data Engineer","company":"Northwind Data","location":"Remote - United States","salary_text":"$140,000","easy_apply":true,"description":"Python SQL Spark AWS Airflow 5+ years","url":"https://example.com/jobs/1"},
                      {"id":"2","title":"Intern","company":"Startup Labs","location":"Remote - Europe","salary_text":"","easy_apply":false,"description":"Unpaid internship","url":"https://example.com/jobs/2"}
                    ]
                    """.strip(),
                    encoding="utf-8",
                )
                review_jobs(job_file, limit=10)
                shortlist = export_shortlist_for_browser(limit=5)
                self.assertEqual(shortlist["count"], 1)
                self.assertEqual(shortlist["jobs"][0]["company"], "Northwind Data")
                self.assertIn("fit_details", shortlist["jobs"][0])
            finally:
                os.chdir(original_cwd)

    def test_browser_profile_includes_shortlisted_jobs(self) -> None:
        with TemporaryDirectory() as tmpdir:
            original_cwd = Path.cwd()
            try:
                os.chdir(tmpdir)
                initialize_workspace()
                job_file = Path("jobs.json")
                job_file.write_text(
                    """
                    [
                      {"id":"1","title":"Senior Data Engineer","company":"Northwind Data","location":"Remote - United States","salary_text":"$140,000","easy_apply":true,"description":"Python SQL Spark AWS Airflow 5+ years","url":"https://example.com/jobs/1"}
                    ]
                    """.strip(),
                    encoding="utf-8",
                )
                review_jobs(job_file, limit=10)
                export_shortlist_for_browser(limit=5)
                exported = export_browser_profile()
                self.assertEqual(len(exported["shortlisted_jobs"]), 1)
                self.assertEqual(exported["shortlisted_jobs"][0]["title"], "Senior Data Engineer")
            finally:
                os.chdir(original_cwd)

    def test_create_session_plan_queues_eligible_jobs(self) -> None:
        with TemporaryDirectory() as tmpdir:
            original_cwd = Path.cwd()
            try:
                os.chdir(tmpdir)
                initialize_workspace()
                job_file = Path("jobs.json")
                job_file.write_text(
                    """
                    [
                      {"id":"1","title":"Senior Data Engineer","company":"Northwind Data","location":"Remote - United States","salary_text":"$140,000","easy_apply":true,"description":"Python SQL Spark AWS Airflow 5+ years","url":"https://example.com/jobs/1"},
                      {"id":"2","title":"Intern","company":"Startup Labs","location":"Remote - Europe","salary_text":"","easy_apply":false,"description":"Unpaid internship","url":"https://example.com/jobs/2"}
                    ]
                    """.strip(),
                    encoding="utf-8",
                )
                review_jobs(job_file, limit=10)
                session = create_session_plan(limit=5)
                self.assertEqual(len(session["jobs"]), 1)
                self.assertEqual(session["jobs"][0]["status"], "queued")
            finally:
                os.chdir(original_cwd)

    def test_update_session_job_records_log_and_missing_questions(self) -> None:
        with TemporaryDirectory() as tmpdir:
            original_cwd = Path.cwd()
            try:
                os.chdir(tmpdir)
                initialize_workspace()
                set_resume("C:\\resume.pdf")
                job_file = Path("jobs.json")
                job_file.write_text(
                    """
                    [
                      {"id":"1","title":"Senior Data Engineer","company":"Northwind Data","location":"Remote - United States","salary_text":"$140,000","easy_apply":true,"description":"Python SQL Spark AWS Airflow 5+ years","url":"https://example.com/jobs/1"}
                    ]
                    """.strip(),
                    encoding="utf-8",
                )
                review_jobs(job_file, limit=10)
                create_session_plan(limit=5)
                updated = update_session_job("1", "prepared", note="Ready for review")
                self.assertEqual(updated["status"], "prepared")
                self.assertIn("email", updated["missing_questions"])
                log = load_session_log()
                self.assertEqual(log["events"][-1]["status"], "prepared")
                session = load_session_plan()
                self.assertEqual(session["jobs"][0]["status"], "prepared")
            finally:
                os.chdir(original_cwd)

    def test_terminal_session_statuses_sync_to_job_history(self) -> None:
        with TemporaryDirectory() as tmpdir:
            original_cwd = Path.cwd()
            try:
                os.chdir(tmpdir)
                initialize_workspace()
                set_resume("C:\\resume.pdf")
                job_file = Path("jobs.json")
                job_file.write_text(
                    """
                    [
                      {"id":"1","title":"Senior Data Engineer","company":"Northwind Data","location":"Remote - United States","salary_text":"$140,000","easy_apply":true,"description":"Python SQL Spark AWS Airflow 5+ years","url":"https://example.com/jobs/1"}
                    ]
                    """.strip(),
                    encoding="utf-8",
                )
                review_jobs(job_file, limit=10)
                create_session_plan(limit=5)
                update_session_job("1", "applied", note="Submitted manually")
                history = load_job_history()
                self.assertEqual(len(history["jobs"]), 1)
                self.assertEqual(history["jobs"][0]["status"], "applied")
            finally:
                os.chdir(original_cwd)

    def test_export_fit_report_includes_strengths_and_concerns(self) -> None:
        with TemporaryDirectory() as tmpdir:
            original_cwd = Path.cwd()
            try:
                os.chdir(tmpdir)
                initialize_workspace()
                job_file = Path("jobs.json")
                job_file.write_text(
                    """
                    [
                      {"id":"1","title":"Senior Data Engineer","company":"Northwind Data","location":"Remote - United States","salary_text":"$140,000","easy_apply":true,"description":"Python SQL Spark AWS Airflow 5+ years","url":"https://example.com/jobs/1"}
                    ]
                    """.strip(),
                    encoding="utf-8",
                )
                review_jobs(job_file, limit=10)
                report = export_fit_report("1")
                self.assertIn("report", report)
                self.assertIn("strengths", report["report"])
                self.assertIn("suggestions", report["report"])
            finally:
                os.chdir(original_cwd)

    def test_export_review_insights_summarizes_top_blockers(self) -> None:
        with TemporaryDirectory() as tmpdir:
            original_cwd = Path.cwd()
            try:
                os.chdir(tmpdir)
                initialize_workspace()
                job_file = Path("jobs.json")
                job_file.write_text(
                    """
                    [
                      {"id":"1","title":"Senior Data Engineer","company":"Northwind Data","location":"Remote - United States","salary_text":"$140,000","easy_apply":true,"description":"Python SQL Spark AWS Airflow 5+ years","url":"https://example.com/jobs/1"},
                      {"id":"2","title":"Intern","company":"Startup Labs","location":"Remote - Europe","salary_text":"","easy_apply":false,"description":"Unpaid internship","url":"https://example.com/jobs/2"}
                    ]
                    """.strip(),
                    encoding="utf-8",
                )
                review_jobs(job_file, limit=10)
                insights = export_review_insights()
                self.assertEqual(insights["eligible_jobs"], 1)
                self.assertTrue(len(insights["top_blockers"]) >= 1)
            finally:
                os.chdir(original_cwd)

    def test_export_dashboard_contains_summary_and_session(self) -> None:
        with TemporaryDirectory() as tmpdir:
            original_cwd = Path.cwd()
            try:
                os.chdir(tmpdir)
                initialize_workspace()
                set_resume("C:\\resume.pdf")
                job_file = Path("jobs.json")
                job_file.write_text(
                    """
                    [
                      {"id":"1","title":"Senior Data Engineer","company":"Northwind Data","location":"Remote - United States","salary_text":"$140,000","easy_apply":true,"description":"Python SQL Spark AWS Airflow 5+ years","url":"https://example.com/jobs/1"}
                    ]
                    """.strip(),
                    encoding="utf-8",
                )
                review_jobs(job_file, limit=10)
                create_session_plan(limit=5)
                dashboard = export_dashboard()
                self.assertEqual(dashboard["summary"]["review_eligible"], 1)
                self.assertEqual(len(dashboard["session"]["jobs"]), 1)
                self.assertIn("readiness", dashboard)
                self.assertIn("handled_jobs", dashboard["summary"])
            finally:
                os.chdir(original_cwd)

    def test_export_dashboard_html_writes_expected_markup(self) -> None:
        with TemporaryDirectory() as tmpdir:
            original_cwd = Path.cwd()
            try:
                os.chdir(tmpdir)
                initialize_workspace()
                job_file = Path("jobs.json")
                job_file.write_text(
                    """
                    [
                      {"id":"1","title":"Senior Data Engineer","company":"Northwind Data","location":"Remote - United States","salary_text":"$140,000","easy_apply":true,"description":"Python SQL Spark AWS Airflow 5+ years","url":"https://example.com/jobs/1"}
                    ]
                    """.strip(),
                    encoding="utf-8",
                )
                review_jobs(job_file, limit=10)
                html = export_dashboard_html()
                self.assertIn("JobHunt Dashboard", html)
                self.assertIn("Top Eligible Jobs", html)
                self.assertTrue(Path(".jobhunt/dashboard.html").exists())
            finally:
                os.chdir(original_cwd)

    def test_export_readiness_report_flags_missing_fields(self) -> None:
        with TemporaryDirectory() as tmpdir:
            original_cwd = Path.cwd()
            try:
                os.chdir(tmpdir)
                initialize_workspace()
                report = export_readiness_report()
                self.assertIn("readiness_score", report)
                self.assertTrue(len(report["candidate_missing_fields"]) >= 1)
                self.assertFalse(report["ready_to_apply"])
            finally:
                os.chdir(original_cwd)

    def test_export_intake_template_and_import_bundle(self) -> None:
        with TemporaryDirectory() as tmpdir:
            original_cwd = Path.cwd()
            try:
                os.chdir(tmpdir)
                initialize_workspace()
                record_pending_question("name")
                record_pending_question("notice period")
                template = export_intake_template()
                self.assertIn("candidate", template)

                bundle_path = Path("bundle.json")
                bundle_path.write_text(
                    """
                    {
                      "candidate": {
                        "name": "Piyush",
                        "email": "piyush@example.com",
                        "phone": "1234567890",
                        "location": "United States",
                        "years_experience_total": 5
                      },
                      "preferences": {
                        "minimum_salary": 150000,
                        "target_titles": ["Senior Data Engineer"]
                      },
                      "restricted_companies": ["Example Restricted Company", "Example Corp"],
                      "answers": {
                        "notice period": "2 weeks",
                        "linkedin profile": "https://linkedin.com/in/example"
                      },
                      "resume_path": "C:\\\\resume.pdf"
                    }
                    """.strip(),
                    encoding="utf-8",
                )

                result = import_intake_bundle(bundle_path)
                self.assertEqual(result["resume_path"], "C:\\resume.pdf")
                self.assertEqual(result["remaining_pending_questions"], [])
                profile = load_profile()
                self.assertEqual(profile["candidate"]["name"], "Piyush")
                self.assertEqual(profile["preferences"]["minimum_salary"], 150000)
                answers = load_answers()
                self.assertEqual(answers["notice period"], "2 weeks")
            finally:
                os.chdir(original_cwd)

    def test_mark_job_history_and_filter_handled_jobs(self) -> None:
        with TemporaryDirectory() as tmpdir:
            original_cwd = Path.cwd()
            try:
                os.chdir(tmpdir)
                initialize_workspace()
                job_file = Path("jobs.json")
                job_file.write_text(
                    """
                    [
                      {"id":"1","title":"Senior Data Engineer","company":"Northwind Data","location":"Remote - United States","salary_text":"$140,000","easy_apply":true,"description":"Python SQL Spark AWS Airflow 5+ years","url":"https://example.com/jobs/1"},
                      {"id":"2","title":"Senior Data Engineer","company":"Example Corp","location":"Remote - United States","salary_text":"$140,000","easy_apply":true,"description":"Python SQL Spark AWS Airflow 5+ years","url":"https://example.com/jobs/2"}
                    ]
                    """.strip(),
                    encoding="utf-8",
                )
                review_jobs(job_file, limit=10)
                history_entry = mark_job_history("1", "applied", note="Handled already")
                self.assertEqual(history_entry["status"], "applied")
                history = load_job_history()
                self.assertEqual(len(history["jobs"]), 1)

                filtered = review_jobs(job_file, limit=10)
                self.assertEqual(filtered["total_jobs"], 1)
                self.assertEqual(filtered["jobs"][0]["job"]["id"], "2")

                included = review_jobs(job_file, limit=10, include_handled=True)
                self.assertEqual(included["total_jobs"], 2)
            finally:
                os.chdir(original_cwd)

    def test_remove_and_clear_job_history(self) -> None:
        with TemporaryDirectory() as tmpdir:
            original_cwd = Path.cwd()
            try:
                os.chdir(tmpdir)
                initialize_workspace()
                job_file = Path("jobs.json")
                job_file.write_text(
                    """
                    [
                      {"id":"1","title":"Senior Data Engineer","company":"Northwind Data","location":"Remote - United States","salary_text":"$140,000","easy_apply":true,"description":"Python SQL Spark AWS Airflow 5+ years","url":"https://example.com/jobs/1"},
                      {"id":"2","title":"Senior Data Engineer","company":"Example Corp","location":"Remote - United States","salary_text":"$140,000","easy_apply":true,"description":"Python SQL Spark AWS Airflow 5+ years","url":"https://example.com/jobs/2"}
                    ]
                    """.strip(),
                    encoding="utf-8",
                )
                review_jobs(job_file, limit=10, include_handled=True)
                mark_job_history("1", "applied")
                mark_job_history("2", "skipped")
                removed = remove_job_history("1")
                self.assertEqual(removed["removed"], 1)
                history = load_job_history()
                self.assertEqual(len(history["jobs"]), 1)
                cleared = clear_job_history()
                self.assertEqual(cleared["jobs"], [])
            finally:
                os.chdir(original_cwd)

    def test_run_jobhunt_builds_review_session_and_exports(self) -> None:
        with TemporaryDirectory() as tmpdir:
            original_cwd = Path.cwd()
            try:
                os.chdir(tmpdir)
                initialize_workspace()
                jobs = [
                    JobPosting(
                        id="1",
                        title="Senior Data Engineer",
                        company="Northwind Data",
                        location="Remote - United States",
                        salary_text="$140,000",
                        easy_apply=False,
                        description="Python SQL Spark AWS Airflow 5+ years",
                        url="https://example.com/jobs/1",
                        source="test",
                        application_mode="external",
                    )
                ]
                with patch("jobhunt_assistant.services.fetch_jobs", return_value=jobs):
                    report = run_jobhunt(
                        provider="arbeitnow",
                        pages=1,
                        limit=5,
                        allow_external=True,
                        open_outputs=False,
                    )

                self.assertEqual(report["fetched_jobs"], 1)
                self.assertEqual(report["eligible_jobs"], 1)
                self.assertEqual(report["imported_easy_apply_jobs"], 0)
                self.assertEqual(report["imported_external_jobs"], 1)
                self.assertEqual(report["session_jobs"], 1)
                self.assertTrue(Path(".jobhunt/run_report.json").exists())
                self.assertTrue(Path(".jobhunt/dashboard.html").exists())
            finally:
                os.chdir(original_cwd)

    def test_run_jobhunt_explains_external_provider_easy_apply_mismatch(self) -> None:
        with TemporaryDirectory() as tmpdir:
            original_cwd = Path.cwd()
            try:
                os.chdir(tmpdir)
                initialize_workspace()
                jobs = [
                    JobPosting(
                        id="1",
                        title="Senior Data Engineer",
                        company="Northwind Data",
                        location="Remote - United States",
                        salary_text="$140,000",
                        easy_apply=False,
                        description="Python SQL Spark AWS Airflow 5+ years",
                        url="https://example.com/jobs/1",
                        source="test",
                        application_mode="external",
                    )
                ]
                with patch("jobhunt_assistant.services.fetch_jobs", return_value=jobs):
                    report = run_jobhunt(
                        provider="remoteok",
                        pages=1,
                        limit=5,
                        open_outputs=False,
                    )

                self.assertEqual(report["status"], "linkedin_searches_ready")
                self.assertEqual(report["imported_external_jobs"], 1)
                self.assertIn("external listings only", report["notice"])
                self.assertEqual(report["top_blockers"][0]["reason"], "Not marked as Easy Apply")
            finally:
                os.chdir(original_cwd)


if __name__ == "__main__":
    unittest.main()
