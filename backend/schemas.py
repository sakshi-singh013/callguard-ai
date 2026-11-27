from __future__ import annotations

from typing import List, Literal, Optional
from pydantic import BaseModel, Field


class TranscriptTurn(BaseModel):
    speaker: Literal["Agent", "Customer", "Unknown"] = Field(
        description="Speaker role in the call."
    )
    timestamp: Optional[str] = Field(
        default=None,
        description="Approximate timestamp like '00:12' if audio, or null for text.",
    )
    text: str = Field(description="Exact spoken or written utterance.")


class RuleEvaluation(BaseModel):
    rule_id: str = Field(description="ID of the rule from the provided checklist, e.g. R1.")
    rule_title: str = Field(description="Short title of the rule.")
    status: Literal["PASS", "FAIL", "NOT_APPLICABLE"] = Field(
        description="Whether the agent followed the rule."
    )
    evidence_quote: str = Field(
        description="Exact verbatim quote from the call supporting PASS or FAIL. If missed completely, state 'No matching statement found in call'."
    )
    reasoning: str = Field(description="Brief 1-sentence explanation of why it passed or failed.")


class PromiseItem(BaseModel):
    promise_text: str = Field(description="Clear summary of the commitment or promise made.")
    made_by: Literal["Agent", "Customer"] = Field(
        description="Who made the promise."
    )
    risk_flag: Literal["POLICY_SAFE", "NEEDS_APPROVAL", "UNAUTHORIZED"] = Field(
        description="Risk classification of the promise against the provided rules."
    )
    evidence_quote: str = Field(
        description="Exact verbatim quote from the call where this promise was stated."
    )
    reason: str = Field(description="Brief explanation of the risk classification.")


class MoodAnalysis(BaseModel):
    start_mood: Literal["Calm", "Neutral", "Frustrated", "Angry"] = Field(
        description="Customer's emotional tone at the start of the call."
    )
    end_mood: Literal["Satisfied", "Calm", "Neutral", "Frustrated", "Angry"] = Field(
        description="Customer's emotional tone at the end of the call."
    )
    shift_summary: str = Field(
        description="1-sentence explanation of how and why the customer's mood shifted."
    )


class GeminiAuditOutput(BaseModel):
    """Structured schema enforced directly on Gemini's JSON response."""

    call_summary: str = Field(description="Concise 2-sentence summary of the call.")
    transcript_turns: List[TranscriptTurn] = Field(
        description="Full speaker-labeled transcript of the call."
    )
    rule_evaluations: List[RuleEvaluation] = Field(
        description="Evaluation of every rule in the provided rulebook."
    )
    promises: List[PromiseItem] = Field(
        description="List of promises or commitments extracted from the call."
    )
    mood: MoodAnalysis = Field(description="Customer sentiment shift from start to end.")
    coaching_tip: str = Field(
        description="One actionable coaching tip for the support agent."
    )


class ScoreDeduction(BaseModel):
    label: str
    points: int


class FinalAuditReport(BaseModel):
    """Complete audit report stored in SQLite and returned to the frontend."""

    audit_id: Optional[int] = None
    source_name: str
    input_mode: Literal["audio", "text"]
    department: str
    model_used: str
    created_at: str
    compliance_score: int
    risk_level: Literal["LOW", "MEDIUM", "HIGH"]
    score_breakdown: List[ScoreDeduction]
    pii_masked_count: int
    pii_types: List[str]
    analysis: GeminiAuditOutput
