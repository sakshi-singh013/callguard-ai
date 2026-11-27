from __future__ import annotations

from typing import Dict, List, Literal, Tuple

from backend.schemas import GeminiAuditOutput, ScoreDeduction

_MOOD_RANK = {
    "Angry": 0,
    "Frustrated": 1,
    "Neutral": 2,
    "Calm": 3,
    "Satisfied": 4,
}


def calculate_risk_score(
    analysis: GeminiAuditOutput,
    rule_penalties: Dict[str, int],
) -> Tuple[int, Literal["LOW", "MEDIUM", "HIGH"], List[ScoreDeduction]]:
    """
    Deterministically compute a 0-100 compliance score in Python instead of
    letting the LLM guess an arbitrary score.
    """
    score = 100
    deductions: List[ScoreDeduction] = []

    # 1. Deduct configured penalty for every FAILED compliance rule
    for evaluation in analysis.rule_evaluations:
        if evaluation.status == "FAIL":
            penalty = rule_penalties.get(evaluation.rule_id, 20)
            score -= penalty
            deductions.append(
                ScoreDeduction(
                    label=f"Failed {evaluation.rule_id}: {evaluation.rule_title}",
                    points=-penalty,
                )
            )

    # 2. Deduct for risky or unauthorized agent promises
    for promise in analysis.promises:
        if promise.made_by == "Agent" and promise.risk_flag == "UNAUTHORIZED":
            score -= 20
            deductions.append(
                ScoreDeduction(
                    label=f"Unauthorized promise: {promise.promise_text[:55]}",
                    points=-20,
                )
            )
        elif promise.made_by == "Agent" and promise.risk_flag == "NEEDS_APPROVAL":
            score -= 10
            deductions.append(
                ScoreDeduction(
                    label=f"Unapproved commitment: {promise.promise_text[:55]}",
                    points=-10,
                )
            )

    # 3. Deduct if customer emotional state worsened by end of call
    start_rank = _MOOD_RANK.get(analysis.mood.start_mood, 2)
    end_rank = _MOOD_RANK.get(analysis.mood.end_mood, 2)
    if end_rank < start_rank:
        score -= 15
        deductions.append(
            ScoreDeduction(
                label=f"Customer mood declined ({analysis.mood.start_mood} -> {analysis.mood.end_mood})",
                points=-15,
            )
        )

    score = max(0, min(100, score))

    if score >= 80:
        risk_level: Literal["LOW", "MEDIUM", "HIGH"] = "LOW"
    elif score >= 50:
        risk_level = "MEDIUM"
    else:
        risk_level = "HIGH"

    return score, risk_level, deductions
