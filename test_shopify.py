import threading
import unittest
from http.client import HTTPConnection
from unittest.mock import patch
from server import Handler, ThreadingHTTPServer


class StorefrontTests(unittest.TestCase):
    @patch.dict('os.environ', {}, clear=True)
    def test_default_shopify_storefront(self):
        origin = 'https://cuavgy-sx.myshopify.com'
        with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as api:
            threading.Thread(target=api.serve_forever, daemon=True).start()
            try:
                for caller in (origin, 'https://unrelated.myshopify.com'):
                    client = HTTPConnection(*api.server_address, timeout=5)
                    self.addCleanup(client.close)
                    client.request('GET', '/api/products', headers={'Origin': caller})
                    response = client.getresponse()
                    response.read()
                    self.assertEqual(response.status, 200)
                    expected = origin if caller == origin else None
                    self.assertEqual(response.getheader('Access-Control-Allow-Origin'), expected)
            finally:
                api.shutdown()

    def test_cors(self):
        origin = 'https://casamendosa.ca'
        with patch.dict('os.environ', SHOPIFY_ORIGINS=origin), ThreadingHTTPServer(('127.0.0.1', 0), Handler) as api:
            threading.Thread(target=api.serve_forever, daemon=True).start()
            try:
                for method, path, caller, expected in [
                    ('GET', '/api/products', origin, origin),
                    ('GET', '/api/stores?fsa=bad', origin, origin),
                    ('OPTIONS', '/api/location/browser', origin, origin),
                    ('GET', '/api/health', origin, None),
                    ('GET', '/api/products', origin + '.example.com', None),
                ]:
                    client = HTTPConnection(*api.server_address, timeout=5)
                    self.addCleanup(client.close)
                    client.request(method, path, headers={'Origin': caller})
                    response = client.getresponse()
                    response.read()
                    self.assertEqual(response.getheader('Access-Control-Allow-Origin'), expected)
                    if method == 'OPTIONS':
                        self.assertEqual(response.status, 204)
                        self.assertEqual(response.getheader('Access-Control-Allow-Headers'), 'Content-Type')
            finally:
                api.shutdown()
