"""
human_actions.py – the human takes or skips a trade

Purpose
    In human mode, records the human's answer to an approved decision and,
    if the trade is taken, opens it on the paper account at the decision's
    levels. Call record_choice() from whatever receives the answer: a Telegram
    bot webhook, a TradingView alert webhook or a small console script.

Rules
    - Only a decision that the desk approved and the risk service passed can
      be taken.
    - A decision can be answered once; a second answer is refused.
    - A trade not taken within 10 minutes is too late: the price has moved.
"""
from datetime import datetime, timedelta, timezone

import broker as brk
import lakebase

MAX_DELAY = timedelta(minutes=10)


# -----------------------------------------------------------------------------
# record_choice
# Records the human's take-or-skip answer and opens the trade if it is taken.
#
# Parameters
#   cycle_id : the decision being answered
#   action   : "taken" or "skipped"
#   channel  : where the answer came from: telegram, tradingview or console
#   units    : the size the risk service allowed (sent with the notification)
#   broker   : the Broker to use; the paper simulator by default
#
# Returns
#   The new position_id if the trade was opened, otherwise None.
# -----------------------------------------------------------------------------
def record_choice(cycle_id, action: str, channel: str, units: int, broker=None):
    broker = broker or brk.PaperBroker()
    with lakebase.connect() as conn, conn.transaction():
        row = conn.execute(
            """SELECT c.final_decision, c.entry, c.stop, c.target, c.decided_at, r.approved
               FROM decision_cycle c JOIN risk_check r USING (cycle_id)
               WHERE c.cycle_id = %s""", (cycle_id,)).fetchone()
        if row is None or row[0] == "HOLD" or not row[5]:
            raise ValueError("this decision was not approved for trading")
        if conn.execute("SELECT 1 FROM human_action WHERE cycle_id = %s", (cycle_id,)).fetchone():
            raise ValueError("this decision has already been answered")

        too_late = datetime.now(timezone.utc) - row[4] > MAX_DELAY
        final_action = "skipped" if too_late else action
        conn.execute("INSERT INTO human_action (cycle_id, action, channel) VALUES (%s, %s, %s)",
                     (cycle_id, final_action, channel))
        if final_action != "taken":
            return None
        return brk.open_position(conn, broker, cycle_id, row[0], units, row[1], row[2], row[3])
