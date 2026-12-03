import socket
import pytest

from app.core.ssrf import validate_webhook_url


@pytest.mark.parametrize(
    "bad_url",
    [
        "ftp://example.com/webhook",
        "file:///etc/passwd",
        "http://127.0.0.1:8000/hook",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/internal",
        "http://192.168.1.1/admin",
    ],
)
def test_blocks_private_and_invalid_urls(bad_url):
    with pytest.raises(ValueError):
        validate_webhook_url(bad_url, allow_private_ips=False)


def test_allows_private_ip_when_explicitly_enabled():
    validate_webhook_url("http://127.0.0.1:9000/webhook", allow_private_ips=True)


def test_allows_public_ip(monkeypatch):
    def fake_getaddrinfo(host, port, proto=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    validate_webhook_url("https://example.com/webhook", allow_private_ips=False)
