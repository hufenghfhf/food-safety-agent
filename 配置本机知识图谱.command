#!/bin/zsh
set -eu
cd -- "${0:A:h}"
python_bin="${FOODSEEK_PYTHON:-.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
    print '请先在开发目录创建 .venv 并安装 requirements.txt。'
    exit 1
fi
"$python_bin" node_worker.py --configure-graph
