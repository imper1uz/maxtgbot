#!/usr/bin/env python3
"""Проверка отправки больших файлов в Telegram по MTProto без отправки чего-либо: вход бота, прокси и поиск адресата.

Запуск из папки проекта:  python tools/check_mtproto.py
Берёт настройки из .env: TG_BOT_TOKEN, TG_CHAT_ID, TG_API_ID, TG_API_HASH, TG_MT_PROXY (или TG_PROXY). Сообщений не отправляет.
"""
import asyncio
import os
import sys

# Пакет maxtg лежит в корне проекта, на уровень выше папки tools; .env и cache/ тоже ищутся от корня
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from maxtg import mtproto  # noqa: E402
from maxtg.config import TG_API_HASH, TG_API_ID, TG_CHAT_ID, TG_MT_PROXY, TG_PROXY  # noqa: E402

mtproto.session_name = "check"  # отдельный файл сессии: проверка не мешает рабочей службе


def hint(e: Exception) -> str:
    text = f"{type(e).__name__}: {e}"
    low = text.lower()
    if "api_id" in low or "apiid" in low:
        return text + "\n  -> Проверьте TG_API_ID и TG_API_HASH (my.telegram.org, раздел API development tools)."
    if "could not find the input entity" in low or "channel_invalid" in low or "peer_id_invalid" in low:
        return (text + "\n  -> Бот не нашёл ваш чат. Он должен быть администратором канала. Для публичного канала укажите "
                "TG_CHAT_ID=@имя_канала (число -100... может не подойти).")
    if "connect" in low or "timed out" in low or "proxy" in low:
        return text + "\n  -> Нет соединения: проверьте, что работает туннель (systemctl status tgtunnel) и TG_MT_PROXY."
    if "access_token" in low or "bot_token" in low or "token" in low:
        return text + "\n  -> Проверьте TG_BOT_TOKEN."
    return text


async def main() -> int:
    if not (TG_API_ID and TG_API_HASH):
        print("Не заданы TG_API_ID и TG_API_HASH в .env (получить: https://my.telegram.org)")
        return 1
    proxy = TG_MT_PROXY or TG_PROXY
    print(f"Прокси для MTProto: {mtproto.proxy_dict()['addr'] + ':' + str(mtproto.proxy_dict()['port']) if proxy else 'нет'}")
    print(f"Адресат: TG_CHAT_ID={TG_CHAT_ID}\n")
    try:
        client = await mtproto._get_client()
        me = await client.get_me()
        print(f"1) Вход выполнен: бот @{me.username}")
    except Exception as e:
        print("1) Вход НЕ выполнен:", hint(e))
        return 1
    try:
        peer = await mtproto._get_peer(client)
        print(f"2) Адресат найден: {type(peer).__name__}")
    except Exception as e:
        print("2) Адресат НЕ найден:", hint(e))
        return 1
    finally:
        await client.disconnect()
    print("\nГотово: большие файлы можно отправлять. (Права на публикацию в канале эта проверка не проверяет.)")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))