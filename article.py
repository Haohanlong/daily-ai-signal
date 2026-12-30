"""读取原文正文。摘要只能基于真实内容，读不到正文的新闻不进日报。"""

import html
import re
from html.parser import HTMLParser

import requests

MIN_BODY = 80          # 少于这么多字符，视为没有正文
MAX_BODY = 1500
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; daily-ai-signal)"}


class _Extractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.description = ""
        self.paragraphs = []
        self._in_p = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta" and (a.get("property") or a.get("name")) in ("og:description", "description"):
            if len(a.get("content") or "") > len(self.description):
                self.description = a["content"]
        elif tag == "p":
            self._in_p = True
            self.paragraphs.append("")

    def handle_endtag(self, tag):
        if tag == "p":
            self._in_p = False

    def handle_data(self, data):
        if self._in_p:
            self.paragraphs[-1] += data


def clean(text: str) -> str:
    """去掉 RSS 摘要里的 HTML 标签和多余空白。"""
    text = re.sub(r"<[^>]*>?", " ", text or "")
    return " ".join(html.unescape(text).split())


def fetch_body(url: str) -> str:
    try:
        resp = requests.get(url, headers=HEADERS, timeout=10)
        resp.raise_for_status()
        if "html" not in resp.headers.get("content-type", ""):
            return ""
        parser = _Extractor()
        parser.feed(resp.text[:500_000])
    except Exception as e:
        print(f"  读取原文失败: {url} ({e})")
        return ""
    # 太短的段落多半是菜单、cookie 提示
    body = " ".join(p.strip() for p in parser.paragraphs if len(p.strip()) > 40)
    return clean(f"{parser.description} {body}")[:MAX_BODY]


def get_body(item: dict) -> str:
    """优先读原文；读不到再用 RSS 自带的摘要。都不够长就返回空字符串。"""
    body = fetch_body(item["url"])
    if len(body) < MIN_BODY:
        body = clean(item.get("summary_raw", ""))
    return body if len(body) >= MIN_BODY else ""
