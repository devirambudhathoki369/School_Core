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

    def __init__(self, deadline=60):
        self.requests, self.total, self.until = 0, 0, time.monotonic() + deadline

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
        document = HTML(
            string=decode(data, charset), base_url=base, url_fetcher=Fetcher(web),
            media_type="print" if options.get("look") == "print" else "screen",
        )
        target = out_path(ctx, stem, "pdf")
        document.write_pdf(str(target), stylesheets=[sheet], presentational_hints=True)
    if not sources:
        ctx.note("A page that draws itself with JavaScript may come out incomplete: scripts are not run.")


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
            final, status, answer, data = web.get(url)
            if status >= 400:
                raise ValueError(f"{status}")
            kind = {"Content-Type": answer.get("Content-Type", "application/octet-stream")}
            return URLFetcherResponse(final, data, kind)

    return Checked()
