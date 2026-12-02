"""Milch & Zucker BeeSite career sites (e.g. jobs.mercedes-benz.com).

The site's front-end calls a public search API (<api>/search/?data={...}); robots.txt on both the
career site and the API host allows it. One search item already carries the full description, so
no detail requests are needed. The API ignores country criteria, so all postings are paged
through (100 per request) and filtered to Vietnam locally."""
from __future__ import annotations

import json

from ...text import html_to_text
from ..base import Adapter, register

PAGE = 100   # larger pages (with descriptions) return HTTP 500
MAX_ITEMS = 10000


def _names(items) -> str | None:
    return " ".join(x.get("Name") for x in items or [] if x.get("Name")) or None


def _vn_locs(m: dict) -> list[dict]:
    return [l for l in m.get("PositionLocation") or [] if str(l.get("CountryCode") or "").upper() == "VN"]


def to_raw(m: dict) -> dict | None:
    locs = _vn_locs(m)
    if not locs:
        return None
    desc = "\n\n".join(html_to_text(v) for d in m.get("PositionFormattedDescription") or []
                       for v in d.values() if isinstance(v, str) and v.strip())
    loc_txt = " | ".join(", ".join(x for x in [l.get("DisplayName"), l.get("CityName")] if x) for l in locs)
    start = next((c.get("StartDate") for c in m.get("PublicationChannel") or [] if c.get("StartDate")), None)
    return {
        "source": "custom",
        "source_job_id": str(m.get("PositionID") or m.get("ID")),
        "title": m.get("PositionTitle"),
        "url": m.get("PositionURI"),
        "location_raw": f"{loc_txt}, Vietnam",
        "city_raw": locs[0].get("CityName"),
        "address_raw": locs[0].get("StreetName"),
        "country_code": "VN",
        "description": desc,
        "posted_at": f"{start[:10]}T00:00:00Z" if start else None,
        "deadline": (m.get("PublicationEndDate") or "")[:10] or None,
        "employment_type_raw": " ".join(x for x in [_names(m.get("PositionSchedule")), _names(m.get("PositionOfferingType"))] if x) or None,
        "level_raw": None,   # TargetGroup is unreliable (interns tagged "Graduates", managers "Pupils Professionals"); titles decide
        "function_raw": _names(m.get("JobCategory")),
        "is_open": True,
    }


@register("beesite")
class BeeSiteAdapter(Adapter):
    source = "custom"

    def fetch(self, company, known_ids=None, reuse=None):
        api = company["beesite"]["api"].rstrip("/")
        lang = company["beesite"].get("lang", "EN")
        out, seen, first = [], set(), 1
        while first <= MAX_ITEMS:
            data = {"LanguageCode": lang, "SearchParameters": {"FirstItem": first, "CountItem": PAGE}}
            r = self.http.get(f"{api}/search/", params={"data": json.dumps(data, separators=(",", ":"))})
            r.raise_for_status()
            res = r.json().get("SearchResult") or {}
            items = res.get("SearchResultItems") or []
            for it in items:
                raw = to_raw(it.get("MatchedObjectDescriptor") or {})
                # the same requisition is published once per channel; keep the first
                if raw and raw["source_job_id"] not in seen:
                    seen.add(raw["source_job_id"])
                    out.append(raw)
            first += PAGE
            if not items or first > int(res.get("SearchResultCountAll") or 0):
                break
        return out
