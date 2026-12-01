"""
One job, in a process of its own: `python -m pdftools.engine.runner <folder>`.

What to do comes in on stdin (so a PDF's password is never written to disk),
how far it has got goes out to status.json, and the results to out/. The
process holds `alive.lock` for as long as it lives, which is how the web server
knows a job that died from one that is still working.
"""

import fcntl
import importlib
import json
import os
import resource
import shutil
import signal
import sys
import time
import traceback
import zipfile
from pathlib import Path

from . import registry
from .common import Context, Source, results
from .errors import ToolError, Unavailable

QUEUE_SECONDS = 900


def call(engine, ctx, sources, options):
    module, function = engine.split(".")
    getattr(importlib.import_module(f"{__package__}.{module}"), function)(ctx, sources, options)


class Status:
    def __init__(self, folder):
        self.folder, self.last = folder, 0.0

    def write(self, **values):
        path = self.folder / "status.json"
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(values))
        temporary.replace(path)

    def progress(self, done, total, text=""):
        now = time.monotonic()
        if now - self.last > 0.3 or done == 0:
            self.last = now
            self.write(status="working", done=done, total=total, text=text)


def slot(folder, count):
    """Wait for one of `count` places to work in. The place is free again when this process ends."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    until = time.monotonic() + QUEUE_SECONDS
    while time.monotonic() < until:
        for n in range(count):
            handle = open(folder / f"slot-{n}.lock", "a")
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return handle
            except BlockingIOError:
                handle.close()
        time.sleep(0.4)
    raise ToolError("The server is busy with other files. Try again in a few minutes.")


def limit(seconds, megabytes):
    def out_of_time(*_):
        raise ToolError("This took too long and was stopped. Try a smaller file, or fewer pages.")

    def stop(*_):
        raise SystemExit(1)

    signal.signal(signal.SIGALRM, out_of_time)
    signal.signal(signal.SIGTERM, stop)
    signal.alarm(seconds)
    # A hang in C code never sees the alarm; the processor limit kills it.
    resource.setrlimit(resource.RLIMIT_CPU, (seconds * 2, seconds * 2 + 5))
    resource.setrlimit(resource.RLIMIT_FSIZE, (512 * 1024 * 1024, 512 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if megabytes:
        resource.setrlimit(resource.RLIMIT_AS, (megabytes * 1024 * 1024,) * 2)
    os.nice(5)
    try:
        # should the server ever run out of memory, this goes, not the database
        Path("/proc/self/oom_score_adj").write_text("900")
    except OSError:
        pass


def collect(ctx):
    files = results(ctx)
    ctx._looked = 0.0
    ctx.check_room()
    if len(files) > 1:
        bundle = ctx.folder / "all.zip"
        with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as out:
            for path in files:
                out.write(path, path.name)
    return [{"name": p.name, "size": p.stat().st_size} for p in files]


def main():
    folder = Path(sys.argv[1])
    job = json.load(sys.stdin)
    status = Status(folder)
    held, done = None, False
    try:
        status.write(status="queued")
        held = slot(job["slots"], job["workers"])
        limit(job["seconds"], job["megabytes"])
        status.write(status="working", done=0, total=1, text="Starting")
        spec = registry.get(job["tool"])
        ctx = Context(folder, progress=status.progress, secrets=job.get("secrets"))
        ctx.assets = [Source(folder / a["path"], a["name"]) for a in job.get("assets", [])]
        sources = [Source(folder / f["path"], f["name"]) for f in job["files"]]
        call(spec["engine"], ctx, sources, job["options"])
        files = collect(ctx)
        if not files and not ctx.data:
            raise ToolError("Nothing was made from this file.")
        signal.alarm(0)
        (folder / "data.json").write_text(json.dumps(ctx.data))
        status.write(status="done", files=files, notes=ctx.notes, zip=len(files) > 1)
        done = True
    except Unavailable as error:
        status.write(status="failed", message=str(error), kind="unavailable")
    except ToolError as error:
        status.write(status="failed", message=str(error))
    except MemoryError:
        status.write(status="failed", message="This file is too large for the server. Try a smaller one, or fewer pages.")
    except SystemExit:
        status.write(status="failed", message="Stopped.")
    except BaseException:
        traceback.print_exc()
        status.write(status="failed", message="Something in this file could not be handled. Try Repair PDF on it first.")
    finally:
        signal.alarm(0)
        for name in ("tmp", "in") if done else ("tmp", "in", "out"):
            shutil.rmtree(folder / name, ignore_errors=True)
        if not done:
            (folder / "all.zip").unlink(missing_ok=True)
        for path in folder.glob("step-*"):
            shutil.rmtree(path, ignore_errors=True)
        if held:
            held.close()


def check():
    """What this server has, as JSON. Run in its own process: WeasyPrint's libraries may be missing."""
    from .common import find_program
    from .ocr import languages

    import docx  # noqa: F401
    import openpyxl  # noqa: F401
    import pdfplumber  # noqa: F401
    import pptx  # noqa: F401
    import pypdfium2  # noqa: F401

    have = {"core": True, "office": bool(find_program("soffice", "libreoffice")), "gs": bool(find_program("gs")), "ocr": bool(find_program("tesseract"))}
    have["ocr_languages"] = languages() if have["ocr"] else []
    try:
        import weasyprint  # noqa: F401

        have["draw"] = True
    except Exception:
        have["draw"] = False
    print("\n" + json.dumps(have))


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        check()
    else:
        main()
