"""Выгрузка всей истории чата MAX в Telegram в медленном темпе (python app.py --backfill)."""
from __future__ import annotations

import asyncio
from datetime import datetime

from pymax import Client, Message

from . import state
from .config import (BACKFILL_BATCH, BACKFILL_BATCH_PAUSE, BACKFILL_DELAY, BACKFILL_HISTORY_PAUSE, BACKFILL_MAX,
                     BACKFILL_SINCE, HISTORY_FILE, MAX_CHAT_ID, jitter, log)
from .forwarder import forward_message
from .history import fetch_page, is_rate_limit, load_history, save_history
from .max_api import collect_attaches, is_video


async def load_all_history(client: Client, since_ms: int) -> dict[int, Message] | None:
    """Загружает историю чата (продолжая с места остановки). None - если MAX не снял лимит на историю."""
    messages, complete = load_history()
    if complete:
        log.info("История чата уже загружена ранее (%d сообщений, %s). Чтобы загрузить заново, удалите этот файл.",
                 len(messages), HISTORY_FILE)
        return messages

    from_time = min((m.time for m in messages.values()), default=None)
    if messages:
        log.info("Продолжаю загрузку истории: уже есть %d сообщений", len(messages))
    else:
        log.info("Загружаю историю чата %s...", MAX_CHAT_ID)
    while not (since_ms and from_time is not None and from_time <= since_ms):
        try:
            page = await fetch_page(client, from_time)
        except Exception as e:
            if is_rate_limit(e):
                log.error("MAX не снимает лимит на историю. Прогресс сохранён (%d сообщений). "
                          "Запустите --backfill позже (лучше через несколько часов).", len(messages))
                return None
            raise
        new = [m for m in page if m.id not in messages]
        if not new:
            complete = True
            break
        for m in new:
            messages[m.id] = m
        save_history(messages, complete=False)
        oldest = min(m.time for m in new)
        log.info("Загружено сообщений: %d, самое старое от %s",
                 len(messages), datetime.fromtimestamp(oldest / 1000).strftime("%d.%m.%Y"))
        if since_ms and oldest <= since_ms:
            break  # дошли до нужной даты; историю считаем неполной - дальше можно догрузить
        from_time = oldest
        await asyncio.sleep(jitter(BACKFILL_HISTORY_PAUSE))
    if complete:
        save_history(messages, complete=True)
    return messages


async def run_backfill(client: Client) -> None:
    """Скачивает всю историю чата MAX и пересылает все видео в Telegram от старых к новым."""
    try:
        if MAX_CHAT_ID is None:
            log.error("Для --backfill задайте MAX_CHAT_ID в .env")
            return
        since_ms = 0
        if BACKFILL_SINCE:
            since_ms = int(datetime.strptime(BACKFILL_SINCE, "%Y-%m-%d").timestamp() * 1000)

        messages = await load_all_history(client, since_ms)
        if messages is None:
            return

        ordered = sorted(messages.values(), key=lambda m: m.time)
        ordered = [m.model_copy(update={"chat_id": MAX_CHAT_ID}) if m.chat_id is None else m for m in ordered]
        if since_ms:
            ordered = [m for m in ordered if m.time >= since_ms]
        with_video = [m for m in ordered if any(is_video(a) for _, _, a in collect_attaches(m))]
        log.info("Всего сообщений: %d, из них с видео: %d. Начинаю отправку.", len(ordered), len(with_video))

        pending = sum(
            1 for m in with_video for c, mid, a in collect_attaches(m)
            if is_video(a) and f"{c}:{mid}:{a.video_id}" not in state.sent
        )
        eta = pending * BACKFILL_DELAY
        if BACKFILL_BATCH:
            eta += pending / BACKFILL_BATCH * BACKFILL_BATCH_PAUSE
        log.info("К отправке ещё ~%d видео, ориентировочно %.1f ч (без учёта загрузки)", pending, eta / 3600 * 1.1)

        total = since_pause = 0
        for n, m in enumerate(with_video, 1):
            if BACKFILL_MAX and total >= BACKFILL_MAX:
                log.info("Достигнут лимит BACKFILL_MAX=%d. Остальное - при следующем запуске --backfill.", BACKFILL_MAX)
                break
            log.info("[%d/%d]", n, len(with_video))
            got = await forward_message(client, m, delay=BACKFILL_DELAY, with_date=True)
            total += got
            since_pause += got
            if BACKFILL_BATCH and since_pause >= BACKFILL_BATCH:
                pause = jitter(BACKFILL_BATCH_PAUSE)
                log.info("Длинный перерыв %.0f мин (отправлено уже %d)", pause / 60, total)
                await asyncio.sleep(pause)
                since_pause = 0
        log.info("Готово. Отправлено видео: %d. Можно остановить скрипт (Ctrl+C).", total)
    except Exception:
        log.exception("Ошибка при выгрузке истории")
    finally:
        try:
            await client.stop()
        except Exception:
            pass
