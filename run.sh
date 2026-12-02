#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [[ -z "${OPENROUTER_API_KEY:-}" ]]; then
    echo 'Set OPENROUTER_API_KEY first (export OPENROUTER_API_KEY="your-key").' >&2
    exit 2
fi

python_bin=python
if ! python -c 'import flask' 2>/dev/null; then
    if [[ ! -x .venv/bin/python ]]; then
        python -m venv .venv
    fi
    python_bin=.venv/bin/python
    if ! "$python_bin" -c 'import flask' 2>/dev/null; then
        "$python_bin" -m pip install -r requirements.txt
    fi
fi

"$python_bin" dummy_customer_api.py >/dev/null 2>&1 &
api_pid=$!
# Stop the sample API when the UI or CLI exits.
trap 'kill "$api_pid" 2>/dev/null || true' EXIT
# Wait for the API before launching anything that needs order data.
for _ in $(seq 1 40); do
    if ! kill -0 "$api_pid" 2>/dev/null; then
        echo 'Could not start API on port 5001 (is it already in use?).' >&2
        exit 1
    fi
    if "$python_bin" -c 'from urllib.request import urlopen; urlopen("http://127.0.0.1:5001/api/orders?limit=0", timeout=1)' 2>/dev/null; then
        exec_python=1
        break
    fi
    sleep 0.1
done
if [[ "${exec_python:-0}" != 1 ]]; then
    echo 'API did not become ready.' >&2
    exit 1
fi
if [[ "${1:-}" == "--cli" ]]; then
    shift
    "$python_bin" agent.py "$@"
else
    echo 'Open http://127.0.0.1:8000 in your browser. Press Ctrl+C to stop.'
    "$python_bin" web_app.py
fi
