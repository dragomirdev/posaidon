from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class Signal:
    at: pd.Timestamp          # the moment the signal bar closed (UTC)
    direction: str            # long | short
    entry: float              # that bar's close
    stop: float
    target: float
    reasoning: str
