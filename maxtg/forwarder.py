"""Пересылка видео из одного сообщения MAX в Telegram."""
from __future__ import annotations

import asyncio
from datetime import datetime
from typing import TYPE_CHECKING

import aiohttp

from . import state
from .config import jitter, log
from .errors import SkipVideo
from .filters import card_rule, sender_id, skip_reason
from .max_api import best_quality, candidate_urls, collect_attaches, is_video
from .media import cleanup, download, prepare_video
from .telegram import make_tg_session, send_to_telegram

if TYPE_CHECKING:
    from pymax import Client, Message


async def forward_message(client: Client, message: Message, delay: float = 0, with_date: bool = False) -> int:
    """Пересылает видео из сообщения в Telegram. Возвращает число отправленных видео.

    delay    пауза (с разбросом) после каждой попытки - для медленной выгрузки истории;
    with_date  добавить к подписи дату исходного сообщения (в канале все посты иначе датированы сегодняшним днём)."""
    videos = [(c, m, a) for c, m, a in collect_attaches(message) if is_video(a)]
    if not videos:
        return 0

    text = (message.text or "").strip()
    log.info("Видео в чате: sender=%s text=%r", sender_id(message), text[:60])
    reason = skip_reason(message)
    if reason:
        log.info("Пропуск: %s", reason)
        return 0

    caption = text
    if with_date and message.time:
        date = datetime.fromtimestamp(message.time / 1000).strftime("%d.%m.%Y")
        caption = f"{date}\n{text}".strip()

    sent = 0
    async with aiohttp.ClientSession() as http:
        for chat_id, message_id, att in videos:
            key = f"{chat_id}:{message_id}:{att.video_id}"
            if key in state.seen or key in state.sent:
                continue
            state.seen.add(key)
            try:
                info = await client.get_video_by_id(
                    chat_id=chat_id, message_id=message_id, video_id=att.video_id
                )
                urls = candidate_urls(info) if info else []
                if not urls:
                    state.seen.discard(key)
                    continue
                skip, min_bytes = card_rule(best_quality(info))
                if skip:
                    raise SkipVideo(skip)
                path = await download(http, urls, min_bytes)
                if not path:
                    log.warning("Видео не скачалось или больше лимита Telegram")
                    state.seen.discard(key)
                    continue
                meta = await prepare_video(path, att)
                try:
                    async with make_tg_session() as tg_http:
                        await send_to_telegram(tg_http, caption, meta)
                finally:
                    cleanup(path, meta)
                state.sent.add(key)
                sent += 1
                log.info("Видео отправлено в Telegram")
            except SkipVideo as e:
                log.info("Пропуск: %s", e)
            except Exception:
                log.exception("Ошибка пересылки видео")
                state.seen.discard(key)  # при повторном запуске --backfill попробуем ещё раз
            finally:
                if delay:  # пауза после любой попытки, даже неудачной - не долбим MAX при ошибках
                    pause = jitter(delay)
                    log.info("Пауза %.0f с", pause)
                    await asyncio.sleep(pause)
    return sent
