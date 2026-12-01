"""
Scan to PDF: photos taken with a phone, picked up on the computer.

The computer shows a link as a QR code; whoever opens it may add photos until it
closes, and do nothing else. Only the link's hash is kept, as the folder's name.
"""

import hashlib
import io
import json
import secrets
import shutil
import time

from PIL import Image

from .jobs import clean, clean_later, directory, make_room, read_json

OPEN_SECONDS = 20 * 60
MOST_PHOTOS = 60
MOST_BYTES = 12 * 1024 * 1024


def hashed(token):
    return hashlib.sha256(str(token).encode()).hexdigest()


def root():
    path = directory() / "scans"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def open_session(owner, school):
    clean()
    clean_later()
    make_room()
    for folder in root().glob("*"):
        if (read_json(folder / "job.json") or {}).get("owner") == owner:
            shutil.rmtree(folder, ignore_errors=True)  # one at a time
    token = secrets.token_urlsafe(24)
    folder = root() / hashed(token)
    folder.mkdir(mode=0o700)
    until = time.time() + OPEN_SECONDS
    (folder / "job.json").write_text(json.dumps({"owner": owner, "school": school, "created_at": time.time(), "until": until}))
    return token, until


def find(token, owner=None):
    """An open session's folder and details, by its link. `owner` also asks whose it is."""
    folder = root() / hashed(token)
    info = read_json(folder / "job.json")
    if not info or time.time() > info["until"] or (owner is not None and info["owner"] != owner):
        raise FileNotFoundError
    return folder, info


def photos(folder):
    return sorted(p.name for p in folder.glob("*.jpg"))


def add(folder, upload):
    """Keep a photo, decoded and written again: nothing but a picture is ever stored."""
    if upload.size > MOST_BYTES:
        raise ValueError("That photo is larger than 12 MB.")
    if len(photos(folder)) >= MOST_PHOTOS:
        raise ValueError(f"The most is {MOST_PHOTOS} photos.")
    Image.MAX_IMAGE_PIXELS = 80_000_000
    try:
        from PIL import ImageOps

        image = Image.open(upload)
        if image.format not in ("JPEG", "PNG", "WEBP", "MPO") or image.size[0] * image.size[1] > 80_000_000:
            raise ValueError
        image = ImageOps.exif_transpose(image).convert("RGB")
    except Exception:
        raise ValueError("That is not a photo this can read. Use JPG or PNG.")
    image.thumbnail((3200, 3200))
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=88)
    name = f"{time.time_ns():020d}.jpg"
    (folder / name).write_bytes(buffer.getvalue())
    return name


def close(token, owner):
    folder, _ = find(token, owner)
    shutil.rmtree(folder, ignore_errors=True)
