#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
missav2 v5.2 增强版（播放优化）
─────────────────────────────────────────────────────────────
相对 v5.1 的改动仅 4 处（其余完全一致）：
  ① 新增 _extract_all_sources：packer 解密提取多清晰度源（1080P/720P/自适应）
  ② 新增 _make_proxy_url：构造 /jmpres/ 代理线路
  ③ detailContent：每条源 = 原线 + 代理线 双线路，关联推荐拼到每条线路
  ④ playerContent：外部 CDN Referer 改为 self.base（修复 surrit.com 限速）
"""
import gzip
import html as html_mod
import http.cookiejar
import json
import random
import re
import ssl
import time
import urllib.parse
import urllib.request
import zlib
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse, urljoin

try:
    from base.spider import BaseSpider
except Exception:
    class BaseSpider:
        pass

LOG = logging.getLogger("missav2_probe")
if not LOG.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("[%(name)s] %(message)s"))
    LOG.addHandler(_h)
    LOG.setLevel(logging.INFO)

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
TIMEOUT = 15
RETRY = 2

# ============================================================
# 三级直达域名（严格测试可用，顺序 = 候选回退顺序）
# ============================================================
DOMAINS = [
    "https://www.missav666.cc",
    "https://www.missav888.cc",
    "https://www.missav123.nl",
    "https://www.thisav66.com",
    "https://www.missav09.com",
]
PRIMARY = DOMAINS[0]

PLAY_REFERER = "https://www.thisav66.com/"
PLAY_ORIGIN = "https://www.missav09.com/"

ROUTES = {
    "chinese-subtitle": "/dm278/cn/chinese-subtitle",
    "new": "/dm539/cn/new",
    "release": "/dm635/cn/release",
    "uncensored-leak": "/dm817/cn/uncensored-leak",
    "actresses": "/cn/actresses",
    "actresses/ranking": "/cn/actresses/ranking",
    "genres": "/cn/genres",
    "makers": "/cn/makers",
    "genres/VR": "/cn/genres/VR",
    "today-hot": "/dm301/cn/today-hot",
    "weekly-hot": "/dm170/cn/weekly-hot",
    "monthly-hot": "/dm273/cn/monthly-hot",
    "siro": "/dm36/cn/siro",
    "luxu": "/dm34/cn/luxu",
    "gana": "/dm35/cn/gana",
    "maan": "/dm1004/cn/maan",
    "scute": "/dm38/cn/scute",
    "ara": "/dm34/cn/ara",
    "fc2": "/dm597/cn/fc2",
    "heyzo": "/dm2020563/cn/heyzo",
    "tokyohot": "/dm42/cn/tokyohot",
    "1pondo": "/dm4551182/cn/1pondo",
    "caribbeancom": "/dm6840813/cn/caribbeancom",
    "caribbeancompr": "/dm78420/cn/caribbeancompr",
    "10musume": "/dm6238706/cn/10musume",
    "pacopacomama": "/dm3240472/cn/pacopacomama",
    "gachinco": "/dm150/cn/gachinco",
    "xxxav": "/dm42/cn/xxxav",
    "marriedslash": "/dm37/cn/marriedslash",
    "naughty4610": "/dm33/cn/naughty4610",
    "naughty0930": "/dm37/cn/naughty0930",
    "madou": "/dm63/cn/madou",
    "twav": "/dm31/cn/twav",
    "furuke": "/dm15/cn/furuke",
}

CATS = [
    {"type_id": "chinese-subtitle", "type_name": "中文字幕"},
    {"type_id": "new", "type_name": "最近更新"},
    {"type_id": "release", "type_name": "新作上市"},
    {"type_id": "uncensored-leak", "type_name": "无码流出"},
    {"type_id": "actresses", "type_name": "女优一览"},
    {"type_id": "actresses/ranking", "type_name": "女优排行"},
    {"type_id": "genres", "type_name": "类型"},
    {"type_id": "makers", "type_name": "发行商"},
    {"type_id": "genres/VR", "type_name": "VR"},
    {"type_id": "today-hot", "type_name": "今日热门"},
    {"type_id": "weekly-hot", "type_name": "本周热门"},
    {"type_id": "monthly-hot", "type_name": "本月热门"},
    {"type_id": "siro", "type_name": "SIRO"},
    {"type_id": "luxu", "type_name": "LUXU"},
    {"type_id": "gana", "type_name": "GANA"},
    {"type_id": "maan", "type_name": "PRESTIGE PREMIUM"},
    {"type_id": "scute", "type_name": "S-CUTE"},
    {"type_id": "ara", "type_name": "ARA"},
    {"type_id": "fc2", "type_name": "FC2"},
    {"type_id": "heyzo", "type_name": "HEYZO"},
    {"type_id": "tokyohot", "type_name": "东京热"},
    {"type_id": "1pondo", "type_name": "一本道"},
    {"type_id": "caribbeancom", "type_name": "Caribbeancom"},
    {"type_id": "caribbeancompr", "type_name": "Caribbeancompr"},
    {"type_id": "10musume", "type_name": "10musume"},
    {"type_id": "pacopacomama", "type_name": "pacopacomama"},
    {"type_id": "gachinco", "type_name": "Gachinco"},
    {"type_id": "xxxav", "type_name": "XXX-AV"},
    {"type_id": "marriedslash", "type_name": "人妻斩"},
    {"type_id": "naughty4610", "type_name": "顽皮4610"},
    {"type_id": "naughty0930", "type_name": "顽皮0930"},
    {"type_id": "madou", "type_name": "麻豆传媒"},
    {"type_id": "twav", "type_name": "TWAV"},
    {"type_id": "furuke", "type_name": "Furuke"},
]

INDEX_TIDS = {"actresses", "actresses/ranking", "genres", "makers"}
INDEX_PREFIX = {"actresses": "actresses", "actresses/ranking": "actresses",
                "genres": "genres", "makers": "makers"}

RESERVED = {"release", "new", "actresses", "genres", "makers", "search",
            "chinese-subtitle", "uncensored-leak", "login", "register",
            "history", "playlists", "tags", "dm", "vip", "saved",
            "today-hot", "weekly-hot", "monthly-hot", "ranking"}

_NON_VIDEO = RESERVED | set(ROUTES) | {c["type_id"].split("/")[-1] for c in CATS}

PLACEHOLDER_HINTS = ("data:image", "placeholder", "lazy", "loading", "blank",
                     "spinner", "1x1", "pixel", ".svg", "noimage", "no-image",
                     "default.jpg", "grey", "gray")

VIDEO_EXT_RE = re.compile(r'\.(m3u8|mp4|flv|mkv|avi|ts|mpd)(\?|#|$)', re.I)
HOST_PATH_RE = re.compile(r"https?://[^/]+(/.*)$")
HOST_ONLY_RE = re.compile(r'(https?://[^/]+)/')

def _is_video_code(code):
    if not code or code in _NON_VIDEO:
        return False
    if re.search(r"-[a-z0-9]", code):
        return True
    if re.match(r"^\d+_\d+$", code):
        return True
    if re.match(r"^[a-z]+\d+$", code):
        return True
    return False

def _dec(raw):
    for enc in ("utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", "ignore")

def txt_of(s):
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", s or "")
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html_mod.unescape(s)).strip()

def pick_image(body, base=PRIMARY):
    cands = []
    for m in re.finditer(r"<img[^>]*>", body or "", re.I):
        tag = m.group(0)
        for attr in ("data-src", "data-original", "data-lazy-src", "data-url", "src"):
            mm = re.search(attr + r"\s*=\s*[\"']([^\"']+)[\"']", tag, re.I)
            if mm:
                cands.append((0 if attr.startswith("data-") else 1, mm.group(1).strip()))
                break
    good = []
    for prio, url in cands:
        low = url.lower()
        if not url or url.startswith("data:"):
            continue
        if any(h in low for h in PLACEHOLDER_HINTS):
            continue
        if url.startswith("//"):
            url = "https:" + url
        elif url.startswith("/"):
            url = base + url
        if not url.startswith("http"):
            continue
        good.append((prio, url))
    if not good:
        return ""
    good.sort()
    return good[0][1]

def fmt_duration(seconds):
    try:
        total = int(seconds)
    except Exception:
        return ""
    if total <= 0:
        return ""
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return "%d:%02d:%02d" % (h, m, s)
    return "%d:%02d" % (m, s)

def unpack_packer(p, a, c, k):
    def int2base(x, base):
        chars = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
        if x < 0:
            return "-" + int2base(-x, base)
        res = []
        while x > 0:
            res.append(chars[x % base])
            x //= base
        return "".join(reversed(res)) if res else "0"
    d = {}
    while c > 0:
        c -= 1
        key = int2base(c, a)
        val = k[c] if c < len(k) and k[c] else key
        d[key] = val
    return re.sub(r'\b\w+\b', lambda m: d.get(m.group(0), m.group(0)), p)

# ==================================================================
# Config（与 v5.1 一致）
# ==================================================================
class Config:
    SITE_NAME     = "MissAV"
    SITE_KEYWORDS = ["MissAV"]
    PLAY_FROM     = "MissAV"
    SITE_MARKERS  = ("/dm247/cn", "missav", "data-src", "og:image")
    HOST_CACHE_KEY = "missav2_host_v52"
    PUB_CACHE_KEY  = "missav2_pub_v52"

    SEED_HOSTS = [
        "https://www.missav666.cc",
        "https://www.missav888.cc",
        "https://www.missav123.nl",
        "https://www.thisav66.com",
        "https://www.missav09.com",
    ]
    PUBLISH_URLS = [
        "https://x99dh.cc",
        "https://99dh.art",
        "https://99dh.net",
    ]
    SECONDARY_PUBLISH_URLS = []
    FALLBACK_HOST = PRIMARY

    PUBLISH_TIMEOUT = 12
    PROBE_TIMEOUT   = 12
    FAST_TIMEOUT    = 8
    PROBE_MIN_HTML  = 1200
    PROBE_PATHS     = ("/dm539/cn/new", "/dm247/cn")
    MAX_JUMP        = 3

    RELATED_MAX_COUNT = 20
    SHUFFLE_RELATED   = True

    DOMAIN_BLACKLIST = (
        'google', 'gstatic', 'bing.com', 'baidu.com', 'so.com', 'sogou.com',
        'yandex', 'facebook', 'fbcdn', 'instagram', 'twitter', 'twimg',
        'youtube', 'ytimg', 't.me', 'telegram', 'whatsapp', 'discord',
        'reddit', 'tiktok', 'pinterest', 'apple.com', 'icloud', 'microsoft',
        'windows', 'amazonaws', 'cloudflare', 'cloudfront', 'azureedge',
        'github', 'gitlab', 'gitee', 'bitbucket', 'w3.org', 'wikipedia',
        'mozilla.org', 'stackoverflow', 'jsdelivr', 'unpkg', 'bootstrapcdn',
        'jquery', 'fontawesome', 'gmail', 'outlook', 'hotmail', 'yahoo',
        'protonmail', 'qq.com', '163.com', '126.com', 'sina.com',
        'weibo.com', 'statcounter', 'google-analytics', 'umeng', 'cnzz',
        'beian.miit.gov.cn', 'wordpress.org', 'wix.com', 'weebly',
        'shopify', '51.la', 'cnzz.com', '51yes', 'navone.cloud',
    )
    VERIFY_SSL = False

    @classmethod
    def match_keyword(cls, text):
        if not text:
            return False
        return any(kw in text for kw in cls.SITE_KEYWORDS)

# ==================================================================
# PublishResolver（与 v5.1 一致）
# ==================================================================
class PublishResolver:
    META_REFRESH_RE = re.compile(
        r'<meta[^>]+http-equiv\s*=\s*["\']?refresh["\']?[^>]*?'
        r'content\s*=\s*["\']?\s*\d+\s*;\s*url\s*=\s*([^"\'>\s]+)',
        re.I,
    )
    JS_LOCATION_RE = re.compile(
        r'(?:window\.|document\.|top\.)?location(?:\.href)?\s*=\s*["\']([^"\']+)["\']'
        r'|'
        r'(?:window\.|document\.|top\.)?location\.(?:replace|assign)\s*\(\s*["\']([^"\']+)["\']',
        re.I,
    )

    def __init__(self, cfg, fetcher, cache_get=None, cache_set=None, logger=None):
        self.cfg = cfg
        self.fetch = fetcher
        self.cache_get = cache_get
        self.cache_set = cache_set
        self.log = logger or LOG
        self._publish_origins = set()
        for u in list(cfg.PUBLISH_URLS) + list(cfg.SECONDARY_PUBLISH_URLS):
            o = self._origin(u)
            if o:
                self._publish_origins.add(o)

    @staticmethod
    def _origin(url):
        try:
            p = urlparse(url)
            if p.scheme in ("http", "https") and p.netloc:
                return f"{p.scheme}://{p.netloc}".lower()
        except Exception:
            pass
        return ""

    @staticmethod
    def _normalize_url(u, base_url=""):
        u = urllib.parse.unquote(str(u or "")).strip().strip('"\' ')
        if not u:
            return ""
        u = u.replace("\\/", "/")
        if u.startswith("//"):
            u = "https:" + u
        if not u.startswith("http"):
            u = urljoin(base_url or "", u)
        return u

    def _is_publish_origin(self, url):
        o = self._origin(url)
        return bool(o and o in self._publish_origins)

    def _fetch(self, url, timeout=None, allow_redirects=True):
        res = self.fetch(url)
        if not res or res.get("code") != 200:
            return None
        class FakeResp:
            status_code = 200
            text = res.get("text", "")
            url = res.get("final_url", url)
        return FakeResp()

    def _is_blocked(self, html):
        if not html:
            return False
        low = html.lower()
        markers = (
            'just a moment', 'cf-browser-verification', 'cf-challenge',
            'checking your browser', '__cf_chl_', 'ddos-guard',
            'cf-ray', 'cloudflare-nginx', 'enable javascript and cookies',
        )
        return any(m in low for m in markers)

    def _site_ok(self, html):
        if not html or len(html) < self.cfg.PROBE_MIN_HTML:
            return False
        if self._is_blocked(html):
            return False
        low = html.lower()
        if any((m.lower() in low) for m in self.cfg.SITE_MARKERS):
            return True
        return self.cfg.match_keyword(html)

    def _looks_like_publish(self, html):
        if not html:
            return False
        markers = ('发布页', '最新地址', '永久地址', 'x99dh', '99dh')
        return any(m in html for m in markers)

    def _extract_candidates(self, html, base_url=""):
        hosts, seen = [], set()
        b64_blocks = re.findall(r'["\']([A-Za-z0-9+/=]{100,})["\']', html)
        for b in b64_blocks:
            try:
                import base64 as _b64
                decoded = _b64.b64decode(b).decode("utf-8", errors="ignore")
                unquoted = urllib.parse.unquote(decoded)
                if "MissAV" in unquoted and "[" in unquoted:
                    site_list = json.loads(unquoted)
                    for item in site_list:
                        if item.get("name") == "MissAV":
                            cand_urls = []
                            main_url = item.get("url", "")
                            if main_url:
                                cand_urls.append(main_url)
                            for u_obj in item.get("urls", []):
                                u = u_obj.get("url", "")
                                if u and u not in cand_urls:
                                    cand_urls.append(u)
                            for c_url in cand_urls:
                                parsed = urlparse(c_url)
                                base = "%s://%s" % (parsed.scheme, parsed.netloc)
                                h = self._origin(base)
                                if not h:
                                    continue
                                hl = h.lower()
                                if any(bk in hl for bk in self.cfg.DOMAIN_BLACKLIST):
                                    continue
                                if self._is_publish_origin(h):
                                    continue
                                if h in seen:
                                    continue
                                seen.add(h)
                                hosts.append(h)
            except Exception:
                continue
        return hosts[:20]

    def _extract_html_jump(self, html, base_url):
        if not html:
            return ""
        m = self.META_REFRESH_RE.search(html)
        if m:
            return self._normalize_url(m.group(1), base_url)
        m = self.JS_LOCATION_RE.search(html)
        if m:
            return self._normalize_url(m.group(1) or m.group(2), base_url)
        return ""

    def _resolve_publish_chain(self, start_url):
        cur = start_url.rstrip("/") + "/"
        visited = set()
        last_publish = ""
        candidates = []
        for _ in range(self.cfg.MAX_JUMP + 1):
            if not cur or cur in visited:
                break
            visited.add(cur)
            r = self._fetch(cur, self.cfg.PUBLISH_TIMEOUT, allow_redirects=True)
            if r is None:
                break
            final_url = (getattr(r, "url", None) or cur).rstrip("/") + "/"
            html = r.text or ""
            if not self._is_publish_origin(final_url) and self._site_ok(html):
                return [final_url], ""
            if self._is_publish_origin(final_url) or self._looks_like_publish(html):
                last_publish = final_url
                candidates.extend(self._extract_candidates(html, final_url))
                jump = self._extract_html_jump(html, final_url)
                if jump and (jump.rstrip("/") + "/") not in visited:
                    cur = jump
                    continue
                break
            candidates.extend(self._extract_candidates(html, final_url))
            break
        seen, uniq = set(), []
        for c in candidates:
            c = c.rstrip("/")
            if c and c not in seen:
                seen.add(c)
                uniq.append(c)
        return uniq, last_publish

    def _probe_one(self, host, timeout=None):
        base = self._origin(host) or host.rstrip("/")
        if not base:
            return ""
        paths = self.cfg.PROBE_PATHS or ("/",)
        for path in paths:
            if not path.startswith("/"):
                path = "/" + path
            url = base + path
            r = self._fetch(url, timeout or self.cfg.PROBE_TIMEOUT, allow_redirects=True)
            if r is None:
                continue
            if not self._site_ok(r.text):
                continue
            final = self._origin(getattr(r, "url", None) or base) or base
            if self._is_publish_origin(final):
                continue
            return final
        return ""

    def _probe_hosts(self, hosts):
        if not hosts:
            return ""
        try:
            ex = ThreadPoolExecutor(max_workers=min(6, len(hosts)))
        except Exception:
            return ""
        try:
            futs = {ex.submit(self._probe_one, h): h for h in hosts}
            try:
                for f in as_completed(futs, timeout=self.cfg.PROBE_TIMEOUT + 4):
                    try:
                        hit = f.result()
                    except Exception:
                        continue
                    if hit:
                        self.log.info("[探测] 命中 %s", hit)
                        for x in futs:
                            x.cancel()
                        return hit
            except Exception:
                pass
        finally:
            try:
                ex.shutdown(wait=False)
            except Exception:
                pass
        return ""

    def _read_cache(self, key, field):
        if not self.cache_get:
            return ""
        try:
            raw = self.cache_get(key)
        except Exception:
            return ""
        if not raw:
            return ""
        if isinstance(raw, dict):
            return str(raw.get(field) or "").strip()
        s = str(raw).strip()
        if s.startswith("{"):
            try:
                return str(json.loads(s).get(field) or "").strip()
            except Exception:
                return ""
        return s

    def _write_cache(self, key, data):
        if not self.cache_set or not data:
            return
        try:
            d = dict(data)
            d.setdefault("ts", int(time.time()))
            self.cache_set(key, json.dumps(d))
        except Exception:
            pass

    def resolve(self):
        cached_host = self._read_cache(self.cfg.HOST_CACHE_KEY, "host")
        if cached_host and not self._is_publish_origin(cached_host):
            hit = self._probe_one(cached_host, self.cfg.FAST_TIMEOUT)
            if hit:
                self.log.info("[HOST缓存] 有效: %s", hit)
                if hit != cached_host:
                    self._write_cache(self.cfg.HOST_CACHE_KEY, {"host": hit})
                return hit
            self.log.info("[HOST缓存] 失效: %s", cached_host)

        pub_cached = self._read_cache(self.cfg.PUB_CACHE_KEY, "pub")
        if pub_cached:
            r = self._fetch(pub_cached.rstrip("/") + "/", self.cfg.FAST_TIMEOUT, True)
            if r is not None:
                final_url = (getattr(r, "url", None) or pub_cached).rstrip("/")
                if not self._is_publish_origin(final_url) and self._site_ok(r.text):
                    self.log.info("[PUB缓存] 直达内容站: %s", final_url)
                    self._write_cache(self.cfg.HOST_CACHE_KEY, {"host": final_url})
                    return final_url
                hit = self._probe_hosts(self._extract_candidates(r.text or "", final_url))
                if hit:
                    self.log.info("[PUB缓存] %s → 命中 %s", pub_cached, hit)
                    self._write_cache(self.cfg.HOST_CACHE_KEY, {"host": hit})
                    return hit

        if self.cfg.SEED_HOSTS:
            self.log.info("[SEED]【三级直达站】探测 %d 个种子", len(self.cfg.SEED_HOSTS))
            hit = self._probe_hosts(list(self.cfg.SEED_HOSTS))
            if hit:
                self._write_cache(self.cfg.HOST_CACHE_KEY, {"host": hit})
                return hit

        for pub_url in self.cfg.PUBLISH_URLS:
            self.log.info("[一级页]【二级发布页】解析: %s", pub_url)
            cands, pub_final = self._resolve_publish_chain(pub_url)
            if pub_final:
                self._write_cache(self.cfg.PUB_CACHE_KEY, {"pub": pub_final})
            hit = self._probe_hosts(cands)
            if hit:
                self.log.info("[一级页] 命中: %s", hit)
                self._write_cache(self.cfg.HOST_CACHE_KEY, {"host": hit})
                return hit

        for fb_url in self.cfg.SECONDARY_PUBLISH_URLS:
            self.log.info("[二级页]【一级跳转域名】解析: %s", fb_url)
            cands, pub_final = self._resolve_publish_chain(fb_url)
            if pub_final:
                self._write_cache(self.cfg.PUB_CACHE_KEY, {"pub": pub_final})
            hit = self._probe_hosts(cands)
            if hit:
                self.log.info("[二级页] 命中: %s", hit)
                self._write_cache(self.cfg.HOST_CACHE_KEY, {"host": hit})
                return hit

        if cached_host and not self._is_publish_origin(cached_host):
            self.log.warning("[回退] 过期 HOST 缓存: %s", cached_host)
            return cached_host
        if self.cfg.FALLBACK_HOST:
            fb = self.cfg.FALLBACK_HOST.rstrip("/")
            self.log.warning("[回退] FALLBACK_HOST: %s", fb)
            return fb
        self.log.error("[失败] 未解析到可用内容站")
        return ""

# ==================================================================
# auto_install（与 v5.1 一致）
# ==================================================================
def auto_install(SpiderCls, cfg=None):
    cfg = cfg or Config
    if getattr(SpiderCls, "_auto_install_done", False):
        return
    SpiderCls._auto_install_done = True
    original_init = getattr(SpiderCls, "init", None)

    def _resolve_host(self):
        def fetcher_wrapper(url):
            return self._fetch(url, check_host=False, timeout=cfg.PROBE_TIMEOUT)
        resolver = PublishResolver(
            cfg, fetcher_wrapper,
            cache_get=getattr(self, "getCache", None),
            cache_set=getattr(self, "setCache", None),
        )
        return resolver.resolve()

    def _inject(self, host):
        self.base = host
        try:
            if host and host not in DOMAINS:
                DOMAINS.insert(0, host)
        except Exception:
            pass
        LOG.info(f"【探测注入base】{self.base}")

    def patched_init(self, extend=""):
        host = ""
        raw_extend = {}
        if isinstance(extend, dict):
            raw_extend = dict(extend)
        elif isinstance(extend, str) and extend.strip().startswith("{"):
            try:
                raw_extend = json.loads(extend)
            except Exception:
                raw_extend = {}

        manual = ""
        if isinstance(raw_extend, dict):
            manual = (raw_extend.get("host") or
                      raw_extend.get("domain") or "") or ""
        if not manual and isinstance(extend, str) and extend.strip().startswith("http"):
            manual = extend.strip()

        if manual:
            manual = manual.strip().rstrip("/")
            if not manual.startswith("http"):
                manual = "https://" + manual
            host = manual
            print(f"【extend 指定】使用域名: {manual}")
        else:
            try:
                host = _resolve_host(self)
            except Exception as e:
                LOG.warning("自动解析 base 失败: %s", e)

        if original_init:
            try:
                original_init(self, extend)
            except TypeError:
                try:
                    original_init(self)
                except Exception:
                    pass
            except Exception:
                pass

        if manual:
            self.base = manual
        elif host:
            _inject(self, host)

    SpiderCls.init = patched_init

# ==================================================================
# Spider 主类
# ==================================================================
class Spider(BaseSpider):
    ext = {}
    cookie = ""
    base = PRIMARY
    CONFIG = Config

    def __init__(self):
        try:
            super(Spider, self).__init__()
        except Exception:
            pass
        self.ctx = ssl.create_default_context()
        self.ctx.check_hostname = False
        self.ctx.verify_mode = ssl.CERT_NONE
        self.cj = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.cj),
            urllib.request.HTTPSHandler(context=self.ctx))
        self._home_cache = None
        self._home_cache_base = ""

        if not hasattr(self, 'getCache'):
            self.getCache = lambda k: None
            self.setCache = lambda k, v: "fail"
            self.delCache = lambda k: "fail"

        self._video_url_re = VIDEO_EXT_RE
        self._host_path_re = HOST_PATH_RE
        self._host_only_re = HOST_ONLY_RE

    def getName(self):
        return "MissAV v5.2 探测自愈 + 关联推荐 + 播放优化"

    def getDependence(self):
        return []

    def isVideoFormat(self, url):
        return bool(self._video_url_re.search(str(url or "")))

    def manualVideoCheck(self):
        return False

    def destroy(self):
        return

    def init(self, extend=""):
        try:
            self.ext = json.loads(extend) if extend else {}
        except Exception:
            self.ext = {}
        if isinstance(self.ext, dict):
            self.cookie = str(self.ext.get("cookie") or "")
            dom = str(self.ext.get("domain") or self.ext.get("host") or "")
            if dom.startswith("http"):
                self.base = dom.rstrip("/")
                if self.base not in DOMAINS:
                    DOMAINS.insert(0, self.base)
        return True

    def _candidates(self, url):
        m = re.match(r"(https?://[^/]+)(/.*)", url or "")
        if not m:
            return [url]
        path = m.group(2)
        out = []
        first = self.base.rstrip("/") + path
        if first not in out:
            out.append(first)
        for d in DOMAINS:
            p = path
            if "missav.ws" in d:
                p = re.sub(r"^/dm\d+", "", path)
            cand = d.rstrip("/") + p
            if cand not in out:
                out.append(cand)
        return out

    def http_get(self, url, referer=None):
        ref = referer or (self.base + "/")
        cur = url
        for _hop in range(4):
            text = self._http_get_once(cur, ref)
            if not text:
                return ""
            m = re.search(
                r"<meta[^>]+http-equiv=[\"']?refresh[\"']?[^>]*>",
                text, re.I)
            if not m:
                return text
            u = re.search(r"url=['\"]?([^'\"\s>]+)", m.group(0), re.I)
            if not u:
                return text
            nxt = u.group(1)
            if not nxt.startswith("http"):
                nxt = urllib.parse.urljoin(cur, nxt)
            if nxt == cur:
                return text
            cur = nxt
        return ""

    def _http_get_once(self, url, ref):
        for u in self._candidates(url):
            for attempt in range(RETRY):
                try:
                    req = urllib.request.Request(u)
                    req.add_header("User-Agent", UA)
                    req.add_header("Accept", "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8")
                    req.add_header("Accept-Language", "zh-CN,zh;q=0.9,en;q=0.6")
                    req.add_header("Accept-Encoding", "gzip, deflate")
                    req.add_header("Referer", ref)
                    if self.cookie:
                        req.add_header("Cookie", self.cookie)
                    with self.opener.open(req, timeout=TIMEOUT) as r:
                        raw = r.read()
                        if raw[:2] == b"\x1f\x8b":
                            raw = gzip.decompress(raw)
                        text = _dec(raw)
                        if re.search(
                                r"<meta[^>]+http-equiv=[\"']?refresh[\"']?[^>]*>",
                                text, re.I):
                            return text
                        if len(text) < 2000:
                            raise ValueError("body too small")
                        low = text.lower()
                        if any(m in low for m in (
                                "just a moment", "cf-challenge",
                                "ddos-guard", "__cf_chl_")) and len(text) < 12000:
                            raise ValueError("challenge page")
                        return text
                except Exception:
                    time.sleep(0.3 * (attempt + 1))
        return ""

    def _fetch(self, target_url, referer="", check_host=True, timeout=12):
        if not target_url:
            return {"code": 0, "text": "", "err": "", "final_url": ""}
        if target_url.startswith("//"):
            target_url = "https:" + target_url
        elif target_url.startswith("/"):
            target_url = self.base + target_url
        headers = {
            "User-Agent": UA,
            "Referer": referer if referer else (self.base + "/"),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Accept-Encoding": "gzip, deflate",
            "Connection": "keep-alive",
        }
        if self.cookie:
            headers["Cookie"] = self.cookie
        last_err = ""
        for attempt in range(2):
            try:
                req = urllib.request.Request(target_url, headers=headers)
                with self.opener.open(req, timeout=timeout) as resp:
                    code = resp.getcode()
                    final_url = resp.geturl()
                    raw = resp.read()
                    enc = getattr(resp, "headers", {}).get("Content-Encoding", "")
                    if raw.startswith(b"\x1f\x8b") or enc == "gzip":
                        raw = gzip.decompress(raw)
                    elif enc == "deflate":
                        try:
                            raw = zlib.decompress(raw)
                        except Exception:
                            raw = zlib.decompress(raw, -zlib.MAX_WBITS)
                    try:
                        text = raw.decode("utf-8")
                    except Exception:
                        text = raw.decode("latin1", errors="ignore")
                    return {"code": code, "text": text, "err": "", "final_url": final_url}
            except urllib.error.HTTPError as e:
                last_err = "HTTP %s" % e.code
                if e.code in (404, 502, 503) and check_host and attempt == 0:
                    self.delCache("missav2_live_host")
                    target_url = re.sub(r'https?://[^/]+', self.base, target_url)
                    continue
                err_raw = ""
                try:
                    err_raw = e.read().decode("utf-8", errors="ignore")
                except Exception:
                    pass
                return {"code": e.code, "text": err_raw, "err": str(e), "final_url": target_url}
            except Exception as e:
                last_err = str(e)
                if attempt == 0 and check_host:
                    self.delCache("missav2_live_host")
                    target_url = re.sub(r'https?://[^/]+', self.base, target_url)
                    continue
                return {"code": -1, "text": "", "err": str(e), "final_url": target_url}
        return {"code": -1, "text": "", "err": last_err, "final_url": target_url}

    def _unpack(self, packed_js):
        m = re.search(
            r"}\s*\(\s*['\"](.*?)['\"]\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*['\"](.*?)['\"]\s*\.split\(['\"]\|['\"]\)",
            packed_js, re.S)
        if not m:
            return ""
        p, a, c = m.group(1), int(m.group(2)), int(m.group(3))
        k = m.group(4).split("|")

        def base36(n):
            chars = "0123456789abcdefghijklmnopqrstuvwxyz"
            if n == 0:
                return "0"
            res = ""
            while n > 0:
                n, r = divmod(n, 36)
                res = chars[r] + res
            return res

        d = {base36(i): (k[i] if i < len(k) and k[i] else base36(i)) for i in range(c)}
        return re.sub(r"\b\w+\b", lambda m2: d.get(m2.group(0), m2.group(0)), p)

    def _extract_surrit_uuid(self, text):
        m = re.search(
            r"hls\.loadSource\(['\"]https?://[^/]+/([a-f0-9-]{36})/playlist\.m3u8['\"]\)",
            text or "")
        if m:
            return m.group(1)
        m = re.search(r"urls:\s*\[\s*['\"]([^'\"]+)['\"]", text or "")
        if m and "sample" not in m.group(1):
            u = re.search(r"([a-f0-9-]{36})", m.group(1))
            if u:
                return u.group(1)
        uuids = re.findall(
            r"([a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12})",
            text or "")
        if uuids:
            return uuids[0]
        return ""

    # ================================================================
    # ★ 新增 1：多清晰度源提取（移植 miss.py v4）
    # ================================================================
    def _extract_all_sources(self, page_html):
        """
        提取所有可用播放源，返回 [(label, url), ...]，按优先级排序：
          1. packer 解密 source1280 / source842 / source（最高优先级，直链最快）
          2. reverse-parts 拼装
          3. surrit.com UUID
          4. 通用 .m3u8 直链兜底
        """
        sources = []
        text = page_html or ""

        # ① packer 解密（最优）
        pack = re.search(
            r"(eval\s*\(\s*function\s*\(\s*p\s*,\s*a\s*,\s*c\s*.*?\.split\(['\"]\|['\"]\).*?\)\s*\))",
            text, re.I | re.S)
        if pack:
            unpacked = self._unpack(pack.group(1)).replace("\\/", "/")
            seen = set()
            for label, pat in [
                ("1080P", r"source1280\s*=\s*['\"]([^'\"]+)['\"]"),
                ("720P",  r"source842\s*=\s*['\"]([^'\"]+)['\"]"),
                ("自适应", r"source\s*=\s*['\"]([^'\"]+)['\"]"),
            ]:
                m = re.search(pat, unpacked)
                if m:
                    u = m.group(1).strip()
                    if u and u not in seen:
                        seen.add(u)
                        sources.append((label, u))

        # ② reverse-parts 拼装
        if not sources:
            m = re.search(r"'m3u8(.*?)video", text, re.S)
            if m:
                parts = m.group(1).split("|")[::-1]
                if len(parts) >= 9 and parts[2] and parts[3]:
                    u = "%s://%s.%s/%s-%s-%s-%s-%s/playlist.m3u8" % (
                        parts[1], parts[2], parts[3], parts[4], parts[5],
                        parts[6], parts[7], parts[8])
                    sources.append(("主线路", u))

        # ③ surrit.com UUID
        if not sources:
            uuid = self._extract_surrit_uuid(text)
            if uuid:
                sources.append(("主线路", "https://surrit.com/%s/playlist.m3u8" % uuid))

        # ④ 通用直链兜底
        if not sources:
            m = re.search(r"https?://[^\s\"']+\.m3u8[^\s\"']*", text)
            if m:
                sources.append(("主线路", m.group(0)))

        return sources

    # ================================================================
    # ★ 新增 2：jmpres 代理 URL 构造（移植 miss.py v4）
    # ================================================================
    def _make_proxy_url(self, url):
        """
        构造 jmpres 代理 URL：https://cdn.com/path → {base}/jmpres/cdn.com/path
        经 missav 服务器转发，绕过 CDN Referer 限制
        """
        if not url or "/jmpres/" in url:
            return url
        try:
            p = urlparse(url)
            if not p.netloc:
                return url
            return "%s/jmpres/%s%s" % (
                self.base.rstrip("/"), p.netloc, p.path or "/")
        except Exception:
            return url

    def extract_m3u8(self, page_html):
        """保留原方法（playerContent 兜底 + 关联推荐提取时用）"""
        sources = self._extract_all_sources(page_html)
        if sources:
            return sources[0][1]
        return ""

    def _rewrite_host(self, full_url):
        if not full_url:
            return ""
        m = self._host_path_re.match(full_url)
        if m:
            return self.base + m.group(1)
        return full_url

    def parse_list(self, page_html):
        cards = {}
        order = []
        pat = re.compile(
            r"<a[^>]+href=[\"']?(https?://[^\"'\s>]+/cn/([a-z0-9][a-z0-9\-_]*))[\"']?[^>]*>(.*?)</a>",
            re.S | re.I)
        for m in pat.finditer(page_html or ""):
            code = m.group(2).lower()
            body = m.group(3)
            if not _is_video_code(code):
                continue
            url = self._rewrite_host(m.group(1))
            if code not in cards:
                cards[code] = {"vod_id": url, "vod_name": "", "vod_pic": "",
                               "vod_remarks": ""}
                order.append(code)
            card = cards[code]
            pic = pick_image(body, self.base)
            if pic and not card["vod_pic"]:
                card["vod_pic"] = pic
            dur = re.search(r"\b(\d{1,2}:\d{2}(?::\d{2})?)\b", body or "")
            if dur and not card["vod_remarks"]:
                card["vod_remarks"] = dur.group(1)
            cands = []
            cands.extend(re.findall(r"alt=[\"']([^\"']+)[\"']", body, re.I))
            cands.extend(re.findall(r"title=[\"']([^\"']+)[\"']", body, re.I))
            cands.append(txt_of(body))
            title = ""
            for t in cands:
                t = (t or "").strip()
                if not t:
                    continue
                if re.match(r"^\d{1,2}:\d{2}(?::\d{2})?$", t):
                    continue
                if t.lower() == code:
                    continue
                if len(t) > len(title):
                    title = t
            if len(title) > len(card["vod_name"]):
                card["vod_name"] = title
        out = []
        for code in order:
            card = cards[code]
            if not card["vod_name"]:
                card["vod_name"] = code.upper()
            card["vod_name"] = card["vod_name"][:120]
            out.append(card)
        return out

    def parse_index(self, page_html, prefix):
        page_html = page_html or ""
        pat = re.compile(
            r"<a[^>]+href=[\"']?(https?://[^\"'\s>]+/(?:dm\d+/)?cn/" + prefix +
            r"/([^\"'\s>/]+))[\"']?[^>]*>(.*?)</a>", re.S | re.I)
        out, seen = [], set()
        for m in pat.finditer(page_html):
            slug, body = m.group(2), m.group(3)
            if slug in seen or slug.lower() == "ranking":
                continue
            seen.add(slug)
            name = urllib.parse.unquote(slug)
            text = txt_of(body)
            disp = name
            mm = re.match(r"(.+?)\s*\d[\d,]*\s*条影片", text)
            if mm and len(mm.group(1)) <= len(name) + 4:
                disp = mm.group(1).strip() or name
            remarks = ""
            cm = re.search(r"([\d,]+)\s*条影片", text)
            if cm:
                remarks = cm.group(1) + " 部"
            ym = re.search(r"\b(19|20)\d{2}\b", text)
            if prefix == "actresses" and ym:
                remarks = (remarks + " · " if remarks else "") + ym.group(0) + " 出道"
            pic = pick_image(body, self.base)
            out.append({"vod_id": self._rewrite_host(m.group(1)),
                        "vod_name": disp,
                        "vod_pic": pic,
                        "vod_remarks": remarks,
                        "vod_tag": "folder"})
        return out

    def _get_related_videos(self, detail_url, limit=20, shuffle=False):
        res_list = []
        try:
            parse_o = urlparse(detail_url)
            path_parts = [p for p in parse_o.path.strip("/").split("/") if p]
            if len(path_parts) >= 3:
                cat_path = "/" + "/".join(path_parts[:-1]) + "/"
            else:
                cat_path = ROUTES["new"]
            req_url = self.base + cat_path
            html_text = self.http_get(req_url)
            vod_items = self.parse_list(html_text)
            cur = detail_url.rstrip("/")
            for item in vod_items:
                item_vid = (item.get("vod_id", "") or "").rstrip("/")
                if not item_vid or item_vid == cur:
                    continue
                res_list.append({
                    "name": item.get("vod_name", ""),
                    "url": item.get("vod_id", ""),
                    "pic": item.get("vod_pic", ""),
                    "remark": item.get("vod_remarks", ""),
                })
                if len(res_list) >= limit:
                    break
            if shuffle:
                random.shuffle(res_list)
        except Exception as e:
            LOG.debug("关联推荐获取异常 %s", e)
        return res_list

    def homeContent(self, filter=""):
        if self._home_cache and self._home_cache_base == self.base:
            return {"class": CATS, "list": self._home_cache, "filters": {}}
        items = self.parse_list(self.http_get(self.base + ROUTES["release"]))
        self._home_cache = items
        self._home_cache_base = self.base
        return {"class": CATS, "list": items, "filters": {}}

    def homeVideoContent(self):
        if self._home_cache and self._home_cache_base == self.base:
            return {"list": self._home_cache}
        page_html = self.http_get(self.base + ROUTES["release"])
        return {"list": self.parse_list(page_html)}

    def categoryContent(self, tid, pg, filter, extend):
        pg = str(pg or "1")
        tid = str(tid or "")
        if tid in INDEX_TIDS:
            url = "%s%s?page=%s" % (self.base, ROUTES[tid], pg)
            items = self.parse_index(self.http_get(url), INDEX_PREFIX[tid])
            return {"list": items, "page": int(pg),
                    "pagecount": 9999 if items else int(pg),
                    "limit": len(items) or 24, "total": 999999}
        drill = ""
        if tid.startswith("http") and re.search(r"/cn/(actresses|genres|makers)/", tid):
            drill = self._rewrite_host(tid)
        elif tid.startswith("/cn/") and re.match(r"^/cn/(actresses|genres|makers)/[^/]+$", tid):
            drill = self.base + tid
        elif re.match(r"^(actresses|genres|makers)/[^/]+$", tid):
            drill = self.base + "/cn/" + tid
        if drill:
            sep = "&" if "?" in drill else "?"
            items = self.parse_list(self.http_get("%s%spage=%s" % (drill, sep, pg)))
            return {"list": items, "page": int(pg),
                    "pagecount": 9999 if items else int(pg),
                    "limit": len(items) or 12, "total": 999999}
        sub = ""
        if isinstance(extend, dict):
            sub = str(extend.get("sub") or "")
        if sub:
            url = sub if sub.startswith("http") else (self.base + sub)
            sep = "&" if "?" in url else "?"
            items = self.parse_list(self.http_get("%s%spage=%s" % (url, sep, pg)))
            return {"list": items, "page": int(pg),
                    "pagecount": 9999 if items else int(pg),
                    "limit": len(items) or 12, "total": 999999}
        route = ROUTES.get(tid, ROUTES["new"])
        url = "%s%s?page=%s" % (self.base, route, pg)
        items = self.parse_list(self.http_get(url))
        return {"list": items, "page": int(pg),
                "pagecount": 9999 if items else int(pg),
                "limit": len(items) or 12, "total": 999999}

    # ================================================================
    # ★ 改动 3：detailContent（多清晰度 + 双线路 + 关联推荐）
    # ================================================================
    def detailContent(self, ids):
        vid = ids[0] if isinstance(ids, list) else ids
        vid = str(vid or "").strip()
        if vid.startswith("http"):
            url = self._rewrite_host(vid)
        elif vid.startswith("/"):
            url = self.base + vid
        else:
            url = self.base + "/cn/" + vid.strip("/").lower()

        # 女优/类型/发行商 folder 详情
        mm = re.search(r"/cn/(actresses|genres|makers)/([^/?#]+)$", url)
        if mm:
            page_html = self.http_get(url)
            works = self.parse_list(page_html)
            name = urllib.parse.unquote(mm.group(2))
            eps = ["%s$%s" % (w["vod_name"], w["vod_id"]) for w in works]
            vod = {"vod_id": url, "vod_name": name,
                   "vod_pic": works[0]["vod_pic"] if works else "",
                   "vod_content": "共 %d 部作品(第一页)" % len(works),
                   "vod_play_from": "MissAV",
                   "vod_play_url": "#".join(eps) if eps else ("网页播放$" + url)}
            return {"list": [vod]}

        page_html = self.http_get(url)
        title = ""
        m = re.search(r'property="og:title"\s+content="([^"]+)"', page_html or "")
        if m:
            title = html_mod.unescape(m.group(1)).strip()
            title = re.sub(r"\s*-\s*MissAV.*$", "", title).strip()
        if not title:
            m = re.search(r"<h1[^>]*>(.*?)</h1>", page_html or "", re.S)
            if m:
                title = txt_of(m.group(1))
        code = url.rstrip("/").split("/")[-1]
        actor = ""
        parts = [p.strip() for p in (title or "").split(" - ") if p.strip()]
        if len(parts) >= 2:
            actor = parts[-1]
        pic = ""
        m = re.search(r'property="og:image"\s+content="([^"]+)"', page_html or "")
        if m:
            pic = m.group(1)
        tags = ""
        m = re.search(r'name="keywords"\s+content="([^"]+)"', page_html or "")
        if m:
            tags = html_mod.unescape(m.group(1)).strip()
        if not actor and tags:
            actor = tags.split(",")[0].strip()
        year = ""
        m = re.search(r'property="og:video:release_date"\s+content="([^"]+)"', page_html or "")
        if m:
            year = m.group(1)[:4]
        if not year:
            m = re.search(r"\b(19|20)\d{2}\b", tags or "")
            if m:
                year = m.group(0)
        remarks = ""
        m = re.search(r'property="og:video:duration"\s+content="([^"]+)"', page_html or "")
        if m:
            remarks = fmt_duration(m.group(1))

        # =====【核心改动】多清晰度源 + 双线路（原线 + 代理线）=====
        sources = self._extract_all_sources(page_html)
        from_list, url_list = [], []

        if sources:
            for label, src_url in sources:
                # 原线：直连 CDN
                from_list.append(label + "原线")
                url_list.append("正片$" + src_url)
                # 代理线：经 missav 服务器转发，绕过 CDN Referer 限制
                proxy_url = self._make_proxy_url(src_url)
                if proxy_url and proxy_url != src_url:
                    from_list.append(label + "代理")
                    url_list.append("正片$" + proxy_url)
        else:
            # 没提取到 m3u8，用网页 URL 让播放器嗅探（parse=1）
            from_list.append("官方原线")
            url_list.append("正片$" + url)

        # ===== 关联推荐拼到每条线路末尾（#分隔，rel$标记）=====
        related_items = self._get_related_videos(
            url,
            limit=self.CONFIG.RELATED_MAX_COUNT,
            shuffle=self.CONFIG.SHUFFLE_RELATED
        )
        if related_items:
            rel_episodes = "#".join([
                f"【相关{i+1:02d}】{ri.get('remark','')} {ri.get('name','')}$rel${ri.get('url','')}"
                for i, ri in enumerate(related_items)
            ])
            for i in range(len(url_list)):
                url_list[i] = url_list[i] + "#" + rel_episodes

        play_from = "$$$".join(from_list)
        play_url = "$$$".join(url_list)

        vod = {"vod_id": url,
               "vod_name": title or code.upper(),
               "vod_pic": pic,
               "vod_actor": actor,
               "vod_year": year,
               "vod_content": tags,
               "vod_remarks": remarks,
               "vod_play_from": play_from,
               "vod_play_url": play_url}
        return {"list": [vod]}

    def searchContent(self, key, quick=False, pg="1"):
        pg = str(pg or "1")
        url = "%s/dm247/cn/search/%s?page=%s" % (
            self.base, urllib.parse.quote(str(key).strip().lower()), pg)
        items = self.parse_list(self.http_get(url))
        return {"list": items, "page": int(pg),
                "pagecount": 9999 if items else int(pg),
                "limit": len(items) or 12, "total": 999999}

    # ================================================================
    # ★ 改动 4：playerContent（智能 Referer，修复 surrit.com 限速）
    # ================================================================
    def playerContent(self, flag, id, vipFlags):
        url = str(id or "").strip()

        # 关联推荐前缀
        if url.startswith("rel$"):
            url = url[4:]

        parse = 0
        # 非视频链接时，尝试从详情页提取 m3u8（兜底）
        if url and not self._video_url_re.search(url):
            found = self.extract_m3u8(self.http_get(url))
            if found:
                url = found
            else:
                parse = 1

        # =====【核心修复】智能 Referer =====
        # 外部 CDN（如 surrit.com）期望 Referer = 详情页 host，不是硬编码的 thisav66.com
        headers = {
            "User-Agent": UA,
            "Accept": "*/*",
            "Connection": "keep-alive",
        }

        # 收集所有已知的 missav 系域名
        own_hosts = set()
        for d in DOMAINS:
            try:
                own_hosts.add(urlparse(d).netloc.lower())
            except Exception:
                pass
        try:
            own_hosts.add(urlparse(self.base).netloc.lower())
        except Exception:
            pass

        try:
            parsed = urlparse(url)
            hostname = parsed.netloc.lower()
        except Exception:
            parsed = None
            hostname = ""

        if hostname and hostname in own_hosts:
            # 自身域名：Referer 用自身
            headers["Referer"] = "%s://%s/" % (parsed.scheme, parsed.netloc)
            headers["Origin"] = "%s://%s" % (parsed.scheme, parsed.netloc)
        else:
            # 外部 CDN（surrit.com 等）：Referer 用当前实际访问的内容站 host
            # 这是本次修复的核心 —— 原代码错误地用了硬编码的 PLAY_REFERER
            headers["Referer"] = self.base + "/"
            headers["Origin"] = self.base

        return {"parse": parse, "url": url, "header": headers}

    def localProxy(self, param=None):
        try:
            p = param
            if isinstance(p, str):
                try:
                    p = json.loads(p)
                except Exception:
                    p = dict(urllib.parse.parse_qsl(p))
            if not isinstance(p, dict):
                p = {}
            target = p.get("url") or p.get("u") or ""
            if isinstance(target, list):
                target = target[0] if target else ""
            target = urllib.parse.unquote(str(target or "").strip())
            if not target.startswith("http"):
                return [404, "text/plain", b"bad url", {}]
            o = urllib.parse.urlparse(target)
            req = urllib.request.Request(target, headers={
                "User-Agent": UA,
                "Referer": "%s://%s/" % (o.scheme, o.netloc)})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return [r.status,
                        r.headers.get("Content-Type") or "application/octet-stream",
                        r.read(), {}]
        except Exception:
            return [502, "text/plain", b"proxy error", {}]

    def action(self, action=None):
        return {"msg": "MissAV v5.2 探测自愈 + 关联推荐 + 播放优化 运行正常"}

# 挂载探测补丁
auto_install(Spider, Config)
