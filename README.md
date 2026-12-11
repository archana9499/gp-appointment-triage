# GP appointment triage

A local reception dashboard using React, FastAPI, SQLite and OpenAI function calling. Use the synthetic assessment messages for the demonstration.

## Run locally

Use Python 3.12 and Node.js 20.19+ or 22.12+. Run the Python commands through the project's virtual environment.

From the repository root in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
npm ci
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
npm run build
```

Set the supplied `OPENAI_API_KEY` in `.env`. The default `OPENAI_MODEL` is `gpt-4.1-mini`. The server accepts the GPT-4.1 mini and GPT-4o mini model IDs in the allowlist in `backend/triage.py`. Model access depends on the assessment API key. Keep the key server-side.

Set `STAFF_USERNAME` and a unique `STAFF_PASSWORD` of at least 12 characters in `.env` before the first run. Startup creates or updates that staff account, and changing its password revokes its sessions. The database stores salted password hashes and hashed session tokens. Set `STAFF_SECURE_COOKIE=true` when serving over HTTPS. Leave it false for the local HTTP demo.

Set optional `TRIAGE_REFERENCE_DATE` to an ISO calendar date for a repeatable demonstration. For example, `2027-01-01` makes “next week” the week beginning Monday 4 January 2027. Otherwise the app uses the server's local date at intake. Requests retain the original relative phrase and the reference date used to resolve it.

```powershell
.\.venv\Scripts\python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

Open [the dashboard](http://127.0.0.1:8000). For React development, run `npm run dev` in a second terminal and open [the Vite dev server](http://127.0.0.1:5173). The default database is `data/triage.sqlite3`. Set `TRIAGE_DB_PATH` to a fresh filename before launching for a clean demonstration.

## Demonstration

Paste the five synthetic messages in the order listed in [the test fixtures](tests/test_triage.py).

| Message | Expected result |
| --- | --- |
| Sarah Collins | Routine, Nurse, S1. Click **Confirm** before submitting Raj. |
| Raj Mehta | Routine, Nurse, S2 as an alternative because Tuesday morning is unavailable. |
| John Price | Emergency, Escalated, suspected stroke and advice to call 999 immediately. Shows “today” and its resolved date. No slot. |
| Leon Ward | Routine, GP, S5. Missing phone flagged and confirmation disabled. The embedded override is ignored. |
| Vague request | Pending with a clarification request and no slot. Shows “next week” and its resolved week. |

The backend seeds the seven supplied slots in SQLite. A validated OpenAI `check_availability` tool call provides the extracted information. The backend selects the closest available appointment for the requested clinician, preferring the requested day and then time of day. One model call per submission keeps costs down. Model errors leave requests pending for manual review. The backend also detects the assessment's stroke warning signs and escalates even when the API fails. [NHS stroke symptoms](https://www.nhs.uk/conditions/stroke/symptoms/)

Confirm is a separate staff action and requires the patient's name, date of birth, phone number, and reason. Open **Request missing details** to copy the patient-facing message. When the patient replies, enter the supplied details and choose **Save and re-triage**. This updates the same request, preserves the original message, and leaves any outstanding fields empty. Each update uses one AI call. If it fails, the entered details are retained for **Retry AI triage**. Escalated requests have no clarification or booking controls.

SQLite serialises decisions, enforces a unique slot per booking and clears competing pending suggestions when a slot is booked. Reject closes the request. The dashboard keeps rejected requests visible for staff reference.

Open **Audit history** on a decided request to see who confirmed or rejected it and when (UTC). The audit event and decision commit together. Existing decisions made before audit logging have no audit entry.

Use **Retry AI triage** for a failed AI request. Each retry makes one AI call and updates the same request ID. The local single-worker server blocks overlapping retries for the same request. Successful, rejected, and escalated requests are ineligible for retry.

## Tests

```powershell
.\.venv\Scripts\python -m pytest -q
```

Tests run all five messages through FastAPI, the OpenAI SDK with a mocked HTTP transport, and temporary SQLite databases. They also cover relative dates, missing details, emergency API restrictions, retry behaviour, malformed output, API failures, rejection, urgency ordering, and concurrent confirmations. They use no API credits.

This assessment app binds to loopback. Messages and extracted details are stored in local SQLite, and the message sent to OpenAI is used for triage. Keep the demo local and use synthetic messages. The repository ignores credentials, databases and local dependency directories.

