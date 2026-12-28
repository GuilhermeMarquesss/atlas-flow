CREATE TABLE document_checks (
    request_id uuid PRIMARY KEY REFERENCES purchase_requests,
    fingerprint text NOT NULL,
    result text CHECK (result IN ('MATCH','INVALID_DOCUMENT','UNAVAILABLE','INVALID_OUTPUT','REVIEW')),
    category text CHECK (category IN ('papelaria','informatica','outros')),
    execution_id text,
    checked_at timestamptz
);

REVOKE EXECUTE ON FUNCTION register_request(jsonb,text) FROM intake;
CREATE FUNCTION receive_purchase(body jsonb, run_id text)
RETURNS TABLE(code int, request_id uuid, status_text text, fresh boolean,
              department_code text, supplier_code text, total_cents bigint, limit_cents int,
              attachment jsonb, expected_items jsonb)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE
    doc jsonb := body->'document';
    digest text;
    existing text;
    registered record;
BEGIN
    code := 422; fresh := false; status_text := 'INVALID';
    IF jsonb_typeof(body) IS DISTINCT FROM 'object' THEN RETURN NEXT; RETURN; END IF;
    IF doc IS NOT NULL THEN
        IF jsonb_typeof(doc) <> 'object' THEN RETURN NEXT; RETURN; END IF;
        IF doc - ARRAY['format','content'] <> '{}'
           OR NOT (doc ?& ARRAY['format','content'])
           OR jsonb_typeof(doc->'content') <> 'string'
           OR coalesce(doc->>'format','') NOT IN ('xml','pdf')
           OR octet_length(doc->>'content') NOT BETWEEN 1 AND 65536 THEN
            RETURN NEXT; RETURN;
        END IF;
        digest := encode(sha256(convert_to(doc::text,'UTF8')),'hex');
    END IF;
    SELECT * INTO STRICT registered FROM register_request(body-'document',run_id);
    code := registered.code; status_text := registered.status_text;
    IF code <> 202 THEN RETURN NEXT; RETURN; END IF;
    IF registered.fresh AND doc IS NOT NULL THEN
        INSERT INTO document_checks(request_id,fingerprint) VALUES(registered.request_id,digest);
        attachment := doc;
        expected_items := body->'items';
    ELSIF NOT registered.fresh THEN
        SELECT d.fingerprint INTO existing FROM document_checks d WHERE d.request_id=registered.request_id;
        IF existing IS DISTINCT FROM digest THEN
            code := 409; status_text := 'CONFLICT'; RETURN NEXT; RETURN;
        END IF;
    END IF;
    request_id := registered.request_id; fresh := registered.fresh;
    department_code := registered.department_code; supplier_code := registered.supplier_code;
    total_cents := registered.total_cents; limit_cents := registered.limit_cents;
    RETURN NEXT;
END $$;

CREATE FUNCTION record_check(ref uuid, outcome text, suggestion text, run_id text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
BEGIN
    UPDATE document_checks SET result=outcome,category=nullif(suggestion,''),
        execution_id=run_id, checked_at=clock_timestamp()
    WHERE request_id=ref AND result IS NULL;
    IF NOT FOUND THEN RAISE EXCEPTION 'Análise inexistente ou já concluída'; END IF;
    RETURN outcome='MATCH';
END $$;

REVOKE EXECUTE ON FUNCTION decide_request(uuid,text,boolean,bigint) FROM intake;
CREATE FUNCTION decide_checked(ref uuid, run_id text, eligible boolean, started_ms bigint)
RETURNS TABLE(request_id uuid, decision text)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
    SELECT * FROM decide_request(ref,run_id,eligible AND NOT EXISTS (
        SELECT FROM document_checks d WHERE d.request_id=ref AND d.result IS DISTINCT FROM 'MATCH'
    ),started_ms)
$$;
REVOKE ALL ON FUNCTION receive_purchase(jsonb,text), record_check(uuid,text,text,text),
    decide_checked(uuid,text,boolean,bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION receive_purchase(jsonb,text), record_check(uuid,text,text,text),
    decide_checked(uuid,text,boolean,bigint) TO intake;
