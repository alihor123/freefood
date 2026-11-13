#!/usr/bin/env bash
# Собирает main в новой папке и переключает рабочие ссылки только после успешной сборки.
set -Eeuo pipefail

app_root=/opt/freefood
web_root=/var/www/freefood
request_file=/var/lib/freefood/deploy/request
repo=git@github.com:alihor123/freefood.git
build_dir="$app_root/releases/.building-$$"
old_backend=$(readlink -f "$app_root/current")

# Один деплой за раз; новые push остаются в очереди systemd.path.
exec 9>/run/lock/freefood-deploy.lock
flock 9
rm -f "$request_file"

# Ключ даёт серверу только чтение одного репозитория GitHub.
export GIT_SSH_COMMAND='ssh -i /root/.ssh/freefood_deploy -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes'
trap 'rm -rf "$build_dir"' EXIT
git clone --quiet --depth 1 --branch main "$repo" "$build_dir"
commit=$(git -C "$build_dir" rev-parse --short=12 HEAD)
release_name="auto-$commit-$(date +%Y%m%d%H%M%S)"
backend_release="$app_root/releases/$release_name"
web_release="$web_root/releases/$release_name"

# Создаём отдельное окружение Python и собираем фронт до переключения ссылок.
cd "$build_dir/backend"
# Python берём из /opt: системный пользователь freefood не может читать /root.
/root/.local/bin/uv sync --frozen --no-dev \
    --python /opt/freefood/python/cpython-3.13.13-linux-x86_64-gnu/bin/python3.13
# Проверяем права до переключения systemd на новый релиз.
runuser -u freefood -- "$build_dir/backend/.venv/bin/python" --version
# Сервису разрешена запись логов в /var/lib/freefood, а не в каталог релиза.
ln -s /var/lib/freefood/logs "$build_dir/backend/logs"
cd "$build_dir/frontend"
npm ci --no-audit --no-fund
npm run build

mkdir -p "$web_release"
cp -a "$build_dir/frontend/dist/." "$web_release/"
# Исходники остаются для отката, а временные файлы npm не занимают диск релизов.
rm -rf -- "$build_dir/frontend/node_modules" "$build_dir/frontend/dist" "$build_dir/.git"
mv "$build_dir" "$backend_release"
trap - EXIT

# Бэкенд сначала должен подняться с новыми миграциями и ответить на HTTP.
ln -s "$backend_release" "$app_root/current.next"
mv -Tf "$app_root/current.next" "$app_root/current"
if ! systemctl restart freefood-backend.service; then
    ln -s "$old_backend" "$app_root/current.next"
    mv -Tf "$app_root/current.next" "$app_root/current"
    systemctl restart freefood-backend.service
    exit 1
fi

ready=false
for attempt in $(seq 1 30); do
    if curl --silent --fail http://127.0.0.1:8002/openapi.json >/dev/null; then
        ready=true
        break
    fi
    sleep 2
done
if [[ "$ready" != true ]]; then
    ln -s "$old_backend" "$app_root/current.next"
    mv -Tf "$app_root/current.next" "$app_root/current"
    systemctl restart freefood-backend.service
    exit 1
fi

# Nginx читает dist по ссылке. Переключаем её лишь после проверки бэкенда.
ln -s "$web_release" "$web_root/dist.next"
mv -Tf "$web_root/dist.next" "$web_root/dist"
echo "Deployed main at $commit"
