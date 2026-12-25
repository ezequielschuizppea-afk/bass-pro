"""Serve the built Bass Pro editor on loopback, optionally opening the browser."""
import argparse
import json
import multiprocessing
import socket
import sys
import threading
import webbrowser
from urllib.error import URLError
from urllib.request import urlopen
from werkzeug.serving import make_server

from backend.server import DIST, app

HOST = '127.0.0.1'
PORT = 5180


def running(url):
    try:
        with urlopen(url + '/api/health', timeout=1) as response:
            return json.load(response).get('service') == 'Bass Pro'
    except (URLError, TimeoutError, ValueError, OSError, AttributeError):
        return False


def _pick_port(host, preferred):
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind((host, preferred))
            return preferred
    except OSError:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind((host, 0))
            return probe.getsockname()[1]


def _lan_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(('8.8.8.8', 80))
            return s.getsockname()[0]
    except OSError:
        return None


def main():
    multiprocessing.freeze_support()
    frozen = bool(getattr(sys, 'frozen', False))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--open', action='store_true', default=frozen,
                        help='Open the editor in the default browser')
    parser.add_argument('--no-open', action='store_true',
                        help='Do not open the browser automatically')
    parser.add_argument('--lan', action='store_true',
                        help='Listen on all interfaces so phones on the same Wi-Fi can connect')
    parser.add_argument('--port', type=int, default=PORT, help='Port to bind (default 5180)')
    args = parser.parse_args()
    should_open = args.open and not args.no_open

    if not (DIST / 'index.html').is_file():
        parser.error('Frontend build not found (frontend/dist/index.html).')

    preferred_url = f'http://127.0.0.1:{args.port}'
    if running(preferred_url):
        print(f'Bass Pro is already running at {preferred_url}', flush=True)
        if should_open:
            webbrowser.open(preferred_url)
        return

    bind_host = '0.0.0.0' if args.lan else HOST
    port = _pick_port(bind_host, args.port)
    url = f'http://127.0.0.1:{port}'
    # Bind the socket first to avoid the old batch file's connection-refused race.
    with make_server(bind_host, port, app, threaded=True) as server:
        print(f'Bass Pro is ready at {url} (Ctrl+C to stop)', flush=True)
        if args.lan:
            ip = _lan_ip()
            if ip:
                print(f'Phone / LAN access: http://{ip}:{port}', flush=True)
        if should_open:
            threading.Timer(0.35, lambda: webbrowser.open(url)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
