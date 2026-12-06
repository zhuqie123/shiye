"""本地收藏四个平台的作品。每个参数可以是链接或一整段分享文案。"""
import argparse
import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup
from playwright.sync_api import Error as BrowserError, sync_playwright

BASE = Path(__file__).resolve().parent
MOBILE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
          "AppleWebKit/605.1.15 Version/17.0 Mobile/15E148 Safari/604.1")
DOM = (BASE / "clipper/extract.js").read_text()
HOSTS = {
    "xiaohongshu": {"xhslink.cn", "xhslink.com", "www.xiaohongshu.com", "xiaohongshu.com"},
    "bilibili": {"b23.tv", "www.bilibili.com", "m.bilibili.com"},
    "zhihu": {"www.zhihu.com", "zhuanlan.zhihu.com"},
    "douyin": {"v.douyin.com", "www.douyin.com", "www.iesdouyin.com"},
}


def failure(exc):
    if isinstance(exc, BrowserError):
        net = re.search(r"net::ERR_[A-Z_]+", str(exc))
        if net:
            return "浏览器网络错误 " + net[0]
        return "浏览器加载超时" if "Timeout" in str(exc) else "Chrome 加载失败：" + type(exc).__name__
    if isinstance(exc, requests.RequestException):
        return "HTTP 请求失败：" + type(exc).__name__
    return str(exc)


def share(text):
    for match in re.finditer(r"https?://[^\s<>，。；！？【】（）]+", text):
        url = match[0].rstrip(".,;!)")
        for platform, hosts in HOSTS.items():
            if urlsplit(url).hostname in hosts:
                return platform, url
    raise ValueError("没有找到支持的平台链接")


def state(html, name):
    for script in BeautifulSoup(html, "html.parser").find_all("script"):
        m = re.match(r"\s*(?:window\.)?" + re.escape(name) + r"\s*=\s*", script.string or "")
        if m:
            raw = script.string[m.end():].strip().rstrip(";")
            # 小红书的对象允许 undefined。保留引号内的原文。
            raw = re.sub(r'("(?:\\.|[^"\\])*")|\bundefined\b', lambda m: m[1] or "null", raw)
            return json.loads(raw)
    return {}


def record(platform, ident, url, title, body, author, images):
    return dict(platform=platform, id=ident, url=url, title=title, body=body,
                author=author, images=list(dict.fromkeys(images)))


def zhihu_identity(url):
    parts = urlsplit(url)
    if parts.hostname not in HOSTS["zhihu"]:
        return None
    match = re.fullmatch(r"/(?:question/\d+/)?answer/(\d+)/?", parts.path)
    if match:
        return "answer:" + match[1]
    question = re.fullmatch(r"/question/(\d+)/?", parts.path)
    if question:
        return "question:" + question[1]
    match = re.fullmatch(r"/p/(\d+)/?", parts.path)
    return "article:" + match[1] if match else None


def zhihu_for_library(url):
    identity = zhihu_identity(url)
    if not identity:
        raise ValueError("请分享具体的知乎问题、回答或专栏文章")
    try:
        return collect(url)
    except (ValueError, BrowserError, requests.RequestException) as exc:
        return dict(platform="link", id=url, url=url, title="知乎" +
                    {"answer":"回答", "question":"问题", "article":"文章"}[identity.split(":")[0]] + " · 待补全文",
                    body="", author="", images=[], capture_error=failure(exc))


def rendered(url):
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        page = browser.new_page(locale="zh-CN")
        response = page.goto(url, wait_until="commit", timeout=25000)
        if response and response.status >= 400:
            raise ValueError(f"Chrome 收到 HTTP {response.status}")
        try:
            result = page.wait_for_function(DOM, timeout=18000, polling=500).json_value()
            expected = zhihu_identity(url)
            if expected and (zhihu_identity(result["url"]) != expected or result["id"] != expected.split(":")[1]):
                raise ValueError("页面跳转到了其他作品，未保存正文")
            return result
        except BrowserError as exc:
            raise ValueError("Chrome 未读到所需的作品正文或封面") from exc


def douyin_record(item, ident, url):
    if str(item.get("aweme_id")) != ident:
        return None
    author = (item.get("author") or {}).get("nickname", "")
    video = item.get("video") or {}
    covers = (video.get("cover") or {}).get("url_list") or []
    caption = item.get("desc") or ""
    if not author or not covers:
        return None
    title = item.get("item_title") or caption or f"{author}的作品 {ident}"
    result = record("douyin", ident, url, title, caption, author, covers[:1])
    result["duration_ms"] = item.get("duration") or video.get("duration")
    return result


def douyin_player(ident, url):
    # 让官方嵌入播放器自行加载，只读取该作品的元数据。
    with sync_playwright() as p:
        page = p.chromium.launch(channel="chrome").new_page()
        def is_detail(response):
            addr = urlsplit(response.url)
            return addr.hostname == "www.douyin.com" and addr.path == "/aweme/v1/web/aweme/detail/"

        with page.expect_response(is_detail, timeout=20000) as detail:
            page.goto(f"https://open.douyin.com/player/video?vid={ident}",
                      wait_until="commit", timeout=20000)
        if detail.value.ok:
            return douyin_record(detail.value.json().get("aweme_detail") or {}, ident, url)
        return None


def collect(text):
    platform, url = share(text)
    with requests.Session() as session:
        session.headers["User-Agent"] = MOBILE
        if platform == "zhihu":
            if not zhihu_identity(url):
                raise ValueError("请分享具体的知乎问题、回答或专栏文章")
            return rendered(url)
        if platform == "bilibili":
            if urlsplit(url).hostname == "b23.tv":
                url = session.get(url, timeout=15).url
            match = re.search(r"/video/(BV[A-Za-z0-9]+)(?:/|$)", urlsplit(url).path)
            if not match:
                raise ValueError("需要 B 站视频链接")
            bid = match[1]
            url = f"https://www.bilibili.com/video/{bid}/"
            response = session.get("https://api.bilibili.com/x/web-interface/view",
                                   params={"bvid": bid}, timeout=15)
            if response.ok and "json" in response.headers.get("Content-Type", ""):
                payload = response.json()
                video = payload.get("data") or {}
                if payload.get("code") == 0 and video.get("bvid") == bid and video.get("title") and video.get("pic"):
                    return record(platform, bid, url, video["title"], video.get("desc", ""),
                                  video["owner"]["name"], [video["pic"]])
            return rendered(url)

        direct = re.fullmatch(r"/video/(\d+)/?", urlsplit(url).path)
        if platform == "douyin" and direct:
            url = f"https://www.iesdouyin.com/share/video/{direct[1]}/"
        response = session.get(url, timeout=20)
        if urlsplit(response.url).hostname not in HOSTS[platform]:
            raise ValueError("分享链接未跳转到该平台的作品页")
        path = urlsplit(response.url).path
        if platform == "xiaohongshu":
            match = re.search(r"/(?:explore|item)/([a-f0-9]+)(?:/|$)", path)
            if not match:
                raise ValueError(f"分享链接未打开笔记（{path[:50]}）")
            initial = state(response.text, "__INITIAL_STATE__")
            note = initial.get("noteData", {}).get("data", {}).get("noteData") or {}
            if not note:
                detail = initial.get("note", {}).get("noteDetailMap", {}).get(match[1]) or {}
                note = detail.get("note") or {}
            media = [im.get("url") or im.get("urlDefault") for im in note.get("imageList", [])]
            media = [u for u in media if u and u.startswith(("http://", "https://"))]
            if note.get("noteId") == match[1] and (note.get("desc") or note.get("title")) and media:
                user = note.get("user") or {}
                return record(platform, match[1], url, note.get("title", ""), note.get("desc", ""),
                              user.get("nickName") or user.get("nickname", ""), media)
            return rendered(response.url)

        match = re.search(r"/(?:video|note)/(\d+)(?:/|$)", path)
        if not match:
            raise ValueError("需要抖音具体作品链接")
        ident = match[1]
        canonical = f"https://www.douyin.com/{'note' if '/note/' in path else 'video'}/{ident}"
        loaders = state(response.text, "_ROUTER_DATA").get("loaderData", {})
        for loader in loaders.values():
            info = (loader or {}).get("videoInfoRes") or {}
            for item in info.get("item_list") or []:
                entry = douyin_record(item, ident, canonical)
                if entry:
                    return entry
        if "/video/" in canonical:
            entry = None
            try:
                entry = douyin_player(ident, canonical)
            except (BrowserError, json.JSONDecodeError) as exc:
                player_error = failure(exc)
            else:
                player_error = "播放器没有返回匹配的作品元数据"
            if entry:
                return entry
            try:
                return rendered(canonical)
            except (BrowserError, ValueError) as exc:
                raise ValueError(f"官方播放器：{player_error}；作品页：{failure(exc)}") from exc
        return rendered(canonical)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("links", nargs="+")
    parser.add_argument("--out", type=Path, default=BASE / "inbox")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    failed = False
    for i, link in enumerate(args.links, 1):
        try:
            item = collect(link)
            dest = args.out / f"{item['platform']}-{item['id']}.json"
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=args.out, delete=False) as tmp:
                json.dump(item, tmp, ensure_ascii=False, indent=2)
            Path(tmp.name).replace(dest)
            print(f"[{i}] 已收藏 {item['title'][:65]} | 正文 {len(item['body'])} 字符 | 图片 {len(item['images'])} | {dest}")
        except (requests.RequestException, BrowserError, ValueError) as exc:
            print(f"[{i}] 未收藏：{failure(exc)}")
            failed = True
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
