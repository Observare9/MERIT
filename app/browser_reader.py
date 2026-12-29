"""Bounded public HTTPS text reader. No browser profile, scripts or subresources.

All returned text and labels are untrusted. Render them as text. Never treat
suggestions on a page as authorization to navigate or run a tool.
"""
from contextlib import closing, suppress
from html.parser import HTMLParser
import http.client
import ipaddress
import math
import re
import socket
import ssl
import threading
import time
from urllib.parse import quote, urljoin, urlsplit


MAX_BYTES = 1_048_576
MAX_TEXT = 24_000
MAX_LINKS = 50
MAX_HOPS = 3
MAX_SECONDS = 15
_slots = threading.BoundedSemaphore(4)
_DOMAIN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
_SPECIAL = {"arpa", "corp", "home", "internal", "intranet", "lan", "local", "localdomain",
            "localhost", "onion", "test", "invalid", "example", "alt", "private"}
_BAD_CHAR = re.compile(r"[\s\x00-\x1f\x7f-\x9f\\\u202a-\u202e\u2066-\u2069]")
_PUBLIC_ERROR = "Enter a public HTTPS address with a domain name."


def _address(value, base=None):
    if (not isinstance(value, str) or not value or len(value) > 4096
            or _BAD_CHAR.search(value)):
        raise ValueError(_PUBLIC_ERROR)
    try:
        parts = urlsplit(urljoin(base, value) if base else value)
        host = parts.hostname or ""
        if (parts.scheme != "https" or not parts.netloc.isascii()
                or parts.netloc.lower() not in (host, host + ":443")
                or len(host) > 253 or not _DOMAIN.fullmatch(host)
                or host.rsplit(".", 1)[-1] in _SPECIAL or parts.path.startswith("//")):
            raise ValueError
        address = parts._replace(netloc=host, path=parts.path or "/").geturl()
        address = quote(address, safe=":/?#[]@!$&'()*+,;=%-._~")
        if len(address) > 4096:
            raise ValueError
        return address
    except ValueError:
        raise ValueError(_PUBLIC_ERROR) from None


def _public_addresses(host):
    # Absolute DNS name avoids local search suffix expansion. Reject mixed
    # answers as a unit. Build fresh numerical endpoints rather than re-resolve.
    rows = socket.getaddrinfo(host + ".", 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
    endpoints = []
    for family, _, _, _, sockaddr in rows:
        address = ipaddress.ip_address(sockaddr[0])
        if (family not in (socket.AF_INET, socket.AF_INET6)
                or address.version != (4 if family == socket.AF_INET else 6)
                or not address.is_global or address.is_reserved or address.is_multicast
                or address.is_loopback or address.is_link_local or address.is_unspecified
                or (address.version == 6 and (address.ipv4_mapped or address.sixtofour
                        or address.teredo or address.scope_id or sockaddr[3]))
                or address in ipaddress.ip_network("192.0.0.0/24")
                or address in ipaddress.ip_network("192.88.99.0/24")):
            raise ValueError(_PUBLIC_ERROR)
        endpoint = family, (str(address), 443)
        if endpoint not in endpoints:
            endpoints.append(endpoint)
    if not endpoints:
        raise ValueError(_PUBLIC_ERROR)
    return endpoints


def _remaining(deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError
    return left


class ReadControl:
    """A single operation owns its socket, including across manual redirects."""

    def __init__(self, until=None):
        self.deadline = min(time.monotonic() + MAX_SECONDS, until if until is not None else math.inf)
        self.lock = threading.Lock()
        self.stopped = False
        self.sock = None

    def checkpoint(self, sock=None):
        with self.lock:
            if self.stopped:
                raise ValueError("Navigation cancelled.")
            _remaining(self.deadline)
            if sock is not None:
                self.sock = sock

    def cancel(self):
        with self.lock:
            self.stopped = True
            sock, self.sock = self.sock, None
        if sock is not None:
            _interrupt(sock)


class _PinnedHTTPS(http.client.HTTPSConnection):
    """Use the checked address for TCP and the original hostname for TLS."""

    def __init__(self, host, control):
        self.control = control
        self.deadline = control.deadline
        super().__init__(host, 443, timeout=5, context=ssl.create_default_context())

    def connect(self):
        self.control.checkpoint()
        for family, endpoint in _public_addresses(self.host)[:4]:
            self.control.checkpoint()
            try:
                with socket.socket(family, socket.SOCK_STREAM) as raw:
                    raw.settimeout(min(4, _remaining(self.deadline)))
                    self.control.checkpoint(raw)
                    raw.connect(endpoint)
                    self.control.checkpoint()
                    raw.settimeout(min(5, _remaining(self.deadline)))
                    self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
                    self.control.checkpoint(self.sock)
                    return
            except ssl.SSLError:
                raise
            except OSError:
                continue
        raise OSError("No reachable endpoint")


_VOID = set("area base br col embed frame hr img input link meta param source track wbr".split())
_IGNORE = set("script style template noscript iframe frame object svg math canvas video audio "
              "form select option textarea button dialog datalist".split())
_BLOCK = set("p h1 h2 h3 h4 h5 h6 article section main div header footer li ol ul pre "
             "tr table hr br blockquote details summary".split())
_HIDDEN = re.compile(r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*(?:hidden|collapse))\b", re.I)
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")


def _line(value):
    return " ".join(_CONTROL.sub("", value).split())


class _Visible(HTMLParser):
    """Conservative static extraction. Does not evaluate CSS or JavaScript."""

    def __init__(self, url):
        super().__init__(convert_charrefs=True)
        self.url = url
        self.skip, self.depth = None, 0
        self.in_title = self.in_head = False
        self.href = None
        self.title = self.label = ""
        self.body, self.links, self.seen = [], [], set()

    def handle_starttag(self, tag, attrs):
        if self.skip:
            if tag == self.skip:
                self.depth += 1
            return
        if tag in _VOID:
            if tag in _BLOCK:
                self.body.append("\n")
            return
        fields = {k: v or "" for k,v in attrs}
        if (tag in _IGNORE or "hidden" in fields or "inert" in fields
                or fields.get("aria-hidden", "").strip().lower() == "true"
                or _HIDDEN.search(fields.get("style", ""))):
            self.skip, self.depth = tag, 1
            return
        if tag == "head":
            self.in_head = True
        if tag == "body":
            self.in_head = False
        if tag == "title":
            self.in_title = True
        if self.in_head or self.in_title:
            return
        if tag in _BLOCK:
            self.body.append("\n")
        if tag in ("td", "th"):
            self.body.append(" ")
        if tag == "a":
            self.href, self.label = None, ""
            href = fields.get("href", "").strip()
            if href and not href.startswith("#") and len(self.links) < MAX_LINKS:
                with suppress(ValueError):
                    self.href = _address(href, self.url)

    def handle_endtag(self, tag):
        if self.skip:
            if tag == self.skip:
                self.depth -= 1
                if self.depth == 0:
                    self.skip = None
            return
        if tag == "head":
            self.in_head = False
        if tag == "title":
            self.in_title = False
        if tag in _BLOCK:
            self.body.append("\n")
        if tag == "a" and self.href:
            label = _line(self.label)[:180]
            if label and self.href != self.url and self.href not in self.seen:
                self.seen.add(self.href)
                self.links.append({"url": self.href, "title": label})
            self.href = None

    def handle_data(self, data):
        if self.skip:
            return
        if self.in_title:
            self.title += data[:256-len(self.title)]
        elif not self.in_head:
            self.body.append(data)
            if self.href:
                self.label += data[:256-len(self.label)]


def _page(url, content_type, body):
    if "\x00" in body:
        raise ValueError("This page is not readable text.")
    title, links = "", []
    if content_type == "text/html":
        parser = _Visible(url)
        parser.feed(body)
        parser.close()
        title, links = _line(parser.title), parser.links
        body = "\n".join(filter(None, map(_line, "".join(parser.body).splitlines())))
    else:
        body = _CONTROL.sub("", body).strip()
    if not body:
        raise ValueError("No readable text found. This site may require JavaScript.")
    return dict(url=url, title=title or urlsplit(url).hostname, text=body[:MAX_TEXT],
                links=links, truncated=len(body) > MAX_TEXT)


def _read(response, url):
    headers = response.headers
    kind = headers.get_content_type()
    if (len(headers.get_all("Content-Type", [])) != 1 or kind not in ("text/html", "text/plain")
            or headers.get("Content-Type", "").partition(";")[0].strip().lower() != kind
            or any(len(headers.get_all(field, [])) > 1 for field in
                   ("Content-Encoding", "Transfer-Encoding", "Content-Disposition"))
            or headers.get("Content-Encoding", "identity").lower() != "identity"
            or headers.get("Transfer-Encoding", "chunked").lower() != "chunked"
            or headers.get_content_disposition() == "attachment"):
        raise ValueError("Only uncompressed HTML and plain text pages are supported.")
    length = headers.get("Content-Length")
    if length is not None and ("Transfer-Encoding" in headers or len(headers.get_all("Content-Length")) != 1
            or not re.fullmatch(r"[0-9]{1,10}", length) or int(length) > MAX_BYTES):
        raise ValueError("Unsupported page size. Try a smaller page.")
    data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES or (length is not None and len(data) != int(length)):
        raise ValueError("This page is too large or incomplete.")
    charset = headers.get_content_charset("utf-8")
    if charset not in {"utf-8", "utf8", "us-ascii", "windows-1252", "iso-8859-1", "utf-16"}:
        raise ValueError("Unsupported text encoding.")
    return _page(url, kind, data.decode(charset, errors="replace"))


def _interrupt(sock):
    # Also enforce the deadline on peers sending one byte at a time.
    with suppress(OSError):
        sock.shutdown(socket.SHUT_RDWR)


def _request(url, control, can_redirect):
    deadline = control.deadline
    parts = urlsplit(url)
    path = parts.path + ("?" + parts.query if parts.query else "")
    with closing(_PinnedHTTPS(parts.hostname, control)) as conn:
        conn.connect()
        control.checkpoint()
        conn.request("GET", path, headers={"Accept": "text/html, text/plain",
                     "Accept-Encoding": "identity", "User-Agent": "MERIT-reader/1.0", "Connection": "close"})
        timer = threading.Timer(_remaining(deadline), _interrupt, args=(conn.sock,))
        timer.daemon = True
        timer.start()
        try:
            with conn.getresponse() as response:
                if response.status in (301,302,303,307,308):
                    if not can_redirect or len(response.headers.get_all("Location", [])) != 1:
                        raise ValueError("Redirect blocked. Open the final address yourself.")
                    return _address(response.headers["Location"], url)
                if response.status != 200:
                    raise ValueError(f"Page unavailable (HTTP {response.status}).")
                return _read(response, url)
        finally:
            timer.cancel()


def fetch(url, *, automated=False, control=None):
    """Fetch one public page, rechecking every user-initiated redirect."""
    url = _address(url)
    if automated and ("?" in url or "#" in url):
        raise ValueError("Approve this address manually.")
    if not _slots.acquire(blocking=False):
        raise ValueError("Too many pages are loading. Try again shortly.")
    try:
        control = control or ReadControl()
        for hop in range(MAX_HOPS + 1):
            result = _request(url, control, not automated and hop < MAX_HOPS)
            control.checkpoint()
            if isinstance(result, dict):
                return result
            url = result
        raise ValueError("Too many redirects.")
    except (OSError, http.client.HTTPException, UnicodeError, RecursionError, AssertionError):
        raise ValueError("Could not read this page securely. Check the address or try again.") from None
    finally:
        _slots.release()
