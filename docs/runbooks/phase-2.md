> Histórico da fase 2. Para a ordem e os contratos atuais, use o [README](../../README.md) e o [guia de recuperação](phase-5.md).

# Operação da fase 2

## Instalação e atualização

Na raiz, com Docker Desktop em modo Linux e Python, execute os comandos abaixo. A instalação do ERP com cache local está descrita no [README](../../README.md).

```powershell
python scripts/setup.py
docker compose up -d --build --wait --wait-timeout 240
python scripts/import_workflows.py
python -m unittest discover -s tests/integration -v
```

O setup acrescenta somente variáveis ausentes. O instalador usa a CLI da versão 3.7.6 no contêiner, importa as credenciais via arquivo temporário privado em memória e publica os workflows na ordem abaixo. Ele recria o contêiner do editor, preservando os volumes. Execute em janela sem chamadas. Se o projeto já tiver IDs do Atlas, revise e guarde alterações feitas no editor antes de executar `python scripts/import_workflows.py --replace`. Esse comando substitui as definições e credenciais desses IDs, inclusive após uma importação parcial.

Para validar a partir de bancos vazios execute `python tests/integration/clean_install.py`. O teste usa um projeto temporário com portas 15678 e 18000, PostgreSQL, migração, n8n e ERP. Ele gera segredos próprios, importa os arquivos e roda a suíte. Ao terminar remove o projeto de teste e seus volumes. Na suíte atual, o Mailpit usa 18025 e a indisponibilidade do Ollama é intencional.

## Credenciais e importação manual

| Credencial | Tipo | Configuração interna |
|---|---|---|
| Atlas Compras | Postgres | db, porta 5432, banco purchases, usuário intake, senha INTAKE_PASSWORD, SSL desativado na rede local |
| Atlas ERP | Header Auth | Authorization com Bearer, espaço e o conteúdo de ERP_TOKEN |
| Atlas Entrada | Header Auth | X-Atlas-Key com WEBHOOK_TOKEN |

Para importar pela interface crie as credenciais acima. Abra cada JSON no editor, vincule as credenciais pelos nomes, ajuste as referências de subworkflow e de erro caso o editor gere novos IDs e publique cada fluxo antes do próximo. Os JSONs ficam inativos no Git. Nunca cole segredos em parâmetros de nós. Os nomes e IDs das credenciais são referências locais.

| Ordem | Arquivo | Entradas, saídas e configuração |
|---|---|---|
| 1 | 07-error-handler.json | Error Trigger recebe falhas automáticas. Grava workflow e execução em automation_errors via Atlas Compras. Sem corpo de erro, alerta ou retry. |
| 2 | 05-erp-integration.json | Recebe request_id e decision. Somente APPROVED segue ao POST com Atlas ERP e chave atlas-{request_id}. Retorna o pedido. Falhas vão para 07. |
| 3 | 03-purchase-validation.json | Recebe request_id, supplier_code, department_code, total_cents, limit_cents e started_ms. Consulta fornecedor e saldo com Atlas ERP, persiste decisão com Atlas Compras. Devolve a saída de 05 quando aprovado. Revisão encerra sem itens de saída. Falhas vão para 07. |
| 4 | 01-ingestion.json | Webhook com Atlas Entrada e registro via Atlas Compras. Responde com request_id e status. Envia somente registros novos a 03. Falhas vão para 07. |

## Envio de uma compra fictícia

Execute em PowerShell na raiz. O exemplo não imprime a chave.

```powershell
$key = (Get-Content .env | Where-Object { $_ -like 'WEBHOOK_TOKEN=*' }) -replace '^WEBHOOK_TOKEN=', ''
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:5678/webhook/atlas/requests -Headers @{'X-Atlas-Key'=$key} -ContentType 'application/json' -InFile fixtures/requests/low-risk.json
Remove-Variable key
```

O corpo deve ser um objeto JSON com external_id, requester, department, supplier_id, currency igual a BRL e items. Cada item contém sku único, quantity de 1 a 99999 e unit_cents de 1 a 999999999, ambos inteiros. Use de 1 a 50 itens. IDs e SKUs admitem letras ASCII, números, hífen e sublinhado. O gateway limita o corpo a 1 MiB e o registro aceita até 32 KiB de JSON normalizado. Fornecedor e departamento precisam existir. S1 está ativo, S2 está bloqueado, OPS tem saldo de demonstração e RH começa com 100 centavos.

- 202 indica registro persistido ou reenvio idêntico. Consulte GET /requests/{request_id} no ERP para acompanhar a conclusão.
- 409 indica o mesmo external_id com conteúdo diferente. A ordem dos itens faz parte do conteúdo.
- 422 indica estrutura, tipo ou cadastro inválido. Ausência de autenticação é recusada pelo n8n.

O limite inclusivo em centavos fica em purchases.public.automation_policy.limit_cents. Compras acima do limite, sem saldo ou com fornecedor bloqueado ficam em PENDING_APPROVAL. O estado não dispara aprovação humana nesta fase. Se o processamento falhar após o 202, consulte execution_events, automation_errors e GET /purchase-orders/by-request/{request_id} antes de intervir. Reenvios não retomam execuções interrompidas.

Os testes usam IDs reservados com prefixo ATLAS- e a política inicial. Para uma nova demonstração escolha outro external_id. Não reutilize os IDs dos testes com dados diferentes.
