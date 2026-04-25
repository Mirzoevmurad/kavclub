#!/usr/bin/env bash
# Установка / обновление kavclub-бота на Ubuntu/Debian VPS.
#
# Запуск (под root):
#   curl -fsSL https://raw.githubusercontent.com/Mirzoevmurad/kavclub/main/scripts/deploy_vps.sh -o deploy.sh
#   sudo TELEGRAM_BOT_TOKEN="1234:AAE..." bash deploy.sh
#
# Повторный запуск безопасен (идемпотентно обновит код и перезапустит сервис).
# Если TELEGRAM_BOT_TOKEN не передан при повторном запуске — используется сохранённый /etc/kavclub.env.

set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/Mirzoevmurad/kavclub.git}"
BRANCH="${BRANCH:-main}"
APP_DIR="${APP_DIR:-/opt/kavclub}"
APP_USER="${APP_USER:-kavclub}"
SERVICE_NAME="${SERVICE_NAME:-kavclub}"
ENV_FILE="/etc/${SERVICE_NAME}.env"

ANSWER_TIMEOUT="${ANSWER_TIMEOUT:-20}"
BLITZ_QUESTIONS="${BLITZ_QUESTIONS:-10}"
MARATHON_QUESTIONS="${MARATHON_QUESTIONS:-30}"
ADMIN_IDS="${ADMIN_IDS:-}"

log() { echo -e "\033[1;34m[kavclub]\033[0m $*"; }
die() { echo -e "\033[1;31m[error]\033[0m $*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || die "Запустите скрипт под root (sudo)."

log "Обновляю apt и ставлю зависимости..."
apt-get update -y
apt-get install -y python3 python3-venv python3-pip git ca-certificates

if ! id -u "$APP_USER" >/dev/null 2>&1; then
    log "Создаю системного пользователя $APP_USER..."
    useradd --system --create-home --shell /usr/sbin/nologin "$APP_USER"
fi

if [[ -d "$APP_DIR/.git" ]]; then
    log "Обновляю репозиторий в $APP_DIR..."
    sudo -u "$APP_USER" git -C "$APP_DIR" remote set-url origin "$REPO_URL"
    sudo -u "$APP_USER" git -C "$APP_DIR" fetch --depth 1 origin "$BRANCH"
    # reset на FETCH_HEAD (а не origin/$BRANCH): при depth 1 клоне от другой ветки
    # tracking-ref origin/$BRANCH может отсутствовать
    sudo -u "$APP_USER" git -C "$APP_DIR" reset --hard FETCH_HEAD
else
    log "Клонирую $REPO_URL → $APP_DIR..."
    mkdir -p "$APP_DIR"
    chown "$APP_USER:$APP_USER" "$APP_DIR"
    sudo -u "$APP_USER" git clone --depth 1 --branch "$BRANCH" "$REPO_URL" "$APP_DIR"
fi

log "Устанавливаю Python-зависимости в venv..."
sudo -u "$APP_USER" python3 -m venv "$APP_DIR/.venv"
sudo -u "$APP_USER" "$APP_DIR/.venv/bin/pip" install --upgrade pip wheel
sudo -u "$APP_USER" "$APP_DIR/.venv/bin/pip" install -r "$APP_DIR/requirements.txt"

# --- EnvironmentFile -----------------------------------------------------
# Если токен передан в env скрипта — перезаписываем. Иначе сохраняем старый.
if [[ -n "${TELEGRAM_BOT_TOKEN:-}" ]]; then
    log "Пишу $ENV_FILE..."
    umask 077
    cat >"$ENV_FILE" <<ENV
TELEGRAM_BOT_TOKEN=${TELEGRAM_BOT_TOKEN}
ADMIN_IDS=${ADMIN_IDS}
ANSWER_TIMEOUT=${ANSWER_TIMEOUT}
BLITZ_QUESTIONS=${BLITZ_QUESTIONS}
MARATHON_QUESTIONS=${MARATHON_QUESTIONS}
ENV
    chmod 600 "$ENV_FILE"
    umask 022
elif [[ ! -f "$ENV_FILE" ]]; then
    die "Не найден $ENV_FILE. Первый запуск — укажите TELEGRAM_BOT_TOKEN в окружении."
else
    log "Использую существующий $ENV_FILE (токен не перезаписывается)."
fi

log "Пишу systemd-юнит /etc/systemd/system/${SERVICE_NAME}.service..."
cat >"/etc/systemd/system/${SERVICE_NAME}.service" <<UNIT
[Unit]
Description=Kavclub Telegram Quiz Bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=${APP_USER}
Group=${APP_USER}
WorkingDirectory=${APP_DIR}
EnvironmentFile=${ENV_FILE}
Environment=PYTHONUNBUFFERED=1
Environment=HOME=${APP_DIR}
ExecStart=${APP_DIR}/.venv/bin/python ${APP_DIR}/bot.py
Restart=on-failure
RestartSec=5
# базовая sandbox-настройка
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=${APP_DIR}

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl enable --now "${SERVICE_NAME}.service"
systemctl restart "${SERVICE_NAME}.service"

sleep 2
if systemctl is-active --quiet "${SERVICE_NAME}.service"; then
    log "Сервис запущен. Напишите боту /start — должен ответить."
else
    die "Сервис не запустился. Логи: journalctl -u ${SERVICE_NAME} -n 80 --no-pager"
fi

echo
echo "============================================================"
log "Готово."
echo "Статус:  systemctl status ${SERVICE_NAME}"
echo "Логи:    journalctl -u ${SERVICE_NAME} -f"
echo "Обновить:  sudo bash $(readlink -f "$0")"
echo "============================================================"
