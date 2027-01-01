# -*- coding: utf-8 -*-
"""
51cg2 · v3分层自愈 + 二级导航下拉平铺完整最终版
探测顺序：缓存 → SEED_HOSTS(三级直达) → PUBLISH_URLS(二级发布页) → SECONDARY_PUBLISH_URLS(一级跳板)
新增：下拉导航子栏目全部平铺输出，命名格式：父菜单·子菜单
"""
import json
import re
import sys
import time
import base64
import hashlib
import logging
from urllib.parse import unquote, urlparse, urljoin, quote
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests
from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad
from pyquery import PyQuery as pq
sys.path.append('..')
try:
    from base.spider import Spider as BaseSpider
except ImportError:
    class BaseSpider:
        def getCache(self, k):    return None
        def setCache(self, k, v): pass
        def getProxyUrl(self):    return ""
try:
    import urllib3
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
except Exception:
    pass
LOG = logging.getLogger("publish_resolver")
if not LOG.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("[%(name)s] %(message)s"))
    LOG.addHandler(_h)
    LOG.setLevel(logging.INFO)

img_cache = {}

# ==================================================================
# ① Config v3分层配置 + 二级导航平铺选择器
# ==================================================================
class Config:
    # 站点身份
    SITE_NAME     = "51吃瓜8"
    SITE_KEYWORDS = ["51吃瓜", "51爆料", "51吃瓜8"]
    PLAY_FROM     = "51吃瓜8"
    SITE_MARKERS  = (
        "post-title", "entry-title", "<article",
        'class="post', "realtime-card", "candid-video", "video-card",
    )
    # 缓存键
    HOST_CACHE_KEY = "sp51cg_host_v3"
    PUB_CACHE_KEY  = "sp51cg_pub_v3"

    # ============ v3三层域名配置 ============
    # SEED_HOSTS：三级直达真实内容站【最先探测】，无则填 []
    SEED_HOSTS = []
    # PUBLISH_URLS：二级【真正发布导航页，页面提取候选线路】
    PUBLISH_URLS = [
        "https://www.jjaabzrw.cc/",
        "https://www.sunkdjlla.cc/",
        "https://www.gvhafcbw.cc/",
    ]
    # SECONDARY_PUBLISH_URLS：一级跳板域名（仅跳转，跟随跳转链落到二级发布页）
    SECONDARY_PUBLISH_URLS = [
        "https://51cgf20.com/",
        "https://51cgf42.com/",
        "https://51cge42.com/",
        "https://51cge43.com/",
        "https://51cgo41.com/",
        "https://51cgo42.com/",
        "https://51cgo43.com/",
    ]
    # ======================================
    FALLBACK_HOST = None

    PUBLISH_TIMEOUT   = 12
    PROBE_TIMEOUT     = 12
    FAST_TIMEOUT      = 8
    PROBE_MIN_HTML    = 1500
    PROBE_MIN_ARTICLE = 1
    PROBE_PATHS       = ("/",)
    MAX_JUMP          = 3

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
    HEADERS = {
        "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/120.0.0.0 Safari/537.36"),
        "Accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,"
                   "image/avif,image/webp,image/apng,*/*;q=0.8"),
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Connection": "keep-alive",
        "Cache-Control": "no-cache",
    }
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

    # ============ 二级目录平铺导航配置 ============
    SEL_NAV_ROOT = "ul.navbar-nav.mr-auto"
    SEL_NAV_ITEM = "li.nav-item"
    SEL_NAV_LINK = "a.nav-link"
    SEL_NAV_TOGGLE = "button.nav-link"
    SEL_SUB_MENU_ITEM = "li.dropdown-item a"
    NAV_VALID_PREFIXES = ("/category/",)
    SEL_NAV = [
        "ul.navbar-nav.mr-auto > li.nav-item > a.nav-link",
        "ul.navbar-nav > li.nav-item > a.nav-link",
        "ul.navbar-nav li a.nav-link",
        "#navbarCollapse a.nav-link",
        ".navbar-nav a.nav-link",
        ".realtime-tabs a",
        ".category-tabs a",
        ".category-list ul li",
        ".nav-menu li",
        ".menu li",
        ".tabs a",
        "nav ul li",
        "header nav a",
        "nav a",
    ]
    SEL_SUB_NAV = [
        "ul.navbar-nav.mr-auto li.nav-item.dropdown > ul.dropdown-menu > li.dropdown-item > a",
        "ul.dropdown-menu > li.dropdown-item > a",
        ".dropdown-menu a",
    ]
    DEFAULT_CATEGORY = {"type_name": "首页", "type_id": "/"}

# ==================================================================
# ② v3标准 PublishResolver 完整复制，零修改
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

        # v3顺序：SEED_HOSTS三级直达最先
        if self.cfg.SEED_HOSTS:
            self.log.info("[SEED]【三级直达站】探测 %d 个种子", len(self.cfg.SEED_HOSTS))
            hit = self._probe_hosts(list(self.cfg.SEED_HOSTS))
            if hit:
                self._write_cache(self.cfg.HOST_CACHE_KEY, {"host": hit})
                return hit
        # 二级发布页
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
        # 一级跳板域名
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
# ③ v3标准 auto_install 零侵入挂载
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
# ④ Spider主体：业务逻辑 + 二级导航平铺homeContent
# ==================================================================
class Spider(BaseSpider):
    CONFIG = Config
    def __init__(self, *a, **kw):
        try:
            super().__init__(*a, **kw)
        except Exception:
            pass
        self.proxies = {}
        self.host = ""
        self.headers = dict(self.CONFIG.HEADERS)
        self._mem_cache = {}

    def init(self, extend=""):
        global img_cache
        img_cache.clear()
        self._mem_cache = {}
        self.proxies = {}
        self.headers = dict(self.CONFIG.HEADERS)

    def getName(self):
        return "🍉%s|发布页秒跳自愈版" % self.CONFIG.SITE_NAME
    def isVideoFormat(self, url):
        return any(e in (url or "") for e in (".m3u8", ".mp4", ".ts"))
    def manualVideoCheck(self):
        return False
    def destroy(self):
        global img_cache
        img_cache.clear()
        self._mem_cache = {}

    def _request(self, url, timeout=None,** kw):
        kw.setdefault("allow_redirects", True)
        try:
            return requests.get(
                url, headers=self.headers, proxies=self.proxies,
                timeout=timeout or self.CONFIG.PROBE_TIMEOUT,
                verify=False, **kw)
        except Exception:
            return None
    def getpq(self, data):
        try:
            return pq(data)
        except Exception:
            return pq(data.encode("utf-8"))
    def _abs(self, href):
        href = (href or "").strip()
        if not href:
            return ""
        if href.startswith("http"):
            return href
        if href.startswith("//"):
            return "https:" + href
        if not self.host:
            return href
        return self.host + (href if href.startswith("/") else "/" + href)

    # ---------- 首页【新增：二级下拉导航平铺】----------
    def homeContent(self, filter=False):
        if not self.host:
            return {"class": [], "list": []}
        r = self._request(self.host)
        if r is None or r.status_code != 200:
            return {"class": [], "list": []}
        data = self.getpq(r.text)

        def _parse_classes(html_doc):
            """二级下拉导航全部平铺，子项命名为「父菜单·子菜单」"""
            classes, seen = [], set()
            C = self.CONFIG
            def _clean_name(name):
                return " ".join(str(name or "").split())
            def _add(href, name, parent=""):
                href = (href or "").strip()
                name = _clean_name(name)
                if not href or not name or href == "#":
                    return
                low = href.lower()
                if low.startswith(("javascript:", "mailto:", "tel:", "data:")):
                    return
                # 只保留站内路径
                if not low.startswith("/"):
                    return
                # 只保留首页 和 /category/ 栏目，过滤广告、外部链接
                if href.rstrip("/") != "" and not any(low.startswith(p) for p in C.NAV_VALID_PREFIXES):
                    return
                if not href.startswith("http"):
                    href = "/" + href.lstrip("/")
                if href in seen:
                    return
                seen.add(href)
                show = name
                if any(c["type_name"] == show for c in classes) and parent:
                    show = "%s·%s" % (parent, name)
                classes.append({"type_name": show, "type_id": href})

            root = html_doc(C.SEL_NAV_ROOT).eq(0)
            if root.length:
                for li in root.children(C.SEL_NAV_ITEM).items():
                    a = li.children(C.SEL_NAV_LINK).eq(0)
                    btn = li.children(C.SEL_NAV_TOGGLE).eq(0)
                    menu = li("ul.dropdown-menu")
                    if menu.length:
                        # 下拉容器，取出父菜单名字，遍历所有子项
                        parent_name = _clean_name(
                            (a.text() or "").strip() or (btn.text() or "").strip()
                            or (li("button.nav-link div").eq(0).text() or "").strip())
                        for sub_a in menu(C.SEL_SUB_MENU_ITEM).items():
                            _add(sub_a.attr("href"),
                                 (sub_a.attr("title") or "").strip() or (sub_a.text() or "").strip(),
                                 parent_name)
                    else:
                        # 普通一级直链
                        _add(a.attr("href"),
                             (a.attr("title") or "").strip() or (a.text() or "").strip())
            # 兜底兼容旧页面，没有mr‑auto根节点时走旧逻辑
            if not classes:
                for sel in C.SEL_NAV + C.SEL_SUB_NAV:
                    try:
                        for a in html_doc(sel).items():
                            _add(a.attr("href"),
                                 (a.attr("title") or "").strip() or (a.text() or "").strip())
                    except Exception:
                        continue
                    if classes:
                        break
            # 保证首页排在第一位
            uniq_list = []
            seen_names = set()
            for c in classes:
                if c["type_id"] in seen_names:
                    continue
                seen_names.add(c["type_id"])
                uniq_list.append(c)
            home_item = [x for x in uniq_list if x["type_id"] == "/"]
            other_items = [x for x in uniq_list if x["type_id"] != "/"]
            if home_item:
                final_classes = home_item + other_items
            else:
                final_classes = uniq_list
            if not final_classes:
                final_classes = [dict(C.DEFAULT_CATEGORY)]
            return final_classes

        classes = _parse_classes(data)
        lst = self.getlist(data("#index article, article"))
        return {"class": classes, "list": lst}

    def homeVideoContent(self):
        if not self.host:
            return {"list": []}
        r = self._request(self.host)
        if r is None or r.status_code != 200:
            return {"list": []}
        data = self.getpq(r.text)
        return {"list": self.getlist(data("#index article, article"))}
    def categoryContent(self, tid, pg=1, filter=False, extend=None):
        if not self.host:
            return {'list': [], 'page': 1, 'pagecount': 1,
                    'limit': 90, 'total': 0}
        try:
            if '@folder' in tid:
                v = self.getfod(tid.replace('@folder', ''))
                return {'list': v, 'page': 1, 'pagecount': 1,
                        'limit': 90, 'total': len(v)}
            pg = int(pg) if pg else 1
            if tid.startswith('http'):
                base_url = tid.rstrip('/')
            else:
                path = tid if tid.startswith('/') else f"/{tid}"
                base_url = f"{self.host}{path}".rstrip('/')
            url = f"{base_url}/" if pg == 1 else f"{base_url}/{pg}/"
            r = self._request(url)
            if r is None or r.status_code != 200:
                return {'list': [], 'page': pg, 'pagecount': 9999,
                        'limit': 90, 'total': 0}
            data = self.getpq(r.text)
            videos = self.getlist(
                data('#archive article, #index article, article'), tid)
            return {'list': videos, 'page': pg, 'pagecount': 9999,
                    'limit': 90, 'total': 999999}
        except Exception:
            return {'list': [], 'page': 1, 'pagecount': 9999,
                    'limit': 90, 'total': 0}
    # ---------- 详情 ----------
    def detailContent(self, ids):
        try:
            if not self.host:
                return {'list': [{'vod_play_from': self.CONFIG.PLAY_FROM,
                                  'vod_play_url': '获取失败'}]}
            url = ids[0] if ids[0].startswith('http') else self._abs(ids[0])
            r = self._request(url)
            if r is None or r.status_code != 200:
                return {'list': [{'vod_play_from': self.CONFIG.PLAY_FROM,
                                  'vod_play_url': '获取失败'}]}
            data = self.getpq(r.text)
            plist, used_names = [], set()
            if data('.dplayer'):
                for c, k in enumerate(data('.dplayer').items(), start=1):
                    try:
                        cfg_attr = k.attr('data-config')
                        if not cfg_attr:
                            continue
                        video_url = (json.loads(cfg_attr)
                                     .get('video', {}).get('url', ''))
                        if not video_url:
                            continue
                        ep_name = ''
                        parent = k.parents().eq(0)
                        for _ in range(4):
                            if not parent:
                                break
                            heading = parent.find('h2, h3, h4').eq(0).text().strip()
                            if heading:
                                ep_name = heading
                                break
                            parent = parent.parents().eq(0)
                        base_name = ep_name or f"视频{c}"
                        name, n = base_name, 2
                        while name in used_names:
                            name = f"{base_name} {n}"
                            n += 1
                        used_names.add(name)
                        plist.append(f"{name}${video_url}")
                    except Exception:
                        continue
            if not plist:
                content_area = data('.post-content, article')
                kws = ('点击观看', '观看', '播放', '视频', '第一弹', '第二弹',
                       '第三弹', '第四弹', '第五弹', '第六弹', '第七弹',
                       '第八弹', '第九弹', '第十弹')
                for i, link in enumerate(content_area('a').items(), start=1):
                    link_text = link.text().strip()
                    link_href = link.attr('href')
                    if not link_href or not any(kw in link_text for kw in kws):
                        continue
                    ep_name = (link_text.replace('点击观看：', '')
                                        .replace('点击观看', '').strip()) or f"视频{i}"
                    if not link_href.startswith('http'):
                        link_href = (f"{self.host}{link_href}"
                                     if link_href.startswith('/')
                                     else f"{self.host}/{link_href}")
                    plist.append(f"{ep_name}${link_href}")
            play_url = '#'.join(plist) if plist else f"未找到视频源${url}"
            # 标签
            vod_content = ''
            try:
                tags, seen_names, seen_ids = [], set(), set()
                candidates = []
                for k in data('.tags a, .keywords a, .post-tags a').items():
                    t, h = k.text().strip(), k.attr('href')
                    if t and h:
                        candidates.append({'name': t, 'id': h})
                candidates.sort(key=lambda x: len(x['name']), reverse=True)
                for item in candidates:
                    name, id_ = item['name'], item['id']
                    if id_ in seen_ids:
                        continue
                    if any(name in s for s in seen_names):
                        continue
                    target = json.dumps({'id': id_, 'name': name})
                    tags.append(f'[a=cr:{target}/]{name}[/a]')
                    seen_names.add(name)
                    seen_ids.add(id_)
                vod_content = (' '.join(tags) if tags
                               else (data('.post-title').text() or ''))
            except Exception:
                vod_content = '获取标签失败'
            if not vod_content:
                vod_content = data('h1').text() or self.CONFIG.PLAY_FROM
            return {'list': [{
                'vod_play_from': self.CONFIG.PLAY_FROM,
                'vod_play_url':  play_url,
                'vod_content':   vod_content,
            }]}
        except Exception:
            return {'list': [{'vod_play_from': self.CONFIG.PLAY_FROM,
                              'vod_play_url': '获取失败'}]}
    # ---------- 搜索 ----------
    def searchContent(self, key, quick=False, pg=1):
        if not self.host:
            return {'list': [], 'page': 1, 'pagecount': 9999}
        try:
            pg = int(pg) if pg else 1
            url = (f"{self.host}/search/{key}/" if pg == 1
                   else f"{self.host}/search/{key}/{pg}/")
            r = self._request(url)
            if r is None or r.status_code != 200:
                return {'list': [], 'page': pg, 'pagecount': 9999}
            return {'list': self.getlist(self.getpq(r.text)('article')),
                    'page': pg, 'pagecount': 9999}
        except Exception:
            return {'list': [], 'page': 1, 'pagecount': 9999}
    # ---------- 播放 ----------
    def playerContent(self, flag, id, vipFlags=None):
        parse = 0 if self.isVideoFormat(id) else 1
        url = self.proxy(id) if '.m3u8' in id else id
        return {'parse': parse, 'url': url, 'header': self.headers}
    def proxy(self, data, kind='m3u8'):
        if data and self.proxies:
            return f"{self.getProxyUrl()}&url={self.e64(data)}&type={kind}"
        return data
    def localProxy(self, param):
        try:
            t = param.get('type')
            url = param.get('url')
            if t == 'cache':
                key = param.get('key')
                if content := img_cache.get(key):
                    return [200, 'image/jpeg', content]
                return [404, 'text/plain', b'Expired']
            if t == 'img':
                real = url if str(url).startswith('http') else self.d64(url)
                res = self._request(real, timeout=10)
                if res is None:
                    return [404, 'text/plain', b'']
                return [200, 'image/jpeg', self.aesimg(res.content)]
            if t == 'm3u8':
                return self.m3Proxy(url)
            return self.tsProxy(url)
        except Exception:
            return [404, 'text/plain', b'']
    def m3Proxy(self, url):
        real = url if str(url).startswith('http') else self.d64(url)
        res = self._request(real)
        if res is None:
            return [404, 'text/plain', b'']
        base = res.url.rsplit('/', 1)[0]
        lines = []
        for line in res.text.split('\n'):
            if '#EXT' not in line and line.strip():
                if not line.startswith('http'):
                    line = f"{base}/{line}"
                lines.append(self.proxy(line, 'ts'))
            else:
                lines.append(line)
        return [200, 'application/vnd.apple.mpegurl', '\n'.join(lines)]
    def tsProxy(self, url):
        real = url if str(url).startswith('http') else self.d64(url)
        res = self._request(real)
        return ([200, 'video/mp2t', res.content]
                if res is not None else [404, 'text/plain', b''])
    # ---------- 编解码 / 图片 ----------
    def e64(self, text):
        return base64.b64encode(str(text).encode()).decode()
    def d64(self, text):
        return base64.b64decode(str(text).encode()).decode()
    def aesimg(self, data):
        if len(data) < 16:
            return data
        keys = [(b'f5d965df75336270', b'97b60394abc2fbe1'),
                (b'75336270f5d965df', b'abc2fbe197b60394')]
        for k, v in keys:
            try:
                dec = unpad(AES.new(k, AES.MODE_CBC, v).decrypt(data), 16)
                if dec.startswith(b'\xff\xd8') or dec.startswith(b'\x89PNG'):
                    return dec
            except Exception:
                pass
            try:
                dec = unpad(AES.new(k, AES.MODE_ECB).decrypt(data), 16)
                if dec.startswith(b'\xff\xd8'):
                    return dec
            except Exception:
                pass
        return data
    # ---------- 列表解析 ----------
    def getlist(self, data, tid=''):
        videos = []
        is_folder = '/mrdg' in (tid or '')
        for k in data.items():
            card_html = k.outer_html() if hasattr(k, 'outer_html') else str(k)
            a = k if k.is_('a') else k('a').eq(0)
            href = a.attr('href')
            title = (k('h2').text() or k('.entry-title').text()
                     or k('.post-title').text())
            if not title and k.is_('a'):
                title = k.text()
            if not (href and title):
                continue
            videos.append({
                'vod_id': f"{href}{'@folder' if is_folder else ''}",
                'vod_name': title.strip(),
                'vod_pic': self.getimg(k('script').text(), k, card_html),
                'vod_remarks': k('time').text() or '',
                'vod_tag': 'folder' if is_folder else '',
                'style': {"type": "rect", "ratio": 1.33},
            })
        return videos
    def getfod(self, id):
        url = self._abs(id)
        r = self._request(url)
        if r is None:
            return []
        data = self.getpq(r.text)
        videos = []
        for i, h2 in enumerate(data('.post-content h2').items()):
            p_txt = data('.post-content p').eq(i * 2)
            p_img = data('.post-content p').eq(i * 2 + 1)
            p_html = (p_img.outer_html()
                      if hasattr(p_img, 'outer_html') else str(p_img))
            videos.append({
                'vod_id': p_txt('a').attr('href'),
                'vod_name': p_txt.text().strip(),
                'vod_pic': self.getimg('', p_img, p_html),
                'vod_remarks': h2.text().strip(),
            })
        return videos
    def getimg(self, text, elem=None, html_content=None):
        if m := re.search(r"loadBannerDirect\('([^']+)'", text or ''):
            return self._proc_url(m.group(1))
        if html_content is None and elem is not None:
            html_content = (elem.outer_html()
                            if hasattr(elem, 'outer_html') else str(elem))
        if not html_content:
            return ''
        html_content = (html_content.replace('&quot;', '"')
                                    .replace('&apos;', "'")
                                    .replace('&amp;', '&'))
        if 'data:image' in html_content:
            if m := re.search(r'(data:image/[a-zA-Z0-9+/=;,]+)', html_content):
                return self._proc_url(m.group(1))
        if m := re.search(r'(https?://[^"\'\s)]+\.(?:jpg|png|jpeg|webp))',
                          html_content, re.I):
            return self._proc_url(m.group(1))
        if 'url(' in html_content:
            if m := re.search(r'url\s*\(\s*[\'"]?([^"\'\)]+)[\'"]?\s*\)',
                              html_content, re.I):
                return self._proc_url(m.group(1))
        return ''
    def _proc_url(self, url):
        if not url:
            return ''
        url = url.strip('\'" ')
        if url.startswith('data:'):
            try:
                _, b64_str = url.split(',', 1)
                raw = base64.b64decode(b64_str)
                if not (raw.startswith(b'\xff\xd8')
                        or raw.startswith(b'\x89PNG')
                        or raw.startswith(b'GIF8')):
                    raw = self.aesimg(raw)
                key = hashlib.md5(raw).hexdigest()
                img_cache[key] = raw
                return f"{self.getProxyUrl()}&type=cache&key={key}"
            except Exception:
                return ""
        if not url.startswith('http'):
            url = (f"{self.host}{url}" if url.startswith('/')
                   else f"{self.host}/{url}")
        return f"{self.getProxyUrl()}&url={self.e64(url)}&type=img"

# ============ 必须执行补丁，包装init ============
auto_install(Spider, Config)

# ==================================================================
# ⑤ 原文件自带播放列表增强扩展插件【完整保留不修改】
# ==================================================================
def _install_playlist_extension(_C):
    if getattr(_C, "_pl_patched", False):
        return _C
    _C._pl_patched = True
    _orig_init   = getattr(_C, "init", None)
    _orig_home   = getattr(_C, "homeContent", None)
    _orig_homev  = getattr(_C, "homeVideoContent", None)
    _orig_cate   = getattr(_C, "categoryContent", None)
    _orig_detail = getattr(_C, "detailContent", None)
    _orig_search = getattr(_C, "searchContent", None)
    _orig_searchp= getattr(_C, "searchContentPage", None)
    _orig_player = getattr(_C, "playerContent", None)
    def _ensure(self):
        if not hasattr(self, "page_cache"):
            self.page_cache, self.page_index, self.page_keys, self._src_cache = {}, {}, [], {}
    def _clean(s): return str(s or "").replace("$", " ").replace("#", " ").strip()
    def _enc(s):
        try: return quote(str(s or ""), safe="")
        except Exception: return str(s or "")
    def _dec(s):
        try: return unquote(str(s or ""))
        except Exception: return str(s or "")
    def _cache_page(self, key, items):
        _ensure(self)
        out = [x for x in (items or []) if isinstance(x, dict) and x.get("vod_id")]
        if not out:
            return
        self.page_cache[key] = out
        if key in self.page_keys:
            self.page_keys.remove(key)
        self.page_keys.append(key)
        for it in out:
            self.page_index[str(it["vod_id"])] = key
        while len(self.page_keys) > 30:
            self.page_cache.pop(self.page_keys.pop(0), None)
    def _page_of(self, vid):
        _ensure(self)
        key = self.page_index.get(str(vid))
        return list(self.page_cache.get(key, [])) if key in self.page_cache else []
    def _as_result(r):
        if r is None:
            return {}
        if isinstance(r, dict):
            return r
        if isinstance(r, (bytes, bytearray)):
            r = r.decode("utf-8", "ignore")
        if isinstance(r, str):
            s = r.strip()
            if s[:1] in "{[":
                try:
                    return json.loads(s)
                except Exception:
                    return {}
        return {}
    def _split_sources(vod):
        fr = str((vod or {}).get("vod_play_from") or "").split("$$$")
        ur = str((vod or {}).get("vod_play_url") or "").split("$$$")
        while len(ur) < len(fr):
            ur.append("")
        src = []
        for i, name in enumerate(fr):
            parts = []
            for p in (ur[i] or "").split("#"):
                if not p:
                    continue
                n, u = p.split("$", 1) if "$" in p else (str(i + 1), p)
                parts.append((_clean(n), u))
            src.append((_clean(name) or "线路%d" % (i + 1), parts))
        return [x for x in src if x[1]]
    def _call_detail(self, vid):
        if not _orig_detail:
            return {}
        try:
            return _as_result(_orig_detail(self, [vid]))
        except TypeError:
            try:
                return _as_result(_orig_detail(self, vid))
            except Exception:
                return {}
        except Exception:
            return {}
    def _load_src(self, vid):
        _ensure(self)
        vid = str(vid)
        if vid in self._src_cache:
            return self._src_cache[vid]
        r = self._pl_call_detail(vid)
        src = _split_sources(r.get("list", [{}])[0] or {})
        self._src_cache[vid] = src
        return src
    def _item_parts(self, it, src_idx, current_sources, current_vid):
        iid = str(it.get("vod_id") or "")
        if not iid:
            return []
        name = _clean(it.get("vod_name") or iid) or iid
        if iid == str(current_vid):
            eps = []
            if current_sources:
                eps = (current_sources[src_idx][1]
                       if src_idx < len(current_sources) and current_sources[src_idx][1]
                       else current_sources[0][1])
            if len(eps) > 1:
                out = []
                for i, (en, u) in enumerate(eps):
                    out.append("%s$%s" % (_clean("%s %s" % (name, en or "%02d" % (i + 1))), u))
                return out
            if eps:
                return ["%s$%s" % (name, eps[0][1])]
            return ["%s$nid:%s" % (name, _enc(iid))]
        return ["%s$nid:%s" % (name, _enc(iid))]
    def _apply_playlist(self, vid, vod, items):
        sources = _split_sources(vod)
        _ensure(self)
        self._src_cache[str(vid)] = sources
        if not items:
            return vod
        ordered = [x for x in items if str(x.get("vod_id")) == str(vid)]
        ordered += [x for x in items if str(x.get("vod_id")) != str(vid)]
        plist, seen = [], set()
        for it in ordered:
            iid = str(it.get("vod_id") or "")
            if not iid or iid in seen:
                continue
            seen.add(iid)
            plist.append(it)
        if not plist:
            return vod
        if not sources:
            sources = [("线路1", [("播放", "nid:%s" % _enc(vid))])]
        pf, pu = [], []
        for i, (sname, _e) in enumerate(sources):
            parts = []
            for it in plist:
                parts.extend(self._pl_item_parts(it, i, sources, vid))
            if not parts:
                continue
            pf.append(sname or "线路%d" % (i + 1))
            pu.append("#".join(parts))
        if not pf:
            return vod
        vod = dict(vod)
        vod["vod_play_from"] = "$$$".join(pf)
        vod["vod_play_url"]  = "$$$".join(pu)
        return vod
    def init(self, *a, **kw):
        _ensure(self)
        if _orig_init:
            return _orig_init(self, *a, **kw)
    def homeContent(self, *a, **kw):
        _ensure(self)
        r = _orig_home(self, *a, **kw) if _orig_home else {}
        try: _cache_page(self, ("home",), _as_result(r).get("list"))
        except Exception: pass
        return r
    def homeVideoContent(self, *a, **kw):
        _ensure(self)
        r = _orig_homev(self, *a, **kw) if _orig_homev else {"list": []}
        try: _cache_page(self, ("homev",), _as_result(r).get("list"))
        except Exception: pass
        return r
    def categoryContent(self, *a, **kw):
        _ensure(self)
        r = _orig_cate(self, *a, **kw) if _orig_cate else {"list": []}
        try:
            tid = a[0] if a else kw.get("tid", "")
            pg  = a[1] if len(a) > 1 else kw.get("pg", "1")
            ext = a[3] if len(a) > 3 else kw.get("extend", "")
            _cache_page(self, ("cate", str(tid), str(pg), str(ext)),
                        _as_result(r).get("list"))
        except Exception: pass
        return r
    def searchContent(self, *a, **kw):
        _ensure(self)
        if not _orig_search:
            return {"list": []}
        r = _orig_search(self, *a, **kw)
        try:
            key = a[0] if a else kw.get("key", "")
            pg  = a[2] if len(a) > 2 else kw.get("pg", "1")
            _cache_page(self, ("search", str(key), str(pg)), _as_result(r).get("list"))
        except Exception: pass
        return r
    def searchContentPage(self, *a, **kw):
        _ensure(self)
        if not _orig_searchp:
            return {"list": []}
        r = _orig_searchp(self, *a, **kw)
        try:
            key = a[0] if a else kw.get("key", "")
            pg  = a[2] if len(a) > 2 else kw.get("page", kw.get("pg", "1"))
            _cache_page(self, ("searchp", str(key), str(pg)), _as_result(r).get("list"))
        except Exception: pass
        return r
    def detailContent(self, ids, *a, **kw):
        _ensure(self)
        if isinstance(ids, (list, tuple)):
            vid = str(ids[0]) if ids else ""
            call_ids = list(ids)
        else:
            vid = str(ids)
            call_ids = [vid]
        if vid.startswith("nid:"):
            vid = _dec(vid[4:])
            call_ids[0] = vid
        cached = _page_of(self, vid)
        if _orig_detail:
            try:
                r = _orig_detail(self, call_ids, *a, **kw)
            except TypeError:
                r = _orig_detail(self, call_ids)
        else:
            r = {"list": []}
        try:
            rr = _as_result(r)
            lst = rr.get("list") or []
            if not lst or not isinstance(lst[0], dict):
                return r
            vod = dict(lst[0])
            vod["vod_id"] = str(vod.get("vod_id") or vid)
            if not vod.get("vod_name") and cached:
                hit = next((x for x in cached if str(x.get("vod_id")) == vid), None)
                if hit:
                    vod["vod_name"] = hit.get("vod_name") or vid
            if cached:
                vod = self._pl_apply_playlist(vid, vod, cached)
            rr = dict(rr)
            rr["list"] = [vod]
            if isinstance(r, dict) or r is None:
                return rr
            try:
                return json.dumps(rr, ensure_ascii=False)
            except Exception:
                return rr
        except Exception:
            return r
    def playerContent(self, flag, id, vipFlags=None, *a, **kw):
        _ensure(self)
        s = str(id)
        if s.startswith("nid:"):
            vid = _dec(s[4:])
            sources = self._pl_load_src(vid)
            real = ""
            if sources:
                picked = None
                for name, eps in sources:
                    if str(name) == str(flag) and eps:
                        picked = eps
                        break
                if not picked:
                    picked = sources[0][1]
                if picked:
                    real = picked[0][1]
            id = real if real and not str(real).startswith("nid:") else vid
        if not _orig_player:
            return {"parse": 0, "url": id}
        try:
            return _orig_player(self, flag, id, vipFlags, *a, **kw)
        except TypeError:
            try:
                return _orig_player(self, flag, id, vipFlags)
            except TypeError:
                return _orig_player(self, flag, id)
    _C._pl_call_detail    = _call_detail
    _C._pl_load_src       = _load_src
    _C._pl_item_parts     = _item_parts
    _C._pl_apply_playlist = _apply_playlist
    if _orig_init:    _C.init              = init
    if _orig_home:    _C.homeContent       = homeContent
    if _orig_homev:   _C.homeVideoContent  = homeVideoContent
    if _orig_cate:    _C.categoryContent   = categoryContent
    if _orig_search:  _C.searchContent     = searchContent
    if _orig_searchp: _C.searchContentPage = searchContentPage
    if _orig_detail:  _C.detailContent     = detailContent
    if _orig_player:  _C.playerContent     = playerContent
    return _C
try:
    _install_playlist_extension(Spider)
except Exception:
    pass
