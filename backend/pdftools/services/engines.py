"""Which programs this server has, so a tool it cannot run says so instead of failing."""

import json
import subprocess
import sys
import time

from django.conf import settings

from ..engine import registry
from .jobs import directory, environment

NAMES = {
    "core": "the PDF libraries (pip install -r requirements.txt)", "office": "LibreOffice", "gs": "Ghostscript", "ocr": "Tesseract (OCR)", "draw": "Pango (text drawing)",
    "ai": "a Claude key (ANTHROPIC_API_KEY)",
}
KEEP = 600
_found = {"at": 0.0, "have": None}


def have(fresh=False):
    if fresh or _found["have"] is None or time.monotonic() - _found["at"] > KEEP:
        _found["have"], _found["at"] = look(), time.monotonic()
    return {**_found["have"], "ai": bool(settings.ANTHROPIC_API_KEY)}


def look():
    try:
        done = subprocess.run(
            [sys.executable, "-m", "pdftools.engine.runner", "--check"], cwd=directory(), env=environment(directory()),
            stdin=subprocess.DEVNULL, capture_output=True, timeout=60,
        )
        return json.loads(done.stdout.decode().strip().splitlines()[-1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        # it could not even start: the libraries themselves are not there
        return {"core": False, "office": False, "gs": False, "ocr": False, "draw": False, "ocr_languages": []}


def missing(spec):
    found = have()
    return [NAMES[need] for need in ("core", *spec["needs"]) if not found.get(need)]


def catalog():
    tools = []
    for spec in registry.TOOLS.values():
        if spec.get("hidden"):
            continue
        tools.append({**registry.public(spec), "missing": missing(spec)})
    found = have()
    return {
        "groups": [{"code": c, "title": t} for c, t in registry.GROUPS],
        "tools": tools,
        "ocr_languages": found.get("ocr_languages", []),
        "ai": found["ai"],
        "max_mb": settings.PDF_TOOLS_MAX_MB,
        "kept_minutes": 60,
    }
