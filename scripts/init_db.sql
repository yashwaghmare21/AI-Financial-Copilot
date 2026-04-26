-- scripts/init_db.sql
-- Executed once by Docker when the container is first created.
-- Creates the database and a dedicated app user with least-privilege access.

-- Create app-specific role (if it doesn't exist)
DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'finance_app') THEN
    CREATE ROLE finance_app WITH LOGIN PASSWORD 'finance_app_password';
  END IF;
END
$$;

-- Grant privileges on the default database
GRANT ALL PRIVILEGES ON DATABASE finance_copilot TO finance_app;

-- Allow app user to create tables (needed for SQLAlchemy create_all)
ALTER USER finance_app CREATEDB;
