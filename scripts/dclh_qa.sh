#!/usr/bin/env bash
# Read-only server view for Codex, installed as /usr/local/sbin/dclh-qa by codex_qa_setup.sh. Runs as root through
# sudo; $1 is what the SSH client asked for (untrusted). It only picks one of the fixed commands below.
set -euo pipefail
export PATH=/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

owner=piotr
repo=/home/piotr/dc-land-hunter
backups=/home/piotr/backups
api=dclh-api-1
max_bytes=$((5 * 1024 * 1024))

usage() {
  cat <<'HELP'
Commands (read-only). Those marked JSON are described in docs/QA_REPORTS.md.
  status                    containers and their state
  health                    answer of /api/health
  disk                      free disk space and memory
  logs <service> [lines]    api, worker, check-worker, scheduler, martin, web, migrate; 1-1000 lines (default 200)
  version                   JSON: commit of the checkout and of each image, migration, scoring config
  jobs                      JSON: the newest jobs and what each really did
  resources                 JSON: CPU, memory, disk, last night's minimums, restarts, backup, longest jobs
Reports prepared once a day (JSON; reading one never starts it):
  sources  powiaty  scoring  top100  granice  gpz
HELP
}

read -r -a words <<<"${1:-}" || true
[ "${#words[@]}" -le 3 ] || { usage >&2; exit 2; }
command="${words[0]:-help}"
if [ "$command" != logs ] && [ "${#words[@]}" -gt 1 ]; then usage >&2; exit 2; fi

containers() {
  for name in api worker check-worker scheduler web martin db migrate; do
    docker inspect --type container --format \
      "container=$name|{{.State.Status}}|{{.RestartCount}}|{{.State.OOMKilled}}|{{.Created}}|{{.State.StartedAt}}|{{.Image}}|{{index .Config.Labels \"org.opencontainers.image.revision\"}}" \
      "dclh-$name-1" 2>/dev/null || true
  done
}

as_owner() { runuser -u "$owner" -- "$@"; }

version_facts() {
  echo "checkout_commit=$(as_owner git -C "$repo" rev-parse HEAD)"
  echo "expected_python=$(as_owner bash "$repo/scripts/image_revision.sh" python)"
  echo "expected_web=$(as_owner bash "$repo/scripts/image_revision.sh" web)"
  containers
}

resource_facts() {
  echo "cores=$(nproc)"
  echo "load1=$(cut -d' ' -f1 /proc/loadavg)"
  awk '/^MemTotal:/ {print "mem_total_kb=" $2} /^MemAvailable:/ {print "mem_available_kb=" $2}
       /^SwapTotal:/ {print "swap_total_kb=" $2} /^SwapFree:/ {print "swap_free_kb=" $2}' /proc/meminfo
  df -Pk / | awk 'NR==2 {print "disk_total_kb=" $2; print "disk_free_kb=" $4}'
  if command -v journalctl >/dev/null; then
    # `journalctl -k` reads the current boot only, and a restart is exactly what memory trouble can end in.
    echo "oom_kills_7d=$(journalctl _TRANSPORT=kernel -q --since '7 days ago' 2>/dev/null | grep -c 'Out of memory: Killed\|oom-kill:' || true)"
    echo "journal_from=$(journalctl -q -o short-unix 2>/dev/null | head -n 1 | cut -d. -f1 || true)"
  fi
  find "$backups" -maxdepth 1 -name 'dclh-nightly-*.dump' -printf 'backup=%Ts|%s\n' 2>/dev/null || true
  # What the newest finished backup run wrote before its closing line ("... backup ...; kept N").
  if [ -f "$backups/backup.log" ]; then
    last=$(awk '/ backup .*; kept / {done = part; part = ""; next} {part = part " " $0} END {print done}' "$backups/backup.log")
    case "$last" in
      *"R2 upload failed"*) echo "backup_upload=failed" ;;
      *"R2 not configured"*) echo "backup_upload=not_configured" ;;
      *"r2 backups/"*" sha256 "*) echo "backup_upload=ok" ;; # printed after the size and checksum matched
      *) ;; # no finished run in the log, or R2_UPLOAD=0: nothing proves an upload, so it stays unknown
    esac
  fi
  containers
}

case "$command" in
  help) usage ;;
  status) docker ps -a --filter name=dclh- --format 'table {{.Names}}\t{{.Status}}\t{{.Image}}' ;;
  health)
    docker exec "$api" python -c \
      "import urllib.request as u; print(u.urlopen('http://localhost:8000/api/health', timeout=5).read().decode())"
    ;;
  disk) df -h /; free -h ;;
  version) version_facts | timeout 60 docker exec -i "$api" dclh qa version ;;
  resources) resource_facts | timeout 60 docker exec -i "$api" dclh qa resources ;;
  jobs) timeout 60 docker exec "$api" dclh qa jobs ;;
  sources | powiaty | scoring | top100 | granice | gpz)
    file="/data/qa/latest/$command.json"
    size=$(docker exec "$api" stat -c %s "$file" 2>/dev/null) || {
      echo "report $command is not ready yet: it is prepared once a day (docs/QA_REPORTS.md)" >&2
      exit 3
    }
    [ "$size" -le "$max_bytes" ] || { echo "report $command is too large: $size bytes" >&2; exit 3; }
    docker exec "$api" cat "$file"
    ;;
  logs)
    service="${words[1]:-}"
    lines="${words[2]:-200}"
    case "$service" in
      api | worker | check-worker | scheduler | martin | web | migrate) ;;
      *) usage >&2; exit 2 ;;
    esac
    [[ "$lines" =~ ^[1-9][0-9]{0,3}$ ]] && [ "$lines" -le 1000 ] || { usage >&2; exit 2; }
    docker logs --tail "$lines" "dclh-$service-1" 2>&1
    ;;
  *) usage >&2; exit 2 ;;
esac
