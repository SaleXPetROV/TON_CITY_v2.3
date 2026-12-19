# Испытания этапа 6 · 19 декабря 2026 года

| Проверка | Результат |
|---|---|
| Сервер, целевой набор | 463 passed, 104 warnings in 195.92s (0:03:15) |
| Компиляция Python | compileall без ошибок |
| Чистая установка клиента | 1 513 пакетов, npm ci из кэша с отключёнными установочными скриптами |
| React | 18 тестов в 5 наборах, 8,49 с |
| Сборка клиента | Завершилась с предупреждениями ESLint, включая зависимости React hooks |
| Карта API | 963 сочетания метода и пути, 851 путь OpenAPI, 0 неразобранных и 0 несопоставленных |
| Реестр | 53 ID, 10 WP, 284 привязки к определениям Python. В панели проверены фильтры, сброс, поиск и раскрытие карточки |
| Экономическая модель | 825 сценариев, 53 590 игровых суток. Все 15 CSV и manifest.json побайтно совпали с предыдущим запуском |

Проверку начали в чистой распаковке с 460 серверными тестами. После добавления трёх проверок повторно выполнен расширенный набор. 12 тестов из test_stage6.py входят в итог, отдельно прибавлять их к 463 не нужно. Код клиента между сборкой и выдачей не менялся. Итоговый архив сверен с проверенными файлами. Протоколы прошлых этапов сохранены ниже.

## Что именно проверено

1. H7 и H13. Нулевой фонд, бонусы вне залога, возвращённая повторная покупка, конкуренция под один залог, ручная оплата с повтором, резерв после смены владельца, платёж из выручки и повтор дневного удержания. Обработан 501-й кредит. Имитированный отказ бухгалтерской записи отменил изменение остатков.
2. H8. Недостаток денег у партнёра приводит к ручной проверке. После пополнения за десять одновременных попыток выполнен один возврат. Отдельно проверена старая выплата без разрешения на автоматическую отмену.
3. M14. Публикация на двух процессах, конфликт версий, чтение новым процессом, ошибка при записи и возврат к исходным значениям. Проверены исходные рецепты.
4. M5. На синтетических записях найдены три отрицательных числа и две группы дубликатов, исходные данные сохранены. На базе владельца отчёт не запускался.
5. L7. Заполненный склад и повторное получение проверены в серверных тестах. Компоненты банка, кредита и награды проверены отдельно с учебными данными. В браузере при пополнении на 500 сумма резерва и доступный лимит изменились с 2 000 до 2 500 CITY. Причина ожидания сменилась на «Награда получена». При ширине 360 px элементы помещаются на экране.

## Ограничения

Использовались Python 3.12.14, одноузловой MongoDB 7.0.14 replica set, синтетические данные и имитации внешних зависимостей. Это целевой набор регрессий. Остальные исторические тесты репозитория не запускались целиком. В предупреждениях Python есть устаревшие обработчики FastAPI. Нет сквозного теста авторизации Telegram, реальных внешних выплат, нагрузочной проверки на 100 тыс. игроков, миграции и восстановления на копии базы владельца.

## Повтор прогона

Начать в backend в Bash или Zsh с установленными зависимостями и отдельной локальной MongoDB для одноразовых тестовых баз. Путь к npm-кэшу относится к проверочному стенду. При первой установке без этого кэша убрать --offline и указать свой путь.

```bash
export MONGO_URL=mongodb://127.0.0.1:27981 DB_NAME=test_gram_isolated
export GRAM_TEST_MONGO="$MONGO_URL" GRAM_TUTORIAL_REAL=1 REACT_APP_BACKEND_URL=http://127.0.0.1:18981
python -m pytest -q --tb=short tests/test_{ledger,reconciliation,spot_market,tender_offers_lifecycle,withdrawals_flow,withdraw_feed,business_limit_lots,frozen_escrow_heal,city_pass,city_repair,founder_pass,rental,repair_by_level,repair_double_below_50,credit_default_rule,market_maker,market_analytics,city_market_writeoff,alliance_market_bonus,alliances,deliveries,games_hub}.py tests/test_{economy_rework,promo_codes_rework,wallet_commands,tutorial_rework}.py tests/test_{production_rework,production_rework_tick,zero_level_shift,smart_notify,warehouse_rules,warehouse_full,skin_perks,effects_limit,shifts_by_level,blackout,economy_simulation}.py tests/test_v2_3_round3.py::TestRngSecrets::test_background_tasks_crit_and_free_cycle_use_systemrandom tests/test_v23_trial_center_r4_iter5.py::{test_trial_excluded_from_background_wear_tasks,test_real_business_wear_rates_config,test_idle_extra_wear_multiplier_and_on_sale_skip} tests/test_{zero_rework,payback,payback_rework_prices,recipes_reference,tender_rework,warehouse_spoilage,market_lot_edit,resource_once}.py tests/test_{referral_hold,season,season_integrity,market_commit}.py tests/test_pii_crypto.py tests/test_{stage5,payment_deposits,task_rewards_bonus}.py tests/test_stage6.py
python -m compileall -q .
cd ../frontend
npm ci --offline --cache ../../../npm-cache --ignore-scripts --legacy-peer-deps --no-audit
CI=true npm run test -- --watchAll=false --runInBand src/context/TutorialContext.test.js src/components/payback/Payback.test.jsx src/lib/useMarketPurchase.test.js src/components/admin/AdjustmentPanel.test.jsx src/components/LoanTerms.test.jsx
GENERATE_SOURCEMAP=false npm run build --cache ../../../npm-cache
cd ..
python -m tools.econ.gramcity --jobs 3 --seed 240053 --out ../sim6
python tools/economy_tracker.py --check
```

---

# Испытания этапа 5 · 18 декабря 2026 года

| Проверка | Наблюдаемый результат |
|---|---|
| Сервер, полный целевой набор этапа | 451 тест прошёл за 195,19 с, 104 предупреждения |
| Python compileall | Без ошибок |
| Чистая установка зависимостей клиента | 1 513 пакетов из локального кэша, установочные скрипты отключены |
| React | 15 из 15 в четырёх наборах, 7,424 с |
| Production build клиента | Успех с предупреждениями ESLint, включая зависимости React hooks |
| Маршруты FastAPI | 961 пара метода и пути, 849 путей OpenAPI, 0 неразобранных и 0 несопоставленных |
| Проверка реестра | 53 ID, 10 пакетов и 260 привязок к определениям Python. Проверены фильтры, поиск, сброс и раскрытие |
| Симулятор | 825 сценариев, 53 590 игровых суток. Все 15 CSV и manifest.json совпали с актуальной моделью в поставке |

## Границы проверки

Сервер проверен из второй чистой распаковки этапа 5, клиент из первой. Между распаковками менялись backend/market_maker.py, backend/routes/tasks.py, backend/server.py, backend/tests/test_stage5.py и контрольные суммы. Все файлы frontend идентичны. В окончательный ZIP добавлены обновлённые документы и контрольные суммы. Промежуточные прогоны 443 и 449 не прибавлялись к итоговым 451.

Проверялись Python 3.12.14, одноузловой replica set MongoDB 7.0.14 на отдельном порту и синтетические записи. Часть модульных тестов использует имитацию MongoDB. В тестах конкуренции из test_stage5.py использован настоящий изолированный replica set. Для подтверждения депозитов подставлялись ответы Toncenter, внешние уведомления и проверки рекламы подменялись. Полная историческая коллекция интеграций с внешними адресами, реальный блокчейн, действующий Telegram и рабочие данные не использовались.

В браузере открыт собранный отдельно компонент AdjustmentPanel с учебным клиентом. При вводе +2,5 GRAM показано 15,5 → 18. После создания заявки поле кода очистилось, появилась подсказка о втором администраторе. Проверены размещение кнопок и текст на ширине 360 пикселей и в обычном окне. Полный интерфейс игры и авторизация в Telegram не проходились. Приложенный PREVIEW_STAGE_5.html — автономная демонстрация с вымышленными данными.

## Регрессии

- test_stage5.py содержит 19 сценариев для нового поведения. Включены ошибки после записи налога и смены владельца участка, дубли оплаты и возврата, 50 запросов на выкуп, 20 попыток приобрести городскую ячейку, 20 попыток получить награду, проверка следующего игрового дня, 20 попыток активации партнёра и набор из 5 000 рыночных лотов.
- test_payment_deposits.py проверяет события без подтверждения, повторы, другой адрес, сеть, сумму, индекс и неподдерживаемый контракт. Проверена невозможность согласовать собственную заявку. Схема старого ручного зачисления без подтверждения заменена проверками отказа.
- Включены проверки тендеров, аренды, кредитов, склада, торговли и остальных ранее исправленных сценариев. Среди предупреждений имеются устаревшие механизмы FastAPI, OpenTelemetry и библиотек клиента. Версии всех зависимостей рабочего сервера не сверялись.

## Повторение на стенде

Команды выполнялись из backend. Для подстановки списков файлов нужен Bash или Zsh. При новой установке с доступным реестром npm удалить --offline и параметры локального кэша. До тестов нужен отдельный replica set и зависимости Python.

```bash
export MONGO_URL=mongodb://127.0.0.1:27981 DB_NAME=test_gram_isolated
export GRAM_TEST_MONGO="$MONGO_URL" GRAM_TUTORIAL_REAL=1 REACT_APP_BACKEND_URL=http://127.0.0.1:18981
python -m pytest -q --tb=short tests/test_{ledger,reconciliation,spot_market,tender_offers_lifecycle,withdrawals_flow,withdraw_feed,business_limit_lots,frozen_escrow_heal,city_pass,city_repair,founder_pass,rental,repair_by_level,repair_double_below_50,credit_default_rule,market_maker,market_analytics,city_market_writeoff,alliance_market_bonus,alliances,deliveries,games_hub}.py tests/test_{economy_rework,promo_codes_rework,wallet_commands,tutorial_rework}.py tests/test_{production_rework,production_rework_tick,zero_level_shift,smart_notify,warehouse_rules,warehouse_full,skin_perks,effects_limit,shifts_by_level,blackout,economy_simulation}.py tests/test_v2_3_round3.py::TestRngSecrets::test_background_tasks_crit_and_free_cycle_use_systemrandom tests/test_v23_trial_center_r4_iter5.py::{test_trial_excluded_from_background_wear_tasks,test_real_business_wear_rates_config,test_idle_extra_wear_multiplier_and_on_sale_skip} tests/test_{zero_rework,payback,payback_rework_prices,recipes_reference,tender_rework,warehouse_spoilage,market_lot_edit,resource_once}.py tests/test_{referral_hold,season,season_integrity,market_commit}.py tests/test_pii_crypto.py tests/test_{stage5,payment_deposits,task_rewards_bonus}.py
python -m compileall -q .
cd ../frontend
npm ci --offline --cache ../../../npm-cache --ignore-scripts --legacy-peer-deps --no-audit
CI=true npm run test -- --watchAll=false --runInBand src/context/TutorialContext.test.js src/components/payback/Payback.test.jsx src/lib/useMarketPurchase.test.js src/components/admin/AdjustmentPanel.test.jsx
GENERATE_SOURCEMAP=false npm run build --cache ../../../npm-cache
cd ..
python -m tools.econ.gramcity --jobs 3 --seed 240053 --out ../sim5final
python tools/economy_tracker.py --check
```

---

# Этап 4 · проверка распакованного проекта · 18 декабря 2026 года

| Проверка | Результат |
|---|---|
| Целевой набор pytest | 422 прошли за 166,89 с, 104 предупреждения |
| Python compileall | Без ошибок |
| Чистая установка зависимостей клиента | 1513 пакетов из локального кэша с отключёнными установочными скриптами |
| React | 8 из 8, три набора тестов |
| Сборка клиента | Завершилась с предупреждениями ESLint |
| Инвентаризация маршрутов | 958 сочетаний метода и пути, 847 путей OpenAPI, 0 неразобранных и 0 несопоставленных |
| Реестр | 53 ID, 10 пакетов. Проверены фильтры, поиск, сброс и раскрытие карточек |

## Новые проверки и исправленные ошибки

- **C1, L1.** В тестовой БД записаны игрок с двумя видами средств, склад, бизнес, участок, ожидающий платёж и оба журнала. По 100 одновременных запросов на каждый из семи адресов вернули 410. Снимки всех коллекций до и после совпали. В тесте индекса Passkey два запуска сохранили TTL в 300 секунд.
- **C8.** Пять сценариев в test_referral_hold.py. Две покупки и 20 попыток обработки дали одну выплату. Возврат, бесплатная выдача, отсутствие подтверждённого источника и совпадения данных проверены отдельно. Ошибка записи в журнал откатывает выплату. Проверен зашифрованный кошелёк. Даты в тестах заданы программно.
- **C9.** В test_market_commit.py восемь проверок с параметризацией. Проверялись параллельные заявки, повтор запроса, реальная, бонусная и смешанная оплата, встречная сделка и доход при выкупе. При ошибке после зачисления продавцу обе стороны вернулись в исходное состояние. На промежуточном прогоне проявился конфликт warehouse_changed при одновременном создании квитанции. Обработка повторно читает подтверждённую запись. Для теста React в jsdom подключён генератор Web Crypto из Node.
- **C10.** Шесть проверок test_season_integrity.py. В 100 сделках с одним участником при 90 прочих очках добавлено 10. Независимые контрагенты сохранили баллы, кольца исключены. После возврата результат уменьшился с 940 до 900, старая версия списка отклонена. Повтор после успешной выплаты заблокирован. В test_season.py обновлены ожидания для прежней автоматической выплаты и взаимных сделок с сохранением проверок повторов.
- **Интерфейс.** В браузере проверены два размера окна, 360×680 и 620×680. Отдельно собран действующий компонент PayoutReview с CSS проекта и тремя тестовыми строками. Список прокручивается, кнопки доступны, до подтверждения выплата заблокирована. Обработчики в демонстрации локальные. Полное приложение с авторизацией Telegram и вызовом платёжных сервисов не тестировалось.

## Условия и повторение

Python 3.12.14, одноузловой replica set MongoDB 7.0.14 на отдельном порту, синтетические записи и подмены отдельных зависимостей. Использован локальный набор библиотек Python. Точное воспроизведение production-окружения по всем закреплённым версиям не проверено. Среди предупреждений есть устаревшие API FastAPI, Starlette и OpenTelemetry. Это выбранные регрессии, общий прогон всех исторических интеграций с внешними адресами не выполнялся.

Запускать в Bash из backend с отдельной тестовой БД. Для чистой установки интерфейса в исходном прогоне использован локальный кэш npm. На новом стенде с доступом к реестру можно убрать флаги --offline и --cache.

```bash
export MONGO_URL=mongodb://127.0.0.1:27981 DB_NAME=test_gram_isolated
export GRAM_TEST_MONGO="$MONGO_URL" GRAM_TUTORIAL_REAL=1 REACT_APP_BACKEND_URL=http://127.0.0.1:18981
python -m pytest -q --tb=short tests/test_{ledger,reconciliation,spot_market,tender_offers_lifecycle,withdrawals_flow,withdraw_feed,business_limit_lots,frozen_escrow_heal,city_pass,city_repair,founder_pass,rental,repair_by_level,repair_double_below_50,credit_default_rule,market_maker,market_analytics,city_market_writeoff,alliance_market_bonus,alliances,deliveries,games_hub}.py tests/test_{economy_rework,promo_codes_rework,wallet_commands,tutorial_rework}.py tests/test_{production_rework,production_rework_tick,zero_level_shift,smart_notify,warehouse_rules,warehouse_full,skin_perks,effects_limit,shifts_by_level,blackout,economy_simulation}.py tests/test_v2_3_round3.py::TestRngSecrets::test_background_tasks_crit_and_free_cycle_use_systemrandom tests/test_v23_trial_center_r4_iter5.py::{test_trial_excluded_from_background_wear_tasks,test_real_business_wear_rates_config,test_idle_extra_wear_multiplier_and_on_sale_skip} tests/test_{zero_rework,payback,payback_rework_prices,recipes_reference,tender_rework,warehouse_spoilage,market_lot_edit,resource_once}.py tests/test_{referral_hold,season,season_integrity,market_commit}.py tests/test_pii_crypto.py
python -m compileall -q .
cd ../frontend
npm ci --offline --cache ../../../npm-cache --ignore-scripts --legacy-peer-deps --no-audit
CI=true npm run test -- --watchAll=false --runInBand src/context/TutorialContext.test.js src/components/payback/Payback.test.jsx src/lib/useMarketPurchase.test.js
GENERATE_SOURCEMAP=false npm run build --cache ../../../npm-cache
```

---

# Этап 3 · проверки на копии GitHub main

Проверено 377 тестов backend, 104 предупреждения за 120,61 с. Две группы React, 7 успешных тестов. Сборка с предупреждениями ESLint. Использованы локальная MongoDB 7.0.14 с одним узлом replica set, синтетические записи и тестовые подмены. Это целевой набор регрессий. Сценарии, рассчитанные на внешний сервер, реальные кошельки и пользовательские данные, не запускались. Тестовая среда Python 3.12.14 с доступными локальными версиями библиотек, точное развёртывание из всех production-пинов не проверено.

- После первого общего прогона 372 из 374 исправлен автозапуск таймера City Pass и повторное получение подтверждения выдачи завала. Дополнительно добавлены проверки ралли и переноса старых настроек. Устаревшие ожидания выдачи продаваемого товара L0 и списания личного бонуса заменены проверками запрета этих эффектов. Повторная отмена лота должна вернуть прежнюю квитанцию.
- Транзакционные сценарии охватывают 20 разрывов, 12 расчётов одной поставки и откат при отказе доставки, 20 захватов L0, 20 сборов и 20 отмен. Реальный сетевой вызов Telegram, физические устройства и инфраструктура владельца в проверке не участвовали.
- Окно React осмотрено локально в браузере при 360×680 и 390×750. В первом случае ноль сделок, ориентир 140 CITY и явное предупреждение. Во втором случае 14 тестовых сделок, базовый прогноз 57,2 дня и идеальный ориентир около 40 дней. Исправлены отступ, контраст и десятичная запятая, проверена прокрутка до конца. Это проверка компонента с собранными стилями и данными расчётного модуля, полный пользовательский сеанс в Telegram не проходился.
- В маршрутах 956 записей метода и пути, 847 путей OpenAPI. Сверены 53 карточки и 187 ссылок на символы. Исходная и скачанная версии XLSX дают один CSV. Контрольные суммы результатов симуляции проверены в test_economy_simulation.

## Проверка после распаковки

В отдельном каталоге повторно запущен тот же набор. Результат backend — 377 passed, 104 warnings in 116.62s (0:01:56). После чистой установки зависимостей из кэша прошли все 7 тестов React и сборка с предупреждениями ESLint. Проверены компиляция Python, контрольные суммы, фильтры панели и повторная сверка таблицы. В автономном примере проверены открытие и закрытие обоих окон. После проверки в ZIP обновлены только отчёт о тестах и контрольные суммы.

## Воспроизведение на локальной копии

Из backend в тестовом окружении с транзакционной MongoDB и зависимостями, после npm ci --legacy-peer-deps в frontend.

```bash
export MONGO_URL=mongodb://127.0.0.1:27981 DB_NAME=test_gram_isolated
export GRAM_TEST_MONGO="$MONGO_URL" GRAM_TUTORIAL_REAL=1 REACT_APP_BACKEND_URL=http://127.0.0.1:18981
python -m pytest -q --tb=short tests/test_{ledger,reconciliation,spot_market,tender_offers_lifecycle,withdrawals_flow,withdraw_feed,business_limit_lots,frozen_escrow_heal,city_pass,city_repair,founder_pass,rental,repair_by_level,repair_double_below_50,credit_default_rule,market_maker,market_analytics,city_market_writeoff,alliance_market_bonus,alliances,deliveries,games_hub}.py tests/test_{economy_rework,promo_codes_rework,wallet_commands,tutorial_rework}.py tests/test_{production_rework,production_rework_tick,zero_level_shift,smart_notify,warehouse_rules,warehouse_full,skin_perks,effects_limit,shifts_by_level,blackout,economy_simulation}.py tests/test_v2_3_round3.py::TestRngSecrets::test_background_tasks_crit_and_free_cycle_use_systemrandom tests/test_v23_trial_center_r4_iter5.py::{test_trial_excluded_from_background_wear_tasks,test_real_business_wear_rates_config,test_idle_extra_wear_multiplier_and_on_sale_skip} tests/test_{zero_rework,payback,payback_rework_prices,recipes_reference,tender_rework,warehouse_spoilage,market_lot_edit,resource_once}.py
python -m compileall -q .
cd ../frontend
CI=true npm run test -- --watchAll=false --runInBand src/context/TutorialContext.test.js src/components/payback/Payback.test.jsx
GENERATE_SOURCEMAP=false npm run build
cd ..
python tools/economy_tracker.py --check
```

# Этап 2. Проверки GRAM CITY

- Кошелёк и промокоды прошли 25 проверок. Использовалась пустая локальная MongoDB 7.0.14 с одним узлом replica set и одноразовыми базами. Проверялись 50 повторов, 100 заявителей при лимите 10, откат после записи, сохранение залога и бонуса, повторное применение миграции, запрет для поддержки и срок действия.
- В промежуточном наборе было 207 успешных тестов и 63 предупреждения. После добавления производства, симуляции и реестра маршрутов прошли 306 тестов с 54 предупреждениями. Отдельно прошли четыре проверки износа и случайных эффектов. С тех пор добавлены проверка HELIOS и уточнения симуляции. Окончательный результат см. ниже.
- По 20 прогонов с 64 владельцами и 10 тыс. и 100 тыс. профилей без бизнеса. p95 соответственно 0,3702 и 0,3483 секунды. В запросе пакета проверено 32 документа. Владелец с 20 бизнесами и 20 конкурирующих исполнителей не потратили больше 0,02 единицы доступного входа. Устаревший исполнитель и ошибка между двумя записями не оставили частичного эффекта.
- Проверены 956 пар метода и адреса, 847 путей OpenAPI. Дубли идентификаторов GET и HEAD TON Connect исправлены. В docs/economy_rework/routes.csv пустые счётчики означают отсутствие журналов. Скрипт python -m scripts.route_inventory --out routes.csv принимает дополнительный --access-log с путём локальной копии. Учитывает только совпадающие запросы и коды ответа, без параметров запроса.
- После изменений фронтенд собран с предупреждениями ESLint. Включено пять проверок React. Действия пользователя на физическом устройстве и обращения к внешним системам не проверялись.
- Исходные текстовые проверки расположения кода генератора и износа заменены проверками поведения. Два старых теста прохождения следующего интервала теперь передают новое время, поскольку повтор минуты должен быть без эффекта.

## Итог после распаковки

В отдельном каталоге проверены 315 тестов backend. Прошли все, без пропусков, 54 предупреждения за 107,13 секунды. На реальном локальном replica set включены проверки обучения, производственного тика, повторов и отката. На клиенте выполнена чистая установка зависимостей из локального кэша, прошли все 5 тестов React DOM и сборка для распространения. Сборка содержит предупреждения ESLint. Синтаксис Python, соответствие реестра и фильтры панели в jsdom проверены. Итоговый архив перепроверен по SHA-256 всех файлов. После испытаний добавлены только документы и их контрольные суммы. Все 15 CSV модели сверены с отдельным прогоном.

## Повторить второй этап

Из backend в изолированном окружении. Для переноса на другой локальный порт измените обе переменные подключения. Для тестов используются временные базы.

```bash
export MONGO_URL=mongodb://127.0.0.1:27981 DB_NAME=test_gram_isolated
export GRAM_TEST_MONGO="$MONGO_URL" GRAM_TUTORIAL_REAL=1 REACT_APP_BACKEND_URL=http://127.0.0.1:18981
python -m pytest -q --tb=short tests/test_{ledger,reconciliation,spot_market,tender_offers_lifecycle,withdrawals_flow,withdraw_feed,business_limit_lots,frozen_escrow_heal,city_pass,city_repair,founder_pass,rental,repair_by_level,repair_double_below_50,credit_default_rule,market_maker,market_analytics,city_market_writeoff,alliance_market_bonus,alliances,deliveries,games_hub}.py tests/test_{economy_rework,promo_codes_rework,wallet_commands,tutorial_rework}.py tests/test_{production_rework,production_rework_tick,zero_level_shift,smart_notify,warehouse_rules,warehouse_full,skin_perks,effects_limit,shifts_by_level,blackout,economy_simulation}.py tests/test_v2_3_round3.py::TestRngSecrets::test_background_tasks_crit_and_free_cycle_use_systemrandom tests/test_v23_trial_center_r4_iter5.py::{test_trial_excluded_from_background_wear_tasks,test_real_business_wear_rates_config,test_idle_extra_wear_multiplier_and_on_sale_skip}
python -m compileall -q .
cd ../frontend
CI=true npm run test -- --watchAll=false --runInBand src/context/TutorialContext.test.js
GENERATE_SOURCEMAP=false npm run build
cd ..
python3 tools/economy_tracker.py --check
```

## Архив проверки первого этапа

# Проверки от 16 декабря 2026 года

**164 прошли, 0 упало, 0 пропущено** в каждом из двух последовательных завершающих прогонов на одном экземпляре MongoDB. В выборке 148 исходных и 16 новых проверок. Использовались два процесса pytest-xdist. Остальной проект целиком не прогонялся.

| Проверка | Результат |
|---|---|
| До правок, 7 исходных модулей | 34 прошли после запуска изолированной MongoDB |
| Сравнение с чистым 77b7f34, 22 модуля | 148 прошли в первом запуске |
| После правок и изоляции тестов, 23 модуля | 164 прошли за 11,96 с и 10,84 с. По 63 предупреждения |
| Восемь старых URL | По 100 авторизованных запросов ASGI со сменой зависимости аутентификации. 800 ответов HTTP 410, тестовая БД не изменилась |
| 20 покупателей одного лота | Барьер перед покупкой. Одна покупка, одна выдача, одна запись market_purchase, остальные 19 балансов не изменились |
| Удержания и списания | 50 конкурирующих вызовов на MongoDB 7. Из 10 real и 2 bonus потрачено 5, резерв 7 сохранён |
| Settlement | 404 сочетания пропорции и net. Отдельно проверены сценарии 100% real, 40/60, 100% bonus и отсутствие дополнительной выплаты рефереру в City |
| Синтаксис и API | python -m compileall -q backend без ошибок. OpenAPI сформирована, 852 пути |
| Frontend | Сборки до и после успешны. Вывод предупреждений ESLint между сборками совпал |
| Реестр | Проверены 53 ID, ссылки на символы, 10 пакетов и синхронизация Markdown/HTML. В jsdom проверены фильтры, поиск, сброс и раскрытие карточки |

Отдельно проверена распакованная сборка. Снова прошли 164 теста за 14,08 с, получено 113 предупреждений. Внутри распакованного проекта повторно прошли проверка реестра и тест фильтров панели. После этого менялись только документы.

## Выявленные сбои

В начальном окружении отсутствовал httpx, версия Starlette отличалась от проектной и тест ledger не мог подключиться к локальной MongoDB. Эти запуски не использовались как подтверждение приёмки. С чистым окружением установлена исходная точка сравнения.

Повторный запуск games_hub на общей тестовой БД дал 0 новых призов. На исходной ревизии воспроизведено то же поведение. Защита mg_week_payouts сохраняла отметку за неделю. Отдельно при параллельной работе теста Founder Pass итог ledger изменился на 200 GRAM тестовых данных. Оба теста получили изолированные временные БД. Проверки сумм и запрет повторной награды сохранены. В тесте конкурентного резерва исправлена установка перехвата на конкретный объект коллекции mongomock.

Остались предупреждения FastAPI о старом on_event, дублирующихся идентификаторах GET/HEAD для TON Connect, а также предупреждения библиотек тестового клиента и телеметрии. Внешняя авторизация, реальные платежи, БД владельца, восстановление после аварии посреди операции, нагрузка в 100 тыс. пользователей, полная симуляция и развёртывание не проверялись.

## Как повторить

Использовались Python 3.12.14, MongoDB 7.0.14 на одном локальном узле replica set, Node 26.13.1 и npm 11.20.0. Применён набор зависимостей для выбранных тестов, включая FastAPI 0.143.0, Starlette 1.7.0, httpx 0.28.1, motor 3.7.1, pymongo 4.18.2, pytest 9.1.1 и mongomock-motor 0.0.36. Часть версий отличается от requirements.txt, в частности Pydantic 2.14.3, webauthn 2.5.2 и pytest-xdist 3.9.0. Полная установка образа из requirements.txt не подтверждена.

Запускать только на пустой локальной тестовой replica set с правами на создание и удаление временных баз с префиксом test_gram_. Набор ниже использует Bash и не обращается к боевому API. Для повторения создать venv, установить требования проекта и mongomock-motor, настроить тестовый узел на указанном порту.

```bash
cd backend
export MONGO_URL=mongodb://127.0.0.1:27981 DB_NAME=test_gram_isolated
export GRAM_TEST_MONGO="$MONGO_URL" REACT_APP_BACKEND_URL=http://127.0.0.1:18981
python -m pytest -q --tb=short tests/test_{ledger,reconciliation,spot_market,tender_offers_lifecycle,withdrawals_flow,withdraw_feed,business_limit_lots,frozen_escrow_heal,city_pass,city_repair,founder_pass,rental,repair_by_level,repair_double_below_50,credit_default_rule,market_maker,market_analytics,city_market_writeoff,alliance_market_bonus,alliances,deliveries,games_hub}.py tests/test_economy_rework.py
python -m compileall -q .
cd ../frontend
npm ci --legacy-peer-deps --ignore-scripts --no-audit
GENERATE_SOURCEMAP=false npm run build
cd ..
python3 tools/economy_tracker.py --check
```

Без GRAM_TEST_MONGO тест реальной конкуренции пропускается. Такой прогон не эквивалентен приведённому результату. Сводка запусков сохранена в results.txt.
