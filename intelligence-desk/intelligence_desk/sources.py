"""One small function per outside source. Only the two marked below need a key or contact."""
from __future__ import annotations

import csv
import io
import os
import re
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import requests
from defusedxml import ElementTree

from .core import Http, Record, utcnow

UTC = timezone.utc


def _num(text) -> float | None:
    try:
        return float(str(text).replace(",", ""))
    except ValueError:
        return None


def _iso(text: str | None) -> datetime | None:
    if not text:
        return None
    d = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def yahoo_bars(http: Http, symbol: str, interval="1d", range_="1mo", region="GLOBAL"):
    """Price bars from Yahoo Finance's chart endpoint (unofficial, no key)."""
    r = http.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}",
                 params={"interval": interval, "range": range_})
    result = r.json()["chart"]["result"][0]
    quote = result["indicators"]["quote"][0]
    seconds = {"1h": 3600, "1d": 86400}[interval]
    now = utcnow().timestamp()
    session = result["meta"].get("currentTradingPeriod", {}).get("regular", {})
    for i, ts in enumerate(result.get("timestamp", [])):
        bar = {k: quote[k][i] for k in ("open", "high", "low", "close", "volume")}
        # A daily bar is final at the session's close, an hourly one after its hour.
        in_session = interval == "1d" and ts >= session.get("start", float("inf"))
        ends = session["end"] if in_session else ts + seconds
        if bar["close"] is None or ends > now or ts % 60:   # odd seconds: a last quote, not a bar
            continue   # skip gaps, and the bar that is still forming
        at = datetime.fromtimestamp(ts, UTC)
        yield Record("yahoo", symbol, f"{interval}:{at.isoformat()}", {"interval": interval, **bar},
                     region=region, observed_at=at, value=bar["close"],
                     unit=result["meta"].get("currency"), title=result["meta"].get("shortName"))


def fred(http: Http, series: str, unit: str, region="US", days=400):
    """A FRED series, from the public CSV behind each FRED graph."""
    start = (utcnow() - timedelta(days=days)).date().isoformat()
    r = http.get("https://fred.stlouisfed.org/graph/fredgraph.csv", params={"id": series, "cosd": start},
                 headers={"User-Agent": requests.utils.default_user_agent()})   # FRED stalls on ours
    rows = list(csv.reader(io.StringIO(r.text)))
    if not rows or len(rows[0]) != 2 or rows[0][1] != series:
        raise ValueError(f"unexpected FRED reply for {series}")
    for date, raw in rows[1:]:
        if (v := _num(raw)) is not None:   # FRED marks holidays with "." or a blank
            yield Record("fred", series, date, {"date": date, "value": raw}, region=region,
                         observed_at=_iso(date), value=v, unit=unit,
                         url=f"https://fred.stlouisfed.org/series/{series}")


def bank_of_england(http: Http, codes: dict[str, str], days=400):
    """Bank of England statistical database, CSV export."""
    start = (utcnow() - timedelta(days=days)).strftime("%d/%b/%Y")
    r = http.get("https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp",
                 params={"csv.x": "yes", "Datefrom": start, "Dateto": "now",
                         "SeriesCodes": ",".join(codes), "CSVF": "TN", "UsingCodes": "Y"})
    rows = list(csv.DictReader(io.StringIO(r.text.strip())))
    if not rows or "DATE" not in rows[0]:
        raise ValueError("unexpected Bank of England reply")
    for row in rows:
        at = datetime.strptime(row["DATE"], "%d %b %Y").replace(tzinfo=UTC)
        for code, title in codes.items():
            if (v := _num(row.get(code))) is not None:
                yield Record("bank_of_england", code, at.date().isoformat(),
                             {"date": row["DATE"], "value": row[code]}, region="UK",
                             observed_at=at, value=v, unit="percent", title=title)


def bls(http: Http, series: dict[str, tuple[str, str]]):
    """US Bureau of Labor Statistics. Works without a key; BLS_API_KEY raises the daily limit."""
    year = utcnow().year
    body = {"seriesid": list(series), "startyear": str(year - 1), "endyear": str(year)}
    version = "v1"
    if key := os.environ.get("BLS_API_KEY"):
        body["registrationkey"], version = key, "v2"
    data = http.post(f"https://api.bls.gov/publicAPI/{version}/timeseries/data/", json=body).json()
    if data.get("status") != "REQUEST_SUCCEEDED":
        raise ValueError(f"BLS: {data.get('status')} {data.get('message')}")
    for s in data["Results"]["series"]:
        title, unit = series[s["seriesID"]]
        for d in s["data"]:
            if not re.fullmatch(r"M(0[1-9]|1[0-2])", d["period"]):
                continue   # M13 is an annual average
            at = datetime(int(d["year"]), int(d["period"][1:]), 1, tzinfo=UTC)
            yield Record("bls", s["seriesID"], at.date().isoformat(), d, region="US",
                         observed_at=at, value=_num(d["value"]), unit=unit, title=title)


ONS = "https://api.beta.ons.gov.uk/v1"
MONTHS = {m: i for i, m in enumerate(
    "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), 1)}


def ons(http: Http, cdids: dict[str, str], keep=24):
    """UK Office for National Statistics: look the series up by code, then read its months."""
    items = http.get(f"{ONS}/search", params={
        "content_type": "timeseries", "cdids": ",".join(cdids), "limit": 100}).json()["items"]
    uris: dict[str, str] = {}
    for it in items:
        uris.setdefault(it["cdid"].upper(), it["uri"])
    if missing := set(cdids) - set(uris):
        raise ValueError(f"ONS did not find {sorted(missing)}")
    for cdid, title in cdids.items():
        data = http.get(f"{ONS}/data", params={"uri": uris[cdid]}).json()
        for m in data["months"][-keep:]:
            year, mon = m["date"].split()
            at = datetime(int(year), MONTHS[mon[:3].upper()], 1, tzinfo=UTC)
            yield Record("ons", cdid, at.date().isoformat(), m, region="UK", observed_at=at,
                         value=_num(m["value"]), unit=data["description"].get("unit"), title=title,
                         url="https://www.ons.gov.uk" + uris[cdid])


def rss(http: Http, url: str, feed: str, region: str):
    """Any RSS 2.0 feed. Titles and summaries are untrusted text: data, never instructions."""
    root = ElementTree.fromstring(http.get(url).content)
    for item in root.iter("item"):
        f = {c.tag.split("}")[-1]: (c.text or "").strip() for c in item}
        link = f.get("link") or f.get("guid", "")
        when = f.get("pubDate") or f.get("date")
        try:
            at = parsedate_to_datetime(when) if when else None
            if at and not at.tzinfo:
                at = at.replace(tzinfo=UTC)
        except ValueError:
            at = _iso(when)
        yield Record("rss", feed, link or f.get("title", ""), f, region=region,
                     observed_at=at, title=f.get("title"), url=link)


GDELT = "https://api.gdeltproject.org/api/v2/doc/doc"


def gdelt_articles(http: Http, query: str, label: str, timespan="1d", limit=100):
    r = http.get(GDELT, params={"query": query, "mode": "ArtList", "format": "json",
                                "maxrecords": limit, "timespan": timespan, "sort": "DateDesc"})
    for a in r.json().get("articles", []):
        at = datetime.strptime(a["seendate"], "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        yield Record("gdelt", f"articles:{label}", a["url"], a, region="GLOBAL",
                     observed_at=at, title=a.get("title"), url=a["url"])


def gdelt_tone(http: Http, query: str, label: str, timespan="7d"):
    """Average tone of world news coverage: below 0 is negative, above 0 is positive."""
    r = http.get(GDELT, params={"query": query, "mode": "TimelineTone", "format": "json",
                                "timespan": timespan})
    for line in r.json().get("timeline", []):
        for p in line["data"][:-1]:   # the last bucket is still filling
            at = datetime.strptime(p["date"], "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
            yield Record("gdelt", f"tone:{label}", at.isoformat(), p, region="GLOBAL",
                         observed_at=at, value=_num(p["value"]), unit="tone")


def cftc_positions(http: Http, contracts: dict[str, str], weeks=12):
    """Commitments of Traders (legacy, futures only): who is long and short, weekly."""
    codes = ",".join(f"'{c}'" for c in contracts)
    rows = http.get("https://publicreporting.cftc.gov/resource/6dca-aqww.json", params={
        "$where": f"cftc_contract_market_code in({codes})",
        "$order": "report_date_as_yyyy_mm_dd DESC", "$limit": weeks * len(contracts)}).json()
    for d in rows:
        code, at = d["cftc_contract_market_code"], _iso(d["report_date_as_yyyy_mm_dd"])
        net = float(d["noncomm_positions_long_all"]) - float(d["noncomm_positions_short_all"])
        yield Record("cftc", code, at.date().isoformat(), d, region="GLOBAL", observed_at=at,
                     value=net, unit="net speculative contracts", title=contracts[code])


def us_debt(http: Http, days=60):
    rows = http.get("https://api.fiscaldata.treasury.gov/services/api/fiscal_service"
                    "/v2/accounting/od/debt_to_penny",
                    params={"sort": "-record_date", "page[size]": days}).json()["data"]
    for d in rows:
        yield Record("us_treasury", "debt_to_penny", d["record_date"], d, region="US",
                     observed_at=_iso(d["record_date"]), value=_num(d["tot_pub_debt_out_amt"]),
                     unit="USD", title="Total public debt outstanding")


def gov_uk(http: Http, organisation: str, count=50):
    rows = http.get("https://www.gov.uk/api/search.json", params={
        "filter_organisations": organisation, "order": "-public_timestamp", "count": count,
        "fields": "title,description,link,public_timestamp,format"}).json()["results"]
    for d in rows:
        link = d["link"] if d["link"].startswith("http") else "https://www.gov.uk" + d["link"]
        keep = {k: d.get(k) for k in ("title", "description", "link", "public_timestamp", "format")}
        yield Record("gov_uk", organisation, link, keep, region="UK",
                     observed_at=_iso(d.get("public_timestamp")), title=d["title"], url=link)


def federal_register(http: Http, count=40):
    """US executive orders, proclamations and other presidential documents."""
    rows = http.get("https://www.federalregister.gov/api/v1/documents.json", params={
        "conditions[type][]": "PRESDOCU", "order": "newest", "per_page": count}).json()["results"]
    for d in rows:
        yield Record("federal_register", "presidential_documents", d["document_number"], d,
                     region="US", observed_at=_iso(d["publication_date"]), title=d["title"],
                     url=d["html_url"])


def eia_crude_stocks(http: Http, weeks=52):
    """US commercial crude stocks, weekly. Needs a free key: https://www.eia.gov/opendata/"""
    key = os.environ.get("EIA_API_KEY")
    if not key:
        raise ValueError("EIA_API_KEY is not set (free key from eia.gov/opendata)")
    rows = http.get("https://api.eia.gov/v2/petroleum/stoc/wstk/data/", params={
        "api_key": key, "frequency": "weekly", "data[0]": "value", "facets[series][]": "WCESTUS1",
        "sort[0][column]": "period", "sort[0][direction]": "desc", "length": weeks}).json()["response"]["data"]
    for d in rows:
        yield Record("eia", "WCESTUS1", d["period"], d, region="US", observed_at=_iso(d["period"]),
                     value=_num(d["value"]), unit="thousand barrels", title="US commercial crude stocks")


def bls_schedule(http: Http):
    """Dates of US payrolls, CPI and other BLS releases."""
    contact = os.environ.get("BLS_CONTACT_EMAIL")
    if not contact:
        raise ValueError("BLS_CONTACT_EMAIL is not set (bls.gov turns away automated callers with no contact)")
    yield from ics(http, "https://www.bls.gov/schedule/news_release/bls.ics", "bls", "US",
                   headers={"User-Agent": f"intelligence-desk/1.0 ({contact})"})


def ics(http: Http, url: str, feed: str, region: str, ahead=60, headers=None):
    """Future events from an iCalendar file."""
    text = re.sub(r"\r?\n[ \t]", "", http.get(url, headers=headers).text)
    now = utcnow()
    for block in re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", text, re.S):
        f = {}
        for line in block.strip().splitlines():
            k, _, v = line.partition(":")
            f[k] = v.strip()
        start_key = next(k for k in f if k.startswith("DTSTART"))
        at = _ics_time(start_key, f[start_key])
        if now - timedelta(days=1) <= at <= now + timedelta(days=ahead):
            title = f.get("SUMMARY", "").replace("\\,", ",")
            yield Record(feed, "release_schedule", f"{title}|{at.isoformat()}",
                         {k: v for k, v in f.items() if not k.startswith("DTSTAMP")},
                         region=region, observed_at=at, title=title)


def _ics_time(key: str, v: str) -> datetime:
    from zoneinfo import ZoneInfo
    if v.endswith("Z"):
        return datetime.strptime(v, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
    zone = re.search(r"TZID=([^;:]+)", key)
    name = zone.group(1) if zone else "America/New_York"
    tz = ZoneInfo({"US-Eastern": "America/New_York", "US/Eastern": "America/New_York"}.get(name, name))
    return datetime.strptime(v, "%Y%m%dT%H%M%S" if "T" in v else "%Y%m%d").replace(tzinfo=tz).astimezone(UTC)


def ons_releases(http: Http, ahead=60):
    now = utcnow()
    rows = http.get(f"{ONS}/search/releases", params={
        "fromDate": now.date().isoformat(), "toDate": (now + timedelta(days=ahead)).date().isoformat(),
        "release-type": "type-upcoming", "sort": "release_date_asc", "limit": 100}).json()["releases"]
    for d in rows:
        desc = d["description"]
        at = _iso(desc["release_date"])
        yield Record("ons", "release_schedule", d["uri"],
                     {"uri": d["uri"], **{k: desc.get(k) for k in ("title", "release_date", "finalised", "cancelled")}},
                     region="UK", observed_at=at, title=desc["title"],
                     url="https://www.ons.gov.uk" + d["uri"])


def fomc_meetings(http: Http):
    """FOMC decision days, read from the Federal Reserve's own calendar page."""
    from zoneinfo import ZoneInfo
    page = http.get("https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm").text
    now = utcnow()
    parts = re.split(r"(\d{4}) FOMC Meetings", page)
    for year, body in zip(parts[1::2], parts[2::2]):
        for month, days in re.findall(
                r'fomc-meeting__month[^>]*>\s*(?:<strong>)?([A-Za-z/]+).*?fomc-meeting__date[^>]*>\s*([^<]+)<', body, re.S):
            last_day = re.findall(r"\d+", days)
            if not last_day or "notation" in days or "unscheduled" in days:
                continue
            mon = MONTHS[month.split("/")[-1][:3].upper()]
            at = datetime(int(year), mon, int(last_day[-1]), 14, 0,
                          tzinfo=ZoneInfo("America/New_York")).astimezone(UTC)
            if at >= now - timedelta(days=1):
                yield Record("federal_reserve", "fomc_schedule", at.date().isoformat(),
                             {"year": year, "month": month, "days": days.strip()}, region="US",
                             observed_at=at, title="FOMC rate decision",
                             url="https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm")


def mpc_meetings(http: Http):
    """Bank of England rate decision days (published at 12:00 London time)."""
    from zoneinfo import ZoneInfo
    url = "https://www.bankofengland.co.uk/monetary-policy/upcoming-mpc-dates"
    text = re.sub(r"<[^>]+>|&nbsp;|\s", " ", http.get(url).text)
    now, year = utcnow(), None
    for m in re.finditer(r"(20\d\d) (?:confirmed|provisional) dates|(?:Thursday|Wednesday|Tuesday)\s+(\d{1,2})\s+([A-Z][a-z]+)", text):
        if m.group(1):
            year = int(m.group(1))
        elif year and m.group(3)[:3].upper() in MONTHS:
            at = datetime(year, MONTHS[m.group(3)[:3].upper()], int(m.group(2)), 12, 0,
                          tzinfo=ZoneInfo("Europe/London")).astimezone(UTC)
            if at >= now - timedelta(days=1):
                yield Record("bank_of_england", "mpc_schedule", at.date().isoformat(),
                             {"year": year, "text": m.group(0)}, region="UK", observed_at=at,
                             title="Bank of England rate decision", url=url)
