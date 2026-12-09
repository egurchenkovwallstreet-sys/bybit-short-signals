#!/bin/bash
# Remove signals-research-pipeline from crontab (manual research still via research_run_one_job.py).
set -euo pipefail
TMP=$(mktemp)
crontab -l 2>/dev/null | grep -v research_run_one_job | grep -v research_daily_digest | grep -v research_prune | grep -v research_archive | grep -v signals-research-pipeline >"$TMP" || true
crontab "$TMP"
rm -f "$TMP"
echo "crontab (research lines removed):"
crontab -l 2>/dev/null || echo "(empty)"