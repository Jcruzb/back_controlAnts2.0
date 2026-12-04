import socket
from unittest import TestCase
from unittest.mock import Mock, call, patch

from .telegram_transport import connect_telegram


class TelegramTransportTests(TestCase):
    ipv4 = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.1", 443))
    ipv6 = (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2001:db8::1", 443, 0, 0))

    def test_prefers_ipv4_even_when_ipv6_is_listed_first(self):
        with patch.object(socket, "getaddrinfo", return_value=[self.ipv6, self.ipv4]), \
                patch.object(socket, "socket") as create_socket:
            connection = connect_telegram(("api.telegram.org", 443), 30, None)
        create_socket.assert_called_once_with(*self.ipv4[:3])
        connection.connect.assert_called_once_with(self.ipv4[-1])
        self.assertEqual(connection.settimeout.call_args_list, [call(3), call(30)])

    def test_uses_ipv6_if_ipv4_is_unreachable(self):
        ipv4_socket, ipv6_socket = Mock(), Mock()
        ipv4_socket.connect.side_effect = TimeoutError
        with patch.object(socket, "getaddrinfo", return_value=[self.ipv6, self.ipv4]), \
                patch.object(socket, "socket", side_effect=[ipv4_socket, ipv6_socket]):
            connection = connect_telegram(("api.telegram.org", 443), 30, None)
        ipv4_socket.close.assert_called_once()
        self.assertIs(connection, ipv6_socket)
        ipv6_socket.connect.assert_called_once_with(self.ipv6[-1])
