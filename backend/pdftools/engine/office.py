"""Word, PowerPoint and Excel to PDF, with LibreOffice."""

import os
import re
import shutil
import zipfile
from urllib.parse import quote

from .common import Source, need_program, out_path, run
from .errors import ToolError

OOXML = {"docx", "docm", "dotx", "xlsx", "xlsm", "xltx", "pptx", "pptm", "ppsx", "potx"}
MOST_UNPACKED = 400 * 1024 * 1024

# A document can ask the program opening it to fetch other things: a picture on
# a web server, a template on a file share, a file on this machine. LibreOffice
# is told to run no macros, update no links and use a proxy that is not there.
PROFILE = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="BlockUntrustedRefererLinks" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="DisableActiveContent" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Writer/Content/Update"><prop oor:name="Link" oor:op="fuse"><value>0</value></prop></item>
<item oor:path="/org.openoffice.Office.Calc/Content/Update"><prop oor:name="Link" oor:op="fuse"><value>1</value></prop></item>
<item oor:path="/org.openoffice.Inet/Settings"><prop oor:name="ooInetProxyType" oor:op="fuse"><value>2</value></prop></item>
<item oor:path="/org.openoffice.Inet/Settings"><prop oor:name="ooInetHTTPProxyName" oor:op="fuse"><value>127.0.0.1</value></prop></item>
<item oor:path="/org.openoffice.Inet/Settings"><prop oor:name="ooInetHTTPProxyPort" oor:op="fuse"><value>9</value></prop></item>
<item oor:path="/org.openoffice.Inet/Settings"><prop oor:name="ooInetHTTPSProxyName" oor:op="fuse"><value>127.0.0.1</value></prop></item>
<item oor:path="/org.openoffice.Inet/Settings"><prop oor:name="ooInetHTTPSProxyPort" oor:op="fuse"><value>9</value></prop></item>
<item oor:path="/org.openoffice.Inet/Settings"><prop oor:name="ooInetNoProxy" oor:op="fuse"><value></value></prop></item>
</oor:items>
"""


def to_pdf(ctx, sources, options):
    office = need_program("LibreOffice", "soffice", "libreoffice")
    for n, source in enumerate(sources):
        ctx.progress(n, len(sources), f"Converting {source.name}")
        made = convert(ctx, office, source, options)
        shutil.move(made, out_path(ctx, source.stem, "pdf"))


OLDER = {"doc": ("writer", "MS Word 97"), "ppt": ("impress", "MS PowerPoint 97")}


def to_older(ctx, path, ext):
    """A DOCX or PPTX just made, saved again as the DOC or PPT older Office opens."""
    office = need_program("LibreOffice", "soffice", "libreoffice")
    made = convert(ctx, office, Source(path, path.name), {"to": f"{ext}:{OLDER[ext][1]}"})
    target = path.with_suffix(f".{ext}")
    shutil.move(made, target)
    path.unlink()
    ctx.made[ctx.made.index(path)] = target


def convert(ctx, office, source, options=None):
    options = options or {}
    folder = ctx.tmp / f"office-{os.urandom(4).hex()}"
    (folder / "profile" / "user").mkdir(parents=True)
    (folder / "profile" / "user" / "registrymodifications.xcu").write_text(PROFILE)
    work = folder / f"in.{source.ext}"
    if source.ext in OOXML:
        without_outside_links(source, work)
    else:
        shutil.copyfile(source.path, work)
    if source.ext in ("xlsx", "xlsm") and (options.get("landscape") or options.get("fit_width")):
        set_sheet_page(work, options)
    kind = "calc" if source.ext in ("xls", "xlsx", "xlsm", "ods", "csv") else "impress" if source.ext in ("ppt", "pptx", "pptm", "ppsx", "odp") else "writer"
    target = options.get("to") or f"pdf:{kind}_pdf_Export"
    command = [
        office, f"-env:UserInstallation=file://{quote(str(folder / 'profile'))}", "--headless", "--norestore",
        "--nolockcheck", "--nodefault", "--nofirststartwizard", "--convert-to", target, "--outdir", folder / "out",
    ]
    if source.ext == "csv":
        command.insert(-4, "--infilter=CSV:44,34,76,1")  # comma, UTF-8
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(folder), "LANG": "C.UTF-8", "TMPDIR": str(folder),
        "http_proxy": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9", "SAL_USE_VCLPLUGIN": "svp",
    }
    code, _, _ = run(command + [work], timeout=170, env=env, cwd=folder)
    made = folder / "out" / f"in.{target.split(':')[0]}"
    if not made.exists() or made.stat().st_size < 100:
        raise ToolError(
            f"{source.name} could not be converted. If it has a password, remove it first. "
            "If it opens in its own program, it may be too large for this server: try it in parts."
        )
    return made


def without_outside_links(source, target):
    """Copy an Office file without the parts that point outside it. Hyperlinks stay: nothing opens them here."""
    try:
        with zipfile.ZipFile(source.path) as package:
            entries = package.infolist()
            if len(entries) > 8000 or sum(e.file_size for e in entries) > MOST_UNPACKED:
                raise ToolError(f"{source.name} is too large once unpacked.")
            with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as out:
                for entry in entries:
                    data = package.read(entry)
                    if entry.filename.endswith(".rels"):
                        data = clean_rels(data)
                    out.writestr(entry.filename, data)
    except zipfile.BadZipFile:
        raise ToolError(
            f"{source.name} is not a file its program can open. If it has a password, remove the password first."
        )


def clean_rels(data):
    text = data.decode("utf-8", "replace")

    def keep(match):
        tag = match.group(0)
        outside = re.search(r"TargetMode\s*=\s*[\"']External[\"']", tag, re.I)
        link = re.search(r"Type\s*=\s*[\"'][^\"']*/hyperlink[\"']", tag, re.I)
        return tag if not outside or link else ""

    return re.sub(r"<Relationship\b[^>]*?/>|<Relationship\b[^>]*>.*?</Relationship>", keep, text, flags=re.S).encode()


def set_sheet_page(path, options):
    from openpyxl import load_workbook

    try:
        book = load_workbook(path, keep_vba=path.suffix == ".xlsm")
        for sheet in book.worksheets:
            if options.get("landscape"):
                sheet.page_setup.orientation = "landscape"
            if options.get("fit_width"):
                sheet.sheet_properties.pageSetUpPr.fitToPage = True
                sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight = 1, 0
        book.save(path)
    except Exception:
        pass  # the sheet's own page setup is used

