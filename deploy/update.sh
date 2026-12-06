#!/usr/bin/env bash
# GRAM City — обновление сервера без страницы 403 (подробно: deploy/UPDATE.md).
#
#   deploy/update.sh              git pull + новая сборка фронтенда + перезапуск бэкенда
#   deploy/update.sh --no-pull    то же без git pull (файлы уже загружены)
#
# Фронтенд собирается в отдельную папку frontend/build.next, пока игроки пользуются старой сборкой,
# и подменяет frontend/build одним переименованием в самом конце. Старые файлы /static остаются в новой
# сборке: у игрока, у которого игра уже открыта, страницы продолжают загружаться.
# Команда перезапуска бэкенда — переменная RESTART_BACKEND (по умолчанию systemd-служба gram-backend):
#   RESTART_BACKEND="sudo supervisorctl restart backend" deploy/update.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RESTART_BACKEND="${RESTART_BACKEND:-sudo systemctl restart gram-backend}"
cd "$ROOT"

if [ "${1:-}" != "--no-pull" ]; then
  echo "→ git pull"
  git pull --ff-only
fi

echo "→ сборка фронтенда в frontend/build.next (сайт пока работает на старой сборке)"
cd "$ROOT/frontend"
if [ -f yarn.lock ]; then yarn install --frozen-lockfile; else npm install --legacy-peer-deps --no-audit --no-fund; fi
rm -rf build.next
BUILD_PATH=build.next INLINE_RUNTIME_CHUNK=false npx craco build
BUILD_PATH=build.next node scripts/csp.js
[ -s build.next/index.html ] || { echo "✗ сборка не удалась: build.next/index.html нет — сайт не тронут" >&2; exit 1; }

# файлы старой сборки — тем, у кого игра уже открыта (имена с хешем, не пересекаются с новыми).
# Только её собственные файлы из asset-manifest.json: унаследованные от более ранних сборок не копятся.
if [ -f build/asset-manifest.json ]; then
  node -e 'const m = require("./build/asset-manifest.json");
    for (const f of Object.values(m.files || {})) if (f.startsWith("/static/")) console.log(f.slice(1));' |
  while IFS= read -r f; do
    if [ -f "build/$f" ] && [ ! -e "build.next/$f" ]; then mkdir -p "build.next/$(dirname "$f")" && cp "build/$f" "build.next/$f"; fi
  done
fi

echo "→ подмена сборки"
rm -rf build.prev
if [ -d build ]; then mv build build.prev; fi
mv build.next build

echo "→ перезапуск бэкенда: $RESTART_BACKEND"
cd "$ROOT"
$RESTART_BACKEND
if command -v nginx >/dev/null 2>&1; then sudo nginx -t && sudo nginx -s reload; fi
echo "✓ готово. Предыдущая сборка — frontend/build.prev (вернуть: mv frontend/build frontend/build.bad && mv frontend/build.prev frontend/build)"
