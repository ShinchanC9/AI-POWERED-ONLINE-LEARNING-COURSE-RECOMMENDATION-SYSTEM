-- Run as the postgres superuser via psql, with variables owner_pw and app_pw set (-v).
-- Two roles enforce least privilege:
--   course_owner : owns the schema; used only by migrations and the ETL loader
--   course_app   : runtime role for the API; DML only, no DDL
\set ON_ERROR_STOP on

SELECT 'CREATE ROLE course_owner LOGIN'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'course_owner') \gexec
SELECT 'CREATE ROLE course_app LOGIN'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'course_app') \gexec

ALTER ROLE course_owner PASSWORD :'owner_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE;
ALTER ROLE course_app   PASSWORD :'app_pw'   NOSUPERUSER NOCREATEDB NOCREATEROLE;

-- coursedb: application database; coursedb_test: isolated database for automated tests.
SELECT 'CREATE DATABASE coursedb OWNER course_owner ENCODING ''UTF8'''
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'coursedb') \gexec
SELECT 'CREATE DATABASE coursedb_test OWNER course_owner ENCODING ''UTF8'''
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'coursedb_test') \gexec

REVOKE ALL ON DATABASE coursedb FROM PUBLIC;
GRANT CONNECT ON DATABASE coursedb TO course_owner, course_app;
REVOKE ALL ON DATABASE coursedb_test FROM PUBLIC;
GRANT CONNECT ON DATABASE coursedb_test TO course_owner, course_app;

\connect coursedb
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO course_app;
ALTER DEFAULT PRIVILEGES FOR ROLE course_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO course_app;
ALTER DEFAULT PRIVILEGES FOR ROLE course_owner IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO course_app;

\connect coursedb_test
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO course_app;
ALTER DEFAULT PRIVILEGES FOR ROLE course_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO course_app;
ALTER DEFAULT PRIVILEGES FOR ROLE course_owner IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO course_app;
