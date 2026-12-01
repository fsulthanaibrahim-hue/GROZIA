"""Why a product image URL does not show: a safe, read-only check of a web address (Owner / Store Manager only).

The browser shows product images itself; this check runs only when that fails, to tell the person WHY (a web page
instead of an image, the site blocks embedding, not found, unreachable). It never stores or returns the content.

SSRF protection (the server fetches an address a user typed):
  * http/https only, ports 80/443 only, no login details in the URL (same rules as saving it);
  * every address the host name resolves to must be a public internet address - private, loopback, link-local,
    multicast, reserved and other special ranges are refused (so 127.0.0.1, 10.x, 192.168.x, 169.254.169.254 cloud
    metadata, ::1, fc00::/7 ... are never contacted);
  * the connection goes to the exact IP that was checked (no second DNS lookup that could point elsewhere);
  * redirects are followed by hand, at most 3, each new address checked the same way;
  * short timeouts and only the first 16 KB are read.
"""

import http.client
import ipaddress
import socket
import ssl
from urllib.parse import urljoin, urlsplit

TIMEOUT = 5


MAX_REDIRECTS = 3


READ_BYTES = 16 * 1024


UA = "GROZIA-image-check/1.0"


class Blocked(Exception):
    """The address may not be contacted (not public, wrong port...)."""


def public_ip(host: str, port: int) -> str:
    """Resolve host; every address must be public. Returns one of them to connect to."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise LookupError("not found")
    addrs = []
    for *_, sockaddr in infos:
        ip = ipaddress.ip_address(sockaddr[0].split("%")[0])
        if getattr(ip, "ipv4_mapped", None):
            ip = ip.ipv4_mapped
        if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_private or ip.is_link_local:
            raise Blocked(str(ip))
        addrs.append(str(ip))
    if not addrs:
        raise LookupError("not found")
    return addrs[0]


class PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, host, ip, port, **kw):
        super().__init__(host, port, **kw)
        self._ip = ip

    def connect(self):
        self.sock = socket.create_connection((self._ip, self.port), self.timeout)


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host, ip, port, **kw):
        super().__init__(host, port, context=ssl.create_default_context(), **kw)
        self._ip = ip

    def connect(self):
        raw = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(raw, server_hostname=self.host)  # certificate checked for the real name


def fetch_head(url: str) -> tuple[int, str, str]:
    """GET the start of url (following safe redirects). Returns (status, content type, final url)."""
    for _ in range(MAX_REDIRECTS + 1):
        parts = urlsplit(url)
        scheme = parts.scheme.lower()
        if scheme not in ("http", "https") or parts.username or parts.password:
            raise Blocked("scheme")
        port = parts.port or (443 if scheme == "https" else 80)
        if port not in (80, 443):
            raise Blocked("port")
        host = parts.hostname
        ip = public_ip(host, port)
        conn = (PinnedHTTPSConnection if scheme == "https" else PinnedHTTPConnection)(host, ip, port, timeout=TIMEOUT)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        try:
            conn.request("GET", path, headers={"User-Agent": UA, "Accept": "image/*,*/*;q=0.5", "Range": f"bytes=0-{READ_BYTES - 1}"})
            resp = conn.getresponse()
            status, ctype = resp.status, (resp.getheader("Content-Type") or "").split(";")[0].strip().lower()
            location = resp.getheader("Location")
            resp.read(READ_BYTES)
        finally:
            conn.close()
        if status in (301, 302, 303, 307, 308) and location:
            url = urljoin(url, location)
            continue
        return status, ctype, url
    raise Blocked("too many redirects")


MESSAGES = {
    "image": "The address is an image, but the browser could not show it. The website may block showing its images on other "
             "sites, or the format is not supported. Try a different image address.",
    "web_page": "This address opens a web page, not an image. Open the image itself (right-click it, then \"Open image in new "
                "tab\") and copy that address.",
    "blocked_by_site": "This website does not allow its images to be used from other sites. Use another image address.",
    "not_found": "No image was found at this address. Check that the full address was copied.",
    "unreachable": "The website could not be reached. Check the address, or try again later.",
    "not_allowed": "This address cannot be used for product images (it is not a public internet address).",
}


def diagnose(url: str) -> dict:
    try:
        status, ctype, final = fetch_head(url)
    except Blocked:
        return {"result": "not_allowed", "message": MESSAGES["not_allowed"]}
    except (LookupError, OSError, http.client.HTTPException, ssl.SSLError, ValueError):
        return {"result": "unreachable", "message": MESSAGES["unreachable"]}
    if status in (401, 403, 451):
        result = "blocked_by_site"
    elif status in (404, 410):
        result = "not_found"
    elif status >= 400:
        result = "unreachable"
    elif ctype.startswith("image/"):
        result = "image"
    else:
        result = "web_page"
    return {"result": result, "message": MESSAGES[result], "http_status": status, "content_type": ctype or None,
            "redirected": final != url}
