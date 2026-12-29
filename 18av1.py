# -*- coding: utf-8 -*-
"""
TVBox / Biecuile  ·  多源融合 · 番号/演员/标签/厂商 · 4K/1080P 优先  ·  v7
=========================================================================

本版要保证两件事：**搜得到**，以及**搜到的是高清、可选源**。

哲学推理：

1. 查因（皮尔士）：关键词不是一种东西。`SSIS-001` 是番号（唯一指称），
   `Aoi Tsukasa` 是人名（路由），`Breasts` 是标签（路由），`S1` 是厂商（路由）。
   先分类再分派，比一个 `?s=` 吃下所有情况有效得多。

2. 三级阶梯（波普尔的猜想与反驳）：关键词搜索 → 路由搜索（标签/演员/厂商/番号
   专用路径）→ 榜单兜底 + 本地过滤。每一级都可能被证伪，被证伪就下一级；
   只有三级全空才算真的没有。

3. 相关性先于清晰度，清晰度先于新旧：命中番号 +300、全文命中 +120、分词命中
   +40；同分再看 4K→1080P；再看版本（无码 > 英字 > 正片）。相关但模糊的条目
   留在后面，不挤掉相关且高清的。

4. 亚里士多德的目的因：清晰度是观看的目的，所以它是排序主键之一，
   并在详情阶段被实证——主清单的 RESOLUTION= 说话，标题的 4K 不算数。

5. 罗尔斯：兜底不该伪装成命中。三级兜底回来的条目若与关键词零相关，
   会排在正命中之后，而不是删掉。

6. 同一性以番号为准；同番号跨源合并为一条多线路条目，supjav 的
   FST/ST/VOE 三服务器展开为三条分集，源与清晰度都写在标签里。
"""

from __future__ import annotations

import base64
import json
import random
import re
import time
from html import unescape
from urllib.parse import quote, urljoin, urlsplit

import requests

try:
    from base.spider import Spider as _BaseSpider
except Exception:
    _BaseSpider = object

try:
    from concurrent.futures import ThreadPoolExecutor
except Exception:                                  # noqa: BLE001
    ThreadPoolExecutor = None


# ────────────────────────────── 文法区 ──────────────────────────────

DEFAULT_SOURCES = (
    "https://missav123.com",
    "https://missav.ws",
    "https://missav.live",
    "https://supjav.com",
    "https://www.bestjavporn.com",
)
DEFAULT_LANG = "en"
DEFAULT_MIN_HEIGHT = 720

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

SEED_CLASSES = (
    ("new", "最新上架"), ("release", "近期发行"), ("uncensored-leak", "无码流出"),
    ("english-subtitle", "英文字幕"), ("today-hot", "今日热门"),
    ("weekly-hot", "本周热门"), ("fc2", "FC2"), ("heyzo", "HEYZO"), ("siro", "SIRO"),
)
NAV_SKIP = {"vip", "saved", "playlists", "history", "upload", "contact", "ads",
            "terms", "ranking", "genres", "actresses", "makers", "labels", "site",
            "klive", "clive", "login", "register"}

SEARCH_FILTERS = ("individual", "multiple", "jav", "asiaav",
                  "uncensored-leak", "uncensored", "english-subtitle")
SEARCH_SORTS = ("released_at", "published_at", "saved",
                "today_views", "weekly_views", "monthly_views", "views")
FILTER_LABELS = {"individual": "单体作品", "multiple": "多演员", "jav": "日本AV",
                 "asiaav": "亚洲AV", "uncensored-leak": "无码流出",
                 "uncensored": "无码", "english-subtitle": "英文字幕"}
SORT_LABELS = {"released_at": "发行日期", "published_at": "最近更新", "saved": "收藏数",
               "today_views": "今日浏览", "weekly_views": "本周浏览",
               "monthly_views": "本月浏览", "views": "总浏览"}

MAX_PAGES_QUICK = 1
MAX_PAGES_FULL = 2
MAX_MERGED = 120
MAX_PROBES = 10
SITE_PAGE_LIMIT = 2000
ALIVE_TTL = 600.0

HINT_4K = re.compile(r"\b(4k|2160p?|uhd)\b|/2160p?/", re.I)
HINT_1080 = re.compile(r"\b(1080p?|fhd)\b|/1080p?/", re.I)
HINT_720 = re.compile(r"\b(720p?)\b|/720p?/", re.I)
RES_RE = re.compile(r"RESOLUTION=\d+x(?P<h>\d+)", re.I)

IMG_TAG_RE = re.compile(r"<img\b[^>]*>", re.I)
COVER_RE = re.compile(
    r"https?://[^/\s\"']+/(?P<slug>[A-Za-z0-9][A-Za-z0-9_\-]*?)/cover[^/\s\"']*\.jpe?g", re.I)
SRC_ATTR_RE = re.compile(r'(?:data-src|data-original|data-lazy-src|src)="(?P<v>[^"]*)"', re.I)
ALT_ATTR_RE = re.compile(r'alt="(?P<v>[^"]*)"', re.I)
TITLE_ATTR_RE = re.compile(r'title="(?P<v>[^"]{1,300})"', re.I)

LINK_CARD_RE = re.compile(
    r'<a\b[^>]*href="(?P<href>[^"]+)"[^>]*>(?P<body>(?:(?!</a>).){0,700}?)</a>', re.S | re.I)
CODE_RE = re.compile(r"\b([A-Z]{2,12}-\d{2,6})\b", re.I)
CODE_FULL_RE = re.compile(r"^[A-Z]{2,12}-\d{2,6}$", re.I)
SLUG_CODE_RE = re.compile(r"(?:^|/)([a-z]{2,12})-(\d{2,6})(?:[/\-?#]|$)", re.I)

VARIANT_RANK = (("uncensored-leak", 0), ("uncensored", 1),
                ("chinese-subtitle", 2), ("english-subtitle", 3))

NAV_RE = re.compile(
    r'<a\b[^>]*href="(?:https?://[^/"]+)?/(?P<path>(?:dm\d+/)?[a-z]{2}/[a-z0-9\-]+(?:/[^"?#]+)?)(?:[?#][^"]*)?"[^>]*>(?P<name>[^<]{1,60})</a>',
    re.I)

H1_RE = re.compile(r"<h1[^>]*>(?P<t>.*?)</h1>", re.S | re.I)
OG_IMG_RE = re.compile(
    r'<meta[^>]+(?:property|name)="og:image"[^>]*content="(?P<p>[^"]+)"'
    r'|<meta[^>]+content="(?P<p2>[^"]+)"[^>]*(?:property|name)="og:image"', re.I)
OG_TITLE_RE = re.compile(r'property="og:title"[^>]*content="(?P<t>[^"]*)"', re.I)
DESC_RE = re.compile(r'<meta[^>]+name="description"[^>]*content="(?P<d>[^"]*)"', re.I)
TIME_RE = re.compile(r'<time[^>]+datetime="(?P<d>\d{4}-\d{2}-\d{2})', re.I)
DUR_RE = re.compile(r'property="og:video:duration"\s+content="(?P<s>\d+)"', re.I)
ACT_RE = re.compile(r'href="[^"]*/(?:[a-z]{2}/)?(?:actresses|category/cast)/(?P<n>[^"?#]+)"[^>]*>(?P<t>[^<]{1,80})</a>', re.I)
GEN_RE = re.compile(r'href="[^"]*/(?:[a-z]{2}/)?(?:genres|tag)/(?P<n>[^"?#]+)"[^>]*>(?P<t>[^<]{1,80})</a>', re.I)
MAKER_RE = re.compile(r'href="[^"]*/(?:[a-z]{2}/)?(?:makers|category/maker)/(?P<n>[^"?#]+)"[^>]*>(?P<t>[^<]{1,80})</a>', re.I)
TAG_RE = re.compile(r"<[^>]+>")

UUID_RE = re.compile(
    r"surrit\.com/(?P<u>[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", re.I)
M3U8_RE = re.compile(r'(?P<u>https?://[^\s"\'<>\\]+?\.m3u8(?:\?[^\s"\'<>\\]*)?)', re.I)
UUID_VARIANTS = (("2160p/video.m3u8", 104), ("playlist.m3u8", 100),
                 ("1080p/video.m3u8", 96), ("720p/video.m3u8", 88),
                 ("master.m3u8", 80))
SERVER_RE = re.compile(r'data-link="(?P<link>[0-9a-zA-Z]+)"[^>]*>(?P<name>[^<]{1,12})<', re.I)
URLPLAY_RE = re.compile(r"urlPlay.*?(?P<u>https.*?\.m3u8)", re.I)
SUPJAV_API = "https://lk1.supremejav.com/supjav.php?c="
URI_ATTR_RE = re.compile(r'URI="([^"]+)"')


# ────────────────────────────── 横切关注点 ──────────────────────────────

def retry(times: int = 3, backoff: float = 0.4, jitter: float = 0.3):
    def deco(fn):
        def wrapper(*args, **kwargs):
            last = None
            for i in range(times):
                try:
                    return fn(*args, **kwargs)
                except Exception as exc:            # noqa: BLE001
                    last = exc
                    time.sleep(backoff * (2 ** i) + random.uniform(0, jitter))
            raise last
        wrapper.__name__ = fn.__name__
        return wrapper
    return deco


def memo(ttl: float = 120.0):
    def deco(fn):
        store: dict = {}

        def wrapper(self, url, *args, **kwargs):
            now = time.time()
            hit = store.get(url)
            if hit and now - hit[0] < ttl:
                return hit[1]
            value = fn(self, url, *args, **kwargs)
            if len(store) > 400:
                store.clear()
            store[url] = (now, value)
            return value
        return wrapper
    return deco


def origin_of(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}" if parts.scheme else ""


class Http:
    __slots__ = ("session",)

    def __init__(self):
        session = requests.Session()
        session.headers.update({
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8",
            "sec-ch-ua": '"Chromium";v="124", "Not-A.Brand";v="99"',
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Windows"',
            "Upgrade-Insecure-Requests": "1",
        })
        self.session = session

    @memo(ttl=120)
    @retry(times=3)
    def get(self, url: str, **kwargs):
        headers = {"Referer": origin_of(url) + "/"}
        headers.update(kwargs.pop("headers", {}) or {})
        resp = self.session.get(url, headers=headers, timeout=kwargs.pop("timeout", 15), **kwargs)
        resp.encoding = resp.apparent_encoding or "utf-8"
        return resp


# ────────────────────────────── 主体 ──────────────────────────────

class Spider(_BaseSpider):

    def getProxyUrl(self):
        fn = getattr(self, 'proxyUrl', None)
        if callable(fn):
            try:
                return fn()
            except Exception:
                pass
        return 'http://127.0.0.1:9978/proxy?do=py&siteKey=' + str(getattr(self, 'siteKey', ''))
    def proxy(self, params):
        res = self.localProxy(params)
        if isinstance(res, (list, tuple)):
            res = list(res)
            if len(res) > 3 and not res[3]:
                res = res[:3]
        return res
    sources: list = list(DEFAULT_SOURCES)
    lang: str = DEFAULT_LANG
    min_height: int = DEFAULT_MIN_HEIGHT
    proxy_base: str = "http://127.0.0.1:9978/proxy?do=py"
    default_sort: str = ""
    default_filter: str = ""
    http: Http
    _alive_at: dict
    _res_cache: dict

    # ── 生命周期 ──

    def init(self, extend: str = ""):
        cfg: dict = {}
        ext = (extend or "").strip()
        if ext.startswith("{"):
            try:
                cfg = json.loads(ext) or {}
            except Exception:                      # noqa: BLE001
                cfg = {}

        raw = cfg.get("sources") or cfg.get("site") or DEFAULT_SOURCES
        if isinstance(raw, str):
            raw = [p for p in re.split(r"[\s,]+", raw) if p]
        sources = []
        for item in raw:
            base = self._norm_base(str(item))
            if base and base not in sources:
                sources.append(base)
        self.sources = sources or list(DEFAULT_SOURCES)

        self.lang = str(cfg.get("lang") or DEFAULT_LANG).strip("/")
        try:
            self.min_height = int(cfg.get("min_height") or DEFAULT_MIN_HEIGHT)
        except (TypeError, ValueError):
            self.min_height = DEFAULT_MIN_HEIGHT
        self.default_sort = str(cfg.get("sort") or "")
        self.default_filter = str(cfg.get("filters") or "")
        self.http = Http()
        self._alive_at = {}
        self._res_cache = {}
        self.proxy_base = self._detect_proxy(cfg.get("proxy"))
        return self

    @staticmethod
    def _norm_base(base: str) -> str:
        base = (base or "").strip().rstrip("/")
        if not base.startswith("http"):
            return ""
        host = urlsplit(base).netloc.lower()
        if "bestjavporn" in host and not host.startswith("www."):
            base = base.replace(host, "www." + host, 1)
        return base

    def _detect_proxy(self, override) -> str:
        if override:
            return str(override)
        try:
            base = self.getProxyUrl()
            if base:
                return base
        except Exception:                          # noqa: BLE001
            pass
        return "http://127.0.0.1:9978/proxy?do=py"

    def getName(self) -> str:
        return "jav-uhd"

    def isVideoFormat(self, url: str) -> bool:
        return ".m3u8" in (url or "").lower() or ".mp4" in (url or "").lower()

    def manualVideoCheck(self) -> bool:
        return False

    @property
    def site(self) -> str:
        return self.sources[0]

    # ── 工具 ──

    @staticmethod
    def _clean(text: str) -> str:
        return re.sub(r"\s+", " ", unescape(TAG_RE.sub("", text or ""))).strip()

    @staticmethod
    def _b64(text: str) -> str:
        return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii")

    @staticmethod
    def _unb64(token: str) -> str:
        token = (token or "").replace(" ", "+")
        pad = "=" * (-len(token) % 4)
        for decoder in (base64.urlsafe_b64decode, base64.b64decode):
            try:
                return decoder(token + pad).decode("utf-8", "ignore")
            except Exception:                      # noqa: BLE001
                continue
        return ""

    def _proxy(self, target: str, ref: str = "") -> str:
        sep = "&" if "?" in self.proxy_base else "?"
        url = f"{self.proxy_base}{sep}url={self._b64(target)}"
        if ref:
            url += f"&ref={self._b64(ref)}"
        return url

    @staticmethod
    def _clamp(pg) -> int:
        try:
            page = int(pg or 1)
        except (TypeError, ValueError):
            page = 1
        return max(1, min(page, SITE_PAGE_LIMIT))

    @staticmethod
    def _ext(extend) -> dict:
        if isinstance(extend, dict):
            return extend
        if isinstance(extend, str) and extend.strip().startswith("{"):
            try:
                return json.loads(extend) or {}
            except Exception:                      # noqa: BLE001
                return {}
        return {}

    @staticmethod
    def _kind(base: str) -> str:
        if "supjav" in base:
            return "supjav"
        return "tube" if "bestjavporn" in base else "missav"

    @staticmethod
    def _host_label(base: str) -> str:
        return urlsplit(base).netloc.lower().replace("www.", "")

    @staticmethod
    def _kw(key: str) -> str:
        raw = unescape(key or "")
        raw = (raw.replace("\\", " ").replace("＋", "+")
                  .replace("　", " ").replace("、", "+"))
        terms = [t.strip() for t in re.split(r"[+\s]+", raw) if t.strip()]
        return "+".join(terms)

    @staticmethod
    def _slugify(key: str) -> str:
        slug = unescape(key or "").strip().lower()
        return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "-", slug).strip("-")

    @staticmethod
    def _is_code(kw: str) -> bool:
        return bool(CODE_FULL_RE.match((kw or "").strip()))

    # ── 分辨率 ──

    @staticmethod
    def _hint(text: str) -> int:
        text = text or ""
        if HINT_4K.search(text):
            return 2160
        if HINT_1080.search(text):
            return 1080
        if HINT_720.search(text):
            return 720
        return 0

    def _probe_res(self, url: str, ref: str = "") -> int:
        if url in self._res_cache:
            return self._res_cache[url]
        height = 0
        try:
            headers = {"Referer": (ref or origin_of(url)) + "/"}
            resp = self.http.get(url, headers=headers, timeout=10)
            if resp.status_code == 200:
                text = resp.text[:60000]
                if "#EXTM3U" in text[:2048]:
                    heights = [int(h) for h in RES_RE.findall(text)]
                    height = max(heights) if heights else self._hint(url)
        except Exception:                          # noqa: BLE001
            height = 0
        self._res_cache[url] = height
        return height

    @staticmethod
    def _res_label(height: int) -> str:
        if height >= 2000:
            return "4K"
        if height >= 1000:
            return "1080P"
        if height >= 700:
            return "720P"
        if height:
            return f"{height}P"
        return "原画"

    # ── 番号 ──

    @staticmethod
    def _code(text: str) -> str:
        text = text or ""
        found = CODE_RE.search(text)
        if found:
            return found.group(1).upper()
        found = SLUG_CODE_RE.search("/" + text.lower())
        if found:
            return f"{found.group(1)}-{found.group(2)}".upper()
        return ""

    @staticmethod
    def _rank(slug: str) -> int:
        for suffix, rank in VARIANT_RANK:
            if slug.endswith(suffix):
                return rank
        return 9

    @staticmethod
    def _relevance(variant: dict, kw: str, tokens: list) -> int:
        text = f"{variant['code']} {variant['title']} {variant['slug']}".lower()
        low = kw.lower()
        score = 0
        if variant["code"] and variant["code"].lower() == low:
            score += 300
        if low and low in text:
            score += 120
        for token in tokens:
            if len(token) > 1 and token.lower() in text:
                score += 40
        return score

    # ── 卡片 ──

    def _cards(self, html: str, base: str):
        seen: set = set()
        for tag in IMG_TAG_RE.finditer(html):
            raw = tag.group(0)
            src = SRC_ATTR_RE.search(raw)
            cover = COVER_RE.search(src.group("v") if src else "") or COVER_RE.search(raw)
            if not cover:
                continue
            slug = cover.group("slug").lower()
            if slug in seen:
                continue
            alt = ALT_ATTR_RE.search(raw)
            seen.add(slug)
            yield self._variant(base, slug, self._clean(alt.group("v")) if alt else "",
                                f"https://fourhoi.com/{slug}/cover-t.jpg",
                                f"{base}/{self.lang}/{slug}")

    def _cards_links(self, html: str, base: str):
        seen: set = set()
        for match in LINK_CARD_RE.finditer(html):
            body = match.group("body")
            if "<img" not in body.lower():
                continue
            href = match.group("href")
            if href.startswith("#") or href.startswith("javascript"):
                continue
            title_m = TITLE_ATTR_RE.search(match.group(0)) or ALT_ATTR_RE.search(body)
            title = self._clean(title_m.group("v")) if title_m else self._clean(body)
            slug = urlsplit(href).path.rstrip("/").rsplit("/", 1)[-1].lower()
            if not slug or slug in seen:
                continue
            code = self._code(title) or self._code(slug)
            if not code:
                continue
            seen.add(slug)
            img = SRC_ATTR_RE.search(body)
            yield self._variant(base, slug, title, img.group("v") if img else "",
                                urljoin(base + "/", href.lstrip("/")))

    def _variant(self, base: str, slug: str, title: str, pic: str, url: str) -> dict:
        code = self._code(slug) or self._code(title) or slug.upper()
        return {"base": base, "slug": slug, "url": url,
                "title": title or slug.upper(),
                "pic": pic or f"https://fourhoi.com/{slug}/cover-t.jpg",
                "code": code, "servers": [],
                "hint": self._hint(f"{slug} {title}"),
                "rank": self._rank(slug)}

    def _alive(self, base: str) -> bool:
        now = time.time()
        stamp = self._alive_at.get(base)
        if stamp and now - stamp[0] < ALIVE_TTL:
            return stamp[1]
        ok = True
        try:
            resp = self.http.get(base + "/", timeout=10)
            if resp.status_code in (403, 404, 410):
                ok = False
            elif resp.status_code == 200 and not resp.text.strip():
                ok = False
        except Exception:                          # noqa: BLE001
            ok = True
        self._alive_at[base] = (now, ok)
        return ok

    # ── 首页 / 分类 ──

    def _nav_classes(self, html: str):
        seen: set = set()
        for match in NAV_RE.finditer(html):
            path = match.group("path").strip("/")
            if path.rsplit("/", 1)[-1].lower() in NAV_SKIP or path in seen:
                continue
            name = self._clean(match.group("name"))
            if not name:
                continue
            seen.add(path)
            yield {"type_id": path, "type_name": name}

    def _query(self, page: int, ext: dict) -> str:
        parts = [f"page={page}"]
        sort = (ext or {}).get("sort") or self.default_sort
        if sort in SEARCH_SORTS:
            parts.append(f"sort={sort}")
        filt = (ext or {}).get("filters") or self.default_filter
        if filt in SEARCH_FILTERS:
            parts.append(f"filters={filt}")
        return "&".join(parts)

    def _cat_url(self, tid: str, pg: int, ext: dict = None) -> str:
        tid = (tid or "new").strip("/")
        base = f"{self.site}/{tid}" if "/" in tid else f"{self.site}/{self.lang}/{tid}"
        return f"{base}?{self._query(pg, ext or {})}"

    def homeContent(self, filter=None) -> dict:
        try:
            html = self.http.get(f"{self.site}/{self.lang}").text
        except Exception:                          # noqa: BLE001
            html = ""
        classes = list(self._nav_classes(html))[:48]
        if not classes:
            classes = [{"type_id": k, "type_name": v} for k, v in SEED_CLASSES]
        filters = {c["type_id"]: [
            {"key": "sort", "name": "排序",
             "value": [{"v": k, "n": SORT_LABELS[k]} for k in SEARCH_SORTS]},
            {"key": "filters", "name": "筛选",
             "value": [{"v": k, "n": FILTER_LABELS[k]} for k in SEARCH_FILTERS]},
        ] for c in classes}
        return {"class": classes, "filters": filters}

    def homeVideoContent(self) -> dict:
        try:
            html = self.http.get(f"{self.site}/{self.lang}").text
        except Exception:                          # noqa: BLE001
            return {"list": []}
        return {"list": [self._public(v) for v in self._cards(html, self.site)]}

    def categoryContent(self, tid: str, pg: str, filter=None, extend=None) -> dict:
        page = self._clamp(pg)
        url = self._cat_url(tid, page, self._ext(extend))
        try:
            html = self.http.get(url).text
        except Exception:                          # noqa: BLE001
            return {"list": [], "page": page, "pagecount": page, "limit": 20, "total": 0}
        items = list(self._cards(html, self.site))
        return {"list": [self._public(v) for v in items], "page": page,
                "pagecount": 9999 if items else page,
                "limit": len(items) or 20, "total": 999999}

    # ── 搜索 URL：三种模式 ──

    def _search_urls(self, base: str, kw: str, page: int, ext: dict, mode: str = "kw"):
        q = self._query(page, ext)
        enc = quote(kw, safe="")
        spaced = quote(kw.replace("+", " "), safe="")
        slug = self._slugify(kw.replace("+", " "))
        kind = self._kind(base)

        if mode == "browse":
            if kind == "supjav":
                yield 100, f"{base}/popular" if page == 1 else f"{base}/page/{page}"
            elif kind == "tube":
                yield 100, f"{base}/" if page == 1 else f"{base}/page/{page}/"
            else:
                yield 100, f"{base}/{self.lang}/new?{q}"
            return

        if mode == "route" and slug:
            if kind == "supjav":
                yield 100, f"{base}/tag/{slug}" if page == 1 else f"{base}/page/{page}"
                yield 90, f"{base}/category/cast/{slug}" if page == 1 else f"{base}/page/{page}"
                yield 80, f"{base}/category/maker/{slug}" if page == 1 else f"{base}/page/{page}"
                yield 70, f"{base}/category/{slug}" if page == 1 else f"{base}/page/{page}"
                yield 60, f"{base}/tag/4k" if page == 1 else f"{base}/page/{page}"
            elif kind == "missav":
                yield 100, f"{base}/{self.lang}/actresses/{spaced}?{q}"
                yield 90, f"{base}/{self.lang}/genres/{spaced}?{q}"
                yield 80, f"{base}/{self.lang}/makers/{spaced}?{q}"
                yield 70, f"{base}/{self.lang}/labels/{spaced}?{q}"
                yield 60, f"{base}/{self.lang}/search/{enc}?{q}"
            else:
                yield 100, f"{base}/?s={spaced}&paged={page}"
            return

        # mode == "kw"
        if kind == "supjav":
            yield 100, (f"{base}/?s={spaced}" if page == 1 else f"{base}/page/{page}?s={spaced}")
            if slug:
                yield 88, f"{base}/tag/{slug}" if page == 1 else f"{base}/page/{page}"
                yield 78, f"{base}/category/cast/{slug}" if page == 1 else f"{base}/page/{page}"
                yield 68, f"{base}/category/maker/{slug}" if page == 1 else f"{base}/page/{page}"
            return

        if kind == "tube":
            yield 100, (f"{base}/search/{spaced}/" if page == 1
                        else f"{base}/search/{spaced}/page/{page}/")
            yield 80, f"{base}/search/{spaced}/?{q}"
            yield 60, f"{base}/?s={spaced}&paged={page}"
            return

        yield 100, f"{base}/{self.lang}/search/{enc}?{q}"
        if self.default_sort or self.default_filter:
            yield 92, f"{base}/{self.lang}/search/{enc}?page={page}"
        yield 84, f"{base}/{self.lang}/search/{enc}"
        yield 76, f"{base}/{self.lang}/search/{spaced}?{q}"
        yield 64, f"{base}/search/{enc}?{q}"
        yield 56, f"{base}/{self.lang}/legacy?keyword={enc}&{q}"

    def _search_source(self, base: str, kw: str, page: int, ext: dict,
                       mode: str = "kw"):
        if not self._alive(base):
            return base, []
        tried: set = set()
        for _, url in sorted(self._search_urls(base, kw, page, ext, mode),
                             key=lambda p: -p[0]):
            if url in tried:
                continue
            tried.add(url)
            try:
                html = self.http.get(url).text
            except Exception:                      # noqa: BLE001
                continue
            items = list(self._cards(html, base)) or list(self._cards_links(html, base))
            if items:
                return base, items
        return base, []

    def _stage(self, kw: str, page: int, ext: dict, mode: str, span: int):
        tasks = [(base, page + off) for off in range(span) for base in self.sources]

        def run(task):
            base, p = task
            try:
                return self._search_source(base, kw, p, ext, mode)
            except Exception:                      # noqa: BLE001
                return base, []

        if ThreadPoolExecutor and len(tasks) > 1:
            try:
                with ThreadPoolExecutor(max_workers=min(10, len(tasks))) as pool:
                    return list(pool.map(run, tasks))
            except Exception:                      # noqa: BLE001
                return [run(t) for t in tasks]
        return [run(t) for t in tasks]

    def searchContent(self, key: str, quick: bool = False, pg: str = "1",
                      extend=None) -> dict:
        kw = self._kw(key)
        page = self._clamp(pg)
        if not kw:
            return {"list": [], "page": page, "pagecount": page, "limit": 20, "total": 0}

        ext = self._ext(extend)
        span = MAX_PAGES_QUICK if quick else MAX_PAGES_FULL
        tokens = [t for t in kw.split("+") if t]

        # 三级阶梯：关键词 → 路由 → 榜单兜底
        stream: list = []
        for mode in ("kw", "route", "browse"):
            results = self._stage(kw, page, ext, mode, span if mode != "browse" else 1)
            for base, items in results:
                for item in items:
                    item["_rel"] = self._relevance(item, kw, tokens)
                    item["_mode"] = mode
                stream.extend(items)
            if stream:
                break

        if not stream:
            return {"list": [], "page": page, "pagecount": page, "limit": 20, "total": 0}

        # 番号同一性合并
        groups: dict = {}
        order: list = []
        for variant in stream:
            code = variant["code"]
            if code not in groups:
                groups[code] = []
                order.append(code)
            key = (variant["base"], variant["slug"])
            if all((v["base"], v["slug"]) != key for v in groups[code]):
                groups[code].append(variant)

        def top_rel(code):
            return max(v["_rel"] for v in groups[code])

        def top_hint(code):
            return max(v["hint"] for v in groups[code])

        positives = [c for c in order if top_rel(c) > 0]
        pool = positives or order
        pool.sort(key=lambda c: (-top_rel(c), -top_hint(c),
                                 min(v["rank"] for v in groups[c])))

        merged = []
        for code in pool[:MAX_MERGED]:
            variants = sorted(groups[code], key=lambda v: (-v["hint"], v["rank"]))
            head = variants[0]
            best = max(v["hint"] for v in variants) or 0
            hosts = len({v["base"] for v in variants})
            remarks = f"{code} · {self._res_label(best)}" if best else code
            if hosts > 1:
                remarks += f" · {hosts}源"
            merged.append({
                "vod_id": self._pack(head["url"], variants),
                "vod_name": head["title"],
                "vod_pic": head["pic"],
                "vod_remarks": remarks,
            })

        return {"list": merged, "page": page, "pagecount": 9999,
                "limit": len(merged), "total": len(merged)}

    # ── 打包 / 解包 ──

    def _pack(self, url: str, variants: list) -> str:
        payload = [{k: v[k] for k in ("base", "slug", "url", "title", "servers", "rank")}
                   for v in variants]
        return f"{url}|{self._b64(json.dumps(payload, ensure_ascii=False))}"

    @staticmethod
    def _unpack(raw: str):
        raw = (raw or "").strip()
        if "|" not in raw:
            return raw, []
        url, token = raw.split("|", 1)
        try:
            pad = "=" * (-len(token) % 4)
            payload = json.loads(base64.urlsafe_b64decode(token + pad).decode("utf-8"))
            return url, payload if isinstance(payload, list) else []
        except Exception:                          # noqa: BLE001
            return raw, []

    @staticmethod
    def _public(variant: dict) -> dict:
        return {"vod_id": variant["url"], "vod_name": variant["title"],
                "vod_pic": variant["pic"], "vod_remarks": variant["code"]}

    # ── 详情 ──

    def _servers(self, html: str) -> list:
        return [{"name": self._clean(m.group("name")) or "SRV", "link": m.group("link")}
                for m in SERVER_RE.finditer(html)]

    def detailContent(self, ids) -> dict:
        raw = ids[0] if isinstance(ids, (list, tuple)) else ids
        page, variants = self._unpack(raw)
        html = self.http.get(page).text

        head = H1_RE.search(html)
        name = self._clean(head.group("t")) if head else ""
        if not name:
            og = OG_TITLE_RE.search(html)
            name = self._clean(og.group("t")) if og else ""
        if not name:
            name = urlsplit(page).path.rstrip("/").rsplit("/", 1)[-1].upper()

        pic_m = OG_IMG_RE.search(html)
        pic = (pic_m.group("p") or pic_m.group("p2") or "") if pic_m else ""
        desc_m = DESC_RE.search(html)
        desc = self._clean(desc_m.group("d")) if desc_m else ""

        actresses = [self._clean(m.group("t")) for m in ACT_RE.finditer(html)][:12]
        genres = [self._clean(m.group("t")) for m in GEN_RE.finditer(html)][:12]
        makers = [self._clean(m.group("t")) for m in MAKER_RE.finditer(html)][:6]

        date_m = TIME_RE.search(html)
        date = date_m.group("d") if date_m else ""
        dur_m = DUR_RE.search(html)
        duration = ""
        if dur_m:
            total = int(dur_m.group("s"))
            duration = f"{total // 3600}:{total % 3600 // 60:02d}:{total % 60:02d}"

        if not variants:
            base = origin_of(page)
            variants = [{"base": base,
                         "slug": urlsplit(page).path.rstrip("/").rsplit("/", 1)[-1],
                         "url": page, "title": name, "servers": [], "rank": 9}]

        probes = 0
        for variant in variants:
            if self._kind(variant["base"]) == "supjav" and not variant.get("servers"):
                try:
                    variant["servers"] = self._servers(self.http.get(variant["url"]).text)
                except Exception:                  # noqa: BLE001
                    variant["servers"] = []
            if probes < MAX_PROBES:
                probes += 1
                variant["height"] = self._probe_res(variant["url"], variant["base"])
            else:
                variant["height"] = variant.get("hint") or 0

        ceiling = max([v.get("height") or 0 for v in variants] + [0])

        by_host: dict = {}
        for variant in variants:
            by_host.setdefault(variant["base"], []).append(variant)

        froms, urls = [], []
        for base, group in by_host.items():
            group.sort(key=lambda v: (-(v.get("height") or 0), v["rank"]))
            episodes = []
            for variant in group:
                height = variant.get("height") or 0
                if ceiling >= self.min_height and height and height < self.min_height:
                    continue
                label = self._res_label(height)
                if variant.get("servers"):
                    for server in variant["servers"][:4]:
                        episodes.append(f"{label}·{server['name']}${variant['url']}|sv={server['link']}")
                else:
                    episodes.append(f"{label}${variant['url']}")
            if not episodes:
                continue
            best = max((v.get("height") or 0) for v in group)
            froms.append(f"{self._host_label(base)}[{self._res_label(best)}]")
            urls.append("#".join(episodes))

        if not froms:
            froms, urls = ["默认"], [f"原画${page}"]

        return {"list": [{
            "vod_id": raw,
            "vod_name": name,
            "vod_pic": pic or (variants[0].get("pic") or ""),
            "vod_content": desc or name,
            "vod_year": date[:4],
            "vod_area": "日本",
            "vod_actor": " / ".join(dict.fromkeys(actresses)),
            "vod_director": " / ".join(dict.fromkeys(makers or genres)),
            "vod_remarks": duration or date,
            "vod_play_from": "$$$".join(froms),
            "vod_play_url": "$$$".join(urls),
        }]}

    # ── 播放 ──

    def _supjav_link(self, page: str, server_link: str) -> str | None:
        tvid = server_link[::-1]
        try:
            resp = self.http.get(SUPJAV_API + quote(tvid, safe=""),
                                 headers={"Referer": origin_of(page) + "/"}, timeout=12)
        except Exception:                          # noqa: BLE001
            return None
        found = URLPLAY_RE.search(resp.text)
        return found.group("u") if found else None

    def _hypotheses(self, html: str, page: str):
        flat = html.replace("\\/", "/")
        for match in M3U8_RE.finditer(flat):
            yield 105, urljoin(page, match.group("u"))
        seen = set()
        for match in UUID_RE.finditer(flat):
            uid = match.group("u").lower()
            if uid in seen:
                continue
            seen.add(uid)
            for tail, score in UUID_VARIANTS:
                yield score, f"https://surrit.com/{uid}/{tail}"

    def _probe(self, url: str, ref: str = "") -> str | None:
        try:
            headers = {"Referer": (ref or origin_of(url)) + "/"}
            resp = self.http.get(url, headers=headers, timeout=10)
        except Exception:                          # noqa: BLE001
            return None
        if resp.status_code != 200:
            return None
        return resp.text if "#EXTM3U" in resp.text[:2048] else None

    def _best_variant(self, master: str, base: str, ref: str):
        entries = [(int(m.group("h")), m.group("u").strip()) for m in
                   re.finditer(r"RESOLUTION=\d+x(?P<h>\d+)[^\n]*\n(?P<u>[^\n#]+)", master, re.I)]
        if not entries:
            return None, 0
        entries.sort(reverse=True)
        for height, uri in entries:
            candidate = urljoin(base, uri)
            if self._probe(candidate, ref):
                return candidate, height
        return None, 0

    def _resolve_play(self, page: str, server_link: str = ""):
        ref = origin_of(page)
        if server_link:
            link = self._supjav_link(page, server_link)
            if link and self._probe(link, ref):
                return link, self._probe_res(link, ref)
            return (link, 0) if link else (None, 0)

        html = self.http.get(page).text
        ranked = sorted(self._hypotheses(html, page), key=lambda p: -p[0])
        tried: set = set()
        for _, candidate in ranked:
            if candidate in tried:
                continue
            tried.add(candidate)
            text = self._probe(candidate, ref)
            if not text:
                if len(tried) >= 10:
                    break
                continue
            if "RESOLUTION=" in text:
                better, height = self._best_variant(text, candidate, ref)
                if better:
                    return better, height
            return candidate, self._probe_res(candidate, ref)
        return None, 0

    def playerContent(self, flag: str, id: str, vipFlags=None) -> dict:
        page, _ = self._unpack(id or "")
        if not page.startswith("http"):
            page = f"{self.site}/{self.lang}/{page.lstrip('/')}"
        server_link = ""
        if "|sv=" in page:
            page, server_link = page.split("|sv=", 1)
        ref = origin_of(page)

        m3u8, height = self._resolve_play(page, server_link)
        if not m3u8:
            return {"parse": 1, "playUrl": "", "url": page, "jx": 1,
                    "header": {"User-Agent": UA, "Referer": ref + "/"}}
        return {"parse": 0, "playUrl": "", "url": self._proxy(m3u8, ref), "jx": 0,
                "header": {"User-Agent": UA, "Referer": ref + "/", "Origin": ref,
                           "X-Res": str(height)}}

    # ── 代理 ──

    def _link(self, uri: str, base: str, ref: str) -> str:
        absolute = urljoin(base, uri)
        if ".m3u8" in urlsplit(absolute).path.lower():
            return self._proxy(absolute, ref)
        return absolute

    def _rewrite(self, body: str, base: str, ref: str) -> str:
        out = []
        for line in body.splitlines():
            stripped = line.strip()
            if not stripped:
                out.append(line)
                continue
            if stripped.startswith("#"):
                out.append(URI_ATTR_RE.sub(
                    lambda m: f'URI="{self._link(m.group(1), base, ref)}"', line))
                continue
            out.append(self._link(stripped, base, ref))
        return "\n".join(out)

    def localProxy(self, param):
        target = self._unb64(param.get("url") or "")
        ref = self._unb64(param.get("ref") or "") or origin_of(target)
        if not target.startswith("http"):
            return [404, "text/plain; charset=utf-8", "bad target", {}]
        headers = {"User-Agent": UA, "Referer": ref + "/", "Origin": ref}
        try:
            resp = self.http.get(target, headers=headers)
        except Exception as exc:                   # noqa: BLE001
            return [502, "text/plain; charset=utf-8", repr(exc), headers]
        body = resp.text
        if "#EXTM3U" not in body[:2048]:
            return [200, resp.headers.get("Content-Type", "application/octet-stream"), body, headers]
        return [200, "application/vnd.apple.mpegurl", self._rewrite(body, target, ref), headers]

    # ── 自检 ──

    def selftest(self) -> int:
        report = []

        def step(name, fn):
            start = time.perf_counter()
            try:
                value = fn()
                ok, note = bool(value), ""
            except Exception as exc:               # noqa: BLE001
                value, ok, note = None, False, repr(exc)
            report.append((name, ok))
            print(f"  [{'PASS' if ok else 'FAIL'}] {name:<16}"
                  f"{int((time.perf_counter() - start) * 1000):>6}ms  {note}")
            return value if ok else None

        print(f"\n自检 · {len(self.sources)} 源 · 最低 {self.min_height}P\n" + "-" * 68)
        for base in self.sources:
            print(f"  {self._kind(base):<7} {base}")

        home = step("home", lambda: self.homeContent(True))
        classes = (home or {}).get("class") or []
        tid = classes[0]["type_id"] if classes else "new"
        listing = step("category", lambda: self.categoryContent(tid, "1"))
        first = (listing or {}).get("list") or []
        if not first:
            first = (self.homeVideoContent() or {}).get("list") or []
        if not first:
            print("\n结果：FAIL（无条目）")
            return 1
        target = first[0]["vod_id"]
        print(f"  取样：{first[0]['vod_name'][:54]}")

        code = (self._code(urlsplit(target).path.rsplit("/", 1)[-1]) or "ssis-001")
        for label, term in (("番号", code), ("演员", "Aoi Tsukasa"), ("标签", "Breasts")):
            found = step(f"search:{label}", lambda t=term: self.searchContent(t, False, "1"))
            items = (found or {}).get("list") or []
            print(f"    「{term}」→ {len(items)} 条"
                  + ("　" + "、".join(i["vod_remarks"] for i in items[:3]) if items else ""))

        step("detail", lambda: self.detailContent([target]))
        play = step("player", lambda: self.playerContent("", target, []))
        if not play:
            print("\n结果：FAIL（播放源解析失败）")
            return 1
        if play.get("url", "").find("url=") > 0:
            m3u8 = self._unb64(play["url"].split("url=", 1)[-1].split("&")[0])
            print(f"  命中：{m3u8[:88]}  ({play['header'].get('X-Res')}P)")
            step("probe", lambda: self._probe(m3u8))

            def check():
                code_, _, body, _ = self.localProxy({"url": self._b64(m3u8)})
                if code_ != 200 or "#EXTM3U" not in body:
                    return False
                lines = [ln for ln in body.splitlines() if ln.strip() and not ln.startswith("#")]
                return bool(lines) and all(ln.startswith("http") for ln in lines)

            step("rewrite", check)
        else:
            print("  嵌入播放，跳过直链校验")

        passed = sum(1 for _, ok in report if ok)
        print("-" * 68)
        print(f"结果：{passed}/{len(report)} 通过 · "
              f"{'链路可用' if passed == len(report) else '存在断点'}")
        return 0 if passed == len(report) else 1


if __name__ == "__main__":
    import sys

    sys.exit(Spider().init("").selftest())
