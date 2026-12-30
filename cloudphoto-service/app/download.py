"""Загрузка JPEG по HTTP(S). У каждого перехода заново проверяем адрес."""
from ipaddress import ip_address
import socket
import time
from urllib.parse import urljoin, urlsplit

import urllib3
from werkzeug.exceptions import BadGateway, BadRequest, UnsupportedMediaType

LIMIT = 16 * 1024 * 1024


def _target(url):
    try:
        if len(url) > 4096 or any(ord(c) < 33 or ord(c) == 127 for c in url):
            raise ValueError
        parts = urlsplit(url)
        if parts.scheme not in {"https", "http"} or not parts.hostname or parts.username is not None:
            raise ValueError
        host = parts.hostname.encode("idna").decode("ascii")
        port = parts.port if parts.port is not None else (443 if parts.scheme == "https" else 80)
        if port not in {80, 443} or "\\" in host or "%" in host:
            raise ValueError
    except ValueError as exc:
        raise BadRequest("Некорректный URL фотографии") from exc
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    for address in addresses:
        ip = ip_address(address[4][0])
        if not ip.is_global or ip.is_multicast or getattr(ip, "ipv4_mapped", None):
            raise BadRequest("Нужен публичный адрес фотографии")
    if not addresses:
        raise BadGateway("Адрес изображения не найден")
    # Соединяемся с уже проверенным IP. Имя остаётся в Host, SNI и проверке TLS.
    address = addresses[0][4][0]
    target = parts.path or "/"
    if parts.query:
        target += "?" + parts.query
    authority = f"[{host}]" if ":" in host else host
    if parts.port:
        authority += f":{port}"
    if parts.scheme == "https":
        pool = urllib3.HTTPSConnectionPool(address, port, server_hostname=host, assert_hostname=host)
    else:
        pool = urllib3.HTTPConnectionPool(address, port)
    return pool, authority, target


def fetch_jpeg(url):
    deadline = time.monotonic() + 20
    try:
        for _ in range(4):
            pool, host, target = _target(url)
            with pool:
                response = pool.urlopen(
                    "GET", target, headers={"Host": host, "Accept": "image/jpeg",
                                            "Accept-Encoding": "identity"},
                    timeout=urllib3.Timeout(connect=4, read=8), preload_content=False,
                    redirect=False, retries=False, decode_content=False,
                )
                try:
                    if response.status in {301, 302, 303, 307, 308} and response.headers.get("Location"):
                        url = urljoin(url, response.headers["Location"])
                        continue
                    if response.status != 200:
                        raise BadGateway("Источник не вернул изображение")
                    mime = response.headers.get("Content-Type", "").partition(";")[0].strip().lower()
                    if mime != "image/jpeg":
                        raise UnsupportedMediaType("Требуется изображение JPEG")
                    data = bytearray()
                    for chunk in response.stream(65536, decode_content=False):
                        if len(data) + len(chunk) > LIMIT or time.monotonic() > deadline:
                            raise BadGateway("Превышен размер файла или время скачивания")
                        data.extend(chunk)
                    if not data.startswith(b"\xff\xd8\xff"):
                        raise UnsupportedMediaType("Не найдена сигнатура JPEG")
                    return bytes(data)
                finally:
                    response.close()
    except (OSError, urllib3.exceptions.HTTPError) as exc:
        raise BadGateway("Не удалось скачать изображение") from exc
    except ValueError as exc:
        raise BadRequest("Некорректный URL фотографии") from exc
    raise BadGateway("Слишком много перенаправлений")
