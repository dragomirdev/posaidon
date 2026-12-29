"""GBP/USD price bars and the indicators the strategies use. Every value on a bar uses that bar and earlier ones only."""
from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
import requests

URL = "https://query1.finance.yahoo.com/v8/finance/chart/GBPUSD=X"
HOUR = pd.Timedelta(hours=1)


BAR = {"1h": HOUR, "5m": pd.Timedelta(minutes=5)}
DAYS = {"1h": 729, "5m": 59}         # the most Yahoo gives


def fetch(feed: str, now: datetime | None = None) -> pd.DataFrame:
    """Finished bars from Yahoo Finance (unofficial, no key). Index = bar start, UTC."""
    r = requests.get(URL, params={"interval": feed, "range": f"{DAYS[feed]}d"}, timeout=60,
                     headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    result = r.json()["chart"]["result"][0]
    quote = result["indicators"]["quote"][0]
    b = pd.DataFrame({k: quote[k] for k in ("open", "high", "low", "close")},
                     index=pd.to_datetime(result["timestamp"], unit="s", utc=True))
    return clean(b, now or datetime.now(timezone.utc), BAR[feed])


def last_price() -> tuple[float, datetime]:
    """The latest GBP/USD quote and its time."""
    r = requests.get(URL, params={"interval": "1m", "range": "1d"}, timeout=60, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    meta = r.json()["chart"]["result"][0]["meta"]
    return meta["regularMarketPrice"], datetime.fromtimestamp(meta["regularMarketTime"], timezone.utc)


def clean(b: pd.DataFrame, now: datetime, step: pd.Timedelta = HOUR) -> pd.DataFrame:
    b = b.dropna()
    b = b[b.index == b.index.floor(step)]         # an odd time is a last quote, not a bar
    b = b[b.index + step <= pd.Timestamp(now)]                    # drop the bar that is still forming
    b = b[~b.index.duplicated(keep="last")].sort_index()
    top, bottom = b[["open", "close", "high"]].max(axis=1), b[["open", "close", "low"]].min(axis=1)
    return b.assign(high=top, low=bottom)


def to_4h(hourly: pd.DataFrame) -> pd.DataFrame:
    """4-hour bars on 00, 04, 08... UTC. `end` is the close of the last hour in the bar. An unfinished last bar is dropped."""
    g = hourly.assign(end=hourly.index + HOUR).resample("4h")
    b = g.agg({"open": "first", "high": "max", "low": "min", "close": "last", "end": "last"}).dropna()
    if len(b) and b["end"].iloc[-1] < b.index[-1] + 4 * HOUR:
        b = b.iloc[:-1]
    return b


def wilder(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def indicators(b: pd.DataFrame) -> pd.DataFrame:
    c, prev = b["close"], b["close"].shift()
    ema = {f"ema{n}": c.ewm(span=n, adjust=False, min_periods=n).mean() for n in (20, 50, 200)}
    tr = pd.concat([b["high"] - b["low"], (b["high"] - prev).abs(), (b["low"] - prev).abs()], axis=1).max(axis=1)
    up, down = b["high"].diff(), -b["low"].diff()
    atr = wilder(tr, 14)
    pdi = 100 * wilder(up.where((up > down) & (up > 0), 0.0), 14) / atr
    mdi = 100 * wilder(down.where((down > up) & (down > 0), 0.0), 14) / atr
    dx = (100 * (pdi - mdi).abs() / (pdi + mdi)).fillna(0)
    move = c.diff()
    gain, loss = wilder(move.clip(lower=0), 14), wilder(-move.clip(upper=0), 14)
    mean, sd = c.rolling(20).mean(), c.rolling(20).std(ddof=0)
    return b.assign(**ema, atr=atr, plus_di=pdi, minus_di=mdi, adx=wilder(dx, 14), roc9=100 * (c / c.shift(9) - 1),
                    rsi=100 * gain / (gain + loss), mean20=mean, upper=mean + 2 * sd, lower=mean - 2 * sd)
