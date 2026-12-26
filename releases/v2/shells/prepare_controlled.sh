#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.."
if [[ -x .venv/bin/python ]]; then
  exec "${PYTHON:-.venv/bin/python}" -B -m releases.v2.scripts.prepare_controlled "$@"
fi
exec "${PYTHON:-python3}" -B -m releases.v2.scripts.prepare_controlled "$@"
