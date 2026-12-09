"""Temporary, public, non-sensitive route probe for Enzonic.

Upload this file as ``probe.py`` in the project root and run it alongside the
engine. This is not the dashboard and never reads configuration or user data.
"""

import ipaddress
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Probe(BaseHTTPRequestHandler):
    def do_GET(self):
        self._answer(False)

    def do_HEAD(self):
        self._answer(True)

    def _answer(self, head):
        try:
            peer = ipaddress.ip_address(self.client_address[0])
            category = 'loopback' if peer.is_loopback else 'private' if peer.is_private else 'public'
        except ValueError:
            category = 'unknown'
        forwarded = self.headers.get_all('X-Forwarded-Proto', [])
        https = len(forwarded) == 1 and forwarded[0].strip().lower() == 'https'
        print(f'Enzonic probe: peer={category}; forwarded_https={https}', flush=True)
        if category == 'private' and https:
            print(f'Enzonic tunnel peer address: {peer}', flush=True)
        body = b'Voraxend connection check. Dashboard is not enabled.\n'
        self.send_response(200)
        self.send_header('Content-Type', 'text/plain; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def log_message(self, format, *args):
        pass


if __name__ == '__main__':
    port = int(os.environ.get('SERVER_PORT') or os.environ['PORT'])
    ThreadingHTTPServer(('0.0.0.0', port), Probe).serve_forever()
