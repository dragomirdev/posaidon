-- Puts the assets in the domain "Posaidon Trading Desk" (its governed tag is posaidon_trading_desk)
-- and marks what agents should trust first. Create the domain on the Discover page before you run this.
SET TAG ON SCHEMA posaidon.ontology posaidon_trading_desk;
SET TAG ON SCHEMA posaidon.voting_desk posaidon_trading_desk;
SET TAG ON TABLE posaidon.gold.agent_facts posaidon_trading_desk;
SET TAG ON TABLE posaidon.gold.strategy_bars_1h posaidon_trading_desk;
SET TAG ON VIEW posaidon.ontology.paper_trading_metrics `system.certification_status` = `certified`;
SET TAG ON VIEW posaidon.ontology.agent_accuracy_metrics `system.certification_status` = `certified`;
SET TAG ON VIEW posaidon.ontology.desk_decision_metrics `system.certification_status` = `certified`;
SET TAG ON VIEW posaidon.ontology.strategy_backtest_metrics `system.certification_status` = `certified`;
SET TAG ON TABLE posaidon.gold.agent_facts `system.certification_status` = `certified`;
SET TAG ON TABLE posaidon.gold.strategy_bars_1h `system.certification_status` = `certified`;
SET TAG ON VIEW posaidon.ontology.current_voting_weights `system.certification_status` = `certified`;
