"""Supervised LinkedIn Easy Apply assistance using Selenium.

This module handles:
- Opening LinkedIn and waiting for the user to log in
- Searching for Easy Apply jobs based on profile preferences
- Evaluating each job against the user's profile/preferences
- Filling application forms using saved answers
- Pausing for the user to review and submit each application
- Tracking applied/skipped/failed jobs
- Stopping after a configurable daily limit (80-100)
"""

from __future__ import annotations

import logging
import random
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from selenium import webdriver
from selenium.common.exceptions import (
    ElementClickInterceptedException,
    ElementNotInteractableException,
    NoSuchElementException,
    StaleElementReferenceException,
    TimeoutException,
    WebDriverException,
)
from selenium.webdriver.chrome.options import Options as ChromeOptions
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import Select, WebDriverWait

from .llm_answerer import is_llm_available, resolve_answer_with_llm
from .matcher import _normalize_company_name, evaluate_job
from .models import JobPosting, MatchResult

logger = logging.getLogger("jobhunt.linkedin")


# ---------------------------------------------------------------------------
# Safety configuration
# ---------------------------------------------------------------------------

# Minimum and maximum sleep between applies (seconds)
MIN_DELAY_BETWEEN_APPLIES = 25
MAX_DELAY_BETWEEN_APPLIES = 55

# Delay between page scrolls / navigations
MIN_PAGE_DELAY = 3
MAX_PAGE_DELAY = 7

# Delay between filling form fields
MIN_FIELD_DELAY = 0.8
MAX_FIELD_DELAY = 2.5

# Pause after every N completed applications to limit request volume
BATCH_PAUSE_EVERY = 8
BATCH_PAUSE_MIN = 120  # 2 minutes
BATCH_PAUSE_MAX = 300  # 5 minutes

# Maximum pages to scroll through in search results
MAX_SEARCH_PAGES = 40

# Default daily application target range
DEFAULT_MIN_DAILY = 80
DEFAULT_MAX_DAILY = 100


def _human_delay(min_s: float, max_s: float) -> None:
    """Pause between browser operations to limit request volume."""
    time.sleep(random.uniform(min_s, max_s))


def _safe_click(driver: webdriver.Chrome, element: WebElement) -> bool:
    """Try to click an element, handling common exceptions."""
    try:
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", element)
        _human_delay(0.3, 0.8)
        element.click()
        return True
    except (ElementClickInterceptedException, ElementNotInteractableException):
        try:
            driver.execute_script("arguments[0].click();", element)
            return True
        except WebDriverException:
            return False
    except (StaleElementReferenceException, WebDriverException):
        return False


def _safe_text(element: WebElement) -> str:
    """Get text from an element safely."""
    try:
        return (element.text or "").strip()
    except (StaleElementReferenceException, WebDriverException):
        return ""


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class ApplyResult:
    job_id: str
    title: str
    company: str
    url: str
    status: str  # "submitted", "skipped", "failed", "blocked"
    reason: str = ""
    score: int = 0
    new_questions: list[str] = field(default_factory=list)


@dataclass
class SessionStats:
    submitted: int = 0
    skipped: int = 0
    failed: int = 0
    blocked: int = 0
    new_questions: list[str] = field(default_factory=list)
    results: list[ApplyResult] = field(default_factory=list)

    @property
    def total_processed(self) -> int:
        return self.submitted + self.skipped + self.failed + self.blocked


# ---------------------------------------------------------------------------
# Answer resolution
# ---------------------------------------------------------------------------

def _normalize_question(text: str) -> str:
    """Normalize question text for matching."""
    text = re.sub(r"\*$", "", text)  # Remove trailing asterisk (required marker)
    text = re.sub(r"\s+", " ", text).strip().lower()
    return text


def _build_answer_map(profile: dict, answers: dict) -> dict[str, str]:
    """Build a flat lookup of normalized-question -> answer."""
    candidate = profile.get("candidate", {})
    answer_map: dict[str, str] = {}

    # Candidate fields
    field_mappings = {
        "name": candidate.get("name", ""),
        "full name": candidate.get("name", ""),
        "first name": candidate.get("name", "").split()[0] if candidate.get("name") else "",
        "last name": " ".join(candidate.get("name", "").split()[1:]) if candidate.get("name") else "",
        "email": candidate.get("email", ""),
        "email address": candidate.get("email", ""),
        "phone": candidate.get("phone", ""),
        "phone number": candidate.get("phone", ""),
        "mobile number": candidate.get("phone", ""),
        "mobile phone": candidate.get("phone", ""),
        "location": candidate.get("location", ""),
        "city": candidate.get("location", ""),
        "current location": candidate.get("location", ""),
    }
    answer_map.update(field_mappings)

    # Saved answers
    for key, value in answers.items():
        normalized = _normalize_question(key)
        if str(value).strip():
            answer_map[normalized] = str(value)

    return answer_map


def _find_answer(
    question: str,
    answer_map: dict[str, str],
    profile: dict | None = None,
    answers: dict | None = None,
    use_llm: bool = True,
) -> str | None:
    """Find the best answer for a question.
    
    Strategy:
    1. Try exact/substring keyword matching first (instant, no API call)
    2. If no match and LLM is available, ask the LLM
    3. Fall back to fuzzy word-overlap matching
    """
    normalized = _normalize_question(question)

    # --- Phase 1: Fast keyword matching ---

    # Exact match
    if normalized in answer_map and answer_map[normalized].strip():
        return answer_map[normalized]

    # Substring match (question contains the key)
    for key, value in answer_map.items():
        if key and key in normalized and value.strip():
            return value

    # Substring match (key contains the question)
    for key, value in answer_map.items():
        if key and normalized in key and value.strip():
            return value

    # --- Phase 2: LLM-powered matching ---
    if use_llm and profile is not None and answers is not None:
        try:
            llm_answer = resolve_answer_with_llm(question, profile, answers)
            if llm_answer:
                logger.info("LLM resolved: %r -> %r", question, llm_answer)
                return llm_answer
        except Exception as exc:
            logger.debug("LLM answer resolution failed: %s", exc)

    # --- Phase 3: Fuzzy word-overlap fallback ---
    question_words = set(normalized.split())
    best_match: tuple[int, int, str] | None = None
    for key, value in answer_map.items():
        if not key or not value.strip():
            continue
        key_words = set(key.split())
        if len(key_words) < 2:
            continue
        overlap = key_words & question_words
        if len(overlap) >= len(key_words) - 1 and len(overlap) >= 2:
            score = (len(overlap), len(key_words))
            if best_match is None or score > (best_match[0], best_match[1]):
                best_match = (len(overlap), len(key_words), value)

    if best_match:
        return best_match[2]

    return None


# ---------------------------------------------------------------------------
# LinkedIn automation class
# ---------------------------------------------------------------------------

class LinkedInAutomator:
    """Drives a Chrome browser to apply to LinkedIn Easy Apply jobs."""

    def __init__(
        self,
        profile: dict,
        answers: dict,
        resume_path: str = "",
        chrome_profile_dir: str | None = None,
        daily_min: int = DEFAULT_MIN_DAILY,
        daily_max: int = DEFAULT_MAX_DAILY,
    ) -> None:
        self.profile = profile
        self.answers = answers
        self.answer_map = _build_answer_map(profile, answers)
        self.resume_path = resume_path
        self.chrome_profile_dir = chrome_profile_dir
        self.daily_target = random.randint(daily_min, daily_max)
        self.stats = SessionStats()
        self.driver: webdriver.Chrome | None = None

        self.restricted_companies = [
            _normalize_company_name(c) for c in profile.get("restricted_companies", [])
        ]
        self.prefs = profile.get("preferences", {})

    # ----- Browser setup -----

    def _create_driver(self) -> webdriver.Chrome:
        options = ChromeOptions()
        options.add_argument("--start-maximized")

        if self.chrome_profile_dir:
            profile_dir = Path(self.chrome_profile_dir).expanduser().resolve()
            profile_dir.mkdir(parents=True, exist_ok=True)
            options.add_argument(f"--user-data-dir={profile_dir}")

        return webdriver.Chrome(options=options)

    def start_browser(self) -> None:
        """Start Chrome and navigate to LinkedIn."""
        self.driver = self._create_driver()
        self.driver.get("https://www.linkedin.com/login")
        logger.info("Browser opened. Please log in to LinkedIn if not already logged in.")

    def wait_for_login(self, timeout: int = 300) -> bool:
        """Wait for the user to be logged in (up to timeout seconds)."""
        if not self.driver:
            return False
        logger.info("Waiting for LinkedIn login (up to %d seconds)...", timeout)
        print("\n>>> Please log in to LinkedIn in the browser window. <<<")
        print(">>> The tool will continue automatically once you're logged in. <<<\n")

        end_time = time.time() + timeout
        while time.time() < end_time:
            try:
                current_url = self.driver.current_url
                if "feed" in current_url or "jobs" in current_url or "mynetwork" in current_url:
                    logger.info("Login detected.")
                    print("Login detected! Starting job search...\n")
                    _human_delay(2, 4)
                    return True
                # Check for the nav bar which appears after login
                try:
                    self.driver.find_element(By.CSS_SELECTOR, ".global-nav__me")
                    logger.info("Login detected via nav element.")
                    print("Login detected! Starting job search...\n")
                    _human_delay(2, 4)
                    return True
                except NoSuchElementException:
                    pass
            except WebDriverException:
                pass
            time.sleep(2)

        logger.warning("Login timeout reached.")
        print("Login timeout. Please ensure you're logged in and try again.")
        return False

    # ----- Job search -----

    def _build_search_url(self, title: str, location: str, page: int = 0) -> str:
        """Build a LinkedIn job search URL with Easy Apply filter."""
        from urllib.parse import quote_plus, urlencode

        params = {
            "keywords": title,
            "f_AL": "true",  # Easy Apply filter
            "sortBy": "DD",  # Sort by most recent
        }
        if location:
            params["location"] = location
        if page > 0:
            params["start"] = str(page * 25)

        return f"https://www.linkedin.com/jobs/search/?{urlencode(params, quote_via=quote_plus)}"

    def _get_job_cards(self) -> list[WebElement]:
        """Get all job listing cards from the current search results page."""
        if not self.driver:
            return []

        selectors = [
            "li[data-occludable-job-id]",
            "div[data-job-id]",
            ".jobs-search-results__list-item",
            ".job-card-container",
            "li.jobs-search-results__list-item",
            ".scaffold-layout__list-item",
        ]
        combined_selector = ", ".join(selectors)
        try:
            WebDriverWait(self.driver, 15).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, combined_selector))
            )
        except TimeoutException:
            logger.warning(
                "No LinkedIn job cards found. Current page: %s",
                self.driver.current_url,
            )
            return []

        # Scroll the results pane when available to trigger lazy-loaded cards.
        for container_selector in [
            ".jobs-search-results-list",
            ".scaffold-layout__list",
            ".scaffold-layout__list-container",
        ]:
            try:
                results_list = self.driver.find_element(By.CSS_SELECTOR, container_selector)
                for _ in range(3):
                    self.driver.execute_script(
                        "arguments[0].scrollTop = arguments[0].scrollHeight;", results_list
                    )
                    _human_delay(0.5, 1.0)
                break
            except (NoSuchElementException, WebDriverException):
                continue

        for selector in selectors:
            try:
                cards = self.driver.find_elements(By.CSS_SELECTOR, selector)
                if cards:
                    return cards
            except WebDriverException:
                continue
        return []

    def _extract_job_from_detail(self) -> JobPosting | None:
        """Extract job details from the currently open job detail pane."""
        if not self.driver:
            return None

        try:
            WebDriverWait(self.driver, 8).until(
                EC.presence_of_element_located(
                    (
                        By.CSS_SELECTOR,
                        ".jobs-unified-top-card, "
                        ".job-details-jobs-unified-top-card, "
                        ".job-details-jobs-unified-top-card__job-title, "
                        "#job-details",
                    )
                )
            )
        except TimeoutException:
            logger.warning("Job detail pane did not load for %s", self.driver.current_url)
            return None

        title = ""
        company = ""
        location = ""
        job_id = ""
        description = ""
        easy_apply = False
        url = self.driver.current_url

        # Title
        for sel in [
            ".jobs-unified-top-card__job-title",
            ".job-details-jobs-unified-top-card__job-title",
            "h1.t-24",
            "h1",
        ]:
            try:
                el = self.driver.find_element(By.CSS_SELECTOR, sel)
                title = _safe_text(el)
                if title:
                    break
            except NoSuchElementException:
                continue

        # Company
        for sel in [
            ".jobs-unified-top-card__company-name a",
            ".job-details-jobs-unified-top-card__company-name a",
            ".jobs-unified-top-card__company-name",
            ".job-details-jobs-unified-top-card__company-name",
        ]:
            try:
                el = self.driver.find_element(By.CSS_SELECTOR, sel)
                company = _safe_text(el)
                if company:
                    break
            except NoSuchElementException:
                continue

        # Location
        for sel in [
            ".jobs-unified-top-card__bullet",
            ".job-details-jobs-unified-top-card__bullet",
            ".jobs-unified-top-card__subtitle-primary-grouping .t-black--light",
            ".job-details-jobs-unified-top-card__primary-description-container",
        ]:
            try:
                el = self.driver.find_element(By.CSS_SELECTOR, sel)
                location = _safe_text(el)
                if location:
                    if "primary-description-container" in sel:
                        location = location.split("·", 1)[0].strip()
                    break
            except NoSuchElementException:
                continue

        # Description
        for sel in [
            ".jobs-description__content",
            ".jobs-box__html-content",
            "#job-details",
        ]:
            try:
                el = self.driver.find_element(By.CSS_SELECTOR, sel)
                description = _safe_text(el)
                if description:
                    break
            except NoSuchElementException:
                continue

        # Easy Apply button
        try:
            self.driver.find_element(
                By.CSS_SELECTOR,
                ".jobs-apply-button--top-card button, button.jobs-apply-button"
            )
            easy_apply = True
        except NoSuchElementException:
            # Check button text
            try:
                buttons = self.driver.find_elements(By.TAG_NAME, "button")
                for btn in buttons:
                    btn_text = _safe_text(btn).lower()
                    if "easy apply" in btn_text:
                        easy_apply = True
                        break
            except WebDriverException:
                pass

        # Job ID from URL
        match = re.search(r"/jobs/view/(\d+)", url)
        if match:
            job_id = match.group(1)
        else:
            query_job_id = parse_qs(urlparse(url).query).get("currentJobId", [""])[0]
            job_id = query_job_id or re.sub(
                r"[^a-zA-Z0-9]", "", f"{title}{company}"
            )[:40]

        if not title:
            return None

        return JobPosting(
            id=job_id,
            title=title,
            company=company,
            location=location,
            description=description,
            easy_apply=easy_apply,
            url=url,
            source="linkedin",
            application_mode="easy_apply" if easy_apply else "external",
        )

    # ----- Easy Apply form handling -----

    def _click_easy_apply_button(self) -> bool:
        """Click the Easy Apply button to open the application modal."""
        if not self.driver:
            return False

        selectors = [
            ".jobs-apply-button--top-card button",
            "button.jobs-apply-button",
            "button.jobs-apply-button--top-card",
        ]
        for sel in selectors:
            try:
                btn = self.driver.find_element(By.CSS_SELECTOR, sel)
                if "easy apply" in _safe_text(btn).lower():
                    return _safe_click(self.driver, btn)
            except NoSuchElementException:
                continue

        # Fallback: find any button with "Easy Apply" text
        try:
            buttons = self.driver.find_elements(By.TAG_NAME, "button")
            for btn in buttons:
                if "easy apply" in _safe_text(btn).lower():
                    return _safe_click(self.driver, btn)
        except WebDriverException:
            pass

        return False

    def _fill_form_fields(self) -> list[str]:
        """Fill all visible form fields in the current Easy Apply step.
        
        Returns a list of questions that couldn't be answered.
        """
        if not self.driver:
            return []

        new_questions: list[str] = []
        _human_delay(0.5, 1.0)

        # Handle text inputs
        try:
            labels = self.driver.find_elements(By.TAG_NAME, "label")
            for label in labels:
                try:
                    label_text = _safe_text(label)
                    if not label_text:
                        continue

                    # Find the associated input
                    control = None
                    label_for = label.get_attribute("for")
                    if label_for:
                        try:
                            control = self.driver.find_element(By.ID, label_for)
                        except NoSuchElementException:
                            pass

                    if control is None:
                        try:
                            control = label.find_element(By.CSS_SELECTOR, "input, textarea, select")
                        except NoSuchElementException:
                            pass

                    if control is None:
                        grouping = None
                        try:
                            grouping = label.find_element(
                                By.XPATH, "./ancestor::div[contains(@class, 'form')]"
                            )
                        except NoSuchElementException:
                            try:
                                grouping = label.find_element(By.XPATH, "./..")
                            except NoSuchElementException:
                                pass
                        if grouping:
                            try:
                                control = grouping.find_element(
                                    By.CSS_SELECTOR, "input, textarea, select"
                                )
                            except NoSuchElementException:
                                pass

                    if control is None:
                        continue

                    input_type = (control.get_attribute("type") or "").lower()
                    if input_type in ("hidden", "submit", "button", "file"):
                        continue

                    # Check if already filled
                    current_value = (control.get_attribute("value") or "").strip()
                    if current_value and input_type != "radio":
                        continue

                    answer = _find_answer(
                        label_text, self.answer_map,
                        profile=self.profile, answers=self.answers,
                    )
                    if answer is None:
                        new_questions.append(label_text)
                        logger.debug("No answer found for: %s", label_text)
                        continue

                    tag = control.tag_name.lower()
                    if tag == "select":
                        self._fill_select(control, answer)
                    elif input_type == "radio":
                        self._fill_radio(control, answer)
                    elif input_type == "checkbox":
                        self._fill_checkbox(control, answer)
                    else:
                        self._fill_text_input(control, answer)

                    _human_delay(MIN_FIELD_DELAY, MAX_FIELD_DELAY)

                except (StaleElementReferenceException, WebDriverException):
                    continue

        except WebDriverException as exc:
            logger.debug("Error filling form fields: %s", exc)

        # Handle fieldset/legend (radio groups)
        try:
            fieldsets = self.driver.find_elements(By.TAG_NAME, "fieldset")
            for fieldset in fieldsets:
                try:
                    legend = fieldset.find_element(By.TAG_NAME, "legend")
                    question = _safe_text(legend)
                    if not question:
                        continue

                    answer = _find_answer(
                        question, self.answer_map,
                        profile=self.profile, answers=self.answers,
                    )
                    if answer is None:
                        new_questions.append(question)
                        continue

                    radios = fieldset.find_elements(By.CSS_SELECTOR, "input[type='radio']")
                    self._select_radio_option(radios, answer)
                    _human_delay(MIN_FIELD_DELAY, MAX_FIELD_DELAY)

                except (NoSuchElementException, StaleElementReferenceException):
                    continue
        except WebDriverException:
            pass

        # Handle resume upload
        self._handle_resume_upload()

        return new_questions

    def _fill_text_input(self, control: WebElement, answer: str) -> None:
        """Fill a text input or textarea."""
        try:
            control.clear()
            _human_delay(0.2, 0.5)
            # Type character by character for some fields to seem more human
            if len(answer) < 30:
                for char in answer:
                    control.send_keys(char)
                    time.sleep(random.uniform(0.02, 0.08))
            else:
                control.send_keys(answer)
        except WebDriverException:
            pass

    def _fill_select(self, control: WebElement, answer: str) -> None:
        """Select an option from a dropdown."""
        try:
            select = Select(control)
            normalized_answer = answer.strip().lower()

            # Try exact match first
            for option in select.options:
                if option.text.strip().lower() == normalized_answer:
                    select.select_by_visible_text(option.text)
                    return

            # Try partial match
            for option in select.options:
                option_text = option.text.strip().lower()
                if normalized_answer in option_text or option_text in normalized_answer:
                    select.select_by_visible_text(option.text)
                    return

            # Select first non-empty option as fallback
            for option in select.options:
                if option.text.strip() and option.get_attribute("value"):
                    select.select_by_visible_text(option.text)
                    return
        except WebDriverException:
            pass

    def _fill_radio(self, control: WebElement, answer: str) -> None:
        """Handle a single radio button by finding its group."""
        try:
            name = control.get_attribute("name")
            if not name:
                return
            radios = self.driver.find_elements(
                By.CSS_SELECTOR, f"input[type='radio'][name='{name}']"
            )
            self._select_radio_option(radios, answer)
        except WebDriverException:
            pass

    def _select_radio_option(self, radios: list[WebElement], answer: str) -> None:
        """Select the radio option that best matches the answer."""
        normalized_answer = answer.strip().lower()
        for radio in radios:
            try:
                # Check label
                radio_id = radio.get_attribute("id") or ""
                label_text = ""
                if radio_id:
                    try:
                        label = self.driver.find_element(
                            By.CSS_SELECTOR, f"label[for='{radio_id}']"
                        )
                        label_text = _safe_text(label).lower()
                    except NoSuchElementException:
                        pass

                radio_value = (radio.get_attribute("value") or "").lower()
                if normalized_answer in label_text or normalized_answer in radio_value:
                    _safe_click(self.driver, radio)
                    return

                # Handle yes/no
                if normalized_answer in ("yes", "true", "1"):
                    if "yes" in label_text or "yes" in radio_value:
                        _safe_click(self.driver, radio)
                        return
                elif normalized_answer in ("no", "false", "0"):
                    if "no" in label_text or "no" in radio_value:
                        _safe_click(self.driver, radio)
                        return
            except (StaleElementReferenceException, WebDriverException):
                continue

    def _fill_checkbox(self, control: WebElement, answer: str) -> None:
        """Handle a checkbox."""
        try:
            should_check = answer.strip().lower() in ("yes", "true", "1", "y")
            is_checked = control.is_selected()
            if should_check != is_checked:
                _safe_click(self.driver, control)
        except WebDriverException:
            pass

    def _handle_resume_upload(self) -> None:
        """Upload resume if a file input is present and resume path is set."""
        if not self.resume_path or not self.driver:
            return

        resume_file = Path(self.resume_path).expanduser()
        if not resume_file.exists():
            logger.warning("Resume file not found: %s", resume_file)
            return

        try:
            file_inputs = self.driver.find_elements(By.CSS_SELECTOR, "input[type='file']")
            for file_input in file_inputs:
                try:
                    # Check if it's a resume upload field
                    parent_text = ""
                    try:
                        parent = file_input.find_element(By.XPATH, "./..")
                        parent_text = _safe_text(parent).lower()
                    except NoSuchElementException:
                        pass

                    if any(kw in parent_text for kw in ("resume", "cv", "upload")):
                        # Check if a resume is already uploaded
                        try:
                            existing = file_input.find_element(
                                By.XPATH,
                                "./ancestor::div[contains(@class, 'jobs-document-upload')]"
                            )
                            if "uploaded" in _safe_text(existing).lower():
                                continue
                        except NoSuchElementException:
                            pass

                        file_input.send_keys(str(resume_file.resolve()))
                        _human_delay(1, 2)
                        logger.info("Resume uploaded.")
                        return
                except (StaleElementReferenceException, WebDriverException):
                    continue
        except WebDriverException:
            pass

    def _navigate_easy_apply_modal(self) -> tuple[bool, list[str]]:
        """Fill the Easy Apply modal and wait for user-controlled submission.
        
        Returns (user_confirmed_submission, new_questions).
        """
        if not self.driver:
            return False, []

        all_new_questions: list[str] = []
        max_steps = 10

        for step in range(max_steps):
            _human_delay(1.0, 2.0)

            # Fill current step's fields
            new_qs = self._fill_form_fields()
            all_new_questions.extend(new_qs)

            if new_qs:
                print("\nUnanswered questions need your attention:")
                for question in new_qs:
                    print(f"  - {question}")
                input("Fill those fields in Chrome, then press Enter to continue...")

            if self._has_submit_button():
                return self._wait_for_manual_submission(), all_new_questions

            # Try clicking "Next" to go to next step
            if not self._click_next():
                logger.warning("Stuck at step %d - no Next or Submit button found.", step + 1)
                self._close_modal()
                return False, all_new_questions

        self._close_modal()
        return False, all_new_questions

    def _click_next(self) -> bool:
        """Click the Next button in Easy Apply modal."""
        if not self.driver:
            return False

        for text in ["next", "continue", "review"]:
            try:
                buttons = self.driver.find_elements(
                    By.CSS_SELECTOR,
                    "button[aria-label*='next' i], button[aria-label*='continue' i], "
                    "button[aria-label*='review' i], footer button"
                )
                for btn in buttons:
                    btn_text = _safe_text(btn).lower()
                    if text in btn_text:
                        return _safe_click(self.driver, btn)
            except WebDriverException:
                continue
        return False

    def _has_submit_button(self) -> bool:
        """Return whether the current form is ready for final submission."""
        if not self.driver:
            return False

        try:
            buttons = self.driver.find_elements(
                By.CSS_SELECTOR,
                "button[aria-label*='submit' i], button[aria-label*='Submit' i], footer button"
            )
            for btn in buttons:
                btn_text = _safe_text(btn).lower()
                if "submit" in btn_text and "unfollow" not in btn_text and btn.is_displayed():
                    return True
        except WebDriverException:
            pass
        return False

    def _wait_for_manual_submission(self) -> bool:
        """Pause so the user can review and submit the application in Chrome."""
        print("\nApplication is ready for final review.")
        print("Review every answer in Chrome and click Submit yourself.")
        response = input(
            "After submitting, type 'submitted'. Type 'skip' to discard this application: "
        ).strip().lower()
        if response == "submitted":
            return True
        self._close_modal()
        return False

    def _close_modal(self) -> None:
        """Close the Easy Apply modal if open."""
        if not self.driver:
            return
        try:
            # Try dismiss/close buttons
            for sel in [
                "button[aria-label*='Dismiss']",
                "button[aria-label*='dismiss']",
                ".artdeco-modal__dismiss",
                "button.artdeco-modal__dismiss",
            ]:
                try:
                    btn = self.driver.find_element(By.CSS_SELECTOR, sel)
                    _safe_click(self.driver, btn)
                    _human_delay(0.5, 1.0)

                    # Handle "Discard" confirmation
                    try:
                        discard_btns = self.driver.find_elements(
                            By.CSS_SELECTOR,
                            "button[data-control-name='discard_application_confirm_btn'], "
                            "button[data-test-dialog-primary-btn]"
                        )
                        for discard_btn in discard_btns:
                            btn_text = _safe_text(discard_btn).lower()
                            if "discard" in btn_text or "yes" in btn_text:
                                _safe_click(self.driver, discard_btn)
                                break
                    except WebDriverException:
                        pass
                    return
                except NoSuchElementException:
                    continue
        except WebDriverException:
            pass

        # Fallback: press Escape
        try:
            self.driver.find_element(By.TAG_NAME, "body").send_keys(Keys.ESCAPE)
            _human_delay(0.5, 1.0)
            # Handle discard confirmation after escape too
            try:
                discard_btns = self.driver.find_elements(
                    By.CSS_SELECTOR, "button"
                )
                for btn in discard_btns:
                    if "discard" in _safe_text(btn).lower():
                        _safe_click(self.driver, btn)
                        break
            except WebDriverException:
                pass
        except WebDriverException:
            pass

    # ----- Main application flow -----

    def _should_apply(self, job: JobPosting) -> MatchResult:
        """Check if a job matches the user's criteria."""
        # Force easy_apply check off since we already know it's Easy Apply from LinkedIn
        profile_copy = dict(self.profile)
        prefs_copy = dict(self.prefs)
        prefs_copy["easy_apply_only"] = False  # We already filtered for Easy Apply
        profile_copy["preferences"] = prefs_copy
        return evaluate_job(job, profile_copy)

    def _process_single_job(self, card: WebElement, job_index: int) -> ApplyResult | None:
        """Process a single job card: click, evaluate, and optionally apply."""
        if not self.driver:
            return None

        # Click the job card to load details
        if not _safe_click(self.driver, card):
            return None

        _human_delay(MIN_PAGE_DELAY, MAX_PAGE_DELAY)

        # Extract job details
        job = self._extract_job_from_detail()
        if job is None:
            return None

        logger.info("Evaluating: %s at %s", job.title, job.company)

        # Check restricted companies
        if _normalize_company_name(job.company) in self.restricted_companies:
            logger.info("BLOCKED - Restricted company: %s", job.company)
            return ApplyResult(
                job_id=job.id,
                title=job.title,
                company=job.company,
                url=job.url,
                status="blocked",
                reason=f"Restricted company: {job.company}",
            )

        # Check if it's Easy Apply
        if not job.easy_apply:
            return ApplyResult(
                job_id=job.id,
                title=job.title,
                company=job.company,
                url=job.url,
                status="skipped",
                reason="Not Easy Apply",
            )

        # Evaluate job match
        match_result = self._should_apply(job)

        if not match_result.eligible:
            logger.info(
                "SKIPPED - %s at %s (blockers: %s)",
                job.title, job.company, ", ".join(match_result.blockers),
            )
            return ApplyResult(
                job_id=job.id,
                title=job.title,
                company=job.company,
                url=job.url,
                status="skipped",
                reason="; ".join(match_result.blockers),
                score=match_result.score,
            )

        if match_result.score < 20:
            logger.info("SKIPPED - Low score %d for %s at %s", match_result.score, job.title, job.company)
            return ApplyResult(
                job_id=job.id,
                title=job.title,
                company=job.company,
                url=job.url,
                status="skipped",
                reason=f"Low match score: {match_result.score}",
                score=match_result.score,
            )

        logger.info("PREPARING - %s at %s (score: %d)", job.title, job.company, match_result.score)

        if not self._click_easy_apply_button():
            return ApplyResult(
                job_id=job.id,
                title=job.title,
                company=job.company,
                url=job.url,
                status="failed",
                reason="Could not click Easy Apply button",
                score=match_result.score,
            )

        _human_delay(1.5, 3.0)

        success, new_questions = self._navigate_easy_apply_modal()

        if success:
            logger.info("SUBMITTED BY USER - %s at %s", job.title, job.company)
            return ApplyResult(
                job_id=job.id,
                title=job.title,
                company=job.company,
                url=job.url,
                status="submitted",
                score=match_result.score,
                new_questions=new_questions,
            )
        else:
            self._close_modal()
            return ApplyResult(
                job_id=job.id,
                title=job.title,
                company=job.company,
                url=job.url,
                status="failed",
                reason="Could not complete application form",
                score=match_result.score,
                new_questions=new_questions,
            )

    def run(self) -> SessionStats:
        """Search, prepare matching forms, and pause for manual submission."""
        if not self.driver:
            self.start_browser()

        if not self.wait_for_login():
            return self.stats

        titles = self.prefs.get("target_titles", [])
        locations = self.prefs.get("locations", [""])

        if not titles:
            logger.error("No target titles configured in profile.")
            print("Error: No target titles configured. Please set target_titles in profile.json.")
            return self.stats

        print(f"\nMaximum supervised submissions this session: {self.daily_target}")
        print(f"Searching for: {', '.join(titles)}")
        print(f"Locations: {', '.join(locations)}")

        if is_llm_available():
            from .llm_answerer import _detect_provider
            provider = _detect_provider()
            print(f"LLM answer resolution: ENABLED ({provider})")
        else:
            print("LLM answer resolution: DISABLED (set GEMINI_API_KEY, OPENAI_API_KEY, or run Ollama)")
            print("  Falling back to keyword matching for form answers.")
        print()

        applied_job_ids: set[str] = set()

        search_locations = list(dict.fromkeys(locations or [""]))
        for title in titles:
            for location in search_locations:
                if self.stats.submitted >= self.daily_target:
                    break

                logger.info("Searching: %s in %s", title, location or "any location")
                print(f"\n--- Searching: {title} in {location or 'any location'} ---")

                for page in range(MAX_SEARCH_PAGES):
                    if self.stats.submitted >= self.daily_target:
                        break

                    search_url = self._build_search_url(title, location, page)
                    try:
                        self.driver.get(search_url)
                    except WebDriverException as exc:
                        logger.error("Failed to load search page: %s", exc)
                        break

                    _human_delay(MIN_PAGE_DELAY, MAX_PAGE_DELAY)

                    cards = self._get_job_cards()
                    if not cards:
                        logger.info("No more job cards on page %d.", page + 1)
                        break

                    logger.info("Found %d job cards on page %d.", len(cards), page + 1)

                    for card_index, card in enumerate(cards):
                        if self.stats.submitted >= self.daily_target:
                            break

                        try:
                            result = self._process_single_job(card, card_index)
                        except Exception as exc:
                            logger.error("Error processing job card %d: %s", card_index, exc)
                            continue

                        if result is None:
                            continue

                        # Skip if already processed
                        if result.job_id in applied_job_ids:
                            continue
                        applied_job_ids.add(result.job_id)

                        # Record result
                        self.stats.results.append(result)
                        if result.status == "submitted":
                            self.stats.submitted += 1
                            self.stats.new_questions.extend(result.new_questions)
                            print(
                                f"  [SUBMITTED {self.stats.submitted}/{self.daily_target}] "
                                f"{result.title} @ {result.company}"
                            )

                            # Rate-limit navigation between completed applications.
                            _human_delay(
                                MIN_DELAY_BETWEEN_APPLIES,
                                MAX_DELAY_BETWEEN_APPLIES,
                            )

                            if self.stats.submitted % BATCH_PAUSE_EVERY == 0:
                                pause_duration = random.randint(
                                    BATCH_PAUSE_MIN, BATCH_PAUSE_MAX
                                )
                                print(
                                    f"\n  Pausing for {pause_duration // 60} minutes...\n"
                                )
                                time.sleep(pause_duration)

                        elif result.status == "skipped":
                            self.stats.skipped += 1
                            logger.info(
                                "  [SKIPPED] %s @ %s - %s",
                                result.title,
                                result.company,
                                result.reason,
                            )
                        elif result.status == "blocked":
                            self.stats.blocked += 1
                            print(
                                f"  [BLOCKED] {result.title} @ {result.company} "
                                f"- {result.reason}"
                            )
                        elif result.status == "failed":
                            self.stats.failed += 1
                            logger.info(
                                "  [FAILED] %s @ %s - %s",
                                result.title,
                                result.company,
                                result.reason,
                            )

                    # Small delay between search pages
                    _human_delay(MIN_PAGE_DELAY, MAX_PAGE_DELAY)

            if self.stats.submitted >= self.daily_target:
                break

        # Final summary
        print(f"\n{'='*60}")
        print(f"Session Complete!")
        print(f"  Submitted by user: {self.stats.submitted}")
        print(f"  Skipped:  {self.stats.skipped}")
        print(f"  Blocked:  {self.stats.blocked}")
        print(f"  Failed:   {self.stats.failed}")
        if self.stats.new_questions:
            unique_qs = list(set(self.stats.new_questions))
            print(f"  New questions found: {len(unique_qs)}")
            for q in unique_qs[:10]:
                print(f"    - {q}")
        print(f"{'='*60}\n")

        return self.stats

    def close(self) -> None:
        """Close the browser."""
        if self.driver:
            try:
                self.driver.quit()
            except WebDriverException:
                pass
            self.driver = None
