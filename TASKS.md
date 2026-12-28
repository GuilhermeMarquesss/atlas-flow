# Plano de entrega
## Fase 1
- [x] Documentação, configuração e verificações de saúde
- [x] ERP simulado, migrações e dados fictícios
- [x] Testar inicialização, API, persistência e idempotência

## Fases 2 a 6
- [x] 2. Ingestão, regras, consulta ERP, fluxo de baixo risco e importação limpa
- [x] 3. PDF/XML, Ollama, validação de schema e testes de entradas hostis e falhas
- [x] 4. Aprovação autenticada, concorrência, expiração, retomada, Mailpit e auditoria
- [x] 5. Recuperação, fila, reconciliação, testes de falha, métricas e avaliação de Redis
- [x] 6. CI, validação dos exports, documentação final, demonstração e clone limpo

Critérios e cenários completos nas seções 9 a 11 de 05-atlas-flow.md.

## Evidências da fase 1 em 25/12/2026

Windows, Python 3.12.6, Docker Engine 25.0.3 e Compose 2.24.6. Instalamos os pacotes via wheels devido à falha de certificado do PyPI no contêiner.

- docker compose config -q e docker compose up -d --build --wait --wait-timeout 180 passaram. Cinco serviços saudáveis e migração com saída zero.
- python tests/integration/test_erp.py passou nos três casos antes e após docker compose stop erp n8n db e nova inicialização. Oito chamadas com um pedido, débito de 50000 centavos, dois eventos e versão 3. Os bloqueios preservaram o estado.
- has_database_privilege retornou falso nas duas direções de acesso cruzado. Após detectar erro de permissão do editor, executamos docker compose run --rm --no-deps migrate e docker compose restart n8n. Confirmamos uuid-ossp em pg_extension e três testes aprovados novamente.
- PostgreSQL passou por recuperação ao reiniciar. A configuração agora concede 90 segundos para encerramento. Esse novo prazo ainda não foi medido em outro desligamento.
- Ollama respondeu sem modelo instalado. Na fase 1, inferência, importação de workflows, decisão humana, notificações, falhas de rede, retries de negócio, CI e clone limpo aguardam as fases correspondentes.
## Evidências da fase 2 em 25/12/2026

- [x] Conferir tipos no n8n 3.7.6, exportar 16 nós nativos em quatro JSONs e validar ausência dos valores secretos de .env.
- [x] Aplicar migração 002, importar três credenciais e publicar 07, 05, 03 e 01 pela CLI. Procedimento no [guia](docs/runbooks/phase-2.md).
- [x] Executar python -m unittest discover -s tests/integration -v. Oito testes passaram. Oito envios concorrentes produziram uma solicitação e um pedido. O saldo de OPS correspondeu aos pedidos registrados.
- [x] Validar 202, 409, 422, autenticação, limite inclusivo de R$ 1.000, bloqueio, saldo insuficiente e revisão de R$ 2.500 sem emissão.
- [x] Executar python tests/integration/clean_install.py. A instalação temporária com bancos vazios importou os quatro JSONs e passou nos oito testes. A imagem usou cache de build local. Volumes temporários removidos.
- [x] Corrigir retenção temporária do cabeçalho pelo nó Webhook 2.1. Chave substituída, nó atualizado para 2.3 e zero ocorrências da chave vigente em execution_data. A chave antiga inválida pode permanecer até a limpeza automática.

Sem simulação de indisponibilidade para acionar 07, sem envio de alertas nem reconciliação automática. Importação pela interface não testada. A próxima fase depende de aprovação.
## Evidências da fase 3 em 28/12/2026

- [x] Migração 003 e cinco workflows publicados no n8n 3.7.6. Tipos conferidos na imagem. Novo fluxo 02 e nove fixtures geradas por python scripts/create_documents.py.
- [x] Docker com 7,7 GiB de memória. Ollama 0.11.10 com qwen2.5:3b de 1,9 GB. O pull inicial falhou por certificado. python scripts/pull_model.py usou os certificados públicos do Windows e ollama list confirmou a instalação.
- [x] Com ATLAS_DOCUMENT_MODE=MATCH, python -m unittest discover -s tests/integration -v -f passou em 11 testes. Dois documentos válidos resultaram em MATCH e COMPLETED. Sete casos de XML/PDF inválido, injeção, entidade, divergência e campo ausente terminaram em INVALID_DOCUMENT e PENDING_APPROVAL.
- [x] python tests/integration/clean_install.py passou em 11 testes com volumes novos e sem serviço Ollama. Os dois formatos válidos resultaram em UNAVAILABLE sem pedido. Recursos temporários removidos. O instalador agora espera a recusa de acesso anônimo para evitar 404 transitório.
- [x] node --test tests/document-output.test.cjs passou em três testes do validador exportado, incluindo respostas malformadas, divergentes e indisponíveis. Saída malformada foi simulada no validador, sem alterar o servidor real.

Consulte o [guia da fase 3](docs/runbooks/phase-3.md) para formatos, configuração, importação e limitações. Sem OCR, PDF genérico, NF-e ou decisão humana. Fase 4 aguarda autorização.
## Evidências da fase 4 em 28/12/2026

- [x] Migração 004, POST /approvals/{request_id} e chaves individuais. Prazo configurável, rejeição por expiração e auditoria por versão. As 14 pendências anteriores receberam prazo e mensagem de revisão.
- [x] Conferir schemas de Schedule Trigger, Send Email e SMTP no n8n 3.7.6. Publicar 04 e 06 com python scripts/import_workflows.py --approval-only --replace. Sete fluxos ativos.
- [x] python tests/integration/test_approval.py passou nos cinco testes. Oito chamadas simultâneas resultaram em uma decisão aceita e sete conflitos. Testados acesso indevido, autoaprovação, repetição, rejeição, bloqueios, prazo, emissão de R$ 2.500 e notificação de baixo risco sem duplicação.
- [x] python tests/integration/clean_install.py passou nos 16 testes em instalação temporária com Mailpit, volumes novos e sem Ollama. Integração real com modelo não repetida nesta fase.
- [x] Criar pendência, executar docker compose stop erp n8n db, docker compose up -d --wait --wait-timeout 240 e rejeitar com scripts/review.py. Resultado REJECTED na versão 4. Foram observados 29 eventos confirmados e 29 mensagens locais.
- [x] Documentar importação, contrato, exemplo e limites no [guia da fase 4](docs/runbooks/phase-4.md).

Pendentes de autorização para fase 5 os testes de interrupção durante envio, retries, reconciliação e recuperação. Não há garantia de entrega SMTP exatamente uma vez.
## Evidências da fase 5 em 28/12/2026

- [x] docker compose run --rm --no-deps migrate aplicou a versão 005. python scripts/import_workflows.py --replace publicou oito fluxos. Os 51 nós ativos coincidiram com os JSONs. Nenhum valor de segredo do .env apareceu nos exports.
- [x] python tests/integration/clean_install.py passou em 20 testes em 185,272 s. Ambiente com bancos novos e sem modelo. O projeto temporário foi removido após os testes. node --test tests/document-output.test.cjs passou nos três testes isolados.
- [x] Atraso de 12 s após commit com timeout HTTP de 8 s gerou NETWORK e FOUND. Um débito e um evento de conclusão. HTTP 409 foi para revisão na primeira tentativa. MAIL_FOUND confirmou mensagem já recebida pelo Mailpit.
- [x] Parada do ERP temporário levou a três tentativas. A fila de revisão persistiu após reinício do n8n. Liberação manual e retomada geraram um pedido. Os testes de concorrência anteriores continuaram passando.
- [x] python scripts/benchmark.py --count 20 --workers 4 resultou em 20 compras concluídas e 20 envios confirmados. Percentis, ambiente, limites, instruções e avaliação de Redis no [guia da fase 5](docs/runbooks/phase-5.md).

O perfil Redis e worker foi avaliado documentalmente e não foi ativado. Não foi simulado um erro não tratado para testar o alerta SMTP de 07. A carga não incluiu documentos ou decisão humana. A fase 6 aguarda aprovação.
## Evidências da fase 6 em 28/12/2026

- [x] Criar .github/workflows/ci.yml para push, pull request e acionamento manual com leitura do repositório. YAML analisado localmente. A execução nos servidores do GitHub não foi realizada.
- [x] python scripts/validate_exports.py validou oito exports e 51 nós. python tests/test_exports.py rejeitou sete alterações inválidas. node --test tests/document-output.test.cjs passou nos três testes.
- [x] Publicar nos arquivos locais o README, contratos HTTP, diagramas, três capturas reais e o [roteiro de cinco minutos](docs/demo.md). A licença dos componentes foi documentada. A escolha de licença para código próprio permanece com o autor.
- [x] Executar python scripts/demo.py com iniciar, automatica, revisao, aprovar, falha e parar em ambiente separado. Resultados no [diagrama de reconciliação](docs/diagrams/reconciliation.md). O Mailpit registrou três conclusões e duas revisões, incluindo a pendência inicial. O ambiente de demonstração foi parado preservando volumes.
- [x] Como a árvore principal não tinha commits nem remoto, criar uma cópia Git descartável apenas com os arquivos publicáveis. Conferir ausência dos segredos locais e executar git clone --no-local. O clone começou sem .env e sem wheels. Executar setup.py, docker compose config -q e baixar as dependências pelo procedimento Windows do README. python tests/integration/clean_install.py passou nos 20 testes em 172,721 s, com volumes novos e sem modelo. git status --porcelain ficou vazio no clone. A instalação de teste, o clone e a cópia Git descartável foram removidos.

As seis fases estão implementadas. A validação da fase 6 foi local e precedeu a publicação. Consulte a aba Actions do repositório para o resultado remoto. Os testes de clone usaram Windows, Docker Desktop, Python 3.12.6, Node.js local e cache disponível para imagens e dependências. A etapa de inferência real permanece registrada na fase 3.