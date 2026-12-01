"""
Jobs: a file or files handed in, a tool run on them, the result to collect.

Each job is a folder, named by a random id, outside anything the web server
serves. The tool runs in a process of its own (engine/runner.py), so polling
answers at once however long it takes. Folders are removed an hour after the
job was started; nothing about a job is kept in the database.
"""

import fcntl
import json
import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

from django.conf import settings

from ..engine import registry
from ..engine.errors import ToolError
from ..engine.names import clean_stem

logger = logging.getLogger("django.request")
TTL = 3600
MOST_ACTIVE = 3  # per account
MOST_DISK = 3 * 1024**3
# One person's share of it, so that nobody can leave the others without room.
MOST_EACH = 800 * 1024**2
LEAST_FREE = 1024**3
_children = []
_timer = None
_timer_lock = threading.Lock()


class Busy(Exception):
    pass


class Full(Exception):
    pass


def directory():
    root = Path(getattr(settings, "PDF_TOOLS_DIR", "") or Path(tempfile.gettempdir()) / "schoolcore-pdf-tools")
    (root / "jobs").mkdir(mode=0o700, parents=True, exist_ok=True)
    return root


def folder_of(job):
    if not isinstance(job, str) or len(job) != 32:
        raise FileNotFoundError
    try:
        if uuid.UUID(hex=job).hex != job:
            raise ValueError
    except ValueError:
        raise FileNotFoundError
    folder = directory() / "jobs" / job
    if not folder.is_dir():
        raise FileNotFoundError
    return folder


def read_json(path, fallback=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return fallback


def clean(everything=False):
    """Remove jobs past their hour, and whatever an interrupted upload left."""
    root = directory()
    for place in ("jobs", "scans"):
        for folder in (root / place).glob("*"):
            try:
                old = time.time() - folder.stat().st_mtime > TTL
                born = (read_json(folder / "job.json") or {}).get("created_at")
                if everything or old or (born and time.time() - born > TTL):
                    stop(folder)
                    shutil.rmtree(folder, ignore_errors=True)
            except OSError:
                continue


def clean_later():
    """So that files go even if nobody comes back to the page."""
    global _timer

    def later():
        global _timer
        with _timer_lock:
            _timer = None
        try:
            clean()
            if any((directory() / "jobs").iterdir()):
                clean_later()
        except Exception:
            logger.exception("PDF tools clean-up failed")

    with _timer_lock:
        if _timer is None:
            _timer = threading.Timer(600, later)
            _timer.daemon = True
            _timer.start()


def used(root):
    return sum(f.stat().st_size for f in root.rglob("*") if f.is_file())


def make_room(owner=None):
    root = directory()
    if owner and sum(used(folder) for folder, _ in mine(owner)) > MOST_EACH:
        raise Full("Your files from the last hour take a lot of room. Download and delete some of them first, on the PDF tools page.")
    if shutil.disk_usage(root).free < LEAST_FREE:
        raise Full("The server is short of disk space. Tell whoever runs it.")
    if used(root) > MOST_DISK:
        clean()
        if used(root) > MOST_DISK:
            raise Full("The server has too many files waiting just now. Try again in a little while.")


def alive(folder):
    """Is the job's own process still there? It holds this lock while it lives."""
    try:
        with open(folder / "alive.lock", "a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return False
    except BlockingIOError:
        return True
    except OSError:
        return False


def stop(folder):
    if not alive(folder):
        return
    pid = (read_json(folder / "job.json") or {}).get("pid")
    if pid:
        try:
            os.killpg(pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass


def mine(owner):
    for folder in (directory() / "jobs").glob("*"):
        info = read_json(folder / "job.json")
        if info and info.get("owner") == owner:
            yield folder, info


def store(folder, uploads, prefix):
    """Write uploads under names of our own; their names are only ever labels."""
    out = []
    for n, upload in enumerate(uploads):
        stem, ext = os.path.splitext(os.path.basename(upload.name or ""))
        ext = "".join(c for c in ext.lower() if c.isalnum())[:8]
        path = f"in/{prefix}{n}.{ext or 'bin'}"
        with open(folder / path, "wb") as out_file:
            for chunk in upload.chunks():
                out_file.write(chunk)
        out.append({"path": path, "name": f"{clean_stem(stem, 'file')}.{ext or 'bin'}"})
    return out


def environment(folder):
    """Nothing of the web server's own environment: no database, no keys."""
    env = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "LANG": "C.UTF-8",
        "HOME": str(folder),
        "TMPDIR": str(folder / "tmp"),
        "XDG_CACHE_HOME": str(directory() / "cache"),
        "PYTHONPATH": str(settings.BASE_DIR),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    for key in ("TESSDATA_PREFIX", "LD_LIBRARY_PATH", "SSL_CERT_FILE"):
        if os.environ.get(key):
            env[key] = os.environ[key]
    return env


def make(owner, school, tool, options, files, assets, label=""):
    """A job's folder with its files in it, and what its process is told."""
    root = directory()
    job = uuid.uuid4().hex
    folder = root / "jobs" / job
    (folder / "in").mkdir(mode=0o700, parents=True)
    (folder / "tmp").mkdir()
    try:
        told = {
            "tool": tool, "options": options, "files": store(folder, files, "f"), "assets": store(folder, assets, "a"),
            "slots": str(root / "slots"), "workers": settings.PDF_TOOLS_WORKERS, "seconds": settings.PDF_TOOLS_SECONDS,
            "megabytes": settings.PDF_TOOLS_MEMORY_MB, "secrets": {},
        }
        uses = {tool} | {s.get("tool") for s in (options.get("steps") or []) if isinstance(s, dict)}
        if uses & {"summarize", "translate"} and settings.ANTHROPIC_API_KEY:
            told["secrets"]["ANTHROPIC_API_KEY"] = settings.ANTHROPIC_API_KEY
        info = {"job": job, "owner": owner, "school": school, "tool": tool, "created_at": time.time(),
                "label": label or ", ".join(f["name"] for f in told["files"])[:200]}
        (folder / "job.json").write_text(json.dumps(info))
        return folder, info, told
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def launch(folder, info, told):
    lock = open(folder / "alive.lock", "a")
    try:
        # Held by this handle, which the process inherits: the lock is free again
        # only when the process has ended, however it ended.
        fcntl.flock(lock, fcntl.LOCK_EX)
        with open(folder / "error.log", "wb") as errors:
            process = subprocess.Popen(
                [sys.executable, "-m", "pdftools.engine.runner", str(folder)], cwd=folder, env=environment(folder),
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errors, start_new_session=True, pass_fds=(lock.fileno(),),
            )
        info["pid"] = process.pid
        (folder / "job.json").write_text(json.dumps(info))
        try:
            process.stdin.write(json.dumps(told).encode())
            process.stdin.close()
        except BrokenPipeError:
            pass
        _children[:] = [c for c in _children if c.poll() is None] + [process]
        return process
    finally:
        lock.close()


def start(owner, school, tool, options, files, assets=()):
    clean()
    clean_later()
    active = sum(1 for folder, _ in mine(owner) if alive(folder))
    if active >= MOST_ACTIVE:
        raise Busy("You have three files being worked on. Wait for one of them to finish.")
    make_room(owner)
    folder, info, told = make(owner, school, tool, options, files, assets)
    try:
        launch(folder, info, told)
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return info


def run_now(tool, options, files, assets=(), seconds=90):
    """Run a small job and wait for it: (its folder, its status). The caller removes the folder."""
    folder, info, told = make("server", None, tool, options, files, assets)
    process = launch(folder, info, told)
    try:
        process.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        stop(folder)
        process.wait(timeout=10)
    status = state(folder, info)
    if status["status"] != "done":
        shutil.rmtree(folder, ignore_errors=True)
        raise ToolError(status.get("message") or "This could not be done.")
    return folder, status


def state(folder, info):
    status = read_json(folder / "status.json") or {"status": "queued"}
    if status["status"] in ("queued", "working") and not alive(folder):
        # read again: it may have finished between the two looks
        status = read_json(folder / "status.json") or status
        if status["status"] in ("queued", "working"):
            status = {"status": "failed", "message": "This stopped before it finished. The file may need more memory than the server has."}
    if status["status"] == "failed":
        log_error(folder, info)
    return status


def log_error(folder, info):
    path = folder / "error.log"
    try:
        if path.stat().st_size and not (folder / "logged").exists():
            (folder / "logged").touch()
            logger.error("PDF tool %s failed\n%s", info.get("tool"), path.read_text(errors="replace")[-4000:])
    except OSError:
        pass


def find(job, owner):
    """The folder and details of one of `owner`'s own jobs."""
    folder = folder_of(job)
    info = read_json(folder / "job.json")
    if not info or info.get("owner") != owner or time.time() - info["created_at"] > TTL:
        raise FileNotFoundError
    return folder, info


def describe(folder, info):
    status = state(folder, info)
    out = {"job": info["job"], "tool": info["tool"], "label": info["label"], "created_at": info["created_at"],
           "expires_at": info["created_at"] + TTL, **status}
    if status["status"] == "done":
        out["data"] = read_json(folder / "data.json", {})
    return out


def result_path(folder, info, name):
    """The path of a result: "0", "1", … or "zip"."""
    status = state(folder, info)
    if status["status"] != "done":
        raise FileNotFoundError
    if name == "zip":
        path = folder / "all.zip"
        title = registry.TOOLS.get(info["tool"], {}).get("title", "files")
        if not path.exists():
            raise FileNotFoundError
        return path, f"{title}.zip"
    files = status["files"]
    if not name.isascii() or not name.isdigit() or len(name) > 4:
        raise FileNotFoundError
    n = int(name)
    if not 0 <= n < len(files):
        raise FileNotFoundError
    path = folder / "out" / files[n]["name"]
    if not path.is_file() or path.parent != folder / "out":
        raise FileNotFoundError
    return path, files[n]["name"]


def remove(job, owner):
    folder, _ = find(job, owner)
    stop(folder)
    shutil.rmtree(folder, ignore_errors=True)
