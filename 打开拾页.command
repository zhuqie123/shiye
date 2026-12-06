#!/bin/zsh
cd -- "${0:A:h}" || exit 1
address=http://127.0.0.1:8731
if ! curl --noproxy '*' -fsS "$address/api/cards" -o /dev/null 2>/dev/null; then
  .venv/bin/python library.py &
  server_pid=$!
  trap 'kill "$server_pid" 2>/dev/null' EXIT
  for n in {1..30}; do
    kill -0 "$server_pid" 2>/dev/null || exit 1
    curl --noproxy '*' -fsS "$address/api/cards" -o /dev/null 2>/dev/null && break
    sleep 0.2
  done
fi
open "$address"
if [[ -n "$server_pid" ]]; then wait "$server_pid"; fi
