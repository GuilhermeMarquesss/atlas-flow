INSERT INTO budgets VALUES ('OPS', 1000000);
CREATE TABLE automation_policy (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    limit_cents integer NOT NULL CHECK (limit_cents >= 0)
);
INSERT INTO automation_policy(limit_cents) VALUES (100000);
CREATE TABLE automation_errors (
    workflow text NOT NULL, execution_id text NOT NULL,
    created_at timestamptz DEFAULT now(), PRIMARY KEY(workflow, execution_id)
);
GRANT INSERT ON automation_errors TO intake;

CREATE FUNCTION register_request(payload jsonb, run_id text)
RETURNS TABLE(code int, request_id uuid, status_text text, fresh boolean,
              department_code text, supplier_code text, total_cents bigint, limit_cents int)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE
    item jsonb;
    fingerprint text;
    prior purchase_requests%ROWTYPE;
    started timestamptz := clock_timestamp();
BEGIN
    code := 422;
    fresh := false;
    status_text := 'INVALID';
    IF jsonb_typeof(payload) IS DISTINCT FROM 'object' OR octet_length(payload::text)>32768 THEN
        RETURN NEXT; RETURN;
    END IF;
    IF NOT (payload ?& ARRAY['external_id','requester','department','supplier_id','currency','items'])
        OR payload - ARRAY['external_id','requester','department','supplier_id','currency','items'] <> '{}'
        OR jsonb_typeof(payload->'external_id') <> 'string'
        OR payload->>'external_id' !~ '^[A-Za-z0-9_-]{1,64}$'
        OR jsonb_typeof(payload->'requester') <> 'string'
        OR length(btrim(payload->>'requester')) NOT BETWEEN 1 AND 100
        OR payload->>'requester' ~ '[[:cntrl:]]'
        OR jsonb_typeof(payload->'department') <> 'string'
        OR jsonb_typeof(payload->'supplier_id') <> 'string'
        OR payload->>'department' !~ '^[A-Za-z0-9_-]{1,32}$'
        OR payload->>'supplier_id' !~ '^[A-Za-z0-9_-]{1,32}$'
        OR payload->>'currency' IS DISTINCT FROM 'BRL'
        OR jsonb_typeof(payload->'items') <> 'array' THEN
        RETURN NEXT; RETURN;
    END IF;
    IF jsonb_array_length(payload->'items') NOT BETWEEN 1 AND 50 THEN
        RETURN NEXT; RETURN;
    END IF;
    FOR item IN SELECT value FROM jsonb_array_elements(payload->'items') LOOP
        IF jsonb_typeof(item) <> 'object' THEN RETURN NEXT; RETURN; END IF;
        IF NOT (item ?& ARRAY['sku','quantity','unit_cents'])
            OR item - ARRAY['sku','quantity','unit_cents'] <> '{}'
            OR jsonb_typeof(item->'sku') <> 'string'
            OR item->>'sku' !~ '^[A-Za-z0-9_-]{1,64}$'
            OR jsonb_typeof(item->'quantity') <> 'number'
            OR item->>'quantity' !~ '^[1-9][0-9]{0,4}$'
            OR jsonb_typeof(item->'unit_cents') <> 'number'
            OR item->>'unit_cents' !~ '^[1-9][0-9]{0,8}$' THEN
            RETURN NEXT; RETURN;
        END IF;
    END LOOP;
    IF EXISTS (SELECT FROM jsonb_array_elements(payload->'items') x GROUP BY x->>'sku' HAVING count(*)>1)
        OR NOT EXISTS (SELECT FROM suppliers WHERE id=payload->>'supplier_id')
        OR NOT EXISTS (SELECT FROM budgets WHERE department=payload->>'department') THEN
        RETURN NEXT; RETURN;
    END IF;

    fingerprint := encode(sha256(convert_to(payload::text,'UTF8')),'hex');
    INSERT INTO purchase_requests(source, external_id, payload_hash, requester, department, supplier_id)
    VALUES ('webhook',payload->>'external_id',fingerprint,payload->>'requester',
            payload->>'department',payload->>'supplier_id')
    ON CONFLICT(source,external_id) DO NOTHING RETURNING id INTO request_id;
    code := 202;
    IF request_id IS NULL THEN
        SELECT * INTO STRICT prior FROM purchase_requests
        WHERE source='webhook' AND external_id=payload->>'external_id';
        IF prior.payload_hash <> fingerprint THEN
            code := 409; status_text := 'CONFLICT';
        ELSE
            request_id := prior.id; status_text := prior.status::text;
        END IF;
        RETURN NEXT; RETURN;
    END IF;

    fresh := true;
    status_text := 'RECEIVED';
    department_code := payload->>'department';
    supplier_code := payload->>'supplier_id';
    INSERT INTO purchase_items(request_id,sku,quantity,unit_cents)
    SELECT request_id, i.sku, i.quantity, i.unit_cents
    FROM jsonb_to_recordset(payload->'items') AS i(sku text,quantity int,unit_cents int);
    SELECT sum(i.quantity::bigint*i.unit_cents) INTO total_cents
    FROM purchase_items i WHERE i.request_id=(SELECT r.id FROM purchase_requests r WHERE r.source='webhook' AND r.external_id=payload->>'external_id');
    SELECT p.limit_cents INTO STRICT limit_cents FROM automation_policy p;
    INSERT INTO execution_events(correlation_id,workflow,execution_id,status,duration_ms)
    VALUES(request_id,'01-ingestion',run_id,'RECEIVED',
           floor(extract(epoch FROM clock_timestamp()-started)*1000));
    RETURN NEXT;
END $$;

CREATE FUNCTION decide_request(ref uuid, run_id text, eligible boolean, started_ms bigint)
RETURNS TABLE(request_id uuid, decision text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE
    target request_status;
BEGIN
    UPDATE purchase_requests SET status='VALIDATING',version=2,updated_at=clock_timestamp()
    WHERE id=ref AND source='webhook' AND version=1 AND status='RECEIVED';
    IF NOT FOUND THEN RAISE EXCEPTION 'Transição inválida'; END IF;
    INSERT INTO execution_events(correlation_id,workflow,execution_id,status,duration_ms)
    VALUES(ref,'03-purchase-validation',run_id,'VALIDATING',
           greatest(0, floor(extract(epoch FROM clock_timestamp())*1000)-started_ms));

    -- Confere novamente os valores persistidos antes da aprovação.
    SELECT CASE WHEN eligible AND s.active AND t.amount <= least(b.balance_cents,p.limit_cents)
                THEN 'APPROVED' ELSE 'PENDING_APPROVAL' END::request_status INTO STRICT target
    FROM purchase_requests r JOIN suppliers s ON r.supplier_id=s.id
    JOIN budgets b ON r.department=b.department CROSS JOIN automation_policy p
    CROSS JOIN LATERAL (SELECT sum(i.quantity::bigint*i.unit_cents) AS amount
                        FROM purchase_items i WHERE i.request_id=r.id) t
    WHERE r.id=ref;
    UPDATE purchase_requests SET status=target,version=3,updated_at=clock_timestamp()
    WHERE id=ref AND version=2 AND status='VALIDATING';
    IF NOT FOUND THEN RAISE EXCEPTION 'Versão inválida'; END IF;
    INSERT INTO execution_events(correlation_id,workflow,execution_id,status,duration_ms)
    VALUES(ref,'03-purchase-validation',run_id,target,
           greatest(0, floor(extract(epoch FROM clock_timestamp())*1000)-started_ms));
    RETURN QUERY SELECT ref,target::text;
END $$;
REVOKE ALL ON FUNCTION register_request(jsonb,text), decide_request(uuid,text,boolean,bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION register_request(jsonb,text), decide_request(uuid,text,boolean,bigint) TO intake;
