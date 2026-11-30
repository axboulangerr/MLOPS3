"""Serveur MLflow mono-processus pour l'exécution locale sur macOS.

`mlflow server` passe par gunicorn, dont les workers forkés plantent (SIGSEGV) sur macOS.
On sert ici la même application Flask, dans un seul processus multi-thread.
Usage : python scripts/mlflow_local.py <port> <dossier_mlflow>
"""
import os
import sys
from pathlib import Path

port, root = int(sys.argv[1]), Path(sys.argv[2]).resolve()
root.mkdir(parents=True, exist_ok=True)
backend = f"sqlite:///{root / 'mlflow.db'}"

os.environ["_MLFLOW_SERVER_FILE_STORE"] = backend
os.environ["_MLFLOW_SERVER_REGISTRY_STORE"] = backend
os.environ["_MLFLOW_SERVER_ARTIFACT_ROOT"] = "mlflow-artifacts:/"
os.environ["_MLFLOW_SERVER_ARTIFACT_DESTINATION"] = str(root / "artifacts")
os.environ["_MLFLOW_SERVER_SERVE_ARTIFACTS"] = "true"

from mlflow.server import app  # noqa: E402
from mlflow.server.handlers import initialize_backend_stores  # noqa: E402

initialize_backend_stores(backend, backend, "mlflow-artifacts:/")
app.run(host="127.0.0.1", port=port, threaded=True, use_reloader=False)
