import shutil
import subprocess
import unittest
from pathlib import Path

from deploy.enzonic.gateway import TunnelGateway
from sellbird.dashboard_auth import DashboardGuard


class Store:
    def get(self):
        return 'test-token-only'


async def application(scope, receive, send):
    assert (b'host', b'127.0.0.1:5555') in scope['headers']
    if any(k == b'origin' for k, _ in scope['headers']):
        assert (b'origin', b'http://127.0.0.1:5555') in scope['headers']
    await send({'type': 'http.response.start', 'status': 200, 'headers': []})
    await send({'type': 'http.response.body', 'body': b'ok'})


class GatewayTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.app = TunnelGateway(DashboardGuard(application, store=Store()),
                                 public_host='test.enzonic.dev', proxy_ip='10.1.2.3')

    async def request(self, *, peer='10.1.2.3', headers=None, path='/api/status', method='GET'):
        if headers is None:
            headers = [(b'host', b'test.enzonic.dev'), (b'x-forwarded-proto', b'https')]
        events = []

        async def receive():
            return {'type': 'http.request', 'body': b'', 'more_body': False}

        async def send(event):
            events.append(event)

        await self.app({'type': 'http', 'method': method, 'path': path,
                        'client': (peer, 1234), 'headers': headers}, receive, send)
        return events

    async def test_rejects_direct_client_even_with_spoofed_proxy_headers(self):
        headers = [(b'host', b'test.enzonic.dev'), (b'x-forwarded-proto', b'https'),
                   (b'authorization', b'Bearer test-token-only')]
        events = await self.request(peer='203.0.113.7', headers=headers)
        self.assertEqual(events[0]['status'], 403)

    async def test_rejects_other_private_network_peers(self):
        self.assertEqual((await self.request(peer='10.1.2.4'))[0]['status'], 403)

    async def test_requires_token_and_preserves_dashboard_guard(self):
        events = await self.request()
        self.assertEqual(events[0]['status'], 401)

    async def test_authorized_same_origin_request(self):
        headers = [(b'host', b'test.enzonic.dev'), (b'x-forwarded-proto', b'https'),
                   (b'origin', b'https://test.enzonic.dev'), (b'authorization', b'Bearer test-token-only')]
        events = await self.request(headers=headers)
        self.assertEqual(events[0]['status'], 200)
        self.assertIn((b'strict-transport-security', b'max-age=31536000'), events[0]['headers'])

    async def test_rejects_cross_origin_duplicate_headers_and_http(self):
        common = [(b'host', b'test.enzonic.dev'), (b'x-forwarded-proto', b'https')]
        for headers in (common + [(b'origin', b'https://attacker.invalid')],
                        common + [(b'host', b'test.enzonic.dev')],
                        [(b'host', b'test.enzonic.dev'), (b'x-forwarded-proto', b'http')]):
            self.assertEqual((await self.request(headers=headers))[0]['status'], 403)

    async def test_state_changes_still_require_json(self):
        headers = [(b'host', b'test.enzonic.dev'), (b'x-forwarded-proto', b'https'),
                   (b'authorization', b'Bearer test-token-only'),
                   (b'content-length', b'3'), (b'content-type', b'text/plain')]
        self.assertEqual((await self.request(headers=headers, method='POST'))[0]['status'], 415)

    async def test_empty_mutation_forwarded_as_chunked_is_accepted_with_json_header(self):
        headers = [(b'host', b'test.enzonic.dev'), (b'x-forwarded-proto', b'https'),
                   (b'authorization', b'Bearer test-token-only'),
                   (b'transfer-encoding', b'chunked'), (b'content-type', b'application/json')]
        self.assertEqual((await self.request(headers=headers, path='/api/sending/resume', method='POST'))[0]['status'], 200)
        self.assertEqual((await self.request(headers=headers[:-1], path='/api/sending/resume', method='POST'))[0]['status'], 415)


class BrowserTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node.js is needed to check browser requests')
    def test_bodyless_mutations_declare_json_without_overwriting_existing_content_types(self):
        auth_js = Path(__file__).resolve().parent.parent / 'sellbird/web/auth.js'
        script = r'''
const assert = require('assert');
const calls = [];
globalThis.window = {location: {origin: 'https://test.enzonic.dev', hash: ''}};
globalThis.sessionStorage = {getItem: () => null};
globalThis.fetch = (url, opts) => {calls.push(opts); return Promise.resolve({});};
eval(require('fs').readFileSync(process.argv[1], 'utf8') + ';globalThis.callAuthFetch = authFetch;');
(async () => {
  await callAuthFetch('/api/sending/resume', {method:'POST'});
  assert.equal(calls.at(-1).headers.get('content-type'), 'application/json');
  assert.equal(calls.at(-1).body, undefined);
  await callAuthFetch('/api/status');
  assert.equal(calls.at(-1).headers.get('content-type'), null);
  await callAuthFetch('/api/test', {method:'POST', headers:{'Content-Type':'text/plain'}, body:'hello'});
  assert.equal(calls.at(-1).headers.get('content-type'), 'text/plain');
})();
'''
        subprocess.run(['node', '-e', script, str(auth_js)], check=True, capture_output=True, text=True)


if __name__ == '__main__':
    unittest.main()
