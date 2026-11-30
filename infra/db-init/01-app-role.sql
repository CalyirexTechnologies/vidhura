-- Runs once, when the dev database volume is first created.
-- The application role is deliberately NOT a superuser and NOT BYPASSRLS, so Postgres
-- row-level security applies to every query the app makes (spec §4.2, layer 2).
-- CREATEDB lets the Django test runner create its throwaway test database.
CREATE ROLE eq_app LOGIN PASSWORD 'eq_app_dev' NOSUPERUSER NOBYPASSRLS CREATEDB;
CREATE DATABASE eq OWNER eq_app;
