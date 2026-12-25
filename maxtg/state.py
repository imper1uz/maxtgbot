"""Запоминание уже отправленных видео, чтобы не слать дубли после перезапуска."""
import json
import os
import time

from .config import SENT_FILE


class SentStore:
    """Множество ключей отправленных видео, сохраняемое в JSON-файл."""

    def __init__(self, path: str):
        self.path = path
        self.keys: set[str] = set()

    def load(self) -> None:
        try:
            with open(self.path, encoding="utf-8") as f:
                self.keys.update(json.load(f))
        except (FileNotFoundError, json.JSONDecodeError):
            pass

    def save(self) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp_path = f"{self.path}.{os.getpid()}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(sorted(self.keys), f)
        os.replace(tmp_path, self.path)

    def add(self, key: str) -> None:
        self.keys.add(key)
        self.save()

    def __contains__(self, key: str) -> bool:
        return key in self.keys

    def __len__(self) -> int:
        return len(self.keys)


def file_has_key_suffix(path: str, suffix: str) -> bool:
    """Есть ли в чужом файле состояния ключ, оканчивающийся на suffix (читается с диска заново)."""
    try:
        with open(path, encoding="utf-8") as f:
            return any(k.endswith(suffix) for k in json.load(f))
    except (FileNotFoundError, json.JSONDecodeError):
        return False


# Состояние userbot-а: что уже отправлено, и что обрабатывается прямо сейчас в этом запуске
sent = SentStore(SENT_FILE)
seen: set[str] = set()


class Suppressor:
    """Не даёт userbot-у переслать в Telegram то, что мы сами только что опубликовали в MAX из приложения.

    Иначе публикация в MAX вернулась бы как новое сообщение от нашего аккаунта и ушла бы в Telegram ещё раз
    (уже пережатая MAX до 720p). Пока идёт публикация в чат и ещё немного после неё свои видео в этом чате
    игнорируются; точно опознаются сообщения по id."""

    def __init__(self, grace: float = 45.0):
        self.grace = grace
        self.ids: set[int] = set()
        self._active: dict[int, int] = {}
        self._until: dict[int, float] = {}

    def begin(self, chat_id: int) -> None:
        self._active[chat_id] = self._active.get(chat_id, 0) + 1

    def end(self, chat_id: int) -> None:
        self._active[chat_id] = max(0, self._active.get(chat_id, 0) - 1)
        self._until[chat_id] = time.monotonic() + self.grace

    def add_message(self, message_id: int) -> None:
        self.ids.add(message_id)
        if len(self.ids) > 500:
            self.ids = set(sorted(self.ids)[-200:])

    def should_skip(self, chat_id: int | None, message_id: int, sender, my_id) -> bool:
        if message_id in self.ids:
            return True
        if chat_id is None or my_id is None or sender != my_id:
            return False  # чужие сообщения не трогаем
        return self._active.get(chat_id, 0) > 0 or time.monotonic() < self._until.get(chat_id, 0.0)


suppress = Suppressor()
