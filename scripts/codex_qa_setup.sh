#!/usr/bin/env bash
# Give Codex a read-only view of the DC Land Hunter server. Run once on the VPS, with sudo:
#   sudo bash codex_qa_setup.sh "ssh-ed25519 AAAA... codex-qa"
# Undo everything:
#   sudo bash codex_qa_setup.sh --remove
#
# The key opens no shell. Whatever the client asks for goes to /usr/local/sbin/dclh-qa, which knows a few
# fixed read-only commands and refuses the rest. The account is not in the docker group (that would equal root).
set -euo pipefail

account=codex-qa
tool=/usr/local/sbin/dclh-qa
rule=/etc/sudoers.d/dclh-qa

[ "$(id -u)" = 0 ] || { echo "run it with sudo" >&2; exit 1; }

if [ "${1:-}" = "--remove" ]; then
  rm -f "$rule" "$tool"
  rm -rf "/home/$account/.ssh"
  if id "$account" >/dev/null 2>&1; then userdel "$account"; fi
  rm -rf "/home/$account"
  echo "removed: account $account, its key and $tool"
  exit 0
fi

key="${1:-}"
if ! [[ "$key" =~ ^ssh-ed25519\ [A-Za-z0-9+/=]+(\ [A-Za-z0-9@._-]+)?$ ]]; then
  echo "give the PUBLIC key as one quoted argument, e.g. \"ssh-ed25519 AAAA... codex-qa\"" >&2
  exit 1
fi

cat >"$tool" <<'TOOL'
#!/usr/bin/env bash
# Read-only server view for Codex. Runs as root through sudo; $1 is what the SSH client asked for (untrusted).
set -euo pipefail
export PATH=/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

usage() {
  cat <<'HELP'
Commands (read-only):
  status                    containers and their state
  version                   commit in the server's checkout (deploy.sh builds from it)
  health                    answer of /api/health
  disk                      free disk space and memory
  jobs                      last 30 jobs: kind, status, times, start of the error
  logs <service> [lines]    api, worker, check-worker, scheduler, martin, web, migrate; 1-1000 lines (default 200)
HELP
}

read -r -a words <<<"${1:-}" || true
[ "${#words[@]}" -le 3 ] || { usage >&2; exit 2; }
command="${words[0]:-help}"
if [ "$command" != logs ] && [ "${#words[@]}" -gt 1 ]; then usage >&2; exit 2; fi

case "$command" in
  help) usage ;;
  status) docker ps -a --filter name=dclh- --format 'table {{.Names}}\t{{.Status}}\t{{.Image}}' ;;
  version) runuser -u piotr -- git -C /home/piotr/dc-land-hunter log -1 --format='%h %s (%ci)' ;;
  health)
    docker exec dclh-api-1 python -c \
      "import urllib.request as u; print(u.urlopen('http://localhost:8000/api/health', timeout=5).read().decode())"
    ;;
  disk) df -h /; free -h ;;
  jobs)
    docker exec -e PGOPTIONS='-c default_transaction_read_only=on -c statement_timeout=5000' dclh-db-1 \
      sh -c 'exec psql -X -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$1"' sh \
      "SELECT id, kind, status, created_at, started_at, finished_at, left(error, 200) AS error FROM jobs ORDER BY id DESC LIMIT 30"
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
TOOL
chown root:root "$tool"
chmod 755 "$tool"

id "$account" >/dev/null 2>&1 || useradd --create-home --shell /bin/sh "$account"
usermod -p '*' "$account" # no password login; the key still works

# Owned by root, so the account cannot change its own key or restrictions.
install -d -o root -g root -m 755 "/home/$account" "/home/$account/.ssh"
printf 'restrict,command="sudo -n %s \\"$SSH_ORIGINAL_COMMAND\\"" %s\n' "$tool" "$key" >"/home/$account/.ssh/authorized_keys"
chown root:root "/home/$account/.ssh/authorized_keys"
chmod 644 "/home/$account/.ssh/authorized_keys"

candidate=$(mktemp)
printf '%s ALL=(root) NOPASSWD: %s\n' "$account" "$tool" >"$candidate"
visudo -cf "$candidate" >/dev/null
install -o root -g root -m 440 "$candidate" "$rule"
rm -f "$candidate"

if sshd -T 2>/dev/null | grep -qiE '^(allowusers|allowgroups) '; then
  echo "note: sshd limits who may log in (AllowUsers/AllowGroups); add $account there" >&2
fi
echo "ready. Test from the Mac: ssh dclh-qa status"
