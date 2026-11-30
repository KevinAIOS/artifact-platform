#!/usr/bin/env bash
# artifact-platform installer (local, Mac first, Linux supported).
# Run from a checkout of this repo:  bash scripts/install.sh
# The assistant-facing guide is harness/INSTALL.md. All logic lives in
# scripts/install_platform.py (stdlib only); this wrapper only finds Python.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

case "$(uname -s 2>/dev/null || echo unknown)" in
  Darwin|Linux) ;;
  *)
    echo "ERROR: unsupported OS '$(uname -s 2>/dev/null || echo unknown)'. artifact-platform installs on macOS or Linux only (no Windows package)." >&2
    exit 3
    ;;
esac

PY="${ARTIFACT_PLATFORM_PYTHON:-}"
if [[ -z "${PY}" ]]; then
  PY="$(command -v python3 || true)"
fi
if [[ -z "${PY}" ]]; then
  echo "ERROR: python3 not found on PATH. Install Python 3.10+ (macOS: 'brew install python' or python.org; Linux: your package manager), then re-run: bash scripts/install.sh" >&2
  exit 3
fi
if ! "${PY}" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
  echo "ERROR: ${PY} is $("${PY}" -V 2>&1 || echo 'unknown version'); artifact-platform needs Python 3.10+. Install a newer python3 (or set ARTIFACT_PLATFORM_PYTHON=/path/to/python3.10+) and re-run." >&2
  exit 3
fi

exec "${PY}" "${SCRIPT_DIR}/install_platform.py" "$@"
