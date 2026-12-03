#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
EAL_COMMIT=51648690bc52d7a9c7ac080a2c67a784fe9d56cb
if [ ! -d vendor/eal-bench/.git ]; then
  git clone --filter=blob:none https://github.com/tommasocerruti/eal-bench.git vendor/eal-bench
fi
git -C vendor/eal-bench checkout --detach "$EAL_COMMIT"
test "$(git -C vendor/eal-bench rev-parse HEAD)" = "$EAL_COMMIT"
uv sync --frozen --python 3.12.12
LWIM_BOOTSTRAP_PYTHON="${UV_PROJECT_ENVIRONMENT:-.venv}/bin/python"
PYTHONPATH=src "$LWIM_BOOTSTRAP_PYTHON" -c "import tiktoken; tiktoken.get_encoding('cl100k_base'); print('Pinned runtime and reference tokenizer ready')"
