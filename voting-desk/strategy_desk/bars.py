"""GBP/USD price bars and the indicators the strategies use. Every value on a bar uses that bar and earlier ones only."""
from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
import requests

URL = "https://query1.finance.yahoo.com/v8/finance/chart/GBPUSD=X"
HOUR = pd.Timedelta(hours=1)


def from_gold(store, now: datetime | None = None) -> pd.DataFrame:
    """Finished hourly bars from the Gold table, about 2 years. Index = bar start, UTC. `intelligence-desk/refine_bronze` fills it."""
    rows = store.sql(f"SELECT unix_timestamp(bar_ts), open, high, low, close FROM {store.gold}.strategy_bars_1h ORDER BY bar_ts")
    if not rows:
        raise RuntimeError(f"{store.gold}.strategy_bars_1h is empty: run refine_bronze first")
    b = pd.DataFrame([[float(x) for x in r[1:]] for r in rows], columns=["open", "high", "low", "close"],
                     index=pd.to_datetime([int(r[0]) for r in rows], unit="s", utc=True))
    return clean(b, now or datetime.now(timezone.utc))


def last_price() -> tuple[float, datetime]:
    """The latest GBP/USD quote and its time, straight from Yahoo: a paper order fills at the price of this minute, not of the last hour."""
    r = requests.get(URL, params={"interval": "1m", "range": "1d"}, timeout=60, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    meta = r.json()["chart"]["result"][0]["meta"]
    return meta["regularMarketPrice"], datetime.fromtimestamp(meta["regularMarketTime"], timezone.utc)


def clean(b: pd.DataFrame, now: datetime) -> pd.DataFrame:
    b = b.dropna()
    b = b[b.index == b.index.floor("h")]         # an odd time is a last quote, not a bar
    b = b[b.index + HOUR <= pd.Timestamp(now)]                    # drop the bar that is still forming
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
