"""Serve the built Bass Pro editor in a native desktop window (pywebview), browser, or headless."""
import argparse
import ctypes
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


def running(url, edition='studio'):
    try:
        with urlopen(url + '/api/health', timeout=1) as response:
            info = json.load(response)
            return info.get('service') == 'Bass Pro' and info.get('edition', 'studio') == edition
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


def _open_window(url, icon_path=None, title='Bass Pro — 多轨制谱与贝斯编辑器'):
    import webview
    webview.settings['ALLOW_DOWNLOADS'] = True
    webview.settings['OPEN_DEVTOOLS_IN_DEBUG'] = False
    win = webview.create_window(
        title,
        url,
        width=1440,
        height=900,
        min_size=(960, 620),
        background_color='#101419',
        text_select=True,
    )
    kwargs = {'gui': 'edgechromium'} if sys.platform == 'win32' else {}
    if icon_path and sys.platform == 'win32':
        kwargs['icon'] = str(icon_path)
    webview.start(**kwargs)
    return win


def _notify_lan(lan_url):
    if sys.stdout is not None:
        print(f'Phone / LAN access: {lan_url}', flush=True)
    elif sys.platform == 'win32':
        def show():
            ctypes.windll.user32.MessageBoxW(
                0,
                f'手机与电脑连同一 Wi-Fi 后，在手机 App 输入：\n\n{lan_url}',
                'Bass Pro 手机联机地址',
                0x40,
            )
        threading.Thread(target=show, daemon=True).start()


def main(port_default=PORT, live_title=None):
    multiprocessing.freeze_support()
    frozen = bool(getattr(sys, 'frozen', False))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--open', action='store_true', default=frozen or bool(live_title),
                        help='Open the editor automatically')
    parser.add_argument('--no-open', action='store_true',
                        help='Do not open a window or browser')
    parser.add_argument('--browser', action='store_true',
                        help='Open in the default system browser instead of a native window')
    parser.add_argument('--lan', action='store_true',
                        help='Listen on all interfaces so phones on the same Wi-Fi can connect')
    parser.add_argument('--port', type=int, default=port_default, help='Port to bind (default %(default)s)')
    args = parser.parse_args()
    should_open = args.open and not args.no_open
    use_window = (frozen or live_title) and should_open and not args.browser
    window_args = {'title': live_title} if live_title else {}

    entry = 'live.html' if live_title else 'index.html'
    if not (DIST / entry).is_file():
        parser.error(f'Frontend build not found (frontend/dist/{entry}).')

    preferred_url = f'http://127.0.0.1:{args.port}'
    if running(preferred_url, 'live' if live_title else 'studio'):
        if sys.stdout is not None:
            print(f'Bass Pro is already running at {preferred_url}', flush=True)
        if args.lan:
            ip = _lan_ip()
            if ip:
                _notify_lan(f'http://{ip}:{args.port}')
        if use_window:
            try:
                _open_window(preferred_url, **window_args)
                return
            except Exception:
                webbrowser.open(preferred_url)
        elif should_open:
            webbrowser.open(preferred_url)
        return

    bind_host = '0.0.0.0' if args.lan else HOST
    port = _pick_port(bind_host, args.port)
    url = f'http://127.0.0.1:{port}'
    server = make_server(bind_host, port, app, threaded=True)
    if sys.stdout is not None:
        print(f'Bass Pro is ready at {url} (Ctrl+C to stop)', flush=True)
    if args.lan:
        ip = _lan_ip()
        if ip:
            _notify_lan(f'http://{ip}:{port}')

    if use_window:
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            _open_window(url, **window_args)
        except Exception:
            # Graceful fallback if WebView2 runtime is missing on a target PC
            webbrowser.open(url)
            try:
                t.join()
            except KeyboardInterrupt:
                pass
        finally:
            server.shutdown()
            server.server_close()
    else:
        if should_open:
            threading.Timer(0.35, lambda: webbrowser.open(url)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()


if __name__ == '__main__':
    main()
