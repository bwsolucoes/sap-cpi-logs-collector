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
```

O componente dentro do container realiza:
- Polling recorrente (ex.: a cada 60 segundos).
- Deduplicação de mensagens por MessageGuid e iFlow (estado persistido em arquivo).
- Envio em lote de eventos JSON para o Datadog.

## 3. Pré-requisitos

- Sistema operacional: Windows Server 2019 Standard (VM no colocation do cliente).
- Docker instalado e em funcionamento.
- A VM deve ter:
        - Acesso HTTPS ao tenant SAP CPI (porta 443).
        - Acesso HTTPS ao endpoint de logs do Datadog (porta 443).
- Credenciais e dados necessários:
        - URL base do SAP CPI.
        - Endpoint de token OAuth2 do SAP CPI.
        - client_id e client_secret para OAuth2 (client_credentials).
        - Datadog API key e site (por exemplo, datadoghq.com).

## 4. Estrutura do repositório

Arquivos principais:
- `sap_cpi_to_datadog.py` – script Python de coleta e envio.
- `Dockerfile` – definição da imagem Docker do coletor.
- `README.md` – este documento.
- `.gitignore` – evitando commit de arquivos sensíveis (como .env e arquivos de estado).

## Configuração via variáveis de ambiente

A configuração do coletor é feita exclusivamente via variáveis de ambiente. A forma recomendada é utilizar um arquivo `.env` junto ao projeto.

# Arquivo .env (exemplo)
```text
# --- SAP CPI ---

SAP_BASE_URL=[https://<host-do-tenant-sap-cpi>](https://sulgas-sap-integration-suite-dev.it-cpi008.cfapps.br10.hana.ondemand.com)
SAP_TOKEN_URL=[https://<host-oauth-sap-cpi>/oauth/token](https://sulgas-sap-integration-suite-dev.authentication.br10.hana.ondemand.com/oauth/token)
SAP_CLIENT_ID=<CLIENT_ID_SAP_CPI>
SAP_CLIENT_SECRET=<CLIENT_SECRET_SAP_CPI>

# Lista de iFlows monitorados (nomes exatamente como aparecem na API)
SAP_IFLOWS=SAP_to_Cognos_Controller_Saldos_Consolidacao,SAP_to_Dootax_Batch,SAP_to_Dootax_History,SAP_to_Dootax_Result,DRC_NFSe_to_Prefeitura_POA_Autorizacao,DRC_NFSe_to_Prefeitura_POA_Cancelar,DRC_NFSe_to_Prefeitura_POA_Verificar_Status,EAM_to_SAP_Apontamento_Material,EAM_to_SAP_DocumentoMaterial,EAM_to_SAP_Notas_Manutencao,EAM_to_SAP_Ordem_Manutencao,EAM_to_SAP_Permissao_Trabalho_Ordem,EAM_to_SAP_Retorno,SAP_to_EAM_Envio_Ordem_Servico,SAP_to_EAM_Equipamento,SAP_to_EAM_Material,SAP_to_EAM_Material_no_Contrato,SAP_to_ELAW_Consulta_Pagamento,SAP_to_ELAW_Get_Token,SAP_to_ELAW_Retorna_Cadastro,SAP_to_ELAW_Retorna_Status_Anexo,Gescon_to_SAP_DocumentoMaterial,Gescon_to_SAP_Medicao_de_servico,Gescon_to_SAP_PedidoCompra,SAP_to_Gescon_ContratosCompra,SAP_To_Gescon_Pep,SAP_to_Gescon_RequisicoesCompra,Gesplan_SAP_Criacao_Docs_Contabeis,Gesplan_SAP_Dados_Financeiros_e_Contabeis,Gis_to_SAP_Equipamento,Gis_to_SAP_Local_Instalacao,SAP_to_Gis_Ativa_Equipamento,SAP_to_GIS_Atualiza_Cliente,SAP_to_Gis_Desinstalar_Equipamento,SAP_to_Gis_Get_Token,SAP_to_Gis_Inativa_Equipamento,SAP_to_Gis_Remover_Equipamento,SAP_to_Gis_Substituir_Equipamento,Linkana x SAP - Fornecedores,MedicaoLeitura_to_AppSulgas,MedicaoLeitura_to_IOTBroker,MedicaoLeitura_to_Scadaflex,MedicaoLeitura_to_Sollus,NDRC_to_SAP_Cria_Documento,NDRC_to_SAP_Estorno_de_Documento,NDRC_to_SAP_Get_Centro_Custo,NDRC_to_SAP_Get_Centro_Lucro,NDRC_to_SAP_Get_Centros,NDRC_to_SAP_Get_Comp_Data,NDRC_to_SAP_Get_Contas,NDRC_to_SAP_Get_Divisao,NDRC_to_SAP_Get_Mestre_Ordens,NDRC_to_SAP_Get_PEP,NDRC_to_SAP_Get_Sociedade_Parceira,PAC_to_SAP_Atualizar_Documentos_PreEditados_,PAC_to_SAP_Consulta_Documentos_PreEditados,PAC_to_SAP_Documentos_PreEditados,PPF_to_SAP_ConsultaPartidas,PortalCliente_SAP_Boletos,PortalCliente_SAP_Clientes,PortalCliente_SAP_Contatos,PortalCliente_SAP_Demonstrativo_Take_or_Pay,PortalCliente_SAP_DocumentosXML,PortalCliente_SAP_Extratos,PortalCliente_SAP_Fornecimento,PortalCliente_SAP_FornecimentoItens,PortalCliente_SAP_Historico,PortalCliente_SAP_Outros_Documentos,PortalCliente_SAP_ParadaProgramada,PortalCliente_SAP_PrevisaoDiariaConsumo,PortalCliente_SAP_PrevisaoMensalConsumo,Portal FI x SAP - Contabilizacao,Portal FI x SAP - Estorno de Documento,Portal FI x SAP - Fornecedores,QLIK_to_SAP_Perdas_Transportador,Salesforce_to_SAP_buscarPEP,Salesforce_to_SAP_criacaoDadosMestres,Salesforce_to_SAP_CriacaoOrdemServico,Salesforce_to_SAP_TrocaTitularidade,SAP_to_Salesforce_AtualizacaoContrato,SAP_to_Salesforce_AtualizarDA,SAP_to_Salesforce_Get_Token,SAP_to_Salesforce_StatusOrdemServico,SAP_Nexxera_EnvioArquivosBancarios,SAP_to_Sinergy_DadosFuncionarios,Sinergy_SAP_ContabilizacaoFolhaPagamento,Sinergy_to_SAP_InfotypeOperation,Sinergy_to_SAP_MaintainMasterData,SAP_to_QualidadeGasNatural,SAP_to_Track.co_Criar_Distribuicao,SAP_to_WeSend_Mail

# Status que serão coletados
SAP_STATUSES=COMPLETED,FAILED

# Janela de consulta em minutos (ex.: últimos 15 minutos)
LOOKBACK_MINUTES=15

# Intervalo entre ciclos de coleta (em segundos)
POLL_INTERVAL_SECONDS=60

# Arquivo de estado dentro do container (para deduplicação)
STATE_FILE=/data/sap_cpi_state.json

# --- Datadog ---

# Site do Datadog (ex.: datadoghq.com)
DD_SITE=datadoghq.com

# API Key do Datadog (logs) gerada dentro da org Datadog
DD_API_KEY=<DATADOG_API_KEY>

# Metadados dos logs enviados
DD_SOURCE=sap-cpi
DD_SERVICE=sap-cpi
DD_HOST=sulgas-sap-cpi

# --- Logging interno do coletor ---

# INFO em produção, DEBUG pra diagnósticos
LOG_LEVEL=INFO
```
# Descrição dos parâmetros principais

- SAP_BASE_URL: URL base do tenant SAP CPI onde ficam as APIs de MessageProcessingLogs.
- SAP_TOKEN_URL: endpoint OAuth2 para obter o access_token via client_credentials.
- SAP_CLIENT_ID / SAP_CLIENT_SECRET: credenciais fornecidas pela equipe de SAP.
- SAP_IFLOWS: lista de iFlows a serem monitorados (nomes exatos).
- SAP_STATUSES: normalmente COMPLETED,FAILED para ver tanto sucesso quanto erro.
- LOOKBACK_MINUTES: janela de tempo que o coletor “olha para trás” a cada ciclo.
- POLL_INTERVAL_SECONDS: intervalo entre cada consulta.
- STATE_FILE: arquivo usado para registrar quais MessageGuid já foram enviados ao Datadog (evita duplicação).
- DD_SITE: domínio do Datadog (por exemplo, datadoghq.com, datadoghq.eu, etc.).
- DD_API_KEY: chave de API para logs.
- DD_SOURCE, DD_SERVICE, DD_HOST: ajudam a organizar e filtrar os logs no Datadog.

## Deploy com Docker (Windows Server 2019)

# 6.1. Criar diretório de trabalho
No Windows Server:
```text
mkdir C:\sap-cpi-collector
cd C:\sap-cpi-collector
```

Copiar para este diretório os arquivos:
- sap_cpi_to_datadog.py
- Dockerfile
- README.md

# 6.2. Criar diretório para o arquivo de estado
```text
mkdir C:\sap-cpi-collector\data
```
Este diretório será montado no container para persistir o arquivo de estado entre reinicializações.

# 6.3. Criar o arquivo .env
Dentro de C:\sap-cpi-collector, criar o arquivo .env com base no exemplo da seção 5.1, preenchendo:
- SAP_BASE_URL, SAP_TOKEN_URL, SAP_CLIENT_ID, SAP_CLIENT_SECRET
- DD_API_KEY, DD_SITE
- Lista de iFlows (SAP_IFLOWS) de interesse.

# 6.4. Build da imagem Docker
No diretório `C:\sap-cpi-collector`:
```text
docker build -t sap-cpi-datadog-collector .
```

# 6.5. Execução de teste (apenas um ciclo)
```text
docker run --rm `
  --env-file .env `
  -v C:\sap-cpi-collector\data:/data `
  sap-cpi-datadog-collector python /app/sap_cpi_to_datadog.py --once
```
Este comando:
- Carrega o .env.
- Monta C:\sap-cpi-collector\data como /data dentro do container.
- Executa apenas um ciclo de coleta e, ao final, encerra o container.
Se estiver tudo correto, os primeiros eventos devem aparecer no Datadog (ver seção 7).

# 6.6. Execução contínua em produção
Após validação, rodar o serviço em modo contínuo:
```text
docker run -d `
  --restart=always `
  --env-file .env `
  -v C:\sap-cpi-collector\data:/data `
  --name sap-cpi-datadog-collector `
  sap-cpi-datadog-collector
```
O container será reiniciado automaticamente pelo Docker em caso de reboot da VM ou falha.
Os logs de execução podem ser consultados via:
```text
docker logs -f sap-cpi-datadog-collector
```

## 7. Verificação no Datadog

Após rodar o coletor:

1. Acessar o Datadog (mesmo site configurado em DD_SITE).
2. Ir em Logs.
3. Filtrar pelos critérios:
   - source:sap-cpi
   - service:sap-cpi
   - host:sulgas-sap-cpi (ou o valor configurado em DD_HOST)

4. Verificar se os campos abaixo estão disponíveis, por exemplo:
- sap.iflow_name
- sap.message_guid
- sap.sap_status
- sap.endpoint_path
- sap.http_status_code

## 8. Operação e ajustes

- Para incluir novos iFlows, basta ajustar a variável SAP_IFLOWS no .env e reiniciar o container.
- Para alterar a frequência de coleta, ajustar POLL_INTERVAL_SECONDS e LOOKBACK_MINUTES.
- Para troubleshooting mais detalhado, definir LOG_LEVEL=DEBUG e acompanhar:
```text
docker logs -f sap-cpi-datadog-collector
```

