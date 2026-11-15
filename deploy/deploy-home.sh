#!/usr/bin/env bash
# Собирает home в новой папке и переключает ссылки после успешной сборки.
set -Eeuo pipefail

app_root=/opt/freefood-home
export PATH="$app_root/node/bin:$PATH"
web_root=/var/www/freefood-home
state_root=/var/lib/freefood-home
request_file="$state_root/deploy/request"
env_file=/etc/freefood-home/.env
repo=git@github.com:alihor123/freefood.git
build_dir="$app_root/releases/.building-$$"
service=freefood-home-backend.service
old_backend=
old_web=
database_backup=
service_stopped=false
rollback_started=false
migration_started=false

# Не допускаем параллельные сборки home.
exec 9>/run/lock/freefood-home-deploy.lock
flock 9
old_backend=$(readlink -f "$app_root/current")
old_web=$(readlink -f "$web_root/dist")
rm -f "$request_file"

# Ключ имеет доступ только на чтение репозитория.
export GIT_SSH_COMMAND='ssh -i /root/.ssh/freefood_home_deploy -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes'
trap 'rm -rf -- "$build_dir"' EXIT
git clone --quiet --depth 1 --branch main "$repo" "$build_dir"
commit=$(git -C "$build_dir" rev-parse --short=12 HEAD)
release_name="auto-$commit-$(date +%Y%m%d%H%M%S)"
backend_release="$app_root/releases/$release_name"
web_release="$web_root/releases/$release_name"

# Собираем фронтенд до остановки сервиса.
cd "$build_dir/frontend"
npm ci --no-audit --no-fund
npm run build
mkdir -p "$web_release"
cp -a "$build_dir/frontend/dist/." "$web_release/"

# Окружение создаём по окончательному пути: .venv содержит абсолютные пути.
rm -rf -- "$build_dir/frontend/node_modules" "$build_dir/frontend/dist" "$build_dir/.git"
mv "$build_dir" "$backend_release"
trap - EXIT
cd "$backend_release/backend"
/home/alihor/.local/bin/uv sync --frozen --no-dev \
    --python /opt/freefood-home/python/cpython-3.13.18-linux-x86_64-gnu/bin/python3.13
runuser -u freefood-home -- "$backend_release/backend/.venv/bin/python" --version
ln -s "$state_root/logs" "$backend_release/backend/logs"
install -d -o freefood-home -g freefood-home -m 0750 "$state_root/logs"

# Получаем только DATABASE_NAME из EnvironmentFile, не загружая секреты в shell.
database_name=$(awk -F= '
    /^[[:space:]]*#/ { next }
    $1 == "DATABASE_NAME" {
        sub(/^[^=]*=/, "")
        gsub(/^[[:space:]]+|[[:space:]]+$/, "")
        if ($0 ~ /^".*"$/ || $0 ~ /^\047.*\047$/) $0 = substr($0, 2, length($0) - 2)
        print
        exit
    }
' "$env_file")
if [[ -z "$database_name" ]]; then
    echo "DATABASE_NAME is missing from $env_file" >&2
    exit 1
fi
if [[ "$database_name" != /* || "$database_name" != "$state_root/"* ]]; then
    echo "DATABASE_NAME must be an absolute path inside $state_root" >&2
    exit 1
fi
database=$database_name
if [[ ! -f "$database" ]]; then
    echo "Database file does not exist: $database" >&2
    exit 1
fi

# Возвращает согласованную пару прежнего кода и прежней базы.
rollback_release() {
    [[ "$rollback_started" == false ]] || return 0
    rollback_started=true
    rollback_status=0
    systemctl stop "$service" || true
    if [[ "$migration_started" == true && -n "$database_backup" && -f "$database_backup" ]]; then
        if ! "$backend_release/backend/.venv/bin/python" - "$database_backup" "$database" <<'PY'
import sqlite3
import sys

with sqlite3.connect(sys.argv[1]) as source, sqlite3.connect(sys.argv[2]) as target:
    source.backup(target)
    result = target.execute("PRAGMA integrity_check").fetchone()[0]
    if result != "ok":
        raise SystemExit(f"Restored SQLite integrity check failed: {result}")
PY
        then
            rollback_status=1
        fi
    fi
    rm -f "$app_root/current.next" "$web_root/dist.next"
    ln -s "$old_backend" "$app_root/current.next" && mv -Tf "$app_root/current.next" "$app_root/current" || rollback_status=1
    ln -s "$old_web" "$web_root/dist.next" && mv -Tf "$web_root/dist.next" "$web_root/dist" || rollback_status=1
    systemctl start "$service" || rollback_status=1
    return "$rollback_status"
}

on_error() {
    status=$?
    trap - ERR
    if [[ "$service_stopped" == true ]]; then
        rollback_release || echo "Automatic rollback failed; inspect $service and database $database" >&2
    fi
    exit "$status"
}
trap on_error ERR

# Останавливаем запись и проверяем целостность SQLite до миграций.
service_stopped=true
systemctl stop "$service"
database_backup="$state_root/backups/before-$release_name.db"
install -d -o root -g root -m 0700 "$state_root/backups"
"$backend_release/backend/.venv/bin/python" - "$database" "$database_backup" <<'PY'
import sqlite3
import sys

with sqlite3.connect(sys.argv[1]) as source:
    result = source.execute("PRAGMA integrity_check").fetchone()[0]
    if result != "ok":
        raise SystemExit(f"SQLite integrity check failed: {result}")
    with sqlite3.connect(sys.argv[2]) as backup:
        source.backup(backup)
        result = backup.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise SystemExit(f"SQLite backup integrity check failed: {result}")
PY
chmod 600 "$database_backup"

migration_started=true
rm -f "$app_root/current.next"
ln -s "$backend_release" "$app_root/current.next"
mv -Tf "$app_root/current.next" "$app_root/current"
systemctl restart "$service"

ready=false
for attempt in $(seq 1 30); do
    if curl --silent --fail http://127.0.0.1:8100/openapi.json >/dev/null; then
        ready=true
        break
    fi
    sleep 2
done
if [[ "$ready" != true ]]; then
    echo "Home backend did not become healthy" >&2
    false
fi

# Переключаем фронтенд только после проверки нового бэкенда.
rm -f "$web_root/dist.next"
ln -s "$web_release" "$web_root/dist.next"
mv -Tf "$web_root/dist.next" "$web_root/dist"
trap - ERR
echo "Deployed home at $commit"
