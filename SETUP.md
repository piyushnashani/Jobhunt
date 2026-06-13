# JobHunt Supervised Easy Apply - Setup & Usage Guide

## Prerequisites

- **Python 3.11+** installed
- **Google Chrome** browser installed
- **Git** installed
- An **LLM API key** (any one of these):
  - Google Gemini API key (free tier available at https://aistudio.google.com/apikey)
  - OpenAI API key
  - Or Ollama running locally

---

## Step 1: Clone the Repository

```powershell
git clone https://github.com/piyushnashani/Jobhunt.git
cd Jobhunt
```

## Step 2: Install the Package

```powershell
py -m pip install -e .
```

This installs the `jobhunt-assistant` package and its dependency (Selenium).

## Step 3: Set Up Your Profile

You have two options:

### Option A: Import from existing JSON files

If you already have `profile.json` and `answers.json` files:

```powershell
py -m jobhunt_assistant.cli import-profile --profile "path\to\profile.json" --answers "path\to\answers.json"
```

See `examples/sample_profile.json` and `examples/sample_answers.json` for the expected format.

### Option B: Interactive onboarding

```powershell
py -m jobhunt_assistant.cli onboard --resume-path "path\to\your_resume.pdf"
```

This walks you through entering your name, email, target roles, salary, etc.

### Option C: Manual setup

```powershell
py -m jobhunt_assistant.cli init
```

Then edit the files in `.jobhunt/`:
- `.jobhunt/profile.json` - your candidate info, job preferences, restricted companies
- `.jobhunt/answers.json` - saved answers for common application questions

## Step 4: Configure Your Profile

Edit `.jobhunt/profile.json` to set:

```json
{
  "candidate": {
    "name": "Your Full Name",
    "email": "your@email.com",
    "phone": "+1234567890",
    "location": "Your City, Country",
    "years_experience_total": 3
  },
  "preferences": {
    "target_titles": ["Data Scientist", "ML Engineer", "AI Engineer"],
    "required_keywords": ["python"],
    "preferred_keywords": ["machine learning", "deep learning", "pytorch"],
    "excluded_keywords": ["unpaid"],
    "minimum_salary": 4000000,
    "minimum_salary_currency": "INR",
    "locations": ["Remote", "India", "United States"],
    "easy_apply_only": true,
    "daily_review_limit": 80
  },
  "restricted_companies": ["Your Current Employer"]
}
```

Edit `.jobhunt/answers.json` with common application form answers:

```json
{
  "work authorization": "No",
  "require visa sponsorship": "Yes",
  "current company": "Your Company",
  "notice period": "2 months",
  "linkedin profile": "https://www.linkedin.com/in/your-profile/",
  "github": "https://github.com/yourusername",
  "years of python experience": "3",
  "years of sql experience": "2",
  "expected salary": "40 lakhs per annum"
}
```

## Step 5: Set Your LLM API Key

The LLM is used to intelligently match form questions to your saved answers. Pick one:

### Google Gemini (recommended - free tier available)
```powershell
$env:GEMINI_API_KEY = "your_gemini_api_key"
```

### OpenAI
```powershell
$env:OPENAI_API_KEY = "your_openai_api_key"
```

### Ollama (local, no API key needed)
```powershell
# Just make sure Ollama is running with a model:
# ollama run llama3.2
$env:LLM_PROVIDER = "ollama"
```

## Step 6: Run Supervised Easy Apply

```powershell
py -m jobhunt_assistant.cli auto-apply --resume "path\to\your_resume.pdf"
```

### What happens:
1. Chrome opens and navigates to LinkedIn login
2. **You log in manually** (the tool waits for you)
3. Once logged in, it automatically:
   - Searches for jobs matching your target titles
   - Evaluates each job against your preferences
   - Skips restricted companies (e.g., your current employer)
   - Opens Easy Apply forms
   - Fills form fields using LLM + your saved answers
   - Uploads your resume
   - Pauses for unanswered questions
   - Stops at the final review screen
   - Waits for you to review and click Submit
   - Waits 25-55 seconds between applications
   - Takes 2-5 minute breaks every 8 applications
   - Stops after 80-100 applications

### Optional flags:

```powershell
# Set custom daily target range
py -m jobhunt_assistant.cli auto-apply --min-daily 50 --max-daily 70

# Use a persistent Chrome profile (keeps you logged in between runs)
py -m jobhunt_assistant.cli auto-apply --chrome-profile "C:\Users\you\chrome-jobhunt"

# Specify resume explicitly
py -m jobhunt_assistant.cli auto-apply --resume "C:\path\to\resume.pdf"
```

---

## Other Useful Commands

```powershell
# View your current profile
py -m jobhunt_assistant.cli show-profile

# View saved answers
py -m jobhunt_assistant.cli list-answers

# Add a new answer
py -m jobhunt_assistant.cli answer-question "years of tensorflow experience" "2"

# View questions the tool couldn't answer (so you can add them)
py -m jobhunt_assistant.cli list-pending

# Store resume path permanently
py -m jobhunt_assistant.cli set-resume "C:\path\to\resume.pdf"

# Export dashboard
py -m jobhunt_assistant.cli export-dashboard-html
```

---

## Safety Features

The tool includes several measures to avoid LinkedIn account issues:

| Feature | Detail |
|---|---|
| Request pacing | Waits between completed applications |
| Batch pauses | 2-5 minute break every 8 applications |
| Daily limit | Stops automatically at 80-100 apps/day |
| Manual submission | Never clicks the final Submit button |
| Visible browser | Keeps review and submission under your control |
| Manual login | You log in yourself, no stored credentials |
| Restricted companies | Blocks applications to specified employers |

## Things That Can Get Your Account Flagged

- Running the tool multiple times in the same day past 100 applications
- Attempting unattended or unusually high-volume submissions
- Applying to the same jobs repeatedly
- Running while your account has any warnings/restrictions
- Ignoring CAPTCHAs or verification prompts (pause the tool and handle them)

---

## Troubleshooting

### "Chrome not found"
Install Chrome or set the Chrome binary path in your system PATH.

### "No target_titles configured"
Run `py -m jobhunt_assistant.cli import-profile --profile your_profile.json` or `onboard`.

### "LLM answer resolution: DISABLED"
Set one of: `GEMINI_API_KEY`, `OPENAI_API_KEY`, or start Ollama locally.
The tool still works without LLM but may miss some form fields.

When a cloud LLM is enabled, candidate details and saved answers needed to
resolve an unknown question are sent to that provider. Use Ollama or disable
LLM credentials if you want all answer matching to stay local.

### Form fields not being filled
Add the missing question/answer pair:
```powershell
py -m jobhunt_assistant.cli answer-question "the question text" "your answer"
```

### Tool stops unexpectedly
Check `.jobhunt/auto_apply_session.json` for the session results and any error details.

---

## File Structure

```
Jobhunt/
├── jobhunt_assistant/
│   ├── cli.py                  # CLI entry point
│   ├── linkedin_automator.py   # LinkedIn browser automation
│   ├── llm_answerer.py         # LLM-powered form answer resolution
│   ├── matcher.py              # Job matching & scoring
│   ├── models.py               # Data models
│   ├── services.py             # Core business logic
│   ├── providers.py            # Job API providers
│   ├── storage.py              # File I/O
│   ├── llm.py                  # Job summarization
│   ├── defaults.py             # Default paths
│   └── templates.py            # Default config templates
├── .jobhunt/                   # Created at runtime
│   ├── profile.json            # Your profile & preferences
│   ├── answers.json            # Saved form answers
│   ├── pending_questions.json  # Unanswered questions
│   ├── auto_apply_session.json # Last auto-apply results
│   └── ...
├── pyproject.toml
├── SETUP.md                    # This file
└── README.md
```
