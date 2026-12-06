"""手机共享表单的局域网接收端。解析任务写入 SQLite 后再确认接收。"""
import hmac
import ipaddress
import json
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import requests
from playwright.sync_api import Error as BrowserError
from library import BASE, DB, HOSTS, cache_images, collect, init, save, web_url, zhihu_for_library


def lan_address():
    output = subprocess.check_output(['ifconfig'], text=True)
    blocks = re.split(r'(?m)^(?=\w+[\d]+:)', output)
    for block in blocks:
        if not re.match(r'en\d+:', block) or 'status: active' not in block:
            continue
        for addr in re.findall(r'\binet ([\d.]+)', block):
            if any(ipaddress.ip_address(addr) in ipaddress.ip_network(net)
                   for net in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):
                return addr
    raise SystemExit('请先连接家里的 Wi-Fi，再启动手机接收。')


def pairing():
    config = BASE / '手机配对地址.txt'
    hostname = subprocess.check_output(['scutil','--get','LocalHostName'],text=True).strip()
    key = secrets.token_urlsafe(32)
    if config.exists():
        old = config.read_text().strip().rsplit('/',1)[-1]
        if re.fullmatch(r'[\w-]{43}',old):
            key = old
    with os.fdopen(os.open(config,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600),'w') as f:
        f.write(f'http://{hostname}.local:8732/share/{key}\n')
    return key


def parse_pending(db_path, ready):
    while True:
        ready.clear()
        with closing(sqlite3.connect(db_path,timeout=20)) as db:
            row = db.execute('SELECT url FROM phone_pending ORDER BY rowid LIMIT 1').fetchone()
            if row:
                url = row[0]
                # Ordinary webpages remain bookmarks. Only the four existing adapters fetch from the LAN entry.
                obj = dict(platform='link',id=url,url=url,title=url,author='',body='',images=[])
                if any(urlsplit(url).hostname in hosts for hosts in HOSTS.values()):
                    try:
                        obj = zhihu_for_library(url) if urlsplit(url).hostname in HOSTS["zhihu"] else collect(url)
                    except (ValueError,requests.RequestException,BrowserError) as exc:
                        print('手机收藏保留原链接：'+type(exc).__name__,file=sys.stderr)
                with db:
                    save(db,obj,url)
                    db.execute('DELETE FROM phone_pending WHERE url=?',(url,))
                with db:
                    cache_images(db,obj['images'])
                continue
        ready.wait()


class Receiver(BaseHTTPRequestHandler):
    def log_request(self, code='-', size='-'):
        pass  # Pairing credentials are part of the request path.

    def setup(self):
        super().setup()
        self.connection.settimeout(12)

    def reply(self,status,message):
        data=message.encode()
        self.send_response(status)
        self.send_header('Content-Type','text/plain; charset=utf-8')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if not hmac.compare_digest(self.path.encode(),self.server.route.encode()) or self.headers.get('Origin'):
            return self.reply(403,'配对地址无效')
        if self.headers.get_content_type()!='application/json':
            return self.reply(415,'需使用拾页快捷指令')
        try:
            length=int(self.headers.get('Content-Length',0))
            if not 0<length<=24000:
                raise ValueError('未收到有效链接')
            data=json.loads(self.rfile.read(length))
            url=web_url(data.get('text','').strip() if isinstance(data,dict) and isinstance(data.get('text'),str) else '')
        except (ValueError,UnicodeError):
            return self.reply(400,'没有收到网址，请分享作品链接')
        with closing(sqlite3.connect(self.server.db_path,timeout=20)) as db,db:
            db.execute('INSERT OR IGNORE INTO phone_pending(url) VALUES(?)',(url,))
        self.server.ready.set()
        self.reply(202,'拾页已接收，Mac 将处理这条链接。')


def serve(host,port,key,db_path):
    with closing(sqlite3.connect(db_path)) as db,db:
        init(db)
        db.execute('CREATE TABLE IF NOT EXISTS phone_pending(url TEXT PRIMARY KEY)')
    server=ThreadingHTTPServer((host,port),Receiver)
    server.route='/share/'+key
    server.db_path=db_path
    server.ready=threading.Event()
    threading.Thread(target=parse_pending,args=(db_path,server.ready),daemon=True).start()
    print(f'手机接收已开启（{host}:{port}）',flush=True)
    server.serve_forever()


if __name__=='__main__':
    serve(lan_address(),8732,pairing(),DB)
