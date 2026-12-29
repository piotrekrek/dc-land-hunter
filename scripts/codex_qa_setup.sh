#!/usr/bin/env bash
# Give Codex a read-only view of the DC Land Hunter server. Run once on the VPS, with sudo:
#   sudo bash codex_qa_setup.sh "ssh-ed25519 AAAA... codex-qa"
# After a change to dclh_qa.sh (a deploy does not install it):
#   sudo bash codex_qa_setup.sh --update
# Undo everything:
#   sudo bash codex_qa_setup.sh --remove
#
# The key opens no shell. Whatever the client asks for goes to /usr/local/sbin/dclh-qa (a copy of dclh_qa.sh), which
# knows a few fixed read-only commands and refuses the rest. The account is not in the docker group (that would equal root).
set -euo pipefail

account=codex-qa
tool=/usr/local/sbin/dclh-qa
rule=/etc/sudoers.d/dclh-qa
source_file="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/dclh_qa.sh"

# A copy owned by root: the checkout belongs to a normal account, and what it can edit must not run as root.
install_tool() {
  bash -n "$source_file"
  install -o root -g root -m 755 "$source_file" "$tool"
}

[ "$(id -u)" = 0 ] || { echo "run it with sudo" >&2; exit 1; }

if [ "${1:-}" = "--remove" ]; then
  rm -f "$rule" "$tool"
  rm -rf "/home/$account/.ssh"
  if id "$account" >/dev/null 2>&1; then userdel "$account"; fi
  rm -rf "/home/$account"
  echo "removed: account $account, its key and $tool"
  exit 0
fi

if [ "${1:-}" = "--update" ]; then
  [ -f "$tool" ] || { echo "not installed yet; run it with the public key first" >&2; exit 1; }
  install_tool
  echo "updated $tool"
  exit 0
fi

key="${1:-}"
if ! [[ "$key" =~ ^ssh-ed25519\ [A-Za-z0-9+/=]+(\ [A-Za-z0-9@._-]+)?$ ]]; then
  echo "give the PUBLIC key as one quoted argument, e.g. \"ssh-ed25519 AAAA... codex-qa\"" >&2
  exit 1
fi

install_tool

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
