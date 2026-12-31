# Деплой

На сервере нужны Docker с compose и домен, который уже указывает на этот сервер.

```bash
git clone <repo> expense-tracker && cd expense-tracker
cp .env.example .env        # ключ API, логин, хеш пароля, SECRET_KEY, DOMAIN, CERTBOT_EMAIL
./init-letsencrypt.sh       # один раз: первый сертификат
```

В `nginx.conf.template` есть блоки `server` соседних проектов (`todo.` и `food.expense-tracker.site`) с их сертификатами.
На новом сервере сначала убери эти блоки: без файлов сертификатов nginx не запустится.

Обновление: `./deploy.sh` на сервере, он забирает код из git, пересобирает образ и перезапускает контейнеры.
Сертификат продлевает контейнер certbot.

Хеш пароля для `AUTH_PASSWORD_HASH`:

```bash
uv run python scripts/hash_password.py "твой-пароль"
```

Тот же nginx (`nginx.conf.template`) отдаёт и соседние проекты на этом сервере. Они подключаются к docker-сети
`expense-tracker_default`, и nginx находит их по имени контейнера в момент запроса, поэтому сосед может быть выключен.
