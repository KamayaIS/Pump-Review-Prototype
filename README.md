# Pump Troubleshooting Review Prototype

A Streamlit class prototype that turns a manager's pump report into an evidence-linked troubleshooting brief, lets a human review and edit suggested causes and follow-up, and exports the approved maintenance handoff as a Word document.

## Run on macOS

From the cloned repository folder, open a terminal and run:

```zsh
python3 -m venv .venv
./.venv/bin/python -m pip install -r requirements.txt
cp -n .env.example .env
```

Open `.env` in VS Code, add your API key after `OPENAI_API_KEY=`, and save it. Keep this file private; it is excluded from Git. Then start the app:

```zsh
set -a
source .env
set +a
./.venv/bin/python -m streamlit run app.py
```

The app opens in your browser. It does not call the API on startup. A request is sent when you select **Generate AI analysis**. Set `PUMP_REVIEW_MODEL` in your local environment if you want to use another model available to your API project.

## Demo workflow

The app separates the manager report, AI analysis, human review, and reviewed maintenance handoff. Reviewers can accept or reject AI causes and follow-up, add their own entries, edit the handoff summary, and download the approved report as a `.docx` file.

P-104 and P-105 are fictional assets modeled on a Grundfos CR pump and CUE drive. Their maintenance and shift records are synthetic. Manufacturer alarm definitions and fictional work-order labels are kept in separate sections of `manufacturer_codes.json`. DOE guidance paraphrases and source links are in `doe_passages.json`.

The local source PDFs are optional reading material and are not required to run the app. They are kept in the ignored `reference_material/` folder and are not included in the GitHub repository. The app carries source titles, page references, paraphrases, and links in its local JSON data.

This is a class prototype for evidence gathering and qualified human review. It is not equipment control software or a substitute for site procedures.

## Repository contents

- `app.py` — Streamlit workflow and handoff export
- `first_draft.py` — source context loading and initial analysis utilities
- `pump_review_schema.py` — Pydantic request, evidence, and response models
- `asset_registry.json`, `maintenance_records.json`, `manufacturer_codes.json` — local synthetic demo data and code catalog
- `doe_passages.json`, `synthetic_work_orders.json` — source context and synthetic examples
- `requirements.txt` — Python dependencies
