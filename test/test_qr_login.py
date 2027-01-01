"""CAS enterprise WeChat QR login tests with a local fake HTTP session."""
from pathlib import Path
import json
import sys
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'desktop'))
from protocol_engine.upstream.hustrun import cas_login as cas  # noqa: E402


class FakeResponse:
    def __init__(self, text='', url='', status=200, data=None, headers=None, history=None):
        self.text = text
        self.url = url
        self.status_code = status
        self._data = data
        self.headers = headers or {'Content-Type': 'text/html; charset=utf-8'}
        self.history = history or []

    def json(self):
        if self._data is None:
            raise ValueError('not json')
        return self._data


class FakeSession:
    def __init__(self, responses):
        self.headers = {}
        self.responses = list(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if not self.responses:
            raise AssertionError('unexpected request: ' + url)
        return self.responses.pop(0)


LOGIN_URL = ('https://pass.hust.edu.cn/cas/login?service='
             'https%3A%2F%2Fpetzjk.hust.edu.cn%2Fcgapp-server%2Fcas%2FappLogin')
SERVICE = 'https://petzjk.hust.edu.cn/cgapp-server/cas/appLogin'


class QrLoginTests(unittest.TestCase):
    def test_qr_poll_redirect_and_callback_extract_credentials(self):
        final_text = '<script>getUserName("U789","head.payload.signature.base64secret.2099-01-01 00:00:00")</script>'
        session = FakeSession([
            FakeResponse(text='<html>login</html>', url=LOGIN_URL),
            FakeResponse(text='', url='https://pass.hust.edu.cn/cas/checkQRCodeScan'),
            FakeResponse(text='{"redirect_url": "https://petzjk.hust.edu.cn/cgapp-server/cas/callback"}',
                         data={'redirect_url': 'https://petzjk.hust.edu.cn/cgapp-server/cas/callback'}),
            FakeResponse(text=final_text, url='https://petzjk.hust.edu.cn/cgapp-server/cas/callback'),
        ])
        seen = []
        with patch.object(cas.requests, 'Session', return_value=session), \
             patch.object(cas.time, 'sleep', return_value=None):
            result = cas.cas_qr_login('https://petzjk.hust.edu.cn/cgapp-server', qr_callback=seen.append, timeout=10)
        self.assertTrue(result.success, result.error)
        self.assertEqual(result.xh, 'U789')
        self.assertEqual(result.secret, 'base64secret')
        self.assertEqual(len(seen), 1)
        payload = urlparse(seen[0])
        self.assertEqual(payload.netloc, 'pass.hust.edu.cn')
        self.assertEqual(payload.path, '/cas/qyQrLogin')
        query = parse_qs(payload.query)
        self.assertEqual(query['service'], [SERVICE])
        self.assertTrue(query['uuid'][0])
        self.assertEqual(session.calls[0][0], 'https://petzjk.hust.edu.cn/cgapp-server/cas/appLogin')
        self.assertEqual(session.calls[1][0], 'https://pass.hust.edu.cn/cas/checkQRCodeScan')
        self.assertEqual(session.calls[1][1]['params']['uuid'], query['uuid'][0])
        self.assertEqual(session.calls[3][0], 'https://petzjk.hust.edu.cn/cgapp-server/cas/callback')
        self.assertTrue(any('扫码成功' in line for line in result.trace))

    def test_cancelled_qr_does_not_poll_or_redirect(self):
        session = FakeSession([FakeResponse(text='<html>login</html>', url=LOGIN_URL)])
        with patch.object(cas.requests, 'Session', return_value=session):
            result = cas.cas_qr_login('https://petzjk.hust.edu.cn/cgapp-server',
                                      qr_callback=lambda _: None, cancelled=lambda: True, timeout=10)
        self.assertFalse(result.success)
        self.assertIn('取消', result.error)
        self.assertEqual(len(session.calls), 1)

    def test_qr_json_error_is_reported_without_redirect(self):
        session = FakeSession([
            FakeResponse(text='<html>login</html>', url=LOGIN_URL),
            FakeResponse(text='{"message":"二维码已失效"}', data={'message': '二维码已失效'}),
        ])
        with patch.object(cas.requests, 'Session', return_value=session), \
             patch.object(cas.time, 'sleep', return_value=None):
            result = cas.cas_qr_login('https://petzjk.hust.edu.cn/cgapp-server', timeout=10)
        self.assertFalse(result.success)
        self.assertIn('二维码已失效', result.error)
        self.assertEqual(len(session.calls), 2)


if __name__ == '__main__':
    unittest.main()
