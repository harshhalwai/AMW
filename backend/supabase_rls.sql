-- =============================================================================
-- AMW (Amit Mobile World) - Supabase Row Level Security (RLS) Setup
-- =============================================================================
-- Purpose:
--   Django connects to Supabase PostgreSQL via the privileged `postgres` role
--   (which bypasses RLS by default). Enabling RLS on every table in `public`
--   ensures Supabase's public PostgREST API (`anon` and `authenticated` keys)
--   cannot read or modify application data directly.
--
-- Usage:
--   Run this in Supabase SQL Editor (or via supabase_mcp execute_sql) AFTER
--   running `python manage.py migrate` against Supabase PostgreSQL.
-- =============================================================================

DO $$
DECLARE
    tbl text;
    target_tables text[] := ARRAY[
        'authentication_user',
        'authentication_user_groups',
        'authentication_user_user_permissions',
        'authentication_otprecord',
        'customers_customerprofile',
        'customers_message',
        'employees_employeeprofile',
        'jobs_job',
        'jobs_shopprofile',
        'repairs_repairtimeline',
        'invoices_invoice',
        'notifications_notification',
        'django_migrations',
        'django_content_type',
        'django_admin_log',
        'django_session',
        'auth_group',
        'auth_permission',
        'auth_group_permissions'
    ];
BEGIN
    FOREACH tbl IN ARRAY target_tables LOOP
        IF EXISTS (
            SELECT 1
            FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name = tbl
        ) THEN
            EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY;', tbl);
            EXECUTE format('REVOKE ALL ON TABLE public.%I FROM anon, authenticated;', tbl);
        END IF;
    END LOOP;
END $$;
