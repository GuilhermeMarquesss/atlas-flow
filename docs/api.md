# Contratos HTTP

## Ingestão

POST http://127.0.0.1:5678/webhook/atlas/requests exige X-Atlas-Key com o conteúdo de WEBHOOK_TOKEN e application/json. A [solicitação de exemplo](../fixtures/requests/low-risk.json) traz os campos obrigatórios. Use centavos em BRL e de 1 a 50 itens com SKU único. O registro ignora a ordem das propriedades de objetos, mas preserva a ordem dos itens. A origem é webhook. O par origem e ID externo determina a chave lógica.

O campo opcional document aceita format e content nos [formatos documentados](runbooks/phase-3.md). Alterar ou remover o anexo em um reenvio também gera conflito. O gateway limita o corpo a 1 MiB, a solicitação normalizada sem o anexo a 32 KiB e o conteúdo do anexo a 65.536 bytes. O registro retorna 202 com request_id e status, 409 para conflito ou 422 para estrutura inválida. Consulte o [contrato de campos](runbooks/phase-2.md).

## ERP fictício

Base local http://127.0.0.1:8000. O n8n usa http://erp:8000. GET /health é público. Use Authorization Bearer com ERP_TOKEN para as consultas e a emissão. A rota de aprovação exige a chave individual. O UUID nas rotas é o request_id interno devolvido na ingestão.

| Método e rota | Resultado |
|---|---|
| GET /suppliers/S1 | Identificação, nome e indicador active |
| GET /budgets/TI | Departamento e balance_cents em BRL |
| GET /requests/{id} | UUID interno, referência externa, estado e versão |
| POST /approvals/{request_id} | Decisão, justificativa e versão esperada conforme o [guia de revisão](runbooks/phase-4.md) |
| POST /purchase-orders | Pedido com id, request_id, total_cents e created_at |
| GET /purchase-orders/by-request/{id} | Reconciliação pelo UUID da solicitação |

O ERP exige tamanho conhecido e limita o corpo a 1.024 bytes. Para emitir, o fluxo 05 envia application/json e Idempotency-Key estável, de 1 a 128 caracteres alfanuméricos ASCII ou ponto, hífen, dois-pontos e sublinhado. Corpo fictício da primeira fixture da API, reservado para os testes com a chave demo-1.

```json
{"request_id":"00000000-0000-4000-8000-000000000001"}
```

A mesma chave e solicitação retornam 200 com o mesmo pedido. Trocar apenas um dos dois retorna 409. Em caso de timeout consulte o pedido antes de repetir. Outros códigos incluem 401 para acesso negado, 404 para ausência, 409 para bloqueio de negócio, 413 para tamanho inválido, 422 para dados inválidos e 503 para falha de banco.

## Conferir o estado no PowerShell

Depois de enviar a compra pelo exemplo do README, consulte seu UUID sem imprimir a chave.

```powershell
$token = (Get-Content .env | Where-Object { $_ -like 'ERP_TOKEN=*' }) -replace '^ERP_TOKEN=', ''
Invoke-RestMethod -Uri "http://127.0.0.1:8000/requests/$($receipt.request_id)" -Headers @{Authorization="Bearer $token"}
Remove-Variable token
```
