"""Приём большого файла частями по HTTP (общий код приёмника из браузера и сервера для приложения).

Клиент шлёт части по порядку: POST ...?id=ID&i=N&n=ВСЕГО. Части складываются во временную папку,
когда пришли все - собираются в один файл full.mp4.
"""
import os
import shutil
import tempfile
import time

from aiohttp import web

from .config import log

CHUNK_BASE = os.path.join(tempfile.gettempdir(), "maxweb_chunks")


def purge_stale(base: str = CHUNK_BASE, max_age: float = 7200) -> None:
    """Удаляет остатки оборванных загрузок старше max_age секунд."""
    try:
        for name in os.listdir(base):
            path = os.path.join(base, name)
            if time.time() - os.path.getmtime(path) > max_age:
                shutil.rmtree(path, ignore_errors=True)
    except FileNotFoundError:
        pass


async def receive_chunk(request: web.Request, vid: str, i: int, n: int, max_bytes: int,
                        base: str = CHUNK_BASE) -> tuple[str, str | None, list[int] | None]:
    """Принимает одну часть. Возвращает (статус, путь, пропущенные части):
      ("partial", None, None)      часть сохранена, ждём остальные
      ("missing", None, [..])      пришла последняя часть, но каких-то нет
      ("complete", путь, None)     все части собраны в файл; вызывающий обязан удалить папку dirname(путь)
    Бросает HTTPRequestEntityTooLarge, если суммарный размер больше max_bytes."""
    d = os.path.join(base, vid)
    os.makedirs(d, exist_ok=True)
    part = os.path.join(d, f"{i:04d}")
    others = sum(os.path.getsize(os.path.join(d, x)) for x in os.listdir(d)
                 if not x.endswith(".tmp") and x != f"{i:04d}" and x != "full.mp4")
    written = 0
    try:
        with open(part + ".tmp", "wb") as f:
            async for chunk in request.content.iter_chunked(256 * 1024):
                written += len(chunk)
                if others + written > max_bytes:
                    raise web.HTTPRequestEntityTooLarge(max_size=max_bytes, actual_size=others + written)
                f.write(chunk)
        os.replace(part + ".tmp", part)
    except BaseException:
        shutil.rmtree(d, ignore_errors=True)  # оборванная или слишком большая загрузка: чистим всё
        raise
    if i == 0:
        purge_stale(base)
        log.info("Принимаю id=%s: частей %d", vid, n)

    have = sorted(x for x in os.listdir(d) if not x.endswith(".tmp") and x != "full.mp4")
    if len(have) < n:
        if i == n - 1:  # последняя часть пришла, а каких-то нет
            return "missing", None, [k for k in range(n) if f"{k:04d}" not in have]
        return "partial", None, None

    full = os.path.join(d, "full.mp4")
    with open(full, "wb") as out:
        for k in range(n):
            with open(os.path.join(d, f"{k:04d}"), "rb") as src:
                shutil.copyfileobj(src, out)
    log.info("Получено id=%s: %.1f МБ", vid, os.path.getsize(full) / 1048576)
    return "complete", full, None
