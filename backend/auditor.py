from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from google import genai
from google.genai import types

from backend.pii import mask_pii
from backend.schemas import FinalAuditReport, GeminiAuditOutput
from backend.scorer import calculate_risk_score

DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

FALLBACK_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.6-flash",
    "gemini-4-hydrogen",
    "gemini-3.8-flash",
]

INLINE_AUDIO_LIMIT_BYTES = 12 * 1024 * 1024  # 12 MB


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


def _is_retryable_model_error(err: Exception) -> bool:
    msg = str(err).upper()
    markers = (
        "503",
        "429",
        "UNAVAILABLE",
        "HIGH DEMAND",
        "RESOURCE_EXHAUSTED",
        "OVERLOADED",
        "NOT_FOUND",
        "404",
        "TIMEOUT",
        "TIMED OUT",
        "DEADLINE_EXCEEDED",
    )
    return any(m in msg for m in markers)


def _generate_with_fallback(
    client: genai.Client,
    primary_model: str,
    contents: List[Any],
) -> Tuple[GeminiAuditOutput, str]:
    """Try primary_model first, then fall back on 503/429/timeout spikes."""
    candidates: List[str] = []
    for m in [primary_model] + FALLBACK_MODELS:
        if m and m not in candidates:
            candidates.append(m)

    last_error: Optional[Exception] = None
    for idx, candidate in enumerate(candidates[:3]):
        try:
            response = client.models.generate_content(
                model=candidate,
                contents=contents,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=GeminiAuditOutput,
                    http_options=types.HttpOptions(timeout=20000),
                ),
            )
            parsed = _parse_gemini_response(response)
            label = candidate if idx == 0 else f"{candidate} (fallback)"
            return parsed, label
        except Exception as exc:
            last_error = exc
            if not _is_retryable_model_error(exc):
                raise
            if idx < len(candidates[:3]) - 1:
                time.sleep(0.5)

    raise RuntimeError(f"All Gemini models busy or timed out. Last error: {last_error}")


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

    analysis, model_used = _generate_with_fallback(
        client=client,
        primary_model=model,
        contents=[
            prompt,
            f"CALL TRANSCRIPT:\n\"\"\"\n{safe_text}\n\"\"\"",
        ],
    )

    penalties = {r["id"]: int(r.get("penalty", 20)) for r in rules if r.get("enabled", True)}
    score, risk_level, breakdown = calculate_risk_score(analysis, penalties)

    return FinalAuditReport(
        source_name=source_name,
        input_mode="text",
        department=department_name,
        model_used=model_used,
        created_at=datetime.now(timezone.utc).isoformat(),
        compliance_score=score,
        risk_level=risk_level,
        score_breakdown=breakdown,
        pii_masked_count=pii_count,
        pii_types=pii_types,
        analysis=analysis,
    )


def audit_audio_bytes(
    audio_bytes: bytes,
    mime_type: str,
    department_key: str,
    department_name: str,
    rules: List[Dict[str, Any]],
    source_name: str,
    fallback_path: Optional[str] = None,
    api_key_override: Optional[str] = None,
    model_name: Optional[str] = None,
) -> FinalAuditReport:
    """
    Analyze a call recording directly using inline audio bytes (fast path <= 12 MB)
    or Gemini Files API for larger audio files.
    """
    api_key = _resolve_api_key(api_key_override)
    model = (model_name or os.getenv("GEMINI_MODEL", DEFAULT_MODEL)).strip() or DEFAULT_MODEL

    prompt = _build_audit_prompt(rules, department_name, is_audio=True)
    client = genai.Client(api_key=api_key)

    if len(audio_bytes) <= INLINE_AUDIO_LIMIT_BYTES:
        audio_part = types.Part.from_bytes(data=audio_bytes, mime_type=mime_type)
        analysis, model_used = _generate_with_fallback(
            client=client,
            primary_model=model,
            contents=[audio_part, prompt],
        )
    else:
        if not fallback_path:
            raise ValueError("Audio file exceeds 12 MB inline limit and no temp path was provided.")
        uploaded_file = client.files.upload(
            file=fallback_path,
            config={"mime_type": mime_type} if mime_type else None,
        )
        try:
            analysis, model_used = _generate_with_fallback(
                client=client,
                primary_model=model,
                contents=[uploaded_file, prompt],
            )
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
        model_used=model_used,
        created_at=datetime.now(timezone.utc).isoformat(),
        compliance_score=score,
        risk_level=risk_level,
        score_breakdown=breakdown,
        pii_masked_count=0,
        pii_types=[],
        analysis=analysis,
    )
