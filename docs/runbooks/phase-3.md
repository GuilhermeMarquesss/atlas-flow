> Histórico da fase 3. Para a ordem completa de publicação, veja o [README](../../README.md).

# Documentos e IA local

## Instalar

Execute na raiz. A primeira instalação usa o procedimento do README. Para atualizar uma instalação da fase 2, salve alterações feitas no editor e suspenda novos envios durante a atualização. A migração restringe as funções antigas antes da troca dos workflows.

```powershell
python scripts/setup.py
docker compose up -d --wait --wait-timeout 240
docker compose run --rm --no-deps migrate
docker compose exec -T ollama sh -c 'ollama pull $OLLAMA_MODEL'
docker compose exec -T ollama ollama list
python scripts/import_workflows.py --replace
```

Na primeira instalação omita --replace. O modelo padrão qwen2.5:3b ocupa cerca de 1,9 GB em disco. Caso a rede use uma autoridade certificadora confiável apenas no Windows, execute `python scripts/pull_model.py` em vez do pull. O script inicia um segundo processo temporário dentro do contêiner, usa os certificados públicos do sistema para validar TLS e grava o modelo no mesmo volume. Nenhuma compra é enviada ao registro.

Para mudar de modelo edite OLLAMA_MODEL no .env, recrie o serviço com docker compose up -d ollama, baixe o modelo e reimporte. O importador configura o nome no nó de montagem do schema. O modelo precisa aceitar saída estruturada. Verifique memória com docker info e docker stats --no-stream. Sem modelo, pedidos com documento válido seguem para revisão.

## Workflows

Preserve as três credenciais do [guia anterior](phase-2.md). A ordem de publicação agora é 07, 05, 03, 02 e 01. A CLI recria o contêiner n8n e verifica o acesso autenticado. Na importação pela interface vincule 07 como fluxo de erro dos demais e confira os IDs de destino.

- 01 usa receive_purchase e encaminha somente anexos novos para 02. Sem documento, continua diretamente para 03.
- 02-document-processing.json recebe o registro de 01 com attachment e expected_items. Usa Atlas Compras para record_check. O HTTP Request chama somente http://ollama:11434/api/generate na rede interna, sem credencial nem ferramentas. O limite é de 90 segundos. A saída inclui request_id, códigos de departamento e fornecedor, total e limite em centavos, início e indicador consistent. A decisão usa o registro persistido.
- 03 chama decide_checked. Documentos sem MATCH impedem a rota automática. As demais regras e a revalidação do ERP continuam obrigatórias. 05 e 07 mantêm os contratos anteriores.

## Formato de entrada

O campo opcional document contém exatamente format e content. O limite é de 65.536 bytes para content, incluindo a expansão do Base64. Envelope inválido retorna 422. Documento aceito para análise retorna 202 antes da inferência. Trocar, incluir ou remover um anexo num reenvio do mesmo ID retorna 409. O hash inclui a representação do anexo, inclusive espaços.

| Formato | Conteúdo |
|---|---|
| xml | Texto no perfil de [valid.xml](../../fixtures/documents/valid.xml). Raiz compra, fornecedor e itens com sku, quantidade e centavos. Sem atributos, declaração, DTD, entidades ou namespaces. |
| pdf | Base64 de PDF digital simples 1.x de uma página sem filtros, scripts ou anexos. Texto esperado como em [valid.pdf](../../fixtures/documents/valid.pdf), por exemplo S1 KIT:2:25000. |

A análise aceita até dez itens na ordem original e texto normalizado de até 2.048 caracteres. O MVP não cobre NF-e, PDFs genéricos, assinaturas digitais, imagens ou OCR. A conferência compara os campos extraídos com os valores declarados. Não verifica autenticidade fiscal.

## Enviar um exemplo no PowerShell

```powershell
$key = (Get-Content .env | Where-Object { $_ -like 'WEBHOOK_TOKEN=*' }) -replace '^WEBHOOK_TOKEN=', ''
$body = Get-Content -Raw -Encoding utf8 fixtures/requests/low-risk.json | ConvertFrom-Json
$body.external_id = [guid]::NewGuid().ToString()
$doc = @{format='xml'; content=(Get-Content -Raw -Encoding utf8 fixtures/documents/valid.xml)}
$body | Add-Member -NotePropertyName document -NotePropertyValue $doc
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:5678/webhook/atlas/requests -Headers @{'X-Atlas-Key'=$key} -ContentType 'application/json; charset=utf-8' -Body ($body | ConvertTo-Json -Depth 6)
Remove-Variable key
```

Para PDF substitua a definição de $doc por `$doc = @{format='pdf'; content=[Convert]::ToBase64String([IO.File]::ReadAllBytes((Resolve-Path fixtures/documents/valid.pdf).Path))}`.

Consulte o estado no ERP com o UUID retornado. Para ver as análises sem expor o documento execute o comando abaixo.

```powershell
docker compose exec -T db psql -U postgres -d purchases -c "SELECT request_id,result,category,checked_at FROM document_checks ORDER BY checked_at DESC LIMIT 10"
```

INVALID_DOCUMENT indica documento fora do perfil ou divergente. UNAVAILABLE indica indisponibilidade ou execução incompleta. INVALID_OUTPUT indica resposta fora do contrato. REVIEW indica campos divergentes, ausentes ou riscos. MATCH indica correspondência e permite continuar a avaliação determinística.

## Testar

```powershell
node --test tests/document-output.test.cjs
python tests/integration/clean_install.py
$env:ATLAS_DOCUMENT_MODE='MATCH'
python -m unittest discover -s tests/integration -v
Remove-Item Env:ATLAS_DOCUMENT_MODE
```

A instalação isolada roda sem Ollama com expectativa UNAVAILABLE. A suíte comum sem variável pula apenas o teste que exige uma condição explícita do modelo. O modo MATCH usa IDs novos e consome R$ 1.000 fictícios de OPS por execução bem-sucedida. Confira o saldo antes de repetir. Os testes do validador usam Node.js 22 ou posterior. Para regenerar os arquivos fictícios execute python scripts/create_documents.py.
