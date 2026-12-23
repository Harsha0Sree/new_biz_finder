"""Join company records with the site data collected in step 4.

`companies.json` is written before websites are fetched, so pricing and site
status live only in `sites.json`. Evaluators need both on the company record.
Keeping the join here means every consumer sees the same shape.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from scanner.paths import SITES
from scanner.storage import read_json, write_json

try:
    import fcntl

    @contextmanager
    def _file_lock(path: Path) -> Iterator[None]:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a+") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

except ImportError:  # pragma: no cover - non-Linux fallback
    @contextmanager
    def _file_lock(path: Path) -> Iterator[None]:
        yield

_sites_lock = threading.Lock()


def load_sites(path=SITES) -> dict[str, dict[str, Any]]:
    payload = read_json(path, {"sites": {}})
    if not isinstance(payload, dict):
        return {}
    sites = payload.get("sites", {})
    return sites if isinstance(sites, dict) else {}


def enrich_company(company: dict[str, Any], sites: dict[str, dict[str, Any]]) -> dict[str, Any]:
    domain = company.get("domain")
    site = sites.get(domain) if domain else None
    if not site:
        return dict(company)
    return {
        **company,
        "site_status": site.get("status"),
        "pricing": site.get("pricing") or {},
    }


def enrich_companies(
    companies: list[dict[str, Any]],
    sites: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    site_index = load_sites() if sites is None else sites
    return [enrich_company(company, site_index) for company in companies]


def update_site(
    domain: str,
    record: dict[str, Any],
    path=SITES,
) -> None:
    """Merge one site record into sites.json."""
    update_sites_batch({domain: record}, path=path)


def update_sites_batch(
    updates: dict[str, dict[str, Any]],
    path=SITES,
) -> None:
    """Merge many site records into sites.json in one atomic write.

    Serialized across threads with `_sites_lock` and across processes with
    an flock on a sibling lockfile, avoiding O(N^2) full-file rewrites.
    """
    if not updates:
        return
    path = Path(path)
    with _sites_lock, _file_lock(path.with_suffix(path.suffix + ".lock")):
        payload = read_json(path, {"sites": {}})
        sites = payload.setdefault("sites", {})
        sites.update(updates)
        write_json(path, payload)
