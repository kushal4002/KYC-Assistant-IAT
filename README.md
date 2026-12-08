# KYC Review Desk

A local KYC refresh and customer information validation workspace for compliance analysts. The dashboard and review queue are calculated from the customer records, evidence, and review policy in the workspace.

## Run on Windows

Install Python 3.10 or newer and Ollama. From PowerShell, open the extracted project directory and run:

~~~powershell
python -m pip install -r requirements.txt
ollama list
python -m review_service.web_app
~~~

Open [the local workspace](http://127.0.0.1:8765). Stop the server with Ctrl+C. To use a different port, run `python -m review_service.web_app --port 8766`.

For questions and answers, Ollama must be running. If either model is missing from `ollama list`, use:

~~~powershell
ollama pull qwen3:4b
ollama pull qwen3-embedding:0.6b
~~~

The first answer may take longer while Ollama loads the models. Validation, document handling, dashboard, and report exports work independently of Ollama. Retrieval uses keyword matching if the embedding model is unavailable.

## Walk through a review

1. Open Maya Patel from the priority queue. Inspect her overdue review, expired identity evidence, and address conflict.
2. Open **Evidence on file** to download an original, review observed fields, or upload a replacement. Use **View / edit fields** to correct an observed field or archive superseded evidence. Archived originals remain downloadable.
3. Open **Ask assistant** in the case and ask **Is the identity document still valid?** Expand the evidence references in the answer to inspect the passages and download originals.
4. Download the review summary. It contains the evidence inventory, findings, and outstanding questions for analyst follow-up.
5. Choose **Add customer** to create a record. Upload evidence and watch the case, charts, and queue update from the new checks.

## Document handling

Upload PDF, UTF-8 TXT, PNG, or JPEG files up to 10 MB. The app indexes text from the first 40 PDF pages and from text files. It extracts unambiguous labeled fields such as `Full name: Maya Patel` and `Expiry date: 2027-08-12`. Use ISO dates in machine-readable evidence. For scans, images, and unusual layouts, enter observed fields from the original file in the case. The app checks those fields and does not perform OCR or authenticate a document.

## Local data and configuration

The first launch creates a SQLite database at `data/kyc.sqlite3` and adds 12 synthetic cases. Set `KYC_DEMO=0` and choose a new database path to start with an empty workspace:

~~~powershell
$env:KYC_DEMO = "0"
$env:KYC_DB = ".\data\empty-workspace.sqlite3"
python -m review_service.web_app
~~~

The application is a single-user, loopback-only prototype. Use synthetic or approved test data. Customer records and originals are stored in a local SQLite file, and case evidence is sent to the configured Ollama endpoint for answers. Production use would require deployment controls for authentication, access, encryption, retention, and auditing.

Edit `evidence_ingestion/review_policy.yaml` (YAML in JSON syntax) and restart the app to change due-soon, expiry, address age, or required-evidence rules. Default thresholds are 30 days for scheduled reviews, 60 days for upcoming expiry, and a 90-day maximum age for proof of address. These are configurable demonstration rules. The assistant prepares an evidence-based draft for analyst review.

| Setting | Default |
| --- | --- |
| `KYC_DB` | `data/kyc.sqlite3` |
| `KYC_DEMO` | `1` |
| `KYC_POLICY` | `evidence_ingestion/review_policy.yaml` |
| `KYC_OLLAMA_URL` | `http://127.0.0.1:11434` |
| `KYC_CHAT_MODEL` | `qwen3:4b` |
| `KYC_EMBED_MODEL` | `qwen3-embedding:0.6b` |

## Project structure

    kyc-review-desk/
    ├── kyc_assistant/         Case context, review checks, and Ollama Q&A
    ├── evidence_ingestion/    Evidence storage, text extraction, and review policy
    ├── evidence_retrieval/    Case evidence chunks, search, and retrieval tests
    ├── review_service/        Local web server and case API
    ├── review_dashboard/      Dashboard and case workspace
    ├── demo_evidence/         Sample PDFs and demo manifest
    │   └── customer_fixtures/
    ├── initialize_kyc_database.py
    ├── ollama_client.py
    └── requirements.txt

The demo evidence folder holds synthetic customer fixtures alongside sample PDFs. The PDFs can be uploaded to a practice case for Jordan Example. Create the record with a birth date of 1990-05-14 and an address of 25 Example Lane to test matching and conflicting documents. The sample address PDFs have a fixed issue date, so their freshness changes over time. SQLite stores originals and extracted evidence after upload.

The service initializes the database automatically. The project also supports these command-line entry points:

~~~powershell
python initialize_kyc_database.py
python -m evidence_ingestion.initialize_workspace
python -m evidence_retrieval.test_case_search
python -m kyc_assistant.ask_case KYC-1041 "Is the identity document still valid?"
python -m review_service.web_app
~~~

The two configuration files use YAML's JSON syntax. Keep this syntax when editing them.
