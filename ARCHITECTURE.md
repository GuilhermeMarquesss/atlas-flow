# Decisões arquiteturais

```mermaid
flowchart LR
  N[n8n Community] --> A[ERP FastAPI]
  N -->|intake| P
  N --> D[(n8n)]
  A --> P[(compras)]
  M[Migração] --> P
  N -->|campos conferidos| O[Ollama]
  N -->|SMTP| S[Mailpit]
  H[Pessoa autorizada] -->|Decisão autenticada| A
```

O n8n consulta o ERP e registra solicitações em compras. Ollama classifica documentos. Mailpit captura notificações locais. A orquestração e a política de risco ficam no n8n. Python serve o contrato HTTP e delimita a transação necessária para reservar saldo e emitir no ERP fictício.

Um PostgreSQL hospeda dois bancos sem acesso cruzado dos usuários de aplicação. O n8n administra seu próprio esquema. A API recebe apenas as permissões necessárias no domínio. Migrações rodam separadamente com acesso administrativo. Volumes preservam estado local.

O pedido referencia uma solicitação já aprovada. A API serializa emissões pela solicitação, verifica a chave e o conteúdo, bloqueia o fornecedor e debita saldo condicionalmente. A unicidade protege contra corridas entre solicitações. Pedido, saldo, transições e eventos são atômicos. Uma repetição válida recupera o pedido existente. Após timeout consulte pelo ID antes de repetir. Erros de validação são definitivos. A recuperação é descrita na fase 5.

O token local é exclusivo da integração de confiança e permite consultar todas as solicitações fictícias. A fase 4 implementa POST /approvals/{request_id} com identidade individual, versão, justificativa, expiração e proteção contra autoaprovação e replay. A fase 2 permite aprovação automática de baixo risco.

Eventos persistem apenas metadados durante a vida do ambiente de demonstração. Logs técnicos têm rotação e não recebem corpos de requisição. Sem garantia de alta disponibilidade. Redis e workers dependem de validação posterior.


## Fase 2

O webhook autentica e chama register_request por meio de receive_purchase desde a fase 3. O PostgreSQL valida o objeto, calcula totais em centavos e resolve a concorrência pela restrição de unicidade. A origem webhook é fixa. O hash usa JSONB normalizado. Somente o primeiro registro segue para 03. A resposta 202 ocorre após o commit e antes das consultas ao ERP.

O fluxo 03 consulta o ERP e aplica a política em expressão nativa. A função decide_request protege a transição por versão e confere novamente fornecedor, saldo e limite. VALIDATING e a decisão ficam no histórico após um único commit. As funções usam caminho de busca fixo. O papel intake pode invocá-las e inserir falhas técnicas, sem acesso direto às tabelas de compras.

O fluxo 05 usa o UUID interno na chave de emissão. A API revalida o estado e o orçamento. O fluxo 07 registra apenas identificadores técnicos. Falhas após o registro podem deixar solicitações em RECEIVED ou APPROVED até a recuperação da fase 5. Não há repetição automática de emissão.

O nó Webhook 2.3 oculta o cabeçalho de autenticação consumido. Os fluxos desabilitam a retenção das execuções completas. O n8n pode manter dados temporários até a limpeza física. A auditoria persistente fica nas tabelas do domínio.
## Fase 3

O fluxo 01 aceita um documento opcional e usa receive_purchase. A chave externa continua única. document_checks associa ao UUID um hash do anexo, resultado, categoria, execução e instante da análise. A função compara também a ausência do anexo em reenvios. Não há armazenamento do arquivo ou do texto no domínio. O n8n pode reter entradas temporárias até a limpeza física.

O fluxo 02 usa nós nativos para ramificação, conversão, extração de PDF, HTTP e PostgreSQL. Três nós Code implementam verificações específicas do contrato. O primeiro aceita apenas a gramática XML fechada ou verifica o perfil PDF antes da extração. A gramática restrita evita resolver entidades e descarta campos livres. O segundo confere todos os itens e monta o schema para o Ollama. O terceiro valida a estrutura retornada, os tipos e os valores contra a entrada. O perfil de PDF é uma restrição de demonstração e não substitui uma análise forense de arquivos.

Apenas dados estruturados seguem ao modelo. Nenhuma ferramenta é oferecida. A categoria é sugestiva e pode variar mesmo com temperatura zero. Uma divergência impede a emissão automática. O fluxo 03 usa decide_checked para conferir o resultado persistido antes de aplicar as regras anteriores. Sem anexo, a política determinística permanece inalterada. Uma falha de infraestrutura que impeça a gravação do resultado pode deixar o registro em RECEIVED, sem emissão automática. O fluxo 08 retoma a validação com bloqueio preventivo se a análise documental estiver ausente.
## Fase 4

O PostgreSQL abre uma aprovação no mesmo commit da transição para PENDING_APPROVAL. A chave composta vincula solicitação e versão. O papel da API pode invocar resolve_review. O papel intake recebe apenas as novas funções de expiração, reserva e confirmação. O ERP identifica o usuário pela chave individual e ignora qualquer pretensão de identidade externa ao contrato, recusando campos extras. A origem confiável deve informar o identificador canônico do solicitante. As chaves locais compartilhadas no arquivo de demonstração não oferecem isolamento entre pessoas com acesso ao computador.

A API e o agendador bloqueiam a mesma solicitação para resolver a disputa entre decisão e expiração. O relógio do banco determina o prazo. A transação persiste ator, decisão, justificativa, nova versão e evento de negócio. Decisões vencidas tornam-se rejeições sistêmicas. A aprovação exige fornecedor ativo e saldo suficiente. A emissão revalida ambos.

O fluxo 04 consulta o banco a cada dez segundos e passa uma aprovação reservada para 05. Nenhum worker fica esperando a pessoa decidir. A tabela notification_events registra revisões e encerramentos na transação da compra, com unicidade por solicitação, versão e tipo. O fluxo 06 reserva até vinte eventos com bloqueio de linha e SKIP LOCKED, envia via SMTP e confirma no banco. Os e-mails não carregam tokens, anexos nem justificativas.

A unicidade é lógica. A reserva e a entrega SMTP não são atômicas. Uma falha entre reserva, emissão ou envio e confirmação exige conferência antes de repetir. A fase 5 verifica as reservas interrompidas.
## Fase 5

O n8n continua responsável por escolher os serviços e executar as chamadas. As funções do PostgreSQL concentram a reserva concorrente, o controle de tentativas e a confirmação. A fila no banco evita perder o prazo da próxima tentativa em um reinício e mantém o processo livre durante a espera. O par operação e alvo identifica cada trabalho. O histórico técnico preserva a tentativa, execução, duração e código sanitizado. Eventos de negócio permanecem separados.

O fluxo 03 reserva CHECK, relê os dados persistidos e só aplica a política após as duas consultas bem-sucedidas. O fluxo 05 reserva ORDER e consulta o pedido pelo UUID associado à chave externa. Apenas ausência confirmada libera emissão. A chave de idempotência continua derivada do UUID. Após perda de resposta, a consulta pode encerrar o trabalho sem outro débito. O fluxo 08 retoma operações pelo mesmo caminho, inclusive após reservas abandonadas. A emissão nunca depende de uma decisão fornecida pelo cliente.

O estado REVIEW da fila é independente do status de compra. Preserva a decisão já tomada, evita transições artificiais e permite uma intervenção registrada. A busca de mensagens por evento no Mailpit não autoriza reenvio automático em caso ambíguo. O fluxo 07 alerta erros inesperados sem incluir o corpo das requisições. O histórico de falhas tratadas pode ser consultado mesmo se o SMTP estiver indisponível.

As regras de operação, a escolha de manter o modo regular do n8n, os limites de recuperação e a metodologia de medição estão no [guia da fase 5](docs/runbooks/phase-5.md).
## Fase 6

A demonstração usa uma cópia isolada dos arquivos, segredos gerados localmente, portas próprias e volumes separados. O middleware que segura a resposta do ERP existe apenas na cópia da demonstração e nos testes isolados. O [diagrama de sequência](docs/diagrams/reconciliation.md) relaciona a transação do ERP com a tentativa seguinte, e o [roteiro de cinco minutos](docs/demo.md) mostra como reproduzir cada cenário.

A verificação estática dos exports recusa chaves JSON repetidas, referências inválidas, nós desconectados, credenciais fora do contrato, URLs HTTP externas e dados locais conhecidos. A verificação de segredos é heurística e não substitui uma revisão antes de publicar. Os testes negativos trabalham em cópias descartáveis. A suíte com Docker importa os JSONs em uma instância n8n real e verifica os efeitos no ERP, no banco e no Mailpit.

O CI usa permissões de leitura, não persiste credenciais de checkout e não precisa de chaves de serviços ou de modelo. A execução remota depende do repositório no GitHub e da configuração do Actions. A validação local pode ser feita sem publicar o projeto.