# -*- coding: utf-8 -*-
# ===========================================================================
#  黄果漫剧（huangguo）TVBox Python 源
#
#  2026-12-16 改版：
#    - 域名发现统一走"导航发布页通用标准模板 v3"
#        SEED_HOSTS       三级直达（kkqyuksv.cc 泛解析）→ 最先探测
#        PUBLISH_URLS     二级导航（huangguoac.net / hgac13.com）
#        SECONDARY_PUBLISH_URLS  一级跳转（huangguoac.pages.dev）
#      auto_install 自动把解析出的 host 注入 self.host / extend.host
#    - 分类目录不再硬编码：从首页导航 <a href="/{slug}/"> 自动提取，
#      再用 /api/videos/category/{slug} 探测类型（有 API→视频，否则漫画）
#    - 保留 publish.js 前缀池逻辑作为辅助候选
#    - 其余（视频 API / 详情 / 播放 / 漫画章节 / 图片域替换 / 搜索）逻辑不变
#
#  挂载示例：
#   {"key":"huangguo","name":"黄果漫剧","type":3,"api":"...","searchable":1,
#    "quickSearch":1,"filterable":1}
# ===========================================================================

import base64
import html as _html
import json
import logging
import random
import re
import ssl
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse, urljoin, unquote

try:
    import requests
except Exception:
    requests = None

try:
    from lxml import etree as _etree
except Exception:
    _etree = None

from base.spider import Spider

UA = ('Mozilla/5.0 (Linux; Android 13; SM-G991B) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36')

PUBLISH_URL = 'https://huangguoac.pages.dev/publish.js'

# 系统路径（不当作分类目录）
_SYS_SLUGS = {
    'topics', 'ranks', 'search', 'comic', 'video', 'api',
    'login', 'register', 'user', 'about', 'contact', 'help',
    'terms', 'privacy', 'tag', 'tags', 'category', 'categories',
    'ep', 'play', 'detail', 'index', 'home', 'publish',
    'assets', 'static', 'public', 'images', 'img',
    'favicon.ico', 'robots.txt', 'sitemap.xml',
}

_DEFAULT_CATS = [('ai-manju', '原创漫剧'), ('lifan-dongman', '里番动漫')]

PAGE_SIZE = 18
SEARCH_SIZE = 20


# ==================================================================
# ① 站点配置（换站只改这里）
# ==================================================================
class Config:
    SITE_NAME = "黄果漫剧"
    SITE_KEYWORDS = ["黄果漫剧", "huangguo"]
    PLAY_FROM = "黄果漫剧"
    SITE_MARKERS = (
        "黄果漫剧", "hg-comic-feed-card", "hg-comic-hero",
        "hg-reader-pages", "hg-topic-card",
    )
    HOST_CACHE_KEY = "huangguo_host_v3"
    PUB_CACHE_KEY = "huangguo_pub_v3"

    # 三级直达（kkqyuksv.cc 泛解析，最先探测）
    SEED_HOSTS = [
        "https://hust.kkqyuksv.cc/",
        "https://ua0wk.kkqyuksv.cc/",
        "https://j1mr.kkqyuksv.cc/",
        "https://d7yit.kkqyuksv.cc/",
    ]
    # 二级导航（有效期中等）
    PUBLISH_URLS = [
        "https://huangguoac.net/",
        "https://hgac13.com/",
    ]
    # 一级跳转（有效期最长）
    SECONDARY_PUBLISH_URLS = [
        "https://huangguoac.pages.dev/",
    ]

    FALLBACK_HOST = None

    PUBLISH_TIMEOUT = 12
    PROBE_TIMEOUT = 12
    FAST_TIMEOUT = 8
    PROBE_MIN_HTML = 1500
    PROBE_MIN_ARTICLE = 1
    PROBE_PATHS = ("/",)
    MAX_JUMP = 3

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

    HEADERS = {
        "User-Agent": UA,
        "Accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,"
                   "image/avif,image/webp,image/apng,*/*;q=0.8"),
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Connection": "keep-alive",
        "Cache-Control": "no-cache",
    }
    VERIFY_SSL = False

    @classmethod
    def match_keyword(cls, text):
        if not text:
            return False
        for kw in cls.SITE_KEYWORDS:
            try:
                if hasattr(kw, "search"):
                    if kw.search(text):
                        return True
                elif kw and kw in text:
                    return True
            except Exception:
                continue
        return False


# ==================================================================
# ② 发布页解析器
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
        try:
            return self.fetch(url, timeout=timeout, allow_redirects=allow_redirects)
        except TypeError:
            try:
                return self.fetch(url, timeout=timeout)
            except Exception as e:
                self.log.debug("fetch 异常 %s: %s", url, e)
                return None
        except Exception as e:
            self.log.debug("fetch 异常 %s: %s", url, e)
            return None

    def _is_blocked(self, html):
        if not html:
            return False
        low = html.lower()
        markers = (
            'just a moment', 'cf-browser-verification', 'cf-challenge',
            'checking your browser', '__cf_chl_', 'ddos-guard',
            'cf-ray', 'cloudflare-nginx', 'enable javascript and cookies',
            '请开启 javascript', '请启用 javascript', '请稍候',
        )
        return any(m in low for m in markers)

    def _site_ok(self, html):
        if not html or len(html) < self.cfg.PROBE_MIN_HTML:
            return False
        if self._is_blocked(html):
            return False
        low = html.lower()
        article_cnt = low.count("<article")
        marker_hit = any((m.lower() in low) for m in self.cfg.SITE_MARKERS)
        has_article = (article_cnt >= self.cfg.PROBE_MIN_ARTICLE) or marker_hit
        return has_article or self.cfg.match_keyword(html)

    def _looks_like_publish(self, html):
        if not html:
            return False
        markers = ('发布页', '最新地址', '永久地址', '新地址',
                   '收藏本站', '请收藏', '防走失', '导航页')
        return any(m in html for m in markers)

    def _extract_candidates(self, html, base_url=""):
        if not html:
            return []
        html = html[:100000]
        hosts, seen = [], set()

        def _add(raw):
            h = self._normalize_url(raw, base_url)
            h = self._origin(h)
            if not h:
                return
            hl = h.lower()
            if any(b in hl for b in self.cfg.DOMAIN_BLACKLIST):
                return
            if any(b in hl for b in getattr(self.cfg, "EXTRA_BLACKLIST", ())):
                return
            if self._is_publish_origin(h):
                return
            if h in seen:
                return
            seen.add(h)
            hosts.append(h)

        for m in re.finditer(r'<a\b[^>]+href=["\']([^"\']+)["\']', html, re.I):
            _add(m.group(1))
        for m in re.finditer(r'https?://[^\s"\'<>()\[\]{},;]+', html):
            _add(m.group(0))
        for m in re.finditer(r'["\'](https?://[^"\']+)["\']', html):
            _add(m.group(1))
        for b64_match in re.finditer(r'["\']([A-Za-z0-9+/=]{80,})["\']', html):
            try:
                decoded = base64.b64decode(b64_match.group(1)).decode("utf-8", "ignore")
                for m in re.finditer(r'(https?://[^\s"\']+)', decoded):
                    _add(m.group(1))
            except Exception:
                continue
        for m in re.finditer(
            r'(?:新地址|新网址|永久地址|最新地址|最新域名|官方入口|请访问|访问地址|'
            r'线路[一二三四五六七八九十\d]+)[：:\s]*'
            r'((?:https?://)?[a-zA-Z0-9][a-zA-Z0-9.\-]{3,}\.[a-zA-Z]{2,10})',
            html
        ):
            u = m.group(1)
            if not u.startswith("http"):
                u = "https://" + u
            _add(u)
        for m in re.finditer(
            r'(?<![\w.\-])((?:[a-zA-Z0-9](?:[a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,10})(?![\w.\-])',
            html
        ):
            d = m.group(1).lower().strip('.')
            if d.split('.')[-1] not in self.cfg.VALID_TLDS:
                continue
            _add("https://" + d)
        return hosts[:30]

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
            if r is None or r.status_code != 200:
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
            r = self._fetch(url, timeout or self.cfg.PROBE_TIMEOUT,
                            allow_redirects=True)
            if r is None or r.status_code != 200:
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
            ex = ThreadPoolExecutor(max_workers=min(8, len(hosts)))
        except Exception:
            return ""
        try:
            futs = {ex.submit(self._probe_one, h): h for h in hosts}
            try:
                for f in as_completed(futs, timeout=self.cfg.PROBE_TIMEOUT + 5):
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
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", "ignore")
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
            r = self._fetch(pub_cached.rstrip("/") + "/",
                            self.cfg.FAST_TIMEOUT, allow_redirects=True)
            if r is not None and r.status_code == 200:
                final_url = (getattr(r, "url", None) or pub_cached).rstrip("/")
                if not self._is_publish_origin(final_url) and self._site_ok(r.text):
                    self.log.info("[PUB缓存] 直达内容站: %s", final_url)
                    self._write_cache(self.cfg.HOST_CACHE_KEY, {"host": final_url})
                    return final_url
                hit = self._probe_hosts(
                    self._extract_candidates(r.text or "", final_url))
                if hit:
                    self.log.info("[PUB缓存] %s → 命中 %s", pub_cached, hit)
                    self._write_cache(self.cfg.HOST_CACHE_KEY, {"host": hit})
                    return hit
            self.log.info("[PUB缓存] 失效: %s", pub_cached)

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
# ③ auto_install（零侵入挂载）
# ==================================================================
def auto_install(SpiderCls, cfg=None):
    cfg = cfg or Config
    if getattr(SpiderCls, "_auto_install_done", False):
        return
    SpiderCls._auto_install_done = True
    original_init = getattr(SpiderCls, "init", None)

    def _resolve_host(self):
        def _fetch(url, timeout=None, allow_redirects=True):
            try:
                if requests is None:
                    return None
                return requests.get(
                    url,
                    headers=getattr(self, "headers", None) or dict(cfg.HEADERS),
                    proxies=getattr(self, "proxies", None) or {},
                    timeout=timeout or cfg.PROBE_TIMEOUT,
                    verify=getattr(cfg, "VERIFY_SSL", False),
                    allow_redirects=allow_redirects,
                )
            except Exception:
                return None
        resolver = PublishResolver(
            cfg, _fetch,
            cache_get=getattr(self, "getCache", None),
            cache_set=getattr(self, "setCache", None),
        )
        return resolver.resolve()

    def _inject(self, host):
        for attr in ("host", "baseUrl", "base_url", "url",
                     "siteUrl", "main_url", "domain", "api"):
            if hasattr(self, attr):
                try:
                    setattr(self, attr, host)
                except Exception:
                    pass
        try:
            self.host = host
        except Exception:
            pass
        try:
            if not getattr(self, "headers", None):
                self.headers = dict(cfg.HEADERS)
            self.headers.update({"Origin": host, "Referer": host + "/"})
        except Exception:
            pass
        try:
            if not hasattr(self, "proxies") or self.proxies is None:
                self.proxies = {}
        except Exception:
            pass
        for hook_name in ("_detect_cdn_host", "_on_host_injected", "_after_host_inject"):
            hook = getattr(self, hook_name, None)
            if callable(hook):
                try:
                    hook()
                except Exception as e:
                    LOG.debug("%s 执行失败: %s", hook_name, e)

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
            return extend
        if not extend:
            return host
        return extend

    def _early_parse_proxies(self, extend):
        try:
            if isinstance(extend, dict) and _is_proxies_like(extend):
                self.proxies = dict(extend)
            elif isinstance(extend, str) and extend.strip().startswith("{"):
                d = json.loads(extend)
                if _is_proxies_like(d):
                    self.proxies = d
        except Exception:
            pass

    def patched_init(self, extend="", *args, **kwargs):
        _early_parse_proxies(self, extend)
        host = ""
        try:
            host = _resolve_host(self)
        except Exception as e:
            LOG.warning("自动解析 host 失败: %s", e)
        new_extend = _build_extend(extend, host)
        if original_init:
            try:
                original_init(self, new_extend, *args, **kwargs)
            except TypeError:
                try:
                    original_init(self, new_extend)
                except TypeError:
                    original_init(self)
        if host:
            _inject(self, host)
            try:
                print(f"使用站点: {host}")
            except Exception:
                pass

    SpiderCls.init = patched_init


# ==================================================================
# ④ Spider 主体
# ==================================================================
class Spider(Spider):
    name = '黄果漫剧'
    host = ''

    # ------------------------------------------------------------ 生命周期
    def __init__(self):
        self._cfg_host = ''
        self._base = ''
        self._domains = []
        self._resolving = False
        self._cache = {}
        self._cats_cache = None
        self._tid_class_cache = {}

    def init(self, extend=''):
        self.extend = extend
        self._cfg_host = ''
        try:
            cfg = {}
            if extend:
                cfg = json.loads(extend) if isinstance(extend, str) else dict(extend)
            if cfg.get('host'):
                h = str(cfg['host']).strip().rstrip('/')
                if h and not h.startswith('http'):
                    h = 'https://' + h
                self._cfg_host = h
        except Exception as e:
            self._log('init config error: %s' % e)
        return self

    def destroy(self):
        self._cache = {}
        self._cats_cache = None
        self._tid_class_cache = {}

    def getName(self):
        return self.name

    # ------------------------------------------------------------ 基础工具
    def _log(self, msg):
        try:
            print(f"[huangguo] {msg}", file=sys.stderr)
        except Exception:
            pass

    @staticmethod
    def _loads(txt):
        if not txt:
            return None
        t = txt.strip()
        if not t or t.startswith('<'):
            return None
        try:
            return json.loads(t)
        except Exception:
            return None

    @staticmethod
    def _ok(d):
        return isinstance(d, dict) and int(d.get('status') or 0) == 1

    def _headers(self, json_mode=False):
        base = self._base or self._cfg_host or getattr(self, 'host', '') or ''
        if base and not base.startswith('http'):
            base = 'https://' + base
        if not base and Config.SEED_HOSTS:
            base = Config.SEED_HOSTS[0]
        base = (base or 'https://huangguoac.net').rstrip('/')
        h = {
            'User-Agent': UA,
            'Accept-Language': 'zh-CN,zh;q=0.9',
            'Referer': base + '/',
        }
        if json_mode:
            h['Accept'] = 'application/json, text/plain, */*'
        else:
            h['Accept'] = 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8'
        return h

    def _http_get(self, url, headers=None, timeout=10):
        h = self._headers()
        if headers:
            h.update(headers)
        if hasattr(self, 'fetch'):
            try:
                r = self.fetch(url, headers=h, timeout=timeout)
            except TypeError:
                try:
                    r = self.fetch(url, None, None, h, timeout)
                except Exception:
                    r = None
            except Exception:
                r = None
            if isinstance(r, bytes):
                r = r.decode('utf-8', 'replace')
            if isinstance(r, str) and r.strip():
                return r
        if requests is not None:
            try:
                r = requests.get(url, headers=h, timeout=timeout, verify=False)
                if r.status_code == 200 and r.text.strip():
                    return r.text
            except Exception:
                pass
        try:
            req = urllib.request.Request(url, headers=h)
            ctx = ssl._create_unverified_context()
            return urllib.request.urlopen(req, timeout=timeout, context=ctx).read().decode('utf-8', 'replace')
        except Exception:
            return ''

    def _cached_get(self, url, headers=None, ttl=120):
        now = time.time()
        hit = self._cache.get(url)
        if hit and now - hit[0] < ttl:
            return hit[1]
        txt = self._http_get(url, headers)
        if txt:
            self._cache[url] = (now, txt)
        return txt

    @staticmethod
    def _fix_url(u):
        if not u:
            return ''
        u = _html.unescape(u).strip()
        if u.startswith('//'):
            return 'https:' + u
        return u

    @staticmethod
    def _pic(u):
        u = Spider._fix_url(u)
        m = re.match(r'^https?://(?:[a-z0-9-]+\.)*qnlycc\.cn(/[^?#]*)?', u, re.I)
        if not m:
            return u
        return 'https://imgpublic.ycomesc.live' + (m.group(1) or '')

    # ------------------------------------------------------------ 动态地址
    def _add_candidate(self, out, u):
        if not u:
            return
        u = str(u).strip().rstrip('/')
        if not u:
            return
        if not u.startswith('http'):
            u = 'https://' + u
        if u not in out:
            out.append(u)

    def _publish_candidates(self):
        """保留原 publish.js 前缀池逻辑作为辅助候选"""
        out = []
        txt = self._cached_get(PUBLISH_URL, {'Accept': '*/*'}, ttl=600)
        if not txt:
            return out
        prefix, forever = [], []
        for m in re.finditer(r'subdomains\s*=\s*\[(.*?)\]', txt, re.S):
            for s in re.findall(r'[\'"]([a-z0-9]{2,12})[\'"]', m.group(1)):
                if s not in prefix:
                    prefix.append(s)
        for m in re.finditer(r'(?:foreverUrls|otherUrls)\s*=\s*\[(.*?)\]', txt, re.S):
            for u in re.findall(r'[\'"](https?://[^\'"]+)[\'"]', m.group(1)):
                if u not in forever:
                    forever.append(u)
        if not prefix:
            prefix = ['thu', 'pku', 'fdu', 'sjtu', 'zju']
        random.shuffle(prefix)
        chars = 'abcdefghijklmnopqrstuvwxyz0123456789'
        sample = prefix[:4]
        for _ in range(2):
            sample.append(''.join(random.choice(chars) for _ in range(5)))
        for pre in sample:
            for suf in ('kkqyuksv.cc',):
                self._add_candidate(out, 'https://%s.%s' % (pre, suf))
        for u in forever:
            self._add_candidate(out, u)
        return out

    def _candidates(self):
        out = []
        self._add_candidate(out, self._cfg_host)
        h = getattr(self, 'host', '')
        if h:
            if not h.startswith('http'):
                h = 'https://' + h
            self._add_candidate(out, h)
        for u in self._domains:
            self._add_candidate(out, u)
        for u in Config.SEED_HOSTS:
            self._add_candidate(out, u)
        for u in Config.PUBLISH_URLS:
            self._add_candidate(out, u)
        for u in Config.SECONDARY_PUBLISH_URLS:
            self._add_candidate(out, u)
        for u in self._publish_candidates():
            self._add_candidate(out, u)
        return out

    def _probe(self, base):
        txt = self._http_get(
            base + '/api/videos/category/ai-manju?page=1&size=1',
            {'Accept': 'application/json'}, 8)
        return self._ok(self._loads(txt))

    def _resolve(self):
        if self._resolving:
            return self._base
        self._resolving = True
        try:
            cands = self._candidates()
            for base in cands[:12]:
                if self._probe(base):
                    self._base = base
                    self._domains = [base] + [c for c in cands if c != base]
                    self._log('base -> %s' % base)
                    return base
            self._log('resolve failed (%d candidates)' % len(cands))
        except Exception as e:
            self._log('resolve error: %s' % e)
        finally:
            self._resolving = False
        return self._base

    def _ensure_base(self):
        if not self._base:
            # 1) extend.host（auto_install 也会写到这里）
            for src in (self._cfg_host, getattr(self, 'host', '')):
                if src:
                    if not src.startswith('http'):
                        src = 'https://' + src
                    self._base = src.rstrip('/')
                    self._domains = [self._base]
                    break
        if not self._base:
            self._resolve()
        return self._base

    def _rotate(self):
        if len(self._domains) > 1:
            self._domains.append(self._domains.pop(0))
            self._base = self._domains[0]

    def _get_json(self, path):
        self._ensure_base()
        bases = list(self._domains) or ([self._base] if self._base else [])
        for base in bases[:6]:
            d = self._loads(self._cached_get(base + path, {'Accept': 'application/json'}))
            if isinstance(d, dict):
                if self._base != base:
                    self._base = base
                    self._domains = [base] + [b for b in self._domains if b != base]
                return d
            self._rotate()
        self._resolve()
        if self._base:
            return self._loads(self._cached_get(self._base + path, {'Accept': 'application/json'}))
        return None

    def _get_html(self, path):
        self._ensure_base()
        bases = list(self._domains) or ([self._base] if self._base else [])
        for _ in range(min(len(bases), 6)):
            base = self._domains[0] if self._domains else self._base
            if not base:
                break
            txt = self._cached_get(base + path)
            if txt and len(txt) > 1000 and (
                '黄果漫剧' in txt or 'hg-comic-feed-card' in txt
                or 'hg-comic' in txt or 'huangguo' in txt.lower()
            ):
                if self._base != base:
                    self._base = base
                return txt
            self._rotate()
        self._resolve()
        if self._base:
            return self._cached_get(self._base + path)
        return ''

    # ------------------------------------------------------------ 自动分类目录
    def _get_categories(self):
        """从首页导航自动提取分类 (slug, name)，带缓存"""
        if self._cats_cache:
            return self._cats_cache
        cats = []
        try:
            h = self._get_html('/')
            if h:
                cats = self._extract_nav_categories(h)
        except Exception as e:
            self._log('get_categories error: %s' % e)
        if not cats:
            self._log('categories fallback to default')
            cats = list(_DEFAULT_CATS)
        self._cats_cache = cats
        self._log('categories -> %s' % ', '.join('%s(%s)' % (s, n) for s, n in cats))
        return cats

    def _extract_nav_categories(self, h):
        """从 HTML 导航中提取分类目录"""
        if not h:
            return []
        cats = []
        seen = set()
        # 优先在 nav/header 里找
        segments = []
        for pat in (r'<nav[^>]*>([\s\S]*?)</nav>',
                    r'<header[^>]*>([\s\S]*?)</header>'):
            segments.extend(re.findall(pat, h, re.I))
        if not segments:
            segments = [h]
        for seg in segments:
            for m in re.finditer(
                r'<a[^>]+href=["\'](?:https?://[^"\']+)?/([a-z0-9][a-z0-9\-]{1,30})/["\'][^>]*>([\s\S]*?)</a>',
                seg, re.I
            ):
                slug = m.group(1).lower()
                if slug in _SYS_SLUGS:
                    continue
                if slug in seen:
                    continue
                name = _html.unescape(re.sub(r'<[^>]+>', '', m.group(2))).strip()
                if not name or len(name) > 20:
                    continue
                seen.add(slug)
                cats.append((slug, name))
                if len(cats) >= 20:
                    break
        return cats

    def _is_video_tid(self, tid):
        """探测 slug 是否为视频类（有 /api/videos/category API）"""
        if not tid:
            return False
        if tid in self._tid_class_cache:
            return self._tid_class_cache[tid]
        is_v = False
        try:
            self._ensure_base()
            if self._base:
                d = self._loads(self._cached_get(
                    self._base + '/api/videos/category/%s?page=1&size=1' % tid,
                    {'Accept': 'application/json'}, ttl=3600))
                is_v = self._ok(d)
        except Exception as e:
            self._log('is_video_tid %s error: %s' % (tid, e))
            is_v = False
        self._tid_class_cache[tid] = is_v
        return is_v

    # ------------------------------------------------------------ 列表解析
    def _parse_cards(self, h, limit=0, kind=None):
        out = []
        seen = set()
        if not h:
            return out
        if _etree is not None:
            try:
                doc = _etree.HTML(h)
                for div in doc.xpath('//div[contains(@class,"hg-comic-feed-card")]'):
                    href = ''
                    for x in div.xpath('.//a/@href'):
                        if re.search(r'/(?:video|comic)/\d+/', x):
                            href = x
                            break
                    m = re.search(r'/(video|comic)/(\d+)/', href) if href else None
                    if not m or (kind and m.group(1) != kind):
                        continue
                    vid = ('c' + m.group(2)) if m.group(1) == 'comic' else m.group(2)
                    if vid in seen:
                        continue
                    seen.add(vid)
                    title = ''.join(div.xpath('.//h3//text()')).strip()
                    pic = div.xpath('.//img/@data-src') or div.xpath('.//img/@src')
                    rem = ''.join(
                        div.xpath('.//span[contains(@class,"hg-comic-feed-card__episode")]//text()')
                    ).strip()
                    out.append({
                        'vod_id': vid,
                        'vod_name': _html.unescape(title),
                        'vod_pic': self._pic(pic[0]) if pic else '',
                        'vod_remarks': _html.unescape(rem),
                    })
                    if limit and len(out) >= limit:
                        break
            except Exception as e:
                self._log('etree cards failed: %s' % e)
                out = []
                seen = set()
            if out:
                return out
        for part in re.split(r'<div class="hg-comic-feed-card"', h)[1:]:
            m = re.search(r'href="/(video|comic)/(\d+)/"', part[:1200])
            if not m or (kind and m.group(1) != kind):
                continue
            vid = ('c' + m.group(2)) if m.group(1) == 'comic' else m.group(2)
            if vid in seen:
                continue
            seen.add(vid)
            tm = re.search(r'<h3>(.*?)</h3>', part, re.S)
            title = _html.unescape(re.sub(r'<[^>]+>', '', tm.group(1))).strip() if tm else ''
            cm = re.search(r'data-src="([^"]+)"', part) or re.search(r'<img[^>]+src="([^"]+)"', part)
            cover = self._pic(cm.group(1)) if cm else ''
            em = re.search(r'class="hg-comic-feed-card__episode"[^>]*>(.*?)</span>', part, re.S)
            remark = _html.unescape(re.sub(r'<[^>]+>', '', em.group(1))).strip() if em else ''
            out.append({
                'vod_id': vid,
                'vod_name': title,
                'vod_pic': cover,
                'vod_remarks': remark,
            })
            if limit and len(out) >= limit:
                break
        return out

    def _active_panel(self, h):
        m = re.search(r'<div class="hg-comic-card-grid is-active"[^>]*>', h)
        if not m:
            return h
        nxt = h.find('<div class="hg-comic-card-grid', m.end())
        return h[m.start():nxt if nxt > m.start() else len(h)]

    def _page_total(self, h):
        m = re.search(r'data-pages="(\d+)"', h)
        if m:
            return int(m.group(1))
        m = re.search(r'共\s*<strong>(\d+)</strong>', h)
        if m:
            return max(1, (int(m.group(1)) + SEARCH_SIZE - 1) // SEARCH_SIZE)
        return 1

    # ------------------------------------------------------------ 漫画 / 专题 / 榜单
    def _comic_category(self, tid, page):
        path = '/%s/' % tid if page <= 1 else '/%s/%d/' % (tid, page)
        full = self._get_html(path)
        h = self._active_panel(full)
        items = self._parse_cards(h, PAGE
