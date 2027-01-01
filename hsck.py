#!/usr/bin/python
# coding=utf-8
# hsck.tv TVBox Python Spider + 多发布页并发自动解析 v1.3.0
# 入口: https://www.hsck.pw (301 到当前镜像)
# 发布页: https://88ck.tv/ https://99ck.tv/ https://hsck7.tv/ https://hsck8.tv/ https://hsck9.tv/
# 播放链: /v5/{id}-1-1.html 取 AK -> POST /static/count.php -> base64(m3u8)
#
# 维护原则:
#   1. 只往 PUBLISH_URLS 加"发布页/导航页"性质的域名，不要加内容站
#   2. 内容域名每天变，绝不要写死在 SEED_HOSTS 里当唯一依赖
#   3. 发布页数量可以多，并发解析不会线性拖慢启动
#   4. 某个发布页连续多次 warning 后再人工移除

import re
import json
import base64
import time
import random
import logging
from urllib.parse import quote, urlparse, urljoin, unquote
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
try:
    from bs4 import BeautifulSoup
except Exception:
    BeautifulSoup = None

from base.spider import Spider

LOG = logging.getLogger("hsck_publish")
if not LOG.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("[%(name)s] %(message)s"))
    LOG.addHandler(_h)
    LOG.setLevel(logging.INFO)


# ==================================================================
# 1. 站点配置（换站只改这里）
# ==================================================================
class Config:
    SITE_NAME     = "hsck"
    SITE_KEYWORDS = ["hsck", "海阔"]
    SITE_MARKERS  = ("/v5/", "pic-text", "vodtype")

    HOST_CACHE_KEY = "hsck_host_v3"
    PUB_CACHE_KEY  = "hsck_pub_v3"

    # 三级直达：已知 https 镜像，并行探测，最先命中就用
    # 内容域名每天变，这里只作为"最快路径"存在，全部失效时自动落到 PUBLISH_URLS
    SEED_HOSTS = [
        "https://333.9976hsck.cc",
        "https://444.9976hsck.cc",
        "https://9976hsck.cc",
        "https://333.9977hsck.cc",
        "https://www.hsck.pw",
    ]

    # 二级发布页：多个静态发布页，并发解析，谁先出候选谁先用
    # 这类域名是"元地址"，不承载内容、被封周期长，是唯一值得长期维护的列表
    # 内容二级域名每天变，由解析器运行时动态提取，不要写死
    PUBLISH_URLS = [
        "https://88ck.tv/",
        "https://99ck.tv/",
        "https://hsck7.tv/",
        "https://hsck8.tv/",
        "https://hsck9.tv/",
    ]

    # 一级跳转域名：也可以放多个
    SECONDARY_PUBLISH_URLS = []

    FALLBACK_HOST = "https://333.9976hsck.cc"

    # ---------- 缓存 TTL（秒） ----------
    # 内容域名每天变，host 缓存不要设太长，6 小时足够兜住同一天的会话
    HOST_CACHE_TTL = 6 * 3600
    # 发布页本身地址稳定，7 天不变
    PUB_CACHE_TTL  = 7 * 24 * 3600
    # 发布页并发解析线程数
    PUBLISH_WORKERS = 6

    # ---------- 超时与判定 ----------
    # 发布页是静态页，响应快，超时收紧，避免死域名拖慢启动
    PUBLISH_TIMEOUT   = 8
    PROBE_TIMEOUT     = 12
    FAST_TIMEOUT      = 8
    PROBE_MIN_HTML    = 1000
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

    HEADERS = {
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/131.0.0.0 Safari/537.36"),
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
# 2. 发布页解析器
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

    # ---------- 基础工具 ----------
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
        markers = (
            '发布页', '最新地址', '永久地址', '新地址', '访问地址',
            '收藏本站', '请收藏', '防走失', '导航页', '线路正常',
        )
        return any(m in html for m in markers)

    # ---------- 候选提取 ----------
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

    # ---------- 单发布页跳转链 ----------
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

    # ---------- 多发布页并发解析 ----------
    def _resolve_publish_urls(self, urls):
        """并发解析多个发布页，汇总全部候选去重。
        返回 (候选列表, {原发布页URL: 最终URL})。
        发布页数量 > 并发数时随机打乱，避免长期偏向列表头部。
        """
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

    # ---------- 内容站探测 ----------
    def _probe_one(self, host, timeout=None):
        base = self._origin(host) or host.rstrip("/")
        if not base:
            return ""

        bases = [base]
        # 发布页按钮常给 http://，内容站要求 https，做协议回退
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

    # ---------- 缓存读写 + TTL ----------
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
        """缓存是否在 TTL 内（按写入时的 ts 判断）"""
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

    # ---------- 主解析流程 ----------
    def resolve(self):
        # 1) HOST 缓存：TTL 内才信任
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

        # 2) PUB 缓存：TTL 内尝试复用发布页最终 URL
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

        # 3) SEED_HOSTS：并发探测已知镜像
        if self.cfg.SEED_HOSTS:
            self.log.info("[SEED] 并发探测 %d 个种子", len(self.cfg.SEED_HOSTS))
            hit = self._probe_hosts(list(self.cfg.SEED_HOSTS))
            if hit:
                self._write_cache(self.cfg.HOST_CACHE_KEY, {"host": hit})
                return hit

        # 4) PUBLISH_URLS：并发解析全部发布页，汇总候选统一探测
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

        # 5) SECONDARY_PUBLISH_URLS：并发解析一级跳转域名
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

        # 6) 回退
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
# 3. 零侵入挂载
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
# 4. hsck Spider 本体
# ==================================================================
class Spider(Spider):
    def __init__(self):
        super().__init__()
        self.entry = "https://www.hsck.pw"
        self.mirrors = [
            "https://333.9976hsck.cc",
            "https://444.9976hsck.cc",
            "https://9976hsck.cc",
            "https://333.9977hsck.cc",
        ]
        self.host = ""
        self.header = {
            "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                           "AppleWebKit/537.36 (KHTML, like Gecko) "
                           "Chrome/131.0.0.0 Safari/537.36"),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9",
        }
        self.session = requests.Session()
        self.session.headers.update(self.header)
        self.session.verify = False
        self.classes = []

    def init(self, extend=""):
        return True

    def isVideoFormat(self, url):
        formats = [".m3u8", ".mp4", ".flv", ".mkv", ".ts", ".avi"]
        return any(f in url.lower() for f in formats)

    def manualVideoCheck(self):
        return False

    def _resolve_host(self):
        if self.host:
            return self.host

        try:
            r = self.session.get(self.entry, headers=self.header,
                                 timeout=10, allow_redirects=False)
            loc = r.headers.get("Location", "")
            if r.status_code in (301, 302, 307, 308) and loc.startswith("http"):
                self.host = loc.rstrip("/")
                return self.host
        except Exception:
            pass

        for m in self.mirrors:
            if not m:
                continue
            try:
                r = self.session.get(m + "/", headers=self.header, timeout=10)
                text = r.text or ""
                if (r.status_code == 200 and len(text) > 10000 and
                        ("hsck" in text.lower() or "/v5/" in text)):
                    self.host = m
                    return self.host
            except Exception:
                continue

        self.host = self.mirrors[0] if self.mirrors else self.entry.rstrip("/")
        return self.host

    def _get(self, path, timeout=15):
        host = self._resolve_host()
        if not host:
            return ""
        last = ""
        for _ in range(3):
            try:
                r = self.session.get(host + path, timeout=timeout)
                if r.status_code == 200:
                    r.encoding = r.apparent_encoding or "utf-8"
                    return r.text
            except Exception as e:
                last = str(e)
            try:
                time.sleep(1)
            except Exception:
                pass
        return last

    def _fix_url(self, url):
        if not url:
            return ""
        if url.startswith("//"):
            return "https:" + url
        if url.startswith("/"):
            return self._resolve_host() + url
        return url

    def _parse_classes(self, html):
        classes = []
        seen = set()
        if not html:
            return classes

        if BeautifulSoup is not None:
            try:
                soup = BeautifulSoup(html, "html.parser")
                for a in soup.select('a[href^="/vodtype/"]'):
                    href = a.get("href", "")
                    m = re.search(r"/vodtype/(\d+)", href)
                    name = a.get_text(strip=True)
                    if not m or not name:
                        continue
                    tid = m.group(1)
                    if tid in seen:
                        continue
                    seen.add(tid)
                    classes.append({"type_id": tid, "type_name": name})
                if classes:
                    return classes
            except Exception:
                pass

        for m in re.finditer(
            r'<a[^>]+href=["\']/vodtype/(\d+)[^"\']*["\'][^>]*>(.*?)</a>',
            html, re.S
        ):
            tid = m.group(1)
            name = re.sub(r"<[^>]+>", "", m.group(2)).strip()
            if tid in seen or not name:
                continue
            seen.add(tid)
            classes.append({"type_id": tid, "type_name": name})
        return classes

    def _parse_list(self, html):
        videos = []
        seen = set()
        if not html:
            return videos

        if BeautifulSoup is not None:
            try:
                soup = BeautifulSoup(html, "html.parser")
                for a in soup.select('a[href^="/v5/"]'):
                    try:
                        href = a.get("href", "")
                        m = re.search(r"/v5/(\d+)-1-1\.html", href)
                        if not m:
                            continue
                        vid = m.group(1)
                        if vid in seen:
                            continue
                        seen.add(vid)

                        title = (a.get("title") or "").strip()
                        if not title:
                            li = a.find_parent("li")
                            if li is not None:
                                t = li.select_one("h4.title a")
                                if t is not None:
                                    title = t.get_text(strip=True)

                        pic = a.get("data-original") or ""
                        if not pic:
                            img = a.select_one("img")
                            if img is not None:
                                pic = img.get("data-original") or img.get("src") or ""

                        dur = ""
                        sp = a.select_one("span.pic-text")
                        if sp is not None:
                            dur = sp.get_text(strip=True)

                        if title:
                            videos.append({
                                "vod_id": vid,
                                "vod_name": title,
                                "vod_pic": self._fix_url(pic),
                                "vod_remarks": dur,
                            })
                    except Exception:
                        continue
                if videos:
                    return videos
            except Exception:
                pass

        pos = 0
        while True:
            i = html.find('/v5/', pos)
            if i < 0:
                break
            m = re.match(r"/v5/(\d+)-1-1\.html", html[i:i + 40])
            if not m:
                pos = i + 4
                continue
            vid = m.group(1)
            if vid in seen:
                pos = i + 4
                continue
            seen.add(vid)
            seg = html[max(0, i - 600):i + 600]
            tm = re.search(r'title="([^"]+)"', seg)
            pm = re.search(r'data-original="([^"]+)"', seg)
            dm = re.search(r'<span class="pic-text text-right">([^<]+)</span>', seg)
            title = tm.group(1).strip() if tm else ""
            if title:
                videos.append({
                    "vod_id": vid,
                    "vod_name": title,
                    "vod_pic": self._fix_url(pm.group(1) if pm else ""),
                    "vod_remarks": dm.group(1).strip() if dm else "",
                })
            pos = i + 4
        return videos

    def _page_count(self, html, tid):
        if not html:
            return 1
        m = re.search(r'<span class="num">\d+/(\d+)</span>', html)
        if m:
            return int(m.group(1))
        pages = [int(x) for x in re.findall(r"/vodtype/%s-(\d+)\.html" % tid, html)]
        if pages:
            return max(pages)
        return 1

    def getName(self):
        return "hsck-hsck.tv"

    def homeContent(self, filter=False):
        html = self._get("/")
        videos = self._parse_list(html) if html else []
        classes = self._parse_classes(html) if html else []
        if classes:
            self.classes = classes
        return {"class": self.classes, "list": videos}

    def homeVideoContent(self):
        html = self._get("/")
        videos = self._parse_list(html) if html else []
        return {"list": videos}

    def categoryContent(self, tid, pg, filter, extend):
        pg = int(pg) if str(pg).isdigit() else 1
        html = self._get("/vodtype/%s-%s.html" % (tid, pg))
        videos = self._parse_list(html) if html else []
        return {
            "list": videos,
            "page": pg,
            "pagecount": self._page_count(html, tid) if html else 1,
            "limit": len(videos),
            "total": 0,
        }

    def detailContent(self, ids):
        vid = ids[0]
        html = self._get("/v5/%s-1-1.html" % vid)
        title = ""
        if html:
            m = re.search(r"<title>(.*?)</title>", html, re.S)
            if m:
                title = re.sub(r"\s+", " ", m.group(1)).strip()
                title = title.replace(" - hsck-hsck.tv", "").replace(" - hsck", "").strip()
        return {
            "list": [{
                "vod_id": vid,
                "vod_name": title,
                "vod_pic": "",
                "vod_play_from": "默认",
                "vod_play_url": "第1集$%s" % vid,
            }]
        }

    def searchContent(self, key, quick, pg="1"):
        pg = int(pg) if str(pg).isdigit() else 1
        html = self._get("/vodsearch/%s----------%s---.html" % (quote(key), pg))
        videos = self._parse_list(html) if html else []
        pagecount = pg
        if html:
            m = re.search(r'<span class="num">\d+/(\d+)</span>', html)
            if m:
                pagecount = int(m.group(1))
            else:
                pages = [int(x) for x in re.findall(
                    r'/vodsearch/.*?-{10}(\d+)---\.html', html
                )]
                if pages:
                    pagecount = max(pages)
        return {
            "list": videos,
            "page": pg,
            "pagecount": pagecount,
            "limit": len(videos),
            "total": 0,
        }

    def playerContent(self, flag, id, vipFlags):
        vid = id
        host = self._resolve_host() or self.entry.rstrip("/")
        detail_url = host + "/v5/%s-1-1.html" % vid

        def _fallback():
            return {"parse": 1, "url": detail_url, "header": self.header}

        html = self._get("/v5/%s-1-1.html" % vid)
        if not html:
            return _fallback()

        m = re.search(r"AK='([0-9a-f]{64})'", html)
        if not m:
            return _fallback()

        try:
            r = self.session.post(
                host + "/static/count.php",
                data={
                    "id": vid, "sid": "1", "nid": "1",
                    "tk": m.group(1), "g": "1",
                    "x": "200", "y": "300", "dt": "1500",
                    "sw": "1080", "sh": "1920",
                },
                headers={
                    "Referer": detail_url,
                    "X-Requested-With": "XMLHttpRequest",
                    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                },
                timeout=15,
            )
            j = r.json()
            u = j.get("u", "")
            if not u:
                return _fallback()
            play_url = base64.b64decode(u).decode("utf-8", errors="ignore")
            if not play_url.startswith("http") or ".m3u8" not in play_url:
                return _fallback()
            return {
                "parse": 0,
                "url": play_url,
                "header": "User-Agent=%s&Referer=%s" % (
                    self.header["User-Agent"], detail_url
                ),
            }
        except Exception:
            return _fallback()


# ==================================================================
# 5. 挂载：文件末尾顶格
# ==================================================================
auto_install(Spider, Config)

# ==================================================================
# 6. 关联页推荐（追加到 auto_install(Spider, Config) 之后）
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

    MAX_ITEMS       = int(opts.get("max_items", 20))
    ONLY_FIRST_SRC  = bool(opts.get("only_first_src", False))
    NID_PREFIX      = opts.get("nid_prefix", "nid:")
    PAGE_LIMIT      = max(1, int(opts.get("cache_page_limit", 30)))
    SRC_LIMIT       = max(1, int(opts.get("cache_src_limit", 50)))

    _orig_init    = getattr(_C, "init", None)
    _orig_home    = getattr(_C, "homeContent", None)
    _orig_homev   = getattr(_C, "homeVideoContent", None)
    _orig_cate    = getattr(_C, "categoryContent", None)
    _orig_detail  = getattr(_C, "detailContent", None)
    _orig_search  = getattr(_C, "searchContent", None)
    _orig_searchp = getattr(_C, "searchContentPage", None)
    _orig_player  = getattr(_C, "playerContent", None)

    def _ensure(self):
        if not hasattr(self, "page_cache"):
            self.page_cache = {}
            self.page_index = {}
            self.page_keys  = []
            self._src_cache = {}

    def _clean(s):
        return str(s or "").replace("$", " ").replace("#", " ").strip()

    def _enc(s):
        try:
            return quote(str(s or ""), safe="")
        except Exception:
            return str(s or "")

    def _dec(s):
        try:
            return unquote(str(s or ""))
        except Exception:
            return str(s or "")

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

    def init(self, *a, **kw):
        _ensure(self)
        if _orig_init:
            return _orig_init(self, *a, **kw)

    def homeContent(self, *a, **kw):
        _ensure(self)
        r = _orig_home(self, *a, **kw) if _orig_home else {}
        try:
            _cache_page(self, ("home",), _as_result(r).get("list"))
        except Exception:
            pass
        return r

    def homeVideoContent(self, *a, **kw):
        _ensure(self)
        r = _orig_homev(self, *a, **kw) if _orig_homev else {"list": []}
        try:
            _cache_page(self, ("homev",), _as_result(r).get("list"))
        except Exception:
            pass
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
        except Exception:
            pass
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
        except Exception:
            pass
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
        except Exception:
            pass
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


# ==================================================================
# 【改这里】调用入口：hsck 文件里类名就是 Spider，无需修改
# ==================================================================
try:
    _install_playlist_extension(Spider)
except Exception:
    pass
