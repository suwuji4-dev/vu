"""Regression checks for the GitHub API transport and its trust boundary."""

import socket
import ssl
import unittest
from unittest.mock import patch

from research_materials import PublicReader


class GitHubTransportTests(unittest.TestCase):
    def test_direct_reader_checks_virtual_destination_before_opening(self):
        mapped = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("198.18.22.5", 443))]
        with patch("research_materials.socket.getaddrinfo", return_value=mapped):
            reader = PublicReader()
            with patch.object(reader.opener, "open") as opener:
                with self.assertRaisesRegex(ValueError, "公开网络地址"):
                    reader.github("search/repositories")
                opener.assert_not_called()

    def test_explicit_proxy_is_fixed_to_github_with_verified_tls(self):
        reader = PublicReader("http://127.0.0.1:7890")
        with patch("research_materials.HTTPSConnection") as connect, \
                patch("research_materials.socket.getaddrinfo") as dns:
            connection = connect.return_value
            response = connection.getresponse.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = b'{"items":[]}'
            self.assertEqual(reader.github("search/repositories", {"q": "context cleanup"}), {"items": []})
            self.assertEqual(connect.call_args.args, ("127.0.0.1", 7890))
            context = connect.call_args.kwargs["context"]
            self.assertTrue(context.check_hostname)
            self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
            connection.set_tunnel.assert_called_once_with("api.github.com", 443)
            self.assertEqual(connection.request.call_args.args, ("GET", "/search/repositories?q=context+cleanup"))
            self.assertEqual(connection.request.call_args.kwargs["headers"]["Host"], "api.github.com")
            connection.close.assert_called_once()
            dns.assert_not_called()

    def test_proxy_api_rejects_redirects_and_does_not_retry_directly(self):
        reader = PublicReader("http://127.0.0.1:7890")
        with patch("research_materials.HTTPSConnection") as connect, patch.object(reader, "get") as direct:
            connection = connect.return_value
            response = connection.getresponse.return_value.__enter__.return_value
            response.status = 302
            with self.assertRaisesRegex(OSError, "HTTP 302"):
                reader.github("search/repositories")
            connection.request.assert_called_once()
            response.read.assert_not_called()
            direct.assert_not_called()
            connection.close.assert_called_once()

    def test_ordinary_url_still_uses_address_validation(self):
        reader = PublicReader("http://127.0.0.1:7890")
        private = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]
        with patch("research_materials.socket.getaddrinfo", return_value=private), \
                patch("research_materials.HTTPSConnection") as connect:
            with self.assertRaisesRegex(ValueError, "公开网络地址"):
                reader.get("https://example.invalid/")
            connect.assert_not_called()

    def test_invalid_proxy_settings_are_rejected(self):
        for proxy in ("http://localhost", "https://localhost:7890", "http://user@localhost:7890",
                      "http://localhost:7890/path"):
            with self.subTest(proxy=proxy), self.assertRaises(ValueError):
                PublicReader(proxy)

    def test_api_response_keeps_byte_limit(self):
        reader = PublicReader("http://127.0.0.1:7890")
        with patch("research_materials.HTTPSConnection") as connect:
            response = connect.return_value.getresponse.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = b"1234"
            with self.assertRaisesRegex(ValueError, "上限"):
                reader.github("search/repositories", limit=3)
            response.read.assert_called_once_with(4)


if __name__ == "__main__":
    unittest.main()
