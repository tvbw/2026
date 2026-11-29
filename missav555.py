#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
miss.py
v4 修复版：关联推荐平铺 + 播放缓冲优化 + 双线路兜底
修复：from/url 数量不匹配、baseHost 写死、视频 URL 误判、Referer 错误、超时拖慢详情页
"""
import sys
import os
import re
import json
import base64
import html as html_lib
import urllib.request
import urllib.parse
import http.cookiejar
import gzip
import zlib
import ssl
import time
import logging
import random
from urllib.parse import urlparse, urljoin, unquote
from concurrent.futures import ThreadPoolExecutor, as_completed

try:
    from base.spider import Spider as SpiderBase
except ImportError:
    class SpiderBase(object):
        def getCache(self, key): return None
        def setCache(self, key, value): return "fail"
        def delCache(self, key): return "fail"

LOG = logging.getLogger("publish_resolver")
if not LOG.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("[%(name)s] %(message)s"))
    LOG.addHandler(_h)
    LOG.setLevel(logging.INFO)

def unpack_packer(p, a, c, k):
    """
    纯 Python 实现 Dean Edwards Packer 解密器 (Base62 / 词典映射)
    零外部依赖，严格遵守平台开发规范
    """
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
    def replace_token(match):
        w = match.group(0)
        return d.get(w, w)
    return re.sub(r'\b\w+\b', replace_token, p)

# ==================================================================
# Config v3分层配置（miss专用）
# ==================================================================
class Config:
    SITE_NAME     = "MissAV"
    SITE_KEYWORDS = ["MissAV"]
    PLAY_FROM     = "MissAV"
    SITE_MARKERS  = (
        "/dm247/cn", "missav", "data-src", "og:image"
    )
    HOST_CACHE_KEY = "missav_host_v3"
    PUB_CACHE_KEY  = "missav_pub_v3"

    # 三级直达主页网址
    SEED_HOSTS = [
        "https://www.missav09.com",
        "https://www.thisav66.com",
        "https://www.missav888.cc",
    ]
    # 二级导航网址
    PUBLISH_URLS = [
        "https://x99dh.cc",
        "https://99dh.art",
        "https://99dh.net",
    ]
    # 一级导航跳转网址：无
    SECONDARY_PUBLISH_URLS = []

    FALLBACK_HOST = "https://www.missav123.nl"

    PUBLISH_TIMEOUT   = 12
    PROBE_TIMEOUT     = 12
    FAST_TIMEOUT      = 8
    PROBE_MIN_HTML    = 1200
    PROBE_MIN_ARTICLE = 1
    PROBE_PATHS       = ("/dm247/cn",)
    MAX_JUMP          = 3

    # 关联推荐配置
    RELATED_MAX_COUNT = 20
    SHUFFLE_RELATED = True   # True=随机打乱；False=页面原始顺序

    VALID_TLDS = {
        'com', 'net', 'org', 'cc', 'xyz', 'lol', 'vip', 'app', 'top', 'cn',
        'co', 'io', 'me', 'tv', 'club', 'site', 'online', 'info', 'biz',
        'pro', 'link', 'live', 'shop', 'fun', 'work', 'icu', 'life',
        'world', 'store', 'tech', 'space', 'website', 'host', 'pw', 'tk',
        'ml', 'ga', 'cf', 'gq', 'su', 'ws', 'ly', 'to', 'st', 'in', 'tw',
        'hk', 'jp', 'kr', 'ru', 'us', 'uk', 'de', 'fr', 'nl', 'eu', 'au',
        'ca', 'sg', 'my', 'sbs', 'bet', 'cam', 'one', 'plus', 'now',
        'today', 'pub', 'dev', 'cool', 'cloud',
    }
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
    EXTRA_BLACKLIST = ()
    VERIFY_SSL = False

    @classmethod
    def match_keyword(cls, text):
        if not text:
            return False
        for kw in cls.SITE_KEYWORDS:
            if kw in text:
                return True
        return False

# ==================================================================
# PublishResolver（同原版，仅 fetcher 适配器支持 timeout 透传）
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
        u = unquote(str(u or "")).strip().strip('"\' ')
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
        """适配器：调用spider传入的fetcher（即spider._fetch）"""
        res = self.fetch(url)
        if res.get("code") != 200:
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
        marker_hit = any((m.lower() in low) for m in self.cfg.SITE_MARKERS)
        return marker_hit or self.cfg.match_keyword(html)

    def _looks_like_publish(self, html):
        if not html:
            return False
        markers = ('发布页', '最新地址', '永久地址', 'x99dh', '99dh')
        return any(m in html for m in markers)

    def _extract_candidates(self, html, base_url=""):
        """MissAV定制：扫描base64密文块，解析json获取镜像站"""
        hosts, seen = [], set()
        b64_blocks = re.findall(r'["\']([A-Za-z0-9+/=]{100,})["\']', html)
        for b in b64_blocks:
            try:
                decoded = base64.b64decode(b).decode("utf-8", errors="ignore")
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

        # v3探测顺序 SEED -> PUBLISH -> SECONDARY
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
# auto_install（fetcher_wrapper 支持 timeout 透传）
# ==================================================================
def auto_install(SpiderCls, cfg=None):
    cfg = cfg or Config
    if getattr(SpiderCls, "_auto_install_done", False):
        return
    SpiderCls._auto_install_done = True
    original_init = getattr(SpiderCls, "init", None)

    def _resolve_host(self):
        """传入spider实例，fetcher直接绑定self._fetch，透传探测超时"""
        def fetcher_wrapper(url):
            return self._fetch(url, check_host=False, timeout=cfg.PROBE_TIMEOUT)
        resolver = PublishResolver(
            cfg, fetcher_wrapper,
            cache_get=getattr(self, "getCache", None),
            cache_set=getattr(self, "setCache", None),
        )
        return resolver.resolve()

    def _inject(self, host):
        self.baseHost = host
        LOG.info(f"【探测注入baseHost】{self.baseHost}")

    def _is_proxies_like(d):
        return isinstance(d, dict) and any(k in d for k in ("http", "https", "all"))

    def _build_extend(extend, host):
        if not host:
            return extend
        if isinstance(extend, dict):
            if _is_proxies_like(extend):
                return extend
            d = dict(extend)
            d.setdefault("host", host)
            return d
        if isinstance(extend, str) and extend.strip().startswith("{"):
            try:
                d = json.loads(extend)
                if _is_proxies_like(d):
                    return extend
                if isinstance(d, dict):
                    d.setdefault("host", host)
                    return json.dumps(d)
            except Exception:
                pass
        if not extend:
            return host
        return extend

    def _early_parse_proxies(self, extend):
        pass

    def patched_init(self, extend=""):
        _early_parse_proxies(self, extend)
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
            manual = raw_extend.get("host", "") or ""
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
                LOG.warning("自动解析 host 失败: %s", e)
        new_extend = _build_extend(extend, host)
        if original_init:
            try:
                original_init(self, new_extend)
            except TypeError:
                original_init(self)
        if host:
            _inject(self, host)

    SpiderCls.init = patched_init

# ==================================================================
# Spider类：业务代码
# ==================================================================
class Spider(SpiderBase):
    CONFIG = Config

    def __init__(self):
        super(Spider, self).__init__()
        self.defaultHost = "https://www.missav666.cc"
        self.baseHost = self.defaultHost
        self.tgGroup = "https://t.me/tvshare23"
        self.brandActor = "🦋88"
        self.brandDirector = "🦋 蝴蝶"
        self._ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
        self.options = {}
        self.ctx = ssl.create_default_context()
        self.ctx.check_hostname = False
        self.ctx.verify_mode = ssl.CERT_NONE
        self.cj = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.cj),
            urllib.request.HTTPSHandler(context=self.ctx)
        )
        # 复用的 packer 正则（避免重复编译）
        self._packer_re = re.compile(
            r"}\s*\(\s*['\"]([\s\S]*?)['\"]\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*['\"]([^'\"]+)['\"]"
            r"\.split\(['\"]\|['\"]\)"
        )
        self._video_url_re = re.compile(
            r'\.(m3u8|mp4|flv|mkv|avi|ts|mpd)(\?|#|$)', re.I
        )
        self._proxy_host_re = re.compile(
            r'https?://(([a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}(?::\d+)?)/'
        )
        self._jmpres_re = re.compile(r'https?://[^/]+/jmpres/')

    def init(self, extend=""):
        if isinstance(extend, dict):
            self.options = extend
        elif extend:
            try:
                self.options = json.loads(extend)
            except Exception:
                self.options = {}
        return True

    def getName(self):
        return "蝴蝶·MissAV自愈生产蜘蛛 v4"

    def isVideoFormat(self, url):
        low = (url or "").lower()
        return any(k in low for k in (".m3u8", ".mp4", ".flv", ".mkv", ".avi", ".ts", ".mpd", "index.png"))

    def manualVideoCheck(self):
        return False

    # --------------------------------------------------------------
    # 网络请求（增加 timeout 参数，错误重试不拖慢详情页）
    # --------------------------------------------------------------
    def _fetch(self, target_url, referer="", check_host=True, timeout=12):
        if not target_url:
            return {"code": 0, "text": "", "err": "", "final_url": ""}
        if target_url.startswith("//"):
            target_url = "https:" + target_url
        elif target_url.startswith("/"):
            target_url = self.baseHost + target_url
        headers = {
            "User-Agent": self._ua,
            "Referer": referer if referer else (self.baseHost + "/"),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Accept-Encoding": "gzip, deflate",
            "Connection": "keep-alive",
        }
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
                    self.delCache("missav_live_host")
                    target_url = re.sub(r'https?://[^/]+', self.baseHost, target_url)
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
                    self.delCache("missav_live_host")
                    target_url = re.sub(r'https?://[^/]+', self.baseHost, target_url)
                    continue
                return {"code": -1, "text": "", "err": str(e), "final_url": target_url}
        return {"code": -1, "text": "", "err": last_err, "final_url": target_url}

    # --------------------------------------------------------------
    # 代理 URL 构造（实例方法，动态绑定当前 baseHost）
    # --------------------------------------------------------------
    def _make_proxy_url(self, url):
        if not url:
            return url
        return self._proxy_host_re.sub(
            lambda m: f"{self.baseHost}/jmpres/{m.group(1)}/", url
        )

    def _extract_source_url(self, html_text):
        """从详情页中解出最高优先级直链（用于相关推荐直连播放）"""
        if not html_text:
            return ""
        packer_m = self._packer_re.search(html_text)
        if not packer_m:
            return ""
        try:
            p = packer_m.group(1)
            a = int(packer_m.group(2))
            c = int(packer_m.group(3))
            k = packer_m.group(4).split("|")
            unpacked = unpack_packer(p, a, c, k)
            for pat in (r"source1280\s*=\s*['\"]([^'\"]+)['\"]",
                        r"source842\s*=\s*['\"]([^'\"]+)['\"]",
                        r"source\s*=\s*['\"]([^'\"]+)['\"]"):
                m = re.search(pat, unpacked)
                if m:
                    return m.group(1)
        except Exception:
            pass
        return ""

    # --------------------------------------------------------------
    # 关联推荐：同目录提取，短超时，避免阻塞详情页
    # --------------------------------------------------------------
    def _get_related_videos(self, detail_url, limit=20, shuffle=False):
        res_list = []
        try:
            parse_o = urlparse(detail_url)
            path_parts = [p for p in parse_o.path.strip("/").split("/") if p]
            if len(path_parts) >= 3:
                cat_path = "/" + "/".join(path_parts[:-1]) + "/"
            else:
                cat_path = "/dm539/cn/new/"

            req_url = self.baseHost + cat_path
            resp = self._fetch(req_url, timeout=8)   # 短超时，失败不影响正片
            html = resp.get("text", "")
            vod_items = self._parse_vod_list(html)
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

    # --------------------------------------------------------------
    # 列表解析（沿用原版）
    # --------------------------------------------------------------
    def _parse_vod_list(self, html_text):
        vod_list = []
        seen_urls = set()
        if not html_text:
            return vod_list
        nav_codes_re = re.compile(
            r'^(new|today-hot|weekly-hot|monthly-hot|chinese-subtitle|release|uncensored-leak|'
            r'fc2|heyzo|tokyohot|1pondo|siro|luxu|gana|ara|scute|madou|vip|actresses|genres|'
            r'makers|search|ranking|maan|caribbeancom|caribbeancompr|10musume|pacopacomama|'
            r'gachinco|xxxav|marriedslash|naughty4610|naughty0930|twav|furuke)$',
            re.I
        )
        re_main = re.compile(
            r'href=["\']([^"\']*/cn/([a-zA-Z0-9][a-zA-Z0-9_-]*))["\'][^>]*>\s*'
            r'(?:<video[\s\S]*?</video>\s*)?'
            r'<img[\s\S]*?data-src=["\']([^"\']+)["\'][\s\S]*?alt=["\']([^"\']+)["\']',
            re.I
        )
        for m in re_main.finditer(html_text):
            clean_url = (m.group(1) or "").strip()
            code = (m.group(2) or "").lower()
            if not code or clean_url in seen_urls or nav_codes_re.match(code):
                continue
            seen_urls.add(clean_url)
            pic = (m.group(3) or "").strip() or ("https://fourhoi.mrstcdn.store/%s/cover-t.jpg" % code)
            title = (m.group(4) or "").strip()
            if not title or title.lower() == code:
                title = code.upper()
            full_vod_id = clean_url if clean_url.startswith("http") else urllib.parse.urljoin(self.baseHost, clean_url)
            vod_list.append({
                "vod_id": full_vod_id,
                "vod_name": title,
                "vod_pic": pic,
                "vod_remarks": code.upper(),
                "style": {"type": "rect", "ratio": 1.78}
            })
        if vod_list:
            return vod_list
        re2 = re.compile(
            r'<a[^>]+href=["\']([^"\']*/cn/([a-zA-Z0-9][a-zA-Z0-9_-]*))["\'][^>]*alt=["\']([^"\']*)["\'][^>]*>([\s\S]*?)</a>',
            re.I
        )
        for m in re2.finditer(html_text):
            clean_url = (m.group(1) or "").strip()
            code = (m.group(2) or "").lower()
            if not code or clean_url in seen_urls or nav_codes_re.match(code):
                continue
            if re.search(r'actresses|genres|makers|vip|ranking|search', clean_url, re.I):
                continue
            seen_urls.add(clean_url)
            title = (m.group(3) or "").strip()
            if not title:
                title = re.sub(r'<[^>]+>', '', m.group(4) or "").strip()
            if not title or title.lower() == code:
                title = code.upper()
            full_vod_id = clean_url if clean_url.startswith("http") else urllib.parse.urljoin(self.baseHost, clean_url)
            vod_list.append({
                "vod_id": full_vod_id,
                "vod_name": title,
                "vod_pic": "https://fourhoi.mrstcdn.store/%s/cover-t.jpg" % code,
                "vod_remarks": code.upper(),
                "style": {"type": "rect", "ratio": 1.78}
            })
        return vod_list

    # --------------------------------------------------------------
    # 首页 / 分类 / 搜索（沿用原版）
    # --------------------------------------------------------------
    def homeContent(self, filter):
        result = {
            "class": [
                {"type_name": "✨新作上市", "type_id": "/dm635/cn/release"},
                {"type_name": "👑HEYZO", "type_id": "/dm2208642/cn/heyzo"},
                {"type_name": "♨️东京热", "type_id": "/dm42/cn/tokyohot"},
                {"type_name": "🔞一本道", "type_id": "/dm5199603/cn/1pondo"},
                {"type_name": "💎FC2", "type_id": "/dm597/cn/fc2"},
                {"type_name": "🔓无码流出", "type_id": "/dm817/cn/uncensored-leak"},
                {"type_name": "🔥最近更新", "type_id": "/dm539/cn/new"},                
                {"type_name": "⭐今日热门", "type_id": "/dm301/cn/today-hot"},
                {"type_name": "📊本週热门", "type_id": "/dm170/cn/weekly-hot"},
                {"type_name": "🏆本月热门", "type_id": "/dm273/cn/monthly-hot"},
                {"type_name": "💬中文字幕", "type_id": "/dm278/cn/chinese-subtitle"}
            ]
        }
        if filter:
            result["filters"] = {}
        return result

    def homeVideoContent(self):
        res = self.categoryContent("/dm539/cn/new", "1", False, {})
        return {"list": res.get("list", [])}

    def categoryContent(self, tid, pg, filter, extend):
        del filter
        extend = extend if isinstance(extend, dict) else {}
        route = str(tid).strip()
        page_int = int(pg) if str(pg).isdigit() else 1
        clean_route = route.rstrip("/")
        if page_int > 1:
            req_url = "%s%s?page=%d" % (self.baseHost, clean_route, page_int)
        else:
            req_url = "%s%s" % (self.baseHost, clean_route)
        res = self._fetch(req_url)
        html_text = res.get("text", "")
        if not html_text:
            return {"page": page_int, "pagecount": 1, "limit": 0, "total": 0, "list": []}
        vod_list = self._parse_vod_list(html_text)
        page_count = page_int + 1 if len(vod_list) >= 12 else page_int
        if page_count < 1:
            page_count = 1
        return {
            "page": page_int,
            "pagecount": page_count,
            "limit": len(vod_list),
            "total": 9999,
            "list": vod_list
        }

    # --------------------------------------------------------------
    # 详情页：修复 from/url 数量不匹配 + 双线路兜底
    # --------------------------------------------------------------
    def detailContent(self, ids):
        raw_id = ids[0] if isinstance(ids, (list, tuple)) else str(ids)
        target_url = str(raw_id).strip()
        if not target_url.startswith("http"):
            target_url = urllib.parse.urljoin(self.baseHost, target_url)
        res = self._fetch(target_url)
        html_text = res.get("text", "")
        if not html_text:
            return {"list": []}

        title_m = re.search(r'<title>(.*?)</title>', html_text, re.I)
        raw_title = title_m.group(1).strip() if title_m else "精彩视频"
        vod_name = raw_title.split(" - ")[0].strip()
        poster_m = re.search(
            r'<meta\s+property=["\']og:image["\']\s+content=["\']([^"\']+)["\']',
            html_text, re.I)
        vod_pic = poster_m.group(1).strip() if poster_m else ""

        packer_m = self._packer_re.search(html_text)
        from_list, url_list = [], []

        if packer_m:
            p = packer_m.group(1)
            a = int(packer_m.group(2))
            c = int(packer_m.group(3))
            k = packer_m.group(4).split("|")
            unpacked = unpack_packer(p, a, c, k)

            src_1080 = re.search(r"source1280\s*=\s*['\"]([^'\"]+)['\"]", unpacked)
            src_720  = re.search(r"source842\s*=\s*['\"]([^'\"]+)['\"]", unpacked)
            src_auto = re.search(r"source\s*=\s*['\"]([^'\"]+)['\"]", unpacked)

            # 每个清晰度提供「原线」+「代理」双线路，原线兜底缓冲超时
            if src_1080:
                u = src_1080.group(1)
                from_list.append("1080P原线"); url_list.append(f"正片${u}")
                from_list.append("1080P代理"); url_list.append(f"正片${self._make_proxy_url(u)}")
            if src_720:
                u = src_720.group(1)
                from_list.append("720P原线"); url_list.append(f"正片${u}")
                from_list.append("720P代理"); url_list.append(f"正片${self._make_proxy_url(u)}")
            if src_auto:
                u = src_auto.group(1)
                from_list.append("自适应原线"); url_list.append(f"正片${u}")
                from_list.append("自适应代理"); url_list.append(f"正片${self._make_proxy_url(u)}")

        if not from_list:
            from_list.append("官方原线")
            url_list.append(f"正片${target_url}")

        # ========== 关联推荐：用 # 拼进每条已存在线路内（不新增线路） ==========
        related_items = self._get_related_videos(
            target_url,
            limit=self.CONFIG.RELATED_MAX_COUNT,
            shuffle=self.CONFIG.SHUFFLE_RELATED
        )
        if related_items:
            rel_episodes = "#".join([
                f"【相关{i+1:02d}】{ri.get('remark','')} {ri.get('name','')}$rel${ri.get('url','')}"
                for i, ri in enumerate(related_items)
            ])
            for i in range(len(url_list)):
                if url_list[i]:
                    url_list[i] = url_list[i] + "#" + rel_episodes
                else:
                    url_list[i] = rel_episodes

        play_from = "$$$".join(from_list)
        play_url  = "$$$".join(url_list)

        intro_desc = (
            "【🦋 官方交流群: %s】\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            "【当前接入节点】: %s (动态自愈引擎已就绪)\n"
            "影片标题：%s\n"
            "同目录关联条目：%d条"
        ) % (self.tgGroup, self.baseHost, vod_name, len(related_items))
        escaped_desc = intro_desc.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

        return {
            "list": [{
                "vod_id": target_url,
                "vod_name": vod_name,
                "vod_pic": vod_pic,
                "vod_actor": self.brandActor,
                "vod_director": self.brandDirector,
                "vod_remarks": "HD高清",
                "vod_content": escaped_desc,
                "vod_play_from": play_from,
                "vod_play_url": play_url
            }]
        }

    # --------------------------------------------------------------
    # 播放：动态修正 baseHost / 正则识别视频 / Referer 智能设置
    # --------------------------------------------------------------
    def playerContent(self, flag, id, vipFlags):
        play_url = str(id).strip()
        headers = {
            "User-Agent": self._ua,
            "Referer": self.baseHost + "/",
            "Accept": "*/*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        }

        # 相关推荐：先尝试直接提取直链播放，失败再 parse=1 交给上层壳嗅探
        if play_url.startswith("rel$"):
            detail_url = play_url[4:]
            try:
                res = self._fetch(detail_url, timeout=10)
                html_text = res.get("text", "")
                direct = self._extract_source_url(html_text)
                if direct:
                    # 动态修正代理域名（host 自愈后旧 jmpres 前缀不再可用）
                    if "/jmpres/" in direct:
                        direct = self._jmpres_re.sub(
                            f"{self.baseHost}/jmpres/", direct, count=1
                        )
                    return {
                        "parse": 0, "jx": 0,
                        "url": direct,
                        "header": headers
                    }
            except Exception:
                pass
            return {
                "parse": 1, "jx": 0,
                "url": detail_url,
                "header": headers
            }

        # 动态修正 baseHost：host 自愈后旧播放 URL 也不会挂
        if "/jmpres/" in play_url:
            play_url = self._jmpres_re.sub(
                f"{self.baseHost}/jmpres/", play_url, count=1
            )

        # 视频 URL 识别（容忍 ?query / #fragment）
        is_video = bool(self._video_url_re.search(play_url))

        # 原线视频：Referer 用源站 host，避免被 CDN 防盗链拒绝
        if is_video and "/jmpres/" not in play_url:
            m = re.match(r'(https?://[^/]+)/', play_url)
            if m:
                headers["Referer"] = m.group(1) + "/"

        return {
            "parse": 0 if is_video else 1,
            "jx": 0,
            "url": play_url,
            "header": headers
        }

    def searchContent(self, key, quick, pg="1"):
        page_int = int(pg) if str(pg).isdigit() else 1
        encoded_key = urllib.parse.quote(key)
        if page_int > 1:
            search_url = "%s/cn/search/%s?page=%d" % (self.baseHost, encoded_key, page_int)
        else:
            search_url = "%s/cn/search/%s" % (self.baseHost, encoded_key)
        res = self._fetch(search_url)
        html_text = res.get("text", "")
        if not html_text:
            return {"page": page_int, "pagecount": 1, "limit": 0, "total": 0, "list": []}
        vod_list = self._parse_vod_list(html_text)
        return {
            "page": page_int,
            "pagecount": page_int + 1 if len(vod_list) >= 12 else page_int,
            "limit": len(vod_list),
            "total": 9999,
            "list": vod_list
        }

    def action(self, action):
        return {"msg": "MissAV自愈生产蜘蛛 v4 运行正常"}

    def liveContent(self):
        return ""

    def localProxy(self, params):
        return [404, "text/plain; charset=utf-8", "Proxy not configured"]

    def destroy(self):
        self.options = {}

# 挂载探测补丁
auto_install(Spider, Config)
