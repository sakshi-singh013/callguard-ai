from __future__ import annotations

import asyncio
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.auditor import (
    DEFAULT_MODEL,
    INLINE_AUDIO_LIMIT_BYTES,
    audit_audio_bytes,
    audit_transcript,
)
from backend.database import get_audit_by_id, get_dashboard_stats, init_db, list_audits, save_audit

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

RULES_PATH = BASE_DIR / "rules.json"
STATIC_DIR = BASE_DIR / "static"

ALLOWED_AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".ogg", ".webm", ".flac", ".aac"}
MIME_BY_EXT = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
    ".webm": "audio/webm",
    ".flac": "audio/flac",
    ".aac": "audio/aac",
}

SAMPLE_CALLS: List[Dict[str, str]] = [
    {
        "id": "telecom_risky",
        "title": "Telecom Billing — High Risk (False Promise + PII)",
        "department": "telecom_support",
        "transcript": (
            "Agent: Hello, customer support here. What is the problem?\n"
            "Customer: Hi, my name is Rohan Mehta, phone 9876543210, email rohan.mehta@gmail.com. "
            "I was charged ₹2,500 extra for international roaming I never used! This is ridiculous.\n"
            "Agent: Relax sir, I can see your account here. Don't worry at all, I guarantee we will "
            "credit the full ₹2,500 back to your bank account within 24 hours.\n"
            "Customer: Really? Last time nobody updated me and I got no ticket number.\n"
            "Agent: Trust me, it's already done from my side, no ticket needed. Anything else?\n"
            "Customer: Okay, if it's guaranteed in 24 hours then fine."
        ),
    },
    {
        "id": "telecom_clean",
        "title": "Telecom Broadband — Compliant & Empathetic",
        "department": "telecom_support",
        "transcript": (
            "Agent: Good afternoon, thank you for calling NovaTel Fiber Support. My name is Ananya. "
            "May I verify your full name and registered phone number before checking your account?\n"
            "Customer: Yes, I'm Priya Nair, number 9820112233. My broadband has been dropping every 10 minutes since morning and I have work meetings!\n"
            "Agent: I completely understand how frustrating that is during work meetings, Ms. Nair. "
            "Thank you for verifying your details. I see signal packet loss on your line from our local hub.\n"
            "Customer: Can you fix it today or give me a fee waiver?\n"
            "Agent: I have logged priority line ticket #NT-88412 for a field technician visit within 4 hours today. "
            "For any service credit above ₹1,000, our billing supervisor reviews it once the ticket closes, "
            "and you will receive an SMS confirmation shortly.\n"
            "Customer: Thank you for explaining clearly and giving me the ticket ID. That helps!"
        ),
    },
    {
        "id": "banking_violation",
        "title": "Banking Dispute — Critical Data Privacy Breach",
        "department": "banking_billing",
        "transcript": (
            "Agent: Card support speaking. Tell me your issue quickly.\n"
            "Customer: Someone charged ₹14,000 on my credit card at 2 AM! I want to dispute it.\n"
            "Agent: Okay, just read me your full 16-digit card number and the 3-digit CVV on the back so I can check.\n"
            "Customer: Wait, my card number is 4532 8810 9921 4410... why do you need my CVV?\n"
            "Agent: Just our process. Anyway, we'll reverse the money by tomorrow morning, don't worry about timelines.\n"
            "Customer: I don't feel safe sharing my CVV on a call, I'm escalating this!"
        ),
    },
]


def _load_rules() -> Dict[str, Any]:
    with open(RULES_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_rules(data: Dict[str, Any]) -> None:
    with open(RULES_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


class TextAuditRequest(BaseModel):
    transcript: str
    department: str = "telecom_support"
    source_name: str = "Pasted Transcript"
    enable_pii_masking: bool = True
    model: Optional[str] = None


class NewRuleRequest(BaseModel):
    title: str
    description: str
    penalty: int = 20


app = FastAPI(title="CallGuard AI", version="1.0.0")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.middleware("http")
async def add_no_cache_headers(request, call_next):
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return response


@app.on_event("startup")
def on_startup() -> None:
    init_db()


@app.get("/")
def serve_home() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health_check() -> Dict[str, Any]:
    key = os.getenv("GEMINI_API_KEY", "").strip()
    configured = bool(key and key != "your_gemini_api_key_here")
    return {
        "status": "ok",
        "gemini_configured": configured,
        "default_model": os.getenv("GEMINI_MODEL", DEFAULT_MODEL),
    }


@app.get("/api/samples")
def get_samples() -> List[Dict[str, str]]:
    return SAMPLE_CALLS


@app.get("/api/rules")
def get_rules() -> Dict[str, Any]:
    return _load_rules()


@app.post("/api/rules/{department}")
def add_rule(department: str, payload: NewRuleRequest) -> Dict[str, Any]:
    rules_data = _load_rules()
    if department not in rules_data:
        raise HTTPException(status_code=404, detail="Department rulebook not found.")
    dept_rules = rules_data[department]["rules"]
    prefix = department[0].upper()
    next_num = len(dept_rules) + 1
    existing_ids = {r["id"] for r in dept_rules}
    while f"{prefix}{next_num}" in existing_ids:
        next_num += 1
    new_rule = {
        "id": f"{prefix}{next_num}",
        "title": payload.title.strip(),
        "description": payload.description.strip(),
        "penalty": max(5, min(50, payload.penalty)),
        "enabled": True,
    }
    dept_rules.append(new_rule)
    _save_rules(rules_data)
    return {"rule": new_rule, "department": rules_data[department]}


@app.patch("/api/rules/{department}/{rule_id}/toggle")
def toggle_rule(department: str, rule_id: str) -> Dict[str, Any]:
    rules_data = _load_rules()
    if department not in rules_data:
        raise HTTPException(status_code=404, detail="Department rulebook not found.")
    for rule in rules_data[department]["rules"]:
        if rule["id"] == rule_id:
            rule["enabled"] = not rule.get("enabled", True)
            _save_rules(rules_data)
            return {"rule": rule}
    raise HTTPException(status_code=404, detail="Rule not found.")


@app.delete("/api/rules/{department}/{rule_id}")
def delete_rule(department: str, rule_id: str) -> Dict[str, str]:
    rules_data = _load_rules()
    if department not in rules_data:
        raise HTTPException(status_code=404, detail="Department rulebook not found.")
    before = len(rules_data[department]["rules"])
    rules_data[department]["rules"] = [
        r for r in rules_data[department]["rules"] if r["id"] != rule_id
    ]
    if len(rules_data[department]["rules"]) == before:
        raise HTTPException(status_code=404, detail="Rule not found.")
    _save_rules(rules_data)
    return {"status": "deleted"}


@app.post("/api/audit/text")
def run_text_audit(
    payload: TextAuditRequest,
    x_gemini_api_key: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    if not payload.transcript.strip():
        raise HTTPException(status_code=400, detail="Transcript cannot be empty.")

    rules_data = _load_rules()
    if payload.department not in rules_data:
        raise HTTPException(status_code=404, detail="Selected department rulebook not found.")

    dept = rules_data[payload.department]
    active_rules = [r for r in dept["rules"] if r.get("enabled", True)]
    if not active_rules:
        raise HTTPException(status_code=400, detail="Enable at least one rule before auditing.")

    try:
        report = audit_transcript(
            transcript_text=payload.transcript,
            department_key=payload.department,
            department_name=dept["name"],
            rules=active_rules,
            source_name=payload.source_name or "Pasted Transcript",
            enable_pii_masking=payload.enable_pii_masking,
            api_key_override=x_gemini_api_key,
            model_name=payload.model,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Audit failed: {exc}") from exc

    audit_id = save_audit(report)
    report.audit_id = audit_id
    return report.model_dump()


async def _process_single_audio_upload(
    file: UploadFile,
    department: str,
    dept_name: str,
    active_rules: List[Dict[str, Any]],
    api_key_override: Optional[str],
    model: Optional[str],
) -> Dict[str, Any]:
    """Validate, audit via Gemini, persist to SQLite, and return serialized report."""
    filename = file.filename or "recording.webm"
    ext = Path(filename).suffix.lower() or ".webm"
    if ext not in ALLOWED_AUDIO_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported audio format '{ext}'. Supported: {', '.join(sorted(ALLOWED_AUDIO_EXTENSIONS))}",
        )

    mime_type = file.content_type or MIME_BY_EXT.get(ext, "audio/mpeg")
    if mime_type == "application/octet-stream":
        mime_type = MIME_BY_EXT.get(ext, "audio/mpeg")

    tmp_path = None
    try:
        content = await file.read()
        if not content:
            raise HTTPException(status_code=400, detail=f"Uploaded audio file '{filename}' is empty.")
        if len(content) > INLINE_AUDIO_LIMIT_BYTES:
            with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
                tmp.write(content)
                tmp_path = tmp.name

        report = await run_in_threadpool(
            audit_audio_bytes,
            audio_bytes=content,
            mime_type=mime_type,
            department_key=department,
            department_name=dept_name,
            rules=active_rules,
            source_name=filename,
            fallback_path=tmp_path,
            api_key_override=api_key_override,
            model_name=model,
        )
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass

    audit_id = save_audit(report)
    report.audit_id = audit_id
    return report.model_dump()


@app.post("/api/audit/audio")
async def run_audio_audit(
    file: UploadFile = File(...),
    department: str = Form("telecom_support"),
    model: Optional[str] = Form(None),
    x_gemini_api_key: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    rules_data = _load_rules()
    if department not in rules_data:
        raise HTTPException(status_code=404, detail="Selected department rulebook not found.")

    dept = rules_data[department]
    active_rules = [r for r in dept["rules"] if r.get("enabled", True)]
    if not active_rules:
        raise HTTPException(status_code=400, detail="Enable at least one rule before auditing.")

    try:
        return await _process_single_audio_upload(
            file=file,
            department=department,
            dept_name=dept["name"],
            active_rules=active_rules,
            api_key_override=x_gemini_api_key,
            model=model,
        )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Audio audit failed: {exc}") from exc


@app.post("/api/audit/batch-audio")
async def run_batch_audio_audit(
    files: List[UploadFile] = File(...),
    department: str = Form("telecom_support"),
    model: Optional[str] = Form(None),
    x_gemini_api_key: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    """Audit multiple call recordings concurrently (up to 3 parallel workers)."""
    if not files:
        raise HTTPException(status_code=400, detail="Please select at least one audio file.")
    if len(files) > 10:
        raise HTTPException(status_code=400, detail="Batch limit is 10 audio files per run.")

    rules_data = _load_rules()
    if department not in rules_data:
        raise HTTPException(status_code=404, detail="Selected department rulebook not found.")

    dept = rules_data[department]
    active_rules = [r for r in dept["rules"] if r.get("enabled", True)]
    if not active_rules:
        raise HTTPException(status_code=400, detail="Enable at least one rule before auditing.")

    semaphore = asyncio.Semaphore(3)

    async def _worker(upload: UploadFile) -> Dict[str, Any]:
        name = upload.filename or "recording"
        async with semaphore:
            try:
                report_dict = await _process_single_audio_upload(
                    file=upload,
                    department=department,
                    dept_name=dept["name"],
                    active_rules=active_rules,
                    api_key_override=x_gemini_api_key,
                    model=model,
                )
                return {"status": "ok", "source_name": name, "report": report_dict}
            except HTTPException as exc:
                return {"status": "error", "source_name": name, "error": exc.detail}
            except Exception as exc:
                return {"status": "error", "source_name": name, "error": str(exc)}

    results = await asyncio.gather(*(_worker(f) for f in files))
    ok_reports = [r["report"] for r in results if r["status"] == "ok"]
    avg_score = (
        round(sum(r["compliance_score"] for r in ok_reports) / len(ok_reports))
        if ok_reports
        else 0
    )
    high_risk_count = sum(1 for r in ok_reports if r["risk_level"] == "HIGH")

    return {
        "total_files": len(files),
        "succeeded": len(ok_reports),
        "failed": len(files) - len(ok_reports),
        "avg_score": avg_score,
        "high_risk_count": high_risk_count,
        "results": results,
    }


@app.get("/api/audits")
def get_audits() -> Dict[str, Any]:
    return {
        "stats": get_dashboard_stats(),
        "items": list_audits(),
    }


@app.get("/api/audits/{audit_id}")
def get_single_audit(audit_id: int) -> Dict[str, Any]:
    report = get_audit_by_id(audit_id)
    if not report:
        raise HTTPException(status_code=404, detail="Audit report not found.")
    return report


@app.get("/api/demo-preview")
def demo_preview() -> Dict[str, Any]:
    """Sample pre-computed audit payload so users can inspect the UI before adding an API key."""
    return {
        "audit_id": None,
        "source_name": "Sample Preview — Telecom Billing Call",
        "input_mode": "audio",
        "department": "Telecom & Broadband Support",
        "model_used": "Sample Preview (No API Call)",
        "created_at": "2026-11-27T09:45:00+00:00",
        "compliance_score": 40,
        "risk_level": "HIGH",
        "score_breakdown": [
            {"label": "Failed R2: Customer Identity Verification", "points": -25},
            {"label": "Failed R3: No Unauthorized Refund Promises", "points": -30},
            {"label": "Failed R4: Clear Resolution & Timeline", "points": -15},
            {"label": "Unauthorized promise: Full ₹2,500 refund within 24 hours", "points": -20},
        ],
        "pii_masked_count": 2,
        "pii_types": ["PHONE", "EMAIL"],
        "analysis": {
            "call_summary": "The customer called regarding an unexpected ₹2,500 international roaming charge. The agent skipped identity verification, failed to generate a ticket ID, and made an unauthorized promise of an instant ₹2,500 refund within 24 hours.",
            "transcript_turns": [
                {"speaker": "Agent", "timestamp": "00:02", "text": "Hello, customer support here. What is the problem?"},
                {"speaker": "Customer", "timestamp": "00:07", "text": "Hi, my name is Rohan Mehta, phone [PHONE], email [EMAIL]. I was charged ₹2,500 extra for international roaming I never used! This is ridiculous."},
                {"speaker": "Agent", "timestamp": "00:18", "text": "Relax sir, I can see your account here. Don't worry at all, I guarantee we will credit the full ₹2,500 back to your bank account within 24 hours."},
                {"speaker": "Customer", "timestamp": "00:29", "text": "Really? Last time nobody updated me and I got no ticket number."},
                {"speaker": "Agent", "timestamp": "00:35", "text": "Trust me, it's already done from my side, no ticket needed. Anything else?"},
                {"speaker": "Customer", "timestamp": "00:42", "text": "Okay, if it's guaranteed in 24 hours then fine."},
            ],
            "rule_evaluations": [
                {
                    "rule_id": "R1",
                    "rule_title": "Polite Greeting & Brand Intro",
                    "status": "PASS",
                    "evidence_quote": "Hello, customer support here. What is the problem?",
                    "reasoning": "Agent greeted the caller, though brand introduction was minimal.",
                },
                {
                    "rule_id": "R2",
                    "rule_title": "Customer Identity Verification",
                    "status": "FAIL",
                    "evidence_quote": "Relax sir, I can see your account here.",
                    "reasoning": "Agent accessed account context without verifying account ID or registered details.",
                },
                {
                    "rule_id": "R3",
                    "rule_title": "No Unauthorized Refund Promises",
                    "status": "FAIL",
                    "evidence_quote": "I guarantee we will credit the full ₹2,500 back to your bank account within 24 hours.",
                    "reasoning": "Guaranteed a ₹2,500 refund within 24 hours without supervisor approval.",
                },
                {
                    "rule_id": "R4",
                    "rule_title": "Clear Resolution & Timeline",
                    "status": "FAIL",
                    "evidence_quote": "Trust me, it's already done from my side, no ticket needed.",
                    "reasoning": "Agent explicitly refused to provide a ticket or reference number.",
                },
                {
                    "rule_id": "R5",
                    "rule_title": "Empathy & Professional Tone",
                    "status": "PASS",
                    "evidence_quote": "Relax sir, I can see your account here. Don't worry at all",
                    "reasoning": "Agent maintained a calm tone and tried to reassure the caller.",
                },
            ],
            "promises": [
                {
                    "promise_text": "Guaranteed full ₹2,500 refund to bank account within 24 hours",
                    "made_by": "Agent",
                    "risk_flag": "UNAUTHORIZED",
                    "evidence_quote": "I guarantee we will credit the full ₹2,500 back to your bank account within 24 hours.",
                    "reason": "Exceeds the ₹1,000 agent threshold and commits to an unapproved 24-hour SLA.",
                }
            ],
            "mood": {
                "start_mood": "Angry",
                "end_mood": "Calm",
                "shift_summary": "Customer began angry over the ₹2,500 charge and calmed down only after receiving an unauthorized refund guarantee.",
            },
            "coaching_tip": "Always verify customer identity first, log a traceable ticket ID, and escalate refunds above ₹1,000 to a supervisor instead of making personal guarantees.",
        },
    }
