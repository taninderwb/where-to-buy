import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from geoip2.errors import AddressNotFoundError
import server


class Locations(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, LOCATOR_TEST_IP=''))
        self.enterContext(patch.object(server, 'MMDB', Path(__file__)))

    @patch.dict(os.environ, RENDER='true', LOCATOR_TEST_IP='8.8.8.8')
    def test_render(self):
        headers = {'X-Forwarded-For': '1.178.26.1, 10.0.0.1'}
        address = server.visitor_address('127.0.0.1', headers)
        self.assertEqual(address, '1.178.26.1')
        result = server.ip_suggestion(address)
        self.assertEqual(result['status'], 'suggested')
        self.assertFalse(result['is_demo'])
        self.assertEqual(result['provider'], 'db-ip')
        self.assertIsNone(server.ip_suggestion('8.8.8.8')['fsa'])
        self.assertIsNone(server.ip_suggestion(server.visitor_address('127.0.0.1', {}))['fsa'])
        with patch.dict(os.environ, RENDER=''):
            self.assertEqual(server.visitor_address('127.0.0.1', headers), '127.0.0.1')

    def test_non_public(self):
        for ip in ['127.0.0.1', '10.0.0.1', '::1', '192.0.2.1', '224.0.0.1', '100.64.0.1']:
            self.assertEqual(server.ip_suggestion(ip)['reason'], 'non_public_ip')

    def test_database_errors(self):
        with patch.object(server, 'MMDB', Path(__file__) / 'missing'), patch.object(server, 'IP_RANGES', Path('missing')):
            self.assertEqual(server.ip_suggestion('8.8.8.8')['reason'], 'database_missing')
        self.assertEqual(server.ip_suggestion('8.8.8.8')['reason'], 'database_unreadable')

    @patch('geoip2.database.Reader')
    def test_records(self, reader):
        city = reader.return_value.__enter__.return_value.city
        record = SimpleNamespace(country=SimpleNamespace(iso_code='CA'), postal=SimpleNamespace(code='l5n 1A1'))
        city.return_value = record
        result = server.ip_suggestion('8.8.8.8')
        self.assertEqual(result, dict(status='suggested', source='ip', is_demo=False, is_confirmed=False, fsa='L5N'))
        city.assert_called_once_with('8.8.8.8')
        os.environ['LOCATOR_TEST_IP'] = '207.35.133.98'
        self.assertTrue(server.ip_suggestion('127.0.0.1')['is_demo'])
        city.assert_called_with('207.35.133.98')
        for country, postal, reason in [('US','L5N','non_canadian'), ('CA',None,'postal_missing'),
                                        ('CA','123','invalid_fsa'), ('CA','Z9Z','unsupported_fsa')]:
            record.country.iso_code, record.postal.code = country, postal
            self.assertEqual(server.ip_suggestion('127.0.0.1')['reason'], reason)
        city.side_effect = AddressNotFoundError('absent')
        self.assertEqual(server.ip_suggestion('127.0.0.1')['reason'], 'ip_not_found')

    def test_boundaries(self):
        for lat, lon in [(True, 1), (91, 1), (0, 0), (float('nan'), 1), (43, -200)]:
            self.assertIsNone(server.browser_suggestion(dict(latitude=lat, longitude=lon))['fsa'])
        self.assertEqual(server.browser_suggestion(dict(latitude=43.5939472, longitude=-79.7586292))['fsa'], 'L5N')
        self.assertEqual(server.browser_suggestion(dict(latitude=43.62, longitude=-79.53))['fsa'], 'M9B')
        self.assertIsNone(server.browser_suggestion(dict(latitude=42.88, longitude=-78.87))['fsa'])

    def test_polygon_hole(self):
        rings = [[[0,0], [4,0], [4,4], [0,4], [0,0]],
                 [[1,1], [3,1], [3,3], [1,3], [1,1]]]
        self.assertTrue(server.inside_polygon(0.5, 2, rings))
        self.assertFalse(server.inside_polygon(2, 2, rings))
        self.assertFalse(server.inside_polygon(5, 2, rings))
