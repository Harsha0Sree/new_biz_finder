"""Step 4: high-concurrency async website scraper with batched atomic writes.

Fetches homepage, `/sitemap.xml`, and discovered same-domain subpages (keeping
`/about`, `/company`, `/team`, `/press`, `/blog`, `/pricing`, `/product`,
`/customers`, `/reviews`, `/docs`, `/integrations`, `/security`, `/changelog`,
`/faq`), extracts pricing and funding/backer mentions, and saves clean text in
`data/cache/text/site__<domain>__*.txt`.

Speed design:
- Uses `asyncio` + `httpx.AsyncClient` with high cross-host concurrency
  (default 64 concurrent domains, up to 6 concurrent subpages per host).
- Batches writes to `data/sites.json` via `update_sites_batch` instead of
  re-reading and rewriting the multi-MB JSON file on every domain.
- Fails fast on dead hosts (`connect=4s, read=8s`, 1 retry on homepage, 0 on
  subpages) and skips non-HTML binary/feed bodies immediately.
- Reuses `data/cache/pages/` so re-runs never re-download cached responses.
- Optional bounded Lightpanda fallback for `js_only` homepages only.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
import time
import warnings
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

from scanner.enrich import load_sites, update_site, update_sites_batch
from scanner.httpcache import (
    DEFAULT_HEADERS,
    NO_CACHE_STATUSES,
    RETRY_STATUSES,
    _paths,
    fetch,
    load_cached,
)
from scanner.paths import CORPUS, TEXT
from scanner.storage import read_json, write_bytes, write_json, write_text

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

TEXT_DIR = TEXT
COMPANIES_PATH = CORPUS

ALLOWED_PATH_RE = re.compile(
    r"^/(pricing|product|products|solutions|features|platform|technology|tech|"
    r"how-it-works|use-cases|customers|case-stud\w*|stories|results|"
    r"reviews?|testimonials?|feedback|wall-of-love|compare|alternatives|"
    r"faq|docs|documentation|integrations|security|overview|services|developers|changelog)(/|$)",
    re.IGNORECASE,
)

EXCLUDED_PATH_RE = re.compile(
    r"^/(privacy|terms|legal|cookies?|gdpr|dpa|subprocessors|imprint|login|logout|signin|signup|register|cart|checkout)(/|$)",
    re.IGNORECASE,
)

ASSET_EXT_RE = re.compile(
    r"\.(png|jpe?g|gif|webp|svg|ico|woff2?|ttf|eot|pdf|zip|mp4|webm|mp3|css|js|json|xml|rss|atom)$",
    re.IGNORECASE,
)

BOILERPLATE_LINE_RE = re.compile(
    r"(we use cookies|accept all cookies|manage cookie|cookie preferences|"
    r"privacy policy|terms of service|terms and conditions|all rights reserved|"
    r"subscribe to our newsletter|sign up for updates|©\s*20\d{2})",
    re.IGNORECASE,
)
MAX_SUBPAGES = 40
DEFAULT_CONCURRENCY = 64
SUBPAGES_PER_HOST = 6
FLUSH_EVERY = 25
MIN_TEXT_LEN_JS_ONLY = 250

_SITEMAP_LOC_RE = re.compile(r"<loc>(.*?)</loc>", re.IGNORECASE)
_FUNDING_MENTION_RE = re.compile(
    r"((?:raised|secured|closed)\s+(?:\$|€|£)?\d[\d.,]*\s*(?:m|million|b|billion|k|thousand)?[^.\n]{0,140}|"
    r"backed\s+by\s+[^.\n]{3,140}|"
    r"(?:pre-seed|seed|series\s+[a-e])\s+(?:round|funding)[^.\n]{0,120})",
    re.IGNORECASE,
)

PARKED_MARKERS = [
    "this domain is for sale",
    "buy this domain",
    "domain parking",
    "sedoparking",
    "afternic",
    "hugedomains",
    "dan.com",
    "parkingcrew",
    "bodis.com",
    "domain may be for sale",
]

_PRICE_RE = re.compile(
    r"[$€£]\s*\d[\d,]*(?:\.\d{1,2})?\s*"
    r"(?:/\s*(?:mo(?:nth)?|yr|year|user|seat|agent|dev|member))?",
    re.IGNORECASE,
)
_PLAN_RE = re.compile(
    r"\b(Free(?:\s+Tier)?|Starter|Pro|Professional|Growth|Business|Team|Enterprise|Custom|Usage-based)\b",
    re.IGNORECASE,
)
_SALES_LED_RE = re.compile(
    r"\b(book\s+a\s+demo|request\s+(?:a\s+)?demo|contact\s+sales|"
    r"talk\s+to\s+(?:sales|expert)|schedule\s+(?:a\s+)?demo|custom\s+pricing|"
    r"get\s+a\s+quote)\b",
    re.IGNORECASE,
)


def registered_domain(url: str | None) -> str | None:
    if not url:
        return None
    host = (urlsplit(url).hostname or "").lower()
    return host.removeprefix("www.") or None


def _clean_price(raw: str) -> str | None:
    cleaned = re.sub(r"\s+", "", raw)
    match = re.search(r"([\d,]+(?:\.\d+)?)", cleaned)
    if not match:
        return None
    amount = float(match.group(1).replace(",", ""))
    if amount <= 0 or amount > 100_000:
        return None
    if "/" not in cleaned and amount.is_integer() and 2015 <= amount <= 2030:
        return None
    return cleaned


def extract_pricing(soup: BeautifulSoup, text: str) -> dict:
    """Extract public price points, plan names, and sales-led CTAs."""
    valid_prices: list[str] = []
    for match in _PRICE_RE.finditer(text):
        trailing = text[match.end() : match.end() + 12]
        if re.match(r"\s*(?:million|billion|thousand|m|b|k|t)\b", trailing, re.IGNORECASE):
            continue
        price = _clean_price(match.group(0))
        if price and price not in valid_prices:
            valid_prices.append(price)

    plans: list[str] = []
    for match in _PLAN_RE.finditer(text):
        plan = match.group(1).title()
        if plan not in plans:
            plans.append(plan)

    has_sales_led = bool(_SALES_LED_RE.search(text))
    has_public_pricing = bool(valid_prices) and any(
        "/" in price or float(re.search(r"[\d,]+(?:\.\d+)?", price).group(0).replace(",", "")) < 5000
        for price in valid_prices
    )

    summary_parts = []
    if has_public_pricing:
        summary_parts.append(f"Public Pricing: {', '.join(valid_prices[:5])}")
        if plans:
            summary_parts.append(f"Tiers: {', '.join(plans[:5])}")
    elif has_sales_led:
        summary_parts.append(
            "Sales-Led / Enterprise: No public self-serve pricing "
            "(CTAs: 'Book a Demo' / 'Contact Sales')"
        )
    else:
        summary_parts.append("No public pricing published on website.")

    return {
        "has_public_pricing": has_public_pricing,
        "price_points": valid_prices[:10],
        "plans": plans[:8],
        "is_sales_led": has_sales_led,
        "summary": " | ".join(summary_parts),
    }


def extract_funding_mentions(text: str, limit: int = 8) -> list[str]:
    """Extract concise funding, round, and backer statements found on a website."""
    mentions: list[str] = []
    seen: set[str] = set()
    for match in _FUNDING_MENTION_RE.finditer(text or ""):
        snippet = re.sub(r"\s+", " ", match.group(0)).strip(" .,-;")
        if len(snippet) < 12 or snippet.lower() in seen:
            continue
        seen.add(snippet.lower())
        mentions.append(snippet[:220])
        if len(mentions) >= limit:
            break
    return mentions


def _next_data_strings(props: dict, depth: int = 3) -> list[str]:
    if depth <= 0:
        return []
    result: list[str] = []
    if isinstance(props, str):
        text = props.strip()
        if len(text) > 20 and not text.startswith(("http", "data:", "{", "[")):
            result.append(text)
    elif isinstance(props, dict):
        for key, value in props.items():
            if key not in ("_id", "id", "slug", "image", "icon", "url", "href"):
                result.extend(_next_data_strings(value, depth - 1))
    elif isinstance(props, list):
        for item in props[:15]:
            result.extend(_next_data_strings(item, depth - 1))
    return result


def strip_html(html: str) -> tuple[str, str, dict]:
    """Return (clean_text, title, pricing). Recovers SPA state and JSON-LD."""
    soup = BeautifulSoup(html, "lxml")
    title = soup.title.get_text(strip=True) if soup.title else ""
    meta_desc = ""
    desc_tag = (
        soup.find("meta", attrs={"name": re.compile(r"description", re.IGNORECASE)})
        or soup.find("meta", attrs={"property": re.compile(r"og:description", re.IGNORECASE)})
        or soup.find("meta", attrs={"name": re.compile(r"twitter:description", re.IGNORECASE)})
    )
    if desc_tag and desc_tag.get("content"):
        meta_desc = desc_tag["content"].strip()

    next_data_text = ""
    next_tag = soup.find("script", id="__NEXT_DATA__")
    if next_tag and next_tag.string:
        try:
            next_data = json.loads(next_tag.string)
            props = next_data.get("props", {}).get("pageProps", {})
            strings = _next_data_strings(props)
            if strings:
                next_data_text = "\n".join(dict.fromkeys(strings))[:4000]
        except (ValueError, AttributeError):
            pass

    json_ld_text = ""
    for script in soup.find_all("script", type="application/ld+json"):
        if not script.string:
            continue
        try:
            data = json.loads(script.string)
        except ValueError:
            continue
        entries = data if isinstance(data, list) else [data]
        if isinstance(data, dict) and isinstance(data.get("@graph"), list):
            entries = data["@graph"]
        for item in entries:
            if isinstance(item, dict):
                desc = item.get("description") or item.get("headline")
                if desc:
                    json_ld_text += f"\nStructured Info: {desc}"

    headings: list[str] = []
    for heading in soup.find_all(["h1", "h2", "h3"])[:12]:
        text = heading.get_text(" ", strip=True)
        if text and len(text) < 120 and text not in headings:
            headings.append(text)

    for tag in soup(["script", "style", "noscript", "svg", "iframe"]):
        tag.decompose()
    text = soup.get_text("\n", strip=True)
    text = re.sub(r"\n{3,}", "\n\n", text)

    if next_data_text and len(text) < 400:
        text = text + "\n\n" + next_data_text
    if json_ld_text and len(text) < 400:
        text = text + "\n\n" + json_ld_text

    header_parts = []
    if title:
        header_parts.append(f"Page Title: {title}")
    if meta_desc:
        header_parts.append(f"Meta Description: {meta_desc}")
    if headings:
        header_parts.append("Key Sections: " + " | ".join(headings))
    if header_parts:
        text = "\n".join(header_parts) + "\n\n" + text

    return text, title, extract_pricing(soup, text)


def classify(status_code: int, text: str) -> str:
    low = text[:4000].lower()
    if any(marker in low for marker in PARKED_MARKERS):
        return "dead_parked"
    if status_code >= 400:
        return "dead"
    if len(text.strip()) < MIN_TEXT_LEN_JS_ONLY:
        return "js_only"
    return "ok"


def _subpage_priority(p: str) -> int:
    pl = p.lower()
    if "pricing" in pl:
        return 0
    if any(k in pl for k in ("product", "how-it-works", "feature", "solution", "platform", "overview", "use-case")):
        return 1
    if any(k in pl for k in ("review", "testimonial", "feedback", "wall-of-love", "case-stud", "customer", "stories", "results")):
        return 2
    if any(k in pl for k in ("about", "company", "team", "leadership", "investor", "press", "news", "blog")):
        return 3
    if ALLOWED_PATH_RE.match(p):
        return 4
    return 5


def _find_lightpanda() -> str | None:
    found = shutil.which("lightpanda")
    if found:
        return found
    candidate = Path.home() / ".local" / "bin" / "lightpanda"
    if candidate.exists() and os.access(candidate, os.X_OK):
        return str(candidate)
    return None


def _fetch_with_lightpanda(url: str, timeout_s: float = 12.0) -> str | None:
    """Render a JS-only page via Lightpanda if installed (pure DOM rendering)."""
    binary = _find_lightpanda()
    if not binary:
        return None
    try:
        proc = subprocess.run(
            [binary, "fetch", "--dump", "html", url],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=timeout_s,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode == 0 and len(proc.stdout or "") > 200:
        return proc.stdout
    return None


def _is_html_type(content_type: str) -> bool:
    ct = (content_type or "").lower()
    if not ct:
        return True
    return any(tok in ct for tok in ("html", "xhtml", "xml", "text/plain"))


def _save_cache_entry(url: str, final_url: str, status: int, content_type: str, body: bytes) -> None:
    if status < 500 and status not in NO_CACHE_STATUSES:
        meta_path, body_path = _paths(url)
        write_bytes(body_path, body)
        write_json(
            meta_path,
            {
                "url": url,
                "final_url": final_url,
                "status": status,
                "content_type": content_type,
                "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            },
        )


async def _async_get(
    client: httpx.AsyncClient,
    url: str,
    *,
    retries: int = 0,
    force_refetch: bool = False,
) -> tuple[int, str, str, bytes] | str:
    """Return `(status, final_url, content_type, body)` or error string."""
    if not force_refetch:
        cached = load_cached(url)
        if cached is not None:
            return cached.status, cached.final_url, cached.content_type, cached.body

    resp: httpx.Response | None = None
    last_err = "request_failed"
    for attempt in range(retries + 1):
        try:
            resp = await client.get(url)
        except httpx.HTTPError as exc:
            last_err = f"{type(exc).__name__}"
            if attempt < retries:
                await asyncio.sleep(0.8 * (attempt + 1))
                continue
            return last_err
        if resp.status_code in RETRY_STATUSES and attempt < retries:
            await asyncio.sleep(0.8 * (attempt + 1))
            continue
        break

    if resp is None:
        return last_err
    ct = resp.headers.get("content-type", "")
    final_url = str(resp.url)
    if _is_html_type(ct):
        body = resp.content
        _save_cache_entry(url, final_url, resp.status_code, ct, body)
        return resp.status_code, final_url, ct, body
    return resp.status_code, final_url, ct, b""


def _extract_links_and_sitemap(
    domain: str,
    final_url: str,
    html_text: str,
    sitemap_xml: str,
    max_subpages: int,
) -> list[str]:
    discovered: list[str] = []
    seen_paths: set[str] = {"/"}
    soup = BeautifulSoup(html_text, "lxml")
    for anchor in soup.find_all("a", href=True):
        absolute = urljoin(final_url, anchor["href"])
        if registered_domain(absolute) != domain:
            continue
        path = (urlsplit(absolute).path or "/").rstrip("/") or "/"
        if path in seen_paths or EXCLUDED_PATH_RE.match(path) or ASSET_EXT_RE.search(path):
            continue
        seen_paths.add(path)
        discovered.append(path)

    if sitemap_xml and "<loc>" in sitemap_xml.lower():
        for loc in _SITEMAP_LOC_RE.findall(sitemap_xml):
            loc = loc.strip()
            if registered_domain(loc) != domain:
                continue
            p = (urlsplit(loc).path or "/").rstrip("/") or "/"
            if p in seen_paths or EXCLUDED_PATH_RE.match(p) or ASSET_EXT_RE.search(p):
                continue
            seen_paths.add(p)
            discovered.append(p)
            if len(discovered) >= max_subpages * 4:
                break

    discovered.sort(key=lambda p: (_subpage_priority(p), len(p), p))
    return discovered[:max_subpages]


async def _fetch_site_async(
    client: httpx.AsyncClient,
    domain: str,
    base_url: str,
    *,
    max_subpages: int = MAX_SUBPAGES,
    force_refetch: bool = False,
    js_fallback: bool = True,
    lp_sem: asyncio.Semaphore | None = None,
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "domain": domain,
        "base_url": base_url,
        "pages": {},
        "pricing": {},
        "site_funding_mentions": [],
        "fetched_at": None,
    }
    home = await _async_get(client, base_url, retries=2, force_refetch=force_refetch)
    if isinstance(home, str):
        entry["status"] = "dead"
        entry["error"] = home
        entry["fetched_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        return entry

    status_code, final_url, ct, body = home
    if not (200 <= status_code < 300):
        entry["status"] = classify(status_code, "")
        entry["http_status"] = status_code
        entry["fetched_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        return entry

    html_text = body.decode("utf-8", errors="replace") if _is_html_type(ct) else ""
    text, title, home_pricing = strip_html(html_text)
    status = classify(status_code, text)

    if status == "js_only" and js_fallback and lp_sem is not None and _find_lightpanda():
        async with lp_sem:
            rendered = await asyncio.to_thread(_fetch_with_lightpanda, final_url, 12.0)
        if rendered:
            r_text, r_title, r_pricing = strip_html(rendered)
            if len(r_text.strip()) > len(text.strip()):
                html_text, text, title, home_pricing = rendered, r_text, r_title or title, r_pricing
                status = classify(200, text)
                entry["rendered_with"] = "lightpanda"

    entry["status"] = status
    entry["title"] = title[:200]
    entry["final_url"] = final_url
    entry["pricing"] = home_pricing
    funding_mentions = list(extract_funding_mentions(text))
    write_text(TEXT_DIR / f"site__{domain}__home.txt", text)
    entry["pages"]["/"] = {"status": status, "chars": len(text)}

    if status in ("ok", "js_only") and max_subpages > 0:
        sitemap_res = await _async_get(
            client, urljoin(final_url, "/sitemap.xml"), retries=0, force_refetch=False
        )
        sitemap_xml = (
            sitemap_res[3].decode("utf-8", errors="replace")
            if isinstance(sitemap_res, tuple) and 200 <= sitemap_res[0] < 300 and sitemap_res[3]
            else ""
        )
        targets = _extract_links_and_sitemap(domain, final_url, html_text, sitemap_xml, max_subpages)

        host_sem = asyncio.Semaphore(SUBPAGES_PER_HOST)

        async def _grab_sub(path: str) -> tuple[str, dict[str, Any], list[str], dict[str, Any] | None]:
            sub_url = urljoin(final_url, path)
            async with host_sem:
                res = await _async_get(client, sub_url, retries=0, force_refetch=force_refetch)
            if isinstance(res, str):
                return path, {"status": "error", "error": res}, [], None
            sc, _fu, sct, sbody = res
            if not (200 <= sc < 300):
                return path, {"status": f"http_{sc}"}, [], None
            if not sbody or not _is_html_type(sct):
                return path, {"status": "non_html"}, [], None
            shtml = sbody.decode("utf-8", errors="replace")
            stext, _stitle, spricing = strip_html(shtml)
            sstatus = classify(sc, stext)
            fname = re.sub(r"[^a-z0-9]+", "_", path.lower()).strip("_")[:60] or "page"
            write_text(TEXT_DIR / f"site__{domain}__{fname}.txt", stext)
            return path, {"status": sstatus, "chars": len(stext)}, extract_funding_mentions(stext, limit=4), spricing

        if targets:
            sub_results = await asyncio.gather(*(_grab_sub(p) for p in targets))
            for path, meta, mentions, sub_pricing in sub_results:
                entry["pages"][path] = meta
                for mention in mentions:
                    if mention not in funding_mentions and len(funding_mentions) < 16:
                        funding_mentions.append(mention)
                if sub_pricing and (
                    sub_pricing.get("has_public_pricing")
                    or ("pricing" in path.lower() and not entry["pricing"].get("has_public_pricing"))
                ):
                    entry["pricing"] = sub_pricing

    entry["site_funding_mentions"] = funding_mentions
    entry["fetched_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    return entry


def fetch_site(
    domain: str,
    base_url: str,
    max_subpages: int = MAX_SUBPAGES,
    force_refetch: bool = False,
) -> dict:
    """Synchronous single-site wrapper kept for direct callers and tests."""
    entry: dict = {
        "domain": domain,
        "base_url": base_url,
        "pages": {},
        "pricing": {},
        "site_funding_mentions": [],
        "fetched_at": None,
    }
    try:
        resp = fetch(base_url, timeout=12.0, retries=1, force_refetch=force_refetch)
    except ConnectionError as exc:
        entry["status"] = "dead"
        entry["error"] = str(exc)[:200]
        return entry
    if not resp.ok:
        entry["status"] = classify(resp.status, "")
        entry["http_status"] = resp.status
        return entry

    html_text = resp.text
    text, title, home_pricing = strip_html(html_text)
    status = classify(resp.status, text)
    if status == "js_only":
        rendered = _fetch_with_lightpanda(resp.final_url)
        if rendered:
            r_text, r_title, r_pricing = strip_html(rendered)
            if len(r_text.strip()) > len(text.strip()):
                html_text, text, title, home_pricing = rendered, r_text, r_title or title, r_pricing
                status = classify(200, text)
                entry["rendered_with"] = "lightpanda"

    entry["status"] = status
    entry["title"] = title[:200]
    entry["final_url"] = resp.final_url
    entry["pricing"] = home_pricing
    funding_mentions = list(extract_funding_mentions(text))
    write_text(TEXT_DIR / f"site__{domain}__home.txt", text)
    entry["pages"]["/"] = {"status": status, "chars": len(text)}

    if status in ("ok", "js_only"):
        targets = _extract_links_and_sitemap(domain, resp.final_url, html_text, "", max_subpages)
        for path in targets:
            sub_url = urljoin(resp.final_url, path)
            try:
                sub_resp = fetch(sub_url, timeout=8.0, retries=0, force_refetch=force_refetch)
            except ConnectionError:
                entry["pages"][path] = {"status": "error"}
                continue
            if not sub_resp.ok:
                entry["pages"][path] = {"status": f"http_{sub_resp.status}"}
                continue
            sub_text, _title, sub_pricing = strip_html(sub_resp.text)
            sub_status = classify(sub_resp.status, sub_text)
            fname = re.sub(r"[^a-z0-9]+", "_", path.lower()).strip("_")[:60] or "page"
            write_text(TEXT_DIR / f"site__{domain}__{fname}.txt", sub_text)
            entry["pages"][path] = {"status": sub_status, "chars": len(sub_text)}
            for mention in extract_funding_mentions(sub_text, limit=4):
                if mention not in funding_mentions and len(funding_mentions) < 16:
                    funding_mentions.append(mention)
            if sub_pricing.get("has_public_pricing") or (
                "pricing" in path.lower() and not entry["pricing"].get("has_public_pricing")
            ):
                entry["pricing"] = sub_pricing

    entry["site_funding_mentions"] = funding_mentions
    entry["fetched_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    update_site(domain, entry)
    return entry


async def _run_async(
    todo: list[dict[str, Any]],
    *,
    concurrency: int = DEFAULT_CONCURRENCY,
    max_subpages: int = MAX_SUBPAGES,
    refetch: bool = False,
    js_fallback: bool = True,
) -> None:
    started = time.time()
    timeout = httpx.Timeout(connect=8.0, read=12.0, write=8.0, pool=30.0)
    limits = httpx.Limits(
        max_connections=max(64, concurrency * 4),
        max_keepalive_connections=max(32, concurrency * 2),
    )
    sem = asyncio.Semaphore(concurrency)
    lp_sem = asyncio.Semaphore(2)
    pending_writes: dict[str, dict[str, Any]] = {}
    done = 0
    total = len(todo)

    async with httpx.AsyncClient(
        timeout=timeout,
        limits=limits,
        follow_redirects=True,
        headers=DEFAULT_HEADERS,
    ) as client:

        async def _worker(company: dict[str, Any]) -> None:
            nonlocal done
            domain = str(company["domain"])
            website = str(company.get("website") or f"https://{domain}")
            async with sem:
                try:
                    entry = await _fetch_site_async(
                        client,
                        domain,
                        website,
                        max_subpages=max_subpages,
                        force_refetch=refetch,
                        js_fallback=js_fallback,
                        lp_sem=lp_sem,
                    )
                except Exception as exc:
                    entry = {
                        "domain": domain,
                        "base_url": website,
                        "status": "error",
                        "error": str(exc)[:200],
                        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    }
            pending_writes[domain] = entry
            done += 1
            if len(pending_writes) >= FLUSH_EVERY or done == total:
                batch = dict(pending_writes)
                pending_writes.clear()
                await asyncio.to_thread(update_sites_batch, batch)
            if done % 50 == 0 or done == total:
                elapsed = time.time() - started
                rate = done / elapsed if elapsed else 0.0
                print(f"  {done}/{total} ({rate:.1f} sites/s, {elapsed:.1f}s)", flush=True)

        try:
            await asyncio.gather(*(_worker(c) for c in todo))
        finally:
            if pending_writes:
                update_sites_batch(dict(pending_writes))
                pending_writes.clear()


def _cli() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Step 4: high-concurrency async website scraper")
    parser.add_argument("--limit", type=int, default=None, help="Max companies to fetch")
    parser.add_argument("--workers", type=int, default=DEFAULT_CONCURRENCY, help="Concurrent domains (1-128)")
    parser.add_argument("--max-pages", type=int, default=MAX_SUBPAGES, help="Max subpages per site")
    parser.add_argument("--no-js", action="store_true", help="Disable Lightpanda JS-only homepage fallback")
    parser.add_argument("--refetch", action="store_true", help="Re-fetch even cached sites")
    parser.add_argument("--retry-failed", action="store_true", help="Re-fetch sites recorded as connection_failed or error")
    parser.add_argument("--shard-index", type=int, default=0, help="Shard index (0-based) for multi-process runs")
    parser.add_argument("--shard-count", type=int, default=1, help="Total number of parallel shards")
    return parser.parse_args()


def main(
    limit: int | None = None,
    workers: int = DEFAULT_CONCURRENCY,
    refetch: bool = False,
    retry_failed: bool = False,
    max_subpages: int = MAX_SUBPAGES,
    js_fallback: bool = True,
    shard_index: int = 0,
    shard_count: int = 1,
) -> None:
    concurrency = max(1, min(int(workers), 128))
    max_subpages = max(0, min(int(max_subpages), 200))
    shard_count = max(1, int(shard_count))
    shard_index = max(0, min(int(shard_index), shard_count - 1))
    companies = read_json(COMPANIES_PATH)
    if companies is None:
        raise FileNotFoundError(f"{COMPANIES_PATH} not found. Run scanner.fetch_articles first.")
    unique = [c for c in companies if not c.get("duplicate_of_previous")]
    existing_sites = load_sites() if not refetch else {}
    todo = []
    seen_todo: set[str] = set()
    for company in unique:
        domain = company.get("domain")
        if not domain or domain in seen_todo:
            continue
        prev = existing_sites.get(domain)
        if prev is not None:
            if not retry_failed:
                continue
            is_retryable = (
                prev.get("status") == "error"
                or prev.get("error") == "connection_failed"
                or prev.get("error") in {"PoolTimeout", "ConnectTimeout", "ReadTimeout"}
            )
            if not is_retryable:
                continue
        seen_todo.add(domain)
        todo.append(company)
    if shard_count > 1:
        todo = [c for i, c in enumerate(todo) if i % shard_count == shard_index]
    print(
        f"{len(unique)} unique companies, {len(todo)} sites to fetch "
        f"(shard={shard_index + 1}/{shard_count}, concurrency={concurrency}, "
        f"max_subpages={max_subpages}, js_fallback={js_fallback})",
        flush=True,
    )
    if limit is not None:
        todo = todo[:limit]
        print(f"limiting to {limit}", flush=True)

    if todo:
        asyncio.run(
            _run_async(
                todo,
                concurrency=concurrency,
                max_subpages=max_subpages,
                refetch=refetch,
                js_fallback=js_fallback,
            )
        )

    statuses: dict[str, int] = {}
    for entry in load_sites().values():
        key = entry.get("status", "?")
        statuses[key] = statuses.get(key, 0) + 1
    print("done:", statuses, flush=True)


if __name__ == "__main__":
    args = _cli()
    main(
        limit=args.limit,
        workers=args.workers,
        refetch=args.refetch,
        retry_failed=args.retry_failed,
        max_subpages=args.max_pages,
        js_fallback=not args.no_js,
        shard_index=args.shard_index,
        shard_count=args.shard_count,
    )
