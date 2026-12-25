# Пересылка видео из MAX в Telegram

Два независимых сервиса, у них общий код в пакете `maxtg/`:

| Сервис | Запуск | Что делает |
|---|---|---|
| userbot | `python app.py` | слушает чат MAX от имени вашего аккаунта и пересылает новые видео |
| userbot, выгрузка истории | `python app.py --backfill` | медленно выгружает в Telegram всё видео из истории чата |
| приёмник | `python receiver.py` | принимает видео от userscript из браузера (web.max.ru) и отправляет в Telegram |
| сервер для приложения | внутри `python app.py` | принимает видео с Android-приложения и публикует в Telegram и MAX (включается `PUBLISH_TOKEN`) |

## Структура

```
app.py                точка входа userbot
receiver.py           точка входа приёмника
maxtg/
  config.py           настройки из .env, логирование (без pymax)
  errors.py           SkipVideo
  state.py            запоминание отправленных видео (cache/sent.json)
  telegram.py         отправка в Telegram: SOCKS5, превью, повтор при 429
  mtproto.py          файлы больше 50 МБ по MTProto (Telethon, SOCKS5)
  media.py            скачивание и подготовка через ffmpeg
  max_api.py          разбор данных MAX: вложения, ссылки, качество
  filters.py          что не пересылать: отправители, слова, открытки
  forwarder.py        пересылка одного сообщения
  history.py          загрузка истории чата с кэшем и ожиданием при лимите
  backfill.py         выгрузка истории в медленном темпе
  userbot.py          клиент MAX и обработчики событий
  chunks.py           приём большого файла частями по HTTP (общий код)
  publisher.py        сервер для Android-приложения: публикация в Telegram и MAX
  receiver.py         приёмник видео из браузера
userscripts/
  max_forward.user.js   для Tampermonkey: пересылка видео при просмотре web.max.ru
  max_diag.user.js      диагностика (ничего не отправляет)
android/              приложение для Android (исходники, скрипт сборки, Gradle)
vidos.apk             готовая сборка приложения
deploy/nginx/         настройки nginx для доступа из интернета
vidosmaxbot.service   systemd-юнит userbot-а
vidosmaxweb.service   systemd-юнит приёмника
```

Приёмник не использует pymax и не входит в MAX: ему нужны только модули `config`, `state`, `telegram`, `media`.

## Установка

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
sudo apt install ffmpeg
cp .env.example .env     # и заполнить
python app.py
```

Все настройки описаны в `.env.example`. Секреты (`.env`, `cache/`) не коммитьте: они в `.gitignore`.

## Обновление с монолитной версии

1. Остановите сервисы: `sudo systemctl stop vidosmaxbot vidosmaxweb`.
2. Скопируйте в папку проекта `app.py`, `receiver.py` и папку `maxtg/` (старые `app.py` и `receiver.py` заменятся).
3. Файлы `.env`, `cache/` и `venv/` не трогайте: формат состояния не изменился.
4. Запустите: `sudo systemctl start vidosmaxbot vidosmaxweb`.

## Android-приложение: видео сразу в Telegram и MAX

Зачем: MAX пережимает видео до 720p, Telegram через Bot API отдаёт файл как есть. Приложение загружает оригинал
на ваш сервер один раз, а сервер сам публикует его в Telegram (оригиналом, через ваш SOCKS5) и в MAX
(от вашего аккаунта). Телефону не нужен ни Telegram, ни доступ к MAX.

### Сервер
1. В `.env` добавьте (см. `.env.example`):
   ```
   PUBLISH_TOKEN=длинная_случайная_строка
   MAX_PUBLISH_CHAT_ID=-71517092761751     # чат MAX, куда публиковать (по умолчанию MAX_CHAT_ID)
   ```
   `PUBLISH_HOST` оставьте по умолчанию (`127.0.0.1`): наружу сервер смотрит через nginx, см. раздел ниже.
2. Перезапустите userbot: `sudo systemctl restart vidosmaxbot`. В логе будет «Сервер для приложения слушает 127.0.0.1:8780».
3. Доступ с телефона: через nginx по HTTPS из любой сети (раздел ниже) или, только для локальной сети, `PUBLISH_HOST=0.0.0.0` и адрес `http://адрес_сервера:8780`
   (тогда закройте порт файрволом от интернета: запросы идут по http, а токен защищает только доступ).

### Телефон
1. Установите `vidos.apk` (разрешите установку из неизвестных источников). Приложение подписано ключом из `android/debug.keystore`.
2. В приложении укажите адрес (`https://ВАШ_ДОМЕН/vidos-PREFIX`, см. раздел про nginx) и токен, нажмите «Проверить связь».
3. Выберите видео («Выбрать видео…» или «Поделиться» из галереи → «Видосы»), отметьте адресатов, нажмите «Отправить».
   Загрузка идёт службой переднего плана: приложение можно свернуть. Итог по каждому адресату виден в журнале и в уведомлении.

### Сборка приложения
- `android/build_apk.sh` (проверенный путь, без Gradle): нужны JDK, `aapt`, `dalvik-exchange`, `zipalign`, `apksigner`, `android.jar`; команда в начале скрипта.
- Android Studio / Gradle: откройте папку `android/` (не проверялось). GitHub Actions: `.github/workflows/android.yml` (не проверялось).

### Ограничения
- **Файлы больше 50 МБ в Telegram**: включите отправку по MTProto, см. раздел ниже. Пока она не включена, такие видео уходят только в MAX, а в журнале будет пояснение.
- **Защита от дублей**: пока сервер публикует в MAX, свои видео в этом чате userbot в Telegram не пересылает
  (иначе пережатая копия ушла бы вторым постом). Если в эти минуты вы сами пошлёте видео в этот чат из обычного MAX, оно тоже не уйдёт.
- Журнал публикаций на сервере хранится в памяти: после перезапуска userbot-а статус прошлых отправок теряется.

## Файлы больше 50 МБ в Telegram

Облачный Bot API (`api.telegram.org`) принимает файлы до 50 МБ. Два способа отправлять больше (до 2000 МБ).

### Способ 1 (рекомендуется): MTProto через ваш SOCKS5, без отдельного сервера
Файлы больше 50 МБ отправляются библиотекой Telethon от имени вашего бота. Она сама умеет SOCKS5, поэтому `TG_PROXY` работает напрямую.
Файлы до 50 МБ по-прежнему идут через Bot API.

1. Получите `api_id` и `api_hash` на https://my.telegram.org (при блокировке открывайте через ваш прокси).
2. На сервере: `pip install -r requirements.txt` (добавились `telethon` и `python-socks[asyncio]`).
3. В `.env`:
   ```
   TG_MTPROTO=1
   TG_API_ID=...
   TG_API_HASH=...
   TG_MAX_MB=2000
   ```
   (`TG_PROXY` у вас уже задан.)
4. Перезапустите сервисы. При первой отправке большого файла создаётся сессия `cache/tg_mtproto_app.session` (и `..._web.session` у приёмника);
   это ключ доступа к боту, храните как секрет (в `.gitignore` уже есть).

Если бот не находит ваш канал по числовому id (`-100...`), для публичного канала укажите `TG_CHAT_ID=@имя_канала`.

### Способ 2: локальный Bot API server
Нужен только если по каким-то причинам не подходит способ 1. Сервер `telegram-bot-api --local` принимает до 2000 МБ, но с Telegram соединяется напрямую
(параметр `--proxy` у него относится только к вебхукам), поэтому машине с ним нужен прямой доступ к Telegram, а ваш SOCKS5 он не использует.
1. `api_id` и `api_hash`: https://my.telegram.org.
2. Запуск (пример для Docker-образа `divideprojects/docker-telegram-bot-api`, переменные взяты из его описания, не проверялось):
   ```
   docker run -d --name telegram-bot-api --restart=always \
     -p 127.0.0.1:8081:8081 -v telegram-bot-api-data:/var/lib/telegram-bot-api \
     -e TELEGRAM_API_ID=... -e TELEGRAM_API_HASH=... -e TELEGRAM_LOCAL=1 \
     divideprojects/docker-telegram-bot-api:latest
   ```
3. Один раз выведите бота из облачного API (`.../botТОКЕН/logOut`), в `.env`: `TG_API=http://127.0.0.1:8081`, `TG_MAX_MB=2000`.
   К локальному `TG_API` (localhost или частная сеть) `TG_PROXY` не применяется; принудительно применять: `TG_API_VIA_PROXY=1`.

Общее: время на отправку одного видео задаёт `TG_UPLOAD_TIMEOUT` (по умолчанию 3600 с). Свободного места нужно примерно вдвое больше размера видео
(сборка из частей и ffmpeg). Скрипт для браузера отправляет не больше `MAX_MB` (50 МБ: весь файл держится в памяти вкладки), для больших видео используйте приложение для Android.

## Загрузка из интернета через nginx

Сервер публикации остаётся на `127.0.0.1:8780`, а nginx (с вашим сертификатом) отдаёт его по секретному пути. Приложение тогда работает из любой сети.
Защита в три слоя: секретный путь в адресе, токен `PUBLISH_TOKEN` и ограничение частоты запросов (20 в секунду, всплеск до 60, дальше ответ 429).
Адреса публикации не попадают в журнал доступа nginx (в них имя файла и подпись).

1. Придумайте секретную часть пути: `openssl rand -hex 8`.
2. Настройки nginx (в `deploy/nginx/`):
   ```bash
   sudo cp deploy/nginx/vidos-zone.conf /etc/nginx/conf.d/vidos-zone.conf
   sed "s/PREFIX/ВАШ_ПРЕФИКС/" deploy/nginx/vidos-location.conf | sudo tee /etc/nginx/snippets/vidos-location.conf
   ```
   (каталог `/etc/nginx/snippets` есть в Debian/Ubuntu; в `nginx.conf` внутри блока `http` должна быть строка `include /etc/nginx/conf.d/*.conf;`).
3. В файле сайта (например `/etc/nginx/sites-available/tbo9.ru`) внутри блока `server { ... }` добавьте строку:
   ```
   include snippets/vidos-location.conf;
   ```
4. `sudo nginx -t && sudo systemctl reload nginx`.
5. В приложении: адрес `https://ВАШ_ДОМЕН/vidos-ВАШ_ПРЕФИКС`, токен `PUBLISH_TOKEN`, затем «Проверить связь».

Остальной сайт не затрагивается: location с секретным префиксом работает отдельно, лимит `client_max_body_size 2000M` для остального сервера остаётся.
Для публикации в этом location действует свой лимит 8 МБ на запрос (одна часть видео весит 4 МБ).
