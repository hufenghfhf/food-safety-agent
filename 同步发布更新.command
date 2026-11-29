#!/bin/zsh
set -eu
cd -- "${0:A:h}"
[[ "$(git branch --show-current)" == main ]] || { print '请先切换到 main 分支。'; exit 1; }
git fetch origin main
git merge-base --is-ancestor origin/main HEAD || { print 'GitHub 已有更新，请先合并 origin/main 再发布。'; exit 1; }
"${FOODSEEK_PYTHON:-.venv/bin/python}" -m unittest discover -s tests
git add -u
if ! git diff --cached --quiet; then
    git diff --cached --stat
    read 'description?本次更新说明（回车取消）：'
    [[ -n "$description" ]] || exit 0
    git commit -m "$description"
fi
git push origin main
print '已推送到 main。Streamlit 将自动更新原网址。'
