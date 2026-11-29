"""Bounded public web access. Documents never act as executable instructions."""
from __future__ import annotations

import ipaddress
import socket
import ssl
from urllib.parse import urljoin, urlsplit

import httpx

CA_FILE = ssl.get_default_verify_paths().cafile
USER_AGENT = "GrainOilResearchPrototype/0.1 (local academic research)"


def client(timeout: float = 18.0) -> httpx.Client:
    return httpx.Client(
        verify=ssl.create_default_context(cafile=CA_FILE), timeout=timeout,
        headers={"User-Agent": USER_AGENT}, follow_redirects=False,
    )


def validate_public_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in {"https", "http"} or not parts.hostname:
        raise ValueError("只支持公开的 HTTP/HTTPS 网页。")
    if parts.username or parts.password or parts.port not in {None, 80, 443}:
        raise ValueError("网页地址不能包含账号或非标准端口。")
    host = parts.hostname.lower().rstrip(".")
    if host in {"localhost", "localhost.localdomain"} or host.endswith((".local", ".internal")):
        raise ValueError("资料抓取不访问本机或内网地址。")
    addresses = socket.getaddrinfo(host, parts.port or (443 if parts.scheme == "https" else 80), type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
        raise ValueError("资料抓取仅允许公开互联网地址。")
    return url


def get_public(url: str, *, max_bytes: int = 2_000_000) -> tuple[bytes, str, str]:
    """Follow a limited number of redirects, validating every destination."""
    with client() as session:
        for _ in range(5):
            validate_public_url(url)
            with session.stream("GET", url) as response:
                if response.status_code in {301, 302, 303, 307, 308}:
                    target = response.headers.get("location")
                    if not target:
                        raise ValueError("网页重定向缺少目标。")
                    url = urljoin(url, target)
                    continue
                response.raise_for_status()
                content_type = response.headers.get("content-type", "")
                if not any(kind in content_type for kind in ("text/", "html", "xml", "json")):
                    raise ValueError("此版本只自动读取公开文本网页；PDF 请下载后导入。")
                chunks, size = [], 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > max_bytes:
                        raise ValueError("网页超过 2 MB 读取上限。")
                    chunks.append(chunk)
                return b"".join(chunks), str(response.url), content_type
    raise ValueError("网页重定向次数过多。")
