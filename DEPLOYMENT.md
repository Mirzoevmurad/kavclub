# Развёртывание Kavclub на собственный VPS

Для Ubuntu/Debian. Бот работает как systemd-сервис и автоматически рестартует при падении.

## Быстрый старт

На VPS под root:

```bash
# 1. Скачать скрипт
curl -fsSL https://raw.githubusercontent.com/Mirzoevmurad/kavclub/main/scripts/deploy_vps.sh -o deploy.sh

# 2. Положить токен (из @BotFather) в переменную окружения и запустить
sudo TELEGRAM_BOT_TOKEN="111...:AAE..." bash deploy.sh
```

Готово. Проверить:

```bash
sudo systemctl status kavclub
sudo journalctl -u kavclub -f
```

Зайдите в Telegram, напишите боту `/start` — ответит сразу.

## Что делает скрипт

- Ставит `python3-venv`, `git`.
- Создаёт системного пользователя `kavclub` без shell.
- Клонирует/обновляет репозиторий в `/opt/kavclub`.
- Делает venv и ставит зависимости.
- Записывает `/etc/kavclub.env` с токеном (права `600`, только root и сервис).
- Создаёт systemd-юнит `kavclub.service` с автоперезапуском.

## Переменные окружения (передавать в `sudo …bash deploy.sh`)

| Переменная | По умолчанию | Описание |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | *(обязательно при первом запуске)* | Токен бота |
| `ADMIN_IDS` | *(пусто)* | Telegram user_id админов через запятую |
| `REPO_URL` | `https://github.com/Mirzoevmurad/kavclub.git` | Откуда клонировать |
| `BRANCH` | `main` | Какую ветку деплоить |
| `APP_DIR` | `/opt/kavclub` | Куда клонировать |
| `APP_USER` | `kavclub` | Пользователь сервиса |
| `SERVICE_NAME` | `kavclub` | Имя systemd-юнита |
| `ANSWER_TIMEOUT` | `20` | Таймаут на ответ в секундах |
| `BLITZ_QUESTIONS` | `10` | Количество вопросов в блице |
| `MARATHON_QUESTIONS` | `30` | Количество вопросов в марафоне |

## Обновление после изменений в репо

Повторный запуск безопасен — подтянет свежий `main`, пересоберёт зависимости и перезапустит сервис:

```bash
sudo bash /root/deploy.sh
# или без пересохранения токена, если уже лежит в /etc/kavclub.env
```

Токен пересохраняется только если `TELEGRAM_BOT_TOKEN` передан в окружении; иначе остаётся старый.

## Управление

```bash
sudo systemctl status kavclub       # статус
sudo systemctl restart kavclub      # перезапуск
sudo systemctl stop kavclub         # остановка
sudo journalctl -u kavclub -f       # логи в реальном времени
```

## Хранилище данных

- SQLite-файл: `/opt/kavclub/data/kavclub.sqlite` (переживает рестарт).
- База вопросов: `/opt/kavclub/data/questions.json` (обновляется при `git pull` при повторном запуске deploy.sh).

Если хочется сохранить SQLite при пересборке — путь можно переопределить в `/etc/kavclub.env` переменной `DB_PATH`.
