#!/bin/zsh
set -eu
cd -- "${0:A:h}"
print '此窗口为网页版提供 Qwen、已连接的标准资料库和图谱。按 Control+C 或关闭窗口即可断开。'
exec "${FOODSEEK_PYTHON:-.venv/bin/python}" -u node_worker.py
