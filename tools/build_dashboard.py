"""
build_dashboard.py – writes src/dashboards/posaidon_desk.lvdash.json

Purpose
    Generates the Posaidon AI/BI dashboard definition, so the SQL and the
    widgets stay readable here instead of in one long JSON file. Run it after
    changing a query or a widget, then deploy the bundle:
        python tools/build_dashboard.py
        databricks bundle deploy -t dev
"""
import json
import pathlib

CAT = "posaidon"


# -----------------------------------------------------------------------------
# Datasets: one SQL query per subject. Widgets pick fields from them.
# -----------------------------------------------------------------------------
DATASETS = {
    "ds_positions": ("Trades", f"""
SELECT position_id, trade_date, side, units, entry_price, exit_price, exit_reason,
       pnl, status, opened_at, closed_at,
       CAST(CASE side WHEN 'BUY'  THEN (exit_price - entry_price) * 10000
                      WHEN 'SELL' THEN (entry_price - exit_price) * 10000 END AS DECIMAL(10,1)) AS pips,
       CASE WHEN pnl > 0 THEN 1 ELSE 0 END AS is_win
FROM {CAT}.history.position
WHERE trade_date >= date_sub(current_date(), 30)
ORDER BY opened_at DESC"""),

    "ds_daily_pnl": ("Daily result", f"""
SELECT trade_date, day_pnl,
       SUM(day_pnl) OVER (ORDER BY trade_date) AS cumulative_pnl
FROM (SELECT trade_date, SUM(pnl) AS day_pnl
      FROM {CAT}.history.position
      WHERE status = 'closed' AND trade_date >= date_sub(current_date(), 90)
      GROUP BY trade_date)
ORDER BY trade_date"""),

    "ds_decisions": ("Decisions", f"""
SELECT d.cycle_id, d.session_date, d.bar_ts, d.strategy_version,
       coalesce(d.candidate_side, 'none') AS candidate,
       d.final_decision, r.limit_level, r.approved, r.veto_reason
FROM {CAT}.history.decision_cycle d
LEFT JOIN {CAT}.history.risk_check r USING (cycle_id)
WHERE d.trade_date >= date_sub(current_date(), 30)
ORDER BY d.bar_ts DESC"""),

    "ds_votes": ("Agent votes", f"""
SELECT v.cycle_id, d.session_date, d.bar_ts, v.agent_name, v.model_version,
       d.candidate_side, v.vote, v.confidence, v.reason, d.final_decision,
       CASE WHEN v.vote = d.candidate_side THEN 1 ELSE 0 END AS agrees
FROM {CAT}.history.agent_vote v
JOIN {CAT}.history.decision_cycle d USING (cycle_id)
WHERE v.trade_date >= date_sub(current_date(), 30)
ORDER BY d.bar_ts DESC, v.agent_name"""),

    "ds_agent_accuracy": ("Agent accuracy", f"""
SELECT v.agent_name, v.vote, o.move_4h_pips,
       CASE WHEN v.vote = 'BUY'  AND o.move_4h_pips > 0 THEN 1
            WHEN v.vote = 'SELL' AND o.move_4h_pips < 0 THEN 1
            WHEN v.vote = 'HOLD' AND abs(o.move_4h_pips) <= 10 THEN 1
            ELSE 0 END AS was_right
FROM {CAT}.history.agent_vote v
JOIN {CAT}.research.decision_outcome o USING (cycle_id)
WHERE v.trade_date >= date_sub(current_date(), 90) AND o.move_4h_pips IS NOT NULL"""),

    "ds_backtests": ("Backtests", f"""
SELECT b.run_id, b.strategy_id, CAST(b.version AS STRING) AS version, s.status,
       b.period_start, b.period_end, b.net_pips, b.max_drawdown, b.win_rate, b.trades
FROM {CAT}.research.backtest_run b
LEFT JOIN {CAT}.config.strategy_config s
  ON s.strategy_id = b.strategy_id AND s.version = b.version
ORDER BY b.period_end DESC"""),
}


# -----------------------------------------------------------------------------
# Widget helpers. Positions use the 12-column grid; each row fills 12 columns.
# -----------------------------------------------------------------------------
def pos(x, y, w, h):
    return {"x": x, "y": y, "width": w, "height": h}


def text(name, line, p):
    return {"widget": {"name": name, "multilineTextboxSpec": {"lines": [line]}}, "position": p}


def counter(name, ds, agg, col, title, p, fmt=None):
    field = f"{agg.lower()}({col})"
    value = {"fieldName": field, "displayName": title}
    if fmt:
        value["format"] = fmt
    return {"widget": {
        "name": name,
        "queries": [{"name": "main_query", "query": {
            "datasetName": ds, "disaggregated": False,
            "fields": [{"name": field, "expression": f"{agg}(`{col}`)"}]}}],
        "spec": {"version": 2, "widgetType": "counter",
                 "encodings": {"value": value},
                 "frame": {"showTitle": True, "title": title}}},
        "position": p}


def chart(name, kind, ds, x, x_type, y_agg, y_col, title, x_title, y_title, p, color=None, group=False,
          hue=None):
    y_field = f"{y_agg.lower()}({y_col})"
    fields = [{"name": x, "expression": f"`{x}`"},
              {"name": y_field, "expression": f"{y_agg}(`{y_col}`)"}]
    enc = {"x": {"fieldName": x, "scale": {"type": x_type}, "displayName": x_title},
           "y": {"fieldName": y_field, "scale": {"type": "quantitative"}, "displayName": y_title}}
    if color:
        fields.insert(1, {"name": color, "expression": f"`{color}`"})
        enc["color"] = {"fieldName": color, "scale": {"type": "categorical"}, "displayName": color.replace("_", " ")}
    spec = {"version": 3, "widgetType": kind, "encodings": enc,
            "frame": {"showTitle": True, "title": title}}
    if group:
        spec["mark"] = {"layout": "group"}
    if hue and not color:                      # one fixed colour for a single-series chart
        spec.setdefault("mark", {})["colors"] = [hue]
    return {"widget": {
        "name": name,
        "queries": [{"name": "main_query", "query": {
            "datasetName": ds, "disaggregated": False, "fields": fields}}],
        "spec": spec},
        "position": p}


def table(name, ds, cols, title, p):
    return {"widget": {
        "name": name,
        "queries": [{"name": "main_query", "query": {
            "datasetName": ds, "disaggregated": True,
            "fields": [{"name": c, "expression": f"`{c}`"} for c, _ in cols]}}],
        "spec": {"version": 2, "widgetType": "table",
                 "encodings": {"columns": [{"fieldName": c, "displayName": d} for c, d in cols]},
                 "frame": {"showTitle": True, "title": title}}},
        "position": p}


PCT = {"type": "number-percent", "decimalPlaces": {"type": "max", "places": 0}}
MONEY = {"type": "number-plain", "decimalPlaces": {"type": "exact", "places": 2}}

# Colours: each page has its own accent, each chart its own colour, and BUY,
# SELL, HOLD and the exit reasons always keep the same colours (see THEME).
BLUE, GREEN, ORANGE, RED, PURPLE, CYAN, AMBER, PINK = (
    "#2563EB", "#10B981", "#F97316", "#EF4444", "#8B5CF6", "#06B6D4", "#F59E0B", "#EC4899")

desk = [
    text("desk_title", "## 🟦 Posaidon desk · paper trading, updated each evening after the register copy", pos(0, 0, 12, 1)),
    text("desk_results", "### 📊 Results · last 30 days", pos(0, 1, 12, 1)),
    counter("kpi_trades", "ds_positions", "COUNT", "position_id", "Trades", pos(0, 2, 4, 3)),
    counter("kpi_pnl", "ds_positions", "SUM", "pnl", "Net result (account currency)", pos(4, 2, 4, 3), MONEY),
    counter("kpi_winrate", "ds_positions", "AVG", "is_win", "Win rate", pos(8, 2, 4, 3), PCT),
    chart("cum_pnl", "line", "ds_daily_pnl", "trade_date", "temporal", "SUM", "cumulative_pnl",
          "Cumulative result, last 90 days", "Day", "Cumulative result", pos(0, 5, 12, 5), hue=BLUE),
    text("desk_activity", "### 🧭 Activity · what the desk decided and how trades ended", pos(0, 10, 12, 1)),
    chart("decisions_by_day", "bar", "ds_decisions", "session_date", "temporal", "COUNT", "cycle_id",
          "Decisions per session", "Session", "Decisions", pos(0, 11, 6, 5), color="final_decision"),
    chart("exit_reasons", "bar", "ds_positions", "exit_reason", "categorical", "COUNT", "position_id",
          "How trades ended", "Exit reason", "Trades", pos(6, 11, 6, 5), color="exit_reason"),
    text("desk_detail", "### 📋 Trades and risk checks", pos(0, 16, 12, 1)),
    table("recent_trades", "ds_positions",
          [("opened_at", "Opened (UTC)"), ("side", "Side"), ("units", "Units"), ("entry_price", "Entry"),
           ("exit_price", "Exit"), ("pips", "Pips"), ("pnl", "Result"), ("exit_reason", "Exit reason"),
           ("status", "Status")],
          "Trades", pos(0, 17, 12, 6)),
    table("risk_log", "ds_decisions",
          [("bar_ts", "Bar (UTC)"), ("strategy_version", "Version"), ("candidate", "Candidate"),
           ("final_decision", "Decision"), ("limit_level", "Loss level"), ("approved", "Risk approved"),
           ("veto_reason", "Veto reason")],
          "Decisions and risk checks", pos(0, 23, 12, 6)),
]

agents = [
    text("agents_title", "## 🟪 Agents · how each model votes and how often it was right about the 4-hour move", pos(0, 0, 12, 1)),
    text("agents_votes", "### 🗳️ How they vote", pos(0, 1, 12, 1)),
    chart("votes_by_agent", "bar", "ds_votes", "agent_name", "categorical", "COUNT", "cycle_id",
          "Votes by agent, last 30 days", "Agent", "Votes", pos(0, 2, 6, 5), color="vote"),
    chart("confidence", "bar", "ds_votes", "agent_name", "categorical", "AVG", "confidence",
          "Average confidence", "Agent", "Confidence", pos(6, 2, 6, 5), hue=PURPLE),
    text("agents_right", "### 🎯 How often they are right", pos(0, 7, 12, 1)),
    chart("agent_accuracy", "bar", "ds_agent_accuracy", "agent_name", "categorical", "AVG", "was_right",
          "Share of votes that were right, last 90 days", "Agent", "Right", pos(0, 8, 6, 5), hue=GREEN),
    chart("agreement", "bar", "ds_votes", "agent_name", "categorical", "AVG", "agrees",
          "How often each agent agreed with the rule engine", "Agent", "Agreed", pos(6, 8, 6, 5), hue=CYAN),
    text("agents_reasons", "### 💬 Votes and reasons", pos(0, 13, 12, 1)),
    table("recent_votes", "ds_votes",
          [("bar_ts", "Bar (UTC)"), ("agent_name", "Agent"), ("model_version", "Model endpoint"),
           ("candidate_side", "Candidate"), ("vote", "Vote"), ("confidence", "Confidence"),
           ("reason", "Reason"), ("final_decision", "Decision")],
          "Votes and reasons", pos(0, 14, 12, 8)),
]

research = [
    text("research_title", "## 🟧 Research · backtests of every strategy version", pos(0, 0, 12, 1)),
    text("research_results", "### 📈 Results by version", pos(0, 1, 12, 1)),
    chart("bt_net", "bar", "ds_backtests", "version", "categorical", "SUM", "net_pips",
          "Net pips by version", "Version", "Net pips", pos(0, 2, 6, 5), hue=AMBER),
    chart("bt_winrate", "bar", "ds_backtests", "version", "categorical", "AVG", "win_rate",
          "Win rate by version", "Version", "Win rate", pos(6, 2, 6, 5), hue=PINK),
    text("research_runs", "### 🧪 Backtest runs", pos(0, 7, 12, 1)),
    table("bt_runs", "ds_backtests",
          [("period_end", "Tested to"), ("strategy_id", "Strategy"), ("version", "Version"),
           ("status", "Status"), ("trades", "Trades"), ("net_pips", "Net pips"),
           ("max_drawdown", "Max drawdown (pips)"), ("win_rate", "Win rate"), ("run_id", "MLflow run")],
          "Backtest runs", pos(0, 8, 12, 7)),
]

# The dashboard theme: a light blue canvas, white cards with blue borders, navy
# text, a bright palette, and fixed colours for the values that recur.
THEME = {
    "canvasBackgroundColor": {"light": "#EEF4FF", "dark": "#0F1B2D"},
    "widgetBackgroundColor": {"light": "#FFFFFF", "dark": "#14233A"},
    "widgetBorderColor": {"light": "#BFD3F7", "dark": "#2A3F63"},
    "fontColor": {"light": "#0F2A5C", "dark": "#E8EEF8"},
    "selectionColor": {"light": BLUE, "dark": "#8AB4FF"},
    "visualizationColors": [BLUE, ORANGE, GREEN, RED, PURPLE, CYAN, AMBER, PINK, "#84CC16", "#64748B"],
    "widgetHeaderAlignment": "LEFT",
    "visualizationColorMappings": [
        {"value": "BUY", "color": GREEN}, {"value": "SELL", "color": RED},
        {"value": "HOLD", "color": "#94A3B8"},
        {"value": "target", "color": GREEN}, {"value": "stop", "color": RED},
        {"value": "end_of_session", "color": AMBER},
        {"value": "live", "color": GREEN}, {"value": "backtested", "color": BLUE},
        {"value": "draft", "color": "#94A3B8"}, {"value": "retired", "color": "#64748B"},
    ],
}


def page(name, title, layout):
    return {"name": name, "displayName": title, "pageType": "PAGE_TYPE_CANVAS",
            "layoutVersion": "GRID_V1", "layout": layout}


dashboard = {
    "datasets": [{"name": n, "displayName": d, "queryLines": [l + "\n" for l in q.strip().splitlines()]}
                 for n, (d, q) in DATASETS.items()],
    "pages": [page("desk", "Desk", desk), page("agents", "Agents", agents),
              page("research", "Research", research)],
    "uiSettings": {"theme": THEME},
}

out = pathlib.Path(__file__).resolve().parents[1] / "src" / "dashboards" / "posaidon_desk.lvdash.json"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps(dashboard, indent=2))
print("wrote", out)
