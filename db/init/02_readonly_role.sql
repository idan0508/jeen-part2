-- Least-privilege role used by the Langflow SQL Database tool.
-- The LLM writes the SQL, so safety is enforced by the database, not only by the prompt:
--   * SELECT only on support_requests (no INSERT/UPDATE/DELETE/DDL)
--   * every transaction is read-only
--   * long or runaway queries are cut off by statement_timeout
-- The password is read from the container environment (never hardcoded here).

\getenv reader_password SUPPORT_READER_PASSWORD

CREATE ROLE support_reader WITH LOGIN PASSWORD :'reader_password' CONNECTION LIMIT 10;

REVOKE ALL ON DATABASE support FROM PUBLIC;
GRANT CONNECT ON DATABASE support TO support_reader;

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO support_reader;
GRANT SELECT ON TABLE support_requests TO support_reader;

ALTER ROLE support_reader SET default_transaction_read_only = on;
ALTER ROLE support_reader SET statement_timeout = '5s';
ALTER ROLE support_reader SET idle_in_transaction_session_timeout = '30s';
