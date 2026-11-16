"""
storage.py — файловое хранилище фото объектов.

Файлы лежат вне папки backend, чтобы переживать деплой (который перезаписывает
backend/ и frontend/):  <repo>/media/properties/<property_id>/<photo_id>.jpg
Папка media в git не коммитится.
"""
from __future__ import annotations

import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MEDIA_DIR = os.path.normpath(os.path.join(BASE_DIR, "..", "media"))


def save_bytes(property_id: str, photo_id: str, data: bytes) -> str:
    """Сохранить файл фото, вернуть относительный путь (от MEDIA_DIR)."""
    rel = f"properties/{property_id}/{photo_id}.jpg"
    full = os.path.join(MEDIA_DIR, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "wb") as f:
        f.write(data)
    return rel


def read_bytes(rel: str) -> bytes | None:
    if not rel:
        return None
    full = os.path.join(MEDIA_DIR, rel)
    try:
        with open(full, "rb") as f:
            return f.read()
    except OSError:
        return None


def delete_file(rel: str) -> None:
    if not rel:
        return
    try:
        os.remove(os.path.join(MEDIA_DIR, rel))
    except OSError:
        pass
