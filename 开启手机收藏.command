#!/bin/zsh
cd -- "${0:A:h}" || exit 1
if lsof -nP -iTCP:8732 -sTCP:LISTEN | grep -q Python; then
  echo '手机接收端已在运行。'
else
  exec .venv/bin/python mobile_share.py
fi
