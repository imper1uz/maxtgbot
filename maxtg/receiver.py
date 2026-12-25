"""Приёмник видео от userscript из браузера (web.max.ru) -> Telegram.

Слушает ТОЛЬКО 127.0.0.1 на сервере. С компьютера до него добираются через SSH-туннель:
    ssh -N -L 8765:127.0.0.1:8765 evgen@server

Не зависит от pymax и не входит в MAX: только принимает файлы и отправляет их в Telegram
(те же SOCKS5, превью через ffmpeg и лимит размера, что у userbot-а).

Дополнительно в .env:
  RECEIVER_TOKEN   секретная строка (придумайте длинную); её же вводят в userscript
  RECEIVER_PORT    (необязательно) по умолчанию 8765
"""
import asyncio
import hmac
import os
import re
import shutil
import tempfile
from urllib.parse import unquote

from aiohttp import web

from .chunks import CHUNK_BASE, purge_stale, receive_chunk
from . import mtproto
from .config import RECEIVER_PORT, RECEIVER_TOKEN, SENT_FILE, TG_MAX_BYTES, WEB_SENT_FILE, log
from .media import cleanup, prepare_video
from .state import SentStore, file_has_key_suffix
from .telegram import make_tg_session, send_to_telegram

MAX_UPLOAD = TG_MAX_BYTES
ID_RE = re.compile(r"^[0-9A-Za-z_-]{1,64}$")

web_sent = SentStore(WEB_SENT_FILE)  # свой файл, чтобы не конфликтовать с userbot-ом
_lock: asyncio.Lock | None = None    # создаётся при старте: одно видео обрабатывается за раз


def already_sent(vid: str) -> bool:
    """Отправляли ли это видео: через браузер ИЛИ userbot-ом (если video_id совпадает с id в ссылке)."""
    return vid in web_sent or file_has_key_suffix(SENT_FILE, f":{vid}")


def check_token(request: web.Request) -> None:
    if not hmac.compare_digest(request.headers.get("X-Token", ""), RECEIVER_TOKEN):
        raise web.HTTPUnauthorized(text="bad token")


def video_id(request: web.Request) -> str:
    vid = request.query.get("id", "")
    if not ID_RE.match(vid):
        raise web.HTTPBadRequest(text="bad id")
    return vid


async def ping(request: web.Request) -> web.Response:
    check_token(request)
    return web.json_response({"ok": True})


async def seen(request: web.Request) -> web.Response:
    check_token(request)
    return web.json_response({"sent": already_sent(video_id(request))})


async def process_file(vid: str, path: str, caption: str, total: int) -> web.Response:
    """Проверяет MP4, готовит превью/метаданные и отправляет в Telegram. Сам файл path удаляет вызывающий."""
    with open(path, "rb") as f:
        head = f.read(16)
    if b"ftyp" not in head[:12]:
        log.warning("Получен не MP4 (id=%s, начало=%r)", vid, head)
        return web.json_response({"ok": False, "error": "not mp4"}, status=422)
    meta = {"tmp": []}
    try:
        async with _lock:
            meta = await prepare_video(path, None)
            async with make_tg_session() as tg:
                await send_to_telegram(tg, caption, meta)
        web_sent.add(vid)
        log.info("Видео id=%s (%.1f МБ) отправлено в Telegram", vid, total / 1048576)
        return web.json_response({"ok": True})
    except Exception as e:
        log.exception("Ошибка обработки id=%s", vid)
        return web.json_response({"ok": False, "error": str(e)[:200]}, status=500)
    finally:
        cleanup(None, meta)


async def upload(request: web.Request) -> web.Response:
    """Видео целиком одним запросом (для небольших файлов и curl)."""
    check_token(request)
    vid = video_id(request)
    if already_sent(vid):
        return web.json_response({"ok": True, "dup": True})
    if request.content_length and request.content_length > MAX_UPLOAD:
        raise web.HTTPRequestEntityTooLarge(max_size=MAX_UPLOAD, actual_size=request.content_length)
    caption = unquote(request.query.get("cap", ""))[:1024]

    tmp = tempfile.NamedTemporaryFile(suffix=".mp4", delete=False)
    try:
        total = 0
        async for chunk in request.content.iter_chunked(256 * 1024):
            total += len(chunk)
            if total > MAX_UPLOAD:
                raise web.HTTPRequestEntityTooLarge(max_size=MAX_UPLOAD, actual_size=total)
            tmp.write(chunk)
        tmp.close()
        return await process_file(vid, tmp.name, caption, total)
    finally:
        tmp.close()
        try:
            os.unlink(tmp.name)
        except OSError:
            pass


async def upload_chunk(request: web.Request) -> web.Response:
    """Видео частями: POST /upload_chunk?id=ID&i=N&n=ВСЕГО. Когда пришли все части, видео собирается и уходит в Telegram."""
    check_token(request)
    vid = video_id(request)
    try:
        i, n = int(request.query["i"]), int(request.query["n"])
    except (KeyError, ValueError):
        raise web.HTTPBadRequest(text="bad i/n")
    if not (0 <= i < n <= 64):
        raise web.HTTPBadRequest(text="bad i/n")
    if already_sent(vid):
        return web.json_response({"ok": True, "dup": True})
    caption = unquote(request.query.get("cap", ""))[:1024]

    status, full, missing = await receive_chunk(request, vid, i, n, MAX_UPLOAD)
    if status == "partial":
        return web.json_response({"ok": True, "done": False})
    if status == "missing":
        return web.json_response({"ok": False, "error": "missing parts", "missing": missing}, status=409)
    try:
        return await process_file(vid, full, caption, os.path.getsize(full))
    finally:
        shutil.rmtree(os.path.dirname(full), ignore_errors=True)


async def on_startup(app: web.Application) -> None:
    global _lock
    _lock = asyncio.Lock()
    os.makedirs(CHUNK_BASE, exist_ok=True)
    purge_stale()
    web_sent.load()
    log.info("Приёмник слушает 127.0.0.1:%d, уже отправлено через браузер: %d", RECEIVER_PORT, len(web_sent))


def main() -> None:
    mtproto.session_name = "web"  # отдельная сессия: userbot-процесс использует свою
    if not RECEIVER_TOKEN:
        raise SystemExit("Не задана переменная RECEIVER_TOKEN (см. .env.example)")
    app = web.Application()
    app.on_startup.append(on_startup)
    app.add_routes([
        web.get("/ping", ping), web.get("/seen", seen),
        web.post("/upload", upload), web.post("/upload_chunk", upload_chunk),
    ])
    web.run_app(app, host="127.0.0.1", port=RECEIVER_PORT, print=None)
