"""Multi-model Council evaluator supporting OpenCode (free/all) and NVIDIA NIM.

Users choose judge models and the chair model dynamically for each run from:
- Live OpenCode models discovered via `opencode models` (including `:free`,
  `-free`, and `opencode/*` free models)
- Live NVIDIA NIM models discovered via `{NVIDIA_BASE_URL}/models`

No judge models are hardcoded. Each model spec uses either:
- `opencode:<provider>/<model>` (or bare `<provider>/<model>` for compatibility)
- `nvidia:<model_id>`

All outputs are segregated per session and per source:

    data/council_evals/<session_id>/summary.json
    data/council_evals/<session_id>/<source>/<slug>.json
    data/council_evals/<session_id>/<source>/<slug>.md
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import httpx

from scanner.companies import load_corpus
from scanner.enrich import enrich_companies
from scanner.env import load_dotenv
from scanner.llm import extract_json_payload, schema_valid_score
from scanner.llm_analyzer import assemble_company_context
from scanner.paths import (
    COUNCIL_CONFIG,
    COUNCIL_EVALS,
    COUNCIL_PROMPT,
    DEFAULT_PROMPT,
    council_session_dir,
    council_source_dir,
)
from scanner.sessions import create_session, record_session_source, update_session
from scanner.storage import read_json, write_json, write_text

load_dotenv()

_OPENCODE_CACHE: dict[str, Any] = {"ts": 0.0, "models": []}
_NVIDIA_CACHE: dict[str, Any] = {"ts": 0.0, "models": []}
_CACHE_TTL_S = 120.0

DEFAULT_NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"

OUTPUT_CONTRACT = """
At the very end of your response, output one machine-readable JSON code block:
```json
{
  "score": <integer 0-100>,
  "verdict": "<one-sentence executive verdict>",
  "can_reproduce_48h": <true or false>,
  "agency_tier": "<Tier 1 | Tier 2 | Tier 3 | Disqualified>",
  "primary_risk": "<concise primary business risk>",
  "target_service_offer": "<concise packageable service offer, or N/A>"
}
```
""".strip()

NO_TOOLS_GUARD = (
    "IMPORTANT: Do NOT call any tools, do NOT read files, and do NOT run shell commands. "
    "Answer directly and exclusively using the evidence provided in this message."
)


def parse_model_spec(spec: str) -> tuple[str, str]:
    """Return `(backend, model_id)` for a council model specifier."""
    cleaned = str(spec or "").strip()
    if cleaned.startswith("nvidia-nim:"):
        return "nvidia", cleaned.split(":", 1)[1].strip()
    if cleaned.startswith("nvidia:"):
        rest = cleaned.split(":", 1)[1].strip()
        # Distinguish `nvidia:<direct-nim-id>` from OpenCode's `nvidia/org/model`
        if rest and not rest.startswith("opencode/"):
            return "nvidia", rest
    if cleaned.startswith("opencode:"):
        return "opencode", cleaned.split(":", 1)[1].strip()
    return "opencode", cleaned


def format_model_key(backend: str, model_id: str) -> str:
    return f"{backend}:{model_id}"


def is_opencode_free_model(model_id: str, provider: str = "") -> bool:
    """True when an OpenCode model ID represents a free-tier model."""
    lower = model_id.lower()
    prov = (provider or model_id.partition("/")[0]).lower()
    return (
        prov == "opencode"
        or lower.endswith("-free")
        or ":free" in lower
        or lower.endswith("/free")
    )


def find_opencode_binary() -> str | None:
    found = shutil.which("opencode")
    if found:
        return found
    candidate = Path.home() / ".opencode" / "bin" / "opencode"
    if candidate.exists() and os.access(candidate, os.X_OK):
        return str(candidate)
    return None


def _opencode_env() -> dict[str, str]:
    env = dict(os.environ)
    extra = [
        str(Path.home() / ".opencode" / "bin"),
        str(Path.home() / ".bun" / "bin"),
        str(Path.home() / ".local" / "bin"),
    ]
    current = env.get("PATH", "")
    env["PATH"] = ":".join([*extra, current]) if current else ":".join(extra)
    return env


def list_opencode_models(*, refresh: bool = False) -> list[dict[str, Any]]:
    """List live models from the local `opencode models` CLI."""
    now = time.time()
    if not refresh and _OPENCODE_CACHE["models"] and (now - _OPENCODE_CACHE["ts"]) < _CACHE_TTL_S:
        return list(_OPENCODE_CACHE["models"])

    binary = find_opencode_binary()
    if not binary:
        return []

    try:
        proc = subprocess.run(
            [binary, "models"],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=25,
            env=_opencode_env(),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return list(_OPENCODE_CACHE["models"])

    if proc.returncode != 0:
        return list(_OPENCODE_CACHE["models"])

    models: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw_line in proc.stdout.splitlines():
        model_id = raw_line.strip()
        if not model_id or "/" not in model_id or model_id in seen:
            continue
        seen.add(model_id)
        provider, _, rest = model_id.partition("/")
        models.append(
            {
                "id": model_id,
                "key": format_model_key("opencode", model_id),
                "backend": "opencode",
                "provider": provider,
                "label": rest,
                "free": is_opencode_free_model(model_id, provider),
            }
        )

    models.sort(key=lambda m: (not m["free"], m["provider"], m["label"]))
    _OPENCODE_CACHE["ts"] = now
    _OPENCODE_CACHE["models"] = models
    return list(models)


def list_nvidia_models(*, refresh: bool = False) -> list[dict[str, Any]]:
    """List live models directly from the configured NVIDIA NIM `/models` endpoint."""
    load_dotenv()
    now = time.time()
    if not refresh and _NVIDIA_CACHE["models"] and (now - _NVIDIA_CACHE["ts"]) < _CACHE_TTL_S:
        return list(_NVIDIA_CACHE["models"])

    api_key = (os.getenv("NVIDIA_API_KEY") or "").strip()
    if not api_key:
        return []
    base_url = (os.getenv("NVIDIA_BASE_URL") or DEFAULT_NVIDIA_BASE_URL).rstrip("/")

    try:
        resp = httpx.get(
            f"{base_url}/models",
            headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
            timeout=15.0,
        )
    except httpx.HTTPError:
        return list(_NVIDIA_CACHE["models"])

    if resp.status_code != 200:
        return list(_NVIDIA_CACHE["models"])

    try:
        data = resp.json().get("data") or []
    except (ValueError, AttributeError):
        return list(_NVIDIA_CACHE["models"])

    models: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in data:
        if not isinstance(item, dict):
            continue
        model_id = str(item.get("id") or "").strip()
        if not model_id or model_id in seen:
            continue
        seen.add(model_id)
        owner, sep, rest = model_id.partition("/")
        models.append(
            {
                "id": model_id,
                "key": format_model_key("nvidia", model_id),
                "backend": "nvidia",
                "provider": owner if sep else "nvidia",
                "label": rest if sep else model_id,
                "free": True,
            }
        )

    models.sort(key=lambda m: m["id"])
    _NVIDIA_CACHE["ts"] = now
    _NVIDIA_CACHE["models"] = models
    return list(models)


def list_all_models(
    *,
    refresh: bool = False,
    free_only: bool = False,
    backend: str | None = None,
) -> dict[str, Any]:
    """Unified live catalog of OpenCode models and NVIDIA NIM models."""
    oc = list_opencode_models(refresh=refresh) if backend in (None, "", "all", "opencode") else []
    nv = list_nvidia_models(refresh=refresh) if backend in (None, "", "all", "nvidia") else []
    combined = [*oc, *nv]
    if free_only:
        combined = [m for m in combined if m.get("free")]
    return {
        "opencode_available": find_opencode_binary() is not None,
        "nvidia_configured": bool((os.getenv("NVIDIA_API_KEY") or "").strip()),
        "counts": {
            "total": len(combined),
            "opencode": sum(1 for m in combined if m["backend"] == "opencode"),
            "opencode_free": sum(
                1 for m in combined if m["backend"] == "opencode" and m.get("free")
            ),
            "nvidia": sum(1 for m in combined if m["backend"] == "nvidia"),
        },
        "providers": sorted({str(m["provider"]) for m in combined}),
        "models": combined,
    }


def load_system_prompt() -> str:
    if COUNCIL_PROMPT.exists():
        text = COUNCIL_PROMPT.read_text(encoding="utf-8").strip()
        if text:
            return text
    if DEFAULT_PROMPT.exists():
        return DEFAULT_PROMPT.read_text(encoding="utf-8").strip()
    return (
        "You are a skeptical venture and B2B agency opportunity judge. "
        "Evaluate the company strictly using the provided evidence."
    )


def save_system_prompt(text: str) -> None:
    write_text(COUNCIL_PROMPT, text.strip() + "\n")


def load_council_config() -> dict[str, Any]:
    """Load saved council choices. Never invents hardcoded judge models."""
    saved = read_json(COUNCIL_CONFIG)
    if isinstance(saved, dict):
        return {
            "models": [str(m) for m in (saved.get("models") or []) if str(m).strip()],
            "chair_model": str(saved.get("chair_model") or "").strip(),
            "enable_critique_round": bool(saved.get("enable_critique_round", True)),
            "timeout_s": int(saved.get("timeout_s") or 120),
            "system_prompt": load_system_prompt(),
            "prompt_file": str(COUNCIL_PROMPT),
            "updated_at": saved.get("updated_at"),
        }

    return {
        "models": [],
        "chair_model": "",
        "enable_critique_round": True,
        "timeout_s": 120,
        "system_prompt": load_system_prompt(),
        "prompt_file": str(COUNCIL_PROMPT),
        "updated_at": None,
    }


def save_council_config(
    *,
    models: list[str] | None = None,
    chair_model: str | None = None,
    enable_critique_round: bool | None = None,
    timeout_s: int | None = None,
    system_prompt: str | None = None,
) -> dict[str, Any]:
    current = load_council_config()
    if models is not None:
        cleaned = [str(m).strip() for m in models if str(m).strip()]
        current["models"] = list(dict.fromkeys(cleaned))
    if chair_model is not None:
        current["chair_model"] = str(chair_model).strip()
    if enable_critique_round is not None:
        current["enable_critique_round"] = bool(enable_critique_round)
    if timeout_s is not None:
        current["timeout_s"] = max(20, min(600, int(timeout_s)))
    if system_prompt is not None:
        save_system_prompt(system_prompt)
        current["system_prompt"] = system_prompt.strip()
    current["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    persisted = {
        "models": current["models"],
        "chair_model": current["chair_model"],
        "enable_critique_round": current["enable_critique_round"],
        "timeout_s": current["timeout_s"],
        "updated_at": current["updated_at"],
    }
    write_json(COUNCIL_CONFIG, persisted, indent=2)
    return current


def _parse_opencode_ndjson(stdout: str) -> tuple[str, dict[str, int], float, str | None]:
    chunks: list[str] = []
    tokens = {"input": 0, "output": 0, "reasoning": 0}
    cost = 0.0
    session_id: str | None = None

    for line in stdout.splitlines():
        line = line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            evt = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not session_id and isinstance(evt.get("sessionID"), str):
            session_id = evt["sessionID"]
        etype = evt.get("type")
        part = evt.get("part") or {}
        if etype == "text" and isinstance(part.get("text"), str):
            chunks.append(part["text"])
        elif etype == "step_finish":
            if isinstance(part.get("cost"), (int, float)):
                cost += float(part["cost"])
            tok = part.get("tokens") or {}
            for k in ("input", "output", "reasoning"):
                if isinstance(tok.get(k), (int, float)):
                    tokens[k] += int(tok[k])

    return "".join(chunks).strip(), tokens, cost, session_id


def call_opencode_model(
    model: str,
    prompt: str,
    *,
    timeout_s: int = 120,
    title: str = "council-judge",
    raw_mode: bool = False,
) -> dict[str, Any]:
    binary = find_opencode_binary()
    if not binary:
        return {
            "model": format_model_key("opencode", model),
            "backend": "opencode",
            "status": "error",
            "error": "opencode binary not found in PATH",
            "raw_response": "",
            "parsed": None,
            "score": None,
            "verdict": "",
            "tokens": {},
            "cost": 0.0,
            "latency_s": 0.0,
            "opencode_session_id": None,
        }

    started = time.time()
    tmp_path: Path | None = None
    try:
        # Attach large dossiers via -f to avoid Linux ARG_MAX and run in temp cwd
        # without --auto so judge models answer strictly from the dossier.
        use_file = len(prompt) > 12_000
        cmd = [
            binary,
            "run",
            "-m",
            model,
            "--format",
            "json",
            "--archived",
            "--title",
            title[:80],
        ]
        if use_file:
            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".md", prefix="council_dossier_", delete=False, encoding="utf-8"
            ) as tmp:
                tmp.write(prompt)
                tmp_path = Path(tmp.name)
            cmd.extend(["-f", str(tmp_path), "--", f"{NO_TOOLS_GUARD}\nEvaluate the attached dossier and follow its required JSON output format."])
        else:
            cmd.extend(["--", f"{NO_TOOLS_GUARD}\n\n{prompt}" if not raw_mode else prompt])

        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            cwd=tempfile.gettempdir(),
            timeout=timeout_s,
            env=_opencode_env(),
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {
            "model": format_model_key("opencode", model),
            "backend": "opencode",
            "status": "error",
            "error": f"timeout after {timeout_s}s",
            "raw_response": "",
            "parsed": None,
            "score": None,
            "verdict": "",
            "tokens": {},
            "cost": 0.0,
            "latency_s": round(time.time() - started, 2),
            "opencode_session_id": None,
        }
    except OSError as exc:
        return {
            "model": format_model_key("opencode", model),
            "backend": "opencode",
            "status": "error",
            "error": str(exc)[:300],
            "raw_response": "",
            "parsed": None,
            "score": None,
            "verdict": "",
            "tokens": {},
            "cost": 0.0,
            "latency_s": round(time.time() - started, 2),
            "opencode_session_id": None,
        }
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)

    latency = round(time.time() - started, 2)
    text, tokens, cost, oc_session_id = _parse_opencode_ndjson(proc.stdout)
    if proc.returncode != 0 and not text:
        err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()[:400]
        return {
            "model": format_model_key("opencode", model),
            "backend": "opencode",
            "status": "error",
            "error": err,
            "raw_response": "",
            "parsed": None,
            "score": None,
            "verdict": "",
            "tokens": tokens,
            "cost": cost,
            "latency_s": latency,
            "opencode_session_id": oc_session_id,
        }

    if raw_mode:
        return {
            "model": format_model_key("opencode", model),
            "backend": "opencode",
            "status": "ok" if text else "error",
            "error": None if text else "empty response",
            "raw_response": text,
            "parsed": None,
            "score": None,
            "verdict": "",
            "tokens": tokens,
            "cost": round(cost, 6),
            "latency_s": latency,
            "opencode_session_id": oc_session_id,
        }

    parsed = extract_json_payload(text)
    score = schema_valid_score(parsed)
    return {
        "model": format_model_key("opencode", model),
        "backend": "opencode",
        "status": "ok" if score is not None else "unparseable",
        "error": None if score is not None else "missing valid 6-key score JSON",
        "raw_response": text,
        "parsed": parsed,
        "score": score,
        "verdict": str((parsed or {}).get("verdict") or "") if parsed else "",
        "tokens": tokens,
        "cost": round(cost, 6),
        "latency_s": latency,
        "opencode_session_id": oc_session_id,
    }


def call_nvidia_model(
    model: str,
    prompt: str,
    *,
    timeout_s: int = 120,
    max_tokens: int = 4096,
    raw_mode: bool = False,
) -> dict[str, Any]:
    """Call an NVIDIA NIM model directly via OpenAI-compatible `/chat/completions`."""
    load_dotenv()
    api_key = (os.getenv("NVIDIA_API_KEY") or "").strip()
    base_url = (os.getenv("NVIDIA_BASE_URL") or DEFAULT_NVIDIA_BASE_URL).rstrip("/")
    label = format_model_key("nvidia", model)
    if not api_key:
        return {
            "model": label,
            "backend": "nvidia",
            "status": "error",
            "error": "NVIDIA_API_KEY is not set",
            "raw_response": "",
            "parsed": None,
            "score": None,
            "verdict": "",
            "tokens": {},
            "cost": 0.0,
            "latency_s": 0.0,
            "opencode_session_id": None,
        }

    started = time.time()
    payload: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.0 if raw_mode else 0.2,
        "max_tokens": 16 if raw_mode else max_tokens,
    }
    resp: httpx.Response | None = None
    last_exc: Exception | None = None
    max_attempts = 1 if raw_mode else 3
    for attempt in range(max_attempts):
        try:
            resp = httpx.post(
                f"{base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=float(timeout_s),
            )
        except httpx.HTTPError as exc:
            last_exc = exc
            if attempt + 1 < max_attempts:
                time.sleep(1.5 * (2**attempt))
                continue
            break
        if resp.status_code == 429 and attempt + 1 < max_attempts:
            time.sleep(2.0 * (2**attempt))
            continue
        break
    if resp is None:
        return {
            "model": label,
            "backend": "nvidia",
            "status": "error",
            "error": f"{type(last_exc).__name__}: {last_exc}"[:300],
            "raw_response": "",
            "parsed": None,
            "score": None,
            "verdict": "",
            "tokens": {},
            "cost": 0.0,
            "latency_s": round(time.time() - started, 2),
            "opencode_session_id": None,
        }

    latency = round(time.time() - started, 2)
    if resp.status_code != 200:
        return {
            "model": label,
            "backend": "nvidia",
            "status": "error",
            "error": f"HTTP {resp.status_code}: {resp.text[:300]}",
            "raw_response": "",
            "parsed": None,
            "score": None,
            "verdict": "",
            "tokens": {},
            "cost": 0.0,
            "latency_s": latency,
            "opencode_session_id": None,
        }

    try:
        data = resp.json()
        msg = (data.get("choices") or [{}])[0].get("message") or {}
        content = (msg.get("content") or "").strip()
        reasoning = (msg.get("reasoning_content") or "").strip()
        text = "\n\n".join(t for t in (content, reasoning) if t).strip()
        usage = data.get("usage") or {}
        tokens = {
            "input": int(usage.get("prompt_tokens") or 0),
            "output": int(usage.get("completion_tokens") or 0),
            "reasoning": 0,
        }
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        return {
            "model": label,
            "backend": "nvidia",
            "status": "error",
            "error": f"invalid response JSON: {exc}",
            "raw_response": "",
            "parsed": None,
            "score": None,
            "verdict": "",
            "tokens": {},
            "cost": 0.0,
            "latency_s": latency,
            "opencode_session_id": None,
        }

    if raw_mode:
        return {
            "model": label,
            "backend": "nvidia",
            "status": "ok" if text else "error",
            "error": None if text else "empty response",
            "raw_response": text,
            "parsed": None,
            "score": None,
            "verdict": "",
            "tokens": tokens,
            "cost": 0.0,
            "latency_s": latency,
            "opencode_session_id": None,
        }

    parsed = extract_json_payload(text)
    score = schema_valid_score(parsed)
    return {
        "model": label,
        "backend": "nvidia",
        "status": "ok" if score is not None else "unparseable",
        "error": None if score is not None else "missing valid 6-key score JSON",
        "raw_response": text,
        "parsed": parsed,
        "score": score,
        "verdict": str((parsed or {}).get("verdict") or "") if parsed else "",
        "tokens": tokens,
        "cost": 0.0,
        "latency_s": latency,
        "opencode_session_id": None,
    }


def call_judge_model(
    model_spec: str,
    prompt: str,
    *,
    timeout_s: int = 120,
    title: str = "council-judge",
    raw_mode: bool = False,
) -> dict[str, Any]:
    backend, model_id = parse_model_spec(model_spec)
    if backend == "nvidia":
        return call_nvidia_model(model_id, prompt, timeout_s=timeout_s, raw_mode=raw_mode)
    return call_opencode_model(
        model_id, prompt, timeout_s=timeout_s, title=title, raw_mode=raw_mode
    )


def probe_model(model_spec: str, *, timeout_s: int = 25) -> dict[str, Any]:
    """Quick health probe for one OpenCode or NVIDIA NIM model."""
    res = call_judge_model(
        model_spec,
        "Reply with exactly: OK",
        timeout_s=timeout_s,
        title="council-probe",
        raw_mode=True,
    )
    return {
        "model": res["model"],
        "backend": res["backend"],
        "ok": res["status"] == "ok",
        "latency_s": res["latency_s"],
        "sample": res["raw_response"][:120],
        "error": res["error"],
    }


def _judge_prompt(system_prompt: str, company_dossier: str) -> str:
    return (
        "### SYSTEM EVALUATION PROMPT\n"
        f"{system_prompt.strip()}\n\n"
        "---\n\n"
        "### COMPANY DOSSIER\n"
        f"{company_dossier.strip()}\n\n"
        "---\n\n"
        f"{OUTPUT_CONTRACT}\n"
    )


def _chair_prompt(company: dict[str, Any], judge_results: list[dict[str, Any]]) -> str:
    company_name = str(company.get("company") or company.get("slug") or "Unknown")
    lines = [
        f"You are the Council Chair synthesizing independent evaluations for **{company_name}**.",
        f"Publisher-reported facts: round={company.get('round_field') or 'n/a'}, "
        f"raised={company.get('raised_raw') or 'n/a'}, "
        f"lead={company.get('lead_investor') or 'n/a'}, "
        f"backers={company.get('additional_investors') or 'n/a'}, "
        f"domain={company.get('domain') or 'n/a'}.",
        "Compare the judges below. Surface real disagreements, unsupported assumptions, and",
        "produce a single consensus verdict.",
        "",
    ]
    for res in judge_results:
        score = res.get("score")
        parsed = res.get("parsed") or {}
        lines.extend(
            [
                f"## Judge: {res['model']} (status={res['status']}, score={score})",
                f"- Verdict: {res.get('verdict') or 'n/a'}",
                f"- Tier: {parsed.get('agency_tier') or 'n/a'}",
                f"- Can reproduce 48h: {parsed.get('can_reproduce_48h')}",
                f"- Primary risk: {parsed.get('primary_risk') or 'n/a'}",
                f"- Offer: {parsed.get('target_service_offer') or 'n/a'}",
                "",
            ]
        )
    lines.append(OUTPUT_CONTRACT)
    return "\n".join(lines)


def _render_council_md(record: dict[str, Any]) -> str:
    lines = [
        f"# Council Evaluation — {record.get('company')}",
        "",
        f"- **Source**: `{record.get('source')}`",
        f"- **Slug**: `{record.get('slug')}`",
        f"- **Session**: `{record.get('session_id')}`",
        f"- **Consensus Score**: {record.get('median_score') if record.get('median_score') is not None else 'n/a'} / 100 "
        f"(mean={record.get('mean_score')}, spread={record.get('spread')})",
        f"- **Consensus Verdict**: {record.get('consensus_verdict') or 'n/a'}",
        f"- **Verified Judges**: {record.get('verified_judges')} / {record.get('total_judges')}",
        f"- **Evaluated At**: {record.get('evaluated_at')}",
        "",
        "## Judge Scores",
        "",
        "| Model | Backend | Status | Score | Tier | 48h | Latency | Verdict |",
        "| --- | --- | --- | :---: | --- | :---: | ---: | --- |",
    ]
    for j in record.get("judges") or []:
        parsed = j.get("parsed") or {}
        lines.append(
            f"| `{j.get('model')}` | {j.get('backend', 'opencode')} | {j.get('status')} | "
            f"{j.get('score') if j.get('score') is not None else '—'} | "
            f"{parsed.get('agency_tier') or '—'} | "
            f"{'yes' if parsed.get('can_reproduce_48h') else ('no' if 'can_reproduce_48h' in parsed else '—')} | "
            f"{j.get('latency_s', 0):.1f}s | "
            f"{(j.get('verdict') or j.get('error') or '—').replace('|', '/')} |"
        )
    synthesis = record.get("chair_synthesis")
    if isinstance(synthesis, dict) and synthesis.get("raw_response"):
        lines.extend(
            [
                "",
                f"## Chair Synthesis (`{synthesis.get('model')}`)",
                "",
                synthesis["raw_response"].strip(),
            ]
        )
    for j in record.get("judges") or []:
        lines.extend(
            [
                "",
                f"## Full Critique — `{j.get('model')}`",
                "",
                (j.get("raw_response") or f"_Error: {j.get('error')}_").strip(),
            ]
        )
    return "\n".join(lines) + "\n"


def evaluate_company_council(
    company: dict[str, Any],
    *,
    session_id: str,
    models: list[str],
    system_prompt: str,
    chair_model: str = "",
    enable_critique_round: bool = True,
    timeout_s: int = 120,
    on_progress: Any = None,
) -> dict[str, Any]:
    source = str(company.get("source") or "thesaasnews")
    slug = str(company.get("slug") or "unknown")
    name = str(company.get("company") or slug)
    dossier = assemble_company_context(company)
    full_prompt = _judge_prompt(system_prompt, dossier)

    judges: list[dict[str, Any]] = []
    max_workers = max(1, min(len(models), 6))
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {
            pool.submit(
                call_judge_model,
                spec,
                full_prompt,
                timeout_s=timeout_s,
                title=f"council:{slug}:{spec.split('/')[-1]}",
            ): spec
            for spec in models
        }
        for future in as_completed(futures):
            spec = futures[future]
            res = future.result()
            res["_spec"] = spec
            judges.append(res)
            if on_progress:
                detail = f"score={res['score']}" if res["score"] is not None else (res.get("error") or res["status"])
                on_progress(f"  judge {res['model']}: {res['status']} ({res['latency_s']}s) — {detail}")

    order = {spec: i for i, spec in enumerate(models)}
    judges.sort(key=lambda r: order.get(r.pop("_spec", r["model"]), 999))

    scores = [int(j["score"]) for j in judges if isinstance(j.get("score"), int)]
    mean_score = round(statistics.mean(scores), 1) if scores else None
    median_score = round(statistics.median(scores), 1) if scores else None
    spread = (max(scores) - min(scores)) if len(scores) >= 2 else 0

    chair_synthesis: dict[str, Any] | None = None
    chair_note: str | None = None
    if enable_critique_round:
        if len(scores) >= 2:
            chair = chair_model or models[0]
            if on_progress:
                on_progress(f"  chair {chair}: synthesizing {len(scores)} verified verdicts...")
            chair_synthesis = call_judge_model(
                chair,
                _chair_prompt(company, judges),
                timeout_s=timeout_s,
                title=f"council-chair:{slug}",
            )
            if on_progress:
                on_progress(
                    f"  chair {chair_synthesis['model']}: {chair_synthesis['status']} "
                    f"({chair_synthesis['latency_s']}s)"
                )
        else:
            chair_note = f"Chair synthesis skipped (need at least 2 verified judges, got {len(scores)})."
            if on_progress:
                on_progress(f"  {chair_note}")

    consensus_verdict = ""
    if isinstance(chair_synthesis, dict) and chair_synthesis.get("verdict"):
        consensus_verdict = str(chair_synthesis["verdict"])
    else:
        for j in judges:
            if j.get("verdict"):
                consensus_verdict = str(j["verdict"])
                break

    total_cost = sum(float(j.get("cost") or 0.0) for j in judges)
    if isinstance(chair_synthesis, dict):
        total_cost += float(chair_synthesis.get("cost") or 0.0)

    record: dict[str, Any] = {
        "session_id": session_id,
        "source": source,
        "slug": slug,
        "company": name,
        "domain": company.get("domain"),
        "website": company.get("website"),
        "round_field": company.get("round_field"),
        "raised_raw": company.get("raised_raw"),
        "usd_equivalent": company.get("usd_equivalent") or 0.0,
        "models": list(models),
        "chair_model": chair_model or (models[0] if models else ""),
        "verified_judges": len(scores),
        "total_judges": len(judges),
        "mean_score": mean_score,
        "median_score": median_score,
        "min_score": min(scores) if scores else None,
        "max_score": max(scores) if scores else None,
        "spread": spread,
        "consensus_verdict": consensus_verdict,
        "total_cost": round(total_cost, 6),
        "judges": judges,
        "chair_synthesis": chair_synthesis,
        "chair_note": chair_note,
        "evaluated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }

    out_dir = council_source_dir(session_id, source)
    out_dir.mkdir(parents=True, exist_ok=True)
    write_json(out_dir / f"{slug}.json", record, indent=2)
    write_text(out_dir / f"{slug}.md", _render_council_md(record))
    return record


def run_council_batch(
    companies: list[dict[str, Any]],
    *,
    models: list[str] | None = None,
    chair_model: str | None = None,
    system_prompt: str | None = None,
    enable_critique_round: bool | None = None,
    timeout_s: int | None = None,
    session_id: str | None = None,
    on_progress: Any = None,
) -> dict[str, Any]:
    cfg = load_council_config()
    selected_models = list(models if models is not None else cfg["models"])
    if not selected_models:
        raise ValueError(
            "No judge models selected. Pick one or more free OpenCode or NVIDIA NIM models."
        )
    chosen_chair = chair_model if chair_model is not None else (cfg["chair_model"] or selected_models[0])
    prompt_text = system_prompt if system_prompt is not None else cfg["system_prompt"]
    do_critique = enable_critique_round if enable_critique_round is not None else cfg["enable_critique_round"]
    timeout = timeout_s if timeout_s is not None else cfg["timeout_s"]

    sources_seen = sorted({str(c.get("source") or "thesaasnews") for c in companies})
    session = create_session(
        "council",
        session_id=session_id,
        sources=sources_seen,
        meta={
            "models": selected_models,
            "chair_model": chosen_chair,
            "enable_critique_round": do_critique,
            "timeout_s": timeout,
            "company_count": len(companies),
        },
    )
    sid = session["session_id"]

    results: list[dict[str, Any]] = []
    per_source_counts: dict[str, int] = {}
    for idx, company in enumerate(companies, 1):
        if on_progress:
            on_progress(
                f"[{idx}/{len(companies)}] Judging {company.get('company')} "
                f"({company.get('source')}) with {len(selected_models)} model(s) (timeout={timeout}s)..."
            )
        record = evaluate_company_council(
            company,
            session_id=sid,
            models=selected_models,
            system_prompt=prompt_text,
            chair_model=chosen_chair,
            enable_critique_round=do_critique,
            timeout_s=timeout,
            on_progress=on_progress,
        )
        results.append(
            {
                "source": record["source"],
                "slug": record["slug"],
                "company": record["company"],
                "median_score": record["median_score"],
                "mean_score": record["mean_score"],
                "spread": record["spread"],
                "verified_judges": record["verified_judges"],
                "total_judges": record["total_judges"],
                "consensus_verdict": record["consensus_verdict"],
                "total_cost": record["total_cost"],
                "evaluated_at": record["evaluated_at"],
            }
        )
        per_source_counts[record["source"]] = per_source_counts.get(record["source"], 0) + 1
        if on_progress:
            on_progress(
                f"[{idx}/{len(companies)}] Done {record['company']}: median={record['median_score']} "
                f"({record['verified_judges']}/{record['total_judges']} verified)"
            )

    results.sort(key=lambda r: (r["median_score"] is not None, r["median_score"] or -1), reverse=True)
    summary = {
        "session_id": sid,
        "models": selected_models,
        "chair_model": chosen_chair,
        "enable_critique_round": do_critique,
        "timeout_s": timeout,
        "count": len(results),
        "per_source": per_source_counts,
        "completed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "results": results,
    }
    write_json(council_session_dir(sid) / "summary.json", summary, indent=2)
    for source, count in per_source_counts.items():
        record_session_source(
            sid,
            source,
            {"count": count, "directory": f"data/council_evals/{sid}/{source}"},
        )
    update_session(sid, status="completed", meta={"evaluated_count": len(results)})
    return summary


def list_council_runs(limit: int = 50) -> list[dict[str, Any]]:
    if not COUNCIL_EVALS.exists():
        return []
    runs: list[dict[str, Any]] = []
    for child in sorted(COUNCIL_EVALS.iterdir(), reverse=True):
        if not child.is_dir():
            continue
        summary = read_json(child / "summary.json")
        if isinstance(summary, dict):
            runs.append(summary)
        if len(runs) >= limit:
            break
    return runs


def load_council_eval(session_id: str, source: str, slug: str) -> dict[str, Any] | None:
    path = council_source_dir(session_id, source) / f"{slug}.json"
    data = read_json(path)
    return data if isinstance(data, dict) else None


def find_company_council_evals(source: str, slug: str) -> list[dict[str, Any]]:
    if not COUNCIL_EVALS.exists():
        return []
    hits: list[dict[str, Any]] = []
    for child in sorted(COUNCIL_EVALS.iterdir(), reverse=True):
        if not child.is_dir():
            continue
        path = child / source / f"{slug}.json"
        if path.exists():
            data = read_json(path)
            if isinstance(data, dict):
                hits.append(data)
    return hits


def main() -> None:
    parser = argparse.ArgumentParser(description="Run multi-model council evaluation (OpenCode + NVIDIA NIM)")
    parser.add_argument("--source", default=None, help="Filter to one source")
    parser.add_argument("--slug", default=None, help="Evaluate a single company slug")
    parser.add_argument("--limit", type=int, default=1, help="Max companies to evaluate")
    parser.add_argument("--models", default=None, help="Comma-separated model specs (opencode:id or nvidia:id)")
    parser.add_argument("--chair", default=None, help="Chair model spec for synthesis")
    parser.add_argument("--timeout", type=int, default=None, help="Timeout per model call in seconds")
    parser.add_argument("--no-critique", action="store_true", help="Skip chair synthesis round")
    parser.add_argument("--list-models", action="store_true", help="List available OpenCode and NVIDIA NIM models")
    parser.add_argument("--free-only", action="store_true", help="Only show free models with --list-models")
    args = parser.parse_args()

    if args.list_models:
        catalog = list_all_models(refresh=True, free_only=args.free_only)
        for m in catalog["models"]:
            tag = "free" if m["free"] else "paid"
            print(f"{m['key']}  [{tag}]")
        return

    companies = enrich_companies([c for c in load_corpus() if not c.get("duplicate_of_previous")])
    companies.sort(
        key=lambda c: (str(c.get("date") or c.get("funding_date") or ""), float(c.get("usd_equivalent") or 0.0)),
        reverse=True,
    )
    if args.source:
        companies = [c for c in companies if c.get("source") == args.source]
    if args.slug:
        companies = [c for c in companies if c.get("slug") == args.slug]
    companies = companies[: max(1, args.limit)]
    if not companies:
        print("No matching companies found.")
        return

    models = [m.strip() for m in args.models.split(",") if m.strip()] if args.models else None
    summary = run_council_batch(
        companies,
        models=models,
        chair_model=args.chair,
        enable_critique_round=False if args.no_critique else None,
        timeout_s=args.timeout,
        on_progress=print,
    )
    print(f"Council run complete: session={summary['session_id']} evaluated={summary['count']}")


if __name__ == "__main__":
    main()
