"""
A web page, or an HTML file, as a PDF.

The server fetches an address somebody typed, so it must never be talked into
fetching something only it can reach: the database's port, the cloud provider's
metadata address, a file on its disk. Every address is resolved here, refused
unless it is a public one, and connected to by that same IP, so a name that
answers differently the second time changes nothing. Redirects are followed by
hand through the same check.
"""

import http.client
import ipaddress
import re
import socket
import ssl
import time
import zlib
from urllib.parse import urljoin, urlsplit

from .common import out_path
from .errors import ToolError

MOST_BYTES = 12 * 1024 * 1024
MOST_TOTAL = 40 * 1024 * 1024
MOST_REQUESTS = 120
AGENT = "Mozilla/5.0 (compatible; HTML-to-PDF)"


class Refused(ValueError):
    pass


def public_address(host):
    """An IPv4 address of `host` the public internet reaches, or Refused."""
    try:
        answers = socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise Refused(f"{host} could not be found.")
    addresses = [a[4][0] for a in answers]
    if not addresses:
        raise Refused(f"{host} could not be found.")
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if not ip.is_global or ip.is_multicast or ip.is_reserved:
            raise Refused(f"{host} is not a public web address.")
    return addresses[0]


class Pinned(http.client.HTTPConnection):
    """Connects to the address that was checked, not to a name looked up again."""

    def __init__(self, host, address, port, timeout, secure):
        super().__init__(host, port, timeout=timeout)
        self._address, self._secure = address, secure

    def connect(self):
        self.sock = socket.create_connection((self._address, self.port), self.timeout)
        if self._secure:
            self.sock = ssl.create_default_context().wrap_socket(self.sock, server_hostname=self.host)


class Web:
    """Fetches for one conversion, within its limits."""

    def __init__(self, deadline=45):
        self.requests, self.total, self.until = 0, 0, time.monotonic() + deadline
        self.refused, self.kept = 0, {}

    def get(self, url, accept="*/*"):
        for _ in range(6):
            self.requests += 1
            if self.requests > MOST_REQUESTS or self.total > MOST_TOTAL or time.monotonic() > self.until:
                raise Refused("The page asks for too much.")
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
                raise Refused("Only http:// and https:// addresses can be opened.")
            port = parts.port or (443 if parts.scheme == "https" else 80)
            if port not in (80, 443):
                raise Refused("Only the usual web ports can be opened.")
            try:
                host = parts.hostname.encode("idna").decode()
            except UnicodeError:
                raise Refused("That is not a web address.")
            connection = Pinned(host, public_address(host), port, 12, parts.scheme == "https")
            path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            path = re.sub(r"[^\x21-\x7e]", lambda m: "".join(f"%{b:02X}" for b in m.group().encode()), path)
            try:
                connection.request("GET", path, headers={
                    "User-Agent": AGENT, "Accept": accept, "Accept-Encoding": "gzip", "Host": host, "Connection": "close",
                })
                answer = connection.getresponse()
                if answer.status in (301, 302, 303, 307, 308) and answer.getheader("Location"):
                    url = urljoin(url, answer.getheader("Location"))
                    continue
                data = answer.read(MOST_BYTES + 1)
                if len(data) > MOST_BYTES:
                    raise Refused("Something on the page is too large.")
                if answer.getheader("Content-Encoding") == "gzip":
                    unzip = zlib.decompressobj(31)
                    data = unzip.decompress(data, MOST_BYTES)
                    if unzip.unconsumed_tail:
                        raise Refused("Something on the page is too large.")
                self.total += len(data)
                return url, answer.status, answer.headers, data
            except (OSError, http.client.HTTPException, zlib.error) as error:
                raise Refused(f"{host} did not answer ({type(error).__name__}).")
            finally:
                connection.close()
        raise Refused("The address keeps sending the page elsewhere.")


def to_pdf(ctx, sources, options):
    from weasyprint import CSS, HTML

    web = Web()
    paper = {"a4": "A4", "letter": "Letter", "legal": "Legal", "a5": "A5"}[options["paper"]]
    side = " landscape" if options.get("orientation") == "landscape" else ""
    sheet = CSS(string=f"@page {{ size: {paper}{side}; margin: {options.get('margin', 12)}mm }}")
    jobs = []
    if sources:
        for source in sources:
            jobs.append((source.stem, source.path.read_bytes(), None, None))
    else:
        address = (options.get("url") or "").strip()
        if not address:
            raise ToolError("Enter the address of a web page, or choose an HTML file.")
        if not re.match(r"^[a-z][a-z0-9+.-]*:", address, re.I) or re.match(r"^[\w.-]+:\d+(/|$)", address):
            address = "https://" + address
        ctx.progress(0, 1, "Opening the page")
        try:
            final, status, headers, data = web.get(address, "text/html,application/xhtml+xml")
        except Refused as error:
            raise ToolError(str(error))
        if status >= 400:
            raise ToolError(f"The page answered with an error ({status}).")
        kind = headers.get_content_type()
        if kind == "application/pdf":
            raise ToolError("That address is already a PDF. Download it and use the other tools on it.")
        if "html" not in kind and not kind.startswith("text/"):
            raise ToolError("That address is not a web page.")
        title = re.search(rb"<title[^>]*>(.*?)</title>", data[:200_000], re.I | re.S)
        name = title.group(1).decode("utf-8", "replace").strip() if title else ""
        import html

        jobs.append((html.unescape(name) or urlsplit(final).hostname, data, final, headers.get_content_charset()))
    for n, (stem, data, base, charset) in enumerate(jobs):
        ctx.progress(n, len(jobs), "Laying out the page")
        markup = decode(data, charset)
        target = out_path(ctx, stem, "pdf")
        look = "print" if options.get("look") == "print" else "screen"

        def draw(styles, look):
            document = HTML(string=markup, base_url=base, url_fetcher=Fetcher(web), media_type=look)
            document.write_pdf(str(target), stylesheets=styles, presentational_hints=True)

        draw([sheet], look)
        # Columns and grids made for a screen are often not cut into sheets at all:
        # what does not fit on the first few is lost without a word.
        wanted = words_in(markup)
        if wanted > 300 and words_on(target) < 0.6 * wanted:
            before = words_on(target), target.read_bytes()
            ctx.progress(n, len(jobs), "Laying out the page again")
            draw([sheet, CSS(string=SIMPLE)], look)
            if words_on(target) > before[0] * 1.15:
                ctx.note("This page’s own layout does not fit on paper, so it was laid out plainly to keep all of it.")
            else:
                target.write_bytes(before[1])
                ctx.note("Some of this page may be missing: its layout does not fit on paper. Try the other choice under Look.")
        if web.refused:
            ctx.note(f"{web.refused} picture{'s' if web.refused != 1 else ''} or other part{'s' if web.refused != 1 else ''} of the page could not be fetched in time and {'are' if web.refused != 1 else 'is'} left out.")
    if not sources:
        ctx.note("A page that draws itself with JavaScript may come out incomplete: scripts are not run.")


SIMPLE = """
html, body, body div, main, section, article, header, footer, aside, nav, form, figure, ul, ol, dl {
    display: block !important; position: static !important; float: none !important; columns: auto !important;
    width: auto !important; min-width: 0 !important; max-width: 100% !important; height: auto !important; min-height: 0 !important;
    max-height: none !important; overflow: visible !important; transform: none !important;
}
[hidden], template, script, style, noscript { display: none !important; }
img, svg, video, table { max-width: 100% !important; height: auto; }
"""


def words_in(markup):
    """About how many words a page says."""
    text = re.sub(r"(?is)<(script|style|noscript|template|svg|head)\b.*?</\1>", " ", markup)
    return len(re.findall(r"\w{2,}", re.sub(r"<[^>]+>", " ", text)))


def words_on(path):
    import pypdfium2

    document = pypdfium2.PdfDocument(str(path))
    try:
        return sum(len(re.findall(r"\w{2,}", page.get_textpage().get_text_range())) for page in document)
    finally:
        document.close()


def decode(data, charset=None):
    if not charset:
        found = re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", data[:4096], re.I)
        charset = found.group(1).decode("ascii", "ignore") if found else "utf-8"
    try:
        return data.decode(charset, "replace")
    except LookupError:
        return data.decode("utf-8", "replace")


def Fetcher(web):
    """WeasyPrint's fetcher, every request through `web`; files on this machine are never read."""
    from weasyprint.urls import URLFetcher, URLFetcherResponse

    class Checked(URLFetcher):
        def __init__(self):
            super().__init__(allowed_protocols={"http", "https", "data"}, allow_redirects=False)

        def fetch(self, url, headers=None):
            if url[:5].lower() == "data:":
                return super().fetch(url, headers)
            # laying the page out again asks for the same things again
            if url not in web.kept:
                try:
                    final, status, answer, data = web.get(url)
                except Refused as error:
                    if "asks for too much" in str(error):
                        web.refused += 1
                    web.kept[url] = None
                    raise
                web.kept[url] = None if status >= 400 else (final, data, answer.get("Content-Type", "application/octet-stream"))
            if web.kept[url] is None:
                raise ValueError("not there")
            final, data, kind = web.kept[url]
            return URLFetcherResponse(final, data, {"Content-Type": kind})

    return Checked()
