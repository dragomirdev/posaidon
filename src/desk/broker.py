"""
broker.py – orders, fills and trades

Purpose
    Sends approved trades to the broker's paper account and records every
    order, fill and position change in Lakebase. The decision service only
    talks to the Broker interface, so a real broker's API can replace the
    paper simulator without touching any other file.

Classes
    Broker      : the interface the decision service uses.
    PaperBroker : fills market orders at the requested price plus a fee.
                  Used for testing the whole desk end to end.

Recording rules
    - Opening a trade writes position, broker_order and fill together.
    - Closing a trade writes a closing order and fill, then closes the
      position with its exit price, reason and result.
"""
from decimal import Decimal

PIP = Decimal("0.0001")


class Broker:
    """Interface for a broker. Implement execute() for a real broker API."""

    # -------------------------------------------------------------------------
    # execute
    # Sends a market order and returns how it was filled.
    #
    # Parameters
    #   side  : BUY or SELL
    #   units : size in units of GBP
    #   price : the price the desk expects (used by the paper simulator)
    #
    # Returns
    #   A tuple (broker_order_id, fill_price, fee).
    # -------------------------------------------------------------------------
    def execute(self, side: str, units: int, price: Decimal):
        raise NotImplementedError


class PaperBroker(Broker):
    """Simulated broker: fills at the expected price and charges a fixed fee."""

    # -------------------------------------------------------------------------
    # __init__
    # Sets up the simulator.
    #
    # Parameters
    #   fee_per_order : commission charged on every fill, in account currency
    # -------------------------------------------------------------------------
    def __init__(self, fee_per_order: Decimal = Decimal("0")):
        self.fee = fee_per_order
        self._n = 0

    def execute(self, side: str, units: int, price: Decimal):
        self._n += 1
        return f"paper-{self._n}", price, self.fee


# -----------------------------------------------------------------------------
# open_position
# Opens a trade: sends the order, then writes the position, the order and the
# fill to Lakebase in the caller's transaction.
#
# Parameters
#   conn     : an open psycopg connection to Lakebase
#   broker   : the Broker to send the order to
#   cycle_id : the decision that approved the trade
#   side     : BUY or SELL
#   units    : size allowed by the risk service
#   entry    : expected entry price from the rule engine
#   stop     : initial stop loss
#   target   : take-profit level
#
# Returns
#   The new position_id.
# -----------------------------------------------------------------------------
def open_position(conn, broker: Broker, cycle_id, side, units, entry, stop, target):
    broker_id, fill_price, fee = broker.execute(side, units, entry)
    position_id = conn.execute(
        """INSERT INTO position (instrument, side, units, entry_price, stop_price, target_price)
           VALUES ('GBPUSD', %s, %s, %s, %s, %s) RETURNING position_id""",
        (side, units, fill_price, stop, target)).fetchone()[0]
    order_id = conn.execute(
        """INSERT INTO broker_order (cycle_id, position_id, broker_order_id, side, units,
                                     order_type, status)
           VALUES (%s, %s, %s, %s, %s, 'market', 'filled') RETURNING order_id""",
        (cycle_id, position_id, broker_id, side, units)).fetchone()[0]
    conn.execute("INSERT INTO fill (order_id, price, units, fee) VALUES (%s, %s, %s, %s)",
                 (order_id, fill_price, units, fee))
    return position_id


# -----------------------------------------------------------------------------
# close_position
# Closes a trade: sends the opposite order, writes the order and fill, and
# closes the position with its exit price, reason and result.
#
# Parameters
#   conn        : an open psycopg connection to Lakebase
#   broker      : the Broker to send the order to
#   position    : the open position row (position_id, side, units, entry_price)
#   exit_price  : the price from the rule engine (stop, target or close)
#   exit_reason : stop, target, end_of_session or risk_halt
#
# Returns
#   The result in account currency (USD for GBP/USD) as a Decimal.
# -----------------------------------------------------------------------------
def close_position(conn, broker: Broker, position, exit_price, exit_reason):
    close_side = "SELL" if position["side"] == "BUY" else "BUY"
    broker_id, fill_price, fee = broker.execute(close_side, position["units"], exit_price)
    order_id = conn.execute(
        """INSERT INTO broker_order (position_id, broker_order_id, side, units, order_type, status)
           VALUES (%s, %s, %s, %s, 'market', 'filled') RETURNING order_id""",
        (position["position_id"], broker_id, close_side, position["units"])).fetchone()[0]
    conn.execute("INSERT INTO fill (order_id, price, units, fee) VALUES (%s, %s, %s, %s)",
                 (order_id, fill_price, position["units"], fee))
    direction = 1 if position["side"] == "BUY" else -1
    pnl = (direction * (Decimal(fill_price) - Decimal(position["entry_price"]))
           * position["units"] - fee).quantize(Decimal("0.01"))
    conn.execute(
        """UPDATE position
           SET status = 'closed', closed_at = now(), exit_price = %s,
               exit_reason = %s, pnl = %s
           WHERE position_id = %s""",
        (fill_price, exit_reason, pnl, position["position_id"]))
    return pnl
