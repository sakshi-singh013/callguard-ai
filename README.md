# CallGuard AI — Customer Call Compliance & Promise Auditor

An **AI Engineering** project built for automated customer support quality assurance. Upload a support call recording (`.mp3`, `.wav`, `.m4a`, `.webm`), record live audio in the browser, or paste a call transcript. CallGuard AI uses **Google Gemini Multimodal + Structured Outputs** and a **deterministic Python Risk Scorer** to audit compliance rules, flag unauthorized promises, track customer mood shifts, and cite exact evidence quotes.

## Architecture
1. **Input Layer (`static/` + `main.py`):** Supports audio file upload, live browser microphone recording, and text transcripts with built-in demo calls.
2. **Privacy Guard (`backend/pii.py`):** Automatically masks emails, phone numbers, and card/government IDs in text transcripts before calling external LLM APIs.
3. **Multimodal Gemini Engine (`backend/auditor.py` + `backend/schemas.py`):** Uses `google-genai` with Pydantic `response_schema` to transcribe speakers (`Agent` / `Customer`), evaluate every compliance rule with verbatim evidence quotes, extract promises, and detect emotional shift.
4. **Deterministic Python Scorer (`backend/scorer.py`):** Calculates the `0–100` compliance score and `LOW / MEDIUM / HIGH` risk level in Python from rule penalties, unauthorized promises, and mood decline—rather than letting the LLM invent an arbitrary number.
5. **SQLite Persistence (`backend/database.py`):** Saves all audit reports for historical filtering and KPI tracking.

## Quick Setup
1. Copy `.env.example` to `.env` and add your free key from Google AI Studio:
   ```powershell
   copy .env.example .env
   ```
   *(Or paste your API key directly in the website's **Set Gemini API Key** button for a browser session.)*

2. Run the app using the included virtual environment:
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn main:app --reload --port 8000
   ```

3. Open **http://127.0.0.1:8000** in your browser.
