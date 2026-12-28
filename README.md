# Atlas Flow

**Automação local de compras corporativas com n8n, PostgreSQL e IA opcional.**

Uma compra de R$ 500 pode seguir direto para o ERP fictício. Uma de R$ 2.500 aguarda uma pessoa autorizada. Se a confirmação do ERP se perder, o fluxo consulta o pedido antes de tentar emiti-lo outra vez. Tudo acontece com dados fictícios e e-mails capturados localmente.

[Apresentação de cinco minutos](docs/demo.md) · [Arquitetura](ARCHITECTURE.md) · [Recuperação](docs/runbooks/phase-5.md) · [Evidências](TASKS.md)

![Editor do n8n com o fluxo de recuperação, consulta ao Mailpit e retomada dos pedidos](docs/screenshots/recovery.png)

## Como uma solicitação vira pedido

```mermaid
flowchart TD
    A[Webhook autenticado] --> B[(Registro único no PostgreSQL)]
    B --> C[Resposta 202 com UUID]
    C --> D{Tem documento?}
    D -->|Sim| E[PDF ou XML e classificação no Ollama]
    D -->|Não| F[Fornecedor, orçamento e política]
    E --> F
    F -->|Baixo risco| G[Consultar pedido no ERP]
    F -->|Revisão| H[Aguardar decisão no banco]
    H -->|Aprovação válida| G
    H -->|Rejeição ou expiração| M[Notificar no Mailpit]
    G -->|Ausência confirmada| I[Emitir e reservar saldo]
    G -->|Já existe| J[Confirmar pedido]
    I --> J
    J --> M
    I -. Resposta perdida .-> K[Fila de recuperação]
    K --> G
```

A aprovação automática exige dados válidos, fornecedor ativo, saldo suficiente e total de até R$ 1.000 inclusive. A emissão revalida as condições do ERP. Um anexo inconsistente ou um modelo indisponível leva a revisão. A IA não autoriza pagamentos.

## Começar

Para apresentar os três cenários sem instalar um modelo, use a [demonstração isolada](docs/demo.md). Para trabalhar na instalação principal, execute os comandos abaixo na raiz de um clone novo.

Requisitos locais incluem Docker com contêineres Linux, Compose v2 com BuildKit, Git e Python 3.10 ou superior. Use Node.js 22 ou superior para os testes JavaScript. O primeiro build precisa de acesso aos registros de imagens e pacotes. Todos os serviços da aplicação rodam localmente.

```powershell
python scripts/setup.py
docker compose config -q
docker compose up -d --build --wait --wait-timeout 240
python scripts/import_workflows.py
docker compose ps -a
```

O setup gera segredos aleatórios no arquivo ignorado `.env` e preserva os valores existentes. Guarde esse arquivo com os backups dos volumes. A perda de N8N_ENCRYPTION_KEY impede recuperar credenciais. O contêiner migrate termina com código zero depois de aplicar o esquema e as fixtures.

| Serviço | Acesso na instalação principal |
|---|---|
| [n8n Community 3.7.6](http://localhost:5678) | Crie o proprietário local no primeiro acesso e abra Workflows. |
| [ERP FastAPI](http://127.0.0.1:8000/health) | A rota de saúde pública responde com status ok. |
| [Mailpit](http://localhost:8025) | SMTP interno em `mailpit:1025`. Os e-mails ficam na caixa local. |
| PostgreSQL 17.6 | `db:5432` na rede interna, com bancos e usuários separados. |
| Ollama 0.11.10 | `http://ollama:11434` na rede interna. O modelo é opcional. |

Para classificar anexos, execute `docker compose exec -T ollama ollama pull qwen2.5:3b`. Para trocar OLLAMA_MODEL ou resolver um problema de certificado, consulte o [guia de IA](docs/runbooks/phase-3.md). Para parar sem apagar dados use `docker compose stop`. Retome com `docker compose up -d --wait`. Não reimporte a cada reinício.

<details>
<summary>Build do ERP com certificados do Windows</summary>

Se o contêiner Linux x86-64 não reconhecer o certificado do PyPI e o Windows confiar nele, use pip atualizado no host antes de repetir o build. A pasta local wheels seleciona instalação offline e é ignorada pelo Git. Atualize-a quando mudar dependências.

```powershell
python -m pip download --only-binary=:all: --platform manylinux2014_x86_64 --platform manylinux_2_28_x86_64 --python-version 313 --implementation cp --abi cp313 -d erp-mock/wheels -r erp-mock/requirements.txt
```

</details>

## Enviar a primeira compra

O exemplo em PowerShell envia a [fixture de R$ 500](fixtures/requests/low-risk.json). Repita com o mesmo ID para consultar o mesmo registro sem emitir outro pedido. Alterar o conteúdo mantendo o ID retorna 409.

```powershell
$key = (Get-Content .env | Where-Object { $_ -like 'WEBHOOK_TOKEN=*' }) -replace '^WEBHOOK_TOKEN=', ''
$receipt = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:5678/webhook/atlas/requests -Headers @{'X-Atlas-Key'=$key} -ContentType 'application/json' -InFile fixtures/requests/low-risk.json
Remove-Variable key
$receipt
```

HTTP 202 confirma o registro, que pode ainda estar em processamento. Consulte o estado com GET /requests/{id} ou procure o UUID no Mailpit. Veja os [contratos HTTP](docs/api.md) e o [exemplo de aprovação](docs/runbooks/phase-4.md).

![Ingestão publicada no editor do n8n com a rota opcional de documentos](docs/screenshots/ingestion.png)

## Importação e credenciais

A CLI publica os oito arquivos na ordem abaixo. Para atualizar uma instância existente, faça backup das alterações no editor antes de executar `python scripts/import_workflows.py --replace`. A operação substitui os IDs do Atlas e recria o contêiner do editor. Para importar pela interface, vincule as credenciais, selecione os subworkflows pelos nomes e configure 07 como fluxo de erro dos demais. Publique cada destino antes de quem o chama.

| Ordem | Export | Entrada e resultado |
|---|---|---|
| 1 | [07 · Falhas](workflows/07-error-handler.json) | Error Trigger grava identificadores técnicos e avisa a operação. |
| 2 | [06 · Notificações](workflows/06-notifications.json) | Agendamento reserva eventos, envia mensagens e confirma o envio. |
| 3 | [05 · Emissão](workflows/05-erp-integration.json) | UUID aprovado retorna o pedido reconciliado ou criado. |
| 4 | [04 · Aprovação](workflows/04-human-approval.json) | Agendamento expira pendências e encaminha aprovações para 05. |
| 5 | [03 · Validação](workflows/03-purchase-validation.json) | UUID inicia consultas, decisão e eventual chamada de 05. |
| 6 | [02 · Documentos](workflows/02-document-processing.json) | Anexo e itens geram análise estruturada e resultado persistido. |
| 7 | [01 · Ingestão](workflows/01-ingestion.json) | Webhook registra a compra, responde e chama 02 e 03 conforme necessário. |
| 8 | [08 · Recuperação](workflows/08-recovery.json) | Agendamento retoma 03 ou 05 e reconcilia eventos do Mailpit. |

| Referência no n8n | Configuração da demonstração |
|---|---|
| Atlas Entrada | Header Auth com X-Atlas-Key e WEBHOOK_TOKEN |
| Atlas Compras | Postgres em db, banco purchases, usuário intake e INTAKE_PASSWORD |
| Atlas ERP | Header Auth com Authorization, Bearer e ERP_TOKEN |
| Atlas Mailpit | SMTP em mailpit, porta 1025 sem TLS, usuário ou senha |

As identidades fictícias ana e bruno usam chaves individuais fora do n8n. Quem tem acesso ao .env pode representar ambas. Não exponha o editor nem o Mailpit à internet. Os JSONs contêm referências a credenciais e são exportados inativos.

## Testes e desempenho

```powershell
python scripts/validate_exports.py
python tests/test_exports.py
node --test tests/document-output.test.cjs
python tests/integration/clean_install.py
```

O [CI](.github/workflows/ci.yml) executa essas verificações em push, pull request e execução manual. A suíte isolada importa os fluxos, verifica a API e o SMTP e interrompe apenas serviços temporários. Reserve as portas 15678, 18000 e 18025. O teste usa Ollama indisponível para provar a revisão preventiva. A [validação com modelo](docs/runbooks/phase-3.md) é separada.

| Medição local com 20 compras e concorrência 4 | p50 | p95 |
|---|---:|---:|
| HTTP 202 | 740,14 ms | 1.134,77 ms |
| Registro até COMPLETED | 1.596,06 ms | 2.149,55 ms |

Foram confirmados 20 pedidos e 20 envios nessa amostra sem documentos. Veja [ambiente, limites e reprodução](docs/runbooks/phase-5.md). Os intervalos se sobrepõem. Os resultados não estabelecem capacidade máxima.

![Caixa local do Mailpit após a demonstração](docs/screenshots/mailpit.png)

## Escopo e licenças

- O perfil documental cobre PDF digital simples e XML restrito. Não inclui OCR nem NF-e genérica. O Mailpit captura SMTP, sem entrada IMAP. Não há Redis ativo, alta disponibilidade ou garantia de entrega SMTP exatamente uma vez.
- O [n8n Community](https://github.com/n8n-io/n8n/blob/master/LICENSE.md) usa a Sustainable Use License, com restrições de uso, fora da classificação open source da OSI. O executor interno de código emite aviso de descontinuação nesta versão.
- [FastAPI](https://github.com/fastapi/fastapi/blob/master/LICENSE), [Mailpit](https://github.com/axllent/mailpit/blob/develop/LICENSE) e [Ollama](https://github.com/ollama/ollama/blob/main/LICENSE) usam MIT. O [PostgreSQL](https://www.postgresql.org/about/licence/) tem licença própria.
- O modelo opcional [Qwen2.5-3B-Instruct](https://huggingface.co/Qwen/Qwen2.5-3B-Instruct) tem licença Qwen Research. Confira os termos com `docker compose exec -T ollama ollama show --license qwen2.5:3b` antes de reutilizar os pesos. Eles não são distribuídos neste repositório.
- Nenhuma licença de redistribuição foi definida para o código próprio. As licenças dos componentes são independentes.
