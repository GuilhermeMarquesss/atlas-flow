# Atlas Flow — Intelligent Business Automation

## 1. Objetivo
Construir uma demonstração reproduzível de automação de compras corporativas com n8n. O projeto deve demonstrar integração de sistemas, regras determinísticas, IA local, aprovação humana, idempotência e recuperação de falhas. Não realizar compras reais. Usar exclusivamente dados fictícios e serviços locais. Documentação e interface em português; identificadores de código em inglês.

## 2. Stack e restrições
- n8n Community self-hosted, com versão fixada e licença documentada (não classificar como open source OSI).
- PostgreSQL: bancos separados para n8n e domínio de compras, usuários com privilégios mínimos.
- FastAPI: ERP fictício e endpoints de aprovação; não substituir a orquestração do n8n por código Python.
- Ollama: modelo local configurável, por exemplo qwen2.5:3b; validar disponibilidade e recursos da máquina.
- Mailpit: SMTP local e inspeção de notificações.
- Docker Compose; Redis e worker n8n em perfil opcional de escalabilidade, após validar compatibilidade da edição e versão.
- GitHub Actions: validação de JSON, testes da API e smoke tests locais/CI sem exigir modelo de IA.
- Nenhum serviço pago, credencial real ou dado empresarial. Não expor portas publicamente por padrão.

## 3. Arquitetura
```mermaid
flowchart TD
 A[Formulário ou webhook] --> B[n8n: ingestão]
 E[E-mail de teste via caixa IMAP local opcional] --> B
 B --> C[PostgreSQL: registro idempotente]
 C --> D[Extração PDF/XML]
 D --> F[Ollama: classificação estruturada]
 F --> G[Validação de schema e regras]
 G --> H[ERP simulado: fornecedor e orçamento]
 H --> I{Decisão determinística}
 I -->|Baixo risco| J[Criação de pedido]
 I -->|Revisão| K[Aprovação humana persistida]
 K -->|Aprovado| J
 K -->|Rejeitado| L[Notificação]
 J --> L
 B -. falha .-> M[Auditoria e recuperação]
 J -. falha .-> M
```
A aprovação não deve manter um worker ocupado: persistir estado e retomar por webhook autenticado ou workflow agendado. Mailpit não fornece IMAP; para entrada de e-mail, adicionar serviço IMAP de teste opcional ou usar fixture de mensagem no MVP.

## 4. Regras de negócio
- Solicitação contém ID externo, solicitante, departamento, fornecedor, itens, moeda BRL e valores em centavos.
- Calcular totais deterministicamente; não confiar em cálculos da IA.
- Política fictícia configurável: até R$ 1.000, fornecedor ativo, orçamento suficiente e dados válidos permitem aprovação automática. Acima disso ou com inconsistência, encaminhar para revisão. Orçamento insuficiente ou fornecedor bloqueado impede emissão até resolução explícita.
- IA apenas sugere categoria, campos extraídos e sinais de inconsistência; não autoriza pagamentos nem executa ferramentas arbitrárias.
- Estados: RECEIVED, VALIDATING, PENDING_APPROVAL, APPROVED, REJECTED, PROCESSING, COMPLETED, FAILED. Validar transições e registrar histórico. Revalidar orçamento e fornecedor na emissão.
- Aprovação humana vinculada a usuário autorizado, solicitação e versão; impedir autoaprovação e replay. Expiração configurável; expiração nunca equivale a aprovação.

## 5. Workflows exportáveis
| Arquivo | Responsabilidade |
|---|---|
| 01-ingestion.json | Webhook/formulário, validação, idempotência, resposta 202 |
| 02-document-processing.json | Extração PDF/XML, limites de tamanho, IA e validação JSON |
| 03-purchase-validation.json | Consulta ERP, regras e encaminhamento |
| 04-human-approval.json | Notificação, decisão autenticada, expiração e retomada |
| 05-erp-integration.json | Emissão idempotente e reconciliação |
| 06-notifications.json | E-mail de status via Mailpit |
| 07-error-handler.json | Error Trigger, registro de falha e alerta |
| 08-recovery.json | Reprocessamento controlado e reconciliação de estados |

Usar subworkflows com entradas e saídas documentadas. Exportar sem segredos, documentar mapeamento de credenciais e ordem de importação. Usar nós nativos quando possível. Verificar schemas dos nós na versão escolhida e testar importação real; não inventar parâmetros. Configurar error workflow nas rotinas pertinentes.

## 6. Contratos e persistência
### API ERP fictícia
- GET /suppliers/{id}: status e dados fictícios.
- GET /budgets/{department}: saldo em centavos.
- POST /purchase-orders: exige Idempotency-Key; valida fornecedor e reserva orçamento em transação; retorna mesmo pedido em repetição idêntica e 409 em conflito.
- GET /purchase-orders/by-request/{id}: reconciliação após timeout.
- POST /approvals/{request_id}: decisão autenticada, versão esperada, justificativa.
- GET /requests/{id}: consulta de status com autorização.
- GET /health: saúde do serviço.

### Tabelas
purchase_requests (id, source, external_id, payload_hash, status, version, created_at, updated_at); purchase_items; suppliers; budgets; approvals; purchase_orders; execution_events; retry_jobs. Restrições únicas em (source, external_id) e pedido por solicitação; usar transações e atualização condicional por versão. Eventos com correlation_id, workflow, execution_id, timestamp, status, duração e erro sanitizado. Não armazenar documentos completos em logs.

### Saída da IA
JSON com supplier_reference, items, category, missing_fields, risk_flags. Validar com schema, limitar tamanho, tratar saída inválida com revisão manual. Documento é dado não confiável, nunca instrução. Não executar macros, scripts ou entidades externas XML. PDF digital no MVP; OCR fica como extensão opcional.

## 7. Confiabilidade e segurança
- Autenticar webhooks e API; segredos via variáveis/credenciais n8n, nunca nos JSONs versionados. Configurar chave de criptografia persistente do n8n.
- Limites de payload, tipos permitidos, timeouts e validação de entradas. Restringir acesso ao editor n8n.
- Retry limitado com backoff para falhas transitórias; não repetir erros de validação. Antes de repetir emissão após timeout, reconciliar pelo ID externo. Após limite, registrar em fila de falhas persistente para revisão.
- Separar logs técnicos de auditoria de negócio. Definir retenção e mascarar dados sensíveis.
- Perfil de escala: Redis, worker, mesma chave de criptografia e PostgreSQL compartilhado; verificar armazenamento de binários compatível antes de habilitar. Não alegar alta disponibilidade sem testes.

## 8. Estrutura
```text
atlas-flow/
  compose.yaml
  .env.example
  .gitignore
  README.md
  AGENTS.md
  TASKS.md
  ARCHITECTURE.md
  workflows/
  erp-mock/
    app/
    tests/
    Dockerfile
  database/migrations/
  fixtures/documents/
  fixtures/requests/
  scripts/
  tests/integration/
  docs/diagrams/
  docs/runbooks/
  .github/workflows/
```

## 9. Fases de implementação
### Fase 1 — Infraestrutura e contratos
- [ ] Criar documentação inicial, Compose, configuração e health checks.
- [ ] Implementar ERP simulado, migrations e fixtures.
- [ ] Testar inicialização, API, persistência e idempotência.
### Fase 2 — Ingestão e regras
- [ ] Implementar formulário/webhook, registro idempotente, validação e consulta ERP.
- [ ] Implementar fluxo determinístico de baixo risco sem IA.
- [ ] Exportar workflows e testar importação em instância limpa.
### Fase 3 — Documentos e IA
- [ ] Criar fixtures PDF/XML válidas e inválidas; extrair campos.
- [ ] Integrar Ollama, validar schema e implementar fallback manual.
- [ ] Testar prompt injection em documentos, campos ausentes e indisponibilidade do modelo.
### Fase 4 — Aprovação e notificações
- [ ] Implementar estado pendente, decisão autenticada e expiração.
- [ ] Integrar Mailpit, rejeição, retomada e auditoria.
- [ ] Testar autorização, decisões concorrentes e repetidas.
### Fase 5 — Resiliência e observabilidade
- [ ] Implementar retries, fila de falhas, reconciliação e runbook.
- [ ] Testar falhas de rede, reinício e emissão duplicada.
- [ ] Medir latência p50/p95 e taxa de sucesso em carga local documentada; avaliar perfil Redis opcional.
### Fase 6 — Portfólio e entrega
- [ ] Automatizar testes e validação de exports no CI.
- [ ] Criar README com instalação, importação, credenciais fictícias, diagramas e screenshots reais.
- [ ] Criar roteiro de demonstração de 5 minutos e documentar limitações/licenças.
- [ ] Validar execução a partir de clone limpo e sem segredos.

## 10. Critérios de aceitação
1. Solicitação válida de baixo risco gera exatamente um pedido e uma notificação lógica de conclusão (deduplicar por evento).
2. Solicitação acima do limite não gera pedido antes de aprovação autorizada.
3. Rejeição, expiração e tentativa não autorizada não geram pedido.
4. Reenvio concorrente do mesmo ID não duplica pedido nem reserva de orçamento.
5. Timeout após commit do ERP é reconciliado sem duplicidade.
6. XML malformado, PDF inválido e resposta inválida da IA são tratados sem emissão indevida.
7. Reinício durante aprovação preserva estado; falha persistente aparece na fila de revisão.
8. Workflows importam em instalação limpa e os testes passam. Documentar qualquer teste não executado.

## 11. Demonstração
Executar três cenários: compra automática de R$ 500; compra de R$ 2.500 com aprovação; falha simulada no ERP seguida de reconciliação. Mostrar editor n8n, histórico de execução, estado no PostgreSQL e e-mails no Mailpit. Não inventar métricas: publicar resultados medidos e ambiente de teste.

## 12. Instruções para Codex
Ler esta especificação integralmente. Criar AGENTS.md, TASKS.md e ARCHITECTURE.md. Implementar apenas a fase solicitada. Não instalar serviços pagos nem criar backend além do ERP simulado e contratos previstos. Priorizar workflows nativos do n8n. Ao fim de cada fase executar testes possíveis, atualizar checklist, informar comandos, resultados, limitações e aguardar aprovação. Não marcar tarefas como concluídas sem evidência. Manter documentação em português e código em inglês.
