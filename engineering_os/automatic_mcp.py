"""Authenticated, read-only GAIE discovery over MCP Streamable HTTP."""

import argparse
from collections import Counter
import hashlib
import hmac
from http.client import LineTooLong
from http.server import BaseHTTPRequestHandler, HTTPServer
import ipaddress
import json
import os
import re
import socket
from socketserver import TCPServer, ThreadingMixIn
import ssl
from threading import BoundedSemaphore, Timer

from engineering_os import control


PROTOCOLS = ('2025-11-25', '2025-06-18', '2025-03-26')
SCOPES = frozenset({'mcp:capabilities', 'mcp:discover'})
MAX_BODY_BYTES = 16 * 1024
MAX_HEADER_BYTES = 16 * 1024
MAX_JSON_DEPTH = 32
REQUEST_SECONDS = 8
MAX_CONNECTIONS = 16
TOKEN_FORMAT = re.compile(r'[A-Za-z0-9_-]{32,256}')
HOST_FORMAT = re.compile(r'[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?')
STATE_IDENTIFIER = re.compile(r'[a-zA-Z0-9_:/.-]{1,160}')
RESPONSE_MEDIA = {'application/json', 'text/event-stream'}
ANNOTATIONS = {'readOnlyHint': True, 'destructiveHint': False,
               'idempotentHint': True, 'openWorldHint': False}
TOOLS = {
    'engineering_capabilities': ('mcp:capabilities', 'Summarize recorded GAIE catalog entries.', {}),
    'engineering_discover': ('mcp:discover', 'Search public GAIE catalog identifiers and states.', {
        'query': {'type': 'string', 'maxLength': 120},
        'limit': {'type': 'integer', 'minimum': 1, 'maximum': 50},
    }),
}
SINGLE_HEADERS = ('Host', 'Origin', 'Authorization', 'Content-Length', 'Content-Type',
                  'Accept', 'MCP-Protocol-Version', 'Mcp-Session-Id')
DENIED_HEADERS = ('Transfer-Encoding', 'Content-Encoding', 'Forwarded', 'X-Forwarded-For',
                  'X-Forwarded-Host', 'X-Forwarded-Port', 'X-Forwarded-Proto')


def _host_label(value):
    """Normalize an IP literal or a bare DNS label for the Host allowlist."""
    if not isinstance(value, str) or '%' in value:
        raise ValueError('Invalid allowed host')
    value = value.lower()
    if value.startswith('[') and value.endswith(']'):
        value = value[1:-1]
        if ':' not in value:
            raise ValueError('Invalid allowed host')
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        if HOST_FORMAT.fullmatch(value) and '..' not in value:
            return value
        raise ValueError('Invalid allowed host') from None
    return f'[{address}]' if address.version == 6 else str(address)


def _safe_catalog():
    rows = []
    for item in control.capabilities():
        row = {key: item[key] for key in ('id', 'kind', 'state')}
        if all(isinstance(value, str) and STATE_IDENTIFIER.fullmatch(value) for value in row.values()):
            rows.append(row)
    return tuple(rows)


def _error(identifier, code, message):
    return {'jsonrpc': '2.0', 'id': identifier, 'error': {'code': code, 'message': message}}


def _tool_result(value=None, error=False):
    if error:
        return {'content': [{'type': 'text', 'text': 'Tool unavailable or invalid arguments'}], 'isError': True}
    return {'content': [{'type': 'text', 'text': json.dumps(value, ensure_ascii=True)}],
            'structuredContent': value, 'isError': False}


def _tools(scopes):
    return [{'name': name, 'description': description,
             'inputSchema': {'type': 'object', 'properties': properties, 'additionalProperties': False},
             'annotations': ANNOTATIONS}
            for name, (scope, description, properties) in TOOLS.items() if scope in scopes]


def _call_tool(params, catalog, scopes):
    name = params.get('name')
    arguments = params.get('arguments', {})
    tool = TOOLS.get(name) if isinstance(name, str) else None
    if (tool is None or tool[0] not in scopes or set(params) - {'name', 'arguments', '_meta'}
            or not isinstance(arguments, dict) or set(arguments) - tool[2].keys()):
        return _tool_result(error=True)
    if name == 'engineering_capabilities':
        value = {'source': 'recorded-catalogue', 'host_detected': False, 'total': len(catalog),
                 'states': dict(sorted(Counter(item['state'] for item in catalog).items()))}
    else:
        query = arguments.get('query', '')
        limit = arguments.get('limit', 20)
        if not isinstance(query, str) or len(query) > 120 or type(limit) is not int or not 1 <= limit <= 50:
            return _tool_result(error=True)
        query = query.casefold()
        matches = [row for row in catalog if any(query in value.casefold() for value in row.values())]
        value = {'source': 'recorded-catalogue', 'host_detected': False,
                 'total': len(matches), 'entries': matches[:limit]}
    return _tool_result(value)


def _dispatch(request, catalog, scopes):
    if not isinstance(request, dict) or request.get('jsonrpc') != '2.0':
        return 400, _error(None, -32600, 'Invalid request')
    method = request.get('method')
    params = request.get('params', {})
    identifier = request.get('id')
    if not isinstance(method, str) or ('id' in request and type(identifier) not in (str, int)):
        return 400, _error(None, -32600, 'Invalid request')
    if 'id' not in request:
        return 202, None
    if not isinstance(params, dict):
        return 200, _error(identifier, -32602, 'Invalid params')
    if method == 'initialize':
        offered = params.get('protocolVersion')
        if (not isinstance(offered, str) or not isinstance(params.get('capabilities'), dict)
                or not isinstance(params.get('clientInfo'), dict)):
            return 200, _error(identifier, -32602, 'Invalid params')
        result = {'protocolVersion': offered if offered in PROTOCOLS else PROTOCOLS[0],
                  'capabilities': {'tools': {'listChanged': False}},
                  'serverInfo': {'name': 'gaie-engineering', 'version': '1.0.0'}}
    elif method == 'ping':
        result = {}
    elif method == 'tools/list':
        if set(params) - {'_meta'}:
            return 200, _error(identifier, -32602, 'Invalid params')
        result = {'tools': _tools(scopes)}
    elif method == 'tools/call':
        result = _call_tool(params, catalog, scopes)
    else:
        return 200, _error(identifier, -32601, 'Method not found')
    return 200, {'jsonrpc': '2.0', 'id': identifier, 'result': result}


def _request_json(body):
    request = control._decode_json(body)
    pending = [(request, 0)]
    while pending:
        value, depth = pending.pop()
        if depth > MAX_JSON_DEPTH:
            raise ValueError('JSON exceeds the nesting limit')
        if isinstance(value, dict):
            pending.extend((item, depth + 1) for item in value.values())
        elif isinstance(value, list):
            pending.extend((item, depth + 1) for item in value)
    return request


class _HeaderReader:
    def __init__(self, source, remaining):
        self.source = source
        self.remaining = remaining

    def readline(self, limit):
        line = self.source.readline(min(limit, self.remaining + 1))
        self.remaining -= len(line)
        if self.remaining < 0:
            raise LineTooLong('HTTP request headers')
        return line


class _Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *_args):
        pass

    def send_error(self, code, message=None, explain=None):
        self._respond(code)

    def handle_expect_100(self):
        self._respond(417)
        return False

    def parse_request(self):
        remaining = MAX_HEADER_BYTES - len(self.raw_requestline)
        if remaining <= 0:
            self.request_version = self.protocol_version
            self._respond(414)
            return False
        source = self.rfile
        self.rfile = _HeaderReader(source, remaining)
        try:
            return super().parse_request()
        finally:
            self.rfile = source

    def _respond(self, status, payload=None, headers=()):
        content = b'' if payload is None else json.dumps(payload, ensure_ascii=True).encode()
        self.close_connection = True
        self.send_response_only(status)
        self.send_header('Connection', 'close')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        if payload is not None:
            self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(content)))
        for key, value in headers:
            self.send_header(key, value)
        self.end_headers()
        if content:
            self.wfile.write(content)

    def _accept_request(self):
        if (self.headers.defects or any('\r' in value or '\n' in value for _, value in self.headers.raw_items())
                or any(len(self.headers.get_all(name, ())) > 1 for name in SINGLE_HEADERS)):
            self._respond(400)
            return False
        host = self.headers.get('Host', '').lower()
        if host not in self.server.request_hosts or 'Origin' in self.headers:
            self._respond(403)
            return False
        if any(name in self.headers for name in DENIED_HEADERS) or 'Mcp-Session-Id' in self.headers:
            self._respond(400)
            return False
        auth = self.headers.get('Authorization', '')
        scheme, _, token = auth.partition(' ')
        supplied = hashlib.sha256(token.encode('ascii')).digest() if TOKEN_FORMAT.fullmatch(token) else b'\0' * 32
        valid_token = hmac.compare_digest(supplied, self.server.token_digest)
        if scheme.lower() != 'bearer' or not valid_token:
            self._respond(401, headers=(('WWW-Authenticate', 'Bearer realm="gaie-engineering"'),))
            return False
        if self.path != '/mcp':
            self._respond(404)
            return False
        version = self.headers.get('MCP-Protocol-Version', PROTOCOLS[-1])
        if version not in PROTOCOLS:
            self._respond(400)
            return False
        return True

    def _unsupported(self):
        if self._accept_request():
            self._respond(405, headers=(('Allow', 'POST'),))

    do_GET = do_DELETE = do_HEAD = do_OPTIONS = do_PUT = do_PATCH = _unsupported

    def do_POST(self):
        if not self._accept_request():
            return
        media = self.headers.get('Content-Type', '').split(';', 1)[0].strip().lower()
        if media != 'application/json':
            self._respond(415)
            return
        accepted = {value.split(';', 1)[0].strip().lower()
                    for value in self.headers.get('Accept', '').split(',')}
        if not RESPONSE_MEDIA <= accepted:
            self._respond(406)
            return
        length = self.headers.get('Content-Length', '')
        if not re.fullmatch(r'[0-9]{1,10}', length):
            self._respond(400)
            return
        if int(length) > MAX_BODY_BYTES:
            self._respond(413)
            return
        body = self.rfile.read(int(length))
        if len(body) != int(length):
            self._respond(400)
            return
        try:
            request = _request_json(body)
        except (ValueError, RecursionError):
            status, payload = 400, _error(None, -32700, 'Parse error')
        else:
            status, payload = _dispatch(request, self.server.catalog, self.server.scopes)
        self._respond(status, payload)


class _Server(ThreadingMixIn, HTTPServer):
    daemon_threads = True

    def __init__(self, address, token_digest, scopes, tls_context, allowed_hosts, catalog, request_seconds):
        self.address_family = socket.AF_INET6 if ':' in address[0] else socket.AF_INET
        self.token_digest = token_digest
        self.scopes = scopes
        self.tls_context = tls_context
        self.catalog = catalog
        self.slots = BoundedSemaphore(MAX_CONNECTIONS)
        self.request_seconds = request_seconds
        self.request_hosts = frozenset()
        super().__init__(address, _Handler)
        port = self.server_address[1]
        self.request_hosts = frozenset(allowed_hosts | {f'{host}:{port}' for host in allowed_hosts})

    def server_bind(self):
        # HTTPServer normally does a reverse DNS lookup on the bind address.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        connection = request

        def expire():
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

        timer = Timer(self.request_seconds, expire)
        timer.daemon = True
        timer.start()
        try:
            connection.settimeout(self.request_seconds)
            if self.tls_context:
                connection = self.tls_context.wrap_socket(connection, server_side=True, do_handshake_on_connect=False)
                connection.do_handshake()
            self.finish_request(connection, address)
        except OSError:
            pass
        finally:
            timer.cancel()
            self.shutdown_request(connection)
            self.slots.release()

    def handle_error(self, request, client_address):
        # Never log a request line, headers, token, origin, or catalog query.
        pass


def create_server(host='127.0.0.1', port=0, *, token, scopes,
                  tls_context=None, allowed_hosts=(), request_seconds=REQUEST_SECONDS):
    """Build a bounded server. The caller supplies its private credential and scopes."""
    if not isinstance(token, str) or not TOKEN_FORMAT.fullmatch(token):
        raise ValueError('Configure a private 32–256 character URL-safe bearer token')
    scopes = frozenset(scopes)
    if not scopes or not scopes <= SCOPES:
        raise ValueError('Configure at least one supported MCP scope')
    if not isinstance(host, str) or '%' in host:
        raise ValueError('Use a literal bind address')
    address = ipaddress.ip_address('127.0.0.1' if host == 'localhost' else host)
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError('Invalid TCP port')
    hosts = {_host_label(value) for value in allowed_hosts}
    if not address.is_loopback and (tls_context is None or not hosts):
        raise ValueError('Nonloopback MCP requires TLS and an explicit allowed host')
    if address.is_loopback:
        hosts.update({_host_label(str(address)), 'localhost'})
    if tls_context is not None:
        if tls_context.protocol != ssl.PROTOCOL_TLS_SERVER:
            raise ValueError('Configure a server TLS context')
        tls_context.minimum_version = max(ssl.TLSVersion.TLSv1_2, tls_context.minimum_version)
    if not isinstance(request_seconds, (int, float)) or not 0 < request_seconds <= REQUEST_SECONDS:
        raise ValueError('Invalid request deadline')
    digest = hashlib.sha256(token.encode('ascii')).digest()
    return _Server((str(address), port), digest, scopes, tls_context, hosts, _safe_catalog(), request_seconds)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--allowed-host', action='append', default=[])
    parser.add_argument('--tls-cert')
    parser.add_argument('--tls-key')
    args = parser.parse_args()
    if bool(args.tls_cert) != bool(args.tls_key):
        parser.error('Configure both a TLS certificate and private key')
    tls = None
    if args.tls_cert:
        try:
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain(args.tls_cert, args.tls_key)
        except (ValueError, OSError):
            parser.error('Unable to load the configured TLS credentials')
    scopes = os.environ.get('GAIE_MCP_SCOPES', '').split()
    try:
        server = create_server(args.host, args.port, token=os.environ.get('GAIE_MCP_BEARER_TOKEN'),
                               scopes=scopes, tls_context=tls, allowed_hosts=args.allowed_host)
    except (ValueError, OSError) as error:
        parser.exit(2, f'Unable to start the MCP server: {error}\n')
    try:
        with server:
            server.serve_forever()
    except KeyboardInterrupt:
        return


if __name__ == '__main__':
    main()
