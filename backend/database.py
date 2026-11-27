from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.schemas import FinalAuditReport

DB_PATH = Path(__file__).resolve().parent.parent / "audits.db"


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Create the audits table if it doesn't exist."""
    with _get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS audits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_name TEXT NOT NULL,
                input_mode TEXT NOT NULL,
                department TEXT NOT NULL,
                model_used TEXT NOT NULL,
                compliance_score INTEGER NOT NULL,
                risk_level TEXT NOT NULL,
                pii_masked_count INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                report_json TEXT NOT NULL
            )
            """
        )
        conn.commit()


def save_audit(report: FinalAuditReport) -> int:
    """Persist a completed audit report and return its generated row ID."""
    init_db()
    with _get_conn() as conn:
        cursor = conn.execute(
            """
            INSERT INTO audits (
                source_name, input_mode, department, model_used,
                compliance_score, risk_level, pii_masked_count,
                created_at, report_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                report.source_name,
                report.input_mode,
                report.department,
                report.model_used,
                report.compliance_score,
                report.risk_level,
                report.pii_masked_count,
                report.created_at,
                report.model_dump_json(),
            ),
        )
        conn.commit()
        return int(cursor.lastrowid)


def list_audits(limit: int = 30) -> List[Dict[str, Any]]:
    """Return lightweight summaries of recent audits plus overall KPI stats."""
    init_db()
    with _get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, source_name, input_mode, department, model_used,
                   compliance_score, risk_level, pii_masked_count, created_at, report_json
            FROM audits
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

    items: List[Dict[str, Any]] = []
    for row in rows:
        parsed = json.loads(row["report_json"])
        analysis = parsed.get("analysis", {})
        promises = analysis.get("promises", [])
        risky_promises = sum(
            1 for p in promises if p.get("risk_flag") in ("UNAUTHORIZED", "NEEDS_APPROVAL")
        )
        items.append(
            {
                "audit_id": row["id"],
                "source_name": row["source_name"],
                "input_mode": row["input_mode"],
                "department": row["department"],
                "model_used": row["model_used"],
                "compliance_score": row["compliance_score"],
                "risk_level": row["risk_level"],
                "pii_masked_count": row["pii_masked_count"],
                "created_at": row["created_at"],
                "call_summary": analysis.get("call_summary", ""),
                "promises_count": len(promises),
                "risky_promises_count": risky_promises,
                "mood": analysis.get("mood", {}),
            }
        )
    return items


def get_audit_by_id(audit_id: int) -> Optional[Dict[str, Any]]:
    """Fetch a single full audit report by ID."""
    init_db()
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT id, report_json FROM audits WHERE id = ?",
            (audit_id,),
        ).fetchone()

    if not row:
        return None
    data = json.loads(row["report_json"])
    data["audit_id"] = row["id"]
    return data


def get_dashboard_stats() -> Dict[str, Any]:
    """Compute aggregate KPIs from saved audits."""
    init_db()
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT compliance_score, risk_level, report_json FROM audits"
        ).fetchall()

    total = len(rows)
    if total == 0:
        return {
            "total_calls": 0,
            "avg_score": 0,
            "high_risk_calls": 0,
            "promises_flagged": 0,
        }

    avg_score = round(sum(r["compliance_score"] for r in rows) / total)
    high_risk = sum(1 for r in rows if r["risk_level"] == "HIGH")
    promises_flagged = 0
    for r in rows:
        data = json.loads(r["report_json"])
        for p in data.get("analysis", {}).get("promises", []):
            if p.get("risk_flag") in ("UNAUTHORIZED", "NEEDS_APPROVAL"):
                promises_flagged += 1

    return {
        "total_calls": total,
        "avg_score": avg_score,
        "high_risk_calls": high_risk,
        "promises_flagged": promises_flagged,
    }
