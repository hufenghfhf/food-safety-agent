#!/bin/zsh
set -eu
cd -- "${0:A:h}"
export FOODSEEK_LOCAL=1
exec "${FOODSEEK_PYTHON:-.venv/bin/python}" -m streamlit run app.py --server.address 127.0.0.1 --server.port 8503 --server.headless false
