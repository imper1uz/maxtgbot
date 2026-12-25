"""Отправка больших видео (до 2 ГБ) в Telegram по MTProto от имени бота (Telethon).

Bot API принимает файлы до 50 МБ, а по MTProto бот может загружать до 2000 МБ. Библиотека Telethon сама умеет SOCKS5,
поэтому ваш прокси (TG_PROXY) используется напрямую, без отдельного сервера и системных туннелей.
Модуль подключается лениво: без TG_MTPROTO=1 и без установленного telethon проект работает как раньше.
"""
from __future__ import annotations

import asyncio
import os
from urllib.parse import unquote, urlparse

from .config import (CACHE_DIR, TG_API_HASH, TG_API_ID, TG_CHAT_ID, TG_MT_IPV6, TG_MT_PROXY, TG_MT_TIMEOUT, TG_PROXY, TG_TOKEN,
                     TG_UPLOAD_TIMEOUT, log)

# У каждого процесса своя сессия: два соединения с одним ключом авторизации мешают друг другу
session_name = "app"

_client = None
_peer = None
_lock = asyncio.Lock()


def proxy_dict() -> dict | None:
    """TG_MT_PROXY (или, если он не задан, TG_PROXY) вида socks5://user:pass@host:port -> формат прокси Telethon."""
    url = TG_MT_PROXY or TG_PROXY
    if not url:
        return None
    u = urlparse(url)
    scheme = (u.scheme or "socks5").lower()
    scheme = {"socks5h": "socks5", "socks4a": "socks4"}.get(scheme, scheme)
    if scheme not in ("socks5", "socks4", "http") or not u.hostname:
        raise ValueError(f"Не удалось разобрать адрес прокси: {url!r}")
    return {
        "proxy_type": scheme,
        "addr": u.hostname,
        "port": u.port or (8080 if scheme == "http" else 1080),
        "rdns": True,  # имена разрешаются на стороне прокси
        "username": unquote(u.username) if u.username else None,
        "password": unquote(u.password) if u.password else None,
    }


async def _get_client():
    global _client
    async with _lock:
        if _client is not None and _client.is_connected():
            return _client
        if not (TG_API_ID and TG_API_HASH):
            raise RuntimeError("Для файлов больше 50 МБ задайте TG_API_ID и TG_API_HASH (my.telegram.org), см. README")
        try:
            from telethon import TelegramClient
        except ImportError:
            raise RuntimeError("Не установлен telethon: pip install telethon 'python-socks[asyncio]'")
        os.makedirs(CACHE_DIR, exist_ok=True)
        client = TelegramClient(
            os.path.join(CACHE_DIR, f"tg_mtproto_{session_name}"), int(TG_API_ID), TG_API_HASH,
            proxy=proxy_dict(), connection_retries=3, retry_delay=2, timeout=TG_MT_TIMEOUT, use_ipv6=TG_MT_IPV6,
        )
        try:
            await client.start(bot_token=TG_TOKEN)
        except ConnectionError as e:
            await client.disconnect()
            raise RuntimeError(
                f"Нет соединения с Telegram по MTProto ({e}). Прокси должен пропускать соединения к дата-центрам Telegram "
                f"(адреса 149.154.x.x и 91.108.x.x, порт 443). Время на подключение: TG_MT_TIMEOUT={TG_MT_TIMEOUT} с"
            ) from e
        log.info("MTProto-клиент Telegram подключён (сессия %s, прокси: %s)", session_name,
                 "отдельный TG_MT_PROXY" if TG_MT_PROXY else ("TG_PROXY" if TG_PROXY else "нет"))
        _client = client
        return client


async def _get_peer(client):
    """Адресат из TG_CHAT_ID: @username, канал/супергруппа -100..., обычная группа -N."""
    global _peer
    if _peer is not None:
        return _peer
    from telethon.tl import functions, types

    chat = TG_CHAT_ID.strip()
    if chat.startswith("@") or not chat.lstrip("-").isdigit():
        _peer = await client.get_input_entity(chat)
    else:
        n = int(chat)
        if str(n).startswith("-100"):
            # Бот не знает access_hash канала заранее; сервер выдаёт его по запросу с нулевым хэшем (бот должен быть в канале)
            channel_id = int(str(n)[4:])
            res = await client(functions.channels.GetChannelsRequest([types.InputChannel(channel_id, 0)]))
            _peer = types.InputPeerChannel(channel_id, res.chats[0].access_hash)
        elif n < 0:
            _peer = types.InputPeerChat(-n)
        else:
            raise RuntimeError("Для отправки по MTProto в личный чат укажите TG_CHAT_ID в виде @username; числовой id пользователя не подходит")
    return _peer


async def send_video(caption: str, meta: dict) -> None:
    """Отправляет видео meta['path'] (с превью и размерами из meta) в TG_CHAT_ID."""
    from telethon.tl.types import DocumentAttributeVideo

    client = await _get_client()
    peer = await _get_peer(client)
    attributes = [DocumentAttributeVideo(
        duration=int(meta.get("duration") or 0), w=int(meta.get("width") or 0), h=int(meta.get("height") or 0),
        supports_streaming=True,
    )]
    shown = {"pct": -1}

    def progress(done: int, total: int) -> None:
        pct = int(done * 100 / total) // 25 * 25
        if pct != shown["pct"]:
            shown["pct"] = pct
            log.info("MTProto: загружено %d%% (%.0f из %.0f МБ)", pct, done / 1048576, total / 1048576)

    await asyncio.wait_for(
        client.send_file(peer, meta["path"], caption=caption[:1024], attributes=attributes, thumb=meta.get("thumb"),
                         supports_streaming=True, force_document=False, progress_callback=progress),
        timeout=TG_UPLOAD_TIMEOUT,
    )
