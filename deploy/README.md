# Автодеплой main

GitHub отправляет `push` на `/api/deploy/github`. FastAPI проверяет подпись тела
по `GITHUB_WEBHOOK_SECRET`, событие, ветку `main` и имя репозитория. Только после
этого он создаёт файл `/var/lib/freefood/deploy/request`.

`freefood-deploy.path` замечает файл и запускает `freefood-deploy.service`.
Сервис выполняет `/opt/freefood/bin/deploy-main.sh` отдельно от FastAPI, поэтому
перезапуск API не обрывает сборку. Скрипт клонирует `main` по ключу только для
чтения, устанавливает зависимости и собирает фронт. Перед миграциями он
останавливает бэкенд и сохраняет SQLite через backup API в
`/var/lib/freefood/backups`. Затем переключает ссылку бэкенда, применяет миграции
при запуске сервиса, проверяет HTTP и только после этого переключает фронт.
При ошибке запуска возвращаются вместе прежняя БД и прежний код.

Для Telegram Web сервер выставляет auth-cookie с `SameSite=None; Secure`.
FastAPI проверяет `Origin` у изменяющих запросов с cookie: разрешён только
origin фронтенда из `TELEGRAM_MINI_APP_URL` или `VK_MINI_APP_URL`.
Origin сайта VK добавлять не нужно: запросы фрейма идут от нашего фронтенда.
Локальный HTTP оставляет `SameSite=Lax`.

Для VK задайте `VK_APP_ID`, `VK_APP_SECRET`, `VK_BOT_TOKEN`, `VK_GROUP_ID`
и `VK_MINI_APP_URL` в серверном `.env`. ID сообщества для запроса разрешения
на сообщения фронтенд получает в профиле от API. Отдельная сборка VK не нужна.
Позиция очереди VK хранится рядом с SQLite в `vk-bot/`, на сервере это
`/var/lib/freefood/vk-bot`. Каталог релиза остаётся доступен только для чтения.

## Настройка GitHub

1. Добавить публичный ключ сервера в `Settings → Deploy keys` репозитория.
   Доступ на запись ключу не нужен.
2. В `Settings → Webhooks → Add webhook` задать:
   - Payload URL: `https://freefood.a4dev.ru/api/deploy/github`
   - Content type: `application/json`
   - Secret: то же значение, что `GITHUB_WEBHOOK_SECRET` в `/etc/freefood/.env`
   - SSL verification: включено
   - Events: только `push`
   - Active: включено

Ответ `202` означает, что запрос поставлен в очередь. Итог сборки смотрят через
`journalctl -u freefood-deploy.service -n 100 --no-pager` и состояние через
`systemctl status freefood-deploy.service`.

## Автодеплой home

Установите `deploy-home.sh` командой `install -o root -g root -m 0750` в
`/opt/freefood-home/bin/deploy-home.sh`, а
`freefood-home-deploy.path` и `freefood-home-deploy.service` — в
`/etc/systemd/system/`. Затем выполните `systemctl daemon-reload` и
`systemctl enable --now freefood-home-deploy.path`. Сервис бэкенда должен читать
секреты из `/etc/freefood-home/.env` через `EnvironmentFile`; скрипт деплоя этот
файл не копирует и требует, чтобы `DATABASE_NAME` указывал абсолютный путь внутри
`/var/lib/freefood-home`.
Node.js берётся из `/opt/freefood-home/node/bin`; системный Node.js для деплоя
не требуется.

Добавьте GitHub Deploy key репозитория `alihor123/freefood` с доступом только для
чтения в `/root/.ssh/freefood_home_deploy`. Для GitHub webhook используйте тот же
проверенный endpoint `/api/deploy/github`, секрет из `/etc/freefood-home/.env`,
событие `push` и ветку, которую обрабатывает backend webhook. После успешной
проверки подписи backend должен создать
`/var/lib/freefood-home/deploy/request`. Логи: `journalctl -u freefood-home-deploy.service -n 100 --no-pager`.
