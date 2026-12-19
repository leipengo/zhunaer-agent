#!/bin/sh
set -eu
umask 077
if [ -d /opt/openagent/platform ]; then cd /openagent/workspace; else cd /oasn; fi
runtime=/opt/sa/assets/zhunaer/venv/bin/python
if [ ! -x "$runtime" ]; then runtime="$PWD/.zhunaer-venv/bin/python"; fi
if [ -z "${OPENAGENT_MODEL_API_KEY:-}" ] && command -v openagent-models-exec >/dev/null 2>&1; then
  exec openagent-models-exec -- "$runtime" -IB skills/zhunaer/entry.py --web
fi
exec "$runtime" -IB skills/zhunaer/entry.py --web
