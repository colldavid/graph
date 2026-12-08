"""OpenAlex: co-authorship (data is CC0).

Suggested flow (handoff section 3):
  1. `deshgraph openalex find "Name"`  lists candidate authors with institutions and topics;
  2. the user confirms one, and `deshgraph openalex link P003 A123...` saves the ID;
  3. `deshgraph openalex pull` fetches every saved author's works (cursor paging, 100 per
     page), caches each response, and records each author list as mentions and an item.

Works with more than `max_authors` authors (25) are skipped entirely: they are ignored by the
scoring anyway, and recording them would flood the mention list.

The API key, if any, is read from OPENALEX_API_KEY and never cached or printed.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable, Iterator

from ..store import Item, Mention
from .http import CachedClient

BASE = "https://api.openalex.org"


def short_id(openalex_url: str) -> str:
    return (openalex_url or "").rstrip("/").rsplit("/", 1)[-1]


def client(data_dir: Path) -> CachedClient:
    return CachedClient(Path(data_dir) / "cache" / "openalex", min_interval=1 / 25)


def _auth() -> dict:
    key = os.environ.get("OPENALEX_API_KEY", "")
    return {"api_key": key} if key else {}


def search_authors(name: str, http: CachedClient, per_page: int = 10) -> list[dict]:
    data = http.get_json(f"{BASE}/authors", {"search": name, "per-page": per_page, **_auth()})
    out = []
    for a in data.get("results", []):
        insts = a.get("last_known_institutions") or ([a["last_known_institution"]] if a.get("last_known_institution") else [])
        out.append(
            {
                "id": short_id(a.get("id", "")),
                "name": a.get("display_name", ""),
                "institutions": [i.get("display_name", "") for i in insts if i],
                "works_count": a.get("works_count", 0),
                "topics": [t.get("display_name", "") for t in (a.get("topics") or [])[:3]],
            }
        )
    return out


def iter_works(author_id: str, http: CachedClient) -> Iterator[dict]:
    cursor = "*"
    while cursor:
        data = http.get_json(
            f"{BASE}/works",
            {
                "filter": f"author.id:{author_id}",
                "per-page": 100,
                "cursor": cursor,
                "select": "id,publication_year,authorships",
                **_auth(),
            },
        )
        yield from data.get("results", [])
        cursor = (data.get("meta") or {}).get("next_cursor")
        if not data.get("results"):
            break


def works_to_records(works: Iterable[dict], max_authors: int = 25) -> tuple[list[Mention], list[Item], dict[str, int]]:
    mentions: dict[str, Mention] = {}
    items: dict[str, Item] = {}
    stats = {"works": 0, "skipped (too many authors)": 0, "skipped (no authors)": 0}
    for w in works:
        stats["works"] += 1
        auths = w.get("authorships") or []
        if not auths:
            stats["skipped (no authors)"] += 1
            continue
        if len(auths) > max_authors:
            stats["skipped (too many authors)"] += 1
            continue
        keys = []
        year = w.get("publication_year")
        for a in auths:
            author = a.get("author") or {}
            aid = short_id(author.get("id", ""))
            if not aid:
                continue
            key = f"openalex:{aid}"
            orgs = tuple(i.get("display_name", "") for i in (a.get("institutions") or []) if i.get("display_name"))
            prev = mentions.get(key)
            mentions[key] = Mention(
                key,
                "openalex",
                author.get("display_name") or a.get("raw_author_name", ""),
                aid,
                tuple(dict.fromkeys((prev.orgs if prev else ()) + orgs)),
                max([y for y in (year, prev.year if prev else None) if y], default=None),
            )
            keys.append(key)
        wid = short_id(w.get("id", ""))
        items[wid] = Item("openalex", wid, "coauthor", year, len(auths), tuple(dict.fromkeys(keys)))
    return list(mentions.values()), list(items.values()), stats
