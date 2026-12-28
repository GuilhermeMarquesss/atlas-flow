# Por que um timeout não duplica a compra

O terceiro cenário de [demonstração](../demo.md) atrasa a resposta **depois** do commit no banco. Os valores abaixo são os parâmetros do ensaio local. A duração real inclui a espera pelo agendador.

```mermaid
sequenceDiagram
    autonumber
    participant F as 05 · Emissão
    participant E as ERP fictício
    participant P as PostgreSQL
    participant R as 08 · Recuperação
    participant M as 06 · Notificações
    F->>P: Reservar ORDER para o UUID aprovado
    F->>E: Consultar pedido pelo UUID
    E-->>F: 404
    F->>E: Emitir com Idempotency-Key estável
    E->>P: Debitar, criar pedido, concluir e registrar evento
    P-->>E: Commit
    Note over E,F: A cópia de teste segura a resposta por 12 s
    F->>P: Após 8 s, registrar NETWORK e agendar tentativa
    Note over R,P: Espera mínima de 5 s e intervalo de consulta
    R->>P: Consultar trabalho vencido
    R->>F: Retomar ORDER com o mesmo UUID
    F->>E: Consultar pedido pelo UUID
    E-->>F: 200 com pedido existente
    F->>P: Conferir ID e registrar FOUND
    Note over P,M: O envio é independente da reconciliação
    M->>P: Reservar o evento único de conclusão
    M->>M: Enviar ao Mailpit
    M->>P: Confirmar entrega local
```

O pedido e o evento são gravados na mesma transação. Por isso a mensagem pode chegar antes da reconciliação. Se a consulta ao ERP falhar, o fluxo não interpreta a falha como ausência de pedido. Depois de esgotar as tentativas, consulte o [procedimento de revisão](../runbooks/phase-5.md).

## Evidências do ensaio

| Cenário | Estado observado | Pedidos | Total em centavos |
|---|---|---:|---:|
| Compra automática | COMPLETED | 1 | 50000 |
| Acima do limite, antes da decisão | PENDING_APPROVAL | 0 | — |
| Mesma compra após a decisão | COMPLETED | 1 | 250000 |
| Resposta perdida após commit | COMPLETED, com NETWORK e FOUND | 1 | 50000 |

A instalação da demonstração cria uma solicitação inicial pendente. Ela explica a mensagem adicional na [captura do Mailpit](../screenshots/mailpit.png).
