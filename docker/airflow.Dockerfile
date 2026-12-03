FROM apache/airflow:2.10.3-python3.11

# Certificats d'un proxy d'entreprise (inspection HTTPS) : déposer les *.crt dans docker/certs/.
# Sans fichier, cette étape ne change rien.
USER root
COPY docker/certs/ /usr/local/share/ca-certificates/extra/
RUN update-ca-certificates
ENV PIP_CERT=/etc/ssl/certs/ca-certificates.crt \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt

USER airflow
# PyTorch CUDA 12.8 : l'entraînement tourne sur le GPU de l'hôte (docker-compose réserve le device
# nvidia pour airflow-scheduler). CUDA 12.8 est le minimum pour les cartes Blackwell (RTX 50xx, sm_120).
# Image nettement plus lourde que la version CPU (~7 Go) : c'est le prix du GPU.
RUN pip install --no-cache-dir --default-timeout=600 --retries 10 torch==2.8.0 torchvision==0.23.0 --index-url https://download.pytorch.org/whl/cu128
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --default-timeout=300 --retries 10 "apache-airflow==${AIRFLOW_VERSION}" -r /tmp/requirements.txt

# Poids ImageNet téléchargés au build : pas de réseau requis pendant les runs.
ENV TORCH_HOME=/opt/airflow/torch-cache
RUN python -c "import torchvision.models as m; m.resnet18(weights='DEFAULT'); m.mobilenet_v3_small(weights='DEFAULT'); m.efficientnet_b0(weights='DEFAULT')"

ENV PYTHONPATH=/opt/project \
    PROJECT_ROOT=/opt/project
