# -*- coding: utf-8 -*-
"""
91大赛 · 多域名自愈版（发布页自愈 + 图片修复版）
================================
- 域名自愈：发布页解析 + 多级兜底 + 自动探测 + TTL缓存 + 302跟随
- 图片链路：urlsafe b64 + 原URL优先/CDN兜底 + 明图直通 + 解密失败返回原内容
- CDN 域名：从首页 HTML 动态提取，站点换图床无需改代码
- 业务保留：正则列表 + 13策略提取 + 剧集聚合 + AES解密 + CDN重写
- 新增：关联页推荐（播放页显示同列表页其它视频）
"""
import sys
import json
import re
import time
import base64
import logging
import random
from urllib.parse import quote, urljoin, unquote, urlparse
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad

sys.path.append("..")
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


# ==================== 分类 / 标签常量（保留）====================
MANUAL_CLASSES = [
    ('/category/jrds/',  '今日大赛',    'iconfont icon-jrds'),
    ('/category/rsds/',  '热搜大赛',    'iconfont icon-rsds'),
    ('/category/mrds/',  '每日大赛',    'iconfont icon-mrds'),
    ('/category/aidj/',  'AI短剧',     'iconfont icon-aidj'),
    ('/category/nsds/',  '女神大赛',    'iconfont icon-nsds'),
    ('/category/llds/',  '乱伦大赛',    'iconfont icon-llds'),
    ('/category/xyds/',  '学院大赛',    'iconfont icon-xyds'),
    ('/category/whds/',  '网红大赛',    'iconfont icon-whds'),
    ('/category/lyds/',  '撸友看片',    'iconfont icon-lyds'),
    ('/category/sjbzq/', '优选投放区',  'iconfont icon-sjbzq'),
    ('/category/qwds/',  '奇闻大赛',    'iconfont icon-qwds'),
    ('/category/mxds/',  '明星吃瓜',    'iconfont icon-mxds'),
    ('/category/ntds/',  '女同大赛',    'iconfont icon-ntds'),
    ('/category/wmds/',  '污漫大赛',    'iconfont icon-wmds'),
]

HOT_TAGS = [
    ('/tag/91大赛/', '91大赛', '🔥'),
    ('/tag/吃瓜/', '吃瓜', '🍉'),
    ('/tag/反差婊/', '反差婊', '💋'),
    ('/tag/高颜值/', '高颜值', '✨'),
    ('/tag/美乳/', '美乳', '🍒'),
    ('/tag/黑丝/', '黑丝', '🖤'),
]

EPISODE_PATTERN      = re.compile(r'^(.*?)(第\d+集)\s*(.*)$')
SERIES_CLEAN_PATTERN = re.compile(r'^(.*?)(第\d+集|\d+集|完整版|无码版|爆燃来袭|重磅流出|高能开场|重磅来袭|已完结).*')


# ==================================================================
# ① 站点配置（换站只改这里）
# ==================================================================
class Config:
    # ---------- 站点身份 [改] ----------
    SITE_NAME     = "91大赛"
    SITE_KEYWORDS = ["91大赛", "91爆料", "91cg"]
    SITE_MARKERS  = (
        "post-title", "entry-title", "<article",
        'class="post', "realtime-card", "candid-video", "video-card",
        "Xc_home_article", "Xc_archive", "/archives/",   # ← 91大赛原特征
    )
    PLAY_FROM = "91大赛"

    # ---------- 缓存键 [改] ----------
    HOST_CACHE_KEY = "sp91_host_v1"
    PUB_CACHE_KEY  = "sp91_pub_v1"

    # ---------- 发布页锚点 [改] ----------
    PUBLISH_URLS = [
        "https://91dswz17.com/",
    ]
    SECONDARY_PUBLISH_URLS = [
        "https://91dswz14.com/",
        "https://91dswz16.com/",
    ]
    SEED_HOSTS = [
        "https://df2q5wu0gtfve.cloudfront.net/",
        "https://break.poampwcv.cc/",
        "https://any.zenolyqt.cc/",
    ]
    # 注意：原值是列表 [ "..." ]，此处改为字符串（模板需要 .rstrip）
    FALLBACK_HOST = "https://df2q5wu0gtfve.cloudfront.net/"

    # ---------- 超时与判定 ----------
    PUBLISH_TIMEOUT   = 12
    PROBE_TIMEOUT     = 12
    FAST_TIMEOUT      = 8
    PROBE_MIN_HTML    = 1500
    PROBE_MIN_ARTICLE = 1
    PROBE_PATHS       = ("/",)
    MAX_JUMP          = 3

    # ---------- TLD / 黑名单 ----------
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

    # ---------- HTTP ----------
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
    VERIFY_SSL = False

    # ---------- 图片配置（CDN_XHOST 会被 _detect_cdn_host 动态覆盖） ----------
    CDN_XHOST   = "https://pic.hdhwqx.cn"
    IMG_AES_KEY = "f5d965df75336270"
    IMG_AES_IV  = "97b60394abc2fbe1"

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
# ② 发布页解析器（无需修改）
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

        for pub_url in self.cfg.PUBLISH_URLS:
            self.log.info("[一级页] 解析: %s", pub_url)
            cands, pub_final = self._resolve_publish_chain(pub_url)
            if pub_final:
                self._write_cache(self.cfg.PUB_CACHE_KEY, {"pub": pub_final})
            hit = self._probe_hosts(cands)
            if hit:
                self.log.info("[一级页] 命中: %s", hit)
                self._write_cache(self.cfg.HOST_CACHE_KEY, {"host": hit})
                return hit

        for fb_url in self.cfg.SECONDARY_PUBLISH_URLS:
            self.log.info("[二级页] 解析: %s", fb_url)
            cands, pub_final = self._resolve_publish_chain(fb_url)
            if pub_final:
                self._write_cache(self.cfg.PUB_CACHE_KEY, {"pub": pub_final})
            hit = self._probe_hosts(cands)
            if hit:
                self.log.info("[二级页] 命中: %s", hit)
                self._write_cache(self.cfg.HOST_CACHE_KEY, {"host": hit})
                return hit

        if self.cfg.SEED_HOSTS:
            self.log.info("[SEED] 探测 %d 个种子", len(self.cfg.SEED_HOSTS))
            hit = self._probe_hosts(list(self.cfg.SEED_HOSTS))
            if hit:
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
# ③ 零侵入挂载（Spider 类一行不改）
# ==================================================================
def auto_install(SpiderCls, cfg=None):
    """
    用法：文件末尾加一行 auto_install(Spider, Config)
    效果：
      - 包装 Spider.init，自动解析发布页并注入 host
      - 不改动 Spider 的任何业务方法
    """
    cfg = cfg or Config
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
        # 常见 base url 属性名全覆盖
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
        # headers 补 Origin / Referer
        try:
            if not getattr(self, "headers", None):
                self.headers = dict(cfg.HEADERS)
            self.headers.update({"Origin": host, "Referer": host + "/"})
        except Exception:
            pass
        # proxies 兜底
        try:
            if not hasattr(self, "proxies") or self.proxies is None:
                self.proxies = {}
        except Exception:
            pass
        # ★ post-inject 钩子：自动调用 spider 里的初始化方法（如 _detect_cdn_host）
        for hook_name in ("_detect_cdn_host", "_on_host_injected", "_after_host_inject"):
            hook = getattr(self, hook_name, None)
            if callable(hook):
                try:
                    hook()
                except Exception as e:
                    LOG.debug("%s 执行失败: %s", hook_name, e)

    def _build_extend(extend, host):
        """安全决定是否把 host 注入 extend，避免污染 proxies JSON"""
        if not host:
            return extend
        if isinstance(extend, dict):
            if any(k in extend for k in ("http", "https", "all")):
                return extend
            d = dict(extend); d.setdefault("host", host); return d
        if isinstance(extend, str) and extend.strip().startswith("{"):
            try:
                d = json.loads(extend)
                if isinstance(d, dict) and any(k in d for k in ("http", "https", "all")):
                    return extend
                if isinstance(d, dict):
                    d.setdefault("host", host); return json.dumps(d)
            except Exception:
                pass
            return extend
        if not extend:
            return host
        return extend

    def _early_parse_proxies(self, extend):
        """提前解析 extend 里的 proxies，让探测请求也能走代理"""
        try:
            if isinstance(extend, dict):
                if any(k in extend for k in ("http", "https", "all")):
                    self.proxies = dict(extend)
            elif isinstance(extend, str) and extend.strip().startswith("{"):
                d = json.loads(extend)
                if isinstance(d, dict) and any(k in d for k in ("http", "https", "all")):
                    self.proxies = d
        except Exception:
            pass

    def patched_init(self, extend="", *args, **kwargs):
        # 0) 提前解析 proxies
        _early_parse_proxies(self, extend)
        # 1) 解析 host
        host = ""
        try:
            host = _resolve_host(self)
        except Exception as e:
            LOG.warning("自动解析 host 失败: %s", e)
        # 2) 安全注入 extend
        new_extend = _build_extend(extend, host)
        # 3) 调原 init
        if original_init:
            try:
                original_init(self, new_extend, *args, **kwargs)
            except TypeError:
                try:
                    original_init(self, new_extend)
                except TypeError:
                    original_init(self)
        # 4) 事后覆盖 host + headers + post-inject 钩子
        if host:
            _inject(self, host)
            try:
                print(f"使用站点: {host}")
            except Exception:
                pass

    SpiderCls.init = patched_init


# ==================================================================
# ④ 主爬虫（原 Spider 类，业务方法一行不改）
# ==================================================================
class Spider(BaseSpider):
    CONFIG = Config

    def __init__(self, *a, **kw):
        try:
            super().__init__(*a, **kw)
        except Exception:
            pass
        self.host = ""
        self.proxies = {}
        self.headers = dict(self.CONFIG.HEADERS)

    def getName(self):
        return "91大赛·多域自愈版"

    def init(self, extend=""):
        # host 与 _detect_cdn_host 由 auto_install 的 patched_init 统一处理
        try:
            self.proxies = json.loads(extend) if extend else {}
            if not isinstance(self.proxies, dict):
                self.proxies = {}
        except Exception:
            self.proxies = {}
        self.headers = dict(self.CONFIG.HEADERS)

    def _detect_cdn_host(self):
        """从首页 HTML 动态提取图片 CDN 域名（被 patched_init 在 host 注入后自动调用）"""
        try:
            html = self._get_html(self.host)
            if not html:
                return
            candidates = []
            for m in re.finditer(r'data-src="(https?://([^/"]+)/[^"]+)"', html):
                candidates.append(m.group(2))
            for m in re.finditer(r'loadThumb\(\s*"(https?:[^"]+)"', html):
                v = m.group(1).replace('\\/', '/')
                mm = re.match(r'https?://([^/]+)/', v)
                if mm:
                    candidates.append(mm.group(1))
            for m in re.finditer(r'<img[^>]+src="(https?://([^/"]+)/[^"]+)"', html):
                candidates.append(m.group(2))
            if not candidates:
                return
            from collections import Counter
            host = Counter(candidates).most_common(1)[0][0]
            if host:
                self.CONFIG.CDN_XHOST = "https://" + host
                print(f"动态 CDN 域名: {self.CONFIG.CDN_XHOST}")
        except Exception as e:
            print(f"提取 CDN 失败: {e}")

    def isVideoFormat(self, url):
        return True

    def manualVideoCheck(self):
        return False

    def destroy(self):
        return None

    # ==================== 通用请求 ====================
    def _get(self, url, timeout=None, **kw):
        try:
            time.sleep(random.uniform(0.2, 0.5))
            r = requests.get(url, headers=self.headers, proxies=self.proxies,
                             timeout=timeout or 15, verify=False,
                             allow_redirects=True, **kw)
            if r.status_code == 200:
                try:
                    r.encoding = 'utf-8'
                except Exception:
                    pass
            return r
        except Exception as e:
            LOG.debug("GET 异常 %s: %s", url, e)
            return None

    def _get_html(self, url, timeout=15):
        r = self._get(url, timeout=timeout)
        if r is None or r.status_code != 200:
            return None
        text = r.text or ""
        if len(text) < 500:
            print(f"内容过短：{url} 长度 {len(text)}")
            return None
        return text

    def _abs(self, href):
        if not href:
            return ""
        if href.startswith("http"):
            return href
        if href.startswith("//"):
            return "https:" + href
        if not self.host:
            return href
        return urljoin(self.host + "/", href.lstrip("/"))

    # ==================== 首页 ====================
    def homeVideoContent(self):
        html = self._get_html(self.host)
        videos = self._parse_list_html(html) if html else []
        return {'list': videos}

    def homeContent(self, filter=False):
        result = {'class': []}
        html = self._get_html(self.host)
        dynamic = self._fetch_dynamic_classes(html) if html else []
        seen = set()

        for tid, name in dynamic:
            if tid not in seen:
                seen.add(tid)
                result['class'].append({
                    'type_id':   tid,
                    'type_name': name,
                    'type_icon': self._get_class_icon(name),
                    'subclass':  [{'type_id': t[0], 'type_name': f"{t[2]} {t[1]}"}
                                  for t in HOT_TAGS]
                })
        for tid, name, icon in MANUAL_CLASSES:
            if tid not in seen:
                seen.add(tid)
                result['class'].append({
                    'type_id':   tid,
                    'type_name': name,
                    'type_icon': icon,
                    'subclass':  [{'type_id': t[0], 'type_name': f"{t[2]} {t[1]}"}
                                  for t in HOT_TAGS]
                })
        return result

    def _get_class_icon(self, name):
        mapping = {c[1]: c[2] for c in MANUAL_CLASSES}
        return mapping.get(name, 'iconfont icon-default')

    def _fetch_dynamic_classes(self, html):
        if not html:
            return []
        classes = []
        for href, name in re.findall(
            r'<a class="item[^"]*" href="(/category/[^"]+)"[^>]*>(.*?)</a>',
            html, re.S,
        ):
            name = re.sub(r'<[^>]+>', '', name).strip()
            if name and href not in [c[0] for c in classes]:
                classes.append((href, name))
        for href, name in re.findall(
            r'<li><a class="link[^"]*" href="(/category/[^"]+)"[^>]*>(.*?)</a>',
            html, re.S,
        ):
            name = re.sub(r'<[^>]+>', '', name).strip()
            if name and href not in [c[0] for c in classes]:
                classes.append((href, name))
        return classes

    # ==================== 分类列表 ====================
    def categoryContent(self, cid, pg='1', filter=False, ext=None):
        pg = pg if pg and str(pg).isdigit() and int(pg) > 0 else '1'
        base_url = urljoin(self.host + "/", str(cid).lstrip("/"))
        urls = [base_url] if pg == '1' else [
            base_url.rstrip('/') + '/' + str(pg) + '/',
            base_url.rstrip('/') + '/page/' + str(pg) + '/',
            base_url + ('&' if '?' in base_url else '?') + 'page=' + str(pg),
        ]
        html = None
        for url in urls:
            html = self._get_html(url)
            if html:
                break
        videos = self._parse_list_html(html) if html else []
        return {
            'list': videos, 'page': int(pg), 'pagecount': 9999,
            'limit': 90, 'total': len(videos),
        }

    # ==================== 列表解析 ====================
    def _parse_list_html(self, html):
        if not html:
            return []
        videos = []
        try:
            items = re.findall(
                r'<li class="(?:Xc_home_article-si|Xc_archive-si)[^"]*"[^>]*>(.*?)</li>',
                html, re.S,
            )
            if not items:
                items = re.findall(
                    r'<(?:article|div)\s[^>]*class="[^"]*(?:post|article|card)[^"]*"[^>]*>'
                    r'(.*?)</(?:article|div)>',
                    html, re.S,
                )
            if not items:
                for block, href in re.findall(r'(<a\s[^>]*href="([^"]*)"[^>]*>.*?</a>)', html, re.S):
                    title = re.search(r'title="([^"]*)"', block) or re.search(r'alt="([^"]*)"', block)
                    title = title.group(1) if title else ''
                    if not title:
                        continue
                    pic = self._extract_list_image(block) or ''
                    vid = re.search(r'/archives/(\d+)/', href)
                    vid = vid.group(1) if vid else href
                    remarks = re.search(r'<time[^>]*>(.*?)</time>', block, re.S)
                    remarks = re.sub(r'<[^>]+>', '', remarks.group(1)).strip() if remarks else ''
                    videos.append({
                        "vod_id": vid, "vod_name": title,
                        "vod_pic": pic, "vod_remarks": remarks,
                    })
                return videos

            for item in items:
                a_match = re.search(r'<a\s[^>]*href="([^"]+)"[^>]*title="([^"]*)"', item)
                if not a_match:
                    a_match = re.search(r'<a\s[^>]*href="([^"]+)"[^>]*>.*?<img[^>]*alt="([^"]*)"', item)
                if not a_match:
                    a_match = re.search(r'<a\s[^>]*href="([^"]+)"[^>]*>(.*?)</a>', item, re.S)
                    if a_match:
                        title_text = re.sub(r'<[^>]+>', '', a_match.group(2)).strip()
                        a_match = (a_match.group(1), title_text) if title_text else None
                if not a_match:
                    continue

                if isinstance(a_match, tuple):
                    href, title = a_match
                else:
                    href = a_match.group(1)
                    title = a_match.group(2).strip() if a_match.lastindex and a_match.lastindex >= 2 else ''
                    if not title:
                        t = re.search(r'<img[^>]*alt="([^"]*)"', item)
                        title = t.group(1).strip() if t else ''

                pic = self._extract_list_image(item) or ''
                vid = re.search(r'/archives/(\d+)/', href)
                vid = vid.group(1) if vid else href
                remarks = (re.search(r'<div class="last">(.*?)</div>', item, re.S)
                           or re.search(r'<time[^>]*>(.*?)</time>', item, re.S))
                remarks = re.sub(r'<[^>]+>', '', remarks.group(1)).strip() if remarks else ''
                videos.append({
                    "vod_id": vid, "vod_name": title,
                    "vod_pic": pic, "vod_remarks": remarks,
                })
        except Exception as e:
            print(f"列表解析出错: {e}")
        return videos

    # ==================== 图片提取 ====================
    def _extract_list_image(self, block):
        xk = re.search(r'data-xkrkllgl="([^"]+)"', block)
        if xk and xk.group(1).strip():
            return self._cover_url(xk.group(1).strip())
        for attr in ('data-src', 'data-original', 'data-lazy', 'data-img', 'data-url'):
            m = re.search(rf'{attr}="([^"]+)"', block)
            if m:
                val = m.group(1).strip()
                if val and 'zw.png' not in val and 'lazyload' not in val:
                    return self._cover_url(val)
        src = re.search(r'<img[^>]*src="([^"]+)"', block)
        if src:
            val = src.group(1).strip()
            if val and 'zw.png' not in val and 'lazyload' not in val and not val.startswith('data:'):
                return self._cover_url(val)
        return ''

    def _fix_image_url(self, pic_url):
        if not pic_url:
            return ''
        if pic_url.startswith('data:'):
            return pic_url
        if pic_url.startswith('//'):
            return 'https:' + pic_url
        return urljoin(self.host + "/", pic_url)

    def _cdn_image_url(self, pic_url):
        if not pic_url:
            return pic_url
        if re.search(r'/(?:new|xiao|upload|uploads)/', pic_url):
            return self.CONFIG.CDN_XHOST + re.sub(r'^https?://[^/]+', '', pic_url)
        return pic_url

    def _cover_url(self, raw_url):
        if not raw_url:
            return ''
        raw_url = self._fix_image_url(raw_url)
        if re.search(r'/(?:new|xiao|upload|uploads)/', raw_url):
            return self._proxy_image_url(raw_url)
        return raw_url

    def _proxy_image_url(self, raw_url):
        if not raw_url:
            return ''
        try:
            proxy_base = self.getProxyUrl() if hasattr(self, 'getProxyUrl') else ''
            if not proxy_base:
                return raw_url
            sep = '&' if '?' in proxy_base else '?'
            b64 = base64.urlsafe_b64encode(raw_url.encode('utf-8')).decode('utf-8').rstrip('=')
            return f"{proxy_base}{sep}type=image&url={b64}"
        except Exception as e:
            print(f"[img] URL构造失败: {e}")
            return raw_url

    # ==================== 详情页 ====================
    def _norm_ids(self, ids):
        if ids is None:
            return ""
        if isinstance(ids, (list, tuple)):
            return str(ids[0]) if ids else ""
        if isinstance(ids, bytes):
            return ids.decode("utf-8", errors="ignore")
        return str(ids).strip()

    def detailContent(self, ids):
        did = self._norm_ids(ids)
        if not did:
            return {'list': []}

        if did.isdigit():
            detail_url = self.host + '/archives/' + did + '/'
            vid = did
        elif did.startswith('/archives/'):
            detail_url = self.host + did
            m = re.search(r'/archives/(\d+)/', did)
            vid = m.group(1) if m else did
        else:
            detail_url = self.host + did
            vid = did

        result = {'list': []}
        html = self._get_html(detail_url, timeout=20)
        if not html:
            return result

        try:
            title = ''
            for p in [
                r'<h1[^>]*class="[^"]*title[^"]*"[^>]*>(.*?)</h1>',
                r'<meta[^>]*property="og:title"[^>]*content="([^"]*)"',
                r'<title>(.*?)</title>',
            ]:
                m = re.search(p, html, re.S)
                if m:
                    title = re.sub(r'<[^>]+>', '', m.group(1)).strip()
                    break

            purl, pic = self._extract_video_info_from_config(html)
            if not purl:
                purl = self._extract_video_13_strategies(html)

            if not pic:
                pic_m = re.search(r'<meta[^>]*property="og:image"[^>]*content="([^"]*)"', html)
                if pic_m:
                    pic = self._cover_url(pic_m.group(1))
            if not pic:
                img_m = re.search(r'<img[^>]*data-xkrkllgl="([^"]+)"', html)
                if img_m:
                    pic = self._cover_url(img_m.group(1))

            ep_info = EPISODE_PATTERN.search(title) if title else None
            if ep_info and purl:
                series_name = ep_info.group(1).strip()
                series_name = SERIES_CLEAN_PATTERN.sub(r'\1', series_name).strip() or series_name
                series_videos = self._search_series(series_name, vid)
                if series_videos and len(series_videos) > 1:
                    series_videos.sort(key=lambda x: x.get('episode_num', 0))
                    play_list = [
                        f"{v['episode_name']}${v['vod_play_url']}"
                        for v in series_videos if v.get('vod_play_url')
                    ]
                    result['list'].append({
                        "vod_id":        vid,
                        "vod_name":      title,
                        "vod_pic":       pic,
                        "vod_remarks":   f"共{len(series_videos)}集",
                        "vod_play_from": "剧集连播",
                        "vod_play_url":  "#".join(play_list),
                    })
                else:
                    result['list'].append(self._single_video(vid, title, pic, purl))
            else:
                result['list'].append(self._single_video(vid, title, pic, purl))
        except Exception as e:
            print(f"详情解析出错: {e}")
        return result

    def _single_video(self, vid, title, pic, purl):
        return {
            "vod_id": vid, "vod_name": title, "vod_pic": pic,
            "vod_play_from": "直链播放", "vod_play_url": purl,
        }

    def _extract_video_info_from_config(self, html):
        purl, pic = '', ''
        for pattern in [
            r'data-config="([^"]*)"',
            r'data-config=\s*"([^"]*?)"',
            r"data-config='([^']*)'",
        ]:
            match = re.search(pattern, html, re.S)
            if match:
                try:
                    config_str = match.group(1).replace('&quot;', '"').replace('\\/', '/')
                    config = json.loads(config_str)
                    video = config.get('video', {})
                    purl = video.get('url', '')
                    pic  = video.get('pic', '')
                    if purl:
                        break
                except Exception:
                    continue
        if pic:
            pic = self._cover_url(pic)
        return purl, pic

    def _extract_video_13_strategies(self, html):
        url, _ = self._extract_video_info_from_config(html)
        if url:
            return url
        patterns = [
            r'new\s+DPlayer\s*\(\s*\{[^}]*url\s*:\s*["\']([^"\']+)',
            r'"","url":"(.*?)"',
            r'<video[^>]+src="([^"]+)"',
            r'<source[^>]+src="([^"]+)"',
            r'<iframe[^>]+src="([^"]+)"',
            r'(https?://[^\s"\'<>]+\.m3u8[^\s"\'<>]*)',
            r'(https?://[^\s"\'<>]+\.mp4[^\s"\'<>]*)',
            r'data-url="([^"]+)"',
            r'data-src="([^"]+\.(?:m3u8|mp4))"',
        ]
        for p in patterns:
            m = re.search(p, html)
            if m:
                val = m.group(1)
                if p == r'"","url":"(.*?)"':
                    val = val.replace("\\", "")
                return val
        m = re.search(r'var player_[^=]+=\s*({.*?})', html, re.S)
        if m:
            try:
                data = json.loads(m.group(1))
                if data.get('url'):
                    return data['url']
            except Exception:
                pass
        m = re.search(r'playerConfig\s*=\s*({.*?})', html, re.S)
        if m:
            try:
                conf = json.loads(m.group(1))
                url = conf.get('url') or conf.get('video', {}).get('url')
                if url:
                    return url
            except Exception:
                pass
        m = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
        if m:
            try:
                data = json.loads(m.group(1))
                for item in data.get('@graph', [data]):
                    if item.get('@type') == 'VideoObject':
                        url = item.get('contentUrl') or item.get('embedUrl')
                        if url:
                            return url
            except Exception:
                pass
        all_media = re.findall(r'(https?://[^\s"\'<>]+\.(?:m3u8|mp4)[^\s"\'<>]*)', html)
        return all_media[0] if all_media else ""

    def _search_series(self, name, exclude_vid):
        series = []
        try:
            html = self._get_html(self.host + '/?s=' + quote(name))
            if not html:
                return series
            videos = self._parse_list_html(html)
            for v in videos:
                if str(v['vod_id']) == str(exclude_vid):
                    continue
                ep = EPISODE_PATTERN.search(v['vod_name'])
                if not ep:
                    continue
                v_series = ep.group(1).strip()
                v_series = SERIES_CLEAN_PATTERN.sub(r'\1', v_series).strip()
                if name in v_series or v_series in name or name in v['vod_name']:
                    ep_num_m = re.search(r'第(\d+)集', v['vod_name'])
                    ep_num = int(ep_num_m.group(1)) if ep_num_m else 0
                    d_url = (self.host + '/archives/' + str(v['vod_id']) + '/'
                             if str(v['vod_id']).isdigit()
                             else self.host + str(v['vod_id']))
                    dhtml = self._get_html(d_url)
                    if dhtml:
                        purl, _ = self._extract_video_info_from_config(dhtml)
                        purl = purl or self._extract_video_13_strategies(dhtml)
                        if purl:
                            series.append({
                                'vod_id': v['vod_id'], 'vod_name': v['vod_name'],
                                'episode_name': ep.group(2), 'episode_num': ep_num,
                                'vod_play_url': purl,
                            })
            self_url = (self.host + '/archives/' + str(exclude_vid) + '/'
                        if str(exclude_vid).isdigit()
                        else self.host + str(exclude_vid))
            dhtml = self._get_html(self_url)
            if dhtml:
                title_m = re.search(r'<h1[^>]*class="[^"]*title[^"]*"[^>]*>(.*?)</h1>', dhtml, re.S)
                title = re.sub(r'<[^>]+>', '', title_m.group(1)).strip() if title_m else ''
                purl, _ = self._extract_video_info_from_config(dhtml)
                purl = purl or self._extract_video_13_strategies(dhtml)
                if purl and title:
                    ep_m = EPISODE_PATTERN.search(title)
                    ep_num_m = re.search(r'第(\d+)集', title)
                    ep_num = int(ep_num_m.group(1)) if ep_num_m else 0
                    series.append({
                        'vod_id': exclude_vid, 'vod_name': title,
                        'episode_name': ep_m.group(2) if ep_m else f"第{ep_num}集",
                        'episode_num': ep_num, 'vod_play_url': purl,
                    })
        except Exception as e:
            print(f"系列聚合出错: {e}")
        return series

    # ==================== 搜索 ====================
    def searchContent(self, key, quick, pg="1"):
        return self.searchContentPage(key, quick, pg)

    def searchContentPage(self, key, quick, page="1"):
        page = str(page or "1")
        url = self.host + '/?s=' + quote(key)
        if page != '1':
            url = self.host + '/page/' + str(page) + '/?s=' + quote(key)
        html = self._get_html(url)
        videos = self._parse_list_html(html) if html else []
        return {
            'list': videos, 'page': int(page), 'pagecount': 9999,
            'limit': 90, 'total': len(videos),
        }

    # ==================== 播放 ====================
    def playerContent(self, flag, id, vipFlags=None):
        play_url = str(id).strip()
        if not play_url:
            return {"parse": 0, "playUrl": "", "url": "", "header": {}}
        video_url = play_url if play_url.startswith('http') else urljoin(self.host + "/", play_url)
        return {
            "parse": 0,
            "playUrl": "",
            "url": video_url,
            "header": json.dumps({
                "User-Agent": self.CONFIG.HEADERS["User-Agent"],
                "Referer":    self.host + '/',
                "Origin":     self.host,
            }, ensure_ascii=False),
        }

    # ==================== 本地代理 ====================
    def localProxy(self, param):
        try:
            if not isinstance(param, dict):
                return [400, "text/plain", b"invalid param"]
            ptype = param.get('type', '')
            if ptype in ('image', 'img'):
                return self._proxy_image(param)
            if ptype == 'm3u8':
                return self._proxy_m3u8(param)
            return [404, "text/plain", b"unsupported type"]
        except Exception as e:
            return [500, "text/plain", ("localProxy error: %s" % type(e).__name__).encode("utf-8")]

    def _proxy_image(self, params):
        url = params.get('url', '')
        if not url:
            return [404, "text/plain", b"no url"]
        if not url.startswith('http'):
            decoded = self._decode_url_param(url)
            if decoded:
                url = decoded
        if not url.startswith('http'):
            try:
                url = unquote(url)
            except Exception:
                pass
        if not url.startswith('http'):
            print(f"[img] url 无效: {str(url)[:80]}")
            return [404, "text/plain", b"invalid url"]

        try_urls = [('raw', url)]
        cdn = self._cdn_image_url(url)
        if cdn and cdn != url:
            try_urls.append(('cdn', cdn))

        for tag, try_url in try_urls:
            try:
                r = requests.get(
                    try_url,
                    headers={
                        'Referer': self.host + '/',
                        'User-Agent': self.CONFIG.HEADERS["User-Agent"],
                    },
                    timeout=15, proxies=self.proxies, verify=False,
                )
                if r.status_code != 200:
                    print(f"[img] {tag} HTTP {r.status_code}: {try_url}")
                    continue
                raw = r.content or b""
                if not raw:
                    print(f"[img] {tag} 内容为空: {try_url}")
                    continue
                if self._image_magic_ok(raw):
                    print(f"[img] {tag} 明图直通 ({len(raw)}B): {try_url}")
                    return [200, self._detect_image_type(raw), raw]
                decrypted = self._aes_decrypt_image(raw)
                if decrypted:
                    print(f"[img] {tag} 解密成功 ({len(decrypted)}B): {try_url}")
                    return [200, self._detect_image_type(decrypted), decrypted]
                print(f"[img] {tag} 解密失败，兜底返回原内容 "
                      f"({len(raw)}B, head={raw[:8].hex()}): {try_url}")
                return [200, "image/jpeg", raw]
            except Exception as e:
                print(f"[img] {tag} 请求异常 {type(e).__name__}: {try_url}")
                continue

        print(f"[img] 全链路失败: {url}")
        return [500, "text/plain", b"image failed"]

    def _decode_url_param(self, s):
        if not s:
            return ''
        try:
            pad = '=' * ((4 - len(s) % 4) % 4)
            decoded = base64.urlsafe_b64decode(s + pad).decode('utf-8')
            if decoded.startswith('http'):
                return decoded
        except Exception:
            pass
        try:
            pad = '=' * ((4 - len(s) % 4) % 4)
            decoded = base64.b64decode(s + pad).decode('utf-8')
            if decoded.startswith('http'):
                return decoded
        except Exception:
            pass
        return s if s.startswith('http') else ''

    def _detect_image_type(self, data):
        if not data:
            return "image/jpeg"
        if data[:8] == b'\x89PNG\r\n\x1a\n':
            return "image/png"
        if data[:6] in (b'GIF89a', b'GIF87a'):
            return "image/gif"
        if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
            return "image/webp"
        if data[:2] == b'\xff\xd8':
            return "image/jpeg"
        return "image/jpeg"

    def _image_magic_ok(self, data):
        if not data:
            return False
        return (data[:2] == b'\xff\xd8'
                or data[:8] == b'\x89PNG\r\n\x1a\n'
                or data[:6] in (b'GIF89a', b'GIF87a')
                or (data[:4] == b'RIFF' and data[8:12] == b'WEBP'))

    def _aes_decrypt_image(self, data):
        if not data or len(data) < 16:
            return None
        key  = self.CONFIG.IMG_AES_KEY.encode('utf-8')
        iv   = self.CONFIG.IMG_AES_IV.encode('utf-8')
        key2 = (self.CONFIG.IMG_AES_KEY[8:] + self.CONFIG.IMG_AES_KEY[:8]).encode('utf-8')
        iv2  = (self.CONFIG.IMG_AES_IV[8:] + self.CONFIG.IMG_AES_IV[:8]).encode('utf-8')
        try:
            for k, v in [(key, iv), (key2, iv2)]:
                try:
                    dec = unpad(AES.new(k, AES.MODE_CBC, v).decrypt(data), 16)
                    if self._image_magic_ok(dec):
                        return dec
                except Exception:
                    pass
            for k, _ in [(key, iv), (key2, iv2)]:
                try:
                    dec = unpad(AES.new(k, AES.MODE_ECB).decrypt(data), 16)
                    if self._image_magic_ok(dec):
                        return dec
                except Exception:
                    pass
        except Exception:
            pass
        return None

    def _proxy_m3u8(self, params):
        url = params.get('url', '')
        referer = params.get('referer', self.host + '/')
        if not url:
            return [404, "text/plain", b"no url"]
        try:
            r = requests.get(url, headers={'Referer': referer, 'Origin': self.host},
                             timeout=10, proxies=self.proxies, verify=False)
            if r.status_code != 200:
                return [404, "text/plain", b"download failed"]
            r.encoding = 'utf-8'
            text = r.text
        except Exception:
            return [404, "text/plain", b"download failed"]
        cleaned = self._clean_m3u8(text, url, referer)
        return [200, "application/vnd.apple.mpegurl", cleaned.encode("utf-8")]

    def _clean_m3u8(self, m3u8_text, m3u8_url='', referer=''):
        if not m3u8_text or "#EXTM3U" not in m3u8_text:
            return m3u8_text or "#EXTM3U\n"
        try:
            base = m3u8_url.rsplit('/', 1)[0] if m3u8_url else ''
            out = []
            for line in m3u8_text.replace("\r", "").split("\n"):
                s = line.strip()
                if not s:
                    continue
                if s.startswith("#"):
                    out.append(s)
                    continue
                if not s.startswith("http"):
                    s = base + "/" + s.lstrip("/") if base else s
                out.append(s)
            return "\n".join(out) + "\n"
        except Exception:
            return m3u8_text


# ==================================================================
# ⑤ 挂载 + 注册（顺序：先 auto_install，再 register）
# ==================================================================
auto_install(Spider, Config)

try:
    BaseSpider.register(Spider())
except Exception:
    pass


# ==================================================================
# ⑥ 关联页推荐 通用模板 v2（新增功能：播放页显示同列表页其它视频）
# ==================================================================
def _install_playlist_extension(_C, **opts):
    """
    关联页推荐安装函数（可重复调用，自动防重复 patch）

    ---------- 全部可选参数（有默认值，不传即可） ----------
    max_items        : int   关联项上限，0 = 不限制      默认 20
    only_first_src   : bool  只在第一条线路挂关联        默认 False
    nid_prefix       : str   伪协议前缀                  默认 "nid:"
    cache_page_limit : int   列表页缓存上限（最近 N 个） 默认 30
    cache_src_limit  : int   播放源缓存上限              默认 50
    enable           : bool  总开关，False 时完全不 patch 默认 True
    """
    if not opts.get("enable", True):
        return _C
    if getattr(_C, "_pl_patched", False):
        return _C
    _C._pl_patched = True

    # ---------- 解析配置 ----------
    MAX_ITEMS       = int(opts.get("max_items", 20))
    ONLY_FIRST_SRC  = bool(opts.get("only_first_src", False))
    NID_PREFIX      = opts.get("nid_prefix", "nid:")
    PAGE_LIMIT      = max(1, int(opts.get("cache_page_limit", 30)))
    SRC_LIMIT       = max(1, int(opts.get("cache_src_limit", 50)))

    # ---------- 保存原始方法 ----------
    _orig_init    = getattr(_C, "init", None)
    _orig_home    = getattr(_C, "homeContent", None)
    _orig_homev   = getattr(_C, "homeVideoContent", None)
    _orig_cate    = getattr(_C, "categoryContent", None)
    _orig_detail  = getattr(_C, "detailContent", None)
    _orig_search  = getattr(_C, "searchContent", None)
    _orig_searchp = getattr(_C, "searchContentPage", None)
    _orig_player  = getattr(_C, "playerContent", None)

    # ==============================================================
    # 内部工具函数
    # ==============================================================
    def _ensure(self):
        if not hasattr(self, "page_cache"):
            self.page_cache = {}
            self.page_index = {}
            self.page_keys  = []
            self._src_cache = {}

    def _clean(s):
        return str(s or "").replace("$", " ").replace("#", " ").strip()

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
        while len(self.page_keys) > PAGE_LIMIT:
            old = self.page_keys.pop(0)
            self.page_cache.pop(old, None)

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
        vod = ((r.get("list") or [None])[0]) or {}
        src = _split_sources(vod)
        if len(self._src_cache) >= SRC_LIMIT:
            try:
                self._src_cache.pop(next(iter(self._src_cache)))
            except Exception:
                pass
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
                    out.append("%s$%s" % (
                        _clean("%s %s" % (name, en or "%02d" % (i + 1))), u
                    ))
                return out
            if eps:
                return ["%s$%s" % (name, eps[0][1])]
            return ["%s$%s%s" % (name, NID_PREFIX, _enc(iid))]
        return ["%s$%s%s" % (name, NID_PREFIX, _enc(iid))]

    def _apply_playlist(self, vid, vod, items):
        sources = _split_sources(vod)
        _ensure(self)
        self._src_cache[str(vid)] = sources
        if not items or not sources:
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
        if ONLY_FIRST_SRC:
            indices = [0]
        else:
            indices = list(range(len(sources)))
        pf, pu = [], []
        for i in indices:
            if i >= len(sources):
                break
            sname, _e = sources[i]
            parts = []
            for it in plist:
                if MAX_ITEMS > 0 and len(parts) >= MAX_ITEMS:
                    break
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

    # ==============================================================
    # 包装后的对外方法
    # ==============================================================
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
        if vid.startswith(NID_PREFIX):
            vid = _dec(vid[len(NID_PREFIX):])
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
        if s.startswith(NID_PREFIX):
            vid = _dec(s[len(NID_PREFIX):])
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
            if not real:
                return {"parse": 0, "jx": 0, "url": "", "err": "关联播放失败"}
            id = real
        if not _orig_player:
            return {"parse": 0, "url": id}
        try:
            return _orig_player(self, flag, id, vipFlags, *a, **kw)
        except TypeError:
            try:
                return _orig_player(self, flag, id, vipFlags)
            except TypeError:
                return _orig_player(self, flag, id)

    # ==============================================================
    # 绑定到目标类
    # ==============================================================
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


# ---------- 调用入口（使用默认参数即可） ----------
try:
    _install_playlist_extension(Spider)
except Exception:
    pass
