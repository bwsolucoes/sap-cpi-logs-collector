#!/usr/bin/env python3
"""
Coletor de logs SAP CPI -> Datadog.

- Faz OAuth2 client_credentials no tenant SAP CPI.
- Busca MessageProcessingLogs por iFlow + Status em janela de tempo recente.
- Para cada log, opcionalmente busca ErrorInformation/$value.
- Envia eventos normalizados para o Datadog Logs HTTP API v2.
"""

import os
import time
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, List, Optional, Set, Tuple

import requests
import argparse


# --------------------------------------------------------------------------------------
# Configuração de logging
# --------------------------------------------------------------------------------------

LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO").upper()
logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
)
logger = logging.getLogger("sap-cpi-collector")


# --------------------------------------------------------------------------------------
# Utilitários
# --------------------------------------------------------------------------------------


def parse_sap_date(value: Optional[str]) -> Optional[datetime]:
    """
    Converte datas do SAP CPI para datetime UTC.

    Formatos possíveis:
    - "/Date(1762365897475)/"  (ms desde epoch)
    - "2025-11-10T19:20:22.471" (como visto no XML da GUID)  :contentReference[oaicite:14]{index=14}
    """
    if not value:
        return None

    # Formato /Date(1762365897475)/
    m = re.match(r"/Date\((\d+)\)/", value)
    if m:
        millis = int(m.group(1))
        return datetime.fromtimestamp(millis / 1000.0, tz=timezone.utc)

    # Formato ISO simples sem timezone
    try:
        # Tenta parse com micros
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        logger.debug("Não foi possível fazer parse da data SAP: %s", value)
        return None


def format_dt_iso(dt: Optional[datetime]) -> Optional[str]:
    """Converte datetime para string ISO-8601 com Z."""
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def extract_endpoint_and_status_from_error(
    error_text: Optional[str],
) -> Tuple[Optional[str], Optional[str], Optional[int]]:
    """
    Tenta extrair URL de endpoint e status HTTP de um texto de erro do SAP CPI.

    Exemplo de texto:
    org.apache.camel.component.ahc.AhcOperationFailedException: HTTP operation failed invoking
    http://sollusteste2:443/ConsultaMedicaoSollus?DataMedicao=31/07/2025&CodInstalacao=7000000984 with statusCode: 502
    
    """
    if not error_text:
        return None, None, None

    # URL completa
    url_match = re.search(r"https?://[^\s]+", error_text)
    endpoint_url = url_match.group(0) if url_match else None

    endpoint_host = None
    endpoint_path = None

    if endpoint_url:
        # Extração simples de host e path sem usar urllib para evitar comportamentos estranhos com portas
        host_path_match = re.match(r"https?://([^/]+)(/[^? ]*)?", endpoint_url)
        if host_path_match:
            endpoint_host = host_path_match.group(1)
            endpoint_path = host_path_match.group(2) or "/"

    # statusCode: 502
    status_match = re.search(r"statusCode:\s*(\d{3})", error_text)
    http_status = int(status_match.group(1)) if status_match else None

    return endpoint_url, endpoint_host, endpoint_path, http_status


def to_bool(value: Optional[str], default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "y")


# --------------------------------------------------------------------------------------
# Cliente SAP CPI
# --------------------------------------------------------------------------------------


class SapCpiClient:
    def __init__(
        self,
        base_url: str,
        token_url: str,
        client_id: str,
        client_secret: str,
        timeout: int = 30,
    ):
        self.base_url = base_url.rstrip("/")
        self.token_url = token_url
        self.client_id = client_id
        self.client_secret = client_secret
        self.timeout = timeout

        self._session = requests.Session()
        self._access_token: Optional[str] = None
        self._token_expires_at: Optional[datetime] = None

    def _fetch_token(self) -> None:
        """
        Obtém um novo access_token via OAuth2 client_credentials.
        Implementação padrão usando Authorization: Basic + grant_type=client_credentials.
        :contentReference[oaicite:16]{index=16}
        """
        logger.info("Obtendo novo token OAuth2 do SAP CPI")

        data = {"grant_type": "client_credentials"}
        auth = (self.client_id, self.client_secret)

        resp = self._session.post(
            self.token_url,
            data=data,
            auth=auth,
            timeout=self.timeout,
        )
        if resp.status_code != 200:
            raise RuntimeError(
                f"Falha ao obter token OAuth2: {resp.status_code} {resp.text}"
            )

        payload = resp.json()
        access_token = payload.get("access_token")
        expires_in = int(payload.get("expires_in", 600))

        if not access_token:
            raise RuntimeError("Resposta de token OAuth2 sem access_token")

        self._access_token = access_token
        self._token_expires_at = datetime.now(timezone.utc) + timedelta(
            seconds=expires_in - 60
        )  # 60s de folga

        logger.info("Token OAuth2 obtido com sucesso, expira em ~%ss", expires_in)

    def _ensure_token(self) -> None:
        if (
            self._access_token is None
            or self._token_expires_at is None
            or datetime.now(timezone.utc) >= self._token_expires_at
        ):
            self._fetch_token()

    def _authorized_get(self, url: str, params: Optional[Dict[str, Any]] = None) -> requests.Response:
        self._ensure_token()
        headers = {
            "Authorization": f"Bearer {self._access_token}",
            "Accept": "application/json",
        }
        resp = self._session.get(
            url, headers=headers, params=params, timeout=self.timeout
        )
        if resp.status_code == 401:
            # Token expirado ou inválido, tenta renovar uma vez
            logger.warning("Token SAP CPI inválido/expirado. Renovando...")
            self._fetch_token()
            headers["Authorization"] = f"Bearer {self._access_token}"
            resp = self._session.get(
                url, headers=headers, params=params, timeout=self.timeout
            )
        if resp.status_code >= 400:
            raise RuntimeError(
                f"Erro ao chamar SAP CPI {url}: {resp.status_code} {resp.text}"
            )
        return resp

    def get_message_logs(
        self,
        iflow_name: str,
        statuses: List[str],
        since: datetime,
        top: int = 100,
    ) -> List[Dict[str, Any]]:
        """
        Busca MessageProcessingLogs por iFlow/Status e janela de tempo.

        Usa filtro OData v2 semelhante a:
        $filter=IntegrationFlowName eq '...' and (Status eq 'FAILED' or Status eq 'COMPLETED')
                and LogStart gt datetime'2025-11-10T19:00:00'
        :contentReference[oaicite:17]{index=17}
        """
        url = f"{self.base_url}/api/v1/MessageProcessingLogs"

        filter_parts = [f"IntegrationFlowName eq '{iflow_name}'"]

        statuses = [s.strip().upper() for s in statuses if s.strip()]
        if statuses:
            if len(statuses) == 1:
                filter_parts.append(f"Status eq '{statuses[0]}'")
            else:
                status_expr = " or ".join([f"Status eq '{s}'" for s in statuses])
                filter_parts.append(f"({status_expr})")

        since_iso = since.strftime("%Y-%m-%dT%H:%M:%S")
        filter_parts.append(f"LogStart gt datetime'{since_iso}'")

        odata_filter = " and ".join(filter_parts)

        params = {
            "$format": "json",
            "$orderby": "LogStart desc",
            "$filter": odata_filter,
            "$top": str(top),
        }

        logger.debug("Chamando MessageProcessingLogs para %s com filtro: %s", iflow_name, odata_filter)

        resp = self._authorized_get(url, params=params)
        payload = resp.json()
        results = payload.get("d", {}).get("results", [])
        logger.info(
            "Recebidos %d logs SAP CPI para iFlow=%s desde %s",
            len(results),
            iflow_name,
            since_iso,
        )
        return results

    def get_error_information_value(self, message_guid: str) -> Optional[str]:
        """
        Recupera o texto de ErrorInformation/$value para um MessageGuid.
        :contentReference[oaicite:18]{index=18}
        """
        url = (
            f"{self.base_url}/api/v1/MessageProcessingLogs('{message_guid}')"
            "/ErrorInformation/$value"
        )

        self._ensure_token()
        headers = {
            "Authorization": f"Bearer {self._access_token}",
            "Accept": "text/plain,application/json;q=0.9,*/*;q=0.8",
        }
        resp = self._session.get(url, headers=headers, timeout=self.timeout)

        if resp.status_code == 404:
            logger.debug(
                "Nenhuma ErrorInformation para MessageGuid=%s (404)", message_guid
            )
            return None
        if resp.status_code == 401:
            # Token expirou, renova uma vez
            logger.warning("Token SAP CPI inválido/expirado ao buscar ErrorInformation. Renovando...")
            self._fetch_token()
            headers["Authorization"] = f"Bearer {self._access_token}"
            resp = self._session.get(url, headers=headers, timeout=self.timeout)

        if resp.status_code >= 400:
            logger.warning(
                "Falha ao buscar ErrorInformation para %s: %s %s",
                message_guid,
                resp.status_code,
                resp.text,
            )
            return None

        return resp.text.strip() if resp.text else None


# --------------------------------------------------------------------------------------
# Cliente Datadog Logs
# --------------------------------------------------------------------------------------


class DatadogClient:
    def __init__(self, api_key: str, site: str = "datadoghq.com", timeout: int = 10):
        """
        Client simples para o HTTP Logs Intake v2.
        :contentReference[oaicite:19]{index=19}
        """
        self.api_key = api_key
        self.site = site
        self.timeout = timeout
        self._session = requests.Session()
        self.url = f"https://http-intake.logs.{self.site}/api/v2/logs"

    def send_logs(self, events: List[Dict[str, Any]]) -> None:
        if not events:
            return

        headers = {
            "DD-API-KEY": self.api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        try:
            resp = self._session.post(
                self.url,
                headers=headers,
                data=json.dumps(events),
                timeout=self.timeout,
            )
        except Exception as exc:
            logger.error("Erro de rede ao enviar logs para Datadog: %s", exc)
            return

        if resp.status_code != 202:
            logger.error(
                "Falha ao enviar logs para Datadog: %s %s",
                resp.status_code,
                resp.text,
            )
        else:
            logger.info("Enviados %d eventos para Datadog", len(events))


# --------------------------------------------------------------------------------------
# Store de estado (deduplicação)
# --------------------------------------------------------------------------------------


class StateStore:
    """
    Armazena GUIDs de mensagens já processadas por iFlow em um arquivo JSON.

    Estrutura:
    {
      "MedicaoLeitura_to_Sollus": ["GUID1", "GUID2", ...],
      "MedicaoLeitura_to_Scadaflex": [...]
    }
    """

    def __init__(self, path: str, max_guids_per_iflow: int = 1000):
        self.path = path
        self.max_guids_per_iflow = max_guids_per_iflow
        self._data: Dict[str, List[str]] = {}
        self._load()

    def _load(self) -> None:
        if not self.path or not os.path.exists(self.path):
            self._data = {}
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                self._data = json.load(f)
        except Exception as exc:
            logger.warning("Não foi possível carregar arquivo de estado %s: %s", self.path, exc)
            self._data = {}

    def _save(self) -> None:
        if not self.path:
            return

        tmp_path = self.path + ".tmp"
        dir_name = os.path.dirname(self.path) or "."

        try:
            os.makedirs(dir_name, exist_ok=True)
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(self._data, f)
            os.replace(tmp_path, self.path)
        except PermissionError as exc:
            logger.warning(
                "Sem permissão para gravar arquivo de estado em %s: %s. "
                "Deduplicação funcionará apenas em memória.",
                self.path,
                exc,
            )
        except OSError as exc:
            logger.warning(
                "Erro ao salvar arquivo de estado em %s: %s. "
                "Deduplicação funcionará apenas em memória.",
                self.path,
                exc,
            )


    def is_processed(self, iflow_name: str, message_guid: str) -> bool:
        guids = self._data.get(iflow_name, [])
        return message_guid in guids

    def mark_processed(self, iflow_name: str, message_guid: str) -> None:
        guids = self._data.setdefault(iflow_name, [])
        if message_guid in guids:
            return
        guids.append(message_guid)
        if len(guids) > self.max_guids_per_iflow:
            # Remove os mais antigos
            excess = len(guids) - self.max_guids_per_iflow
            del guids[0:excess]
        self._save()


# --------------------------------------------------------------------------------------
# Pipeline principal
# --------------------------------------------------------------------------------------


def map_sap_status_to_dd_status(sap_status: Optional[str]) -> str:
    if not sap_status:
        return "info"
    s = sap_status.upper()
    if s == "FAILED":
        return "error"
    if s == "COMPLETED":
        return "info"
    if s == "DISCARDED":
        return "warning"
    return "info"


def build_datadog_event_from_log(
    log_entry: Dict[str, Any],
    error_text: Optional[str],
    dd_source: str,
    dd_service: str,
    dd_host: str,
) -> Dict[str, Any]:
    """
    Constrói o evento final a partir de um registro de MessageProcessingLogs + ErrorInformation.
    """

    iflow_name = log_entry.get("IntegrationFlowName")
    message_guid = log_entry.get("MessageGuid")
    correlation_id = log_entry.get("CorrelationId")
    status_sap = log_entry.get("Status")
    custom_status = log_entry.get("CustomStatus")
    transaction_id = log_entry.get("TransactionId")

    log_start_dt = parse_sap_date(log_entry.get("LogStart"))
    log_end_dt = parse_sap_date(log_entry.get("LogEnd"))

    log_start_iso = format_dt_iso(log_start_dt)
    log_end_iso = format_dt_iso(log_end_dt)

    # Mensagem de log
    if status_sap and status_sap.upper() == "FAILED":
        message = error_text or f"Integration flow {iflow_name} failed (MessageGuid={message_guid})"
    else:
        message = (
            f"Integration flow {iflow_name} completed with status {status_sap} "
            f"(MessageGuid={message_guid})"
        )

    dd_status = map_sap_status_to_dd_status(status_sap or custom_status)

    endpoint_url = None
    endpoint_host = None
    endpoint_path = None
    http_status_code = None

    if error_text:
        endpoint_url, endpoint_host, endpoint_path, http_status_code = (
            extract_endpoint_and_status_from_error(error_text)
        )

    event: Dict[str, Any] = {
        "ddsource": dd_source,
        "service": dd_service,
        "hostname": dd_host,
        "status": dd_status,
        "message": message,
        "sap": {
            "iflow_name": iflow_name,
            "message_guid": message_guid,
            "correlation_id": correlation_id,
            "log_start": log_start_iso,
            "log_end": log_end_iso,
            "sap_status": status_sap,
            "custom_status": custom_status,
            "transaction_id": transaction_id,
        },
    }

    if endpoint_url:
        event["sap"]["endpoint_url"] = endpoint_url
    if endpoint_host:
        event["sap"]["endpoint_host"] = endpoint_host
    if endpoint_path:
        event["sap"]["endpoint_path"] = endpoint_path
    if http_status_code is not None:
        event["sap"]["http_status_code"] = http_status_code

    return event


def run_cycle(
    sap_client: SapCpiClient,
    dd_client: DatadogClient,
    state_store: StateStore,
    iflows: List[str],
    statuses: List[str],
    lookback_minutes: int,
    dd_source: str,
    dd_service: str,
    dd_host: str,
) -> None:
    """
    Executa um ciclo de polling: itera sobre os iFlows, busca logs recentes,
    constrói eventos e envia ao Datadog.
    """
    since_dt = datetime.now(timezone.utc) - timedelta(minutes=lookback_minutes)

    all_events: List[Dict[str, Any]] = []

    for iflow in iflows:
        iflow = iflow.strip()
        if not iflow:
            continue

        try:
            logs = sap_client.get_message_logs(
                iflow_name=iflow,
                statuses=statuses,
                since=since_dt,
                top=100,
            )
        except Exception as exc:
            logger.error("Erro ao buscar logs para iFlow %s: %s", iflow, exc)
            continue

        for entry in logs:
            message_guid = entry.get("MessageGuid")
            if not message_guid:
                continue

            if state_store.is_processed(iflow, message_guid):
                logger.debug(
                    "Ignorando log já processado: iFlow=%s, MessageGuid=%s",
                    iflow,
                    message_guid,
                )
                continue

            status_sap = entry.get("Status")
            error_text: Optional[str] = None

            if status_sap and status_sap.upper() == "FAILED":
                try:
                    error_text = sap_client.get_error_information_value(message_guid)
                except Exception as exc:
                    logger.warning(
                        "Falha ao obter ErrorInformation para %s: %s",
                        message_guid,
                        exc,
                    )

            event = build_datadog_event_from_log(
                log_entry=entry,
                error_text=error_text,
                dd_source=dd_source,
                dd_service=dd_service,
                dd_host=dd_host,
            )
            all_events.append(event)
            state_store.mark_processed(iflow, message_guid)

    if all_events:
        dd_client.send_logs(all_events)
    else:
        logger.info("Nenhum novo log para enviar neste ciclo")


# --------------------------------------------------------------------------------------
# Main / CLI
# --------------------------------------------------------------------------------------


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Coletor de MessageProcessingLogs SAP CPI -> Datadog"
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Executa apenas um ciclo de coleta e encerra (útil para testes)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    # Leitura de configuração via variáveis de ambiente
    sap_base_url = os.environ.get("SAP_BASE_URL")
    sap_token_url = os.environ.get("SAP_TOKEN_URL")
    sap_client_id = os.environ.get("SAP_CLIENT_ID")
    sap_client_secret = os.environ.get("SAP_CLIENT_SECRET")

    if not all([sap_base_url, sap_token_url, sap_client_id, sap_client_secret]):
        logger.error(
            "É necessário definir SAP_BASE_URL, SAP_TOKEN_URL, SAP_CLIENT_ID e SAP_CLIENT_SECRET"
        )
        raise SystemExit(1)

    sap_iflows_env = os.environ.get("SAP_IFLOWS", "MedicaoLeitura_to_Sollus")
    sap_iflows = [x.strip() for x in sap_iflows_env.split(",") if x.strip()]

    sap_statuses_env = os.environ.get("SAP_STATUSES", "COMPLETED,FAILED")
    sap_statuses = [x.strip().upper() for x in sap_statuses_env.split(",") if x.strip()]

    lookback_minutes = int(os.environ.get("LOOKBACK_MINUTES", "15"))
    poll_interval_seconds = int(os.environ.get("POLL_INTERVAL_SECONDS", "60"))
    state_file = os.environ.get("STATE_FILE", "sap_cpi_state.json")

    dd_site = os.environ.get("DD_SITE", "datadoghq.com")
    dd_api_key = os.environ.get("DD_API_KEY")
    dd_source = os.environ.get("DD_SOURCE", "sap-cpi")
    dd_service = os.environ.get("DD_SERVICE", "sap-cpi")
    dd_host = os.environ.get("DD_HOST", "sulgas-sap-cpi")

    if not dd_api_key:
        logger.error("É necessário definir DD_API_KEY")
        raise SystemExit(1)

    logger.info("Inicializando cliente SAP CPI")
    sap_client = SapCpiClient(
        base_url=sap_base_url,
        token_url=sap_token_url,
        client_id=sap_client_id,
        client_secret=sap_client_secret,
    )

    logger.info("Inicializando cliente Datadog (site=%s)", dd_site)
    dd_client = DatadogClient(api_key=dd_api_key, site=dd_site)

    state_store = StateStore(path=state_file, max_guids_per_iflow=1000)

    logger.info(
        "Coletor configurado. iFlows=%s, Statuses=%s, lookback=%d min, intervalo=%ds",
        sap_iflows,
        sap_statuses,
        lookback_minutes,
        poll_interval_seconds,
    )

    try:
        while True:
            run_cycle(
                sap_client=sap_client,
                dd_client=dd_client,
                state_store=state_store,
                iflows=sap_iflows,
                statuses=sap_statuses,
                lookback_minutes=lookback_minutes,
                dd_source=dd_source,
                dd_service=dd_service,
                dd_host=dd_host,
            )

            if args.once:
                break

            logger.info("Aguardando %d segundos para o próximo ciclo", poll_interval_seconds)
            time.sleep(poll_interval_seconds)

    except KeyboardInterrupt:
        logger.info("Encerrando coletor (Ctrl+C recebido)")


if __name__ == "__main__":
    main()
