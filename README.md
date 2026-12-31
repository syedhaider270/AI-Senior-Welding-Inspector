# WeldInspect AI

Upload a weld photo, review the AI's findings, get a rules-based verdict, download a PDF or
Word report and ask questions. One CrewAI agent, Gemini, Streamlit.

**This is a screening aid, not a certified inspection.** A photo cannot reveal internal defects.

## How it works
| Step | Done by |
|---|---|
| Image quality gate | Python (`src/image_check.py`) |
| Defect detection | The agent (`src/agent.py`) |
| Review and measurements | Inspector (Findings tab) |
| Verdict | Python (`src/rules.py` + `config/rules.yaml`) |
| Causes, repair, prevention, NDE advice | The agent |
| Questions and answers | The agent |

## First: verify the rules
All rules ship with `verified: false`, so verdicts read **Pending verification**. Complete
`config/rules.yaml` from your licensed copy of ASME Section VIII Div. 1 (instructions are at
the top of the file) and have a qualified inspector approve it. Section IX data is recorded
in the report but not assessed.

## Run locally (Python 3.12)
```bash
python3.12 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # then add your key
streamlit run app.py
```
Get a key from Google AI Studio. A `.env` file with `GEMINI_API_KEY=...` also works.
Tests (no API calls): `python -m pytest`

## Push to GitHub
Create an empty repository on GitHub, then from this folder:
```bash
git init
git add .
git status        # .env and secrets.toml must NOT be listed
git commit -m "WeldInspect AI"
git branch -M main
git remote add origin https://github.com/<you>/weldinspect.git
git push -u origin main
```

## Deploy on Streamlit Community Cloud
1. At share.streamlit.io choose **Create app** and pick the repository, branch `main`, file `app.py`.
2. Under **Advanced settings** select **Python 3.12**.
3. Paste into **Secrets**:
```toml
GEMINI_API_KEY = "your-key"
APP_PASSWORD = "a-password"   # recommended: stops strangers using your quota
```

## Before relying on it
- Run 30 to 50 photos you have already judged and count missed defects, especially cracks.
- Tune the blur and brightness thresholds in `src/image_check.py` on your own photos.
- Check the box positions; model-drawn boxes can be approximate.
- Get approval before uploading company photos. Free-tier content may be used by Google.

## Limits
- Rules that depend on defect length, count or spacing are not modelled; judge them by hand.
- Nothing is stored server-side. Download the report before closing the page.
- Characters outside Western European alphabets show as `?` in reports.
