# Browser Assistant

This is a starter Chrome-compatible extension that reads a locally exported profile from `browser_assistant/data/profile.json` and displays matching saved answers while the user is reviewing a job application page.

## What it does

- shows an overlay with saved answers that appear relevant to visible form questions
- provides a user-triggered `Fill visible fields` action for text inputs, textareas, selects, checkboxes, and radio choices
- shows fit context for reviewed shortlisted jobs when the current page matches title and company
- warns if the current company matches a restricted company
- reminds the user that review is still required before submission

## What it does not do

- it does not auto-submit applications
- it does not upload resume files because browser security requires a user-selected local file
- it does not attempt to bypass captcha, MFA, consent prompts, or rate limits
- it does not include stealth timing logic

## Setup

1. Export the latest profile data:

```powershell
py -m jobhunt_assistant.cli export-shortlist --limit 20
py -m jobhunt_assistant.cli export-browser-profile
Copy-Item .jobhunt\browser_profile.json browser_assistant\data\profile.json -Force
```

2. Open `chrome://extensions`.
3. Turn on Developer mode.
4. Click `Load unpacked`.
5. Choose the `browser_assistant` folder.

## Notes

- If you change your profile or answers, export again and reload the extension.
- The helper is intentionally conservative and should be treated as an assistive layer, not an unattended bot.
