import socket
from http.client import HTTPSConnection
from urllib.request import HTTPSHandler


def connect_telegram(address, timeout, source_address):
    """Prefer IPv4 for Telegram. Try other DNS answers before sending any HTTP data."""
    host, port = address
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addresses.sort(key=lambda result: result[0] != socket.AF_INET)
    last_error = OSError("No TCP address for Telegram")
    for family, kind, protocol, _, target in addresses:
        try:
            sock = socket.socket(family, kind, protocol)
        except OSError as exc:
            last_error = exc
            continue
        try:
            sock.settimeout(min(timeout, 3))
            if source_address:
                sock.bind(source_address)
            sock.connect(target)
            sock.settimeout(timeout)
            return sock
        except OSError as exc:
            sock.close()
            last_error = exc
    raise last_error


class TelegramHTTPSConnection(HTTPSConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.host == "api.telegram.org":
            self._create_connection = connect_telegram


class TelegramHTTPSHandler(HTTPSHandler):
    def https_open(self, request):
        return self.do_open(TelegramHTTPSConnection, request, context=self._context)
