#!/usr/bin/env bash
# Proves that an Ansible package install waits while another process, such as
# unattended-upgrades, holds the dpkg lock. Holds the real lock and installs a
# small package, so run it only on a disposable server: CI, after
# at least the always-tagged tasks of server.yml.
#
# Usage: scripts/test-apt-lock.sh
#
# The output files belong to the calling user, so their redirects need no sudo.
# shellcheck disable=SC2024
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
hold=30
package=hello
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

status="$(dpkg-query -W -f '${Status}' "$package" 2> /dev/null || true)"
if [[ "$status" == *"ok installed" ]]; then
    echo "FAIL - $package is already installed, so installing it proves nothing"
    exit 1
fi

# dpkg and apt use fcntl locks, which flock(1) does not conflict with.
sudo /usr/bin/python3 - "$hold" > "$work/holder" <<'PY' &
import fcntl
import sys
import time

with open("/var/lib/dpkg/lock-frontend", "a") as lock:
    fcntl.lockf(lock, fcntl.LOCK_EX)
    print("locked", flush=True)
    time.sleep(int(sys.argv[1]))
PY
holder=$!

# A real upgrade may be using the lock, so allow it time to finish.
for _ in $(seq 1 300); do
    grep -q locked "$work/holder" && break
    sleep 1
done
grep -q locked "$work/holder" || { echo "FAIL - could not take the dpkg lock"; exit 1; }
started=$SECONDS

# Control: without a timeout, the held lock must make the install fail.
if sudo apt-get -o DPkg::Lock::Timeout=0 install -y "$package" > "$work/control" 2>&1; then
    echo "FAIL - an install succeeded while the lock was held"
    exit 1
fi
grep -q 'Could not get lock' "$work/control" || { cat "$work/control"; exit 1; }
echo "ok   - apt fails at once when it does not wait"

cd "$root/ansible"
ansible serverkit-ci -i inventories/ci --playbook-dir playbooks --become \
    -m ansible.builtin.apt -a "name=$package state=present"
elapsed=$((SECONDS - started))
wait "$holder"

if ((elapsed < hold - 2)); then
    echo "FAIL - the install finished after ${elapsed}s, before the lock was released"
    exit 1
fi
echo "ok   - Ansible waited for the lock, then installed $package (${elapsed}s)"

sudo apt-get -o DPkg::Lock::Timeout=300 purge -y "$package" > /dev/null
