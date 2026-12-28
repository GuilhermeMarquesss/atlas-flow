> Histórico da fase 4. A instalação atual publica também 08 ao final. Consulte o [README](../../README.md).

# Fase 4 — Aprovação humana e notificações

## Instalação

Para instalação nova siga o README. Para atualizar a fase 3 em uma janela sem envios, execute na raiz do projeto.

```powershell
python scripts/setup.py
docker compose up -d --build --wait --wait-timeout 240
docker compose run --rm --no-deps migrate
python scripts/import_workflows.py --approval-only --replace
```

O setup acrescenta APPROVER_ANA_TOKEN e APPROVER_BRUNO_TOKEN no .env sem substituir valores presentes. O ERP exige chaves diferentes da chave de integração e entre si. As duas identidades locais são fictícias. Quem tem acesso ao .env pode representar ambas. Em ambiente compartilhado seria necessário um provedor de identidade e isolamento de segredos por usuário.

O importador recria o contêiner n8n mantendo o volume. --approval-only atualiza somente 06, 04 e a credencial SMTP. Use --replace após salvar alterações locais do editor. A importação completa publica 07, 06, 05, 04, 03, 02 e 01. Para importação manual, mantenha os vínculos anteriores e siga a tabela.

| Arquivo | Configuração e contrato |
|---|---|
| 06-notifications.json | Agendamento a cada 10 segundos. Atlas Compras chama take_mail com ID da execução. Cada item possui UUID do evento e da compra, versão, tipo, prazo, fornecedor, departamento e total em centavos. Atlas Mailpit usa SMTP mailpit na porta 1025, sem usuário, senha, SSL ou STARTTLS na rede Docker. confirm_mail grava a confirmação do evento. Vincule o fluxo de erro 07. |
| 04-human-approval.json | Agendamento a cada 10 segundos. Atlas Compras chama poll_reviews com ID da execução. Expira até 50 pendências e encaminha no máximo uma aprovação humana por rodada para 05 com request_id e decision. Vincule 05 e o fluxo de erro 07. Uma rodada sem registro termina sem emissão. |

As chaves dos aprovadores ficam fora do n8n. A origem autenticada do webhook é responsável por informar o identificador correto de requester. Para as identidades de teste use ana ou bruno. A comparação ignora caixa e espaços nas extremidades. Nomes alternativos não são resolvidos por diretório corporativo.

## Demonstração no PowerShell

Envie uma compra acima do limite e abra o [Mailpit](http://localhost:8025). O exemplo usa o orçamento fictício LAB e dispensa modelo de IA.

```powershell
$key = (Get-Content .env | Where-Object { $_ -like 'WEBHOOK_TOKEN=*' }) -replace '^WEBHOOK_TOKEN=', ''
$body = Get-Content -Raw -Encoding utf8 fixtures/requests/low-risk.json | ConvertFrom-Json
$body.external_id = [guid]::NewGuid().ToString()
$body.requester = 'ana'
$body.department = 'LAB'
$body.items[0].unit_cents = 125000
$receipt = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:5678/webhook/atlas/requests -Headers @{'X-Atlas-Key'=$key} -ContentType 'application/json' -Body ($body | ConvertTo-Json -Depth 6)
Remove-Variable key
$receipt
```

Localize o UUID no assunto da mensagem de revisão. Confira a versão, o valor e o prazo. Se a versão for 3, execute apenas uma das opções abaixo. Para experimentar a outra, envie uma nova compra.

```powershell
python scripts/review.py bruno $receipt.request_id 3 aprovar "Material conferido"
python scripts/review.py bruno $receipt.request_id 3 rejeitar "Compra não prevista"
```

A aprovação é registrada antes da emissão. Aguarde os ciclos de 04 e 06 para ver o resultado. O Mailpit captura mensagens de revisão em aprovadores@atlas.test e de encerramento em solicitantes@atlas.test. Essas caixas são coletivas e fictícias. Não há envio externo. O banco preserva o histórico dos eventos mesmo quando mensagens do Mailpit são descartadas.

## Contrato de decisão

POST /approvals/{request_id} no ERP local exige Authorization Bearer com a chave individual. O UUID interno está na URL. O ator é determinado exclusivamente pela chave. O corpo aceita apenas estes campos.

```json
{
  "expected_version": 3,
  "decision": "APPROVED",
  "justification": "Material conferido"
}
```

Também é aceita a decisão REJECTED. Justificativa obrigatória de 1 a 240 caracteres sem controles. Limite HTTP do ERP de 1.024 bytes. Nunca envie segredos na justificativa. A consulta GET /requests/{id} continua exclusiva da integração com ERP_TOKEN.

| HTTP | Resultado |
|---|---|
| 200 | A decisão foi gravada e a versão avançou. |
| 401 ou 403 | Credencial ausente ou inválida, ou tentativa de decidir a própria solicitação. |
| 404 | UUID inexistente. |
| 409 | Versão antiga, repetição, decisão concorrente já concluída ou impedimento de fornecedor ou saldo. |
| 410 | A tentativa detectou o prazo vencido e gravou a rejeição. Após o encerramento pelo agendador, o retorno é 409. |
| 422 | Contrato inválido, inclusive tentativa de enviar o ator no corpo. |

O prazo padrão é de 1.440 minutos. Ajuste automation_policy.approval_minutes no banco purchases entre 1 e 43.200 antes de criar novos casos. A migração atribui prazo novo às solicitações já pendentes, sem reenviar conclusões históricas. Uma expiração grava REJECTED, ator system e evento EXPIRED. Bloqueio ou saldo insuficiente não podem ser ignorados por decisão humana.

## Verificação

```powershell
python tests/integration/test_approval.py
python tests/integration/clean_install.py
docker compose exec -T db psql -U postgres -d purchases -c "SELECT request_id, version, actor, decision, expires_at, decided_at, dispatched_at FROM approvals ORDER BY expires_at DESC LIMIT 10"
docker compose exec -T db psql -U postgres -d purchases -c "SELECT kind, count(*), count(sent_at) FROM notification_events GROUP BY kind"
```

A suíte de aprovação cria solicitações novas, consome R$ 3.000 fictícios de LAB por rodada e antecipa os prazos somente dos próprios casos de expiração. A instalação temporária usa a porta 18025 para Mailpit e não exige Ollama. Em caso de falha confira automation_errors e compare os registros de envio e emissão antes de qualquer intervenção. Eventos reservados sem confirmação exigem análise. A recuperação automática é escopo da fase 5.
