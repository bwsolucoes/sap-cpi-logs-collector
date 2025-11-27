FROM python:3.12-slim

# Variável para desativar bytecode e deixar logs mais limpos
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

# Instalar dependências (apenas requests)
RUN pip install --no-cache-dir requests

# Copiar o script
COPY sap_cpi_to_datadog.py /app/sap_cpi_to_datadog.py

# Diretório de estado (pode ser montado como volume)
VOLUME ["/data"]

CMD ["python", "/app/sap_cpi_to_datadog.py"]
