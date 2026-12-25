"""Сервер для Android-приложения: принимает видео с телефона и публикует его в Telegram и MAX.

Работает внутри процесса userbot-а (использует его соединение с MAX, чтобы не заводить вторую сессию).
Включается, если задан PUBLISH_TOKEN. Слушает PUBLISH_HOST:PUBLISH_PORT (по умолчанию 127.0.0.1:8780;
чтобы достучаться с телефона, поставьте 0.0.0.0 или адрес VPN и закройте порт файрволом от интернета).

API (везде заголовок X-Token: PUBLISH_TOKEN):
  GET  /pub/ping                      проверка связи и возможностей сервера
  POST /pub/chunk?id=&i=&n=&name=&tg=1&mx=1&mxfile=0&cap=
                                      часть файла (тело - байты); когда пришли все части, начинается публикация
  GET  /pub/status?id=                ход публикации: общее состояние и результат по каждому адресату
"""
from __future__ import annotations

import asyncio
import hmac
import os
import re
import shutil
import tempfile
import time
from dataclasses import dataclass, field

from aiohttp import web
from pymax import Client, File, Video

from . import state
from .chunks import purge_stale, receive_chunk
from .config import (MAX_PUBLISH_CHAT_ID, PUBLISH_HOST, PUBLISH_MAX_BYTES, PUBLISH_MAX_RETRY_PAUSE, PUBLISH_PORT,
                     PUBLISH_TOKEN, TG_MAX_BYTES, log)
from .media import cleanup, prepare_video
from .telegram import make_tg_session, send_to_telegram

ID_RE = re.compile(r"^[0-9A-Za-z_-]{1,64}$")
PUB_BASE = os.path.join(tempfile.gettempdir(), "maxpub_chunks")
MB = 1024 * 1024


@dataclass
class Job:
    id: str
    name: str
    caption: str
    tg: bool
    mx: bool
    mx_as_file: bool
    created: float = field(default_factory=time.time)
    state: str = "processing"  # processing | done | error
    targets: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"found": True, "id": self.id, "name": self.name, "state": self.state, "targets": self.targets}


class Publisher:
    def __init__(self, client: Client):
        self.client = client
        self.jobs: dict[str, Job] = {}
        self.lock = asyncio.Lock()  # одно видео за раз: ffmpeg и загрузки не мешают друг другу
        self._tasks: set[asyncio.Task] = set()

    # ---------- HTTP ----------
    def _auth(self, request: web.Request) -> None:
        if not PUBLISH_TOKEN or not hmac.compare_digest(request.headers.get("X-Token", ""), PUBLISH_TOKEN):
            raise web.HTTPUnauthorized(text="bad token")

    @staticmethod
    def _vid(request: web.Request) -> str:
        vid = request.query.get("id", "")
        if not ID_RE.match(vid):
            raise web.HTTPBadRequest(text="bad id")
        return vid

    async def ping(self, request: web.Request) -> web.Response:
        self._auth(request)
        return web.json_response({
            "ok": True,
            "telegram_limit_mb": TG_MAX_BYTES // MB,
            "upload_limit_mb": PUBLISH_MAX_BYTES // MB,
            "max_chat_configured": MAX_PUBLISH_CHAT_ID is not None,
        })

    async def status(self, request: web.Request) -> web.Response:
        self._auth(request)
        job = self.jobs.get(self._vid(request))
        if not job:
            return web.json_response({"found": False}, status=404)
        return web.json_response(job.as_dict())

    async def chunk(self, request: web.Request) -> web.Response:
        self._auth(request)
        vid = self._vid(request)
        try:
            i, n = int(request.query["i"]), int(request.query["n"])
        except (KeyError, ValueError):
            raise web.HTTPBadRequest(text="bad i/n")
        if not (0 <= i < n <= 2048):
            raise web.HTTPBadRequest(text="bad i/n")
        q = request.query
        tg, mx = q.get("tg", "1") == "1", q.get("mx", "1") == "1"
        if not (tg or mx):
            raise web.HTTPBadRequest(text="no targets")
        if mx and MAX_PUBLISH_CHAT_ID is None:
            return web.json_response({"ok": False, "error": "на сервере не задан MAX_PUBLISH_CHAT_ID"}, status=400)
        if vid in self.jobs:  # повтор последней части после потерянного ответа: файл уже в работе, не трогаем его
            return web.json_response({"ok": True, "done": True, "dup": True})

        status, full, missing = await receive_chunk(request, vid, i, n, PUBLISH_MAX_BYTES, base=PUB_BASE)
        if status == "partial":
            return web.json_response({"ok": True, "done": False})
        if status == "missing":
            return web.json_response({"ok": False, "error": "missing parts", "missing": missing}, status=409)

        name = re.sub(r"[\\/\x00-\x1f]", "_", q.get("name", "video.mp4"))[:120] or "video.mp4"
        job = Job(vid, name, q.get("cap", "")[:1024], tg, mx, q.get("mxfile", "0") == "1")
        self._forget_old_jobs()
        self.jobs[vid] = job
        task = asyncio.create_task(self._run(job, full))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return web.json_response({"ok": True, "done": True})

    def _forget_old_jobs(self) -> None:
        for k in [k for k, j in self.jobs.items() if time.time() - j.created > 86400]:
            del self.jobs[k]

    def make_app(self) -> web.Application:
        app = web.Application()
        app.add_routes([web.get("/pub/ping", self.ping), web.get("/pub/status", self.status),
                        web.post("/pub/chunk", self.chunk)])
        return app

    # ---------- Публикация ----------
    async def _run(self, job: Job, full: str) -> None:
        log.info("Публикация id=%s (%s): Telegram=%s, MAX=%s%s", job.id, job.name, job.tg, job.mx,
                 " (как файл)" if job.mx_as_file else "")
        for target, wanted in (("telegram", job.tg), ("max", job.mx)):
            if wanted:
                job.targets[target] = "в очереди"
        try:
            async with self.lock:
                await asyncio.gather(
                    self._to_telegram(job, full) if job.tg else asyncio.sleep(0),
                    self._to_max(job, full) if job.mx else asyncio.sleep(0),
                )
        except Exception as e:  # сюда попадают только неожиданные сбои, ошибки адресатов обрабатываются внутри
            log.exception("Сбой публикации id=%s", job.id)
            for t, v in job.targets.items():
                if v in ("в очереди", "отправляю"):
                    job.targets[t] = f"ошибка: {e}"
        finally:
            shutil.rmtree(os.path.dirname(full), ignore_errors=True)
        job.state = "done" if all(v == "ok" for v in job.targets.values()) else "error"
        log.info("Публикация id=%s завершена: %s", job.id, job.targets)

    async def _to_telegram(self, job: Job, full: str) -> None:
        size = os.path.getsize(full)
        if size > TG_MAX_BYTES:
            job.targets["telegram"] = (f"ошибка: файл {size / MB:.0f} МБ больше лимита Bot API "
                                       f"({TG_MAX_BYTES // MB} МБ); для больших файлов нужен локальный Bot API (TG_API, TG_MAX_MB)")
            return
        job.targets["telegram"] = "отправляю"
        meta: dict = {"tmp": []}
        try:
            meta = await prepare_video(full, None)
            async with make_tg_session() as tg:
                await send_to_telegram(tg, job.caption, meta)
            job.targets["telegram"] = "ok"
        except Exception as e:
            log.exception("Telegram: ошибка публикации id=%s", job.id)
            job.targets["telegram"] = f"ошибка: {str(e)[:200]}"
        finally:
            cleanup(None, meta)

    async def _to_max(self, job: Job, full: str) -> None:
        chat = MAX_PUBLISH_CHAT_ID
        job.targets["max"] = "отправляю"
        state.suppress.begin(chat)  # свои сообщения в этом чате userbot пересылать в Telegram не будет
        try:
            for attempt in range(1, 4):
                try:
                    attachment = File(path=full, name=job.name) if job.mx_as_file else Video(path=full)
                    msg = await asyncio.wait_for(
                        self.client.send_message(chat_id=chat, text=job.caption or None, attachments=[attachment]),
                        timeout=3600,
                    )
                    if msg is not None and getattr(msg, "id", None) is not None:
                        state.suppress.add_message(msg.id)
                    job.targets["max"] = "ok"
                    return
                except Exception as e:
                    log.warning("MAX: попытка %d/3 для id=%s не удалась: %s", attempt, job.id, e)
                    if attempt == 3:
                        job.targets["max"] = f"ошибка: {str(e)[:200] or type(e).__name__}"
                    else:
                        await asyncio.sleep(PUBLISH_MAX_RETRY_PAUSE * attempt)
        finally:
            state.suppress.end(chat)


_publisher: Publisher | None = None


async def start(client: Client) -> None:
    """Запускает HTTP-сервер для приложения (один раз; при переподключении клиента просто обновляет ссылку на него)."""
    global _publisher
    if not PUBLISH_TOKEN:
        log.info("PUBLISH_TOKEN не задан: сервер для Android-приложения выключен")
        return
    if _publisher is not None:
        _publisher.client = client
        return
    os.makedirs(PUB_BASE, exist_ok=True)
    purge_stale(PUB_BASE)
    _publisher = Publisher(client)
    runner = web.AppRunner(_publisher.make_app(), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, PUBLISH_HOST, PUBLISH_PORT).start()
    log.info("Сервер для приложения слушает %s:%d (публикация в MAX: чат %s)",
             PUBLISH_HOST, PUBLISH_PORT, MAX_PUBLISH_CHAT_ID)
