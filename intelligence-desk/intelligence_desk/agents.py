"""The 9 agents of the Intelligence Desk. To add data, add a line to the right agent."""
from __future__ import annotations

from datetime import timezone
from functools import partial

import pandas as pd

from . import regime, sources as s
from .core import Agent, Record

FX_NEWS = '("pound sterling" OR "Bank of England" OR "Federal Reserve" OR "GBP/USD") sourcelang:english'


class MarketSentiment(Agent):
    name = "market_sentiment"
    paused = frozenset({"gdelt_tone"})       # free, but refuses frequent callers

    def sources(self):
        prices = {"^VIX": "GLOBAL", "DX-Y.NYB": "US", "^GSPC": "US", "^FTSE": "UK", "GC=F": "GLOBAL"}
        return {
            **{f"yahoo:{k}": partial(s.yahoo_bars, self.http, k, "1h", region=v) for k, v in prices.items()},
            "cftc": partial(s.cftc_positions, self.http, {
                "096742": "British pound futures", "099741": "Euro FX futures"}),
            "gdelt_tone": partial(s.gdelt_tone, self.http, FX_NEWS, "gbpusd"),
        }


class News(Agent):
    name = "news"
    paused = frozenset({"gdelt_news"})       # free, but refuses frequent callers

    def sources(self):
        return {
            "gdelt_news": partial(s.gdelt_articles, self.http, FX_NEWS, "gbpusd"),
            "bbc_business": partial(s.rss, self.http, "https://feeds.bbci.co.uk/news/business/rss.xml",
                                    "bbc_business", "UK"),
        }


class GovernmentFiscal(Agent):
    name = "government_fiscal"

    def sources(self):
        return {
            "hm_treasury": partial(s.gov_uk, self.http, "hm-treasury"),
            "presidential_documents": partial(s.federal_register, self.http),
            "us_debt": partial(s.us_debt, self.http),
            "uk_borrowing": partial(s.ons, self.http, {"J5II": "UK public sector finances ex banks (negative = borrowing)"}),
        }


class OilEnergy(Agent):
    name = "oil_energy"
    paused = frozenset({"us_crude_stocks"})  # needs EIA_API_KEY

    def sources(self):
        prices = {"BZ=F": "Brent", "CL=F": "WTI", "NG=F": "US natural gas", "TTF=F": "Dutch TTF gas"}
        return {
            **{f"yahoo:{k}": partial(s.yahoo_bars, self.http, k, "1h") for k in prices},
            "brent_spot": partial(s.fred, self.http, "DCOILBRENTEU", "USD per barrel", "GLOBAL"),
            "us_crude_stocks": partial(s.eia_crude_stocks, self.http),
        }


class MonetaryPolicy(Agent):
    name = "monetary_policy"

    def sources(self):
        fred = {"DFEDTARU": "US", "DFEDTARL": "US", "DFF": "US", "DGS2": "US", "DGS10": "US", "ECBDFR": "EU"}
        return {
            **{f"fred:{k}": partial(s.fred, self.http, k, "percent", v) for k, v in fred.items()},
            "boe_rates": partial(s.bank_of_england, self.http, {
                "IUDBEDR": "Bank Rate", "IUDSOIA": "SONIA"}),
            "fed_press": partial(s.rss, self.http, "https://www.federalreserve.gov/feeds/press_monetary.xml",
                                 "fed_press_monetary", "US"),
            "fed_speeches": partial(s.rss, self.http, "https://www.federalreserve.gov/feeds/speeches.xml",
                                    "fed_speeches", "US"),
            "boe_news": partial(s.rss, self.http, "https://www.bankofengland.co.uk/rss/news", "boe_news", "UK"),
        }


class Employment(Agent):
    name = "employment"

    def sources(self):
        return {
            "bls": partial(s.bls, self.http, {
                "LNS14000000": ("US unemployment rate", "percent"),
                "CES0000000001": ("US non-farm payrolls", "thousand jobs"),
                "CES0500000003": ("US average hourly earnings", "USD per hour"),
                "JTS000000000000000JOL": ("US job openings", "thousand jobs")}),
            "jobless_claims": partial(s.fred, self.http, "ICSA", "claims"),
            "ons": partial(s.ons, self.http, {
                "MGSX": "UK unemployment rate", "LF24": "UK employment rate",
                "KAC3": "UK total pay growth, 3-month average"}),
        }


class Inflation(Agent):
    name = "inflation"

    def sources(self):
        return {
            "bls": partial(s.bls, self.http, {
                "CUSR0000SA0": ("US CPI", "index"),
                "CUSR0000SA0L1E": ("US core CPI", "index"),
                "WPSFD4": ("US PPI final demand", "index")}),
            "pce": partial(s.fred, self.http, "PCEPI", "index"),
            "core_pce": partial(s.fred, self.http, "PCEPILFE", "index"),
            "ons": partial(s.ons, self.http, {
                "D7G7": "UK CPI annual rate", "DKO8": "UK core CPI annual rate"}),
        }


class EventCalendar(Agent):
    name = "event_calendar"
    paused = frozenset({"us_release_dates"}) # needs BLS_CONTACT_EMAIL

    def sources(self):
        return {
            "fomc": partial(s.fomc_meetings, self.http),
            "mpc": partial(s.mpc_meetings, self.http),
            "us_release_dates": partial(s.bls_schedule, self.http),
            "ons_schedule": partial(s.ons_releases, self.http),
        }


class MarketRegime(Agent):
    name = "market_regime"
    symbols = ("GBPUSD=X",)

    def sources(self):
        return {f"regime:{x}": partial(self._regime, x) for x in self.symbols}

    def _regime(self, symbol):
        bars = list(s.yahoo_bars(self.http, symbol, interval="1h", range_="3mo"))
        yield from bars[-48:]     # keep the recent raw bars as evidence
        df = pd.DataFrame([{**b.payload, "at": b.observed_at} for b in bars]).set_index("at").sort_index()
        four_hour = regime.to_4h(df)
        result = regime.label(four_hour)
        closed = (four_hour.index[-1] + pd.Timedelta(hours=4)).to_pydatetime().astimezone(timezone.utc)
        yield Record("derived", f"regime_4h:{symbol}", closed.isoformat(), result, region="GLOBAL",
                     observed_at=closed, value=result["adx"], unit="ADX", title=result["regime"])


AGENTS = {a.name: a for a in (MarketSentiment, News, GovernmentFiscal, OilEnergy, MonetaryPolicy,
                              Employment, Inflation, EventCalendar, MarketRegime)}
