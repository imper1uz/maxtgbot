import asyncio
import os
from dotenv import load_dotenv

# Здесь импортируйте ваши клиенты MAX и Telegram точно так же, как в app.py
# Например: from pymax import MaxClient

load_dotenv()

MAX_CHANNEL_ID = os.getenv("MAX_CHANNEL_ID")
TG_CHANNEL_ID = os.getenv("TG_CHANNEL_ID")

async def migrate_all_videos():
    # 1. Авторизация (скопируйте этот кусок прямо из app.py)
    # Например, это может выглядеть так:
    max_token = os.getenv("MAX_TOKEN") # Или как у вас называется токен в .env
    tg_token = os.getenv("TG_TOKEN")
    
    max_client = MaxClient(max_token) # Замените на ваши классы из app.py
    tg_client = TelegramClient(tg_token)
    
    # Обязательно нужно запустить клиенты, если pymax этого требует
    await max_client.start()
    # await tg_client.start()

    print(f"Начинаем выгрузку видео из канала {MAX_CHANNEL_ID}...")
    last_msg_id = None # Переменная для сдвига страниц
    total_videos = 0

    while True:
        try:
            # Запрашиваем историю. Параметры пагинации чаще всего называются offset_id, max_id или offset
            if last_msg_id:
                messages = await max_client.fetch_history(MAX_CHANNEL_ID, limit=50, offset_id=last_msg_id)
            else:
                messages = await max_client.fetch_history(MAX_CHANNEL_ID, limit=50)
        except Exception as e:
            print(f"Ошибка при получении истории: {e}")
            break

        # Если сообщений больше нет, выходим из цикла
        if not messages:
            print("Достигнут конец истории.")
            break

        for msg in messages:
            # Проверяем, есть ли в сообщении видео (названия атрибутов возьмите из вашего app.py)
            if getattr(msg, 'video', None): 
                print(f"Найдено видео в сообщении {msg.id}. Скачиваем...")

                # Скачиваем видео локально
                file_path = await max_client.download(msg)

                # Формируем подпись с ограничением Telegram
                caption = msg.text[:1024] if getattr(msg, 'text', None) else ""

                # Отправляем в Telegram
                print("Пересылаем в Telegram...")
                await tg_client.send_video(TG_CHANNEL_ID, file_path, caption=caption)

                # Удаляем локальный файл, чтобы не забить диск сервера
                if os.path.exists(file_path):
                    os.remove(file_path)
                
                total_videos += 1

                # Обязательная пауза, чтобы Telegram не заблокировал бота за Flood (спам)
                await asyncio.sleep(3)

        # Обновляем ID для загрузки следующей страницы
        # Если API выдает сообщения от новых к старым, берем ID последнего в списке
        last_msg_id = messages[-1].id

    print(f"Миграция завершена! Перенесено видео: {total_videos}")

if __name__ == "__main__":
    # Запуск асинхронного скрипта
    asyncio.run(migrate_all_videos())
