"""Разбор данных MAX: вложения сообщений, ссылки на видео и доступное качество."""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

from .config import QUALITIES, log

if TYPE_CHECKING:
    from pymax import Message


def is_video(attach) -> bool:
    return type(attach).__name__ == "VideoAttachment" or (
        hasattr(attach, "video_id") and getattr(attach, "video_id", None) is not None
    )


def collect_attaches(message: Message) -> list[tuple[int, int, object]]:
    """Вложения (chat_id, message_id, вложение) самого сообщения и пересланного (ForwardLink).
    Ответы (ReplyLink) чужое видео не приносят."""
    items = [(message.chat_id, message.id, a) for a in (message.attaches or [])]
    link = getattr(message, "link", None)
    if type(link).__name__ == "ForwardLink" and getattr(link, "message", None) is not None:
        inner = link.message
        chat_id = getattr(link, "chat_id", None) or message.chat_id
        items += [(chat_id, inner.id, a) for a in (getattr(inner, "attaches", None) or [])]
    return items


def _dump(info) -> dict:
    return info.model_dump() if hasattr(info, "model_dump") else dict(vars(info))


def best_quality(info) -> int | None:
    """Лучшее доступное MP4-качество в ответе MAX (720 для ключа MP4_720); None, если определить нельзя."""
    found: list[int] = []

    def walk(obj):
        if isinstance(obj, dict):
            for k, v in obj.items():
                m = re.fullmatch(r"mp4_(\d+)", str(k).lower())
                if m and isinstance(v, str) and v.startswith("http"):
                    found.append(int(m.group(1)))
                walk(v)

    walk(_dump(info))
    return max(found) if found else None


def candidate_urls(info) -> list[str]:
    """Достаёт ссылки из ответа get_video_by_id; от лучшего качества к худшему."""
    data = _dump(info)
    flat: dict[str, str] = {}

    def walk(obj, prefix=""):
        if isinstance(obj, dict):
            for k, v in obj.items():
                walk(v, str(k))
        elif isinstance(obj, str) and obj.startswith("http"):
            flat[prefix] = obj

    walk(data)
    log.info("Варианты видео от MAX: %s", list(flat.keys()))
    lower = {k.lower(): v for k, v in flat.items()}  # MAX отдаёт ключи вроде "MP4_720"
    urls = [lower[q] for q in QUALITIES if q in lower]
    for k, v in flat.items():  # остальное (кроме HLS, превью и страницы external) - в хвост
        if v not in urls and k.lower() != "external" and "hls" not in k.lower() and "m3u8" not in v and "thumb" not in k.lower():
            urls.append(v)
    if not urls:
        log.warning("Нет ссылок на видео. Ответ MAX: %s", data)
    return urls
