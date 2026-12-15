"""SafeHttpClient three-layer pin verification (Task 12)."""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from typing import Callable

import pytest

from app.services.safe_http import (
    SSRFBlockedError,
    RedirectLimitError,
    SafeHttpClient,
    SafeHttpError,
)


# --- Test doubles -----------------------------------------------------------


@dataclass
class _FakeSock:
    """Minimal socket double that speaks one HTTP/1.1 exchange."""

    response: bytes
    peer: tuple[str, int]
    sent: bytearray = field(default_factory=bytearray)
    _buf: io.BytesIO = field(init=False)
    closed: bool = False

    def __post_init__(self) -> None:
        self._buf = io.BytesIO(self.response)

    def sendall(self, data: bytes) -> None:
        self.sent.extend(data)

    def settimeout(self, value: float | None) -> None:
        self.timeout = value

    def recv(self, n: int) -> bytes:
        return self._buf.read(n)

    def makefile(self, mode: str = "rb", buffering: int | None = None, *, encoding=None, errors=None, newline=None):
        # http.client uses makefile("rwb") then reads response
        return io.BufferedReader(io.BytesIO(self.response))

    def close(self) -> None:
        self.closed = True

    def getpeername(self) -> tuple[str, int]:
        return self.peer

    def setsockopt(self, *args, **kwargs) -> None:
        return None


@dataclass
class _RecordingSSLSock(_FakeSock):
    server_hostname: str | None = None


class _RecordingSSLContext:
    """Stand-in for ssl.SSLContext that records SNI hostname."""

    def __init__(self) -> None:
        self.wrapped: list[tuple[_FakeSock, str | None]] = []

    def wrap_socket(self, sock: _FakeSock, *, server_hostname: str | None = None, **kwargs):
        self.wrapped.append((sock, server_hostname))
        return _RecordingSSLSock(
            response=sock.response,
            peer=sock.peer,
            sent=sock.sent,
            server_hostname=server_hostname,
        )


def _http_response(
    status: int = 200,
    body: bytes = b"ok",
    headers: dict[str, str] | None = None,
) -> bytes:
    hdrs = {"Content-Length": str(len(body)), "Content-Type": "text/plain"}
    if headers:
        hdrs.update(headers)
    reason = {200: "OK", 301: "Moved", 302: "Found", 307: "Temporary Redirect"}.get(
        status, "OK"
    )
    lines = [f"HTTP/1.1 {status} {reason}"]
    for k, v in hdrs.items():
        lines.append(f"{k}: {v}")
    lines.append("")
    lines.append("")
    return ("\r\n".join(lines)).encode("ascii") + body


def _make_create_connection(
    peer_ip: str,
    responses: list[bytes] | None = None,
    *,
    calls: list[tuple[str, int]] | None = None,
) -> Callable:
    queue = list(responses or [_http_response()])
    recorded = calls if calls is not None else []

    def create_connection(address, timeout=None, **kwargs):
        host, port = address[0], address[1]
        recorded.append((host, port))
        if not queue:
            raise OSError("no more fake responses")
        raw = queue.pop(0)
        return _FakeSock(response=raw, peer=(host, port))

    return create_connection


# --- DNS layer --------------------------------------------------------------


def test_rejects_when_any_resolved_ip_is_private():
    def resolver(hostname: str) -> list[str]:
        assert hostname == "evil.example"
        return ["8.8.8.8", "10.0.0.1"]

    client = SafeHttpClient(
        resolver=resolver,
        create_connection=_make_create_connection("8.8.8.8"),
    )
    with pytest.raises(SSRFBlockedError):
        client.request("GET", "https://evil.example/path")


def test_rejects_loopback_and_link_local():
    client = SafeHttpClient(
        resolver=lambda h: ["127.0.0.1"],
        create_connection=_make_create_connection("127.0.0.1"),
    )
    with pytest.raises(SSRFBlockedError):
        client.request("GET", "http://localhost/")

    client6 = SafeHttpClient(
        resolver=lambda h: ["fe80::1"],
        create_connection=_make_create_connection("fe80::1"),
    )
    with pytest.raises(SSRFBlockedError):
        client6.request("GET", "http://link.local.test/")


def test_rejects_cloud_metadata_address():
    client = SafeHttpClient(
        resolver=lambda h: ["169.254.169.254"],
        create_connection=_make_create_connection("169.254.169.254"),
    )
    with pytest.raises(SSRFBlockedError):
        client.request("GET", "http://metadata.google.internal/")


def test_rejects_ipv4_mapped_and_compatible_embeddings_of_blocked_v4():
    """IPv4-mapped / IPv4-compatible forms embedding loopback or private must fail."""
    from app.services.safe_http import is_blocked_ip

    assert is_blocked_ip("::ffff:127.0.0.1") is True
    assert is_blocked_ip("::ffff:10.0.0.1") is True
    assert is_blocked_ip("::127.0.0.1") is True
    assert is_blocked_ip("::10.0.0.1") is True
    # SIIT translation prefix embedding private IPv4
    assert is_blocked_ip("::ffff:0:10.0.0.1") is True
    assert is_blocked_ip("::ffff:0:a00:1") is True
    # Public embedded IPv4 remains allowed
    assert is_blocked_ip("::ffff:8.8.8.8") is False

    for addr in ("::127.0.0.1", "::10.0.0.1", "::ffff:0:10.0.0.1"):
        client = SafeHttpClient(
            resolver=lambda h, a=addr: [a],
            create_connection=_make_create_connection(addr),
        )
        with pytest.raises(SSRFBlockedError):
            client.request("GET", f"http://[{addr}]/")


def test_rejects_nat64_embeddings_of_blocked_v4():
    from app.services.safe_http import is_blocked_ip

    assert is_blocked_ip("64:ff9b::10.0.0.1") is True
    assert is_blocked_ip("64:ff9b::a00:1") is True
    assert is_blocked_ip("64:ff9b::127.0.0.1") is True
    # WKP itself is often is_reserved in Python; still must reject private embeds
    assert is_blocked_ip("64:ff9b::8.8.8.8") is True

    client = SafeHttpClient(
        resolver=lambda h: ["64:ff9b::a00:1"],
        create_connection=_make_create_connection("64:ff9b::a00:1"),
    )
    with pytest.raises(SSRFBlockedError):
        client.request("GET", "http://nat64.example/")


def test_rejects_multicast_ipv4_and_ipv6():
    from app.services.safe_http import is_blocked_ip

    assert is_blocked_ip("224.0.0.1") is True
    assert is_blocked_ip("239.255.255.250") is True
    assert is_blocked_ip("ff02::1") is True
    assert is_blocked_ip("ff05::2") is True

    client = SafeHttpClient(
        resolver=lambda h: ["224.0.0.1"],
        create_connection=_make_create_connection("224.0.0.1"),
    )
    with pytest.raises(SSRFBlockedError):
        client.request("GET", "http://mcast.example/")

    client6 = SafeHttpClient(
        resolver=lambda h: ["ff02::1"],
        create_connection=_make_create_connection("ff02::1"),
    )
    with pytest.raises(SSRFBlockedError):
        client6.request("GET", "http://mcast6.example/")


# --- Transport pin ----------------------------------------------------------


def test_public_ip_connects_to_pinned_ip_not_hostname():
    calls: list[tuple[str, int]] = []
    client = SafeHttpClient(
        resolver=lambda h: ["93.184.216.34"],
        create_connection=_make_create_connection("93.184.216.34", calls=calls),
        ssl_context_factory=lambda: _RecordingSSLContext(),
    )
    resp = client.request("GET", "https://example.com/hello")
    assert resp.status_code == 200
    assert resp.text == "ok"
    assert calls == [("93.184.216.34", 443)]


def test_dns_change_after_resolve_still_pins_original_ip():
    """Transport must not re-resolve; only the already-validated IP is used."""
    resolve_count = {"n": 0}
    ips = [["1.1.1.1"], ["10.0.0.99"]]  # second would be evil if re-resolved

    def resolver(hostname: str) -> list[str]:
        idx = min(resolve_count["n"], len(ips) - 1)
        resolve_count["n"] += 1
        return ips[idx]

    calls: list[tuple[str, int]] = []

    def create_connection(address, timeout=None, **kwargs):
        # Simulate DNS flapping: if someone re-resolves hostname they'd get private
        host, port = address[0], address[1]
        calls.append((host, port))
        # If transport incorrectly passes hostname, fail the security property
        if host == "flaky.example":
            raise AssertionError("transport must connect by pinned IP, not hostname")
        return _FakeSock(response=_http_response(), peer=(host, port))

    client = SafeHttpClient(resolver=resolver, create_connection=create_connection)
    resp = client.request("GET", "http://flaky.example/x")
    assert resp.status_code == 200
    assert calls == [("1.1.1.1", 80)]
    # Resolver used once for this hop (no second resolve for connect)
    assert resolve_count["n"] == 1


# --- TLS / Host layer -------------------------------------------------------


def test_tls_sni_and_host_use_original_hostname():
    ssl_ctx = _RecordingSSLContext()
    calls: list[tuple[str, int]] = []
    sock_holder: list[_FakeSock] = []

    def create_connection(address, timeout=None, **kwargs):
        host, port = address[0], address[1]
        calls.append((host, port))
        sock = _FakeSock(response=_http_response(body=b"secure"), peer=(host, port))
        sock_holder.append(sock)
        return sock

    client = SafeHttpClient(
        resolver=lambda h: ["8.8.4.4"],
        create_connection=create_connection,
        ssl_context_factory=lambda: ssl_ctx,
    )
    resp = client.request("GET", "https://www.example.com/page")
    assert resp.status_code == 200
    assert calls == [("8.8.4.4", 443)]
    assert len(ssl_ctx.wrapped) == 1
    assert ssl_ctx.wrapped[0][1] == "www.example.com"
    # Host header must be original hostname (not the IP)
    sent = bytes(sock_holder[0].sent)
    assert b"Host: www.example.com\r\n" in sent
    assert b"Host: 8.8.4.4" not in sent


# --- Redirects --------------------------------------------------------------


def test_redirect_to_private_host_rejected():
    public_resp = _http_response(
        302, body=b"", headers={"Location": "http://internal.local/secret"}
    )
    calls: list[tuple[str, int]] = []

    def resolver(hostname: str) -> list[str]:
        if hostname == "public.example":
            return ["9.9.9.9"]
        if hostname == "internal.local":
            return ["192.168.1.10"]
        raise AssertionError(hostname)

    client = SafeHttpClient(
        resolver=resolver,
        create_connection=_make_create_connection(
            "9.9.9.9", responses=[public_resp], calls=calls
        ),
    )
    with pytest.raises(SSRFBlockedError):
        client.request("GET", "http://public.example/start")
    assert calls == [("9.9.9.9", 80)]


def test_redirect_limit_enforced():
    bounce = _http_response(
        302, body=b"", headers={"Location": "http://a.example/next"}
    )

    def resolver(hostname: str) -> list[str]:
        return ["1.0.0.1"]

    responses = [bounce] * 6
    client = SafeHttpClient(
        resolver=resolver,
        create_connection=_make_create_connection("1.0.0.1", responses=responses),
        max_redirects=5,
    )
    with pytest.raises(RedirectLimitError):
        client.request("GET", "http://a.example/start")


# --- Proxy env --------------------------------------------------------------


def test_proxy_env_ignored_by_default(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:8888")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:8888")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:8888")
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:8888")

    calls: list[tuple[str, int]] = []
    client = SafeHttpClient(
        resolver=lambda h: ["8.8.8.8"],
        create_connection=_make_create_connection("8.8.8.8", calls=calls),
    )
    resp = client.request("GET", "http://target.example/")
    assert resp.status_code == 200
    # Must dial pinned origin IP — never the proxy
    assert calls == [("8.8.8.8", 80)]
    assert all(c[0] != "127.0.0.1" for c in calls)


# --- IPv6 & non-standard port ----------------------------------------------


def test_ipv6_path_pins_and_validates():
    calls: list[tuple[str, int]] = []
    client = SafeHttpClient(
        resolver=lambda h: ["2606:4700:4700::1111"],
        create_connection=_make_create_connection("2606:4700:4700::1111", calls=calls),
    )
    resp = client.request("GET", "http://ipv6.example/")
    assert resp.status_code == 200
    assert calls == [("2606:4700:4700::1111", 80)]


def test_ipv6_ula_rejected():
    client = SafeHttpClient(
        resolver=lambda h: ["fd12:3456:789a::1"],
        create_connection=_make_create_connection("fd12:3456:789a::1"),
    )
    with pytest.raises(SSRFBlockedError):
        client.request("GET", "http://ula.example/")


def test_nonstandard_port_uses_url_port_with_ip_pin():
    calls: list[tuple[str, int]] = []
    ssl_ctx = _RecordingSSLContext()
    client = SafeHttpClient(
        resolver=lambda h: ["1.1.1.1"],
        create_connection=_make_create_connection(
            "1.1.1.1", calls=calls
        ),
        ssl_context_factory=lambda: ssl_ctx,
    )
    resp = client.request("GET", "https://oddport.example:8443/x")
    assert resp.status_code == 200
    assert calls == [("1.1.1.1", 8443)]
    assert ssl_ctx.wrapped[0][1] == "oddport.example"


def test_literal_private_ip_url_rejected():
    client = SafeHttpClient(
        create_connection=_make_create_connection("10.1.2.3"),
    )
    with pytest.raises(SSRFBlockedError):
        client.request("GET", "http://10.1.2.3/")


def test_allowlist_permits_otherwise_blocked_ip_for_tests_only():
    calls: list[tuple[str, int]] = []
    client = SafeHttpClient(
        resolver=lambda h: ["10.0.0.5"],
        create_connection=_make_create_connection("10.0.0.5", calls=calls),
        allowlist={"10.0.0.5"},
    )
    resp = client.request("GET", "http://lab.internal/")
    assert resp.status_code == 200
    assert calls == [("10.0.0.5", 80)]


def test_allowlist_supports_cidr_ranges():
    """CIDR entries (e.g. fake-ip 198.18.0.0/16 behind local proxies) permit dials."""
    calls: list[tuple[str, int]] = []
    client = SafeHttpClient(
        resolver=lambda h: ["198.18.0.20"],
        create_connection=_make_create_connection("198.18.0.20", calls=calls),
        allowlist={"198.18.0.0/16"},
    )
    resp = client.request("GET", "http://becare.com/")
    assert resp.status_code == 200
    assert calls == [("198.18.0.20", 80)]


def test_cidr_allowlist_still_blocks_outside_range():
    from app.services.safe_http import is_blocked_ip

    allowlist = frozenset({"198.18.0.0/16"})
    assert is_blocked_ip("198.19.0.1", allowlist=allowlist) is True
    assert is_blocked_ip("10.0.0.5", allowlist=allowlist) is True
    assert is_blocked_ip("198.18.255.254", allowlist=allowlist) is False


def test_unsupported_scheme_rejected():
    client = SafeHttpClient(resolver=lambda h: ["203.0.113.1"])
    with pytest.raises(SafeHttpError):
        client.request("GET", "ftp://example.com/file")
