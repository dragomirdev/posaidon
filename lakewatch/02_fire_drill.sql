-- 1 fake trade without a vote and 1 fake weight change. They go into the drill tables only.
INSERT INTO posaidon.watch.drill_paper_trades
VALUES (current_timestamp(), 'opened', 'fire-drill-no-vote', 'long', 'fire_drill', 100, 1.0);
INSERT INTO posaidon.watch.drill_agent_weights
VALUES ('news', 1.5, current_timestamp(), 'changed by hand (fire drill)');
