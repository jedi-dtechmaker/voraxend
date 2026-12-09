"""Strict adapter between one verified Enzonic tunnel and the local dashboard.

This must not be used with a broad IP range or without Enzonic's HTTPS tunnel.
The actual dashboard guard still enforces its own bearer-token authorization.
"""

import ipaddress
import json
import re


class TunnelGateway:
    def __init__(self, app, *, public_host: str, proxy_ip: str):
        self.app = app
        self.public_host = public_host.lower().strip()
        if not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.enzonic\.dev', self.public_host):
            raise ValueError('Expected a specific enzonic.dev hostname')
        self.proxy_ip = ipaddress.ip_address(proxy_ip)
        if not (self.proxy_ip.is_private or self.proxy_ip.is_loopback):
            raise ValueError('The verified tunnel peer must be a private IP address')

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'lifespan':
            return await self.app(scope, receive, send)
        if scope['type'] == 'websocket':
            return await send({'type': 'websocket.close', 'code': 1008})
        if scope['type'] != 'http':
            return

        async def deny():
            body = json.dumps({'error': 'forbidden'}).encode()
            await send({'type': 'http.response.start', 'status': 403,
                        'headers': [(b'content-type', b'application/json'),
                                    (b'cache-control', b'no-store'),
                                    (b'content-length', str(len(body)).encode())]})
            await send({'type': 'http.response.body', 'body': body})

        try:
            peer = ipaddress.ip_address((scope.get('client') or ('', 0))[0])
        except ValueError:
            return await deny()
        if peer != self.proxy_ip:
            return await deny()

        values = {}
        for key, value in scope.get('headers', []):
            values.setdefault(key.lower(), []).append(value)
        if values.get(b'host') != [self.public_host.encode('ascii')]:
            return await deny()
        if [v.lower() for v in values.get(b'x-forwarded-proto', [])] != [b'https']:
            return await deny()
        origins = values.get(b'origin', [])
        if len(origins) > 1 or (origins and origins[0].lower() != f'https://{self.public_host}'.encode()):
            return await deny()

        # The original guard retains all its checks and sees only a synthetic
        # localhost request after the tunnel, hostname and origin are checked.
        headers = []
        for key, value in scope.get('headers', []):
            if key.lower() == b'host':
                value = b'127.0.0.1:5555'
            elif key.lower() == b'origin':
                value = b'http://127.0.0.1:5555'
            headers.append((key, value))
        safe_scope = {**scope, 'headers': headers}

        async def secured_send(message):
            if message['type'] == 'http.response.start':
                headers = [(k, v) for k, v in message.get('headers', []) if k.lower() != b'strict-transport-security']
                message = {**message, 'headers': headers + [(b'strict-transport-security', b'max-age=31536000')]}
            await send(message)

        return await self.app(safe_scope, receive, secured_send)
