-- Run only for a local monitoring session, with -v monitor_password=... .
\set ON_ERROR_STOP on
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;

SELECT 'CREATE ROLE yuchion_monitor LOGIN'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'yuchion_monitor')
\gexec
ALTER ROLE yuchion_monitor LOGIN;
GRANT pg_monitor TO yuchion_monitor;
SELECT format('GRANT CONNECT ON DATABASE %I TO yuchion_monitor', current_database())
\gexec
SELECT format('ALTER ROLE yuchion_monitor PASSWORD %L', :'monitor_password')
\gexec
