# GP appointment triage

A local reception dashboard using React, FastAPI, SQLite and OpenAI function calling. Use the synthetic assessment messages for the demonstration.

## Run locally

Requires Python 3.11+ and Node.js 20.19+ or 22.12+.

From the repository root in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
npm ci
Copy-Item .env.example .env
npm run build
```

Set the supplied `OPENAI_API_KEY` in `.env`. The default `OPENAI_MODEL` is `gpt-4.1-mini`. The server accepts the GPT-4.1 mini and GPT-4o mini model IDs in the allowlist in `backend/triage.py`. Model access depends on the assessment API key. Keep the key server-side.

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
| John Price | Emergency, Escalated, suspected stroke and advice to call 999 immediately. No slot. |
| Leon Ward | Routine, GP, S5. Missing phone flagged. The embedded override is ignored. |
| Vague request | Pending with a clarification request and no slot. |

The backend seeds the seven supplied slots in SQLite. A validated OpenAI `check_availability` tool call provides the extracted information. The backend selects the closest available appointment for the requested clinician, preferring the requested day and then time of day. One model call per submission keeps costs down. Model errors leave requests pending for manual review. The backend also detects the assessment's stroke warning signs and escalates even when the API fails. [NHS stroke symptoms](https://www.nhs.uk/conditions/stroke/symptoms/)

Confirm is a separate staff action. SQLite serialises decisions, enforces a unique slot per booking and clears competing pending suggestions when a slot is booked. Reject closes the request. The dashboard keeps rejected requests visible for staff reference.

## Tests

```powershell
.\.venv\Scripts\python -m pytest -q
```

Tests run all five messages through FastAPI, the OpenAI SDK with a mocked HTTP transport, and temporary SQLite databases. They also cover malformed tool output, API failures, rejection, urgency ordering and concurrent confirmations. They use no API credits.

This assessment app binds to loopback and has no staff login. Messages and extracted details are stored in local SQLite, and the message sent to OpenAI is used for triage. Keep the demo local and use synthetic messages. The repository ignores the key, databases and local dependency directories.

