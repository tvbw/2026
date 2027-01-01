#!/usr/bin/python
# -*- coding: utf-8 -*-
"""
91JAV · v3分层自愈 + 发布页探测 + 自动目录平铺 + 关联推荐
=================================================================
架构：
  ① SiteConfig      —— 站点身份 + 三层域名 + 缓存 TTL
  ② PublishResolver —— 与站点无关的发布页解析引擎（hsck.py 同款）
  ③ auto_install    —— 零侵入包装 init，注入 host
  ④ Spider          —— 91jav 业务 + 自动目录 + 关联推荐
"""
import base64
import json
import re
import time
import random
import logging
from urllib.parse import quote, urljoin, urlparse, unquote
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

from base.spider import Spider as BaseSpider

try:
    from Crypto.Cipher import AES
    from Crypto.Util.Padding import unpad
    _HAS_CRYPTO = True
except Exception:
    _HAS_CRYPTO = False

try:
    from bs4 import BeautifulSoup
except Exception:
    BeautifulSoup = None

try:
    import urllib3
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
except Exception:
    pass

LOG = logging.getLogger("91jav_publish")
if not LOG.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("[%(name)s] %(message)s"))
    LOG.addHandler(_h)
    LOG.setLevel(logging.INFO)


# ==================================================================
# ① 站点配置
# ==================================================================
class SiteConfig:
    SITE_NAME     = "91JAV"
    SITE_KEYWORDS = ["91jav", "91JAV", "91av"]
    SITE_MARKERS  = ["bind_video_img", "/videos/"]

    HOST_CACHE_KEY = "91jav_host_v3"
    PUB_CACHE_KEY  = "91jav_pub_v3"

    # 三级直达：已知内容站镜像，最先并发探测
    SEED_HOSTS = [
        "https://d1k2g3uxo1hd2n.cloudfront.net/",
        "https://d2yoi0b6klz1jh.cloudfront.net/",
        "https://cabin.zbywlcc.com/",
    ]

    # 二级发布页：导航页，并发解析候选
    PUBLISH_URLS = [
        "https://91jav35.cc/",
        "https://91jav36.cc/",
        "https://91jav37.cc/",
    ]

    # 一级跳板域名
    SECONDARY_PUBLISH_URLS = []

    FALLBACK_HOST = "https://cabin.zbywlcc.com"

    # 缓存 TTL
    HOST_CACHE_TTL  = 6 * 3600
    PUB_CACHE_TTL   = 7 * 24 * 3600
    PUBLISH_WORKERS = 6

    # 超时与判定
    PUBLISH_TIMEOUT   = 8
    PROBE_TIMEOUT     = 8
    FAST_TIMEOUT      = 8
    PROBE_MIN_HTML    = 3000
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
        "User-Agent": ("Mozilla/5.0 (Linux; Android 10; SM-G981B) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/120.0.0.0 Mobile Safari/537.36"),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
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


# ==================================================================
# ② PublishResolver（与 hsck.py 同款）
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
                   '收藏本站', '请收藏', '防走失', '导航页', '线路正常')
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

    def _resolve_publish_urls(self, urls):
        urls = [u for u in (urls or []) if u]
        if not urls:
            return [], {}
        ordered = list(urls)
        random.shuffle(ordered)

        def _work(url):
            try:
                cands, pub_final = self._resolve_publish_chain(url)
                return url, cands, pub_final
            except Exception as e:
                self.log.debug("发布页解析异常 %s: %s", url, e)
                return url, [], ""

        candidates, seen = [], set()
        finals = {}

        def _collect(url, cands, pub_final):
            if not cands and not pub_final:
                self.log.warning("[发布页] 无候选: %s", url)
            for c in cands:
                c = c.rstrip("/")
                if c and c not in seen:
                    seen.add(c)
                    candidates.append(c)
            if pub_final:
                finals[url] = pub_final

        ex = None
        try:
            ex = ThreadPoolExecutor(max_workers=min(self.cfg.PUBLISH_WORKERS, len(ordered)))
        except Exception:
            ex = None

        if ex is None:
            for u in ordered:
                _collect(*_work(u))
            return candidates, finals

        try:
            futs = [ex.submit(_work, u) for u in ordered]
            try:
                for f in as_completed(futs, timeout=self.cfg.PUBLISH_TIMEOUT + 3):
                    try:
                        url, cands, pub_final = f.result()
                    except Exception:
                        continue
                    _collect(url, cands, pub_final)
            except Exception:
                pass
        finally:
            try:
                ex.shutdown(wait=False)
            except Exception:
                pass

        self.log.info("[发布页] 共解析 %d 个发布页，汇总 %d 个候选",
                      len(ordered), len(candidates))
        return candidates, finals

    def _probe_one(self, host, timeout=None):
        base = self._origin(host) or host.rstrip("/")
        if not base:
            return ""
        bases = [base]
        if base.startswith("http://"):
            bases.append("https://" + base[len("http://"):])
        paths = self.cfg.PROBE_PATHS or ("/",)
        for base_try in bases:
            for path in paths:
                if not path.startswith("/"):
                    path = "/" + path
                url = base_try + path
                r = self._fetch(url, timeout or self.cfg.PROBE_TIMEOUT,
                                allow_redirects=True)
                if r is None or r.status_code != 200:
                    continue
                if not self._site_ok(r.text):
                    continue
                final = self._origin(getattr(r, "url", None) or base_try) or base_try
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

    def _cache_fresh(self, key, ttl):
        if not self.cache_get:
            return False
        try:
            raw = self.cache_get(key)
        except Exception:
            return False
        if not raw:
            return False
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", "ignore")
        s = raw if isinstance(raw, str) else str(raw)
        try:
            if s.strip().startswith("{"):
                d = json.loads(s)
                ts = int(d.get("ts") or 0)
                if ts and (time.time() - ts) < ttl:
                    return True
        except Exception:
            pass
        return False

    def resolve(self):
        cached_host = self._read_cache(self.cfg.HOST_CACHE_KEY, "host")
        if cached_host and not self._is_publish_origin(cached_host):
            if self._cache_fresh(self.cfg.HOST_CACHE_KEY, self.cfg.HOST_CACHE_TTL):
                hit = self._probe_one(cached_host, self.cfg.FAST_TIMEOUT)
                if hit:
                    self.log.info("[HOST缓存] 有效: %s", hit)
                    if hit != cached_host:
                        self._write_cache(self.cfg.HOST_CACHE_KEY, {"host": hit})
                    return hit
                self.log.info("[HOST缓存] 失效: %s", cached_host)
            else:
                self.log.info("[HOST缓存] 过期: %s", cached_host)

        pub_cached = self._read_cache(self.cfg.PUB_CACHE_KEY, "pub")
        if pub_cached and self._cache_fresh(self.cfg.PUB_CACHE_KEY, self.cfg.PUB_CACHE_TTL):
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
                    self.log.info("[PUB缓存] %s -> 命中 %s", pub_cached, hit)
                    self._write_cache(self.cfg.HOST_CACHE_KEY, {"host": hit})
                    return hit
            self.log.info("[PUB缓存] 失效: %s", pub_cached)
        elif pub_cached:
            self.log.info("[PUB缓存] 过期: %s", pub_cached)

        if self.cfg.SEED_HOSTS:
            self.log.info("[SEED] 并发探测 %d 个种子", len(self.cfg.SEED_HOSTS))
            hit = self._probe_hosts(list(self.cfg.SEED_HOSTS))
            if hit:
                self._write_cache(self.cfg.HOST_CACHE_KEY, {"host": hit})
                return hit

        if self.cfg.PUBLISH_URLS:
            self.log.info("[发布页] 并发解析 %d 个发布页", len(self.cfg.PUBLISH_URLS))
            cands, finals = self._resolve_publish_urls(self.cfg.PUBLISH_URLS)
            if finals:
                first_final = next(iter(finals.values()))
                self._write_cache(self.cfg.PUB_CACHE_KEY, {"pub": first_final})
            hit = self._probe_hosts(cands)
            if hit:
                self.log.info("[发布页] 命中: %s", hit)
                self._write_cache(self.cfg.HOST_CACHE_KEY, {"host": hit})
                return hit

        if self.cfg.SECONDARY_PUBLISH_URLS:
            self.log.info("[跳转页] 并发解析 %d 个跳转域名",
                          len(self.cfg.SECONDARY_PUBLISH_URLS))
            cands, finals = self._resolve_publish_urls(self.cfg.SECONDARY_PUBLISH_URLS)
            if finals:
                first_final = next(iter(finals.values()))
                self._write_cache(self.cfg.PUB_CACHE_KEY, {"pub": first_final})
            hit = self._probe_hosts(cands)
            if hit:
                self.log.info("[跳转页] 命中: %s", hit)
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
# ③ auto_install
# ==================================================================
def auto_install(SpiderCls, cfg=None):
    cfg = cfg or SiteConfig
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

    def _manual_host(extend):
        try:
            if isinstance(extend, dict):
                return str(extend.get("host") or "").strip()
            if isinstance(extend, str):
                s = extend.strip()
                if s.startswith("http://") or s.startswith("https://"):
                    return s.rstrip("/")
                if s.startswith("{"):
                    return str(json.loads(s).get("host") or "").strip()
        except Exception:
            pass
        return ""

    def patched_init(self, extend="", *args, **kwargs):
        _early_parse_proxies(self, extend)

        host = _manual_host(extend)
        if not host:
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
class Spider(BaseSpider):
    CONFIG = SiteConfig

    def getName(self):
        return "91JAV"

    # ---------------- 初始化 ----------------
    def init(self, extend=""):
        self.name = "91JAV"
        self.proxies = {}
        self.backup_hosts = []
        self.shield = []
        self._img_cache = {}
        self.aes_key = b"f5d965df75336270"
        self.aes_iv  = b"97b60394abc2fbe1"

        # 目录相关（防 AttributeError）
        self.categories = []
        self.tids = {}
        self.filters = {}
        self.themes = []
        self.theme_sorts = [
            {"n": "最近更新", "v": "update"},
            {"n": "最近最佳", "v": "hot"},
            {"n": "观看最多", "v": "watch"},
            {"n": "收藏最多", "v": "favorite"},
        ]
        self._filters_actress = []

        # 解析 extend
        user_host = None
        if isinstance(extend, dict):
            user_host = extend.get("host")
            self.backup_hosts = extend.get("backup_hosts", []) or []
            self.shield = extend.get("shield", []) or []
            if isinstance(extend.get("proxies"), dict):
                self.proxies = extend["proxies"]
        elif isinstance(extend, str) and extend.strip():
            s = extend.strip()
            if s.startswith("{"):
                try:
                    cfg = json.loads(s)
                    user_host = cfg.get("host")
                    self.backup_hosts = cfg.get("backup_hosts", []) or []
                    self.shield = cfg.get("shield", []) or []
                    if isinstance(cfg.get("proxies"), dict):
                        self.proxies = cfg["proxies"]
                except Exception:
                    pass
            elif "://" in s:
                user_host = s

        self.headers = dict(self.CONFIG.HEADERS)
        self.session = requests.Session()
        self.session.headers.update(self.headers)

        # 自愈
        if user_host:
            self._set_host(user_host.rstrip("/"))
            print(f"使用用户指定站点: {self.host}")
        elif getattr(self, "host", ""):
            self._set_host(self.host)
            print(f"使用站点: {self.host}")
        else:
            fb = self.CONFIG.SEED_HOSTS[0].rstrip("/") if self.CONFIG.SEED_HOSTS else ""
            self._set_host(fb)
            print(f"使用站点（兜底）: {self.host}")

    # ---------------- host 工具 ----------------
    def _set_host(self, h):
        self.host = h.rstrip("/")
        self.headers["Referer"] = self.host + "/"
        if hasattr(self, "session"):
            self.session.headers.update(self.headers)

    def _hosts(self):
        return list(dict.fromkeys([self.host] + self.backup_hosts + self.shield))

    def _probe_fetch(self, url, timeout=None):
        try:
            return self.session.get(
                url,
                headers=self.CONFIG.HEADERS,
                timeout=timeout or self.CONFIG.PROBE_TIMEOUT,
                verify=False,
                allow_redirects=True,
            )
        except Exception:
            return None

    def _re_resolve(self):
        """域名挂了：重新解析，成功则切换。"""
        try:
            def _fetch(url, timeout=None, allow_redirects=True):
                try:
                    return requests.get(
                        url,
                        headers=self.CONFIG.HEADERS,
                        timeout=timeout or self.CONFIG.PROBE_TIMEOUT,
                        verify=False,
                        allow_redirects=allow_redirects,
                    )
                except Exception:
                    return None
            resolver = PublishResolver(
                self.CONFIG, _fetch,
                cache_get=getattr(self, "getCache", None),
                cache_set=getattr(self, "setCache", None),
            )
            new_host = resolver.resolve()
            if new_host and new_host.rstrip("/") != self.host.rstrip("/"):
                self._set_host(new_host)
                print(f"域名切换: → {new_host}")
                return True
            return bool(new_host)
        except Exception as e:
            LOG.debug("re_resolve 异常: %s", e)
            return False

    # ---------------- 通用请求 ----------------
    def _get(self, url):
        url = self._fix(url)
        for attempt in range(2):
            try:
                r = self.session.get(
                    url,
                    headers=self.headers,
                    timeout=12,
                    verify=False,
                    proxies=self.session.proxies or None,
                )
                r.encoding = r.apparent_encoding or "utf-8"
                if r.status_code == 200 and r.text:
                    return r.text
            except Exception as e:
                LOG.debug("GET %s 异常: %s", url, e)
            if attempt == 0:
                if not self._re_resolve():
                    break
                url = self._fix(url)
        return ""

    def _fix(self, url):
        return urljoin(self.host + "/", (url or "").strip().replace("`", "").replace("\\/", "/"))

    # ---------------- 图片处理 ----------------
    def _aes_dec(self, data):
        if not data or not _HAS_CRYPTO:
            return b""
        try:
            return unpad(AES.new(self.aes_key, AES.MODE_CBC, self.aes_iv).decrypt(data), AES.block_size)
        except Exception:
            return b""

    def _pic(self, url):
        u = self._fix(url)
        if not u.startswith("http"):
            return u
        if "assets/images/categories" in u:
            return u
        b64 = base64.b64encode(u.encode()).decode()
        try:
            proxy = self.getProxyUrl() + "&url=" + b64 + "&type=img"
        except Exception:
            proxy = ""
        if proxy and proxy.startswith("http"):
            return proxy
        return "localProxy?type=img&url=" + b64

    def localProxy(self, param):
        if not param or str(param.get("type") or "") != "img":
            return [404, "text/plain", "", ""]
        try:
            u = base64.b64decode(str(param.get("url") or "")).decode("utf-8")
            if u in self._img_cache:
                return [200, "image/jpeg", self._img_cache[u], ""]
            r = self.session.get(
                u,
                headers={
                    "User-Agent": self.headers.get("User-Agent", "Mozilla/5.0"),
                    "Referer": self.host + "/",
                },
                timeout=20, verify=False, proxies=self.session.proxies or None,
            )
            data = r.content or b""
            if not data:
                return [404, "text/plain", "", ""]
            dec = self._aes_dec(data)
            if dec and (dec[:3] == b"\xff\xd8\xff" or dec[:4] == b"\x89PNG" or dec[:3] == b"GIF"):
                self._img_cache[u] = dec
                return [200, "image/jpeg", dec, ""]
            self._img_cache[u] = data
            return [200, "image/jpeg", data, ""]
        except Exception:
            return [500, "text/plain", "", ""]

    def _ext(self, extend):
        if isinstance(extend, dict):
            return extend
        if isinstance(extend, str) and extend.strip().startswith("{"):
            try:
                return json.loads(extend)
            except Exception:
                return {}
        return {}

    # ---------------- 分页 ----------------
    def _pagecount(self, html, pg):
        nums = []
        for m in re.finditer(r'<a[^>]*class="[^"]*page-link[^"]*"[^>]*href="([^"]*)"', html or ""):
            mm = re.search(r"/(\d+)(?:[;?]|$)", m.group(1))
            if mm:
                nums.append(int(mm.group(1)))
        for m in re.finditer(r'<a[^>]*class="[^"]*page-link[^"]*"[^>]*>\s*(\d+)\s*</a>', html or ""):
            nums.append(int(m.group(1)))
        nxt = re.search(r'<a[^>]*rel="next"[^>]*>', html or "") or ("下一页" in (html or ""))
        return max(nums + [pg + 1 if nxt else pg])

    # ---------------- 列表解析 ----------------
    def _list(self, html):
        out = []
        seen = set()
        for b in re.split(r'bind_video_img', html or "")[1:]:
            try:
                m = re.search(r'<a\s+href="([^"]*videos/[^"]+)"[^>]*>', b)
                if not m:
                    continue
                href = self._fix(m.group(1))
                if href in seen:
                    continue
                seen.add(href)
                im = re.search(r'<img[^>]*?(?:z-image-loader-url|data-src|src)="([^"]*)"', b)
                pic = self._pic(im.group(1)) if im else ""
                nm = re.search(r'<h3[^>]*class="[^"]*title[^"]*"[^>]*>\s*<a[^>]*>([^<]+)</a>', b)
                name = ""
                if nm:
                    name = re.sub(r"\s+", " ", nm.group(1)).strip()
                if not name:
                    am = re.search(r'<img[^>]*alt="([^"]*)"', b)
                    name = am.group(1) if am else ""
                if not name:
                    name = href.rsplit("/", 1)[-1]
                rm = re.search(r'<span class="label">([^<]+)</span>', b)
                remarks = rm.group(1) if rm else ""
                if "广告" in remarks:
                    remarks = ""
                out.append({"vod_id": href, "vod_name": name, "vod_pic": pic, "vod_remarks": remarks})
            except Exception:
                continue
        return out

    def _theme_list(self, html):
        out = []
        seen = set()
        for m in re.finditer(
            r'<a href="/theme/detail/(\d+)/([a-z]*)"[^>]*>\s*<div class="overlay"></div>\s*'
            r'<img[^>]*src="([^"]*)"[^>]*alt="([^"]*)"(.*?)</a>',
            html or "", re.S,
        ):
            try:
                tid = m.group(1)
                if tid in seen:
                    continue
                seen.add(tid)
                name = m.group(4).strip()
                pic = self._fix(m.group(3))
                seg = m.group(5)
                cm = re.search(r'<span class="label">(\d+)\s*部影片</span>', seg)
                remarks = (cm.group(1) + " 部影片") if cm else ""
                out.append({"vod_id": "theme$" + tid, "vod_name": name,
                            "vod_pic": pic, "vod_remarks": remarks, "vod_tag": "folder"})
            except Exception:
                continue
        return out

    def _actress_list(self, html):
        out = []
        seen = set()
        for m in re.finditer(
            r'<a href="/actress/detail/(\d+)/([a-z]+)"[^>]*>\s*<div class="media">(.*?)</a>',
            html or "", re.S,
        ):
            try:
                aid = m.group(1)
                if aid in seen:
                    continue
                seen.add(aid)
                if aid not in self._filters_actress:
                    self._filters_actress.append(aid)
                seg = m.group(3)
                nm = re.search(r'alt="([^"]*)"', seg)
                name = nm.group(1) if nm else "女优" + aid
                pm = re.search(r'z-image-loader-url="([^"]*)"', seg)
                pic = self._pic(pm.group(1)) if pm else ""
                cm = re.search(r'<span>(\d+)\s*部影片</span>', seg)
                remarks = (cm.group(1) + " 部影片") if cm else ""
                out.append({"vod_id": "actress$" + aid, "vod_name": name,
                            "vod_pic": pic, "vod_remarks": remarks, "vod_tag": "folder"})
            except Exception:
                continue
        return out

    # ---------------- 自动目录抓取（二级/三级平铺） ----------------
    def _parse_classes(self, html):
        """从首页自动获取分类目录，支持二级/三级下拉平铺。"""
        classes = []
        seen = set()
        tids = {}
        if not html:
            return classes

        def _clean(name):
            return " ".join(str(name or "").split())

        def _add(href, name, parent=""):
            href = (href or "").strip()
            name = _clean(name)
            if not href or not name or href == "#":
                return
            low = href.lower()
            if low.startswith(("javascript:", "mailto:", "tel:", "data:")):
                return
            # 完整 URL 转相对路径
            if low.startswith("http"):
                try:
                    p = urlparse(href)
                    if p.netloc and self.host:
                        host_netloc = urlparse(self.host).netloc.lower()
                        if p.netloc.lower() != host_netloc:
                            return
                    href = p.path or "/"
                except Exception:
                    return
            if not href.startswith("/"):
                return
            href = href.rstrip("/") or "/"
            if href in seen:
                return
            seen.add(href)
            show = name
            if parent:
                show = "%s·%s" % (parent, name)
            classes.append({"type_name": show, "type_id": href})
            tids[href] = href

        # 优先 BeautifulSoup
        if BeautifulSoup is not None:
            try:
                soup = BeautifulSoup(html, "html.parser")
                nav_selectors = [
                    "ul.navbar-nav", "ul.nav", "nav ul", ".menu",
                    ".nav-menu", ".navbar-nav", "header nav",
                ]
                for sel in nav_selectors:
                    navs = soup.select(sel)
                    if not navs:
                        continue
                    for nav in navs:
                        for li in nav.select("li"):
                            a = li.find("a")
                            if not a:
                                continue
                            href = a.get("href", "")
                            name = (a.get_text(strip=True) or a.get("title", "")).strip()
                            if not name:
                                continue
                            sub = li.find("ul")
                            if sub:
                                if href and href != "#":
                                    _add(href, name)
                                for sub_a in sub.select("a"):
                                    sub_href = sub_a.get("href", "")
                                    sub_name = (sub_a.get_text(strip=True)
                                                or sub_a.get("title", "")).strip()
                                    if sub_name:
                                        _add(sub_href, sub_name, parent=name)
                            else:
                                _add(href, name)
                    if classes:
                        break
            except Exception:
                pass

        # 兜底：正则，只在 nav 区域内抓
        if not classes:
            for nav_m in re.finditer(
                r'<(?:nav|ul)[^>]*(?:class="[^"]*nav[^"]*"|role="navigation")[^>]*>(.*?)</(?:nav|ul)>',
                html, re.S,
            ):
                nav_html = nav_m.group(1)
                for a_m in re.finditer(
                    r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
                    nav_html, re.S,
                ):
                    href = a_m.group(1)
                    name = re.sub(r'<[^>]+>', '', a_m.group(2)).strip()
                    if name:
                        _add(href, name)

        return classes

    def _load_themes_and_actress(self):
        """加载主题和女优，用于 filters。"""
        if not self.themes:
            html = self._get(self.host + "/theme")
            if html:
                for item in self._theme_list(html):
                    vid = item.get("vod_id", "")
                    if vid.startswith("theme$"):
                        tid = vid.split("$", 1)[1]
                        name = item.get("vod_name", "")
                        if tid and name:
                            self.themes.append((tid, name))
        if not self._filters_actress:
            html = self._get(self.host + "/actress/hot/")
            if html:
                self._actress_list(html)  # 会填充 self._filters_actress

    # ---------------- 首页 / 分类 ----------------
    def homeContent(self, filter=False):
        html = self._get(self.host + "/")
        if not html:
            return {"class": [], "list": [], "filters": {}}

        classes = self._parse_classes(html)
        if not classes:
            classes = [{"type_name": "首页", "type_id": "/"}]

        # 追加固定栏目
        if not any(c["type_id"] == "/theme" for c in classes):
            classes.append({"type_name": "主题", "type_id": "/theme"})
        if not any(c["type_id"] == "/actress/hot" for c in classes):
            classes.append({"type_name": "女优", "type_id": "/actress/hot"})

        self.categories = classes

        # 填充主题和女优
       
