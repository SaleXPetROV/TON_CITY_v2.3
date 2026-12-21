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
