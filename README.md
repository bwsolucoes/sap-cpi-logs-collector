# SAP CPI → Datadog Logs Collector

Este projeto implementa um serviço de coleta contínua de logs do SAP Cloud Platform Integration (SAP CPI / SAP Integration Suite) e envio estruturado para o Datadog, permitindo monitorar integrações (iFlows) por endpoint, status e detalhes de erro.

## 1. Visão geral

O serviço:

1. Autentica no tenant SAP CPI via OAuth2 (client_credentials).
2. Consulta periodicamente a API de `MessageProcessingLogs` para um ou mais iFlows.
3. Para logs com **falha**, consulta também o recurso `ErrorInformation/$value` para obter o texto detalhado do erro.
4. Normaliza os dados e envia para o **Datadog Logs** via API HTTP v2.

No Datadog, será possível, por exemplo:

- Ver a quantidade de chamadas por iFlow e por endpoint.
- Filtrar por status (`COMPLETED`, `FAILED`).
- Visualizar a mensagem de erro exata reportada pelo SAP CPI.
- Criar gráficos, monitores e dashboards específicos para as integrações.

## 2. Arquitetura

Fluxo resumido:

```text
SAP CPI (MessageProcessingLogs + ErrorInformation)
        |
        v
Container Docker (Python collector)
        |
        v
Datadog Logs (HTTP Intake v2)
