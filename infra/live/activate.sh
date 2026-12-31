#!/usr/bin/env bash
# Run over a pinned SSH connection. stdin is the release archive, never a credential.
set -Eeuo pipefail
umask 022
base=/opt/yezhou
host=$1
revision=$2
expected=$3
[[ "$host" =~ ^[a-z0-9][a-z0-9.-]+$ ]]
[[ "$revision" =~ ^[a-f0-9]{12}$ && "$expected" =~ ^[a-f0-9]{64}$ ]]
exec 9>"$base/rollback/deploy.lock"
flock -n 9 || { echo '已有发布任务正在执行' >&2; exit 1; }
prev=$(readlink -e "$base/current")
[[ "$prev" == "$base/releases/"* && -f "$prev/REVISION" ]]
grep -Fxq "YEZHOU_ORIGIN=https://$host" /etc/yezhou/runtime.env
incoming=$(mktemp -d "$base/releases/.incoming-XXXXXXXX")
cleanup() { rm -rf -- "$incoming"; }
trap cleanup EXIT
cat > "$incoming/bundle.tar.gz"
printf '%s  %s\n' "$expected" "$incoming/bundle.tar.gz" | sha256sum --check --status
new="$base/releases/$revision"
run_service() {
    sudo -n -u yezhou bash -c 'set -ea; umask 077; source /etc/yezhou/runtime.env; exec /opt/yezhou/runtime/bin/python3 -B -m "$@"' -- "$@"
}
check_release() {
    local version="$1"
    curl -fsS --retry 10 --retry-all-errors --retry-delay 1 --max-time 8 \
        -H "Host: $host" http://127.0.0.1:18421/api/health | grep -F "\"version\":\"$version\""
    systemctl is-active yezhou-worker.service yezhou-api.service
    for page in / /ops/; do
        curl -fsS --max-time 8 -H "Host: $host" "http://127.0.0.1:18421$page" | grep -F '<title>'
    done
}
if [[ "$prev" == "$new" ]]; then
    check_release "$revision"
    exit 0
fi
install -d -m 0755 "$incoming/tree"
tar --no-same-owner --no-same-permissions -xf "$incoming/bundle.tar.gz" -C "$incoming/tree"
[[ $(cat "$incoming/tree/REVISION") == "$revision" ]]
for file in dist-live/index.html dist-live/ops/index.html infra/live/yezhou-api.service infra/live/yezhou-worker.service infra/live/yezhou-api.socket; do
    test -f "$incoming/tree/$file"
done
if [[ -e "$new" ]]; then
    diff -qr "$incoming/tree" "$new"
else
    mv -T "$incoming/tree" "$new"
fi
# Snapshot the previous schema first. Only compatible, additive migrations are allowed here.
cd "$prev"
run_service services.live.recovery backup
cd "$new"
run_service services.live init
switch_release() {
    local directory="$1"
    local listener="$directory/infra/live/yezhou-api.socket"
    if [[ ! -f "$listener" && -f /etc/systemd/system/yezhou-api.socket ]]; then
        # The first upgrade can still roll back to the pre-socket service.
        systemctl stop yezhou-api.socket yezhou-api.service
        systemctl disable yezhou-api.socket
        rm -f /etc/systemd/system/yezhou-api.socket
    fi
    ln -sfn "$directory" "$base/next"
    mv -Tf "$base/next" "$base/current"
    install -m 0644 "$directory"/infra/live/yezhou-{worker,api}.service /etc/systemd/system/
    if [[ -f "$listener" ]]; then
        install -m 0644 "$listener" /etc/systemd/system/
    fi
    systemctl daemon-reload
    if [[ -f "$listener" ]] && ! systemctl is-active --quiet yezhou-api.socket; then
        systemctl enable yezhou-api.socket
        systemctl stop yezhou-api.service
        systemctl start yezhou-api.socket
    fi
    systemctl restart yezhou-worker.service yezhou-api.service
}
rollback() {
    trap - ERR
    echo '新版本未通过健康检查，切回上一个版本' >&2
    switch_release "$prev"
    check_release "$(cat "$prev/REVISION")"
    exit 1
}
trap rollback ERR
switch_release "$new"
check_release "$revision"
trap - ERR
printf '%s\n' "$prev" > "$base/rollback/prior"
