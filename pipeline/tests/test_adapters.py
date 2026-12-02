"""Adapter tests against real (anonymised) responses saved in fixtures/. No network."""
import json
from pathlib import Path

from pipeline.adapters.custom.avature import AvatureAdapter
from pipeline.adapters.custom.jibe import JibeAdapter
from pipeline.adapters.greenhouse import GreenhouseAdapter
from pipeline.adapters.smartrecruiters import SmartRecruitersAdapter
from pipeline.adapters.workday import WorkdayAdapter, vn_facets
from pipeline.adapters import ybox

F = Path(__file__).parent / "fixtures"


def fx(name):
    p = F / name
    return json.loads(p.read_text(encoding="utf-8")) if p.suffix == ".json" else p.read_text(encoding="utf-8")


class Resp:
    def __init__(self, body, status=200):
        self.status_code, self._b = status, body
        self.text = body if isinstance(body, str) else json.dumps(body)
        self.ok = status < 400

    def json(self):
        return self._b if not isinstance(self._b, str) else json.loads(self._b)


class FakeHttp:
    """Routes (method, url-substring) -> fixture."""
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def _find(self, method, url, kw):
        self.calls.append((method, url, kw))
        for (m, frag), body in self.routes:
            if m == method and frag(url, kw) if callable(frag) else (m == method and frag in url):
                return Resp(body() if callable(body) else body)
        return Resp({}, 404)

    def get(self, url, **kw): return self._find("GET", url, kw)
    def post(self, url, **kw): return self._find("POST", url, kw)
    def get_json(self, url, **kw): return self.get(url, **kw).json()
    def post_json(self, url, **kw): return self.post(url, **kw).json()


def test_workday_facets_and_fetch():
    first, lst, det = fx("workday_first.json"), fx("workday_list.json"), fx("workday_detail.json")
    fac = vn_facets(first["facets"])
    assert fac and all(fac.values())
    http = FakeHttp([
        (("POST", lambda u, kw: u.endswith("/jobs") and not kw["json"]["appliedFacets"]), first),
        (("POST", lambda u, kw: u.endswith("/jobs") and kw["json"]["appliedFacets"]), lst),
        (("GET", lambda u, kw: "/job/" in u), det),
    ])
    co = {"id": "nike", "workday": {"tenant": "nike", "wd": "wd1", "site": "nke"}}
    jobs = WorkdayAdapter(http).fetch(co)
    assert len(jobs) == 2
    j = jobs[0]
    assert j["source"] == "workday" and j["title"] and j["url"].startswith("https://nike.wd1.myworkdayjobs.com/nke/")
    assert j["country_code"] == "VN" and j["description"]
    assert all(c[0] == "POST" for c in http.calls if c[1].endswith("/jobs"))  # list must be POST


def test_workday_reuses_known_jobs_without_detail_call():
    first, lst = fx("workday_first.json"), fx("workday_list.json")
    http = FakeHttp([
        (("POST", lambda u, kw: u.endswith("/jobs") and not kw["json"]["appliedFacets"]), first),
        (("POST", lambda u, kw: u.endswith("/jobs") and kw["json"]["appliedFacets"]), lst),
    ])
    ids = {p["bulletFields"][0] for p in lst["jobPostings"]}
    prev = {i: {"id": "x" * 12, "first_seen_at": "2026-11-01T00:00:00Z"} for i in ids}
    jobs = WorkdayAdapter(http).fetch({"id": "nike", "workday": {"tenant": "nike", "wd": "wd1", "site": "nke"}},
                                      known_ids=set(ids), reuse=prev.get)
    assert len(jobs) == 2 and not [c for c in http.calls if c[0] == "GET"]


def test_smartrecruiters():
    lst, det = fx("sr_list.json"), fx("sr_detail.json")
    http = FakeHttp([(("GET", lambda u, kw: u.endswith("/postings")), lst), (("GET", lambda u, kw: "/postings/" in u), det)])
    jobs = SmartRecruitersAdapter(http).fetch({"id": "endava", "ats_id": "Endava"})
    assert len(jobs) == len(lst["content"]) >= 1
    assert jobs[0]["country_code"] == "VN" and jobs[0]["url"].startswith("https://jobs.smartrecruiters.com/")
    assert jobs[0]["description"]


def test_greenhouse_filters_vietnam():
    http = FakeHttp([(("GET", lambda u, kw: "boards-api.greenhouse.io" in u), fx("greenhouse.json"))])
    jobs = GreenhouseAdapter(http).fetch({"id": "flexport", "ats_id": "flexport"})
    assert len(jobs) == 2 and all(j["country_code"] == "VN" for j in jobs)


def test_jibe_keeps_only_vn():
    http = FakeHttp([(("GET", lambda u, kw: "/api/jobs" in u), fx("jibe_jobs.json"))])
    jobs = JibeAdapter(http).fetch({"id": "schneider_electric", "career_url": "https://careers.se.com"})
    raw = fx("jibe_jobs.json")["jobs"]
    assert len(jobs) == sum(1 for x in raw if x["data"]["country_code"] == "VN")
    assert all(j["url"].startswith("https://careers.se.com/jobs/") for j in jobs)
    assert jobs[0]["posted_at"].endswith("T00:00:00Z")


def test_avature_list_and_detail():
    from pipeline.adapters.custom.avature import parse_detail, parse_list
    items = parse_list(fx("avature_list.html"))
    assert len(items) >= 5 and all(i["id"].isdigit() for i in items)
    d = parse_detail(fx("avature_detail.html"))
    assert d["fields"]["Job ID"] and "Vietnam" in d["fields"]["Location(s)"]

    http = FakeHttp([(("GET", lambda u, kw: "SearchJobs" in u and kw["params"]["folderOffset"] == 0), fx("avature_list.html")),
                     (("GET", lambda u, kw: "JobDetail" in u), fx("avature_detail.html"))])
    jobs = AvatureAdapter(http).fetch({"id": "siemens", "career_url": "https://jobs.siemens.com/en_US/externaljobs"})
    assert jobs and all(j["country_code"] == "VN" for j in jobs)


def test_ybox_listing_and_detail_parse():
    items = ybox.parse_list(fx("ybox_list.html"))
    assert len(items) >= 30
    ld = ybox.parse_detail(fx("ybox_detail.html"))
    assert ld.get("@type") == "JobPosting" and ld.get("validThrough")
    p = ybox.parse_title(items[0]["title"])
    assert p["employer"] and p["role"]


def test_successfactors_table_and_tile_layouts():
    from pipeline.adapters.custom.successfactors import parse_detail, parse_list
    table = ('<span class="paginationLabel">Showing 1 to 1 of 1 Jobs</span><table><tr class="data-row">'
             '<td><a class="jobTitle-link" href="/job/Ha-Noi-Auditor/111/">Auditor</a></td>'
             '<td><span class="jobLocation">Ha Noi, VN</span></td></tr></table>')
    rows, total = parse_list(table, "https://careers.example.com")
    assert total == 1 and rows[0]["id"] == "111" and rows[0]["title"] == "Auditor" and "VN" in rows[0]["location"]
    tile = ('<ul><li class="job-tile" data-url="/job/Bien-Hoa-Engineer-810000/222/"><div class="tiletitle">'
            '<span class="sr-only">Title</span><a href="/job/Bien-Hoa-Engineer-810000/222/">Engineer</a></div></li></ul>')
    rows, _ = parse_list(tile, "https://jobs.example.com")
    assert rows[0]["id"] == "222" and rows[0]["title"] == "Engineer" and rows[0]["url"].startswith("https://jobs.example.com/job/")
    d = parse_detail('<meta itemprop="datePosted" content="Fri Oct 30 02:00:00 UTC 2026"><span class="jobGeoLocation">Bien Hoa, VN, 810000</span>'
                     '<span itemprop="description"><p>Quality role</p></span>')
    assert d["location"].startswith("Bien Hoa") and "Quality" in d["description"] and d["posted"]


def test_radancy_jsonld_and_vn_slug():
    from pipeline.adapters.custom.radancy import VN_SLUG, _loc, job_ld
    html = ('<script type="application/ld+json">{"@type":"JobPosting","title":"Medical Rep","datePosted":"2026-11-03",'
            '"jobLocation":[{"address":{"addressLocality":"Hanoi","addressCountry":"VN"}}],"description":"<p>Visit doctors</p>"}</script>')
    ld = job_ld(html)
    assert ld["title"] == "Medical Rep" and _loc(ld) == ("Hanoi, VN", "VN")
    assert VN_SLUG.search("https://jobs.example.com/job/ho-chi-minh-city/x/1113/1")
    assert not VN_SLUG.search("https://jobs.example.com/job/tianjin/x/1113/2")


def test_oracle_uses_vietnam_location_facet():
    from pipeline.adapters.custom.oracle import OracleAdapter
    first = {"items": [{"locationsFacet": [{"Id": 42, "Name": "Viet Nam"}], "requisitionList": []}]}
    lst = {"items": [{"TotalJobsCount": 2, "requisitionList": [
        {"Id": 1, "Title": "Quality Manager", "PrimaryLocation": "Viet Nam", "PrimaryLocationCountry": "VN", "PostedDate": "2026-08-20"},
        {"Id": 2, "Title": "Engineer", "PrimaryLocation": "Kuala Lumpur", "PrimaryLocationCountry": "MY"}]}]}
    det = {"items": [{"ExternalDescriptionStr": "<p>Own quality</p>"}]}
    http = FakeHttp([(("GET", lambda u, kw: "Requisitions" in u and "keyword" in kw["params"]["finder"]), first),
                     (("GET", lambda u, kw: "Requisitions" in u and "selectedLocationsFacet=42" in kw["params"]["finder"]), lst),
                     (("GET", lambda u, kw: "RequisitionDetails" in u), det)])
    jobs = OracleAdapter(http).fetch({"id": "nokia", "oracle": {"host": "x.oraclecloud.com", "site": "CX_1"}})
    assert [j["source_job_id"] for j in jobs] == ["1"] and "Own quality" in jobs[0]["description"]
    assert jobs[0]["url"] == "https://x.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/job/1"


def test_phenom_helpers():
    from pipeline.adapters.custom import phenom as P
    assert P.site_parts("https://careers.dhl.com/global/en") == ("https://careers.dhl.com/global/en", "en_global", "global")
    assert P.site_parts("https://careers.corning.com/us/en/")[1] == "en_us"
    html = '<script>phApp.ddo = {"jobDetail":{"data":{"job":{"description":"<p>Hi</p>"}}}}; phApp.x = 1;</script>'
    assert P.ddo(html)["jobDetail"]["data"]["job"]["description"] == "<p>Hi</p>"
    assert P._is_vn({"country": "Vietnam"})
    assert P._is_vn({"multi_location": [{"cityState": "Hà Nội"}]})
    assert not P._is_vn({"country": "Malaysia", "cityStateCountry": "Kuala Lumpur, Malaysia"})


def test_eightfold_vn_locations():
    from pipeline.adapters.custom.eightfold import _vn_locs, _ts
    assert _vn_locs({"locations": ["Vietnam, Haiphong City", "Singapore, Singapore"]}) == ["Vietnam, Haiphong City"]
    assert _vn_locs({"locations": ["Multiple"], "standardizedLocations": ["VN"]}) == ["VN"]
    assert _vn_locs({"locations": ["Singapore"], "standardizedLocations": ["SG"]}) == []
    assert _ts(0) == "1970-01-01T00:00:00Z"


def test_beesite_keeps_only_vietnam_postings():
    from pipeline.adapters.custom.beesite import to_raw
    vn = {"PositionID": "mer1", "PositionTitle": "Intern, Purchasing", "PositionURI": "https://x/1",
          "PositionLocation": [{"CountryCode": "VN", "CityName": "Ho Chi Minh Stadt", "DisplayName": "Mercedes-Benz Vietnam Ltd."}],
          "PublicationChannel": [{"StartDate": "2026-11-30"}], "PublicationEndDate": "2026-12-30",
          "PositionFormattedDescription": [{"Tasks": "<p>Do things</p>", "Qualifications": "<p>Student</p>"}]}
    r = to_raw(vn)
    assert r["source_job_id"] == "mer1" and r["country_code"] == "VN"
    assert r["posted_at"] == "2026-11-30T00:00:00Z" and r["deadline"] == "2026-12-30"
    assert "Do things" in r["description"] and "Student" in r["description"]
    assert to_raw(dict(vn, PositionLocation=[{"CountryCode": "DE"}])) is None


def test_smartrecruiters_keeps_active_posting_missing_from_list():
    from pipeline.adapters.smartrecruiters import SmartRecruitersAdapter

    class FakeHttp:
        def get_json(self, url, params=None):
            if params is not None:
                return {"content": [], "totalFound": 0}
            if url.endswith("/live"):
                return {"active": True, "location": {"country": "vn"}}
            raise RuntimeError("404")

    prev = {"live": {"source_job_id": "live", "title": "A"}, "gone": {"source_job_id": "gone", "title": "B"}}
    out = SmartRecruitersAdapter(FakeHttp()).fetch({"ats_id": "X"}, known_ids=set(prev), reuse=prev.get)
    assert [o["source_job_id"] for o in out] == ["live"]


def test_smartrecruiters_revives_recently_closed_active_posting():
    from pipeline.adapters.smartrecruiters import SmartRecruitersAdapter

    class FakeHttp:
        def get_json(self, url, params=None):
            if params is not None:
                return {"content": [], "totalFound": 0}
            return {"id": "old1", "name": "Intern", "active": True, "location": {"country": "vn", "city": "Hanoi"},
                    "jobAd": {"sections": {"jobDescription": {"title": "Job", "text": "<p>Do</p>"}}}}

    out = SmartRecruitersAdapter(FakeHttp()).fetch({"ats_id": "X", "_recheck_ids": ["old1"]})
    assert out[0]["source_job_id"] == "old1" and out[0]["title"] == "Intern" and "Do" in out[0]["description"]
