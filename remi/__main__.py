import argparse
import ipaddress
import os
from pathlib import Path
import threading
import webbrowser

from werkzeug.serving import make_server

from .web import create_app


def default_data_dir():
    base = Path(os.environ.get('LOCALAPPDATA', Path.home()))
    current = base / 'Remi'
    legacy = base / 'NoteMoney'
    if not (current / 'ledger.nm').is_file() and (legacy / 'ledger.nm').is_file():
        return legacy
    return current


def main():
    parser = argparse.ArgumentParser(description='知余（Remi）本地记账服务')
    parser.add_argument('--host', default='127.0.0.1', help='监听地址。局域网请指定网卡的 IP')
    parser.add_argument('--port', type=int, default=8737)
    parser.add_argument('--data-dir', type=Path, help='账本数据目录')
    parser.add_argument('--cert', type=Path)
    parser.add_argument('--key', type=Path)
    parser.add_argument('--open', action='store_true', help='启动后自动打开浏览器')
    args = parser.parse_args()
    try:
        address = ipaddress.ip_address(args.host)
    except ValueError:
        parser.error('请使用具体 IPv4 或 IPv6 地址')
    if address.is_unspecified or address.is_multicast or not (address.is_loopback or address.is_private):
        parser.error('请指定本机回环或局域网网卡的 IP')
    if bool(args.cert) != bool(args.key) or not address.is_loopback and not (args.cert and args.key):
        parser.error('局域网监听需要 HTTPS，请同时提供 --cert 和 --key')
    if not 0 <= args.port <= 65535:
        parser.error('端口须为 0 至 65535 之间的整数')
    tls = (str(args.cert), str(args.key)) if args.cert else None
    host = f'[{args.host}]' if address.version == 6 else args.host
    app = create_app(args.data_dir or default_data_dir(), hosts=[host] if not address.is_loopback else [host, 'localhost'])
    server = make_server(args.host, args.port, app, ssl_context=tls, threaded=True)
    url = f'{"https" if tls else "http"}://{host}:{server.server_port}/'
    print(f'知余（Remi） · {url}', flush=True)
    if args.open:
        browser = threading.Thread(target=webbrowser.open, args=(url,))
        browser.daemon = True
        browser.start()
    try:
        server.serve_forever()
    finally:
        server.server_close()
        app.extensions['vault'].close()


if __name__ == '__main__':
    main()
