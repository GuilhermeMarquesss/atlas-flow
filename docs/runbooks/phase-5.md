# Fase 5 — Recuperação e observabilidade

## Atualização local

Faça a atualização sem novos envios. Preserve .env e os volumes. Exporte primeiro eventuais edições locais que queira manter. O instalador substitui os IDs do Atlas. Em instalação nova, use o roteiro principal do README, sem --replace.

```powershell
python scripts/setup.py
docker compose up -d --build --wait --wait-timeout 240
docker compose run --rm --no-deps migrate
python scripts/import_workflows.py --replace
docker compose ps
```

A migração 005 exige que os novos 03 e 05 sejam instalados em conjunto. A ordem completa de publicação é 07, 06, 05, 04, 03, 02, 01 e 08. No editor, mantenha os [vínculos anteriores](phase-4.md) e selecione 07 como fluxo de erro dos demais. Não selecione 07 como seu próprio tratamento de falhas.

| JSON | Entradas, credenciais e saídas |
|---|---|
| 03-purchase-validation | Um request_id. Atlas Compras reserva CHECK e relê dados. Atlas ERP consulta cadastro e saldo. Somente uma resposta válida permite aplicar a política e encaminhar a 05. |
| 05-erp-integration | Um request_id com decision APPROVED. Atlas Compras reserva ORDER. Atlas ERP consulta o pedido antes de emitir. Retorna um pedido confirmado ou encerra a tentativa sem saída. |
| 07-error-handler | Error Trigger de falha inesperada. Atlas Compras registra IDs técnicos em automation_errors. Atlas Mailpit avisa operacao@atlas.test. Respostas HTTP tratadas pela fila ficam em retry_history. |
| 08-recovery | Agendamento a cada 5 segundos. Atlas Compras identifica reservas expiradas e escolhe um trabalho por ciclo. CHECK chama 03. ORDER chama 05. MAIL consulta o Mailpit interno por UUID e registra a conclusão ou a necessidade de revisão. Sem credenciais HTTP para o Mailpit local. |

A chave externa corresponde ao par source e external_id. O UUID persistido para esse par identifica a solicitação no endpoint GET /purchase-orders/by-request/{id}. Somente um 404 dessa consulta libera POST com a chave estável atlas-{UUID}. Falha de rede na consulta não autoriza emissão. A API continua responsável pela transação, saldo, fornecedor e unicidade. O retorno 200 é confrontado com o ID do pedido no banco compartilhado do ERP fictício.

## Acompanhar

```powershell
docker compose exec -T db psql -U postgres -d purchases -c "SELECT operation,state,count(*),min(next_run_at) FROM retry_jobs GROUP BY operation,state ORDER BY 1,2"
docker compose exec -T db psql -U postgres -d purchases -c "SELECT * FROM recovery_review ORDER BY updated_at"
docker compose exec -T db psql -U postgres -d purchases -c "SELECT j.request_id,j.operation,h.* FROM retry_history h JOIN retry_jobs j ON j.id=h.job_id ORDER BY event_time DESC LIMIT 30"
docker compose exec -T db psql -U postgres -d purchases -c "SELECT * FROM automation_errors ORDER BY created_at DESC LIMIT 10"
```

READY indica disponibilidade, RUNNING identifica uma reserva válida por 90 segundos, WAITING aguarda o próximo horário, DONE indica confirmação e REVIEW requer análise. A fila é independente do estado de negócio. Uma falha pode deixar a compra em RECEIVED ou APPROVED. O trabalho usa o ID da execução como proprietário para ignorar conclusões atrasadas.

Uma execução inicial e até duas novas tentativas por ciclo de revisão. Esperas mínimas de 5 e 10 segundos, acrescidas do intervalo de consulta e de eventuais filas. Falhas de transporte e HTTP 408, 425, 429, 500, 502, 503 e 504 permitem nova tentativa. Outros erros, como 409 ou 422, não recebem retry automático. O último erro de emissão consulta também a existência do pedido confirmado no banco antes de abrir revisão.

O agendador alcança registros de webhook sem trabalho inicial após 210 segundos em RECEIVED ou 45 segundos em APPROVED. Sem análise documental confirmada, decide_checked impede aprovação automática. Não há reconstrução de anexos. O envio de e-mail reservado e sem confirmação após 90 segundos é pesquisado por UUID do evento. Um único resultado confirma a entrega local. Uma consulta sem resultado ou com múltiplos resultados exige revisão. O fluxo não reenvia automaticamente uma mensagem ambígua.

## Intervenção manual

1. Identifique o trabalho em recovery_review. Compare o UUID, o ID externo e o histórico. Verifique a saúde dos serviços e os logs técnicos, sem compartilhar credenciais ou corpos completos.
2. Para ORDER consulte o ERP com a credencial de integração e confira purchase_orders. Para CHECK confira fornecedor e orçamento. Para MAIL pesquise o UUID do evento no [Mailpit](http://localhost:8025). Uma caixa vazia após reinício não comprova falha no envio.
3. Corrija a causa. Não edite o status da compra nem invente uma nova chave. Para liberar um novo ciclo use o UUID da coluna id da fila e uma referência de revisão sem dados pessoais.

```powershell
docker compose exec db psql -U postgres -d purchases
```

```sql
SELECT requeue_review('UUID_DO_TRABALHO'::uuid,'REV-001');
```

A operação exige acesso administrativo, retorna verdadeiro apenas ao mover REVIEW para READY e registra MANUAL_REQUEUE. Para MAIL ela repete somente a pesquisa. Caso não seja possível comprovar entrega, mantenha o caso em revisão. Confirme o desfecho no histórico, no saldo e nas notificações. Não há garantia de entrega SMTP exatamente uma vez.

## Reproduzir os testes

```powershell
python tests/integration/clean_install.py
python scripts/benchmark.py --count 20 --workers 4
```

A instalação temporária usa bancos novos, não usa o modelo e inclui o middleware de teste apenas na cópia temporária do ERP. A resposta de emissão é atrasada 12 segundos após o commit, acima do timeout de 8 segundos. A suíte também simula conflito, perda de confirmação do SMTP, indisponibilidade real do contêiner do ERP e reinício do n8n temporário. O projeto principal fica separado.

A carga usa IDs novos, sem anexos e com um centavo por pedido em LAB. Não execute em paralelo com outros testes de saldo. O script mede o tempo de ida e volta até HTTP 202 com relógio monotônico e o intervalo de created_at até updated_at em COMPLETED no PostgreSQL. Os percentis usam a posição inteira imediatamente superior ao produto entre fração e tamanho da amostra. O denominador do sucesso é o total solicitado. A entrega SMTP é contada separadamente. O script aguarda até 120 segundos depois dos envios para conferir as confirmações e retorna código não zero em caso de divergência.

## Avaliação de escala

A [edição Community](https://docs.n8n.io/hosting/community-edition-features/) inclui o modo de fila. Segundo o [guia do n8n](https://docs.n8n.io/hosting/scaling/queue-mode/), o processo principal e os workers devem compartilhar PostgreSQL e chave de criptografia e usar Redis para distribuir execuções. O armazenamento de binários precisa ser acessível a todos os processos. Para o PDF do fluxo 02, o candidato é o armazenamento em banco, com teste de leitura por outro worker.

O projeto mantém a execução regular em uma máquina. A amostra curta não estabelece saturação nem justifica acrescentar consumo permanente ao Ollama e aos cinco serviços. Redis e worker não foram habilitados ou ensaiados. Antes de ativar um perfil de escala, valide a configuração de binários na versão fixada, CPU e memória sob inferência simultânea, concorrência e retomada após falha. Não há garantia de alta disponibilidade.

## Medição em 28/12/2026

Uma execução de aquecimento foi excluída da amostra. Início do lote LOAD-62e230938ff9450ea55c8e87c650c17f- às 12h23min40s UTC. Windows, Python 3.12.6, Docker Engine 25.0.3 com 12 CPUs lógicas e 8.272.470.016 bytes de memória disponível ao Docker, n8n 3.7.6 em modo regular, PostgreSQL 17.6. Instância temporária removida antes da medição. Ollama ligado sem inferência na carga.

| Intervalo medido | p50 | p95 |
|---|---:|---:|
| Cliente até HTTP 202 | 740,14 ms | 1.134,77 ms |
| Registro até COMPLETED | 1.596,06 ms | 2.149,55 ms |

Com quatro envios concorrentes, 20 de 20 solicitações receberam 202, geraram pedidos concluídos e tiveram confirmação de envio local. Sucesso observado de 100% neste lote. Os intervalos se sobrepõem e não devem ser somados. A segunda linha termina na gravação do estado da compra e não inclui a espera do SMTP. Esta amostra não mede capacidade máxima, disponibilidade contínua, revisão humana ou inferência.