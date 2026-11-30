-- Platform reporting role (spec §18): reads across all businesses for cost and margin reports.
-- It is READ-ONLY (SELECT only) and is never used by the request path. The app role still cannot
-- bypass row-level security; only this separate, read-only role can.
CREATE ROLE eq_platform LOGIN PASSWORD 'eq_platform_dev' NOSUPERUSER BYPASSRLS;
\c eq
GRANT SELECT ON ALL TABLES IN SCHEMA public TO eq_platform;
ALTER DEFAULT PRIVILEGES FOR ROLE eq_app IN SCHEMA public GRANT SELECT ON TABLES TO eq_platform;
