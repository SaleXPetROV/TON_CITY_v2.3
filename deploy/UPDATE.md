# Обновление сервера без страницы 403

## Почему была 403
`yarn build` (или `npm run build`) сначала **удаляет всё** из `frontend/build`, потом несколько минут собирает
новую версию. Всё это время nginx отдаёт файлы из пустой папки и отвечает **403 Forbidden**. Экран
«Технические работы» находится внутри самой игры, поэтому в это время его нечем показать.

## Что сделано
1. **`deploy/update.sh`** собирает новую версию в отдельную папку `frontend/build.next`. Пока идёт сборка,
   игроки пользуются старой версией. Потом одно переименование подменяет папку, и пустой папки не бывает вообще.
2. **Страница «Технические работы» для nginx**: `frontend/updating/index.html`. Она лежит вне папки сборки, поэтому
   сборка её не удаляет. Если игры нет (сборка идёт по-старому) или nginx отвечает 403/503, игрок видит эту
   страницу на своём языке. Когда сервер вернётся, страница сама откроет игру.
3. **Пока перезапускается бэкенд**, nginx отвечает на `/api/…` так: `503 {"detail":"server_updating"}`. Игра
   показывает «Технические работы» всем, включая админов, а когда сервер отвечает снова, перезагружается уже
   с новой версией.

## MongoDB должна работать как replica set
С этапа 6 деньги, производство и версии рецептов пишутся в транзакциях MongoDB. На standalone бэкенд падает при
старте с ошибкой «Transaction numbers are only allowed on a replica set member», а сайт отвечает 502. Один раз
переведите MongoDB в replica set из одного узла: `sudo deploy/mongo-replica-set.sh`. Скрипт делает копию базы,
настраивает mongod, включает replica set, дописывает `replicaSet=` в MONGO_URL и запускает бэкенд.

## Как обновлять
```bash
cd /путь/к/TON_CITY_v2.3
deploy/update.sh                       # git pull + сборка + перезапуск бэкенда
# если бэкенд запущен через supervisor:
RESTART_BACKEND="sudo supervisorctl restart backend" deploy/update.sh
```
Скрипт сам ставит библиотеки Python из `backend/requirements.txt` и проверяет, что бэкенд загружается; если нет, сайт
не перезапускается. Обновляете своими командами — не пропускайте этот шаг перед перезапуском:
```bash
backend/venv/bin/python -m pip install -r backend/requirements.txt
(cd backend && venv/bin/python -c "import server") && sudo supervisorctl restart gramcity_backend
```
Если нужно, чтобы игроки ничего не делали во время обновления, включите в админке «Технические работы» до
обновления и выключите после.

## Настройка nginx на сервере (один раз)
Docker (`docker compose up -d --build`) уже настроен: см. `frontend/nginx.conf`. Если nginx на сервере свой,
добавьте в `server { … }` сайта три блока ниже. `/путь/к/TON_CITY_v2.3` замените на свою папку,
`127.0.0.1:8001` — на адрес бэкенда.

```nginx
    # «Технические работы» вместо 403 / 503
    error_page 403 503 /__updating.html;
    location = /__updating.html {
        internal;
        root /путь/к/TON_CITY_v2.3/frontend/updating;
        try_files /index.html =503;
        add_header Cache-Control "no-store" always;
        add_header Retry-After "30" always;
    }

    # бэкенд перезапускается: понятный игре ответ вместо HTML-ошибки
    location @api_updating {
        default_type application/json;
        add_header Cache-Control "no-store" always;
        return 503 '{"detail":"server_updating"}';
    }
```
В существующем `location /api/ { … }` добавьте строку:
```nginx
        error_page 502 503 504 = @api_updating;
```
И замените блок игры: `try_files $uri $uri/ /index.html;` даёт 403, пока папки сборки нет.
```nginx
    location / {
        try_files $uri @app;
        add_header Cache-Control "no-cache";
    }
    location @app {
        try_files /index.html =503;
        add_header Cache-Control "no-cache";
    }
```
Проверка и применение: `sudo nginx -t && sudo nginx -s reload`.

Если перед сайтом стоит Cloudflare, ответ 503 с этой страницей проходит к игроку как есть. Если сервер
выключен полностью, Cloudflare показывает свою страницу, и сервер на это повлиять не может.

## Скорость: несколько процессов сайта и отдельные фоновые задачи
После обновления всё работает и без настройки: фоновые задачи (производство, платежи, рассылки) сайт сам запускает
отдельным процессом. Чтобы использовать весь сервер, один раз сделайте три шага. В Docker они уже сделаны.

**1. Несколько процессов сайта.** Посмотрите, как запущен сайт: `systemctl cat gram-backend`. Замените строку
`ExecStart` (пути к python и порт оставьте свои):
```ini
# sudo systemctl edit --full gram-backend
ExecStart=/путь/к/venv/bin/python run_site.py --port 8001
```
`run_site.py` сам решает, сколько процессов запустить (по числу ядер и памяти, не больше 4); точное число —
`--workers 3` в этой строке. Один процесс занимает около 300 МБ памяти. Не
используйте `uvicorn --workers`: там один процесс забирает почти всех игроков, а остальные простаивают.

Если сайт запускает supervisor, в его настройке (`/etc/supervisor/conf.d/…`) поменяйте `command` и добавьте две
последние строки: без них при остановке процессы сайта могут остаться и занять порт. Порт — тот же, что был.
```ini
directory=/путь/к/TON_CITY_v2.3/backend
command=/путь/к/venv/bin/python run_site.py --port 8000
stopwaitsecs=30
killasgroup=true
```
Применить: `sudo supervisorctl reread && sudo supervisorctl update`. Старая команда (`uvicorn main:app` или
`uvicorn server:app`) тоже работает, но это один процесс.

**2. Фоновые задачи отдельной службой.** Тогда перезапуск сайта не останавливает платежи и производство.
```bash
sudo cp deploy/gram-jobs.service /etc/systemd/system/
sudo nano /etc/systemd/system/gram-jobs.service     # User и пути — как в gram-backend
sudo systemctl daemon-reload && sudo systemctl enable --now gram-jobs
```
Дальше `deploy/update.sh` перезапускает и её.

**3. Redis (желательно, если процессов больше одного).** Ограничения частоты запросов становятся общими для всех
процессов, чат и уведомления ходят через него. Без Redis эту работу делает MongoDB, а ограничения каждый процесс
считает сам.
```bash
sudo apt install redis-server
echo 'REDIS_URL=redis://127.0.0.1:6379/0' >> backend/.env
```

Сервер сам сообщает администраторам (колокольчик и Telegram), если: больше 5% ответов дольше 0,5 с, производство
считается дольше 1 с или остановилось, процессор занят больше чем на 70%, свободно меньше 10% памяти, часть запросов
отклонена из-за перегрузки. Одно и то же сообщение приходит не чаще раза в 3 часа, ещё одно — когда всё снова в норме.
