#!/bin/bash
# Install research cron on NV host (6 jobs/hour + daily digest).
set -euo pipefail
MARK="# signals-research-pipeline"
TMP=$(mktemp)
(crontab -l 2>/dev/null | grep -v "$MARK" || true) >"$TMP"
cat >>"$TMP" <<'EOF'
# signals-research-pipeline — 6 runs/hour
5,15,25,35,45,55 * * * * cd /opt/signals && nice -n 19 .venv/bin/python3 scripts/research_run_one_job.py >> data/research/job.log 2>&1 # signals-research-pipeline
30 1 * * * cd /opt/signals && nice -n 19 .venv/bin/python3 scripts/research_daily_digest.py && nice -n 19 .venv/bin/python3 scripts/research_prune.py >> data/research/digest.log 2>&1 # signals-research-pipeline
EOF
crontab "$TMP"
rm -f "$TMP"
echo "crontab installed:"
crontab -l | grep signals-research-pipeline