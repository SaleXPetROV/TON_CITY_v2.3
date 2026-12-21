#!/usr/bin/env bash
# GRAM City — перевод MongoDB (служба mongod, Ubuntu) в replica set из одного узла.
#
# Зачем: с этапа 6 деньги, производство и версии рецептов пишутся в транзакциях MongoDB, а транзакции
# работают только в replica set. На standalone бэкенд падает при старте («Transaction numbers are only allowed
# on a replica set member»), supervisor перезапускает его по кругу, nginx отвечает 502.
#
#   sudo deploy/mongo-replica-set.sh
#
# Что делает (каждый шаг с проверкой; при ошибке возвращает прежние настройки):
#   1. проверяет администратора MongoDB (база admin, роль root или clusterAdmin) — спросит логин и пароль.
#      Не помните их — нажмите Enter: скрипт на минуту выключит авторизацию (MongoDB слушает только 127.0.0.1),
#      создаст администратора gramcity_root со случайным паролем, включит авторизацию обратно и сохранит
#      логин и пароль в /root/gramcity-mongo-admin.txt (доступ только root). При повторном запуске берёт их оттуда;
#   2. останавливает бэкенд и делает копию базы игры (mongodump) в /var/backups/gramcity/;
#   3. создаёт ключ узла /etc/mongod.key (нужен, когда включена авторизация);
#   4. добавляет в /etc/mongod.conf security.keyFile и replication.replSetName (копия — mongod.conf.bak-…);
#   5. перезапускает mongod и включает replica set (rs.initiate);
#   6. добавляет replicaSet=… в MONGO_URL бэкенда (копия — .env.bak-…) и запускает бэкенд.
# Данные игры не меняются. Повторный запуск безопасен: сделанные шаги пропускаются.
#
# Настройки (переменные окружения): APP_DIR (/var/www/gramcity), RS_NAME (rs0), MONGO_CONF (/etc/mongod.conf),
# MONGO_KEY (/etc/mongod.key), BACKEND_PROGRAM (gramcity_backend — имя в supervisor), BACKUP_DIR.
set -euo pipefail

APP_DIR="${APP_DIR:-/var/www/gramcity}"
ENV_FILE="$APP_DIR/backend/.env"
RS_NAME="${RS_NAME:-rs0}"
MONGO_CONF="${MONGO_CONF:-/etc/mongod.conf}"
MONGO_KEY="${MONGO_KEY:-/etc/mongod.key}"
BACKEND_PROGRAM="${BACKEND_PROGRAM:-gramcity_backend}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/gramcity}"
STAMP="$(date +%F-%H%M%S)"

say()  { printf '\n→ %s\n' "$*"; }
ok()   { printf '  ✓ %s\n' "$*"; }
die()  { printf '\n✗ %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "запустите через sudo: sudo $0"
for c in mongosh mongodump python3 supervisorctl systemctl openssl; do
  command -v "$c" >/dev/null || die "не найдена команда $c"
done
[ -f "$ENV_FILE" ] || die "нет файла $ENV_FILE (укажите APP_DIR=…)"
[ -f "$MONGO_CONF" ] || die "нет файла $MONGO_CONF"

APP_URL="$(grep -E '^MONGO_URL=' "$ENV_FILE" | tail -1 | cut -d= -f2- | sed -e 's/^["'\'']//' -e 's/["'\'']$//')"
[ -n "$APP_URL" ] || die "в $ENV_FILE нет MONGO_URL"
PORT="$(python3 - "$MONGO_CONF" <<'PY'
import re, sys
m = re.search(r'^\s+port:\s*(\d+)', open(sys.argv[1]).read(), re.M)
print(m.group(1) if m else 27017)
PY
)"
HOST="127.0.0.1:$PORT"

# ── 1. администратор MongoDB ──────────────────────────────────────────────────────────────────────────────
CRED_FILE="${CRED_FILE:-/root/gramcity-mongo-admin.txt}"
LOCAL_URL="mongodb://$HOST/admin?directConnection=true"
admin_url() {
  MONGO_ADMIN_URL="mongodb://$(python3 -c 'import sys,urllib.parse as u;print(u.quote(sys.argv[1],safe="")+":"+u.quote(sys.argv[2],safe=""))' "$ADMIN_USER" "$ADMIN_PASS")@$HOST/admin?directConnection=true"
}
adm() { mongosh "$MONGO_ADMIN_URL" --quiet --eval "$1"; }
wait_ping() { # url
  for _ in $(seq 1 30); do mongosh "$1" --quiet --eval 'db.runCommand({ping:1}).ok' >/dev/null 2>&1 && return 0; sleep 1; done
  return 1
}

create_admin() {
  ADMIN_USER="gramcity_root"
  ADMIN_PASS="$(openssl rand -hex 24)"
  say "Создаю администратора MongoDB «$ADMIN_USER»: на минуту выключаю авторизацию (MongoDB доступна только с этого сервера)"
  supervisorctl stop "$BACKEND_PROGRAM" >/dev/null 2>&1 || true
  local bak="$MONGO_CONF.bak-auth-$STAMP"
  cp -p "$MONGO_CONF" "$bak"
  # any exit before the end of this function puts authorization back
  trap "printf '\n✗ возвращаю прежний mongod.conf (авторизация включена)\n' >&2; cp -p '$bak' '$MONGO_CONF'; systemctl restart mongod || true" EXIT
  python3 - "$MONGO_CONF" <<'PY'
import re, sys
p = sys.argv[1]; s = open(p).read()
s = re.sub(r'^([ \t]+)authorization:[ \t]*enabled', r'\1authorization: disabled', s, flags=re.M)
s = re.sub(r'^[ \t]+keyFile:.*\n?', '', s, flags=re.M)  # a keyFile switches authorization on by itself
open(p, "w").write(s)
PY
  systemctl restart mongod || die "mongod не запустился без авторизации"
  wait_ping "$LOCAL_URL" || die "mongod не отвечает без авторизации"
  MONGO_NEW_USER="$ADMIN_USER" MONGO_NEW_PASS="$ADMIN_PASS" mongosh "$LOCAL_URL" --quiet --eval '
    const a = db.getSiblingDB("admin"), u = process.env.MONGO_NEW_USER, p = process.env.MONGO_NEW_PASS;
    const roles = [{role: "root", db: "admin"}];
    if (a.getUser(u)) a.updateUser(u, {pwd: p, roles}); else a.createUser({user: u, pwd: p, roles});
    print("created")' | grep -q created || die "не удалось создать пользователя $ADMIN_USER"
  cp -p "$bak" "$MONGO_CONF"
  trap - EXIT
  systemctl restart mongod || die "mongod не перезапустился (прежний конфиг: $bak)"
  admin_url
  wait_ping "$MONGO_ADMIN_URL" || die "mongod не отвечает после включения авторизации"
  ( umask 077; printf 'MongoDB admin (база admin, роль root)\nлогин: %s\nпароль: %s\n' "$ADMIN_USER" "$ADMIN_PASS" > "$CRED_FILE" )
  ok "администратор создан, авторизация снова включена; логин и пароль — в $CRED_FILE"
}

say "Администратор MongoDB (пользователь базы admin с ролью root или clusterAdmin)"
if [ -s "$CRED_FILE" ]; then
  ADMIN_USER="$(sed -n 's/^логин: //p' "$CRED_FILE")"; ADMIN_PASS="$(sed -n 's/^пароль: //p' "$CRED_FILE")"
  ok "беру логин и пароль из $CRED_FILE"
else
  read -r -p "  логин (не помните — нажмите Enter, скрипт создаст нового): " ADMIN_USER
  if [ -n "$ADMIN_USER" ]; then read -r -s -p "  пароль: " ADMIN_PASS; echo; fi
fi
if [ -z "$ADMIN_USER" ]; then create_admin; else admin_url; fi

adm 'db.runCommand({ping:1}).ok' >/dev/null 2>&1 || die "не удалось войти как $ADMIN_USER в базу admin. Запустите скрипт ещё раз и на вопрос о логине нажмите Enter."
ROLES="$(adm 'JSON.stringify(db.runCommand({connectionStatus:1}).authInfo.authenticatedUserRoles.map(r=>r.role))')"
case "$ROLES" in
  *'"root"'*|*'"clusterAdmin"'*|*'"clusterManager"'*) ok "вход выполнен, роли: $ROLES" ;;
  *) die "у $ADMIN_USER нет роли root/clusterAdmin (роли: $ROLES) — rs.initiate не пройдёт" ;;
esac

ALREADY="$(adm 'db.hello().setName || ""' 2>/dev/null || true)"

if [ -n "$ALREADY" ]; then
  ok "MongoDB уже в replica set «$ALREADY» — шаги 2–5 пропущены"
  RS_NAME="$ALREADY"
else
  # ── 2. бэкенд стоп + копия базы ──────────────────────────────────────────────────────────────────────────
  say "Останавливаю бэкенд ($BACKEND_PROGRAM) и делаю копию базы"
  supervisorctl stop "$BACKEND_PROGRAM" >/dev/null 2>&1 || true
  mkdir -p "$BACKUP_DIR"
  DUMP="$BACKUP_DIR/before-rs-$STAMP"
  mongodump --uri "$APP_URL" --out "$DUMP" --quiet || die "копия базы не удалась — ничего не изменено (бэкенд остановлен: sudo supervisorctl start $BACKEND_PROGRAM)"
  [ -n "$(ls -A "$DUMP" 2>/dev/null)" ] || die "копия пустая: $DUMP — ничего не изменено"
  ok "копия: $DUMP ($(du -sh "$DUMP" | cut -f1))"

  # ── 3. ключ узла ─────────────────────────────────────────────────────────────────────────────────────────
  say "Ключ узла $MONGO_KEY"
  if [ ! -s "$MONGO_KEY" ]; then
    openssl rand -base64 756 > "$MONGO_KEY"
  fi
  chown mongodb:mongodb "$MONGO_KEY"; chmod 400 "$MONGO_KEY"
  ok "готов"

  # ── 4. mongod.conf ───────────────────────────────────────────────────────────────────────────────────────
  say "Настройка $MONGO_CONF"
  CONF_BAK="$MONGO_CONF.bak-$STAMP"
  cp -p "$MONGO_CONF" "$CONF_BAK"
  python3 - "$MONGO_CONF" "$MONGO_KEY" "$RS_NAME" <<'PY'
import re, sys
path, key, rs = sys.argv[1:4]
lines = open(path).read().split("\n")

def section(name):
    for i, l in enumerate(lines):
        if re.match(rf'^{name}:\s*(#.*)?$', l):
            return i
    return None

def has_child(i, child):
    for l in lines[i + 1:]:
        if l.strip() == "" or l.lstrip().startswith("#"):
            continue
        if not l.startswith((" ", "\t")):
            return False
        if re.match(rf'^\s+{child}:', l):
            return True
    return False

i = section("security")
if i is None:
    lines += ["", "security:", f"  keyFile: {key}"]
elif not has_child(i, "keyFile"):
    lines.insert(i + 1, f"  keyFile: {key}")

i = section("replication")
if i is None:
    j = next((k for k, l in enumerate(lines) if re.match(r'^#\s*replication:\s*$', l)), None)
    block = ["replication:", f"  replSetName: {rs}"]
    if j is None:
        lines += [""] + block
    else:
        lines[j:j + 1] = block
elif not has_child(i, "replSetName"):
    lines.insert(i + 1, f"  replSetName: {rs}")
open(path, "w").write("\n".join(lines))
PY
  ok "копия старого файла: $CONF_BAK"
  grep -nE '^(security|replication):|keyFile|replSetName|authorization' "$MONGO_CONF" | sed 's/^/    /'

  # ── 5. перезапуск mongod + rs.initiate ───────────────────────────────────────────────────────────────────
  say "Перезапускаю mongod"
  restore_conf() {
    printf '\n✗ %s — возвращаю прежний mongod.conf\n' "$1" >&2
    cp -p "$CONF_BAK" "$MONGO_CONF"
    systemctl restart mongod || true
    journalctl -u mongod -n 25 --no-pager >&2 || true
    exit 1
  }
  systemctl restart mongod || restore_conf "mongod не перезапустился"
  wait_ping "$MONGO_ADMIN_URL" || restore_conf "mongod не отвечает после перезапуска"
  ok "mongod работает"

  say "Включаю replica set «$RS_NAME» ($HOST)"
  # a node started with replSetName but not initiated answers hello() without setName
  adm "db.hello().setName ? 1 : rs.initiate({_id: '$RS_NAME', members: [{_id: 0, host: '$HOST'}]}).ok" >/dev/null \
    || restore_conf "rs.initiate не прошёл"
fi

for _ in $(seq 1 30); do
  [ "$(adm 'db.hello().isWritablePrimary' 2>/dev/null)" = "true" ] && break; sleep 1
done
[ "$(adm 'db.hello().isWritablePrimary' 2>/dev/null)" = "true" ] || die "узел не стал PRIMARY — пришлите вывод: mongosh … --eval 'rs.status()'"
ok "replica set «$(adm 'db.hello().setName')», узел PRIMARY"

# ── 6. MONGO_URL бэкенда + запуск ────────────────────────────────────────────────────────────────────────────
say "Строка подключения бэкенда"
if grep -qE '^MONGO_URL=.*[?&]replicaSet=' "$ENV_FILE"; then
  ok "replicaSet уже указан"
else
  cp -p "$ENV_FILE" "$ENV_FILE.bak-$STAMP"
  python3 - "$ENV_FILE" "$RS_NAME" <<'PY'
import re, sys
path, rs = sys.argv[1:3]
out = []
for line in open(path).read().split("\n"):
    m = re.match(r'^(MONGO_URL=)(["\']?)(.*?)(\2)\s*$', line)
    if m and "replicaSet=" not in m.group(3):
        url = m.group(3)
        url += ("&" if "?" in url else "?") + f"replicaSet={rs}"
        line = f"{m.group(1)}{m.group(2)}{url}{m.group(4)}"
    out.append(line)
open(path, "w").write("\n".join(out))
PY
  ok "добавлено replicaSet=$RS_NAME (копия: $ENV_FILE.bak-$STAMP)"
fi
grep -o 'MONGO_URL=.*' "$ENV_FILE" | sed -E 's#//[^@]*@#//***:***@#' | sed 's/^/    /'

say "Запускаю бэкенд ($BACKEND_PROGRAM)"
supervisorctl start "$BACKEND_PROGRAM" >/dev/null 2>&1 || supervisorctl restart "$BACKEND_PROGRAM" >/dev/null 2>&1 || true
for _ in $(seq 1 24); do
  sleep 5
  supervisorctl status "$BACKEND_PROGRAM" | grep -q RUNNING && \
    supervisorctl tail -4000 "$BACKEND_PROGRAM" stderr | grep -q "Application startup complete" && break
done
supervisorctl status "$BACKEND_PROGRAM" | sed 's/^/    /'
echo "    последние строки лога:"
supervisorctl tail -4000 "$BACKEND_PROGRAM" stderr | grep -E "startup complete|startup failed|Traceback|Error|ERROR" | tail -8 | sed 's/^/    /'

if supervisorctl tail -4000 "$BACKEND_PROGRAM" stderr | tail -60 | grep -q "Application startup complete"; then
  printf '\n✅ Готово: MongoDB в replica set, бэкенд запущен.\n'
else
  printf '\n⚠ MongoDB переведена, но бэкенд ещё не сообщил о запуске. Пришлите вывод:\n'
  printf '   sudo supervisorctl tail -8000 %s stderr | tail -80\n' "$BACKEND_PROGRAM"
fi
