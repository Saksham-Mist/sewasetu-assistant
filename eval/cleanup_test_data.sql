-- Remove everything created by tests: test mobiles are 10 digits starting with 5 (no real Indian
-- mobile does), and sign-ins come from clients named 'Sewa Setu eval client'.
-- Usage: docker compose exec -T db psql -U sewasetu -d sewasetu -f - < eval/cleanup_test_data.sql
--   only one test mobile:  ... psql -v only='^5009043698$' ...
\if :{?only}
\else
\set only '^5[0-9]{9}$'
\endif
BEGIN;
CREATE TEMP TABLE t_apps ON COMMIT DROP AS
    SELECT id FROM applications WHERE mobile ~ :'only';
CREATE TEMP TABLE t_clients ON COMMIT DROP AS
    SELECT client_id FROM oauth_clients WHERE client_name = 'Sewa Setu eval client';

DELETE FROM audit_log            WHERE application_id IN (SELECT id FROM t_apps);
DELETE FROM applications         WHERE id IN (SELECT id FROM t_apps);
DELETE FROM portal_users         WHERE mobile ~ :'only';
DELETE FROM otps                 WHERE mobile ~ :'only';
DELETE FROM agent_drafts         WHERE mobile ~ :'only';
DELETE FROM agent_upload_tokens  WHERE mobile ~ :'only';
DELETE FROM agent_events         WHERE subject ~ ('^citizen:' || ltrim(:'only', '^')) OR client = 'Sewa Setu eval client';
DELETE FROM oauth_refresh_tokens WHERE client_id IN (SELECT client_id FROM t_clients);
DELETE FROM oauth_codes          WHERE client_id IN (SELECT client_id FROM t_clients);
DELETE FROM oauth_requests       WHERE params->>'client_id' IN (SELECT client_id FROM t_clients);
DELETE FROM oauth_clients        WHERE client_id IN (SELECT client_id FROM t_clients);
COMMIT;
SELECT (SELECT count(*) FROM applications WHERE mobile ~ :'only') AS test_apps_left,
       (SELECT count(*) FROM oauth_clients WHERE client_name = 'Sewa Setu eval client') AS test_clients_left;
