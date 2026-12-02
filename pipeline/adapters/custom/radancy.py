"""Radancy / TalentBrew career sites (jobs.<company>.com).

Radancy sites usually disallow /search-jobs/ in robots.txt, so this adapter reads the public
sitemap (allowed), keeps /job/<vietnam-city>/... URLs and reads each posting's JSON-LD.
Also works for other sitemap + JSON-LD career sites: set `sitemap` (start URL) and `url_filter`
(regex a Vietnam posting URL matches), e.g. Accor."""
from __future__ import annotations

import json
import re

from bs4 import BeautifulSoup

from ...text import html_to_text, looks_vn
from ..base import Adapter, register

VN_SLUG = re.compile(r"/job/(?:ho-chi-minh|hcm|hanoi|ha-noi|viet-?nam|da-nang|danang|hai-phong|haiphong|binh-duong|dong-nai|"
                     r"bac-ninh|bien-hoa|thu-duc|can-tho|long-an|vung-tau|ba-ria|hai-duong|hung-yen|vinh-phuc|thai-nguyen)[^/]*/")


def job_ld(html: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    for s in soup.select('script[type="application/ld+json"]'):
        try:
            d = json.loads(s.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        for it in (d if isinstance(d, list) else [d]):
            if isinstance(it, dict) and it.get("@type") == "JobPosting":
                return it
    return {}


def _loc(ld: dict) -> tuple[str, str | None]:
    locs = ld.get("jobLocation") or []
    locs = locs if isinstance(locs, list) else [locs]
    parts, cc = [], None
    for l in locs:
        a = (l or {}).get("address") or {}
        parts.append(", ".join(x.strip() for x in [a.get("addressLocality"), a.get("addressRegion"), a.get("addressCountry")] if isinstance(x, str) and x.strip()))
        if str(a.get("addressCountry") or "").upper() in ("VN", "VIETNAM", "VIET NAM"):
            cc = "VN"
    return " | ".join(p for p in parts if p), cc


def _deadline(v) -> str | None:
    d = str(v or "")[:10]
    # some sites set validThrough 100 years ahead as "no deadline"
    return d if re.match(r"20[2-3]\d-\d\d-\d\d$", d) else None


@register("radancy")
class RadancyAdapter(Adapter):
    source = "custom"

    def _sitemap_urls(self, start: str) -> list[str]:
        urls, queue, seen = [], [start], set()
        while queue and len(seen) < 20:
            sm = queue.pop(0)
            if sm in seen:
                continue
            seen.add(sm)
            r = self.http.get(sm)
            if r.status_code != 200:
                continue
            for loc in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", r.text):
                if loc.endswith(".xml"):
                    queue.append(loc)
                elif "/job/" in loc:
                    urls.append(loc)
        return urls

    def fetch(self, company, known_ids=None, reuse=None):
        base = company["career_url"].rstrip("/")
        pat = re.compile(company["url_filter"]) if company.get("url_filter") else VN_SLUG
        cands = [u for u in self._sitemap_urls(company.get("sitemap") or base + "/sitemap.xml") if pat.search(u.lower())]
        out = []
        for u in cands:
            jid = u.rstrip("/").rsplit("/", 1)[-1]
            if known_ids and jid in known_ids and reuse:
                prev = reuse(jid)
                if prev:
                    out.append(dict(prev, is_open=True))
                    continue
            r = self.http.get(u)
            if r.status_code != 200:
                continue
            if (r.encoding or "").lower() in ("", "iso-8859-1"):
                r.encoding = "utf-8"   # no charset header -> requests guesses latin-1 and garbles "Vũng Tàu"
            ld = job_ld(r.text)
            loc, cc = _loc(ld)
            if not (cc == "VN" or looks_vn(loc, u.replace("-", " "))):
                continue
            emp = ld.get("employmentType")
            out.append({
                "source": "custom",
                "source_job_id": jid,
                "title": ld.get("title") or BeautifulSoup(r.text, "lxml").title.get_text(strip=True),
                "url": u,
                "location_raw": loc if looks_vn(loc) else (loc or u) + " Vietnam",
                "address_raw": loc or None,
                "country_code": "VN",
                "description": html_to_text(ld.get("description")),
                "posted_at": (str(ld["datePosted"])[:10] + "T00:00:00Z") if ld.get("datePosted") else None,
                "deadline": _deadline(ld.get("validThrough")),
                "employment_type_raw": " ".join(emp) if isinstance(emp, list) else emp,
                "is_open": True,
            })
        return out
