"""Настройки из .env / переменных окружения и логирование.

Этот модуль не импортирует pymax, поэтому его безопасно использовать и в приёмнике (receiver).
Описание всех переменных - в .env.example.
"""
import logging
import os
import random

from dotenv import load_dotenv

load_dotenv()  # читает .env из текущей папки


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise SystemExit(f"Не задана переменная {name} (см. .env.example)")
    return value


def _list(name: str) -> set[str]:
    return {x.strip().lower() for x in os.getenv(name, "").split(",") if x.strip()}


def _flag(name: str) -> bool:
    return os.getenv(name, "").lower() in ("1", "true", "yes")


def _mb(name: str, default: str = "0") -> int:
    return int(float(os.getenv(name, default)) * 1024 * 1024)


# ---------- Папки и файлы состояния ----------
CACHE_DIR = "cache"
SENT_FILE = os.path.join(CACHE_DIR, "sent.json")          # видео, отправленные userbot-ом
WEB_SENT_FILE = os.path.join(CACHE_DIR, "sent_web.json")  # видео, отправленные через браузер (receiver)
HISTORY_FILE = os.path.join(CACHE_DIR, "history.json")    # загруженная история чата для --backfill

# ---------- MAX ----------
MAX_AUTH = os.getenv("MAX_AUTH", "sms").lower()  # sms | qr
MAX_PHONE = os.getenv("MAX_PHONE", "")
MAX_CHAT_ID = int(os.environ["MAX_CHAT_ID"]) if os.getenv("MAX_CHAT_ID") else None

# ---------- Telegram ----------
TG_TOKEN = _required("TG_BOT_TOKEN")
TG_CHAT_ID = _required("TG_CHAT_ID")
TG_PROXY = os.getenv("TG_PROXY", "").strip()
TG_API = os.getenv("TG_API", "https://api.telegram.org").rstrip("/")
TG_MAX_BYTES = _mb("TG_MAX_MB", "50")
# Локальный Bot API server (telegram-bot-api --local) принимает файлы до 2000 МБ: TG_API=http://127.0.0.1:8081, TG_MAX_MB=2000.
# Запросы к нему идут напрямую (SOCKS5 нужен серверу, который сам ходит в Telegram); TG_API_VIA_PROXY=1 - всё же через прокси.
TG_API_VIA_PROXY = _flag("TG_API_VIA_PROXY")
# Большие файлы (больше 50 МБ) без отдельного сервера: отправка по MTProto от имени бота (Telethon), SOCKS5 поддерживается напрямую.
# Нужны api_id и api_hash с my.telegram.org. Файлы до 50 МБ по-прежнему идут через Bot API.
TG_MTPROTO = _flag("TG_MTPROTO")
TG_API_ID = os.getenv("TG_API_ID", "").strip()
TG_API_HASH = os.getenv("TG_API_HASH", "").strip()
# Отдельный SOCKS5 для MTProto (файлы больше 50 МБ), если основной TG_PROXY не пропускает адреса дата-центров Telegram
TG_MT_PROXY = os.getenv("TG_MT_PROXY", "").strip()
# Подключаться к Telegram по IPv6: помогает, когда прокси не пропускает IPv4-адреса дата-центров, а IPv6 пропускает (на сервере IPv6 не нужен)
TG_MT_IPV6 = _flag("TG_MT_IPV6")
TG_MT_TIMEOUT = int(os.getenv("TG_MT_TIMEOUT", "30"))  # сек. на подключение к Telegram по MTProto (у Telethon по умолчанию 10)
TG_UPLOAD_TIMEOUT = float(os.getenv("TG_UPLOAD_TIMEOUT", "3600"))  # сек. на отправку одного видео (большие файлы идут долго)

# ---------- Что не пересылать ----------
IGNORE_SENDERS = _list("MAX_IGNORE_SENDERS")  # ID отправителей, чьи видео не пересылаем
ONLY_SENDERS = _list("MAX_ONLY_SENDERS")      # если задано - пересылаем ТОЛЬКО от этих ID
IGNORE_WORDS = _list("MAX_IGNORE_WORDS")      # слова в подписи, по которым пропускаем
SKIP_FORWARDED = _flag("SKIP_FORWARDED")      # не слать пересланные сообщения
# Фильтр "открыток" (короткие мелкие ролики низкого качества). Если заданы оба порога - пропускается только то,
# что И ниже по качеству, И меньше по размеру (так не теряются короткие ролики в 720p). Если задан один - работает он.
MIN_VIDEO_BYTES = _mb("MIN_VIDEO_MB")             # меньше этого размера - открытка
MIN_QUALITY = int(os.getenv("MIN_QUALITY", "0"))  # лучшее доступное качество ниже (например 720) - открытка

# ---------- Выгрузка истории (--backfill), медленный режим ----------
BACKFILL_SINCE = os.getenv("BACKFILL_SINCE", "").strip()                          # дата ГГГГ-ММ-ДД
BACKFILL_DELAY = float(os.getenv("BACKFILL_DELAY", "30"))                         # пауза между видео, сек (±случайно)
BACKFILL_BATCH = int(os.getenv("BACKFILL_BATCH", "10"))                           # после стольки видео - длинный перерыв
BACKFILL_BATCH_PAUSE = float(os.getenv("BACKFILL_BATCH_PAUSE", "420"))            # длина перерыва, сек (±случайно)
BACKFILL_HISTORY_PAUSE = float(os.getenv("BACKFILL_HISTORY_PAUSE", "45"))         # пауза между страницами истории
BACKFILL_HISTORY_RETRIES = int(os.getenv("BACKFILL_HISTORY_RETRIES", "6"))        # попыток при лимите MAX на историю
BACKFILL_HISTORY_WAIT = float(os.getenv("BACKFILL_HISTORY_WAIT", "600"))          # первая пауза при лимите, дальше x2
BACKFILL_MAX = int(os.getenv("BACKFILL_MAX", "0"))                                # макс. видео за запуск (0 = без лимита)

# ---------- Сервер для Android-приложения (публикация видео сразу в Telegram и MAX) ----------
PUBLISH_TOKEN = os.getenv("PUBLISH_TOKEN", "")      # пусто = сервер выключен
PUBLISH_HOST = os.getenv("PUBLISH_HOST", "127.0.0.1")  # чтобы был доступен с телефона: 0.0.0.0 или адрес VPN-интерфейса
PUBLISH_PORT = int(os.getenv("PUBLISH_PORT", "8780"))
PUBLISH_MAX_BYTES = _mb("PUBLISH_MAX_MB", "2000")   # максимальный размер загружаемого с телефона видео
# В какой чат MAX публиковать (по умолчанию тот же, что MAX_CHAT_ID)
MAX_PUBLISH_CHAT_ID = int(os.environ["MAX_PUBLISH_CHAT_ID"]) if os.getenv("MAX_PUBLISH_CHAT_ID") else MAX_CHAT_ID
PUBLISH_MAX_RETRY_PAUSE = float(os.getenv("PUBLISH_MAX_RETRY_PAUSE", "30"))  # пауза между попытками отправки в MAX

# ---------- Приёмник из браузера ----------
RECEIVER_TOKEN = os.getenv("RECEIVER_TOKEN", "")
RECEIVER_PORT = int(os.getenv("RECEIVER_PORT", "8765"))

# Порядок предпочтения качества MP4 (от лучшего к худшему)
QUALITIES = ["mp4_1080", "mp4_720", "mp4_480", "mp4_360", "mp4_240", "mp4_144"]


def jitter(seconds: float) -> float:
    """Случайный разброс 60-160% от заданного, чтобы паузы не были одинаковыми."""
    return random.uniform(seconds * 0.6, seconds * 1.6)


# ---------- Логирование ----------
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("max2tg")


class _IgnoreReactionBug(logging.Filter):
    """Баг PyMax 2.4.x: событие реакции не разбирается (messageId - int вместо str). Безвредно, прячем из лога."""

    def filter(self, record: logging.LogRecord) -> bool:
        return not (record.exc_info and "ReactionUpdateEvent" in str(record.exc_info[1]))


for _h in logging.getLogger().handlers:
    _h.addFilter(_IgnoreReactionBug())
