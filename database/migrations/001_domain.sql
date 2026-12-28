CREATE TYPE request_status AS ENUM ('RECEIVED','VALIDATING','PENDING_APPROVAL','APPROVED',
    'REJECTED','PROCESSING','COMPLETED','FAILED');
CREATE TABLE suppliers (
    id text PRIMARY KEY, name text NOT NULL, active boolean NOT NULL
);
CREATE TABLE budgets (
    department text PRIMARY KEY, balance_cents bigint NOT NULL CHECK (balance_cents >= 0)
);
CREATE TABLE purchase_requests (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source text NOT NULL, external_id text NOT NULL, payload_hash text NOT NULL,
    requester text NOT NULL, department text NOT NULL REFERENCES budgets,
    supplier_id text NOT NULL REFERENCES suppliers,
    currency text NOT NULL DEFAULT 'BRL' CHECK (currency='BRL'),
    status request_status NOT NULL DEFAULT 'RECEIVED',
    version int NOT NULL DEFAULT 1 CHECK (version > 0),
    created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(source, external_id)
);
CREATE TABLE purchase_items (
    request_id uuid REFERENCES purchase_requests, sku text,
    quantity int NOT NULL CHECK (quantity > 0),
    unit_cents int NOT NULL CHECK (unit_cents > 0),
    PRIMARY KEY(request_id, sku)
);
CREATE TABLE approvals (
    request_id uuid REFERENCES purchase_requests, version int,
    actor text NOT NULL, decision text CHECK (decision IN ('APPROVED','REJECTED')),
    justification text, expires_at timestamptz NOT NULL, decided_at timestamptz,
    PRIMARY KEY(request_id, version)
);
CREATE TABLE purchase_orders (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id uuid NOT NULL UNIQUE REFERENCES purchase_requests,
    idempotency_key text NOT NULL UNIQUE, total_cents bigint NOT NULL CHECK (total_cents > 0),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE execution_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(), correlation_id uuid NOT NULL REFERENCES purchase_requests,
    workflow text NOT NULL, execution_id text NOT NULL, created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    status request_status NOT NULL, duration_ms bigint NOT NULL CHECK (duration_ms >= 0), error_code text
);
CREATE TABLE retry_jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(), request_id uuid NOT NULL REFERENCES purchase_requests,
    attempts int NOT NULL DEFAULT 0 CHECK (attempts >= 0), next_run_at timestamptz, error_code text
);
GRANT SELECT ON suppliers, budgets, purchase_requests, purchase_items, purchase_orders TO erp;
GRANT UPDATE(balance_cents) ON budgets TO erp;
GRANT UPDATE(status,version,updated_at) ON purchase_requests TO erp;
GRANT INSERT ON purchase_orders, execution_events TO erp;

-- Bloqueio compartilhado sem conceder alteração do cadastro à API.
CREATE FUNCTION public.active_supplier(ref text) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
    SELECT active FROM public.suppliers WHERE id=ref FOR SHARE
$$;
REVOKE ALL ON FUNCTION active_supplier(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION active_supplier(text) TO erp;
