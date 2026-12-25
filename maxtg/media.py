"""Работа с видеофайлами: скачивание и подготовка к отправке через ffmpeg."""
import asyncio
import json
import os
import shutil
import tempfile

import aiohttp

from .config import TG_MAX_BYTES, log
from .errors import SkipVideo

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


async def download(session: aiohttp.ClientSession, urls: list[str], min_bytes: int = 0) -> str | None:
    """Скачивает первое подходящее видео из urls во временный файл и возвращает путь.

    Ссылки идут от лучшего качества к худшему: слишком большой для Telegram файл заменяется следующим.
    Если файл меньше min_bytes, это "открытка": бросается SkipVideo ещё до скачивания тела."""
    for url in urls:
        tmp_name = None
        try:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=None, sock_read=120)) as r:
                if r.status != 200:
                    log.warning("Скачивание: HTTP %s", r.status)
                    continue
                is_vid = (r.headers.get("Content-Type") or "").startswith("video")
                if is_vid and min_bytes and r.content_length and r.content_length < min_bytes:
                    raise SkipVideo(f"открытка: размер {r.content_length / 1048576:.1f} МБ меньше {min_bytes / 1048576:.0f} МБ")
                if r.content_length and r.content_length > TG_MAX_BYTES:
                    log.info("Файл %.1f МБ больше лимита, пробую качество ниже", r.content_length / 1048576)
                    continue
                tmp = tempfile.NamedTemporaryFile(suffix=".mp4", delete=False)
                tmp_name = tmp.name
                total, too_big = 0, False
                try:
                    async for chunk in r.content.iter_chunked(256 * 1024):
                        total += len(chunk)
                        if total > TG_MAX_BYTES:
                            too_big = True
                            break
                        tmp.write(chunk)
                finally:
                    tmp.close()
                if too_big:
                    os.unlink(tmp_name)
                    tmp_name = None
                    log.info("Файл больше лимита, пробую качество ниже")
                    continue
                with open(tmp_name, "rb") as f:
                    head = f.read(16)
                log.info("Скачано %.2f МБ, content-type=%s, начало файла=%r",
                         total / 1048576, r.headers.get("Content-Type"), head)
                if b"ftyp" not in head[:12]:
                    log.warning("Это не MP4-файл, пропускаю этот вариант")
                    os.unlink(tmp_name)
                    tmp_name = None
                    continue
                result = tmp_name
                tmp_name = None  # файл успешно скачан, в finally удалять его не нужно
                return result
        except SkipVideo:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
            log.warning("Ошибка скачивания (%s: %s), пробую другое качество", type(e).__name__, e)
        finally:
            if tmp_name and os.path.exists(tmp_name):
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
    return None


async def _run(*cmd: str) -> tuple[int, bytes]:
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
    )
    out, _ = await proc.communicate()
    return proc.returncode, out


async def prepare_video(path: str, att=None) -> dict:
    """Готовит видео для Telegram: размеры, длительность, превью, метаданные в начале файла.

    Возвращает meta: path (файл для отправки), tmp (временные файлы, которые нужно удалить),
    а также width, height, duration и thumb, если удалось определить.
    Без ffmpeg/ffprobe Telegram получит голый файл (без превью и длительности)."""
    meta: dict = {"path": path, "tmp": []}
    try:
        w = getattr(att, "width", 0) or 0
        h = getattr(att, "height", 0) or 0
        if w and h:
            meta["width"], meta["height"] = w, h
        if not (FFMPEG and FFPROBE):
            log.warning("ffmpeg/ffprobe не найдены: видео уйдёт без превью и длительности "
                        "(установите: sudo apt install ffmpeg)")
            return meta

        # 1. размеры и длительность
        code, out = await _run(
            FFPROBE, "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height:stream_tags=rotate:stream_side_data=rotation:format=duration",
            "-of", "json", path,
        )
        duration = 0.0
        if code == 0 and out:
            info = json.loads(out)
            st = (info.get("streams") or [{}])[0]
            w, h = st.get("width") or w, st.get("height") or h
            rot = (st.get("tags") or {}).get("rotate")
            for sd in st.get("side_data_list") or []:
                rot = sd.get("rotation", rot)
            if rot is not None and abs(int(float(rot))) % 180 == 90:
                w, h = h, w  # вертикальное видео с поворотом в метаданных
            if w and h:
                meta["width"], meta["height"] = int(w), int(h)
            duration = float(info.get("format", {}).get("duration") or 0)
            if duration:
                meta["duration"] = int(round(duration))

        # 2. метаданные в начало файла (faststart), без перекодирования
        fast = path + ".fast.mp4"
        code, _ = await _run(FFMPEG, "-y", "-v", "error", "-i", path, "-c", "copy",
                             "-movflags", "+faststart", fast)
        if code == 0 and os.path.getsize(fast) > 0 and os.path.getsize(fast) <= TG_MAX_BYTES:
            meta["path"] = fast
            meta["tmp"].append(fast)
        elif os.path.exists(fast):
            os.unlink(fast)

        # 3. превью: кадр JPEG не больше 320 px по большей стороне
        thumb = path + ".jpg"
        for ss in ((min(1.0, duration / 2) if duration else 0), 0):
            code, _ = await _run(
                FFMPEG, "-y", "-v", "error", "-ss", f"{ss:.2f}", "-i", path, "-frames:v", "1",
                "-vf", "scale=320:320:force_original_aspect_ratio=decrease", "-q:v", "5", thumb,
            )
            if code == 0 and os.path.exists(thumb) and 0 < os.path.getsize(thumb) <= 200 * 1024:
                meta["thumb"] = thumb
                meta["tmp"].append(thumb)
                break
        log.info("Метаданные видео: %dx%d, %s c, превью=%s",
                 meta.get("width", 0), meta.get("height", 0), meta.get("duration", "?"),
                 "есть" if meta.get("thumb") else "нет")
    except Exception:
        log.exception("Не удалось подготовить видео, отправляю как есть")
    return meta


def cleanup(path: str | None, meta: dict) -> None:
    """Удаляет скачанный файл (если path задан) и все временные файлы, созданные prepare_video."""
    for f in ([path] if path else []) + list(meta.get("tmp", [])):
        try:
            os.unlink(f)
        except OSError:
            pass
