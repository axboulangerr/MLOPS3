FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PYTHONPATH=/opt/project PROJECT_ROOT=/opt/project PRETRAINED=0
WORKDIR /opt/project

# Certificats d'un proxy d'entreprise (inspection HTTPS) : déposer les *.crt dans docker/certs/.
COPY docker/certs/ /usr/local/share/ca-certificates/extra/
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates \
    && update-ca-certificates && rm -rf /var/lib/apt/lists/*
ENV PIP_CERT=/etc/ssl/certs/ca-certificates.crt \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt

RUN pip install --no-cache-dir --default-timeout=300 --retries 10 torch==2.5.1 torchvision==0.20.1 --index-url https://download.pytorch.org/whl/cpu
COPY requirements-api.txt /tmp/requirements-api.txt
RUN pip install --no-cache-dir --default-timeout=300 --retries 10 -r /tmp/requirements-api.txt

# Le code (app/) est monté en volume par docker-compose ; copié ici pour une image autonome.
COPY app /opt/project/app

EXPOSE 8000
CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
