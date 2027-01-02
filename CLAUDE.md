# GRAM CITY (TON_CITY_v2.3) — как работать с проектом

Экономическая игра-город на TON: веб + Telegram Mini App.
- `backend/` — FastAPI + MongoDB (motor), точка входа `server.py` (только сборка), маршруты — `api/` и `routes/`; карта файлов — `backend/ARCHITECTURE.md`.
- `frontend/` — React (CRA + craco), алиас `@/` = `frontend/src`.
- `documentation/` — справочник игрока; синхронизируется с GitBook (Git Sync, ветка main).

## Порядок работы (агенты и инструменты)
- **Поиск по коду** — сначала Graphify (`query_graph`, `graphify_find`, `graphify_callers`, `graphify_impact`), потом grep.
  Для широкого поиска «где ещё это встречается» — агент **Explore**.
- **Крупная функция** (турниры, инвестиции, новая экономика) — сначала агент **Plan**, затем параллельные агенты
  (general-purpose / fork): бэкенд, фронтенд и тесты отдельно.
- **Перед выдачей изменений** — `/code-review` по изменённым файлам; найденные ошибки исправить.
- **Деньги и доступ** (вывод, бонусный счёт, инвестиции, авторизация, админка) — `/security-review`,
  при наличии доступа — проверка Strix (skills `find-security-vulnerabilities-in-code`, `api-security-testing`).
- **После правок** — `/simplify` для изменённого кода.
- **Отчёты и графики** — skill `dataviz`; страницы для команды — Artifacts.
- **Справочник** — тексты в `backend/wiki_content/{lang}.py` (9 языков), после правок поднять `SEED_REV`
  (`routes/wiki.py`), перегенерировать `documentation/` (`tools/docs/gen_wiki_docs.py`) и обновить GitBook
  через change request. `documentation/` в репозитории — всегда вывод генератора байт в байт (тест
  `tests/test_wiki_gitbook.py`): коммит GITBOOK-N из GitHub поверх неё не копировать (в нём формат GitBook).

## Правила проекта
- Названия ресурсов для игрока — только из `core.chest_notify.RES_NAMES` через `core.notif_i18n.resource_label()`.
- Картинки ресурсов — `frontend/public/sprites/resources/<id>.webp` (21 шт.), подарочные усилители Т3
  (`<id>_tutorial`) — `sprites/resources/boost/<id>.webp`. Во фронтенде значок ресурса — только через
  `<ResIcon id=… />` (`components/ResIcon.jsx`), не эмодзи `getResource(id).icon`.
  Обычные усилители (auto_shift, warehouse_guard, repair_all, streak_shield, xp_x2) — `sprites/boosters/<kind>.webp`,
  компонент `<BoosterIcon kind=… />`. Название подарочного Т3 — `boosterName(id, lang)` («Усилитель «Нейро-ядро»»).
- «Склад → Усилители» показывает только подарочные Т3 (`*_tutorial`); активация `*_tutorial` тратит только подарок.
- В проект не кладём скриншоты и макеты страниц — только то, что использует игра.
- Тесты бэкенда: `cd backend && MONGO_URL=mongodb://localhost:27017 DB_NAME=test_db python -m pytest -q`.
