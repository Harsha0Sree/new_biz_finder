"""Export all formatted company MD dossiers for every company in the corpus.

Saves each company's full dossier (funding rounds, amount raised, backers,
and all scraped website pages) into BOTH:
- `data/company_prompts/<source>/<slug>.md` (latest view for API/UI)
- `data/sessions/<session_id>/<source>/prompts/<slug>.md` (segregated run snapshot)
"""

from __future__ import annotations

import time

from scanner.llm_analyzer import (
    EXPORT_CONTEXT_CHARS,
    EXPORT_SITE_PAGE_LIMIT,
    assemble_company_context,
    get_pipeline_companies,
)
from scanner.paths import COMPANY_PROMPTS, session_source_dir, source_prompts
from scanner.sessions import create_session, record_session_source, update_session
from scanner.storage import write_json, write_text


def export_all_prompts(year: str = "2026") -> list[dict]:
    """Write one full MD dossier per company, segregated by session and source."""
    COMPANY_PROMPTS.mkdir(parents=True, exist_ok=True)
    companies = get_pipeline_companies(year)
    session = create_session("export-prompts", meta={"year": year, "total": len(companies)})
    sid = session["session_id"]
    print(f"Exporting dossiers for {len(companies)} companies (session={sid})...")

    manifest = []
    t0 = time.time()

    for rank, comp in enumerate(companies, 1):
        slug = comp["slug"]
        source = comp.get("source") or "thesaasnews"
        name = comp.get("company") or slug
        date = comp.get("date") or comp.get("funding_date") or ""
        usd = comp.get("usd_equivalent") or 0.0
        round_field = comp.get("round_field") or ""
        category = comp.get("software_category") or ""
        website = comp.get("website") or ""

        prompt_content = assemble_company_context(
            comp,
            max_chars=EXPORT_CONTEXT_CHARS,
            page_limit=EXPORT_SITE_PAGE_LIMIT,
        )

        out_dir = source_prompts(source)
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file = out_dir / f"{slug}.md"
        write_text(out_file, prompt_content)

        sess_prompts_dir = session_source_dir(sid, source) / "prompts"
        sess_prompts_dir.mkdir(parents=True, exist_ok=True)
        write_text(sess_prompts_dir / f"{slug}.md", prompt_content)

        manifest.append({
            "rank": rank,
            "session_id": sid,
            "source": source,
            "company": name,
            "slug": slug,
            "date": date,
            "usd_equivalent": usd,
            "round": round_field,
            "category": category,
            "website": website,
            "prompt_file": str(out_file.relative_to(COMPANY_PROMPTS.parent.parent)),
            "session_file": f"data/sessions/{sid}/{source}/prompts/{slug}.md",
            "prompt_chars": len(prompt_content),
        })

        if rank % 250 == 0 or rank == len(companies):
            print(f"  [{rank}/{len(companies)}] Saved {slug}.md ({len(prompt_content):,} chars)")

    write_json(COMPANY_PROMPTS / "manifest.json", manifest, indent=2)

    by_source: dict[str, list[dict]] = {}
    for item in manifest:
        by_source.setdefault(item["source"], []).append(item)

    for source, items in by_source.items():
        lines = [
            f"# {source} — Company Dossiers Index",
            "",
            f"**Session**: `{sid}`  ",
            f"**Total Companies**: {len(items)}  ",
            f"**Exported At**: {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())}  ",
            f"**Directory**: `data/company_prompts/{source}/`  ",
            "",
            "| Rank | Date | Company | Round | Raised (USD) | Category | Dossier File |",
            "|:---:|:---:|:---|:---|:---:|:---|:---|",
        ]
        for item in items:
            usd_str = f"${item['usd_equivalent']:,.0f}" if item["usd_equivalent"] else "n/a"
            lines.append(
                f"| #{item['rank']} | {item['date']} | **{item['company']}** | "
                f"{item['round'] or 'n/a'} | {usd_str} | {item['category'] or 'n/a'} | "
                f"[{item['slug']}.md]({item['slug']}.md) |"
            )
        index_md = "\n".join(lines) + "\n"
        write_text(source_prompts(source) / "INDEX.md", index_md)
        write_text(session_source_dir(sid, source) / "prompts" / "INDEX.md", index_md)
        record_session_source(
            sid,
            source,
            {
                "count": len(items),
                "directory": f"data/sessions/{sid}/{source}/prompts",
                "latest_directory": f"data/company_prompts/{source}",
            },
        )

    update_session(sid, status="completed", meta={"total_exported": len(manifest)})
    elapsed = time.time() - t0
    print(f"\nSuccessfully exported {len(companies)} dossiers in {elapsed:.2f}s (session={sid}).")
    return manifest


if __name__ == "__main__":
    export_all_prompts()
