INSERT INTO suppliers VALUES ('S1','Papelaria Aurora Fictícia',true), ('S2','Oficina Lunar Fictícia',false);
INSERT INTO budgets VALUES ('TI',500000), ('RH',100);
WITH demo AS (
    SELECT n, ('00000000-0000-4000-8000-' || lpad(n::text,12,'0'))::uuid AS id,
           CASE WHEN n=3 THEN 'S2' ELSE 'S1' END AS supplier,
           CASE WHEN n=4 THEN 'RH' ELSE 'TI' END AS dept,
           CASE WHEN n=2 THEN 125000 ELSE 25000 END AS price
    FROM generate_series(1,5) AS n
), requests AS (
    INSERT INTO purchase_requests(id,source,external_id,payload_hash,requester,department,supplier_id,status)
    SELECT id,'demo','REQ-'||n,encode(sha256(convert_to(concat_ws('|',n,supplier,dept,price,'Ana','BRL','KIT',2),'UTF8')),'hex'),
        'Ana',dept,supplier, CASE WHEN n=2 THEN 'PENDING_APPROVAL' ELSE 'APPROVED' END::request_status
    FROM demo RETURNING id
)
INSERT INTO purchase_items SELECT id,'KIT',2,price FROM demo JOIN requests USING(id);
