# PDF tools

A section of its own at `/pdf-tools`, opened from a button in the portal's
header (on a narrow phone, from the menu, where the school's name needs the room): every tool as a box, and each box opens that tool's page. It is a
facility (`pdf_tools`), off until the superadmin ticks it for a school
(School/Admin > Facilities). A school admin then has all of it; a member of
staff needs the PDF tools permission (2801).

## The tools

| Group | Tools |
|---|---|
| Organize pages | Merge, Split, Organize, Rotate, Crop, Page numbers |
| Improve a file | Compress, Repair, OCR, PDF to PDF/A |
| Make a PDF | from Word, PowerPoint, Excel, JPG, HTML or a web address, a phone's camera |
| Turn a PDF into | Word (DOCX or DOC), PowerPoint (PPTX or PPT), Excel, JPG, Markdown |
| Edit and sign | Edit, Sign (yourself, or ask others), Watermark, Forms (fill, or make fields) |
| Security | Protect, Unlock, Redact |
| Read and compare | Compare, AI Summarizer, Translate |
| Several at once | Workflows, saved by name for the school |

Each tool is described once, in `pdftools/engine/registry.py`: what it takes,
its options, the programs it needs, the function that does it. The screen draws
itself from that, the API checks requests against it, the runner calls it.

## What the server needs

`pip install -r requirements.txt`, and these programs. Debian or Ubuntu:

```bash
apt-get install -y --no-install-recommends \
  libreoffice-writer-nogui libreoffice-calc-nogui libreoffice-impress-nogui ghostscript poppler-utils \
  tesseract-ocr tesseract-ocr-eng tesseract-ocr-nep libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 \
  fonts-noto-core fonts-noto-mono fonts-liberation fonts-crosextra-carlito fonts-crosextra-caladea
```

A tool whose program is missing says so on its box and cannot be run; nothing
else is affected, and neither is the site when the Python libraries are missing.

| Missing | What stops |
|---|---|
| LibreOffice | Word, PowerPoint and Excel to PDF, and the older DOC and PPT |
| Ghostscript | PDF/A (Compress works, with less to work with) |
| Tesseract | OCR, reading scans, and Nepali that copies wrongly |
| Pango | everything that draws: page numbers, watermark, edit, sign, forms, HTML, compare, summary, translate |
| poppler | nothing; some Nepali is read with OCR instead |

| Setting | Default | |
|---|---|---|
| `PDF_TOOLS_DIR` | a folder under the system's temporary one | where files are while they are worked on. Never under `MEDIA_ROOT` |
| `PDF_TOOLS_WORKERS` | 1 | files worked on at once; the rest wait their turn |
| `PDF_TOOLS_MEMORY_MB` | 1500 | the most address space one may have. Right for a 2 GB server: a 20 MB Word file with 237 pictures needs 2500 and is refused politely. Raise it where there is memory (it really used 1.5 GB) |
| `PDF_TOOLS_SECONDS` | 240 | the longest one may take |
| `PDF_TOOLS_MAX_MB` | 24 | all the files of one job together. The proxy's body limit must be a little more |
| `ANTHROPIC_API_KEY` | none | turns on Translate, and makes the summary Claude's |

## How a file is handled

1. The upload is checked (kind, size, that a PDF is one) and put in a folder
   with a random name, readable by the server alone.
2. A process of its own (`pdftools/engine/runner.py`) runs the tool. It has no
   database and none of the server's secrets in its environment, and it is
   limited in time, memory and file size, so a file that crashes or hangs a
   parser takes down only that process. Passwords reach it on its standard
   input and are never written to disk.
3. The screen asks how it is going. Only the account that started a job can see
   it, its colleagues included.
4. The upload is removed when the job ends, the results after an hour (or at
   once, with the button). The server clears them as it is used and by a timer;
   `manage.py clean_pdf_jobs` does it from a schedule. Under Docker the `jobs`
   profile runs it twice an hour (`ENABLE_PDF_CLEANUP`, on).

One job's files may take 400 MB and one person's 800 MB, so nobody can leave the
others without room. Should the server run out of memory, the kernel is told to
end a PDF job before anything else.

Nothing about a job is kept in the database. Saved workflows and signing
requests are, and are in the school's export.

## What each tool is careful about

- **Redact** turns each page that has something removed into a picture with the
  area painted over, so the text is not in the file at all, and drops the
  document's properties, bookmarks, attachments, comments and fields. What is
  left is put back as invisible text so it can be searched; on a page with
  Nepali that text is read off the finished picture, so it cannot carry a piece
  of what was removed.
- **HTML to PDF** resolves every address itself, refuses any that is not a
  public one, connects to the IP it checked, and follows redirects through the
  same check. Files on the server are never read. Scripts on the page do not run.
- **Word, PowerPoint, Excel to PDF** run LibreOffice with macros off, links not
  updated, and no way out to the network; what points outside an Office file is
  removed first. The tests put a listening server beside it and fail on any call.
- **Nepali** that copies wrongly, and the old fonts (Preeti, Kantipur and the
  rest), are read off the page with OCR for Word, Excel, Markdown, summaries,
  translation and searching in Redact. The result says so.
- **PDF to Word** gives each line and gap the height it had, and turns running
  headers, footers and page numbers into Word's own. Checked on the user manuals:
  215 pages became 224 and 196 became 204 when laid out again, with no word lost.
- **Leaving out headers and footers** takes only a line that is the same on most
  pages, or a page's number that goes up by one. A line that differs any other way
  ("Roll No 12") is content and stays.
- **HTML to PDF** checks that the page's words reached the paper; a layout that
  does not break into sheets is laid out again plainly, and the result says so.
- **Protect** uses AES-256, with a different random owner password, so whoever
  opens the file cannot lift its restrictions with the same one.
- **AI Summarizer and Translate** are the only tools that send anything off the
  server, and say so before they do. Both use Claude (`claude-opus-5-5`), with the
  service's own fallback for a request the model declines. Without a key,
  Translate is off, and the summary is made here from the document's own sentences.

## Asking others to sign

The sender places boxes for each person; each gets a link of their own, shown
once and emailed when `EMAIL_HOST` is set and the request comes from an origin
in `CORS_ALLOWED_ORIGINS`. Only the link's hash is kept. A signer sees the
document as it was sent until everyone has signed. The last signature adds a
page that records who signed, when (Nepal time), from where, and the
SHA-256 of the document as it was sent.

The links are keys, so nginx's log and gunicorn's keep the path without them
(`docker/gunicorn.conf.py`). A server that runs gunicorn without that file logs
them in full: keep its access log private.

This is an electronic signature with a record, not a certificate-based digital
signature: the file is not sealed cryptographically. A signed copy's own
SHA-256 is kept with the request (`SignRequest.current_sha256`), so a copy can be
checked against it.

## Checks

`manage.py test pdftools` covers the API's boundaries (school, colleague, staff
permission, facility), refusals, what each kind of tool makes, what must be gone
after a redaction, the addresses HTML to PDF must refuse, what Office files must
not fetch, signing, scanning and workflows. Tests that need a program that is
not installed are skipped.
