# Автодеплой main

GitHub отправляет `push` на `/api/deploy/github`. FastAPI проверяет подпись тела
по `GITHUB_WEBHOOK_SECRET`, событие, ветку `main` и имя репозитория. Только после
этого он создаёт файл `/var/lib/freefood/deploy/request`.

`freefood-deploy.path` замечает файл и запускает `freefood-deploy.service`.
Сервис выполняет `/opt/freefood/bin/deploy-main.sh` отдельно от FastAPI, поэтому
перезапуск API не обрывает сборку. Скрипт клонирует `main` по ключу только для
чтения, устанавливает зависимости, собирает фронт, переключает ссылку бэкенда,
проверяет HTTP и только затем переключает ссылку фронта. База данных остаётся в
`/var/lib/freefood`.

Для Telegram Web сервер выставляет auth-cookie с `SameSite=None; Secure`.
FastAPI проверяет `Origin` у изменяющих запросов с cookie: разрешён только
origin из `TELEGRAM_MINI_APP_URL`. Локальный HTTP оставляет `SameSite=Lax`.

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
