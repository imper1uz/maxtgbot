"""Клиент MAX (userbot): вход в аккаунт, обработчики событий и точка входа."""
import asyncio
import os
import sys

from pymax import Client, Message

from . import publisher, state
from .backfill import run_backfill
from .config import CACHE_DIR, MAX_AUTH, MAX_CHAT_ID, MAX_PHONE, log
from .forwarder import forward_message


def build_client() -> Client:
    if MAX_AUTH == "qr":
        # Вход как в веб-версии: подтверждение QR-кодом в приложении MAX (без SMS)
        from pymax import WebClient

        return WebClient(work_dir=CACHE_DIR, session_name="web.db")
    if not MAX_PHONE:
        raise SystemExit("Укажите MAX_PHONE в .env или задайте MAX_AUTH=qr")
    return Client(phone=MAX_PHONE, work_dir=CACHE_DIR, session_name="main.db")


def register_handlers(client: Client, backfill: bool = False) -> None:
    tasks: list[asyncio.Task] = []  # ссылка на фоновую задачу, чтобы её не собрал сборщик мусора

    @client.on_start()
    async def on_start(client: Client) -> None:
        log.info("MAX-клиент запущен. Мой ID: %s", client.me.contact.id if client.me else "?")
        if os.getenv("DEBUG_LIST_CHATS"):
            for chat in list(getattr(client, "chats", []) or []) + list(getattr(client, "dialogs", []) or []):
                log.info("Чат: id=%s title=%s", getattr(chat, "id", "?"), getattr(chat, "title", ""))
        await publisher.start(client)  # сервер для Android-приложения (если задан PUBLISH_TOKEN)
        if backfill:
            tasks.append(asyncio.create_task(run_backfill(client)))  # в фоне, чтобы не блокировать клиент

    @client.on_message()
    async def on_message(message: Message, client: Client) -> None:
        if message.chat_id is None:
            return
        if MAX_CHAT_ID is not None and message.chat_id != MAX_CHAT_ID:
            return
        my_id = client.me.contact.id if client.me else None
        if state.suppress.should_skip(message.chat_id, message.id, message.sender, my_id):
            return  # это наша же публикация из приложения: в Telegram она уже отправлена оригиналом
        await forward_message(client, message)


def main() -> None:
    client = build_client()
    register_handlers(client, backfill="--backfill" in sys.argv)
    state.sent.load()
    asyncio.run(client.start())
