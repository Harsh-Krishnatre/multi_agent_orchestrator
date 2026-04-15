"""Response formatting utilities for consistent API responses."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, Generator, Optional


def _format_rows_as_text(rows: list[Dict[str, Any]]) -> str:
    """Format database rows as a Markdown pipe table."""
    max_rows = min(len(rows), 25)
    data = [row for row in rows[:max_rows] if isinstance(row, dict)]
    if not data:
        return ""

    headers: list[str] = []
    seen: set = set()
    for row in data:
        for k in row.keys():
            if k not in seen:
                headers.append(k)
                seen.add(k)
    if not headers:
        return ""

    def _cell(v: Any) -> str:
        return str(v).replace("|", "\\|").strip() if v is not None else ""

    def _header(k: str) -> str:
        return k.replace("_", " ").title()

    header_row = "| " + " | ".join(_header(h) for h in headers) + " |"
    sep_row    = "| " + " | ".join("---" for _ in headers) + " |"
    body_rows  = [
        "| " + " | ".join(_cell(row.get(h, "")) for h in headers) + " |"
        for row in data
    ]
    table = "\n".join([header_row, sep_row] + body_rows)
    return f"## Query Results\n\n{table}\n\n**References:** N/A"


def _maybe_format_json_synthesis(answer: str) -> str:
    if not isinstance(answer, str):
        return ""
    raw = answer.strip()
    if not raw:
        return ""
    if not ((raw.startswith("[") and raw.endswith("]")) or (raw.startswith("{") and raw.endswith("}"))):
        return answer

    try:
        parsed = json.loads(raw)
    except Exception:
        return answer

    if isinstance(parsed, list) and parsed and all(isinstance(item, dict) for item in parsed):
        chunk_keys = {"file", "chunk", "text", "score", "payload", "page_id"}
        if chunk_keys & set(parsed[0].keys()):
            return ""
        formatted = _format_rows_as_text(parsed)
        return formatted or answer
    return answer


def _enforce_response_structure(text: str) -> str:
    """Ensure the response has required sections: title, summary, references."""
    if not text or not text.strip():
        return text

    t = text.strip()

    body_lines = [ln for ln in t.splitlines() if ln.strip() and not ln.startswith("#")]
    has_pipe_table = any(ln.strip().startswith("|") for ln in body_lines[:4])

    has_title = bool(re.match(r"^#{1,3}\s+", t))
    if not has_title:
        first_line = next((ln.strip() for ln in t.splitlines() if ln.strip()), "Answer")
        title_words = first_line.split()[:8]
        title = " ".join(title_words).rstrip(".:,;")
        t = f"## {title}\n\n{t}"

    if not has_pipe_table:
        has_summary = bool(re.search(r"\*\*Summary\.?\*\*", t, re.IGNORECASE))
        if not has_summary:
            lines = t.splitlines()
            para_start = 0
            for i, line in enumerate(lines):
                if line.startswith("#"):
                    para_start = i + 1
                    break
            para_lines = []
            for line in lines[para_start:]:
                stripped = line.strip()
                if not stripped:
                    if para_lines:
                        break
                    continue
                if stripped.startswith(("#", "-", "*", "|", "**References")):
                    break
                para_lines.append(stripped)
            if para_lines:
                original_para = " ".join(para_lines)
                t = t.replace(original_para, f"**Summary:** {original_para}", 1)

    has_refs = bool(re.search(r"\*\*References?\.?\*\*", t, re.IGNORECASE))
    if not has_refs:
        t = t.rstrip() + "\n\n**References:** N/A"

    return t


def _resolve_answer(merged: Dict[str, Any]) -> str:
    answer = merged.get("synthesis")
    if answer:
        formatted = _maybe_format_json_synthesis(answer)
        if formatted:
            return _enforce_response_structure(formatted)
    return "I found relevant information but could not produce a clean summary. Please try rephrasing your question."


def _build_chat_payload(
    *,
    merged: Dict[str, Any],
    request_id: Optional[str],
    status: Optional[str],
    sources: Any,
    plan_used: Dict[str, Any],
    session_id: Optional[str],
) -> Dict[str, Any]:
    return {
        "response": _resolve_answer(merged),
        "sources": sources,
        "plan_used": plan_used,
        "request_id": request_id,
        "status": status,
        "session_id": session_id,
    }


def format_registration_response(record: Any, resource_type: str) -> Dict[str, Any]:
    """Format a standard registration response for agents or datasources."""
    return {
        "status": "registered",
        resource_type: {
            "id": record.id,
            **record.payload,
            "created_at": record.created_at,
        },
    }


def format_chat_response(result: Dict[str, Any], session_id: Optional[str] = None) -> Dict[str, Any]:
    """Format chat response from orchestrator result."""
    merged = result.get("merged_result", {})
    sources = merged.get("successful_sources") or result.get("selected_sources") or result.get("sources") or []
    plan_used = {
        source: payload.get("plan")
        for source, payload in result.get("agent_results", {}).items()
        if payload.get("plan") is not None
    }
    return _build_chat_payload(
        merged=merged,
        request_id=result.get("request_id"),
        status=result.get("status"),
        sources=sources,
        plan_used=plan_used,
        session_id=session_id,
    )


def format_chat_response_from_status(status_snapshot: Dict[str, Any], session_id: Optional[str] = None) -> Dict[str, Any]:
    """Format chat response from lifecycle status snapshot (streaming path)."""
    merged = status_snapshot.get("merged_result", {}) if isinstance(status_snapshot, dict) else {}
    sources = merged.get("successful_sources") or []
    return _build_chat_payload(
        merged=merged,
        request_id=status_snapshot.get("request_id"),
        status=status_snapshot.get("status"),
        sources=sources,
        plan_used={},
        session_id=session_id,
    )


def format_sse_event(event: str, data: Dict[str, Any], event_id: Optional[str] = None) -> str:
    """Format a Server-Sent Events payload string."""
    lines = []
    if event_id is not None:
        lines.append(f"id: {event_id}")
    lines.append(f"event: {event}")
    lines.append(f"data: {json.dumps(data, ensure_ascii=False)}")
    return "\n".join(lines) + "\n\n"


def iter_text_chunks(text: str, words_per_chunk: int = 8) -> Generator[str, None, None]:
    """Yield text in small word chunks for streaming token-like updates."""
    if not text:
        return
    words = text.split()
    for index in range(0, len(words), max(1, words_per_chunk)):
        yield " ".join(words[index:index + words_per_chunk])


def format_error_response(error: str, details: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Format a standard error response."""
    response: Dict[str, Any] = {"status": "error", "error": error}
    if details:
        response["details"] = details
    return response


def format_success_response(data: Any = None, message: Optional[str] = None, **kwargs) -> Dict[str, Any]:
    """Format a standard success response."""
    response: Dict[str, Any] = {"status": message or "success"}
    if data is not None:
        if isinstance(data, dict):
            response.update(data)
        else:
            response["data"] = data
    if kwargs:
        response.update(kwargs)
    return response


def list_response(items: list, total: Optional[int] = None, **kwargs) -> Dict[str, Any]:
    """Build a standardized list response."""
    return {
        "total": total if total is not None else len(items),
        "items": items,
        **kwargs,
    }


def health_response(
    healthy: bool,
    checks: Optional[Dict[str, Any]] = None,
    status_code: int = 200,
) -> Dict[str, Any]:
    """Build a health check response dict."""
    return {
        "status": "healthy" if healthy else "unhealthy",
        **(checks or {}),
    }
