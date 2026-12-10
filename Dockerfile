# Pin the multi-platform Python 3.12 slim manifest. The default CPU target is linux/amd64.
FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    OMP_NUM_THREADS=2 \
    OPENBLAS_NUM_THREADS=2 \
    HOME=/tmp \
    HF_HOME=/tmp/huggingface
WORKDIR /app
COPY requirements-core.txt requirements.txt ./
# Resolve the CPU wheel from PyTorch and its dependencies from PyPI.
RUN case "$(uname -m)" in \
        x86_64) digest=8f8b3cfc53010a4b4a3c7ecb88c212e9decc4f5eeb6af75c3c803937d2d60947 ;; \
        aarch64) digest=3bf2db5adf77b433844f080887ade049c4705ddf9fe1a32023ff84ff735aa5ad ;; \
        *) echo "Expected a Linux x86_64 or aarch64 CPU" >&2; exit 1 ;; \
    esac \
    && python -m pip install --only-binary=:all: -r requirements.txt \
       "https://download.pytorch.org/whl/cpu/torch-2.7.1%2Bcpu-cp312-cp312-manylinux_2_28_$(uname -m).whl#sha256=$digest" \
    && python -m pip check \
    && python -c "import torch, transformers, pyarrow, sklearn; assert torch.version.cuda is None"

# Docker initializes a fresh named volume from this directory, including its ownership.
RUN mkdir .work && touch .work/.volume-root && chown -R 10001:10001 .work
COPY caselink/*.py caselink/*.html caselink/checksums.json caselink/policy.json caselink/context_policy.json ./caselink/
COPY reports/*.json ./reports/
COPY scripts/ci_check.py ./scripts/

FROM base AS checks
COPY requirements-dev.txt ./
RUN python -m pip install --only-binary=:all: -r requirements-dev.txt && python -m pip check
COPY tests/*.py ./tests/
USER 10001:10001
CMD ["python", "scripts/ci_check.py"]

FROM base AS runtime
USER 10001:10001
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --start-period=5m --retries=3 \
    CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8765/v1/metrics', timeout=3).close()"]
CMD ["python", "-m", "caselink.serve", "--community", "wordpress", "--device", "cpu", "--container"]
