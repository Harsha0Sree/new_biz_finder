"""FastAPI backend server for New Biz Finder frontend (shadcn/ui).

Exposes:
- Overview, sources, and segregated per-session views
- Searchable, filterable company explorer with full MD dossier & site details
- Unified live model discovery (OpenCode free/all + NVIDIA NIM) and probing
- Editable Council configuration (selected judge models, chair, timeout, prompt)
- Background jobs for Council evaluation runs and pipeline scrapes/exports
  (including explicit `thesaasnews` handling)

Run with:
    uv run uvicorn scanner.server:app --host 127.0.0.1 --port 8000 --reload
"""

from __future__ import annotations

import os
import re
import threading
import time
import uuid
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from scanner.companies import build_corpus, load_corpus, load_source_companies
from scanner.council import (
    find_company_council_evals,
    find_opencode_binary,
    list_all_models,
    list_council_runs,
    list_opencode_models,
    load_council_config,
    load_council_eval,
    probe_model,
    run_council_batch,
    save_council_config,
)
from scanner.enrich import enrich_companies, load_sites
from scanner.env import load_dotenv
from scanner.llm_analyzer import EXPORT_CONTEXT_CHARS, assemble_company_context
from scanner.paths import (
    ALL_SOURCES,
    COMPANY_PROMPTS,
    PRODUCTHUNT_DEFAULT_HTML,
    SOURCE_TBSAASNEWS,
    source_evals,
    source_index,
    source_llm_evals,
    source_prompts,
)
from scanner.sessions import (
    create_session,
    list_sessions,
    load_session,
    record_session_source,
    update_session,
)
from scanner.storage import read_json

load_dotenv()

app = FastAPI(title="New Biz Finder API", version="2.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

SAFE_SLUG_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,200}$")

_JOBS: dict[str, dict[str, Any]] = {}
_JOBS_LOCK = threading.Lock()

SOURCE_META: dict[str, dict[str, str]] = {
    "thesaasnews": {
        "label": "thesaasnews",
        "rule": "Seed / Pre-seed >= $10M USD-equivalent",
        "url": "https://www.thesaasnews.com/",
    },
    "techcrunch": {
        "label": "TechCrunch",
        "rule": "All 2026 startup articles (no funding floor)",
        "url": "https://techcrunch.com/latest/",
    },
    "startups_gallery": {
        "label": "startups.gallery",
        "rule": "All companies from sitemap + /news (no funding floor)",
        "url": "https://startups.gallery/",
    },
    "yc": {
        "label": "Y Combinator",
        "rule": "2026–2027 batches (W26, S26, Sp26, F26, W27, S27)",
        "url": "https://www.ycombinator.com/companies",
    },
    "producthunt": {
        "label": "Product Hunt",
        "rule": "2026 launches with > 500 upvotes",
        "url": "https://www.producthunt.com/leaderboard/yearly/2026",
    },
}


def _safe_source(source: str) -> str:
    if source not in ALL_SOURCES:
        raise HTTPException(status_code=400, detail=f"Unknown source: {source}")
    return source


def _safe_slug(slug: str) -> str:
    if not SAFE_SLUG_RE.match(slug):
        raise HTTPException(status_code=400, detail=f"Invalid slug: {slug}")
    return slug


def _new_job(kind: str, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    job_id = uuid.uuid4().hex[:12]
    job = {
        "job_id": job_id,
        "kind": kind,
        "status": "running",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "finished_at": None,
        "logs": [],
        "result": None,
        "error": None,
        "meta": meta or {},
    }
    with _JOBS_LOCK:
        _JOBS[job_id] = job
    return job


def _job_log(job_id: str, line: str) -> None:
    stamp = time.strftime("%H:%M:%S", time.gmtime())
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if not job:
            return
        job["logs"].append(f"[{stamp}] {line}")
        if len(job["logs"]) > 300:
            job["logs"] = job["logs"][-300:]
        job["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _job_finish(job_id: str, *, result: Any = None, error: str | None = None) -> None:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if not job:
            return
        job["status"] = "failed" if error else "completed"
        job["result"] = result
        job["error"] = error
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        job["updated_at"] = now
        job["finished_at"] = now


def _sort_companies_recent(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items.sort(
        key=lambda c: (
            str(c.get("date") or c.get("funding_date") or ""),
            float(c.get("usd_equivalent") or 0.0),
        ),
        reverse=True,
    )
    return items


def _all_enriched_companies() -> list[dict[str, Any]]:
    raw = [c for c in load_corpus() if not c.get("duplicate_of_previous")]
    return enrich_companies(raw)


def _source_summary(source: str) -> dict[str, Any]:
    meta = SOURCE_META.get(source, {"label": source, "rule": "", "url": ""})
    companies = load_source_companies(source)
    idx = read_json(source_index(source)) or {}
    prompts_dir = source_prompts(source)
    prompt_count = (
        sum(1 for f in prompts_dir.glob("*.md") if f.name != "INDEX.md")
        if prompts_dir.exists()
        else 0
    )
    deep_dir = source_evals(source)
    deep_count = sum(1 for _ in deep_dir.glob("*.json")) if deep_dir.exists() else 0
    llm_dir = source_llm_evals(source)
    llm_count = sum(1 for _ in llm_dir.glob("*.json")) if llm_dir.exists() else 0
    extra: dict[str, Any] = {}
    if source == "producthunt":
        extra["has_api_token"] = bool((os.getenv("PRODUCTHUNT_TOKEN") or "").strip())
        extra["has_snapshot"] = PRODUCTHUNT_DEFAULT_HTML.exists()
        extra["mode"] = idx.get("mode") or ("graphql" if extra["has_api_token"] else "html_snapshot")
    if source == "techcrunch":
        extra["verdicts"] = idx.get("verdicts") or {}
        extra["expected_total"] = idx.get("expected_total") or 0
        extra["fetched_total"] = idx.get("fetched_total") or 0
    return {
        "source": source,
        "label": meta["label"],
        "rule": meta["rule"],
        "url": meta["url"],
        "company_count": len(companies),
        "prompt_count": prompt_count,
        "deep_eval_count": deep_count,
        "llm_eval_count": llm_count,
        "fetched_at": idx.get("fetched_at") or idx.get("crawled_at") or idx.get("generated_at"),
        "folder": f"data/sources/{source}",
        "prompts_folder": f"data/company_prompts/{source}",
        "extra": extra,
    }


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "ok": True,
        "opencode_available": find_opencode_binary() is not None,
        "opencode_path": find_opencode_binary(),
        "nvidia_configured": bool((os.getenv("NVIDIA_API_KEY") or "").strip()),
    }


@app.get("/api/overview")
def overview() -> dict[str, Any]:
    sources = [_source_summary(s) for s in ALL_SOURCES]
    corpus = load_corpus()
    unique = [c for c in corpus if not c.get("duplicate_of_previous")]
    sites = load_sites()
    sessions = list_sessions(limit=200)
    runs = list_council_runs(limit=200)
    prompts_total = sum(s["prompt_count"] for s in sources)
    return {
        "totals": {
            "corpus_records": len(corpus),
            "unique_companies": len(unique),
            "sites_scraped": len(sites),
            "prompts_exported": prompts_total,
            "sessions": len(sessions),
            "council_runs": len(runs),
            "council_evaluated": sum(int(r.get("count") or 0) for r in runs),
        },
        "sources": sources,
        "recent_sessions": sessions[:10],
        "recent_council_runs": runs[:10],
        "opencode_available": find_opencode_binary() is not None,
        "nvidia_configured": bool((os.getenv("NVIDIA_API_KEY") or "").strip()),
    }


@app.get("/api/sources")
def get_sources() -> list[dict[str, Any]]:
    return [_source_summary(s) for s in ALL_SOURCES]


@app.get("/api/companies")
def list_companies(
    source: str | None = None,
    q: str = "",
    has_funding: bool = False,
    round_filter: str | None = Query(default=None, alias="round"),
    batch: str | None = None,
    min_upvotes: int | None = None,
    sort: str = "date",
    limit: int = Query(default=60, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    if source and source != "all":
        _safe_source(source)
        items = enrich_companies(load_source_companies(source))
    else:
        items = _all_enriched_companies()

    query = q.strip().lower()
    filtered: list[dict[str, Any]] = []
    for c in items:
        if has_funding and not (c.get("usd_equivalent") or c.get("raised_raw")):
            continue
        if round_filter and round_filter.lower() not in str(c.get("round_field") or "").lower():
            continue
        if batch and str(c.get("batch") or "") != batch:
            continue
        if min_upvotes is not None and int(c.get("upvotes") or 0) < min_upvotes:
            continue
        if query:
            hay = " ".join(
                str(c.get(k) or "")
                for k in (
                    "company",
                    "domain",
                    "description",
                    "software_category",
                    "lead_investor",
                    "additional_investors",
                    "round_field",
                    "batch",
                    "title",
                )
            ).lower()
            if query not in hay:
                continue
        filtered.append(c)

    if sort == "raised":
        filtered.sort(key=lambda c: float(c.get("usd_equivalent") or 0.0), reverse=True)
    elif sort == "upvotes":
        filtered.sort(key=lambda c: int(c.get("upvotes") or 0), reverse=True)
    elif sort == "name":
        filtered.sort(key=lambda c: str(c.get("company") or "").lower())
    else:
        _sort_companies_recent(filtered)

    total = len(filtered)
    page = filtered[offset : offset + limit]
    rows = [
        {
            "slug": c.get("slug"),
            "source": c.get("source"),
            "company": c.get("company"),
            "domain": c.get("domain"),
            "website": c.get("website"),
            "description": c.get("description") or "",
            "raised_raw": c.get("raised_raw") or "",
            "usd_equivalent": float(c.get("usd_equivalent") or 0.0),
            "round_field": c.get("round_field") or "",
            "date": c.get("date") or c.get("funding_date") or "",
            "lead_investor": c.get("lead_investor") or "",
            "software_category": c.get("software_category") or "",
            "batch": c.get("batch") or "",
            "upvotes": int(c.get("upvotes") or 0),
            "comments_count": int(c.get("comments_count") or 0),
            "site_status": c.get("site_status") or "",
            "has_pricing": bool((c.get("pricing") or {}).get("has_public_pricing")),
            "also_in_sources": c.get("also_in_sources") or [],
            "has_prompt_md": (source_prompts(str(c.get("source") or "")) / f"{c.get('slug')}.md").exists(),
        }
        for c in page
    ]
    return {"total": total, "offset": offset, "limit": limit, "items": rows}


@app.get("/api/companies/{source}/{slug}")
def get_company_detail(source: str, slug: str) -> dict[str, Any]:
    _safe_source(source)
    _safe_slug(slug)
    candidates = load_source_companies(source)
    company = next((c for c in candidates if c.get("slug") == slug), None)
    if company is None:
        company = next(
            (c for c in load_corpus() if c.get("source") == source and c.get("slug") == slug),
            None,
        )
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found")

    enriched = enrich_companies([company])[0]
    prompt_path = source_prompts(source) / f"{slug}.md"
    if prompt_path.exists():
        dossier_md = prompt_path.read_text(encoding="utf-8", errors="replace")
    else:
        dossier_md = assemble_company_context(enriched, max_chars=EXPORT_CONTEXT_CHARS)

    council_evals = find_company_council_evals(source, slug)
    llm_eval = read_json(source_llm_evals(source) / f"{slug}.json")
    deep_eval = read_json(source_evals(source) / f"{slug}.json")
    return {
        "company": enriched,
        "dossier_md": dossier_md,
        "dossier_path": (
            str(prompt_path.relative_to(COMPANY_PROMPTS.parent.parent))
            if prompt_path.exists()
            else None
        ),
        "council_evals": council_evals,
        "llm_eval": llm_eval,
        "deep_eval": deep_eval,
    }


@app.get("/api/sessions")
def get_sessions(limit: int = Query(default=50, ge=1, le=200)) -> list[dict[str, Any]]:
    return list_sessions(limit=limit)


@app.get("/api/sessions/{session_id}")
def get_session_detail(session_id: str) -> dict[str, Any]:
    _safe_slug(session_id)
    data = load_session(session_id)
    if not data:
        raise HTTPException(status_code=404, detail="Session not found")
    return data


@app.get("/api/models")
def unified_models(
    refresh: bool = False,
    free_only: bool = False,
    backend: str | None = None,
) -> dict[str, Any]:
    """Unified live catalog of OpenCode (free/all) and NVIDIA NIM models."""
    return list_all_models(refresh=refresh, free_only=free_only, backend=backend)


@app.get("/api/opencode/models")
def opencode_models(refresh: bool = False, free_only: bool = False) -> dict[str, Any]:
    """Backwards-compatible OpenCode model endpoint (also includes free flag fix)."""
    models = list_opencode_models(refresh=refresh)
    if free_only:
        models = [m for m in models if m.get("free")]
    providers = sorted({m["provider"] for m in models})
    return {
        "available": find_opencode_binary() is not None,
        "count": len(models),
        "providers": providers,
        "models": models,
    }


class ModelProbeRequest(BaseModel):
    model: str
    timeout_s: int = Field(default=25, ge=5, le=120)


@app.post("/api/models/probe")
def probe_single_model(body: ModelProbeRequest) -> dict[str, Any]:
    return probe_model(body.model, timeout_s=body.timeout_s)


class CouncilConfigUpdate(BaseModel):
    models: list[str] | None = None
    chair_model: str | None = None
    enable_critique_round: bool | None = None
    timeout_s: int | None = None
    system_prompt: str | None = None


@app.get("/api/council/config")
def get_council_config() -> dict[str, Any]:
    return load_council_config()


@app.put("/api/council/config")
def put_council_config(body: CouncilConfigUpdate) -> dict[str, Any]:
    return save_council_config(
        models=body.models,
        chair_model=body.chair_model,
        enable_critique_round=body.enable_critique_round,
        timeout_s=body.timeout_s,
        system_prompt=body.system_prompt,
    )


@app.get("/api/council/runs")
def get_council_runs(limit: int = Query(default=50, ge=1, le=200)) -> list[dict[str, Any]]:
    return list_council_runs(limit=limit)


@app.get("/api/council/runs/{session_id}")
def get_council_run_detail(session_id: str) -> dict[str, Any]:
    _safe_slug(session_id)
    runs = list_council_runs(limit=200)
    match = next((r for r in runs if r.get("session_id") == session_id), None)
    if not match:
        raise HTTPException(status_code=404, detail="Council run not found")
    return match


@app.get("/api/council/evals/{session_id}/{source}/{slug}")
def get_council_eval_detail(session_id: str, source: str, slug: str) -> dict[str, Any]:
    _safe_slug(session_id)
    _safe_source(source)
    _safe_slug(slug)
    data = load_council_eval(session_id, source, slug)
    if not data:
        raise HTTPException(status_code=404, detail="Council evaluation not found")
    return data


class CouncilRunRequest(BaseModel):
    source: str | None = None
    slugs: list[str] = Field(default_factory=list)
    limit: int = Field(default=3, ge=1, le=100)
    models: list[str] | None = None
    chair_model: str | None = None
    system_prompt: str | None = None
    enable_critique_round: bool | None = None
    timeout_s: int | None = Field(default=None, ge=20, le=600)


@app.post("/api/council/run")
def start_council_run(req: CouncilRunRequest) -> dict[str, Any]:
    cfg = load_council_config()
    selected_models = list(req.models if req.models is not None else cfg["models"])
    if not selected_models:
        raise HTTPException(
            status_code=400,
            detail="No judge models selected. Pick at least one OpenCode or NVIDIA NIM model.",
        )

    if req.source and req.source != "all":
        _safe_source(req.source)
        pool = enrich_companies(load_source_companies(req.source))
    else:
        pool = _all_enriched_companies()

    _sort_companies_recent(pool)

    if req.slugs:
        wanted = set(req.slugs)
        selected = [c for c in pool if c.get("slug") in wanted]
    else:
        selected = pool[: req.limit]

    if not selected:
        raise HTTPException(status_code=404, detail="No matching companies to evaluate")

    job = _new_job(
        "council",
        meta={
            "count": len(selected),
            "source": req.source or "all",
            "models": selected_models,
            "chair_model": req.chair_model or cfg.get("chair_model") or selected_models[0],
            "timeout_s": req.timeout_s or cfg.get("timeout_s") or 120,
        },
    )

    def _runner() -> None:
        try:
            _job_log(job["job_id"], f"Starting council for {len(selected)} company(ies) with {len(selected_models)} model(s)")
            summary = run_council_batch(
                selected,
                models=selected_models,
                chair_model=req.chair_model,
                system_prompt=req.system_prompt,
                enable_critique_round=req.enable_critique_round,
                timeout_s=req.timeout_s,
                on_progress=lambda msg: _job_log(job["job_id"], str(msg)),
            )
            _job_finish(job["job_id"], result={"session_id": summary["session_id"], "count": summary["count"]})
        except Exception as exc:
            _job_log(job["job_id"], f"ERROR: {exc}")
            _job_finish(job["job_id"], error=str(exc))

    threading.Thread(target=_runner, daemon=True).start()
    return {"job_id": job["job_id"], "status": "running", "company_count": len(selected)}


class PipelineRunRequest(BaseModel):
    action: str  # crawl | extract | corpus | fetch-sites | export-prompts
    source: str | None = None
    force: bool = False
    limit: int | None = None
    model: str | None = None
    max_subpages: int | None = Field(default=None, ge=1, le=200)


@app.post("/api/pipeline/run")
def start_pipeline_run(req: PipelineRunRequest) -> dict[str, Any]:
    if req.action not in {"crawl", "extract", "corpus", "fetch-sites", "export-prompts"}:
        raise HTTPException(status_code=400, detail=f"Unsupported action: {req.action}")
    if req.source and req.source != "all":
        _safe_source(req.source)

    job = _new_job(
        "pipeline",
        meta={"action": req.action, "source": req.source or "all", "model": req.model},
    )

    def _runner() -> None:
        try:
            sid = create_session(
                "pipeline",
                meta={"action": req.action, "source": req.source or "all", "model": req.model},
            )["session_id"]
            _job_log(job["job_id"], f"Session {sid}: action={req.action} source={req.source or 'all'}")
            if req.action == "crawl":
                from scanner.sources.registry import ADAPTERS

                targets = list(ALL_SOURCES) if not req.source or req.source == "all" else [req.source]
                for src in targets:
                    if src == SOURCE_TBSAASNEWS:
                        from scanner.crawl_index import main as crawl_index_main

                        _job_log(job["job_id"], "Crawling thesaasnews index...")
                        crawl_index_main(refetch=req.force)
                        record_session_source(sid, src, {"count": len(load_source_companies(src))})
                        _job_log(job["job_id"], "Crawled thesaasnews index")
                        continue
                    adapter = ADAPTERS[src]
                    _job_log(job["job_id"], f"Crawling {src}...")
                    res = (
                        adapter.crawl_with_fallback(force=req.force)
                        if hasattr(adapter, "crawl_with_fallback")
                        else adapter.crawl(force=req.force)
                    )
                    record_session_source(
                        sid,
                        src,
                        {"count": res.get("fetched_total") or res.get("total") or res.get("qualifying") or 0},
                    )
                    _job_log(job["job_id"], f"Crawled {src}: {res}")
            elif req.action == "extract":
                from scanner.sources.registry import ADAPTERS

                targets = list(ALL_SOURCES) if not req.source or req.source == "all" else [req.source]
                for src in targets:
                    if src == SOURCE_TBSAASNEWS:
                        from scanner.fetch_articles import main as fetch_articles_main
                        from scanner.filter_articles import main as filter_articles_main

                        _job_log(job["job_id"], "Filtering and fetching thesaasnews articles...")
                        filter_articles_main()
                        fetch_articles_main(reparse=req.force)
                        count = len(load_source_companies(src))
                        record_session_source(sid, src, {"count": count})
                        _job_log(job["job_id"], f"Extracted thesaasnews: {count} companies")
                        continue
                    _job_log(job["job_id"], f"Extracting {src}...")
                    adapter = ADAPTERS[src]
                    if src == "techcrunch":
                        records = adapter.extract(
                            limit=req.limit,
                            force=req.force,
                            model=req.model or None,
                        )
                    else:
                        records = adapter.extract()
                    record_session_source(sid, src, {"count": len(records)})
                    _job_log(job["job_id"], f"Extracted {src}: {len(records)} companies")
                corpus = build_corpus()
                _job_log(job["job_id"], f"Rebuilt corpus: {len(corpus)} records")
            elif req.action == "corpus":
                corpus = build_corpus()
                _job_log(job["job_id"], f"Rebuilt corpus: {len(corpus)} records")
            elif req.action == "fetch-sites":
                from scanner.fetch_sites import MAX_SUBPAGES
                from scanner.fetch_sites import main as fetch_sites_main

                pages = req.max_subpages or MAX_SUBPAGES
                _job_log(job["job_id"], f"Fetching sites (limit={req.limit}, max_subpages={pages})...")
                fetch_sites_main(
                    limit=req.limit,
                    workers=64,
                    refetch=req.force,
                    max_subpages=pages,
                )
                _job_log(job["job_id"], "Site fetch complete")
            elif req.action == "export-prompts":
                from scanner.export_prompts import export_all_prompts

                _job_log(job["job_id"], "Exporting clean company MD dossiers...")
                manifest = export_all_prompts()
                _job_log(job["job_id"], f"Exported {len(manifest)} dossiers")

            update_session(sid, status="completed")
            _job_finish(job["job_id"], result={"session_id": sid})
        except Exception as exc:
            _job_log(job["job_id"], f"ERROR: {exc}")
            _job_finish(job["job_id"], error=str(exc))

    threading.Thread(target=_runner, daemon=True).start()
    return {"job_id": job["job_id"], "status": "running"}


@app.get("/api/jobs")
def get_jobs() -> list[dict[str, Any]]:
    with _JOBS_LOCK:
        return list(reversed(list(_JOBS.values())))[:50]


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job
