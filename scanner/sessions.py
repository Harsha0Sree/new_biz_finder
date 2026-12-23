"""Per-session segregation helpers.

Every crawl, prompt export, or council evaluation run can record a session
folder under `data/sessions/<session_id>/` with one subfolder per source:

    data/sessions/<session_id>/
        session.json
        <source>/
            summary.json
            companies.json   (optional)
"""

from __future__ import annotations

import re
import time
import uuid
from pathlib import Path
from typing import Any

from scanner.paths import SESSIONS, session_dir, session_source_dir
from scanner.storage import read_json, write_json

SESSION_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,120}$")


def new_session_id(kind: str = "run") -> str:
    safe_kind = re.sub(r"[^a-z0-9]+", "-", kind.lower()).strip("-") or "run"
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    short = uuid.uuid4().hex[:8]
    return f"{stamp}_{safe_kind}_{short}"


def _check_id(session_id: str) -> str:
    if not SESSION_ID_RE.match(session_id):
        raise ValueError(f"invalid session_id: {session_id!r}")
    return session_id


def create_session(
    kind: str,
    *,
    session_id: str | None = None,
    sources: list[str] | None = None,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    sid = _check_id(session_id or new_session_id(kind))
    root = session_dir(sid)
    root.mkdir(parents=True, exist_ok=True)
    record: dict[str, Any] = {
        "session_id": sid,
        "kind": kind,
        "status": "running",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "sources": list(sources or []),
        "counts": {},
        "meta": dict(meta or {}),
    }
    write_json(root / "session.json", record, indent=2)
    return record


def update_session(
    session_id: str,
    *,
    status: str | None = None,
    counts: dict[str, Any] | None = None,
    sources: list[str] | None = None,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    sid = _check_id(session_id)
    path = session_dir(sid) / "session.json"
    record = read_json(path) or {"session_id": sid, "counts": {}, "meta": {}, "sources": []}
    if status is not None:
        record["status"] = status
    if counts is not None:
        merged = dict(record.get("counts") or {})
        merged.update(counts)
        record["counts"] = merged
    if sources is not None:
        record["sources"] = sorted(set(list(record.get("sources") or []) + list(sources)))
    if meta is not None:
        merged_meta = dict(record.get("meta") or {})
        merged_meta.update(meta)
        record["meta"] = merged_meta
    record["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    write_json(path, record, indent=2)
    return record


def record_session_source(
    session_id: str,
    source: str,
    summary: dict[str, Any],
    *,
    artifact_name: str | None = None,
    artifact_payload: Any = None,
) -> Path:
    sid = _check_id(session_id)
    src_dir = session_source_dir(sid, source)
    src_dir.mkdir(parents=True, exist_ok=True)
    payload = dict(summary)
    payload.setdefault("source", source)
    payload.setdefault("session_id", sid)
    payload.setdefault("recorded_at", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    write_json(src_dir / "summary.json", payload, indent=2)
    if artifact_name and artifact_payload is not None:
        write_json(src_dir / artifact_name, artifact_payload, indent=1)
    update_session(sid, sources=[source], counts={source: payload.get("count", 0)})
    return src_dir


def load_session(session_id: str) -> dict[str, Any] | None:
    sid = _check_id(session_id)
    root = session_dir(sid)
    data = read_json(root / "session.json")
    if not isinstance(data, dict):
        return None
    per_source: dict[str, Any] = {}
    for child in sorted(root.iterdir()):
        if child.is_dir():
            summary = read_json(child / "summary.json")
            files = sorted(f.name for f in child.iterdir() if f.is_file())
            per_source[child.name] = {
                "summary": summary or {},
                "files": files,
            }
    data["per_source"] = per_source
    return data


def list_sessions(limit: int = 50) -> list[dict[str, Any]]:
    if not SESSIONS.exists():
        return []
    rows: list[dict[str, Any]] = []
    for child in sorted(SESSIONS.iterdir(), reverse=True):
        if not child.is_dir():
            continue
        meta = read_json(child / "session.json")
        if isinstance(meta, dict):
            rows.append(meta)
        if len(rows) >= limit:
            break
    return rows
