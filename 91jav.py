#!/usr/bin/python
# coding=utf-8
# 91JAV TVBox Python Spider v2.0
# 整合：
#   1) 发布页探测跳转（移植自 hsck，多发布页并发解析 + 三级直达 + TTL 缓存）
#   2) 播放页关联推荐（移植自 hsck _install_playlist_extension）
#   3) 修复 theme 列表海报显示为"文件夹"无图的问题
#
# 三级直达主页域名:
#   https://d1k2g3uxo1hd2n.cloudfront.net/
#   https://d2yoi0b6klz1jh.cloudfront.net/
#   https://cabin.zbywlcc.com/
# 二级导航发布页域名:
#   https://91jav35.cc/  https://91jav36.cc/  https://91jav37.cc/

import base64
import json
import random
import re
import time
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import quote, urljoin, urlparse, unquote
from base.spider import Spider

try:
    from Crypto.Cipher import AES
    from Crypto.Util.Padding import unpad
    _HAS_CRYPTO = True
except Exception:
    _HAS_CRYPTO = False


# ============================================================
# 站点配置（供 PublishResolver 使用）
# ============================================================
class JavConfig:
    SITE_NAME = "91jav"

    # 三级直达：已知镜像，并行探测，最先命中就用
    SEED_HOSTS = [
        "https://d1k2g3uxo1hd2n.cloudfront.net",
        "https://d2yoi0b6klz1jh.cloudfront.net",
        "https://cabin.zbywlcc.com",
    ]

    # 二级发布页：并发解析，谁先出候选谁先用
    PUBLISH_URLS = [
        "https://91jav31.cc/",
        "https://91jav32.cc/",
        "https://91jav33.cc/",
        "https://91jav34.cc/",
        "https://91jav35.cc/",
        "https://91jav36.cc/",
        "https://91jav37.cc/",
    ]
    SECONDARY_PUBLISH_URLS = []

    FALLBACK_HOST = "https://cabin.zbywlcc.com"

    HOST_CACHE_KEY = "91jav_host_v1"
    PUB_CACHE_KEY  = "91jav_pub_v1"
    HOST_CACHE_TTL = 6 * 3600
    PUB_CACHE_TTL  = 7 * 24 * 3600
    PUBLISH_WORKERS = 6

    PUBLISH_TIMEOUT   = 8
    PROBE_TIMEOUT     = 12
    FAST_TIMEOUT      = 8
    PROBE_MIN_HTML    = 500
    PROBE_MIN_ARTICLE = 1
    PROBE_PATHS       = ("/", "/new")
    MAX_JUMP          = 3

    # 站点内容标记（判定内容站）
    SITE_MARKERS = ("bind_video_img", "/videos/")

    VALID_TLDS = {
        'com', 'net', 'org', 'cc', 'xyz', 'lol', 'vip', 'app', 'top', 'cn',
        'co', 'io', 'me', 'tv', 'club', 'site', 'online', 'info', 'biz',
        'pro', 'link', 'live', 'shop', 'fun', 'work', 'icu', 'life',
        'world', 'store', 'tech', 'space', 'website', 'host', 'pw', 'tk',
        'ml', 'ga', 'cf', 'gq', 'su', 'ws', 'ly', 'to', 'st', 'in', 'tw',
        'hk', 'jp', 'kr', 'ru', 'us', 'uk', 'de', 'fr', 'nl', 'eu', 'au',
        'ca', 'sg', 'my', 'sbs', 'bet', 'cam', 'one', 'plus', 'now',
        'today', 'pub', 'dev', 'cool',
    }

    # 注意：不要黑掉 cloudfront / cloudflare / amazonaws 等 CDN，否则发布页
    # 中作为候选的 CloudFront 镜像会被误杀
    DOMAIN_BLACKLIST = (
        'google', 'gstatic', 'bing.com', 'baidu.com', 'so.com', 'sogou.com',
        'yandex', 'facebook', 'fbcdn', 'instagram', 'twitter', 'twimg',
        'youtube', 'ytimg', 't.me', 'telegram', 'whatsapp', 'discord',
        'reddit', 'tiktok', 'pinterest', 'apple.com', 'icloud', 'microsoft',
        'windows', 'github', 'gitlab', 'gitee', 'bitbucket', 'w3.org',
        'wikipedia', 'mozilla.org', 'stackoverflow', 'jsdelivr', 'unpkg',
        'bootstrapcdn', 'jquery', 'fontawesome', 'gmail', 'outlook', 'hotmail',
        'yahoo', 'protonmail', 'qq.com', '163.com', '126.com', 'sina.com',
        'weibo.com', 'statcounter', 'google-analytics', 'umeng', 'cnzz',
        'beian.miit.gov.cn', 'wordpress.org', 'wix.com', 'weebly', 'shopify',
        '51.la', 'cnzz.com', '51yes', 'navone.cloud',
    )
    EXTRA_BLACKLIST = ()

    HEADERS = {
        "User-Agent": ("Mozilla/5.0 (Linux; Android 10; SM-G981B) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/120.0.0.0 Mobile Safari/537.36"),
        "Accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,"
                   "*/*;q=0.8"),
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Connection": "keep-alive",
    }
    VERIFY_SSL = False

    @classmethod
    def match_keyword(cls, text):
        if not text:
            return False
        low = text.lower()
        for kw in cls.SITE_MARKERS:
            if kw.lower() in low:
                return True
        return False


# ============================================================
# 发布页解析器（移植自 hsck）
# ============================================================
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

    def __init__(self, cfg, fetcher, cache_get=None, cache_set=None):
        self.cfg = cfg
        self.fetch = fetcher
        self.cache_get = cache_get
        self.cache_set = cache_set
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
        marker_hit = any((m.lower() in low) for m in self.cfg.SITE_MARKERS)
        article_cnt = low.count("<article")
        return marker_hit or (article_cnt >= self.cfg.PROBE_MIN_ARTICLE) \
            or self.cfg.match_keyword(html)

    def _looks_like_publish(self, html):
        if not html:
            return False
        markers = (
            '发布页', '最新地址', '永久地址', '新地址', '访问地址',
            '收藏本站', '请收藏', '防走失', '导航页', '线路正常',
        )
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
        # 1) HOST 缓存
        cached_host = self._read_cache(self.cfg.HOST_CACHE_KEY, "host")
        if cached_host and not self._is_publish_origin(cached_host):
            if self._cache_fresh(self.cfg.HOST_CACHE_KEY, self.cfg.HOST_CACHE_TTL):
                hit = self._probe_one(cached_host, self.cfg.FAST_TIMEOUT)
                if hit:
                    if hit != cached_host:
                        self._write_cache(self.cfg.HOST_CACHE_KEY, {"host": hit})
                    return hit

        # 2) PUB 缓存
        pub_cached = self._read_cache(self.cfg.PUB_CACHE_KEY, "pub")
        if pub_cached and self._cache_fresh(self.cfg.PUB_CACHE_KEY, self.cfg.PUB_CACHE_TTL):
            r = self._fetch(pub_cached.rstrip("/") + "/",
                            self.cfg.FAST_TIMEOUT, allow_redirects=True)
            if r is not None and r.status_code == 200:
                final_url = (getattr(r, "url", None) or pub_cached).rstrip("/")
                if not self._is_publish_origin(final_url) and self._site_ok(r.text):
                    self._write_cache(self.cfg.HOST_CACHE_KEY, {"host": final_url})
                    return final_url
                hit = self._probe_hosts(
                    self._extract_candidates(r.text or "", final_url))
                if hit:
                    self._write_cache(self.cfg.HOST_CACHE_KEY, {"host": hit})
                    return hit

        # 3) SEED_HOSTS：三级直达
        if self.cfg.SEED_HOSTS:
            hit = self._probe_hosts(list(self.cfg.SEED_HOSTS))
            if hit:
                self._write_cache(self.cfg.HOST_CACHE_KEY, {"host": hit})
                return hit

        # 4) PUBLISH_URLS：二级发布页并发解析
        if self.cfg.PUBLISH_URLS:
            cands, finals = self._resolve_publish_urls(self.cfg.PUBLISH_URLS)
            if finals:
                first_final = next(iter(finals.values()))
                self._write_cache(self.cfg.PUB_CACHE_KEY, {"pub": first_final})
            hit = self._probe_hosts(cands)
            if hit:
                self._write_cache(self.cfg.HOST_CACHE_KEY, {"host": hit})
                return hit

        # 5) 跳转页
        if self.cfg.SECONDARY_PUBLISH_URLS:
            cands, finals = self._resolve_publish_urls(self.cfg.SECONDARY_PUBLISH_URLS)
            if finals:
                first_final = next(iter(finals.values()))
                self._write_cache(self.cfg.PUB_CACHE_KEY, {"pub": first_final})
            hit = self._probe_hosts(cands)
            if hit:
                self._write_cache(self.cfg.HOST_CACHE_KEY, {"host": hit})
                return hit

        # 6) 回退
        if cached_host and not self._is_publish_origin(cached_host):
            return cached_host
        if self.cfg.FALLBACK_HOST:
            return self.cfg.FALLBACK_HOST.rstrip("/")
        return ""


# ============================================================
# Spider 本体
# ============================================================
class Spider(Spider):
    def getName(self):
        return "91JAV"

    def init(self, extend=""):
        self.name = "91JAV"
        self.host = ""
        self.backup_hosts = []
        self.shield = []
        self.readmes = [
            "https://gitlab.com/91jav3/DZ/-/raw/main/README.md",
            "https://gitlab.com/91JAV2/dz/-/raw/main/README.md",
        ]
        self._probed = set()
        self._discover_busy = False
        self._discover_last = 0
        self._img_cache = {}
        self.aes_key = b"f5d965df75336270"
        self.aes_iv = b"97b60394abc2fbe1"

        self.headers = {
            "User-Agent": ("Mozilla/5.0 (Linux; Android 10; SM-G981B) "
                           "AppleWebKit/537.36 (KHTML, like Gecko) "
                           "Chrome/120.0.0.0 Mobile Safari/537.36"),
            "Accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,"
                       "*/*;q=0.8"),
            "Accept-Language": "zh-CN,zh;q=0.9",
        }
        self.session = requests.Session()
        self.session.headers.update(self.headers)

        # 处理 extend（手动指定 host 优先）
        manual_host = ""
        if isinstance(extend, str) and extend.strip():
            s = extend.strip()
            if s.startswith("{"):
                try:
                    cfg = json.loads(s)
                    manual_host = str(cfg.get("host") or "").strip()
                    self.backup_hosts = list(cfg.get("backup_hosts") or [])
                    self.shield = list(cfg.get("shield") or [])
                except Exception:
                    pass
            elif "://" in s:
                manual_host = s.strip()

        if manual_host:
            self.host = manual_host.rstrip("/")
            self._set_host(self.host)
        else:
            # 发布页探测跳转
            resolved = ""
            try:
                resolved = self._publish_resolve()
            except Exception:
                resolved = ""
            if resolved:
                self.host = resolved.rstrip("/")
                self._set_host(self.host)
            else:
                self.host = JavConfig.FALLBACK_HOST
                self._set_host(self.host)

        # 补充三级直达作为 backup（去重）
        for h in JavConfig.SEED_HOSTS:
            h = h.rstrip("/")
            if h != self.host and h not in self.backup_hosts:
                self.backup_hosts.append(h)

        self.headers["Referer"] = self.host + "/"
        self.session.headers.update(self.headers)

        self.themes = []
        self.theme_sorts = [
            {"n": "近期最佳", "v": "hot"},
            {"n": "今日更新", "v": "update"},
            {"n": "最多观看", "v": "watch"},
            {"n": "最高收藏", "v": "favorite"},
        ]
        self.categories = [
            {"type_id": "/new", "type_name": "最新更新"},
            {"type_id": "/popular", "type_name": "热门影片"},
            {"type_id": "/theme/detail/3/update", "type_name": "中文字幕"},
            {"type_id": "/theme/detail/11/hot", "type_name": "无码高清"},
            {"type_id": "/theme", "type_name": "专题合集"},
            {"type_id": "/actress/hot", "type_name": "热门女优"},
        ]
        self.filters = {
            "/theme/detail/3/update": [{"key": "sort", "name": "排序", "value": self.theme_sorts}],
            "/theme/detail/11/hot": [{"key": "sort", "name": "排序", "value": self.theme_sorts}],
            "/theme": [{"key": "sort", "name": "排序", "value": [
                {"n": "预设排序", "v": "sort"},
                {"n": "热度优先", "v": "check_num"},
                {"n": "最多影片", "v": "count"},
            ]}],
            "/actress/hot": [{"key": "sort", "name": "排序", "value": [
                {"n": "热度优先", "v": "hot"},
                {"n": "最多影片", "v": "count"},
            ]}],
        }
        self.tids = {
            "/new": "/new",
            "/theme": "/theme",
            "/actress/hot": "/actress/hot",
            "/popular": "/popular",
        }
        self._filters_actress = []
        for tid, name in self.themes:
            self.tids["/theme/detail/%s/update" % tid] = "/theme/detail/%s/update" % tid
            self.tids["/theme/detail/%s/hot" % tid] = "/theme/detail/%s/hot" % tid

    # ---------------- 发布页探测跳转 ----------------
    def _publish_resolve(self):
        def _fetch(url, timeout=None, allow_redirects=True):
            try:
                return self.session.get(
                    url,
                    timeout=timeout or JavConfig.PROBE_TIMEOUT,
                    verify=JavConfig.VERIFY_SSL,
                    allow_redirects=allow_redirects,
                )
            except Exception:
                return None

        getter = getattr(self, "getCache", None)
        setter = getattr(self, "setCache", None)
        if not callable(getter):
            getter = None
        if not callable(setter):
            setter = None
        resolver = PublishResolver(JavConfig, _fetch,
                                   cache_get=getter, cache_set=setter)
        return resolver.resolve()

    # ---------------- host 管理 ----------------
    def _set_host(self, h):
        self.host = h.rstrip("/")
        self.headers["Referer"] = self.host + "/"
        self.session.headers.update(self.headers)

    def _hosts(self):
        return list(dict.fromkeys([self.host] + self.backup_hosts + self.shield))

    def _is_content(self, html):
        return bool(html) and ("bind_video_img" in html or "/videos/" in html)

    def _probe_host(self, h):
        for path in ("/new", "/"):
            try:
                r = self.session.get(h + path, headers=self.headers, timeout=6,
                                     verify=False, allow_redirects=True,
                                     proxies=self.session.proxies or None)
                if r.status_code == 200 and self._is_content(r.text):
                    return True
            except Exception:
                continue
        return False

    def _use_host(self, h):
        if h not in self.backup_hosts:
            self.backup_hosts.append(h)
        self._set_host(h)

    def _add_host(self, h):
        h = (h or "").rstrip("/")
        if not h.startswith("http") or h in self._hosts() or h in self._probed:
            return False
        self._probed.add(h)
        if self._probe_host(h):
            self._use_host(h)
            return True
        return False

    def _ping_host(self, h):
        try:
            r = requests.get(h + "/assets/images/ping.png", headers=self.headers,
                             timeout=5, verify=False,
                             proxies=self.session.proxies or None)
            return h if r.status_code == 200 else None
        except Exception:
            return None

    def _discover_from_publish(self, html):
        m = re.search(r'\(words\s*=\s*"([^"]+)"', html or "")
        words = [w.strip() for w in m.group(1).split(",") if w.strip()] if m else []
        sufs = list(dict.fromkeys(
            re.findall(r'words\.random\(\)\s*\+\s*["\']\.([^"\']+)["\']', html or "")))
        if not sufs:
            sufs = [x for x in ("ctuaoxd.com", "8jq3enzbwh.com")
                    if x in (html or "")]
        cands = []
        for w in words:
            for suf in sufs:
                h = "https://%s.%s" % (w, suf)
                if h in self._hosts() or h in self._probed:
                    continue
                self._probed.add(h)
                cands.append(h)
        if not cands:
            return False
        random.shuffle(cands)
        ex = ThreadPoolExecutor(max_workers=16)
        futs = [ex.submit(self._ping_host, h) for h in cands]
        try:
            for fut in as_completed(futs):
                try:
                    h = fut.result()
                except Exception:
                    continue
                if h and self._probe_host(h):
                    for f in futs:
                        f.cancel()
                    self._use_host(h)
                    return True
            return False
        finally:
            ex.shutdown(wait=False)

    def _discover(self):
        """兜底发现：先走发布页解析器，再走 readme / 二级发布页"""
        now = time.time()
        if self._discover_busy or now - self._discover_last < 300:
            return False
        self._discover_last = now
        self._discover_busy = True
        self._probed = set()
        try:
            # 优先走新版发布页解析器（并发）
            try:
                if self._publish_resolve():
                    return True
            except Exception:
                pass
            # 原逻辑：从 readme 提取
            for ru in list(self.readmes):
                try:
                    r = self.session.get(ru, headers=self.headers, timeout=8,
                                         verify=False,
                                         proxies=self.session.proxies or None)
                    if r.status_code != 200 or not r.text:
                        continue
                    for u in re.findall(r'https?://[^\s<>"\'\)\]]+', r.text):
                        mm = re.match(r'(https?://[^/]+)', u.rstrip("/.,;)"))
                        if not mm:
                            continue
                        root = mm.group(0)
                        if any(x in root for x in (
                                "gitlab", "t.me", "t.co", "telegram",
                                "x.com", "twitter", "huoma", "olrgbf",
                                "mailto", "pm.me")):
                            continue
                        if self._add_host(root):
                            return True
                        try:
                            pr = self.session.get(root, headers=self.headers,
                                                  timeout=8, verify=False,
                                                  proxies=self.session.proxies or None)
                            if (pr.status_code == 200 and
                                    "words.random" in (pr.text or "") and
                                    self._discover_from_publish(pr.text)):
                                return True
                        except Exception:
                            pass
                except Exception:
                    continue
            for pub in ("https://91jav36.cc", "https://91jav38.com"):
                try:
                    pr = self.session.get(pub, headers=self.headers, timeout=8,
                                          verify=False,
                                          proxies=self.session.proxies or None)
                    if (pr.status_code == 200 and
                            "words.random" in (pr.text or "") and
                            self._discover_from_publish(pr.text)):
                        return True
                except Exception:
                    continue
            return False
        finally:
            self._discover_busy = False

    # ---------------- 网络工具 ----------------
    def _get(self, url):
        url = self._fix(url)
        for attempt in range(2):
            for h in self._hosts():
                try:
                    target = re.sub(r"https?://[^/]+", h, url) if url.startswith("http") else h + url
                    r = self.session.get(target, headers=self.headers, timeout=10,
                                         verify=False,
                                         proxies=self.session.proxies or None)
                    r.encoding = r.apparent_encoding or "utf-8"
                    if r.status_code == 200 and r.text:
                        if h != self.host:
                            self._set_host(h)
                        return r.text
                except Exception:
                    continue
            if attempt == 0:
                self._discover()
        return ""

    def _fix(self, url):
        return urljoin(self.host + "/",
                       (url or "").strip().replace("`", "").replace("\\/", "/"))

    def _aes_dec(self, data):
        if not data or not _HAS_CRYPTO:
            return b""
        try:
            return unpad(AES.new(self.aes_key, AES.MODE_CBC, self.aes_iv)
                         .decrypt(data), AES.block_size)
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
                timeout=20, verify=False,
                proxies=self.session.proxies or None,
            )
            data = r.content or b""
            if not data:
                return [404, "text/plain", "", ""]
            dec = self._aes_dec(data)
            if dec and (dec[:3] == b"\xff\xd8\xff" or dec[:4] == b"\x89PNG"
                        or dec[:3] == b"GIF"):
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

    # ---------------- 解析器 ----------------
    def _pagecount(self, html, pg):
        nums = []
        for m in re.finditer(
                r'<a[^>]*class="[^"]*page-link[^"]*"[^>]*href="([^"]*)"', html):
            mm = re.search(r"/(\d+)(?:[;?]|$)", m.group(1))
            if mm:
                nums.append(int(mm.group(1)))
        for m in re.finditer(
                r'<a[^>]*class="[^"]*page-link[^"]*"[^>]*>\s*(\d+)\s*</a>', html):
            nums.append(int(m.group(1)))
        nxt = re.search(r'<a[^>]*rel="next"[^>]*>', html) or ("下一页" in html)
        return max(nums + [pg + 1 if nxt else pg])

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
                im = re.search(
                    r'<img[^>]*?(?:z-image-loader-url|data-original|data-src|src)="([^"]*)"', b)
                pic = self._pic(im.group(1)) if im else ""
                nm = (re.search(
                    r'<h3[^>]*class="[^"]*title[^"]*"[^>]*>\s*<a[^>]*>([^<]+)</a>', b)
                      or re.search(
                    r'<div[^>]*class="title"[^>]*>\s*<a[^>]*>([^<]+)</a>', b))
                name = re.sub(r"\s+", " ", nm.group(1)).strip() if nm else ""
                if not name:
                    am = re.search(r'<img[^>]*alt="([^"]*)"', b)
                    name = am.group(1) if am else ""
                if not name:
                    name = href.rsplit("/", 1)[-1]
                rm = re.search(r'<span class="label">([^<]+)</span>', b)
                remarks = rm.group(1) if rm else ""
                if "广告" in remarks:
                    remarks = ""
                out.append({"vod_id": href, "vod_name": name,
                            "vod_pic": pic, "vod_remarks": remarks})
            except Exception:
                continue
        return out

    def _theme_list(self, html):
        """专题合集列表：修复图片正则 + 走 _pic 代理 + 手工目录"""
        out = []
        seen = set()

        pat = re.compile(
            r'<a\s+href="/theme/detail/(\d+)"[^>]*>'
            r'\s*(?:<div class="overlay"></div>\s*)?'
            r'<img[^>]*?(?:z-image-loader-url|data-original|data-src|src)="([^"]*)"[^>]*?'
            r'alt="([^"]*)"(.*?)</a>',
            re.S,
        )
        for m in pat.finditer(html or ""):
            try:
                tid = m.group(1)
                if tid in seen:
                    continue
                seen.add(tid)
                name = m.group(3).strip()
                pic = self._pic(m.group(2))
                seg = m.group(4)
                cm = re.search(r'<span class="label">(\d+)\s*部影片</span>', seg)
                remarks = (cm.group(1) + " 部影片") if cm else ""
                out.append({"vod_id": "theme$" + tid, "vod_name": name,
                            "vod_pic": pic, "vod_remarks": remarks,
                            "vod_tag": "folder"})
            except Exception:
                continue

        # ===== 追加手工目录（读 self.themes）=====
        for tid, name in getattr(self, "themes", [
            ("3", "中文字幕"),
            ("4", "制服诱惑"),
            ("5", "直接开啪"),
            ("6", "丝袜美腿"),
            ("7", "捆绑调教"),
            ("8", "多P群交"),
            ("9", "男友视角"),
            ("10", "羞辱强暴"),
            ("11", "无码高清"),
            ("12", "盗摄偷拍"),
            ("13", "女同百合"),
            ("14", "乱伦伦理"),
            ("15", "人妻诱惑"),
            ("16", "AV解说"),
            ("17", "网黄精选"),
            ("18", "性爱知识"),
            ("19", "英文字幕"),
            ("20", "NTR绿帽"),
            ("21", "出轨偷情"),
            ("22", "职场OL"),
            ("23", "女教师家教"),
            ("24", "巨乳乳交"),
            ("25", "痴女主动"),
            ("26", "中出怀孕"),
            ("27", "潮吹失禁"),
            ("28", "催眠洗脑"),
            ("29", "持久猛男"),
            ("30", "户外露出"),
            ("31", "电车痴汉"),
            ("32", "汗湿运动"),
            ("33", "骑乘位"),
            ("34", "熟女阿姨"),
            ("36", "中出内射"),
            ("37", "巨乳身材"),
            ("38", "颜射口爆"),
            ("39", "口交深喉"),
            ("40", "短发女郎"),
            ("41", "后入体位"),
            ("42", "热吻缠绵"),
            ("43", "美尻翘臀"),
            ("44", "舔阴侍奉"),
            ("45", "按摩回春"),
            ("46", "眼镜娘"),
            ("47", "风俗泡泡"),
            ("48", "温泉旅馆"),
            ("49", "肛交后庭"),
            ("50", "白虎光滑"),
            ("51", "贫乳微乳"),
            ("52", "痉挛高潮"),
            ("53", "泥醉酒后"),
            ("54", "搭讪企划"),
            ("55", "异国男优"),
            ("56", "护士女医"),
            ("57", "空姐乘务"),
            ("58", "女仆侍奉"),
            ("59", "潜入搜查"),
            ("60", "泳装湿身"),
            ("61", "时间停止"),
            ("62", "媚药发情"),
            ("63", "处女初夜"),
            ("64", "粉丝感谢祭"),
            ("65", "错过末班车"),
            ("66", "同房出差"),
            ("67", "邻居诱惑"),
            ("68", "义母继母"),
            ("69", "兔女郎"),
            ("70", "母乳授乳"),
            ("71", "未亡人"),
            ("72", "体操竞技"),
            ("73", "援交干爹"),
            ("74", "偶像企划"),
            ("75", "啦啦队"),
            ("76", "女上司"),
            ("77", "青梅竹马"),
            ("78", "家政妇"),
            ("79", "秘书加班"),
            ("80", "辣妹系"),
            ("81", "淫语挑逗"),
            ("82", "自慰支援"),
            ("83", "假阳具"),
            ("84", "密室监禁"),
            ("85", "女王主导"),
            ("86", "便利店"),
            ("87", "健身房"),
            ("88", "新娘婚前"),
            ("89", "不穿内裤"),
            ("90", "长腿美脚"),
            ("91", "姐妹双飞"),
            ("92", "女医诊疗"),
            ("93", "足交美脚"),
            ("94", "图书馆"),
            ("95", "睡奸偷袭")
        ]):
            tid = str(tid)
            if tid in seen:
                continue
            seen.add(tid)
            out.append({
                "vod_id": "theme$" + tid,
                "vod_name": name,
                "vod_pic": self._pic(f"{self.host}/static/default.png"),
                "vod_remarks": "",
                "vod_tag": "folder",
            })

        return out

    def _actress_list(self, html):
        out = []
        seen = set()
        for m in re.finditer(
                r'<a href="/actress/detail/(\d+)"[^>]*>\s*<div class="media">(.*?)</a>',
                html, re.S):
            try:
                aid = m.group(1)
                if aid in seen:
                    continue
                seen.add(aid)
                if aid not in self._filters_actress:
                    self._filters_actress.append(aid)
                seg = m.group(2)
                nm = (re.search(r'<div class="title">([^<]+)</div>', seg)
                      or re.search(r'alt="([^"]*)"', seg))
                name = nm.group(1).strip() if nm else "女优" + aid
                pm = (re.search(r'z-image-loader-url="([^"]*)"', seg)
                      or re.search(r'data-original="([^"]*)"', seg)
                      or re.search(r'data-src="([^"]*)"', seg)
                      or re.search(r'src="([^"]*)"', seg))
                pic = self._pic(pm.group(1)) if pm else ""
                cm = re.search(r'<span>(\d+)\s*部影片</span>', seg)
                remarks = (cm.group(1) + " 部影片") if cm else ""
                out.append({"vod_id": "actress$" + aid, "vod_name": name,
                            "vod_pic": pic, "vod_remarks": remarks,
                            "vod_tag": "folder"})
            except Exception:
                continue
        return out

    # ---------------- TVBox 接口 ----------------
    def homeContent(self, filter):
        fl = dict(self.filters)
        for t, n in self.themes:
            fl["theme$" + t] = [{"key": "sort", "name": "排序",
                                 "value": self.theme_sorts}]
        for t in self._filters_actress:
            fl["actress$" + t] = [{"key": "sort", "name": "排序", "value": [
                {"n": "近期最佳", "v": "hot"},
                {"n": "今日更新", "v": "latest"},
                {"n": "最多观看", "v": "watch"},
                {"n": "最高收藏", "v": "favorite"},
            ]}]
        return {
            "class": self.categories,
            "list": self._list(self._get(self.host)),
            "filters": fl,
        }

    def homeVideoContent(self):
        return {"list": self._list(self._get(self.host + "/new"))}

    def categoryContent(self, tid, pg, filter, extend):
        pg = int(pg) if str(pg).isdigit() else 1
        tid = str(tid)
        ex = self._ext(extend)
        sort = ex.get("sort", "") or ""

        if tid.startswith("theme$"):
            t = tid.split("$")[1]
            st = sort if sort in ("hot", "update", "watch", "favorite") else "update"
            ht = self._get(self.host + "/theme/detail/%s/%s/" % (t, st))
            items = self._list(ht)
            return {"page": pg, "pagecount": self._pagecount(ht, pg),
                    "limit": len(items) or 24, "total": 0, "list": items}

        if tid.startswith("actress$"):
            aid = tid.split("$")[1]
            st = sort if sort in ("hot", "latest", "watch", "favorite") else "latest"
            ht = self._get(self.host + "/actress/detail/%s/%s/" % (aid, st))
            items = self._list(ht)
            key = "actress$" + aid
            if key not in self.filters:
                self.filters[key] = [{"key": "sort", "name": "排序", "value": [
                    {"n": "近期最佳", "v": "hot"},
                    {"n": "今日更新", "v": "latest"},
                    {"n": "最多观看", "v": "watch"},
                    {"n": "最高收藏", "v": "favorite"},
                ]}]
            return {"page": pg, "pagecount": self._pagecount(ht, pg),
                    "limit": len(items) or 24, "total": 0, "list": items}

        if tid == "/theme":
            st = sort if sort in ("sort", "check_num", "count") else "sort"
            path = "/theme/%s" % st
            if pg > 1:
                path += "/%d" % pg
            ht = self._get(self.host + path)
            items = self._theme_list(ht)
            return {"page": pg, "pagecount": self._pagecount(ht, pg),
                    "limit": len(items) or 12, "total": 0, "list": items}

        if tid == "/actress/hot":
            st = sort if sort in ("hot", "count") else "hot"
            ht = self._get(self.host + "/actress/%s/" % st)
            items = self._actress_list(ht)
            return {"page": pg, "pagecount": self._pagecount(ht, pg) or 1,
                    "limit": len(items) or 24, "total": 0, "list": items}

        base = self.tids.get(tid, tid)
        if sort in ("hot", "update", "watch", "favorite"):
            base = re.sub(r"/(?:hot|update|watch|favorite)$", "/" + sort, base)
        url = self.host + base + (("/" + str(pg)) if pg > 1 else "/")
        ht = self._get(url)
        items = self._list(ht)
        return {"page": pg, "pagecount": self._pagecount(ht, pg),
                "limit": len(items) or 24, "total": 0, "list": items}

    def detailContent(self, ids):
        out = []
        for vid in ids if isinstance(ids, list) else [ids]:
            try:
                sv = str(vid)
                if sv.startswith("theme$") or sv.startswith("actress$"):
                    continue
                url = self._fix(sv)
                html = self._get(url)
                title = ""
                pic = ""
                desc = ""
                tags = ""
                dur = ""
                v = (re.search(r'<video[^>]*id="player"[^>]*>', html)
                     or re.search(r'<video[^>]*class="[^"]*dplayer[^"]*"[^>]*>', html))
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
                    hm = (re.search(r'<h1[^>]*>(.*?)</h1>', html, re.S)
                          or re.search(r'<h2[^>]*>(.*?)</h2>', html, re.S))
                    if hm:
                        title = re.sub(r"<[^>]+>", "", hm.group(1)).strip()
                if not title:
                    title = sv
                if not pic:
                    pm = re.search(r'<img[^>]*?z-image-loader-url="([^"]*)"', html)
                    if pm:
                        pic = pm.group(1)
                jd = re.search(
                    r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>',
                    html, re.S)
                if jd:
                    m2 = re.search(r'"description"\s*:\s*"([^"]+)"', jd.group(1))
                    if m2:
                        desc = m2.group(1)
                    m2 = re.search(
                        r'"duration"\s*:\s*"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?"',
                        jd.group(1))
                    if m2:
                        hh = int(m2.group(1) or 0)
                        mm = int(m2.group(2) or 0)
                        ss = int(m2.group(3) or 0)
                        dur = ("%02d:%02d:%02d" % (hh, mm, ss)) if hh \
                            else ("%02d:%02d" % (mm, ss))
                if not desc:
                    m2 = re.search(
                        r'<meta[^>]*name="description"[^>]*content="([^"]*)"', html)
                    if m2:
                        desc = m2.group(1)
                desc = (desc or "")[:500]
                remarks = " ".join(x for x in [dur, tags] if x)
                out.append({
                    "vod_id": sv,
                    "vod_name": title,
                    "vod_pic": self._pic(pic),
                    "vod_content": desc,
                    "vod_remarks": remarks,
                    "vod_play_from": "91JAV",
                    "vod_play_url": "正片$" + sv,
                })
            except Exception:
                continue
        return {"list": out}

    def searchContent(self, key, quick, pg="1"):
        try:
            html = self._get(self.host + "/cn/search/" + quote(str(key)))
            i = html.find('list_videos_common_videos_list')
            if i >= 0:
                j = html.find("</section>", i)
                if j > i:
                    html = html[i:j]
            return {"list": self._list(html), "page": int(pg)}
        except Exception:
            return {"list": [], "page": int(pg)}

    def _m3u8(self, body):
        m = re.search(r'var\s+hlsUrl\s*=\s*["\']([^"\']+)', body)
        if m:
            return m.group(1).replace("&amp;", "&")
        ms = re.findall(r'https?://[^"\'\s<>]+\.(?:m3u8|mp4)[^"\'\s<>]*',
                        body, re.I)
        if ms:
            return ms[0].replace("&amp;", "&")
        return ""

    def _probe(self, url):
        try:
            r = self.session.get(
                url,
                headers={**self.headers, "Range": "bytes=0-4096"},
                timeout=20, verify=False, stream=True,
                proxies=self.session.proxies or None,
            )
            data = next(r.iter_content(4096), b"")
            if r.ok and b"#EXTM3U" in data:
                return r.url
            if r.ok and ("video/" in r.headers.get("Content-Type", "").lower()
                         or data[4:12].find(b"ftyp") >= 0):
                return r.url
        except Exception:
            pass
        return ""

    def playerContent(self, flag, id, vipFlags):
        last = ""
        hd = dict(self.headers)
        for h in self._hosts():
            try:
                u = id if str(id).startswith("http") else h + str(id)
                if (str(u).endswith(".m3u8") or ".m3u8?" in str(u)
                        or str(u).endswith(".mp4")):
                    ok = self._probe(u)
                    if ok:
                        return {"parse": 0, "url": ok, "header": hd}
                    last = u
                    continue
                for attempt in range(2):
                    body = self._get(u)
                    url = self._m3u8(body)
                    if url:
                        url = url if url.startswith("http") else h + url
                        ok = self._probe(url)
                        if ok:
                            return {"parse": 0, "url": ok, "header": hd}
                        last = url
                    else:
                        break
            except Exception:
                continue
        return {"parse": 0 if last.startswith("http") else 1,
                "url": last, "header": hd}


# ============================================================
# 关联页推荐（移植自 hsck）
# ============================================================
def _install_playlist_extension(_C, **opts):
    """
    关联页推荐安装函数（可重复调用，自动防重复 patch）

    可选参数：
        max_items        : 关联项上限，0 = 不限制        默认 20
        only_first_src   : 只在第一条线路挂关联          默认 False
        nid_prefix       : 伪协议前缀                    默认 "nid:"
        cache_page_limit : 列表页缓存上限（最近 N 个）   默认 30
        cache_src_limit  : 播放源缓存上限                默认 50
        enable           : 总开关                        默认 True
    """
    if not opts.get("enable", True):
        return _C
    if getattr(_C, "_pl_patched", False):
        return _C
    _C._pl_patched = True

    MAX_ITEMS      = int(opts.get("max_items", 20))
    ONLY_FIRST_SRC = bool(opts.get("only_first_src", False))
    NID_PREFIX     = opts.get("nid_prefix", "nid:")
    PAGE_LIMIT     = max(1, int(opts.get("cache_page_limit", 30)))
    SRC_LIMIT      = max(1, int(opts.get("cache_src_limit", 50)))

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
            self.page_keys = []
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
        out = [x for x in (items or [])
               if isinstance(x, dict) and x.get("vod_id")]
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
        return list(self.page_cache.get(key, [])) \
            if key in self.page_cache else []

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
                       if src_idx < len(current_sources)
                       and current_sources[src_idx][1]
                       else current_sources[0][1])
            if len(eps) > 1:
                out = []
                for i, (en, u) in enumerate(eps):
                    out.append("%s$%s" % (
                        _clean("%s %s" % (name, en or "%02d" % (i + 1))), u))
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
        indices = [0] if ONLY_FIRST_SRC else list(range(len(sources)))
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
            _cache_page(self, ("search", str(key), str(pg)),
                        _as_result(r).get("list"))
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
            _cache_page(self, ("searchp", str(key), str(pg)),
                        _as_result(r).get("list"))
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
                hit = next((x for x in cached
                            if str(x.get("vod_id")) == vid), None)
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


# ============================================================
# 挂载关联推荐
# ============================================================
try:
    _install_playlist_extension(Spider)
except Exception:
    pass
