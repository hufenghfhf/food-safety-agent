#!/bin/zsh
set -eu
cd -- "${0:A:h}"
export FOODSEEK_LOCAL=1
if [[ -z "${FOODSEEK_LIBRARY_DIRECTORY:-}" && -f "$HOME/Desktop/outputs/grain-oil-agent/data/research.sqlite3" ]]; then
    export FOODSEEK_LIBRARY_DIRECTORY="$HOME/Desktop/outputs/grain-oil-agent/data"
fi
exec "${FOODSEEK_PYTHON:-.venv/bin/python}" -m streamlit run app.py --server.address 127.0.0.1 --server.port 8503 --server.headless false
