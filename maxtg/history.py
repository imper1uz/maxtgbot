"""Загрузка истории чата MAX с сохранением на диск и ожиданием при лимите MAX."""
from __future__ import annotations

import asyncio
import json
import os

from pymax import Client, Message

from .config import (BACKFILL_HISTORY_RETRIES, BACKFILL_HISTORY_WAIT, HISTORY_FILE, MAX_CHAT_ID, log)


def load_history() -> tuple[dict[int, Message], bool]:
    """Загруженная ранее история чата: (сообщения, загружена ли полностью)."""
    try:
        with open(HISTORY_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("chat_id") != MAX_CHAT_ID:
            return {}, False
        msgs = [Message.model_validate(d) for d in data.get("messages", [])]
        return {m.id: m for m in msgs}, bool(data.get("complete"))
    except (FileNotFoundError, json.JSONDecodeError, ValueError):
        return {}, False


def save_history(messages: dict[int, Message], complete: bool) -> None:
    os.makedirs(os.path.dirname(HISTORY_FILE), exist_ok=True)
    data = {
        "chat_id": MAX_CHAT_ID,
        "complete": complete,
        "messages": [m.model_dump(mode="json", by_alias=True) for m in messages.values()],
    }
    tmp = HISTORY_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, HISTORY_FILE)


def is_rate_limit(error: Exception) -> bool:
    return "too.many.requests" in str(error)


async def fetch_page(client: Client, from_time: int | None) -> list[Message]:
    """Одна страница истории (100 сообщений до from_time); при лимите MAX ждёт всё дольше (10, 20, 40, 60 мин...)."""
    wait = BACKFILL_HISTORY_WAIT
    for attempt in range(1, BACKFILL_HISTORY_RETRIES + 1):
        try:
            return await client.fetch_history(chat_id=MAX_CHAT_ID, backward=100, from_time=from_time)
        except Exception as e:
            if not is_rate_limit(e) or attempt == BACKFILL_HISTORY_RETRIES:
                raise
            log.warning("Лимит MAX на историю (попытка %d/%d). Жду %.0f мин...",
                        attempt, BACKFILL_HISTORY_RETRIES, wait / 60)
            await asyncio.sleep(wait)
            wait = min(wait * 2, 3600)
