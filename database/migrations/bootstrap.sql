\getenv editor_pwd N8N_PASSWORD
\getenv erp_pwd ERP_PASSWORD
SELECT 'CREATE ROLE editor LOGIN' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname='editor') \gexec
SELECT 'CREATE ROLE erp LOGIN' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname='erp') \gexec
ALTER ROLE editor PASSWORD :'editor_pwd';
ALTER ROLE erp PASSWORD :'erp_pwd';
SELECT 'CREATE DATABASE n8n' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname='n8n') \gexec
SELECT 'CREATE DATABASE purchases' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname='purchases') \gexec
REVOKE ALL ON DATABASE n8n, purchases, postgres FROM PUBLIC;
GRANT CONNECT ON DATABASE n8n TO editor;
GRANT CONNECT ON DATABASE purchases TO erp;
\connect n8n
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
GRANT USAGE, CREATE ON SCHEMA public TO editor;
\connect purchases
BEGIN;
CREATE TABLE IF NOT EXISTS migrations (version int PRIMARY KEY, applied_at timestamptz DEFAULT now());
SELECT NOT EXISTS (SELECT FROM migrations WHERE version=1) AS pending \gset
\if :pending
\i /sql/001_domain.sql
\i /seed/demo.sql
INSERT INTO migrations(version) VALUES (1);
\endif
COMMIT;
\getenv intake_pwd INTAKE_PASSWORD
SELECT 'CREATE ROLE intake LOGIN' WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname='intake') \gexec
ALTER ROLE intake PASSWORD :'intake_pwd';
GRANT CONNECT ON DATABASE purchases TO intake;
BEGIN;
SELECT NOT EXISTS (SELECT FROM migrations WHERE version=2) AS pending \gset
\if :pending
\i /sql/002_intake.sql
INSERT INTO migrations(version) VALUES (2);
\endif
COMMIT;
BEGIN;
SELECT NOT EXISTS (SELECT FROM migrations WHERE version=3) AS pending \gset
\if :pending
\i /sql/003_documents.sql
INSERT INTO migrations(version) VALUES (3);
\endif
COMMIT;
BEGIN;
SELECT NOT EXISTS (SELECT FROM migrations WHERE version=4) AS pending \gset
\if :pending
\i /sql/004_approval.sql
INSERT INTO migrations(version) VALUES (4);
\endif
COMMIT;
BEGIN;
SELECT NOT EXISTS (SELECT FROM migrations WHERE version=5) AS pending \gset
\if :pending
\i /sql/005_recovery.sql
INSERT INTO migrations(version) VALUES (5);
\endif
COMMIT;