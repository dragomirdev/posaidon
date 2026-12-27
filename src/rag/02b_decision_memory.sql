-- nightly, after the register has been copied to Delta
INSERT INTO posaidon.bronze.documents_raw
SELECT
  current_timestamp(),
  concat('cycle:', d.cycle_id),
  'decision_memory',
  NULL,
  to_json(named_struct(
    'title',     concat('Decision ', d.final_decision, ' on GBP/USD at ', d.bar_ts),
    'summary',   concat('Candidate ', d.candidate_side, ', final decision ', d.final_decision,
                        '. Move after 1h: ', o.move_1h_pips, ' pips; after 4h: ', o.move_4h_pips,
                        ' pips. Agents right: ', o.agents_right, '.'),
    'body',      '',
    'published', date_format(d.bar_ts + INTERVAL 4 HOURS, "yyyy-MM-dd'T'HH:mm:ss'Z'")
  ))
FROM posaidon.history.decision_cycle d
JOIN posaidon.research.decision_outcome o USING (cycle_id)
WHERE d.trade_date = current_date() - INTERVAL 1 DAY;
