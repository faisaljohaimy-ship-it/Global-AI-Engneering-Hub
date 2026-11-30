"""Exercise the authenticated read-only MCP transport with local synthetic credentials."""

import asyncio
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPSConnection
import importlib.util
import json
from pathlib import Path
import secrets
import shutil
import socket
import ssl
import subprocess
import tempfile
from threading import Thread
import unittest

from engineering_os import automatic_mcp


TOKEN = secrets.token_urlsafe(32)
PROTOCOL = '2025-11-25'


@contextmanager
def running_server(**options):
    options.setdefault('token', TOKEN)
    options.setdefault('scopes', automatic_mcp.SCOPES)
    with automatic_mcp.create_server(**options) as server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        thread.start()
        try:
            yield server.server_address[1]
        finally:
            server.shutdown()
            thread.join(timeout=1)


def rpc(port, name='tools/list', params=None, *, headers=None, body=None, path='/mcp',
        method='POST', token=TOKEN, tls=None):
    request_headers = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream',
                       'MCP-Protocol-Version': PROTOCOL}
    if token is not None:
        request_headers['Authorization'] = f'Bearer {token}'
    request_headers.update(headers or {})
    if body is None:
        body = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': name, 'params': params or {}})
    connection = (HTTPSConnection('127.0.0.1', port, context=tls, timeout=2) if tls else
                  HTTPConnection('127.0.0.1', port, timeout=2))
    try:
        connection.request(method, path, body=body, headers=request_headers)
        response = connection.getresponse()
        data = response.read()
        return response.status, response.headers, json.loads(data) if data else None
    finally:
        connection.close()


class AutomaticMcpTest(unittest.TestCase):
    def test_missing_credentials_scopes_and_remote_tls_fail_closed(self):
        for token in (None, '', 'too-short', 'spaces and punctuation are rejected'):
            with self.subTest(token=token), self.assertRaisesRegex(ValueError, 'bearer token'):
                automatic_mcp.create_server(token=token, scopes={'mcp:discover'})
        for scopes in (set(), {'mcp:write'}, {'mcp:discover', 'mcp:write'}):
            with self.subTest(scopes=scopes), self.assertRaisesRegex(ValueError, 'MCP scope'):
                automatic_mcp.create_server(token=TOKEN, scopes=scopes)
        for host in ('0.0.0.0', '192.0.2.1', '::'):
            with self.subTest(host=host), self.assertRaisesRegex(ValueError, 'requires TLS'):
                automatic_mcp.create_server(host, token=TOKEN, scopes={'mcp:discover'}, allowed_hosts=['gaie.invalid'])
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        with self.assertRaisesRegex(ValueError, 'explicit allowed host'):
            automatic_mcp.create_server('0.0.0.0', token=TOKEN, scopes={'mcp:discover'}, tls_context=tls)

    def test_authenticated_discovery_and_tool_scope(self):
        with running_server(scopes={'mcp:discover'}) as port:
            for token in (None, 'x' * 40):
                status, headers, data = rpc(port, token=token)
                self.assertEqual(status, 401)
                self.assertIn('Bearer', headers['WWW-Authenticate'])
                self.assertIsNone(data)
            _, headers, response = rpc(port)
            self.assertEqual(headers['Cache-Control'], 'no-store')
            tool, = response['result']['tools']
            self.assertEqual(tool['name'], 'engineering_discover')
            self.assertTrue(tool['annotations']['readOnlyHint'])
            _, _, response = rpc(port, 'tools/call', {'name': 'engineering_discover',
                                                      'arguments': {'query': 'spec-kit', 'limit': 1}})
            value = response['result']['structuredContent']
            self.assertFalse(value['host_detected'])
            self.assertEqual(value['source'], 'recorded-catalogue')
            row, = value['entries']
            self.assertEqual(row['id'], 'github/spec-kit')
            self.assertEqual(set(row), {'id', 'kind', 'state'})
            for name, arguments in (('engineering_capabilities', {}), ('deploy', {}),
                                    ('engineering_discover', {'path': '/tmp/example'}),
                                    ('engineering_discover', {'limit': True}),
                                    ('engineering_discover', {'query': 'x' * 121})):
                with self.subTest(name=name, arguments=arguments):
                    _, _, response = rpc(port, 'tools/call', {'name': name, 'arguments': arguments})
                    self.assertTrue(response['result']['isError'])
                    self.assertNotIn('structuredContent', response['result'])

    def test_origin_host_framing_and_size_guards(self):
        with running_server() as port:
            cases = (({'Origin': 'https://example.invalid'}, 403), ({'Host': 'example.invalid'}, 403),
                     ({'Forwarded': 'for=127.0.0.1'}, 400), ({'X-Forwarded-Proto': 'https'}, 400),
                     ({'Transfer-Encoding': 'chunked'}, 400), ({'Content-Encoding': 'gzip'}, 400),
                     ({'Content-Type': 'text/plain'}, 415), ({'Accept': 'text/event-stream'}, 406),
                     ({'MCP-Protocol-Version': 'unsupported'}, 400), ({'Mcp-Session-Id': 'unused'}, 400),
                     ({'Content-Length': '-1'}, 400), ({'X-Large': 'a' * automatic_mcp.MAX_HEADER_BYTES}, 431),
                     ({'Content-Length': str(automatic_mcp.MAX_BODY_BYTES + 1)}, 413))
            for headers, expected in cases:
                with self.subTest(headers=headers):
                    self.assertEqual(rpc(port, headers=headers)[0], expected)
            self.assertEqual(rpc(port, path='/mcp?path=example')[0], 404)
            self.assertEqual(rpc(port, method='GET')[0], 405)
            self.assertEqual(rpc(port, method='DELETE')[0], 405)
            self.assertEqual(rpc(port, method='GET', token=None)[0], 401)
            self.assertEqual(rpc(port, headers={'Expect': '100-continue'})[0], 417)
            connection = HTTPConnection('127.0.0.1', port, timeout=2)
            try:
                connection.putrequest('POST', '/mcp')
                connection.putheader('Authorization', f'Bearer {TOKEN}')
                connection.putheader('Authorization', 'Bearer wrong')
                connection.endheaders()
                self.assertEqual(connection.getresponse().status, 400)
            finally:
                connection.close()

    def test_rpc_lifecycle_rejects_malformed_messages(self):
        with running_server() as port:
            params = {'protocolVersion': PROTOCOL, 'capabilities': {},
                      'clientInfo': {'name': 'local-test', 'version': '1'}}
            _, _, response = rpc(port, 'initialize', params)
            self.assertEqual(response['result']['protocolVersion'], PROTOCOL)
            self.assertIn('tools', response['result']['capabilities'])
            self.assertEqual(rpc(port, body='{"jsonrpc":"2.0","method":"notifications/initialized"}')[0], 202)
            for body in ('{junk}', '{"id":1,"id":2}', '{"id":NaN}', '[' * 1500 + '0' + ']' * 1500):
                self.assertEqual(rpc(port, body=body)[2]['error']['code'], -32700)
            self.assertEqual(rpc(port, body='[{}]')[2]['error']['code'], -32600)
            self.assertEqual(rpc(port, 'resources/read')[2]['error']['code'], -32601)

    def test_read_deadline_ends_incomplete_request(self):
        with running_server(request_seconds=0.2) as port:
            with socket.create_connection(('127.0.0.1', port), timeout=2) as connection:
                header = f'POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n'
                connection.sendall(header.encode())
                self.assertEqual(connection.recv(8192), b'')
            self.assertEqual(rpc(port)[0], 200)

    @unittest.skipUnless(shutil.which('openssl'), 'openssl is required for a disposable verified TLS fixture')
    def test_verified_tls_handshake_uses_local_test_certificate(self):
        with tempfile.TemporaryDirectory(prefix='gaie-mcp-tls-') as temporary:
            key = Path(temporary) / 'key.pem'
            certificate = Path(temporary) / 'cert.pem'
            subprocess.run([shutil.which('openssl'), 'req', '-x509', '-newkey', 'rsa:2048',
                            '-nodes', '-days', '1', '-subj', '/CN=localhost',
                            '-addext', 'subjectAltName=IP:127.0.0.1',
                            '-keyout', str(key), '-out', str(certificate)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=10)
            server_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            server_tls.load_cert_chain(certificate, key)
            client_tls = ssl.create_default_context(cafile=str(certificate))
            with running_server(tls_context=server_tls) as port:
                self.assertEqual(rpc(port, tls=client_tls)[0], 200)
                self.assertEqual(rpc(port, tls=client_tls, token=None)[0], 401)
                with self.assertRaises(OSError):
                    rpc(port)

    @unittest.skipUnless(importlib.util.find_spec('mcp'), 'official Python MCP SDK is unavailable')
    def test_official_python_client_streamable_http(self):
        import httpx
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        async def verify_client(port):
            async with httpx.AsyncClient(headers={'Authorization': f'Bearer {TOKEN}'},
                                         trust_env=False, timeout=3) as client:
                async with streamable_http_client(f'http://127.0.0.1:{port}/mcp', http_client=client) as streams:
                    read, write, session_id = streams
                    async with ClientSession(read, write) as session:
                        initialized = await session.initialize()
                        self.assertIn(initialized.protocolVersion, automatic_mcp.PROTOCOLS)
                        self.assertEqual(initialized.serverInfo.name, 'gaie-engineering')
                        self.assertIsNone(session_id())
                        listed = await session.list_tools()
                        self.assertEqual({tool.name for tool in listed.tools}, set(automatic_mcp.TOOLS))
                        result = await session.call_tool('engineering_capabilities', {})
                        self.assertFalse(result.isError)
                        self.assertGreater(result.structuredContent['total'], 0)

        with running_server() as port:
            asyncio.run(asyncio.wait_for(verify_client(port), timeout=5))


if __name__ == '__main__':
    unittest.main()
