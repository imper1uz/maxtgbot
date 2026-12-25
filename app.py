#!/usr/bin/env python3
"""Userbot: пересылка видео из чата MAX в Telegram.

  python app.py             слушать чат и пересылать новые видео
  python app.py --backfill  выгрузить в Telegram всё видео из истории чата (медленно, с паузами)

Настройки: .env (см. .env.example). Код - в пакете maxtg/.
"""
from maxtg.userbot import main

if __name__ == "__main__":
    main()
