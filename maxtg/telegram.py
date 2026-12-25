"""Отправка видео в Telegram через Bot API (с SOCKS5-прокси, превью и повтором при лимите 429)."""
import asyncio
import ipaddress
import os
from urllib.parse import urlparse

import aiohttp

from .config import (TG_API, TG_API_VIA_PROXY, TG_CHAT_ID, TG_MTPROTO, TG_PROXY, TG_TOKEN, TG_UPLOAD_TIMEOUT, log)

CLOUD_LIMIT = 50 * 1024 * 1024  # больше этого облачный Bot API не принимает


def api_is_local() -> bool:
    """TG_API указывает на локальный Bot API server (localhost или адрес частной сети), а не на api.telegram.org."""
    host = urlparse(TG_API).hostname or ""
    if host == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private


def make_tg_session() -> aiohttp.ClientSession:
    """Сессия для Telegram: через SOCKS5, если задан TG_PROXY. MAX и скачивание видео идут напрямую.
    К локальному Bot API server (TG_API в локальной сети) прокси не применяется: он нужен самому серверу."""
    if not TG_PROXY or (api_is_local() and not TG_API_VIA_PROXY):
        return aiohttp.ClientSession()
    from aiohttp_socks import ProxyConnector

    # rdns=True: DNS-имя api.telegram.org разрешается на стороне прокси
    return aiohttp.ClientSession(connector=ProxyConnector.from_url(TG_PROXY, rdns=True))


async def send_to_telegram(session: aiohttp.ClientSession, caption: str, meta: dict) -> None:
    """Отправляет видео. meta - результат media.prepare_video: path, width, height, duration, thumb.

    Файлы больше 50 МБ при TG_MTPROTO=1 уходят по MTProto (Telethon); остальное - через Bot API."""
    if TG_MTPROTO and not api_is_local() and os.path.getsize(meta["path"]) > CLOUD_LIMIT:
        from . import mtproto

        await mtproto.send_video(caption, meta)
        return
    while True:
        form = aiohttp.FormData()
        form.add_field("chat_id", TG_CHAT_ID)
        form.add_field("caption", caption[:1024])
        form.add_field("supports_streaming", "true")
        for k in ("width", "height", "duration"):
            if meta.get(k):
                form.add_field(k, str(meta[k]))
        files = [open(meta["path"], "rb")]
        try:
            form.add_field("video", files[0], filename="video.mp4", content_type="video/mp4")
            if meta.get("thumb"):
                files.append(open(meta["thumb"], "rb"))
                form.add_field("thumbnail", "attach://thumb0")
                form.add_field("thumb0", files[1], filename="thumb.jpg", content_type="image/jpeg")
            async with session.post(
                f"{TG_API}/bot{TG_TOKEN}/sendVideo", data=form,
                timeout=aiohttp.ClientTimeout(total=TG_UPLOAD_TIMEOUT),
            ) as r:
                body = await r.json(content_type=None)  # Telegram/прокси могут ответить не JSON-ом
        finally:
            for f in files:
                f.close()
        if r.status == 429:
            wait = body.get("parameters", {}).get("retry_after", 5)
            log.warning("Telegram 429, жду %s c", wait)
            await asyncio.sleep(wait + 1)
            continue
        if not body.get("ok"):
            raise RuntimeError(f"Telegram: {body}")
        return
