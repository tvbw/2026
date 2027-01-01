#!/usr/bin/python
# -*- coding: utf-8 -*-
"""
91JAV · v3发布页自愈 + 自动目录平铺 + 关联推荐 完整版
========================================================
修复点：
  1. 修正 SITE_KEYWORDS 语法错误（原 [91jav] 导致 import 失败）
  2. auto_install 与 Spider.init 的 host 传递链路打通
  3. 自动从首页导航提取分类，支持二级/三级下拉平铺为「父·子」
  4. detailContent 增加关联推荐解析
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
    SITE_NAME = "91JAV"
    # 修正：必须是字符串列表
    SITE_KEYWORDS = ["91jav", "91JAV", "91av", "bind_video_img"]
    SITE_MARKERS = ["bind_video_img", "/videos/"]

    HOST_CACHE_KEY = "91jav_host_v3"
    PUB_CACHE_KEY = "91jav_pub_v3"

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

    SECONDARY_PUBLISH_URLS = []
    FALLBACK_HOST = "https://cabin.zbywlcc.com"

    HOST_CACHE_TTL = 6 * 3600
    PUB_CACHE_TTL = 7 * 24 * 3600
    PUBLISH_WORKERS = 6

    PUBLISH_TIMEOUT = 8
    PROBE_TIMEOUT = 8
    FAST_TIMEOUT = 8
    PROBE_MIN_HTML = 3000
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
            if kw and kw in text:
                return True
        return False


# ==================================================================
# ② PublishResolver（与 hsck.py 同款，零修改）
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
            except Exception:
                return None
        except Exception:
            return None

    def _site_ok(self, html):
        if not html or len(html) < self.cfg.PROBE_MIN_HTML:
            return False
        low = html.lower()
        marker_hit = any((m.lower() in low) for m in self.cfg.SITE_MARKERS)
        return marker_hit or self.cfg.match_keyword(html)

    def _extract_candidates(self, html, base_url=""):
        if not html:
            return []
        hosts, seen = [], set()

        def _add(raw):
            h = self._normalize_url(raw, base_url)
            h = self._origin(h)
            if not h:
                return
            hl = h.lower()
            if any(b in hl for b in self.cfg.DOMAIN_BLACKLIST):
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
        for m in re.finditer(
            r'(?:新地址|新网址|永久地址|最新地址|官方入口|请访问|访问地址)[：:\s]*'
            r'((?:https?://)?[a-zA-Z0-9][a-zA-Z0-9.\-]{3,}\.[a-zA-Z]{2,10})',
            html,
        ):
            u = m.group(1)
            if not u.startswith("http"):
                u = "https://" + u
            _add(u)
        return hosts[:30]

    def _resolve_publish_chain(self, start_url):
        cur = start_url.rstrip("/") + "/"
        visited, candidates = set(), []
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
            candidates.extend(self._extract_candidates(html, final_url))
            break
        seen, uniq = set(), []
        for c in candidates:
            c = c.rstrip("/")
            if c and c not in seen:
                seen.add(c)
                uniq.append(c)
        return uniq, ""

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
            except Exception:
                return url, [], ""

        candidates, seen, finals = [], set(), {}

        def _collect(url, cands, pub_final):
            for c in cands:
                c = c.rstrip("/")
                if c and c not in seen:
                    seen.add(c)
                    candidates.append(c)
            if pub_final:
                finals[url] = pub_final

        ex = ThreadPoolExecutor(max_workers=min(self.cfg.PUBLISH_WORKERS, len(ordered)))
        try:
            futs = [ex.submit(_work, u) for u in ordered]
            for f in as_completed(futs, timeout=self.cfg.PUBLISH_TIMEOUT + 3):
                try:
                    _collect(*f.result())
                except Exception:
                    continue
        finally:
            ex.shutdown(wait=False)
        return candidates, finals

    def _probe_one(self, host, timeout=None):
        base = self._origin(host) or host.rstrip("/")
        if not base:
            return ""
        bases = [base]
        if base.startswith("http://"):
            bases.append("https://" + base[len("http://"):])
        for base_try in bases:
            r = self._fetch(base_try + "/", timeout or self.cfg.PROBE_TIMEOUT,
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
        ex = ThreadPoolExecutor(max_workers=min(8, len(hosts)))
        try:
            futs = {ex.submit(self._probe_one, h): h for h in hosts}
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
        finally:
            ex.shutdown(wait=False)
        return ""

    def resolve(self):
        # 1) HOST 缓存
        cached = self._read_cache(self.cfg.HOST_CACHE_KEY, "host")
        if cached and not self._is_publish_origin(cached):
            hit = self._probe_one(cached, self.cfg.FAST_TIMEOUT)
            if hit:
                return hit

        # 2) SEED_HOSTS
        if self.cfg.SEED_HOSTS:
            hit = self._probe_hosts(list(self.cfg.SEED_HOSTS))
            if hit:
                self._write_cache(self.cfg.HOST_CACHE_KEY, {"host": hit})
                return hit

        # 3) PUBLISH_URLS
        if self.cfg.PUBLISH_URLS:
            cands, finals = self._resolve_publish_urls(self.cfg.PUBLISH_URLS)
            hit = self._probe_hosts(cands)
            if hit:
                self._write_cache(self.cfg.HOST_CACHE_KEY, {"host": hit})
                return hit

        # 4) FALLBACK
        if self.cfg.FALLBACK_HOST:
            return self.cfg.FALLBACK_HOST.rstrip("/")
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
                    headers=dict(cfg.HEADERS),
                    timeout=timeout or cfg.PROBE_TIMEOUT,
                    verify=False,
                    allow_redirects=allow_redirects,
                )
            except Exception:
                return None
        resolver = PublishResolver(cfg, _fetch,
                                   cache_get=getattr(self, "getCache", None),
                                   cache_set=getattr(self, "setCache", None))
        return resolver.resolve()

    def patched_init(self, extend="", *args, **kwargs):
        # 从 extend 提取手动 host
        manual_host = ""
        if isinstance(extend, dict):
            manual_host = str(extend.get("host") or "").strip()
        elif isinstance(extend, str) and extend.strip().startswith("{"):
            try:
                manual_host = str(json.loads(extend).get("host") or "").strip()
            except Exception:
                pass
        elif isinstance(extend, str) and extend.strip().startswith("http"):
            manual_host = extend.strip().rstrip("/")

        host = manual_host
        if not host:
            host = _resolve_host(self)

        # 注入 host 到 extend
        if host:
            if isinstance(extend, dict):
                extend = dict(extend)
                extend.setdefault("host", host)
            elif isinstance(extend, str) and extend.strip().startswith("{"):
                try:
                    d = json.loads(extend)
                    d.setdefault("host", host)
                    extend = json.dumps(d)
                except Exception:
                    pass

        # 调用原始 init
        if original_init:
            try:
                original_init(self, extend, *args, **kwargs)
            except TypeError:
                original_init(self, extend)

        # 确保 self.host 被设置
        if host and not getattr(self, "host", ""):
            self.host = host

    SpiderCls.init = patched_init


# ==================================================================
# ④ Spider 主体
# ==================================================================
class Spider(BaseSpider):
    CONFIG = SiteConfig

    def getName(self):
        return "91JAV"

    def init(self, extend=""):
        self.proxies = {}
        self.host = getattr(self, "host", "") or ""
        self._img_cache = {}
        self.aes_key = b"f5d965df75336270"
        self.aes_iv = b"97b60394abc2fbe1"

        # 目录相关初始化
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
        if isinstance(extend, dict):
            self.host = extend.get("host", self.host) or self.host
            if isinstance(extend.get("proxies"), dict):
                self.proxies = extend["proxies"]
        elif isinstance(extend, str) and extend.strip():
            s = extend.strip()
            if s.startswith("{"):
                try:
                    cfg = json.loads(s)
                    self.host = cfg.get("host", self.host) or self.host
                    if isinstance(cfg.get("proxies"), dict):
                        self.proxies = cfg["proxies"]
                except Exception:
                    pass
            elif "://" in s:
                self.host = s.rstrip("/")

        self.headers = dict(self.CONFIG.HEADERS)
        if self.host:
            self.headers["Referer"] = self.host + "/"

        self.session = requests.Session()
        self.session.headers.update(self.headers)

        if not self.host:
            # 极端兜底
            self.host = self.CONFIG.FALLBACK_HOST.rstrip("/")
        print(f"91JAV 使用站点: {self.host}")

    # ---------------- 通用请求 ----------------
    def _fix(self, url):
        if not url:
            return ""
        url = url.strip().replace("`", "").replace("\\/", "/")
        if url.startswith("//"):
            return "https:" + url
        if url.startswith("http"):
            return url
        return urljoin(self.host + "/", url)

    def _get(self, url):
        url = self._fix(url)
        for attempt in range(2):
            try:
                r = self.session.get(url, headers=self.headers, timeout=12,
                                     verify=False, proxies=self.proxies or None)
                r.encoding = r.apparent_encoding or "utf-8"
                if r.status_code == 200 and r.text:
                    return r.text
            except Exception:
                pass
            if attempt == 0:
                # 简单重试：重新探测 host 一次（可选）
                pass
        return ""

    # ---------------- 图片 ----------------
    def _pic(self, url):
        u = self._fix(url)
        if not u.startswith("http"):
            return u
        b64 = base64.b64encode(u.encode()).decode()
        try:
            proxy = self.getProxyUrl() + "&url=" + b64 + "&type=img"
        except Exception:
            proxy = ""
        if proxy and proxy.startswith("http"):
            return proxy
        return "localProxy?type=img&url=" + b64

    # ---------------- 列表解析 ----------------
    def _list(self, html):
        out, seen = [], set()
        for b in re.split(r'bind_video_img', html or "")[1:]:
            try:
                m = re.search(r'<a\s+href="([^"]*videos/[^"]+)"', b)
                if not m:
                    continue
                href = self._fix(m.group(1))
                if href in seen:
                    continue
                seen.add(href)
                im = re.search(r'<img[^>]*?(?:z-image-loader-url|data-src|src)="([^"]*)"', b)
                pic = self._pic(im.group(1)) if im else ""
                nm = re.search(r'<h3[^>]*class="[^"]*title[^"]*"[^>]*>\s*<a[^>]*>([^<]+)</a>', b)
                name = nm.group(1).strip() if nm else ""
                if not name:
                    am = re.search(r'<img[^>]*alt="([^"]*)"', b)
                    name = am.group(1) if am else href.rsplit("/", 1)[-1]
                rm = re.search(r'<span class="label">([^<]+)</span>', b)
                remarks = rm.group(1) if rm else ""
                out.append({"vod_id": href, "vod_name": name, "vod_pic": pic,
                            "vod_remarks": remarks})
            except Exception:
                continue
        return out

    def _theme_list(self, html):
        out, seen = [], set()
        for m in re.finditer(
                r'<a href="/theme/detail/(\d+)/([a-z]*)"[^>]*>.*?'
                r'<img[^>]*src="([^"]*)"[^>]*alt="([^"]*)"(.*?)</a>',
                html or "", re.S):
            tid = m.group(1)
            if tid in seen:
                continue
            seen.add(tid)
            cm = re.search(r'<span class="label">(\d+)\s*部影片</span>', m.group(5))
            out.append({"vod_id": "theme$" + tid, "vod_name": m.group(4).strip(),
                        "vod_pic": self._fix(m.group(3)),
                        "vod_remarks": (cm.group(1) + " 部影片") if cm else "",
                        "vod_tag": "folder"})
        return out

    def _actress_list(self, html):
        out, seen = [], set()
        for m in re.finditer(
                r'<a href="/actress/detail/(\d+)/([a-z]+)"[^>]*>\s*<div class="media">(.*?)</a>',
                html or "", re.S):
            aid = m.group(1)
            if aid in seen:
                continue
            seen.add(aid)
            if aid not in self._filters_actress:
                self._filters_actress.append(aid)
            nm = re.search(r'alt="([^"]*)"', m.group(3))
            pm = re.search(r'z-image-loader-url="([^"]*)"', m.group(3))
            out.append({"vod_id": "actress$" + aid,
                        "vod_name": nm.group(1) if nm else "女优" + aid,
                        "vod_pic": self._pic(pm.group(1)) if pm else "",
                        "vod_remarks": "", "vod_tag": "folder"})
        return out

    # ---------------- 自动目录抓取（二三级平铺） ----------------
    def _parse_nav(self, html):
        """
        从首页导航提取分类。支持：
        - 一级直链
        - 二级下拉（ul.navbar-nav li.dropdown > ul.dropdown-menu > li > a）
        平铺命名：父级·子级
        """
        classes, seen = [], set()
        if not html:
            return classes

        def _add(href, name, parent=""):
            href = (href or "").strip()
            name = " ".join(str(name or "").split())
            if not href or not name or href == "#":
                return
            low = href.lower()
            if low.startswith(("javascript:", "mailto:", "tel:", "data:")):
                return
            # 只保留站内路径
            if low.startswith("http"):
                p = urlparse(href)
                host_netloc = urlparse(self.host).netloc.lower()
                if p.netloc.lower() != host_netloc:
                    return
                href = p.path or "/"
            if not href.startswith("/"):
                return
            href = href.rstrip("/") or "/"
            if href in seen:
                return
            seen.add(href)
            show = f"{parent}·{name}" if parent else name
            classes.append({"type_name": show, "type_id": href})

        if BeautifulSoup is not None:
            soup = BeautifulSoup(html, "html.parser")
            # 尝试常见导航容器
            for nav in soup.select("ul.navbar-nav, ul.nav, nav ul, .nav-menu, .menu"):
                for li in nav.find_all("li", recursive=False):
                    a = li.find("a")
                    if not a:
                        continue
                    name = (a.get_text(strip=True) or a.get("title", "")).strip()
                    href = a.get("href", "")
                    # 检查是否有下拉子菜单
                    sub = li.find("ul")
                    if sub:
                        # 父级如果有链接也保留
                        if href and href != "#":
                            _add(href, name)
                        for sub_li in sub.find_all("li"):
                            sub_a = sub_li.find("a")
                            if sub_a:
                                sub_name = (sub_a.get_text(strip=True)
                                            or sub_a.get("title", "")).strip()
                                _add(sub_a.get("href", ""), sub_name, parent=name)
                    else:
                        _add(href, name)
                if classes:
                    break

        # 如果导航提取不到，补充固定的 theme/actress 入口
        if not any(c["type_id"] == "/theme" for c in classes):
            classes.append({"type_name": "主题", "type_id": "/theme"})
        if not any(c["type_id"] == "/actress/hot" for c in classes):
            classes.append({"type_name": "女优", "type_id": "/actress/hot"})
        return classes

    # ---------------- 首页 / 分类 ----------------
    def homeContent(self, filter=False):
        html = self._get(self.host + "/")
        classes = self._parse_nav(html) if html else []
        if not classes:
            classes = [{"type_name": "首页", "type_id": "/"}]
        self.categories = classes
        videos = self._list(html) if html else []
        return {"class": classes, "list": videos, "filters": self.filters}

    def categoryContent(self, tid, pg, filter, extend):
        pg = int(pg) if str(pg).isdigit() else 1
        tid = str(tid)
        ex = extend if isinstance(extend, dict) else {}
        sort = ex.get("sort", "") or ""

        if tid.startswith("theme$"):
            t = tid.split("$")[1]
            url = f"{self.host}/theme/detail/{t}/{sort or 'update'}/"
        elif tid.startswith("actress$"):
            aid = tid.split("$")[1]
            url = f"{self.host}/actress/detail/{aid}/{sort or 'latest'}/"
        elif tid == "/theme":
            url = f"{self.host}/theme/{sort or 'sort'}"
        elif tid == "/actress/hot":
            url = f"{self.host}/actress/{sort or 'hot'}/"
        else:
            base = tid if tid.startswith("/") else "/" + tid
            if sort in ("hot", "update", "watch", "favorite"):
                base = re.sub(r"/(?:hot|update|watch|favorite)$", "/" + sort, base)
            url = self.host + base + (("/" + str(pg)) if pg > 1 else "/")

        html = self._get(url)
        items = self._list(html) if html else []
        if tid == "/theme":
            items = self._theme_list(html) if html else []
        elif tid == "/actress/hot":
            items = self._actress_list(html) if html else []
        return {"page": pg, "pagecount": self._pagecount(html, pg) if html else 1,
                "limit": len(items) or 24, "total": 0, "list": items}

    def _pagecount(self, html, pg):
        nums = []
        for m in re.finditer(r'page-link[^>]*href="([^"]*)"', html or ""):
            mm = re.search(r"/(\d+)(?:[;?]|$)", m.group(1))
            if mm:
                nums.append(int(mm.group(1)))
        return max(nums + [pg + 1 if "下一页" in (html or "") else pg])

    # ---------------- 详情 + 关联推荐 ----------------
    def detailContent(self, ids):
        vid = ids[0] if isinstance(ids, list) else ids
        url = self._fix(str(vid))
        html = self._get(url)
        title, pic, desc, tags, dur = "", "", "", "", ""
        if html:
            # 标题
            v = re.search(r'<video[^>]*id="player"[^>]*>', html) or \
                re.search(r'<video[^>]*class="[^"]*dplayer[^"]*"[^>]*>', html)
            if v:
                tag = v.group(0)
                tm = re.search(r'data-video_title="([^"]*)"', tag)
                if tm:
                    title = tm.group(1)
                pm = re.search(r'data-src="([^"]*)"', tag)
                if pm:
                    pic = pm.group(1)
                tg = re.search(r'data-video_tag_name="([^"]*)"', tag)
                if tg:
                    tags = tg.group(1)
            if not title:
                hm = re.search(r'<h1[^>]*>(.*?)</h1>', html, re.S) or \
                     re.search(r'<h2[^>]*>(.*?)</h2>', html, re.S)
                if hm:
                    title = re.sub(r"<[^>]+>", "", hm.group(1)).strip()
            if not title:
                title = str(vid)
            if not pic:
                pm = re.search(r'<img[^>]*?z-image-loader-url="([^"]*)"', html)
                if pm:
                    pic = pm.group(1)

            # 关联推荐：查找页面中可能的相关视频区域
            related = self._parse_related(html)
            play_urls = [f"正片${vid}"]
            for rel in related:
                play_urls.append(f"{rel['name']}${rel['id']}")

            return {"list": [{
                "vod_id": str(vid),
                "vod_name": title,
                "vod_pic": self._pic(pic),
                "vod_content": desc,
                "vod_remarks": " ".join(x for x in [dur, tags] if x),
                "vod_play_from": "91JAV",
                "vod_play_url": "#".join(play_urls),
            }]}

        return {"list": [{"vod_id": str(vid), "vod_name": str(vid),
                          "vod_play_from": "91JAV",
                          "vod_play_url": f"正片${vid}"}]}

    def _parse_related(self, html):
        """从详情页提取关联推荐视频。"""
        related = []
        seen = set()
        if not html or BeautifulSoup is None:
            return related
        soup = BeautifulSoup(html, "html.parser")
        # 常见推荐容器类名
        selectors = [
            ".related-videos a", ".recommend a", ".you-may-like a",
            ".video-list a", ".more-videos a", "[class*=related] a",
            "[class*=recommend] a",
        ]
        for sel in selectors:
            for a in soup.select(sel):
                href = a.get("href", "")
                if "/videos/" not in href:
                    continue
                name = (a.get_text(strip=True) or a.get("title", "")).strip()
                if not name:
                    continue
                full = self._fix(href)
                if full in seen:
                    continue
                seen.add(full)
                related.append({"name": name, "id": full})
            if related:
                break
        return related[:10]

    # ---------------- 搜索 ----------------
    def searchContent(self, key, quick, pg="1"):
        try:
            html = self._get(self.host + "/cn/search/" + quote(str(key)))
            return {"list": self._list(html), "page": int(pg)}
        except Exception:
            return {"list": [], "page": int(pg)}

    # ---------------- 播放 ----------------
    def playerContent(self, flag, id, vipFlags):
        hd = dict(self.headers)
        u = str(id or "").strip()
        if not u:
            return {"parse": 0, "url": "", "header": hd}
        if u.startswith("http"):
            if u.endswith(".m3u8") or ".m3u8?" in u or u.endswith(".mp4"):
                return {"parse": 0, "url": u, "header": hd}
            body = self._get(u)
            url = self._m3u8(body)
            if url:
                return {"parse": 0, "url": url, "header": hd}
            return {"parse": 1, "url": u, "header": hd}
        full = self._fix(u)
        if full.endswith(".m3u8") or ".m3u8?" in full or full.endswith(".mp4"):
            return {"parse": 0, "url": full, "header": hd}
        body = self._get(u)
        url = self._m3u8(body)
        if url:
            if not url.startswith("http"):
                url = self._fix(url)
            return {"parse": 0, "url": url, "header": hd}
        return {"parse": 1, "url": full, "header": hd}

    def _m3u8(self, body):
        m = re.search(r'var\s+hlsUrl\s*=\s*["\']([^"\']+)', body or "")
        if m:
            return m.group(1).replace("&amp;", "&")
        ms = re.findall(r'https?://[^"\'\s<>]+\.(?:m3u8|mp4)[^"\'\s<>]*',
                        body or "", re.I)
        return ms[0].replace("&amp;", "&") if ms else ""


# ==================================================================
# ⑤ 挂载
# ==================================================================
auto_install(Spider, SiteConfig)
