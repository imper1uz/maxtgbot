"""Правила "что не пересылать"."""
from __future__ import annotations

from typing import TYPE_CHECKING

from .config import (IGNORE_SENDERS, IGNORE_WORDS, MIN_QUALITY, MIN_VIDEO_BYTES, ONLY_SENDERS,
                     SKIP_FORWARDED)

if TYPE_CHECKING:
    from pymax import Message


def sender_id(message: Message) -> str:
    return str(getattr(message.sender, "id", message.sender))


def skip_reason(message: Message) -> str | None:
    """Почему сообщение не нужно пересылать (или None, если нужно)."""
    sid = sender_id(message).lower()
    text = (message.text or "").strip().lower()
    if sid in IGNORE_SENDERS:
        return "отправитель в MAX_IGNORE_SENDERS"
    if ONLY_SENDERS and sid not in ONLY_SENDERS:
        return "отправителя нет в MAX_ONLY_SENDERS"
    if any(w in text for w in IGNORE_WORDS):
        return "в подписи слово из MAX_IGNORE_WORDS"
    if SKIP_FORWARDED and type(getattr(message, "link", None)).__name__ == "ForwardLink":
        return "пересланное сообщение (SKIP_FORWARDED)"
    return None


def card_rule(quality: int | None) -> tuple[str | None, int]:
    """Фильтр "открыток" по качеству и размеру.

    Возвращает (причина пропуска до скачивания или None, минимальный размер файла для проверки при скачивании).
    Если заданы оба порога (MIN_QUALITY и MIN_VIDEO_MB) - пропускается только то, что И низкого качества,
    И маленькое. Если задан один - работает он."""
    low_q = bool(MIN_QUALITY and quality is not None and quality < MIN_QUALITY)
    if low_q and not MIN_VIDEO_BYTES:  # задано только качество - решаем до скачивания
        return f"открытка: лучшее качество {quality}p ниже {MIN_QUALITY}p", 0
    # размер проверяем, если задан только он, или если оба порога и качество низкое
    return None, (MIN_VIDEO_BYTES if (not MIN_QUALITY or low_q) else 0)
