import ipaddress
import socket
from urllib.parse import urlparse


def validate_webhook_url(url: str, allow_private_ips: bool = False) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("Webhook URL must use http or https scheme.")
    if not parsed.hostname:
        raise ValueError("Webhook URL must contain a valid hostname.")

    if allow_private_ips:
        return

    try:
        addr_infos = socket.getaddrinfo(
            parsed.hostname, parsed.port or 80, proto=socket.IPPROTO_TCP
        )
    except socket.gaierror as exc:
        raise ValueError(f"Could not resolve hostname: {parsed.hostname}") from exc

    for _, _, _, _, sockaddr in addr_infos:
        ip = ipaddress.ip_address(sockaddr[0])
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            raise ValueError(f"Target IP {ip} is not allowed (SSRF protection).")
