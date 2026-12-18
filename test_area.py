import json
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

import import_data
import server


class AreaSearch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = server.ROOT / 'data'
        db = tempfile.NamedTemporaryFile(dir=root, suffix='.sqlite3', delete_on_close=False)
        cls.addClassCleanup(db.__exit__, None, None, None)
        db.close()
        files = root / 'imports'
        snapshot = import_data.validate(files / 'store-master-ontario.csv',
                                        files / 'store-product-mapping-ontario.csv',
                                        files / 'fsa-centroids.csv', False, False)
        with patch.object(import_data, 'DB', Path(db.name)):
            import_data.publish(*snapshot)
        cls.enterClassContext(patch.object(server, 'DB', Path(db.name)))
        cls.api = server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        threading.Thread(target=cls.api.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.api.server_close)
        cls.addClassCleanup(cls.api.shutdown)

    def lookup(self, query, status=200, sku='MOCK-RD-0001'):
        client = HTTPConnection(*self.api.server_address, timeout=5)
        self.addCleanup(client.close)
        client.request('GET', f'/api/stores?sku={sku}&{query}')
        response = client.getresponse()
        self.assertEqual(response.status, status)
        return json.loads(response.read())

    def test_ontario(self):
        data = self.lookup('bbox=-96,41,-74,57')
        self.assertGreater(data['total'], 50)
        self.assertEqual(len(data['stores']), 50)
        distances = [row['distance_km'] for row in data['stores']]
        self.assertEqual(distances, sorted(distances))
        self.assertGreater(distances[-1], 25)
        self.assertTrue(all(row['directions_url'] for row in data['stores']))

    def test_toronto(self):
        query = 'bbox=-79.6,43.55,-79.2,43.85'
        stores = self.lookup(query)['stores']
        self.assertTrue(stores)
        for row in stores:
            self.assertTrue(-79.6 <= row['longitude'] <= -79.2)
            self.assertTrue(43.55 <= row['latitude'] <= 43.85)
        self.assertFalse(self.lookup(query, sku='UNMAPPED')['stores'])
        self.assertEqual(self.lookup('bbox=0,0,1,1')['status'], 'no_results')
        postal = self.lookup('fsa=M8V')
        self.assertEqual(postal['radius_km'], 25)
        self.assertLessEqual(len(postal['stores']), 10)

    def test_invalid(self):
        for value in ('', 'x', '1,2,3', '1,2,1,3', '0,0,1,nan', '-181,0,1,2',
                      '1,2,3,4&fsa=M8V', '1,2,3,4&bbox=1,2,3,4'):
            self.assertEqual(self.lookup('bbox=' + value, 400)['error'], 'invalid_bounds')
