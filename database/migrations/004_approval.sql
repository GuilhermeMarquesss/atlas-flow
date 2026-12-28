ALTER TABLE automation_policy ADD COLUMN approval_minutes int NOT NULL DEFAULT 1440
    CHECK (approval_minutes BETWEEN 1 AND 43200);
INSERT INTO budgets VALUES ('LAB', 100000000);
ALTER TABLE approvals ADD COLUMN dispatched_at timestamptz;
CREATE INDEX pending_deadlines ON approvals(expires_at) WHERE decision IS NULL;

CREATE TABLE notification_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id uuid NOT NULL REFERENCES purchase_requests,
    version int NOT NULL,
    kind text NOT NULL CHECK (kind IN ('PENDING_APPROVAL','COMPLETED','REJECTED','EXPIRED')),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    claimed_at timestamptz, sent_at timestamptz, execution_id text,
    UNIQUE (request_id,version,kind)
);

CREATE FUNCTION enqueue_status() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE
    kind_name text := NEW.status::text;
BEGIN
    IF NEW.status='PENDING_APPROVAL' THEN
        INSERT INTO approvals(request_id,version,actor,expires_at)
        SELECT NEW.id,NEW.version,'pending',clock_timestamp()+make_interval(mins=>approval_minutes)
        FROM automation_policy;
    ELSIF NEW.status='REJECTED' AND EXISTS (
        SELECT FROM approvals WHERE request_id=NEW.id AND version=NEW.version-1 AND actor='system'
    ) THEN
        kind_name := 'EXPIRED';
    END IF;
    INSERT INTO notification_events(request_id,version,kind)
    VALUES (NEW.id,NEW.version,kind_name) ON CONFLICT DO NOTHING;
    RETURN NEW;
END $$;
CREATE TRIGGER on_purchase_status AFTER UPDATE OF status ON purchase_requests
FOR EACH ROW WHEN (OLD.status IS DISTINCT FROM NEW.status AND
    NEW.status IN ('PENDING_APPROVAL','COMPLETED','REJECTED')) EXECUTE FUNCTION enqueue_status();

-- O prazo dos casos anteriores começa na instalação da fase 4.
INSERT INTO approvals(request_id,version,actor,expires_at)
SELECT r.id,r.version,'pending',now()+make_interval(mins=>p.approval_minutes)
FROM purchase_requests r CROSS JOIN automation_policy p WHERE r.status='PENDING_APPROVAL'
ON CONFLICT DO NOTHING;
INSERT INTO notification_events(request_id,version,kind)
SELECT id,version,'PENDING_APPROVAL' FROM purchase_requests WHERE status='PENDING_APPROVAL';

CREATE FUNCTION resolve_review(ref uuid, expected int, reviewer text, choice text, reason text, run_id text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE
    r purchase_requests%ROWTYPE;
    deadline timestamptz;
    started timestamptz := clock_timestamp();
    action_time timestamptz;
    expired boolean;
BEGIN
    SELECT * INTO r FROM purchase_requests WHERE id=ref FOR UPDATE;
    IF NOT FOUND THEN RETURN 'MISSING'; END IF;
    IF r.status <> 'PENDING_APPROVAL' OR r.version <> expected THEN RETURN 'STALE'; END IF;
    SELECT expires_at INTO STRICT deadline FROM approvals
        WHERE request_id=ref AND version=expected AND decision IS NULL FOR UPDATE;
    IF reviewer NOT IN ('ana','bruno','system') OR reviewer IS NULL OR
       lower(btrim(r.requester))=reviewer AND reviewer<>'system' THEN RETURN 'FORBIDDEN'; END IF;
    action_time := clock_timestamp();
    expired := action_time >= deadline;
    IF expired THEN
        choice := 'REJECTED'; reviewer := 'system'; reason := 'Prazo expirado';
    ELSIF reviewer='system' OR choice NOT IN ('APPROVED','REJECTED') OR choice IS NULL
          OR coalesce(length(btrim(reason)),0) NOT BETWEEN 1 AND 240 THEN
        RETURN 'FORBIDDEN';
    ELSIF choice='APPROVED' AND (
        NOT active_supplier(r.supplier_id) OR
        (SELECT balance_cents FROM budgets WHERE department=r.department) <
        (SELECT sum(quantity::bigint*unit_cents) FROM purchase_items WHERE request_id=ref)
    ) THEN RETURN 'BLOCKED';
    END IF;
    UPDATE approvals SET decision=choice,actor=reviewer,justification=reason,decided_at=action_time
        WHERE request_id=ref AND version=expected;
    UPDATE purchase_requests SET status=choice::request_status,version=version+1,updated_at=action_time
        WHERE id=ref AND version=expected AND status='PENDING_APPROVAL';
    IF NOT FOUND THEN RAISE EXCEPTION 'Versão divergente'; END IF;
    INSERT INTO execution_events(correlation_id,workflow,execution_id,status,duration_ms,error_code)
    VALUES(ref,'04-human-approval',run_id,choice::request_status,
           greatest(0,floor(extract(epoch FROM clock_timestamp()-started)*1000)),
           CASE WHEN expired THEN 'EXPIRED' END);
    RETURN CASE WHEN expired THEN 'EXPIRED' ELSE choice END;
END $$;

CREATE FUNCTION poll_reviews(run_id text) RETURNS TABLE(request_id uuid,decision text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE
    due record;
BEGIN
    FOR due IN SELECT a.request_id,a.version FROM approvals a
        JOIN purchase_requests r ON r.id=a.request_id AND r.version=a.version
        WHERE a.decision IS NULL AND a.expires_at<=clock_timestamp()
        ORDER BY a.expires_at LIMIT 50 FOR UPDATE OF r SKIP LOCKED
    LOOP
        PERFORM resolve_review(due.request_id,due.version,'system','REJECTED','',run_id);
    END LOOP;
    RETURN QUERY
    WITH candidate AS (
        SELECT a.request_id,a.version FROM approvals a JOIN purchase_requests r ON r.id=a.request_id
        WHERE a.decision='APPROVED' AND a.dispatched_at IS NULL AND r.status='APPROVED'
          AND r.version=a.version+1 ORDER BY a.decided_at LIMIT 1 FOR UPDATE OF a SKIP LOCKED
    )
    UPDATE approvals a SET dispatched_at=clock_timestamp() FROM candidate c
    WHERE a.request_id=c.request_id AND a.version=c.version RETURNING a.request_id,a.decision;
END $$;

CREATE FUNCTION take_mail(run_id text)
RETURNS TABLE(event_id uuid,ref uuid,revision int,kind text,deadline timestamptz,
              supplier text,department text,total_cents numeric)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
    WITH queue AS (
        SELECT e.id FROM notification_events e
        WHERE e.claimed_at IS NULL ORDER BY e.created_at LIMIT 20 FOR UPDATE SKIP LOCKED
    ), claimed AS (
        UPDATE notification_events e SET claimed_at=clock_timestamp(),execution_id=run_id
        FROM queue q WHERE e.id=q.id RETURNING e.*
    )
    SELECT c.id,c.request_id,c.version,c.kind,a.expires_at,r.supplier_id,r.department,
           (SELECT sum(i.quantity::bigint*i.unit_cents) FROM purchase_items i WHERE i.request_id=r.id)
    FROM claimed c JOIN purchase_requests r ON r.id=c.request_id
    LEFT JOIN approvals a ON a.request_id=c.request_id AND a.version=c.version
    ORDER BY c.created_at
$$;
CREATE FUNCTION confirm_mail(ref uuid,run_id text) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
    UPDATE notification_events SET sent_at=clock_timestamp()
    WHERE id=ref AND execution_id=run_id AND sent_at IS NULL
$$;
REVOKE ALL ON FUNCTION enqueue_status(), resolve_review(uuid,int,text,text,text,text),
    poll_reviews(text), take_mail(text), confirm_mail(uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION resolve_review(uuid,int,text,text,text,text) TO erp;
GRANT EXECUTE ON FUNCTION poll_reviews(text),take_mail(text),confirm_mail(uuid,text) TO intake;
