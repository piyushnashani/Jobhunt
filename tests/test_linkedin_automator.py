from __future__ import annotations

import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

from jobhunt_assistant.linkedin_automator import LinkedInAutomator


class FakeButton:
    def __init__(self) -> None:
        self.text = "Submit application"
        self.clicked = False

    def is_displayed(self) -> bool:
        return True

    def click(self) -> None:
        self.clicked = True


class FakeDriver:
    def __init__(self, button: FakeButton) -> None:
        self.button = button

    def find_elements(self, *_args, **_kwargs):
        return [self.button]


class LinkedInAutomatorSafetyTests(unittest.TestCase):
    def test_submit_detection_never_clicks_submit_button(self) -> None:
        button = FakeButton()
        automator = LinkedInAutomator.__new__(LinkedInAutomator)
        automator.driver = FakeDriver(button)

        self.assertTrue(automator._has_submit_button())
        self.assertFalse(button.clicked)

    def test_manual_submission_requires_explicit_confirmation(self) -> None:
        automator = LinkedInAutomator.__new__(LinkedInAutomator)
        automator.driver = object()
        automator._close_modal = lambda: None

        with redirect_stdout(StringIO()):
            with patch("builtins.input", return_value="submitted"):
                self.assertTrue(automator._wait_for_manual_submission())

            with patch("builtins.input", return_value="skip"):
                self.assertFalse(automator._wait_for_manual_submission())


if __name__ == "__main__":
    unittest.main()
