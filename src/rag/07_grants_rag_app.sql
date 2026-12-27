GRANT USE CATALOG ON CATALOG posaidon                     TO `posaidon-rag-mcp-sp`;
GRANT USE SCHEMA  ON SCHEMA  posaidon.gold                TO `posaidon-rag-mcp-sp`;
GRANT USE SCHEMA  ON SCHEMA  posaidon.silver              TO `posaidon-rag-mcp-sp`;
GRANT SELECT      ON TABLE   posaidon.gold.rag_chunks_index TO `posaidon-rag-mcp-sp`;
GRANT SELECT      ON TABLE   posaidon.silver.market_events  TO `posaidon-rag-mcp-sp`;
