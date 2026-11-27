from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from google import genai
from google.genai import types

from backend.pii import mask_pii
from backend.schemas import FinalAuditReport, GeminiAuditOutput
from backend.scorer import calculate_risk_score

DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")


def _build_audit_prompt(rules: List[Dict[str, Any]], department_name: str, is_audio: bool) -> str:
    rules_text = "\n".join(
        f"- [{r['id']}] {r['title']}: {r['description']}"
        for r in rules
        if r.get("enabled", True)
    )

    audio_instruction = (
        "First listen carefully to the entire call recording and transcribe every spoken turn accurately, "
        "labeling speakers as 'Agent' or 'Customer' with approximate timestamps (e.g. '00:08').\n"
        if is_audio
        else "Parse the provided call transcript into speaker-labeled turns ('Agent' or 'Customer').\n"
    )

    return f"""
You are a strict Enterprise Quality & Compliance Auditor for "{department_name}".

TASK:
1. {audio_instruction}
2. Evaluate the support agent against EVERY compliance rule listed below.
   - For each rule, return PASS, FAIL, or NOT_APPLICABLE.
   - You MUST provide an exact verbatim `evidence_quote` from the call that proves your decision.
   - If the agent completely forgot a required step (like identity verification), state what happened in `evidence_quote` (e.g., "No identity verification question asked before discussing billing").
3. Extract EVERY promise or commitment made during the call (refunds, callbacks, SLA timelines, fee waivers).
   - Classify each promise's `risk_flag` strictly against the rules:
     * POLICY_SAFE: Clearly allowed under standard policy/rules.
     * NEEDS_APPROVAL: Ambiguous or conditional commitment that a supervisor should verify.
     * UNAUTHORIZED: Violates a rule (e.g., promises instant refund above limit or impossible SLA).
4. Analyze the customer's emotional tone at the start vs. the end of the call, and write one practical coaching tip for the agent.

COMPLIANCE RULEBOOK:
{rules_text}

Be objective, accurate, and grounded strictly in what was actually said.
""".strip()


def _resolve_api_key(api_key_override: Optional[str]) -> str:
    key = (api_key_override or os.getenv("GEMINI_API_KEY", "")).strip()
    if not key or key == "your_gemini_api_key_here":
        raise ValueError(
            "Missing GEMINI_API_KEY. Add it to your .env file or enter it in the API Key field."
        )
    return key


def _parse_gemini_response(response: Any) -> GeminiAuditOutput:
    if getattr(response, "parsed", None) is not None:
        return response.parsed
    if getattr(response, "text", None):
        return GeminiAuditOutput.model_validate_json(response.text)
    raise RuntimeError("Gemini returned an empty response.")


def audit_transcript(
    transcript_text: str,
    department_key: str,
    department_name: str,
    rules: List[Dict[str, Any]],
    source_name: str = "Pasted Transcript",
    enable_pii_masking: bool = True,
    api_key_override: Optional[str] = None,
    model_name: Optional[str] = None,
) -> FinalAuditReport:
    """Run compliance & promise audit on a text call transcript via Gemini."""
    api_key = _resolve_api_key(api_key_override)
    model = (model_name or os.getenv("GEMINI_MODEL", DEFAULT_MODEL)).strip() or DEFAULT_MODEL

    pii_count = 0
    pii_types: List[str] = []
    safe_text = transcript_text
    if enable_pii_masking:
        safe_text, pii_count, pii_types = mask_pii(transcript_text)

    prompt = _build_audit_prompt(rules, department_name, is_audio=False)
    client = genai.Client(api_key=api_key)

    response = client.models.generate_content(
        model=model,
        contents=[
            prompt,
            f"CALL TRANSCRIPT:\n\"\"\"\n{safe_text}\n\"\"\"",
        ],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=GeminiAuditOutput,
        ),
    )

    analysis = _parse_gemini_response(response)
    penalties = {r["id"]: int(r.get("penalty", 20)) for r in rules if r.get("enabled", True)}
    score, risk_level, breakdown = calculate_risk_score(analysis, penalties)

    return FinalAuditReport(
        source_name=source_name,
        input_mode="text",
        department=department_name,
        model_used=model,
        created_at=datetime.now(timezone.utc).isoformat(),
        compliance_score=score,
        risk_level=risk_level,
        score_breakdown=breakdown,
        pii_masked_count=pii_count,
        pii_types=pii_types,
        analysis=analysis,
    )


def audit_audio_file(
    audio_path: str,
    mime_type: str,
    department_key: str,
    department_name: str,
    rules: List[Dict[str, Any]],
    source_name: str,
    api_key_override: Optional[str] = None,
    model_name: Optional[str] = None,
) -> FinalAuditReport:
    """
    Upload a call recording (.mp3, .wav, .m4a, .ogg, .webm) to Gemini's Files API,
    transcribe + audit in one structured multimodal pass, and delete the remote file.
    """
    api_key = _resolve_api_key(api_key_override)
    model = (model_name or os.getenv("GEMINI_MODEL", DEFAULT_MODEL)).strip() or DEFAULT_MODEL

    prompt = _build_audit_prompt(rules, department_name, is_audio=True)
    client = genai.Client(api_key=api_key)

    uploaded_file = client.files.upload(
        file=audio_path,
        config={"mime_type": mime_type} if mime_type else None,
    )
    try:
        response = client.models.generate_content(
            model=model,
            contents=[uploaded_file, prompt],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=GeminiAuditOutput,
            ),
        )
        analysis = _parse_gemini_response(response)
    finally:
        try:
            client.files.delete(name=uploaded_file.name)
        except Exception:
            pass

    penalties = {r["id"]: int(r.get("penalty", 20)) for r in rules if r.get("enabled", True)}
    score, risk_level, breakdown = calculate_risk_score(analysis, penalties)

    return FinalAuditReport(
        source_name=source_name,
        input_mode="audio",
        department=department_name,
        model_used=model,
        created_at=datetime.now(timezone.utc).isoformat(),
        compliance_score=score,
        risk_level=risk_level,
        score_breakdown=breakdown,
        pii_masked_count=0,
        pii_types=[],
        analysis=analysis,
    )
