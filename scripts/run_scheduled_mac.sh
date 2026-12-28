#!/bin/bash
# launchd entry point on macOS (counterpart of run_scheduled.ps1 + Task Scheduler).
# Usage: run_scheduled_mac.sh startup|evening
# Retries a failed slot six times, 30 minutes apart; every completed step is
# resumed from output/automation/, so a retry never crawls or rewrites twice.
set -u
trigger="${1:-startup}"
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root" || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export LANG=en_US.UTF-8 PYTHONIOENCODING=utf-8 GIT_TERMINAL_PROMPT=0
retries="${TONGHOPTIN_RETRIES:-6}"
delay="${TONGHOPTIN_RETRY_SECONDS:-1800}"
mkdir -p output/automation
log="output/automation/$(date +%Y%m%d-%H%M%S)-$trigger-launcher.log"
exec >>"$log" 2>&1

# A push is rejected when GitHub has commits this Mac lacks. Take them with a
# normal merge first; on conflict, back out and leave it for a person.
sync_repo() {
    git -C "$1" pull --no-rebase --no-edit --quiet && return
    echo "pull failed in $1; continuing with local history"
    if git -C "$1" rev-parse -q --verify MERGE_HEAD >/dev/null; then git -C "$1" merge --abort; fi
}

attempt=0
while :; do
    echo "== $(date '+%F %T') $trigger, attempt $((attempt + 1))"
    sync_repo "$root"
    sync_repo "$root/archive"
    # -i -s: keep the Mac awake while the pipeline runs (-s applies on mains power).
    if caffeinate -i -s .venv/bin/python -m tonghoptin.automation --trigger "$trigger"; then
        exit 0
    fi
    attempt=$((attempt + 1))
    if [ "$attempt" -gt "$retries" ]; then echo "giving up"; exit 1; fi
    sleep "$delay"
done
