"""SafeHttpClient: SSRF-hardened outbound client with three-layer IP pin.

Layers:
1. DNS — resolve all A/AAAA; reject if any address is non-global (unless allowlisted).
2. Transport — connect only to an already-validated IP (never re-resolve for dial).
3. TLS/HTTP — SNI + Host (+ cert verify identity) use the original hostname.
"""

from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

CreateConnection = Callable[..., socket.socket]
Resolver = Callable[[str], Sequence[str]]
SSLContextFactory = Callable[[], ssl.SSLContext]


class SafeHttpError(Exception):
    """Base error for SafeHttpClient."""


class SSRFBlockedError(SafeHttpError):
    """Request blocked by SSRF policy (DNS or literal IP)."""


class RedirectLimitError(SafeHttpError):
    """Too many redirects while re-validating each hop."""


_DEFAULT_MAX_REDIRECTS = 5
_DEFAULT_TIMEOUT = 10.0
_REDIRECT_STATUS = frozenset({301, 302, 303, 307, 308})


def default_resolve(hostname: str) -> list[str]:
    """Resolve hostname to unique IP strings (A/AAAA), preserving order."""
    try:
        infos = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise SafeHttpError(f"DNS resolution failed for {hostname!r}") from exc
    ips: list[str] = []
    seen: set[str] = set()
    for info in infos:
        addr = info[4][0]
        # Strip IPv6 zone index if present (e.g. fe80::1%eth0)
        if "%" in addr:
            addr = addr.split("%", 1)[0]
        if addr not in seen:
            seen.add(addr)
            ips.append(addr)
    return ips


def is_blocked_ip(ip_str: str, *, allowlist: frozenset[str] | None = None) -> bool:
    if allowlist and ip_str in allowlist:
        return False
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError as exc:
        raise SafeHttpError(f"invalid IP address: {ip_str!r}") from exc
    # is_global covers private, loopback, link-local, unspecified, multicast, reserved, ULA
    return not ip.is_global


def validate_resolved_ips(
    ips: Sequence[str],
    *,
    allowlist: frozenset[str] | None = None,
) -> list[str]:
    if not ips:
        raise SSRFBlockedError("DNS returned no addresses")
    validated: list[str] = []
    for ip in ips:
        if is_blocked_ip(ip, allowlist=allowlist):
            raise SSRFBlockedError(f"blocked address in DNS results: {ip}")
        validated.append(ip)
    return validated


@dataclass(frozen=True)
class _Target:
    scheme: str
    hostname: str
    port: int
    path: str
    url: str


def _parse_target(url: str) -> _Target:
    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise SafeHttpError(f"unsupported URL scheme: {scheme!r}")
    hostname = parsed.hostname
    if not hostname:
        raise SafeHttpError("URL missing hostname")
    port = parsed.port or (443 if scheme == "https" else 80)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    return _Target(scheme=scheme, hostname=hostname, port=port, path=path, url=url)


class SafeHttpClient:
    """Outbound HTTP(S) client that pins dial to validated IPs.

    Proxies from environment are ignored (trust_env=False equivalent).
    Redirects re-run the full DNS → pin → TLS/Host pipeline per hop.
    """

    def __init__(
        self,
        *,
        resolver: Resolver | None = None,
        create_connection: CreateConnection | None = None,
        ssl_context_factory: SSLContextFactory | None = None,
        max_redirects: int = _DEFAULT_MAX_REDIRECTS,
        timeout: float = _DEFAULT_TIMEOUT,
        allowlist: set[str] | frozenset[str] | None = None,
    ) -> None:
        self._resolver = resolver or default_resolve
        self._create_connection = create_connection or socket.create_connection
        self._ssl_context_factory = ssl_context_factory or ssl.create_default_context
        self._max_redirects = max_redirects
        self._timeout = timeout
        self._allowlist = frozenset(allowlist) if allowlist else None

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        content: bytes | None = None,
    ) -> httpx.Response:
        current = url
        redirects = 0
        req_headers = dict(headers or {})
        body = content

        while True:
            response = self._request_once(method, current, headers=req_headers, content=body)
            if response.status_code not in _REDIRECT_STATUS:
                return response
            location = response.headers.get("location")
            if not location:
                return response
            if redirects >= self._max_redirects:
                raise RedirectLimitError(
                    f"exceeded max_redirects={self._max_redirects} resolving {url!r}"
                )
            redirects += 1
            current = urljoin(current, location)
            # RFC: 303 switches to GET; 301/302 historically treated as GET for safety
            if response.status_code in (301, 302, 303) and method.upper() not in (
                "GET",
                "HEAD",
            ):
                method = "GET"
                body = None
            # Subsequent hops use empty extra headers beyond Host (set per hop)
            req_headers = {k: v for k, v in req_headers.items() if k.lower() != "host"}

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("GET", url, **kwargs)

    def _resolve_and_validate(self, hostname: str) -> list[str]:
        try:
            ipaddress.ip_address(hostname)
            ips = [hostname]
        except ValueError:
            ips = list(self._resolver(hostname))
        return validate_resolved_ips(ips, allowlist=self._allowlist)

    def _request_once(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        content: bytes | None,
    ) -> httpx.Response:
        target = _parse_target(url)
        validated = self._resolve_and_validate(target.hostname)
        # Pin first validated address; never dial by hostname (DNS change safe)
        pinned_ip = validated[0]

        sock = self._create_connection((pinned_ip, target.port), timeout=self._timeout)
        try:
            if target.scheme == "https":
                ctx = self._ssl_context_factory()
                sock = ctx.wrap_socket(sock, server_hostname=target.hostname)

            # HTTPConnection host = original hostname → correct default Host header
            conn = http.client.HTTPConnection(target.hostname, target.port, timeout=self._timeout)
            conn.sock = sock

            req_headers = {k: v for k, v in headers.items() if k.lower() != "host"}
            # Explicit Host: original hostname (never the pinned IP)
            default_port = 443 if target.scheme == "https" else 80
            if target.port == default_port:
                req_headers.setdefault("Host", target.hostname)
            else:
                req_headers.setdefault("Host", f"{target.hostname}:{target.port}")

            conn.request(method.upper(), target.path, body=content, headers=req_headers)
            raw = conn.getresponse()
            body = raw.read()
            status = raw.status
            reason = raw.reason
            resp_headers = httpx.Headers({k: v for k, v in raw.getheaders()})
        finally:
            try:
                sock.close()
            except OSError:
                pass

        request = httpx.Request(method.upper(), url, headers=headers, content=content)
        return httpx.Response(
            status_code=status,
            headers=resp_headers,
            content=body,
            request=request,
            extensions={"reason": reason, "pinned_ip": pinned_ip},
        )
