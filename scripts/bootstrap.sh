#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
EAL_COMMIT=51648690bc52d7a9c7ac080a2c67a784fe9d56cb
if [ ! -d vendor/eal-bench/.git ]; then
  git clone --filter=blob:none https://github.com/tommasocerruti/eal-bench.git vendor/eal-bench
fi
git -C vendor/eal-bench checkout "$EAL_COMMIT"
uv sync --frozen --python 3.12
PYTHONPATH=src .venv/bin/python -c "import tiktoken; tiktoken.get_encoding('cl100k_base'); print('Tokenizer ready')"
