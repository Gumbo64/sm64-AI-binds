"""Unified MLflow logging helper for all taswm training, benchmarking, WarpWeave, and RiftRRT runs."""
import contextlib
import os

os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
import env as E

try:
    import mlflow
except ImportError:
    mlflow = None


def tracking_uri() -> str:
    if os.environ.get("TASWM_COLAB") == "1":
        os.makedirs(E.CKPT_DIR, exist_ok=True)
        return f"sqlite:///{os.path.join(E.CKPT_DIR, 'mlflow.db')}"
    return os.environ.get("MLFLOW_TRACKING_URI", f"sqlite:////{os.path.join(E.ORIG, 'backbone/mlflow.db')}")


@contextlib.contextmanager
def start_run(experiment: str, run_name: str, params: dict = None):
    if mlflow is None:
        yield None
        return
    mlflow.set_tracking_uri(tracking_uri())
    mlflow.set_experiment(experiment)
    with mlflow.start_run(run_name=run_name) as run:
        if params:
            clean = {k: (str(v) if not isinstance(v, (int, float, bool, str)) else v) for k, v in params.items()}
            mlflow.log_params(clean)
        yield run


def log_metrics(d: dict, step: int = None):
    if mlflow is None or mlflow.active_run() is None:
        return
    clean = {}
    for k, v in d.items():
        if isinstance(v, (int, float, bool)) and v == v:  # finite check
            clean[k] = float(v)
    if clean:
        mlflow.log_metrics(clean, step=step)


def log_artifact(path: str):
    if mlflow is None or mlflow.active_run() is None:
        return
    if path and os.path.exists(path):
        mlflow.log_artifact(path)
