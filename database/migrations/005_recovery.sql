-- A operação e o evento identificam o trabalho. O token da execução cerca respostas atrasadas.
ALTER TABLE retry_jobs
    ADD COLUMN operation text NOT NULL DEFAULT 'ORDER' CHECK (operation IN ('CHECK','ORDER','MAIL')),
    ADD COLUMN target uuid,
    ADD COLUMN state text NOT NULL DEFAULT 'READY' CHECK (state IN ('READY','RUNNING','WAITING','DONE','REVIEW')),
    ADD COLUMN owner_id text,
    ADD COLUMN updated_at timestamptz NOT NULL DEFAULT now();
UPDATE retry_jobs SET target=request_id;
ALTER TABLE retry_jobs ALTER COLUMN target SET NOT NULL;
ALTER TABLE retry_jobs ADD UNIQUE (operation,target);
CREATE INDEX retry_due ON retry_jobs(next_run_at) WHERE state IN ('READY','WAITING','RUNNING');
CREATE TABLE retry_history (
    job_id uuid NOT NULL REFERENCES retry_jobs,
    event_time timestamptz NOT NULL DEFAULT clock_timestamp(),
    execution_id text NOT NULL, attempt int NOT NULL, outcome text NOT NULL,
    duration_ms bigint NOT NULL CHECK (duration_ms>=0)
);
CREATE INDEX retry_history_job ON retry_history(job_id,event_time);

CREATE FUNCTION claim_operation(ref uuid, op text, run_id text)
RETURNS TABLE(request_id uuid,external_id text,supplier_code text,department_code text,
              total_cents numeric,limit_cents int,started_ms bigint,attempt int)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE
    r purchase_requests%ROWTYPE;
    j retry_jobs%ROWTYPE;
BEGIN
    IF op NOT IN ('CHECK','ORDER') THEN RETURN; END IF;
    SELECT * INTO r FROM purchase_requests WHERE id=ref FOR UPDATE;
    IF NOT FOUND OR (op='CHECK' AND r.status<>'RECEIVED') OR
       (op='ORDER' AND r.status NOT IN ('APPROVED','COMPLETED')) THEN RETURN; END IF;
    INSERT INTO retry_jobs(request_id,operation,target,next_run_at)
        VALUES(ref,op,ref,now()) ON CONFLICT DO NOTHING;
    UPDATE retry_jobs SET state='RUNNING',owner_id=run_id,attempts=attempts+1,
        updated_at=clock_timestamp(),next_run_at=clock_timestamp()+interval '90 seconds'
    WHERE operation=op AND target=ref AND state IN ('READY','WAITING')
        AND next_run_at<=clock_timestamp() AND attempts<3 RETURNING * INTO j;
    IF NOT FOUND THEN RETURN; END IF;
    RETURN QUERY SELECT r.id,r.external_id,r.supplier_id,r.department,
        (SELECT sum(i.quantity::bigint*i.unit_cents) FROM purchase_items i WHERE i.request_id=ref),
        p.limit_cents,floor(extract(epoch FROM clock_timestamp())*1000)::bigint,j.attempts
    FROM automation_policy p;
END $$;

CREATE FUNCTION finish_operation(key_id uuid, op text, run_id text, http_code int, outcome text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE
    j retry_jobs%ROWTYPE;
    final_state text;
    label text;
BEGIN
    SELECT * INTO j FROM retry_jobs WHERE operation=op AND target=key_id
        AND state='RUNNING' AND owner_id=run_id FOR UPDATE;
    IF NOT FOUND THEN RETURN 'STALE'; END IF;
    label := CASE WHEN outcome IN ('CREATED','FOUND','VALIDATED','MAIL_FOUND','MAIL_UNKNOWN',
        'LEASE_EXPIRED','BAD_RESPONSE','COMMITTED') THEN outcome
        WHEN http_code=0 THEN 'NETWORK' ELSE 'HTTP_'||http_code::text END;
    IF label IN ('CREATED','FOUND','VALIDATED','MAIL_FOUND','COMMITTED') THEN
        final_state := 'DONE';
    ELSIF (http_code IN (0,408,425,429,500,502,503,504) OR label='LEASE_EXPIRED')
        AND j.attempts<3 THEN
        final_state := 'WAITING';
    ELSE
        final_state := 'REVIEW';
    END IF;
    -- Mesmo na última perda de resposta, um pedido local confirmado nunca deve ser reemitido.
    IF op='ORDER' AND final_state='REVIEW' AND EXISTS (
        SELECT FROM purchase_orders WHERE request_id=j.request_id
    ) THEN final_state := 'DONE'; label := 'COMMITTED'; END IF;
    UPDATE retry_jobs SET state=final_state,updated_at=clock_timestamp(),
        error_code=CASE WHEN final_state<>'DONE' THEN label END,
        next_run_at=CASE WHEN final_state='WAITING' THEN
          clock_timestamp()+make_interval(secs=>5*(2^(j.attempts-1))) END
    WHERE id=j.id;
    INSERT INTO retry_history(job_id,execution_id,attempt,outcome,duration_ms)
    VALUES(j.id,run_id,j.attempts,label,greatest(0,floor(extract(epoch FROM clock_timestamp()-j.updated_at)*1000)));
    RETURN final_state;
END $$;

CREATE FUNCTION complete_check(ref uuid, run_id text, code int, eligible boolean, started_ms bigint)
RETURNS TABLE(request_id uuid,decision text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
BEGIN
    IF code<>200 THEN
        PERFORM finish_operation(ref,'CHECK',run_id,code,'HTTP');
        RETURN;
    END IF;
    IF finish_operation(ref,'CHECK',run_id,200,'VALIDATED')='DONE' THEN
        RETURN QUERY SELECT * FROM decide_checked(ref,run_id,eligible,started_ms);
    END IF;
END $$;

CREATE FUNCTION complete_order(ref uuid, run_id text, code int, order_id text, lookup boolean)
RETURNS TABLE(request_id uuid,id uuid,total_cents bigint,created_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE
    existing purchase_orders%ROWTYPE;
BEGIN
    SELECT * INTO existing FROM purchase_orders o WHERE o.request_id=ref;
    IF code=200 AND existing.id::text=order_id THEN
        IF finish_operation(ref,'ORDER',run_id,200,CASE WHEN lookup THEN 'FOUND' ELSE 'CREATED' END)='DONE' THEN
            RETURN QUERY SELECT ref,existing.id,existing.total_cents,existing.created_at;
        END IF;
    ELSE
        PERFORM finish_operation(ref,'ORDER',run_id,code,CASE WHEN code=200 THEN 'BAD_RESPONSE' ELSE 'HTTP' END);
    END IF;
END $$;

CREATE FUNCTION next_recovery(run_id text)
RETURNS TABLE(request_id uuid,operation text,event_id uuid,decision text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE
    j retry_jobs%ROWTYPE;
BEGIN
    -- Não tocar nas solicitações pré-aprovadas de demonstração nem em anexos ainda em análise.
    INSERT INTO retry_jobs(request_id,operation,target,next_run_at)
    SELECT r.id,CASE WHEN r.status='RECEIVED' THEN 'CHECK' ELSE 'ORDER' END,r.id,now()
    FROM purchase_requests r WHERE r.source='webhook' AND
        ((r.status='RECEIVED' AND r.updated_at<now()-interval '210 seconds') OR
         (r.status='APPROVED' AND r.updated_at<now()-interval '45 seconds'))
    ON CONFLICT DO NOTHING;
    INSERT INTO retry_jobs(request_id,operation,target,next_run_at)
    SELECT e.request_id,'MAIL',e.id,now() FROM notification_events e
    WHERE e.claimed_at<now()-interval '90 seconds' AND e.sent_at IS NULL ON CONFLICT DO NOTHING;
    FOR j IN SELECT * FROM retry_jobs t WHERE t.state='RUNNING' AND t.next_run_at<=now()
        ORDER BY t.next_run_at LIMIT 20 FOR UPDATE SKIP LOCKED
    LOOP
        PERFORM finish_operation(j.target,j.operation,j.owner_id,0,'LEASE_EXPIRED');
    END LOOP;
    SELECT * INTO j FROM retry_jobs t WHERE t.state IN ('READY','WAITING') AND t.next_run_at<=now()
        ORDER BY t.next_run_at,t.id LIMIT 1 FOR UPDATE SKIP LOCKED;
    IF NOT FOUND THEN RETURN; END IF;
    IF j.operation='MAIL' THEN
        UPDATE retry_jobs SET state='RUNNING',owner_id=run_id,attempts=attempts+1,
            updated_at=now(),next_run_at=now()+interval '90 seconds' WHERE id=j.id;
    END IF;
    RETURN QUERY SELECT j.request_id,j.operation,j.target,'APPROVED'::text;
END $$;

CREATE FUNCTION complete_mail(event_ref uuid,run_id text,code int,hits int)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE
    result text;
BEGIN
    result := finish_operation(event_ref,'MAIL',run_id,code,
        CASE WHEN code<>200 THEN 'HTTP' WHEN hits=1 THEN 'MAIL_FOUND' ELSE 'MAIL_UNKNOWN' END);
    IF result='DONE' THEN
        UPDATE notification_events SET sent_at=coalesce(sent_at,clock_timestamp()) WHERE id=event_ref;
    END IF;
    RETURN result;
END $$;

CREATE VIEW recovery_review AS
SELECT j.id,j.request_id,r.external_id,j.operation,j.target,j.attempts,j.error_code,j.updated_at
FROM retry_jobs j JOIN purchase_requests r ON r.id=j.request_id WHERE j.state='REVIEW';

CREATE FUNCTION requeue_review(job uuid, ticket text) RETURNS boolean
LANGUAGE plpgsql AS $$
DECLARE
    j retry_jobs%ROWTYPE;
BEGIN
    IF ticket IS NULL OR ticket !~ '^[A-Za-z0-9_-]{3,48}$' THEN RAISE EXCEPTION 'Informe a referência da revisão'; END IF;
    UPDATE retry_jobs SET state='READY',attempts=0,next_run_at=now(),updated_at=now(),owner_id=NULL
        WHERE id=job AND state='REVIEW' RETURNING * INTO j;
    IF NOT FOUND THEN RETURN false; END IF;
    INSERT INTO retry_history(job_id,execution_id,attempt,outcome,duration_ms)
        VALUES(job,ticket,0,'MANUAL_REQUEUE',0);
    RETURN true;
END $$;
REVOKE ALL ON FUNCTION claim_operation(uuid,text,text),finish_operation(uuid,text,text,int,text),
    complete_order(uuid,text,int,text,boolean),complete_check(uuid,text,int,boolean,bigint),
    next_recovery(text),complete_mail(uuid,text,int,int),requeue_review(uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION claim_operation(uuid,text,text),complete_order(uuid,text,int,text,boolean),
    complete_check(uuid,text,int,boolean,bigint),next_recovery(text),complete_mail(uuid,text,int,int) TO intake;
REVOKE EXECUTE ON FUNCTION decide_checked(uuid,text,boolean,bigint) FROM intake;
