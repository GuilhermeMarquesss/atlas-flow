# Demonstração em cinco minutos

## Preparação antes de apresentar

Na raiz do projeto, com Docker e Python disponíveis, execute o comando abaixo. Aguarde o build, a importação e a publicação antes de iniciar o cronômetro. Caso o PyPI exija certificados do Windows, prepare os pacotes conforme o [README](../README.md) antes de criar a demonstração.

```powershell
python scripts/demo.py iniciar
```

O comando cria uma cópia em `.demo/` com chaves novas e volumes próprios. A simulação de timeout existe apenas nessa cópia do ERP. Não é necessário baixar o modelo. Abra o [editor isolado](http://localhost:25678) e o [Mailpit isolado](http://localhost:28025). No primeiro acesso, crie um proprietário fictício local. A porta 28000 pertence ao ERP de demonstração. A instalação principal permanece separada.

O comando reutiliza a cópia e os dados em execuções posteriores. Ele não sincroniza edições do repositório. Cada compra usa um ID novo. Uma mensagem inicial pode existir para a solicitação de exemplo que já estava pendente.

## 0:00 a 0:40 · O que está sendo automatizado

Mostre o [fluxo 01](http://localhost:25678/workflow/atlasInputFlow01). Aponte o registro anterior à resposta HTTP 202. Explique que o UUID identifica a compra em todos os serviços e que anexos passam pelo fluxo 02. A decisão considera o total em centavos, fornecedor ativo e saldo. A IA só pode sugerir dados e sinalizar inconsistências.

## 0:40 a 1:30 · Compra de R$ 500

```powershell
python scripts/demo.py automatica
```

No terminal, mostre a consulta ao PostgreSQL. O histórico passa por RECEIVED, VALIDATING, APPROVED, PROCESSING e COMPLETED. Confira um pedido e 50000 centavos. Procure o UUID no Mailpit após o próximo ciclo de envio, que roda a cada dez segundos.

## 1:30 a 2:55 · Compra de R$ 2.500

```powershell
python scripts/demo.py revisao
```

Mostre PENDING_APPROVAL e zero pedidos. Abra a mensagem de revisão no Mailpit. A solicitante fictícia é Ana. Bruno decide com sua própria chave e com a versão 3. Substitua o marcador pelo UUID recém-impresso.

```powershell
python scripts/demo.py aprovar UUID_DA_REVISAO
```

Mostre a retomada pelo [fluxo 04](http://localhost:25678/workflow/atlasReviewFlow4). A consulta agora deve mostrar um pedido e 250000 centavos. Uma segunda aprovação com a versão antiga deve ser recusada.

## 2:55 a 4:20 · Quando a resposta se perde

```powershell
python scripts/demo.py falha
```

Consulte o [diagrama da reconciliação](diagrams/reconciliation.md). Abra o [fluxo 08](http://localhost:25678/workflow/atlasRecover0008) enquanto o terminal aguarda. O ERP confirmou a transação e segurou a resposta por 12 segundos. O n8n desistiu de esperar após 8 segundos. A primeira tentativa registra NETWORK e a segunda consulta encontra o pedido, com resultado FOUND. Confira que a contagem permanece em um pedido de 50000 centavos.

![Fluxo publicado de recuperação no n8n](screenshots/recovery.png)

## 4:20 a 5:00 · Evidências

Compare os UUIDs do terminal com o Mailpit. O script mostra os IDs de execução da auditoria de negócio e o histórico de tentativas do banco. Os exports desativam a retenção das execuções completas. A aba Executions do n8n pode ficar vazia após a limpeza. Não habilite a retenção de corpos para apresentar o histórico.

![Mensagens fictícias dos três cenários no Mailpit](screenshots/mailpit.png)

A captura mostra cinco mensagens. Quatro pertencem aos três cenários e uma à pendência inicial. Os UUIDs e horários variam a cada instalação.

Ao terminar, pare apenas os contêineres da demonstração. Os volumes e o arquivo local de chaves permanecem disponíveis.

```powershell
python scripts/demo.py parar
```
