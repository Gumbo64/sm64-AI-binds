"""Create a self-contained Google Colab GPU scale-up bundle + Jupyter notebook
for training HyperMarioWM-XL (d=1024, L=10, ~30M params) and ComboProposer-L (d=384, L=6, H=32)
on a Colab A100 / H100 / L4 GPU!"""
import glob
import json
import os
import tarfile
import env as E


def build_notebook(out_ipynb: str):
    cells = [
        {
            "cell_type": "markdown",
            "metadata": {},
            "source": [
                "# HyperMarioWM-XL + ComboProposer-L — Google Colab GPU Scale-Up\n",
                "\n",
                "Trains the scaled-up dual-head TAS World Model (**HyperMarioWM-XL**: `d=1024, layers=10`, ~30M params) "
                "and **ComboProposer-L** (`d=384, layers=6, H=32`) on Google Colab A100/H100/L4 with automatic Google Drive checkpointing.\n",
            ],
        },
        {
            "cell_type": "code",
            "execution_count": None,
            "metadata": {},
            "outputs": [],
            "source": [
                "# 1. Verify GPU, install mlflow, & mount Google Drive\n",
                "!pip install -q mlflow\n",
                "import torch\n",
                "print('CUDA:', torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU')\n",
                "from google.colab import drive\n",
                "drive.mount('/content/drive')\n",
            ],
        },
        {
            "cell_type": "code",
            "execution_count": None,
            "metadata": {},
            "outputs": [],
            "source": [
                "# 2. Unpack taswm_colab_bundle.tar.gz from Google Drive (upload it to MyDrive/taswm/)\n",
                "import os, tarfile\n",
                "DRIVE_DIR = '/content/drive/MyDrive/taswm'\n",
                "BUNDLE = os.path.join(DRIVE_DIR, 'taswm_colab_bundle.tar.gz')\n",
                "WORK = '/content/taswm_work'\n",
                "os.makedirs(WORK, exist_ok=True)\n",
                "assert os.path.exists(BUNDLE), f'Upload taswm_colab_bundle.tar.gz to {BUNDLE} first!'\n",
                "with tarfile.open(BUNDLE, 'r:gz') as tf:\n",
                "    tf.extractall(WORK)\n",
                "!ls -lh /content/taswm_work\n",
            ],
        },
        {
            "cell_type": "code",
            "execution_count": None,
            "metadata": {},
            "outputs": [],
            "source": [
                "# 3. Set TASWM_COLAB=1 before importing env, and pick model size by GPU VRAM\n",
                "import os, sys\n",
                "os.environ['TASWM_COLAB'] = '1'\n",
                "os.chdir('/content/taswm_work/taswm')\n",
                "sys.path.insert(0, '/content/taswm_work/taswm')\n",
                "import env as E\n",
                "os.makedirs(E.CKPT_DIR, exist_ok=True)\n",
                "\n",
                "# Scale config automatically by GPU VRAM (A100/H100: d=1024 L=10; L4/T4: d=768 L=8)\n",
                "import torch\n",
                "vram_gb = torch.cuda.get_device_properties(0).total_memory / 1e9\n",
                "D, L, B1, B2 = (1024, 10, 1024, 512) if vram_gb >= 35 else (768, 8, 512, 256)\n",
                "print(f'VRAM={vram_gb:.1f}GB -> HyperMarioWM-XL d={D} layers={L} batch1={B1} batch2={B2}')\n",
            ],
        },
        {
            "cell_type": "code",
            "execution_count": None,
            "metadata": {},
            "outputs": [],
            "source": [
                "# 4. Train HyperMarioWM-XL (disconnect-safe: saves every 2000 steps + live log to Google Drive!)\n",
                "import subprocess, sys, os\n",
                "log_path = os.path.join(E.CKPT_DIR, 'train_xl.log')\n",
                "cmd = [\n",
                "    sys.executable, '-u', 'train_hyper_wm.py',\n",
                "    '--d', str(D), '--layers', str(L),\n",
                "    '--steps1', '20000', '--steps2', '12000',\n",
                "    '--batch1', str(B1), '--batch2', str(B2),\n",
                "    '--save-every', '2000', '--resume',\n",
                "    '--out', os.path.join(E.CKPT_DIR, 'hyper_wm_xl.pt'),\n",
                "]\n",
                "env = dict(os.environ, TASWM_COLAB='1')\n",
                "with open(log_path, 'a') as lf:\n",
                "    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, env=env)\n",
                "    for line in p.stdout:\n",
                "        print(line, end='', flush=True)\n",
                "        lf.write(line); lf.flush()\n",
                "    assert p.wait() == 0, 'HyperMarioWM-XL training failed!'\n",
            ],
        },
        {
            "cell_type": "code",
            "execution_count": None,
            "metadata": {},
            "outputs": [],
            "source": [
                "# 5. Train ComboProposer-L (H=32, d=384, layers=6, heads=6) + live log to Drive\n",
                "cmd2 = [\n",
                "    sys.executable, '-u', 'train_combo.py',\n",
                "    '--wm', os.path.join(E.CKPT_DIR, 'hyper_wm_xl.pt'),\n",
                "    '--out', os.path.join(E.CKPT_DIR, 'combo_proposer_l.pt'),\n",
                "    '--H', '32', '--d', '384', '--layers', '6', '--heads', '6',\n",
                "    '--steps', '8000', '--batch', '512',\n",
                "]\n",
                "with open(log_path, 'a') as lf:\n",
                "    p = subprocess.Popen(cmd2, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, env=env)\n",
                "    for line in p.stdout:\n",
                "        print(line, end='', flush=True)\n",
                "        lf.write(line); lf.flush()\n",
                "    assert p.wait() == 0, 'ComboProposer-L training failed!'\n",
                "print('ALL DONE! Everything is persisted on Google Drive in:', E.CKPT_DIR)\n",
                "!ls -lh /content/drive/MyDrive/taswm/ckpt_xl/\n",
            ],
        },
    ]
    nb = {
        "cells": cells,
        "metadata": {
            "accelerator": "GPU",
            "colab": {"gpuType": "A100", "provenance": []},
            "kernelspec": {"display_name": "Python 3", "name": "python3"},
            "language_info": {"name": "python"},
        },
        "nbformat": 4,
        "nbformat_minor": 4,
    }
    json.dump(nb, open(out_ipynb, "w"), indent=1)
    print(f"[colab] Wrote notebook -> {out_ipynb}")


def pack_bundle(out_tar: str):
    print(f"[colab] Packing self-contained bundle -> {out_tar} ...")
    with tarfile.open(out_tar, "w:gz") as tf:
        # Code
        for fn in ("__init__.py", "env.py", "mlf.py", "geo_phys.py", "hyper_wm.py", "combo_proposer.py", "train_hyper_wm.py", "train_combo.py", "bench_wm.py"):
            p = os.path.join(E.HERE, fn)
            if os.path.exists(p):
                tf.add(p, arcname=os.path.join("taswm", fn))
        # Schema
        tf.add(os.path.join(E.ORIG, "backbone/data/schema.json"), arcname="backbone/data/schema.json")
        # Zone collision geometry (.f32)
        for d in ("tree14", "tas120"):
            for z in glob.glob(os.path.join(E.ORIG, "backbone/data", d, "zones", "*.f32")):
                tf.add(z, arcname=os.path.join("backbone/data", d, "zones", os.path.basename(z)))
        # Tech train & held shards
        for split in ("tech_train", "tech_held"):
            sd = os.path.join(E.DATA_DIR, split)
            for f in sorted(glob.glob(os.path.join(sd, "*.npz"))):
                tf.add(f, arcname=os.path.join("data", split, os.path.basename(f)))
    sz_mb = os.path.getsize(out_tar) / 1e6
    print(f"[colab] Packed {out_tar} ({sz_mb:.1f} MB)")


if __name__ == "__main__":
    build_notebook(os.path.join(E.HERE, "scale_up_colab.ipynb"))
    pack_bundle(os.path.join(E.RUNS_DIR, "taswm_colab_bundle.tar.gz"))
