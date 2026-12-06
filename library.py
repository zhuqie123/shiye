"""个人收藏库，仅监听本机回环地址。"""
import argparse
import hashlib
import json
import re
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup
from playwright.sync_api import Error as BrowserError
from collect import BASE, HOSTS, collect, failure, zhihu_identity, zhihu_for_library

DB = BASE / 'library.sqlite3'
SITE = BASE / 'web'


def web_url(value):
    if not isinstance(value, str) or len(value) > 12000:
        raise ValueError('链接格式不正确')
    parts = urlsplit(value)
    if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.password:
        raise ValueError('请输入完整的网页链接')
    return value


def webpage(url):
    with requests.get(url, stream=True, timeout=12, headers={'User-Agent':'PersonalReadingLibrary/1.0'}) as response:
        response.raise_for_status()
        if 'html' not in response.headers.get('Content-Type',''):
            raise ValueError('链接没有返回 HTML，可选择仅存链接')
        raw = bytearray()
        for chunk in response.iter_content(65536):
            raw.extend(chunk)
            if len(raw)>5_000_000:
                raise ValueError('网页超过 5 MB，可使用浏览器剪藏')
        soup = BeautifulSoup(bytes(raw),'html.parser')
        body = soup.select_one('#js_content, article, [itemprop="articleBody"], main')
        if not body:
            raise ValueError('未找到文章正文，可用浏览器扩展剪藏或仅存链接')
        title = soup.select_one('#activity-name, h1') or soup.title
        for el in body.select('script,style,nav,aside,footer,form,button'):
            el.decompose()
        text = body.get_text('\n', strip=True)
        if not text:
            raise ValueError('文章正文为空')
        return dict(platform='web',id=url,url=url,title=title.get_text(strip=True) if title else url,
                    body=text,author='',images=[])

def save(db, obj, source=None):
    if not isinstance(obj, dict):
        raise ValueError('请选择收藏记录 JSON')
    for field in ('platform', 'id', 'title', 'body', 'author'):
        if not isinstance(obj.get(field), str):
            raise ValueError('收藏记录缺少字段 ' + field)
    link = web_url(obj.get('url'))
    platform = obj['platform']
    if platform not in {*HOSTS, 'web', 'link'} or not obj['id']:
        raise ValueError('未知来源或缺少作品编号')
    images = obj.get('images')
    if not isinstance(images, list) or len(images) > 500:
        raise ValueError('图片列表无效')
    for image in images:
        web_url(image)
    key = platform + ':' + obj['id']
    if platform in ('web', 'link'):
        key = 'url:' + link
    identity = zhihu_identity(link)
    if platform == 'zhihu':
        if not identity or identity.split(':')[1] != obj['id'] or not (obj['body'].strip() or (identity.startswith('question:') and obj.get('kind') == 'question' and obj['title'].strip())):
            raise ValueError('知乎正文为空或作品编号与链接不符')
    if identity and platform in ('link','zhihu'):
        key = 'zhihu:' + identity
        # Older bookmarks may have tracking parameters or the original untyped ID.
        # Serialize identity lookup and upsert across the phone and desktop processes.
        if not db.in_transaction:
            db.execute('BEGIN IMMEDIATE')
        legacy = db.execute("SELECT id,url FROM cards WHERE id=? OR url LIKE '%zhihu.com/%' ORDER BY id=? DESC", (key,key))
        for old_id, old_url in legacy:
            if zhihu_identity(old_url) == identity:
                key = old_id
                break
    # Upgrade a link saved earlier without losing its folder, tags or notes.
    old = db.execute('SELECT id, payload FROM cards WHERE id=? OR url IN (?,?) ORDER BY id=? DESC LIMIT 1',
                     (key, link, source or link, key)).fetchone()
    if old:
        key = old[0]
        if platform == 'link':
            previous = json.loads(old[1])
            if previous['platform'] != 'link' or not obj.get('capture_error'):
                return key
            if obj['title'].endswith(' · 待补全文') and previous['title'] != previous['url']:
                obj = dict(obj, title=previous['title'])
    db.execute('''INSERT INTO cards(id,url,payload) VALUES(?,?,?) ON CONFLICT(id)
                  DO UPDATE SET url=excluded.url,payload=excluded.payload''',
               (key, link, json.dumps(obj, ensure_ascii=False)))
    return key


def init(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS cards(id TEXT PRIMARY KEY,url TEXT NOT NULL,payload TEXT NOT NULL,
      folder TEXT DEFAULT '', tags TEXT DEFAULT '', starred INTEGER DEFAULT 0, archived INTEGER DEFAULT 0,
      is_read INTEGER DEFAULT 0, created TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY, card TEXT NOT NULL, quote TEXT NOT NULL,
      start INTEGER NOT NULL, comment TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS media(id TEXT PRIMARY KEY,type TEXT NOT NULL,data BLOB NOT NULL);
    """)
    for path in sorted((BASE / 'inbox').glob('*.json'), key=lambda p: p.stat().st_mtime):
        obj = json.loads(path.read_text())
        if not db.execute('SELECT 1 FROM cards WHERE id=? OR url=?',
                          (obj['platform'] + ':' + obj['id'], obj['url'])).fetchone():
            save(db, obj)


def media_key(url):
    return hashlib.sha256(url.encode()).hexdigest()


def browser_image(mime, data):
    if mime != 'image/heif' or sys.platform != 'darwin':
        return mime, data
    with TemporaryDirectory() as directory:
        source = Path(directory) / 'source.heif'
        output = Path(directory) / 'preview.jpg'
        source.write_bytes(data)
        subprocess.run(['/usr/bin/sips', '-s', 'format', 'jpeg', str(source), '--out', str(output)],
                       check=True, capture_output=True, timeout=15)
        return 'image/jpeg', output.read_bytes()


def cache_images(db, urls):
    for url in urls:
        host = urlsplit(url).hostname or ''
        if not any(host.endswith('.' + suffix) for suffix in ('hdslb.com','xhscdn.com','douyinpic.com','zhimg.com')):
            continue
        key = media_key(url)
        if db.execute('SELECT 1 FROM media WHERE id=?', (key,)).fetchone():
            continue
        try:
            with requests.get(url, timeout=6, stream=True, allow_redirects=False) as r:
                mime = r.headers.get('content-type','').split(';')[0]
                if r.status_code != 200 or mime not in ('image/jpeg','image/png','image/webp','image/heif','image/avif','image/gif'):
                    continue
                data = bytearray()
                for chunk in r.iter_content(65536):
                    data.extend(chunk)
                    if len(data) > 12 * 1024 * 1024:
                        break
                else:
                    if data:
                        mime, data = browser_image(mime, data)
                        db.execute('INSERT OR IGNORE INTO media VALUES(?,?,?)', (key,mime,data))
        except (requests.RequestException, subprocess.SubprocessError) as exc:
            print('图片未缓存：' + failure(exc), file=sys.stderr)


def cards(db):
    db.row_factory = sqlite3.Row
    cached = {r[0] for r in db.execute('SELECT id FROM media')}
    notes = {}
    for row in db.execute('SELECT * FROM notes ORDER BY id'):
        notes.setdefault(row['card'], []).append(dict(row))
    result = []
    for row in db.execute('SELECT * FROM cards ORDER BY created DESC, rowid DESC'):
        card = dict(row)
        doc = json.loads(card.pop('payload'))
        card['record'] = doc
        card['notes'] = notes.get(card['id'], [])
        card['media'] = ['/media/' + media_key(u) if media_key(u) in cached else u for u in doc['images']]
        result.append(card)
    return result


class App(BaseHTTPRequestHandler):
    def reply(self, code, data, kind='application/json; charset=utf-8'):
        if isinstance(data, (list, dict)):
            data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(data)

    def local(self):
        return self.headers.get('Host') in [f'{h}:{self.server.server_port}' for h in ('127.0.0.1','localhost')]

    def do_GET(self):
        if not self.local():
            return self.reply(403, {})
        with closing(sqlite3.connect(DB)) as db:
            if self.path == '/api/cards':
                return self.reply(200, cards(db))
            if re.fullmatch('/media/[a-f0-9]{64}', self.path):
                row = db.execute('SELECT type,data FROM media WHERE id=?',(self.path[7:],)).fetchone()
                if row:
                    return self.reply(200,row[1],row[0])
        static = {'/':('index.html','text/html'),'/app.js':('app.js','text/javascript'),'/style.css':('style.css','text/css')}
        if self.path in static:
            name, kind = static[self.path]
            return self.reply(200,(SITE / name).read_bytes(),kind + '; charset=utf-8')
        self.reply(404, {})

    def do_POST(self):
        origin = self.headers.get('Origin')
        extension_import = self.path == '/api/import' and re.fullmatch(r'chrome-extension://[a-p]{32}', origin or '')
        if not self.local() or (origin and origin != 'http://' + self.headers['Host'] and not extension_import):
            return self.reply(403, {})
        if self.headers.get_content_type() != 'application/json':
            return self.reply(415, {})
        try:
            size = int(self.headers.get('Content-Length', 0))
            if not 0 < size <= 5_000_000:
                raise ValueError('内容过大或为空')
            data = json.loads(self.rfile.read(size))
            if not isinstance(data,dict):
                raise ValueError('需要 JSON 对象')
            with closing(sqlite3.connect(DB, timeout=20)) as db, db:
                key = self.change(db,data)
            self.reply(200, {'id':key})
        except (ValueError,KeyError,TypeError,requests.RequestException,BrowserError) as exc:
            self.reply(400, {'error':failure(exc)})

    def change(self,db,data):
        if self.path in ('/api/import','/api/save','/api/link'):
            source = None
            if self.path == '/api/import':
                obj = data
            else:
                text = data['text']
                m = re.search(r'https?://[^\s<>，。；！？【】（）]+',text)
                if not m:
                    raise ValueError('未找到网址')
                source = web_url(m[0].rstrip('.,;!)'))
                if self.path == '/api/save':
                    if urlsplit(source).hostname in HOSTS['zhihu']:
                        obj = zhihu_for_library(source)
                    else:
                        obj = collect(text) if any(urlsplit(source).hostname in hosts for hosts in HOSTS.values()) else webpage(source)
                else:
                    obj = dict(platform='link',id=source,url=source,title=source,body='',author='',images=[])
            key = save(db,obj,source)
            db.commit()
            cache_images(db,obj['images'])
            return key
        key = data['id']
        row = db.execute('SELECT payload FROM cards WHERE id=?',(key,)).fetchone()
        if not row:
            raise ValueError('收藏不存在')
        if self.path == '/api/edit':
            field, value = data['field'],data['value']
            if field in ('starred','archived','is_read') and type(value) is bool:
                pass
            elif field in ('tags','folder') and isinstance(value,str) and len(value)<=1000:
                value=value.strip()
            else:
                raise ValueError('整理字段无效')
            db.execute(f'UPDATE cards SET {field}=? WHERE id=?',(value,key))
        elif self.path == '/api/note':
            quote, start, comment = data['quote'], data['start'], data['comment']
            body = json.loads(row[0])['body']
            if not isinstance(comment,str) or not isinstance(quote,str) or not (quote or comment.strip()):
                raise ValueError('请选择正文或填写笔记')
            if type(start) is not int or start<0 or body[start:start+len(quote)]!=quote:
                raise ValueError('正文已更新，请重新选择')
            db.execute('INSERT INTO notes(card,quote,start,comment) VALUES(?,?,?,?)',(key,quote,start,comment))
        else:
            raise ValueError('未知操作')
        return key


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port',type=int,default=8731)
    parser.add_argument('--db',type=Path,default=DB)
    args=parser.parse_args()
    DB=args.db
    with closing(sqlite3.connect(DB)) as db, db:
        init(db)
    ThreadingHTTPServer(('127.0.0.1',args.port),App).serve_forever()
