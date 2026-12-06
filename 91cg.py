# -*- coding: utf-8 -*-
"""
91吃瓜中心 · 多域名自愈版 v2（修复目录无法获取）
================================
修复要点：
1. _site_ok：结构识别 OR 关键词识别（原版把 OR 写成 AND，关键词一窄就全灭）
2. SEL_ARTICLE：恢复最早版完整选择器（含 .realtime-card / .Xc_home_article-si 等）
3. _proc_url：data URI 改 urlsafe_b64 走 localProxy 实时解码（跨实例可靠）
4. _parse_list：单卡片 try/except 隔离，一张坏图不毁整页
5. 探测阈值放宽到 1500 / 1
6. SEED_HOSTS 增加 91cg1 已验证有效的 cloudfront 兜底
7. localProxy 增加 mkey 分支
"""
import json
import re
import sys
import time
import hashlib
import logging
from base64 import b64decode, b64encode, urlsafe_b64encode, urlsafe_b64decode
from urllib.parse import quote, unquote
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

LOG = logging.getLogger(__name__)


# ==================================================================
# ① 配置层
# ==================================================================
class SiteConfig:
    # ---- 三级域名列表 ----
    SEED_HOSTS = [
        "https://but.ecxpeyyv.cc/",
        "https://adopt.ecxpeyyv.cc/",
        "https://d1rekbxpsbjh1x.cloudfront.net/",   # 91cg1 已验证有效
    ]
    FALLBACK_HOST  = None
    HOST_CACHE_KEY = "91cg2_host_v1"       # ★ 唯一前缀，避免与旧 spider 撞 key
    HOST_CACHE_TTL = 6 * 3600

    PROBE_TIMEOUT        = 8
    PROBE_MIN_HTML       = 1500             # ★ 3000 → 1500
    PROBE_MIN_ARTICLE    = 1                # ★ 3 → 1

    # ★ 关键词扩充：用 "或" 关系匹配
    SITE_KEYWORDS = ["91吃瓜", "91cg", "91大赛", "51爆料", "吃瓜", "51cg"]
    # ★ 标记扩充：包含 Xc_home_article / Xc_archive 等 91 系列特征
    SITE_MARKERS = [
        "post-title", "entry-title", "<article",
        'class="post', "realtime-card", "candid-video", "video-card",
        "Xc_home_article", "Xc_archive", "/archives/",
        "blog-background", "post-card",
    ]

    # ★ 恢复最早版完整选择器
    SEL_ARTICLE      = ("#index article, #archive article, article, "
                        ".realtime-card, .video-card, .video-item, "
                        ".post-item, .card-item, "
                        "li.Xc_home_article-si, li.Xc_archive-si")
    SEL_ARTICLE_HOME = ("#index article, article, "
                        ".realtime-card, .video-card, .video-item, "
                        ".post-item, .card-item, "
                        "li.Xc_home_article-si")

    SEL_PLAYER       = ".dplayer"
    SEL_CONTENT      = ".post-content, article, .realtime-content"
    SEL_TAGS         = ".post-tags a, .tags a, .keywords a"
    SEL_SUMMARY      = ".post-content"
    SEL_TITLE        = ".post-title, h1"

    # ---- 目录自动抓取 ----
    SEL_NAV = [
        "ul.navbar-nav.mr-auto > li.nav-item > a.nav-link",
        "ul.navbar-nav > li.nav-item > a.nav-link",
        "ul.navbar-nav li a.nav-link",
        "#navbarCollapse a.nav-link",
        ".navbar-nav a.nav-link",
        ".category-list ul li",
        ".nav-menu li",
        ".menu li",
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

    LINK_KEYWORDS = (
        "点击观看", "点击播放", "观看", "播放", "视频",
        "第一弹", "第二弹", "第三弹", "第四弹", "第五弹",
        "第六弹", "第七弹", "第八弹", "第九弹", "第十弹",
        "第1集", "第2集", "第3集", "第4集", "第5集",
    )
    LINK_URL_PATTERNS = (
        r"/vodplay/", r"/v/\d+", r"/play/", r"/video/", r"\.m3u8",
    )

    IMG_AES_KEYS = [
        (b"f5d965df75336270", b"97b60394abc2fbe1"),
        (b"75336270f5d965df", b"abc2fbe197b60394"),
    ]

    HEADERS = {
        "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/120.0.0.0 Safari/537.36"),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Connection": "keep-alive",
        "Cache-Control": "no-cache",
    }


# ==================================================================
# ② 域名解析器（★ 修复 _site_ok）
# ==================================================================
class DomainResolver:
    def __init__(self, cfg, fetcher, cache_get=None, cache_set=None):
        self.cfg, self.fetch = cfg, fetcher
        self.cache_get, self.cache_set = cache_get, cache_set

    def _is_blocked(self, html):
        if not html:
            return False
        low = html.lower()
        return any(m in low for m in (
            'just a moment', 'cf-browser-verification', 'cf-challenge',
            'checking your browser', '__cf_chl_', 'ddos-guard',
            'enable javascript and cookies',
            '请开启 javascript', '请启用 javascript',
        ))

    # ★ 关键修复：结构识别 OR 关键词识别
    def _site_ok(self, html):
        if not html or len(html) < self.cfg.PROBE_MIN_HTML:
            return False
        if self._is_blocked(html):
            return False
        low = html.lower()
        # 结构识别
        article_cnt = low.count("<article")
        marker_hit = any((m.lower() in low) for m in self.cfg.SITE_MARKERS)
        has_article = (article_cnt >= self.cfg.PROBE_MIN_ARTICLE) or marker_hit
        # 关键词识别（或关系）
        has_keyword = bool(self.cfg.SITE_KEYWORDS) and any(
            kw in html for kw in self.cfg.SITE_KEYWORDS)
        return has_article or has_keyword

    def _safe_fetch(self, url, timeout):
        try:
            return self.fetch(url, timeout=timeout)
        except Exception:
            return None

    def _read_cache(self):
        if not self.cache_get:
            return None
        try:
            raw = self.cache_get(self.cfg.HOST_CACHE_KEY)
        except Exception:
            return None
        if not raw:
            return None
        if isinstance(raw, str) and raw.startswith("http"):
            return {"host": raw.rstrip("/"), "ts": 0}
        try:
            if isinstance(raw, str):
                raw = json.loads(raw)
            if isinstance(raw, dict) and raw.get("host"):
                return raw
        except Exception:
            pass
        return None

    def _cache_fresh(self, c):
        ttl = int(getattr(self.cfg, "HOST_CACHE_TTL", 0) or 0)
        if ttl <= 0:
            return True
        return (time.time() - int(c.get("ts") or 0)) < ttl

    def _write_cache(self, host):
        if not self.cache_set:
            return
        try:
            self.cache_set(
                self.cfg.HOST_CACHE_KEY,
                json.dumps({"host": host, "ts": int(time.time())})
            )
        except Exception:
            pass

    def resolve(self):
        cached = self._read_cache()

        # 1) 缓存优先
        if cached and self._cache_fresh(cached):
            r = self._safe_fetch(cached["host"] + "/", self.cfg.PROBE_TIMEOUT)
            if r is not None and r.status_code == 200 and self._site_ok(r.text):
                final = (r.url or cached["host"]).rstrip("/")
                print(f"[缓存] 有效: {cached['host']} → {final}")
                if final != cached["host"]:
                    self._write_cache(final)
                return final
            print(f"[缓存] 失效: {cached['host']}")

        # 2) 并发探测
        urls = list(self.cfg.SEED_HOSTS)
        if cached:
            urls.insert(0, cached["host"] + "/")
        if not urls:
            return ""

        with ThreadPoolExecutor(max_workers=min(6, len(urls))) as ex:
            futs = {ex.submit(self._safe_fetch, u, self.cfg.PROBE_TIMEOUT): u for u in urls}
            try:
                for f in as_completed(futs, timeout=self.cfg.PROBE_TIMEOUT + 8):
                    u = futs[f]
                    try:
                        r = f.result()
                    except Exception as e:
                        print(f"[探测] 异常 {u}: {e}")
                        continue
                    if r is None:
                        print(f"[探测] 无响应: {u}")
                        continue
                    if r.status_code != 200:
                        print(f"[探测] HTTP {r.status_code}: {u}")
                        continue
                    if not self._site_ok(r.text):
                        print(f"[探测] 内容不匹配: {u} (len={len(r.text or '')}, "
                              f"kws={self.cfg.SITE_KEYWORDS})")
                        continue
                    final = (r.url or u).rstrip("/")
                    self._write_cache(final)
                    if final.rstrip("/") != u.rstrip("/"):
                        print(f"[探测] 成功（含跳转）: {u} → {final}")
                    else:
                        print(f"[探测] 成功: {final}")
                    return final
            except Exception as e:
                LOG.debug("并发探测异常: %s", e)

        # 3) 全部失败
        if cached:
            print(f"[回退] 使用过期缓存: {cached['host']}")
            return cached["host"]

        if self.cfg.SEED_HOSTS:
            fallback = self.cfg.SEED_HOSTS[0].rstrip("/")
            print(f"【警告】所有域名探测失败，回退到种子域名: {fallback}")
            print(f"【提示】如内容为空，请检查 SITE_KEYWORDS 是否匹配站点实际标题")
            return fallback

        return ""


# ==================================================================
# ③ 主爬虫基类（★ 修复列表解析 / 图片代理 / 异常隔离）
# ==================================================================
class BaseMultiDomainSpider(BaseSpider):
    CONFIG = SiteConfig
    DATAURI_TOKEN_MAX = 40000

    def __init__(self, extend="", *a, **kw):
        try:
            super().__init__(*a, **kw)
        except Exception:
            pass
        self.proxies, self.host, self._img_cache = {}, "", {}

    def init(self, extend=""):
        try:
            self.proxies = json.loads(extend) if extend else {}
        except Exception:
            self.proxies = {}
        self.headers = dict(self.CONFIG.HEADERS)

        cache_get = getattr(self, "getCache", None)
        cache_set = getattr(self, "setCache", None)

        resolver = DomainResolver(self.CONFIG, self._get,
                                  cache_get=cache_get, cache_set=cache_set)
        self.host = resolver.resolve()
        if self.host:
            self.headers.update({"Origin": self.host, "Referer": self.host + "/"})
        print(f"使用站点: {self.host}")

    def getName(self):          return "🌈 91吃瓜中心|多域自愈v2"
    def manualVideoCheck(self): return False
    def isVideoFormat(self, u): return any(e in (u or "") for e in (".m3u8", ".mp4", ".ts"))
    def destroy(self):          self._img_cache.clear()

    def _get(self, url, timeout=None, **kw):
        try:
            return requests.get(
                url, headers=self.headers, proxies=self.proxies,
                timeout=timeout or self.CONFIG.PROBE_TIMEOUT,
                verify=False, allow_redirects=True, **kw)
        except Exception as e:
            LOG.debug("GET 异常 %s: %s", url, e)
            return None

    def _get_soup(self, url, timeout=15):
        r = self._get(url, timeout=timeout)
        if r is None or r.status_code != 200:
            return None, None
        return r, self.getpq(r.text)

    @staticmethod
    def getpq(data):
        try:
            return pq(data)
        except Exception:
            return pq(data.encode("utf-8"))

    @staticmethod
    def e64(s):
        try: return b64encode(str(s).encode()).decode()
        except Exception: return ""
    @staticmethod
    def d64(s):
        try: return b64decode(str(s).encode()).decode()
        except Exception: return ""

    def _abs(self, href):
        if not href:
            return ""
        if href.startswith("http"):
            return href
        if not self.host:
            return href
        return self.host + (href if href.startswith("/") else "/" + href)

    @staticmethod
    def _unique(name, seen):
        if name not in seen:
            seen.add(name)
            return name
        c = 2
        while "%s %d" % (name, c) in seen:
            c += 1
        new = "%s %d" % (name, c)
        seen.add(new)
        return new

    # ---- 首页（★ 加异常防御）----
    def homeContent(self, filter=False):
        if not self.host:
            return {"class": [], "list": []}
        try:
            r, data = self._get_soup(self.host)
            if data is None:
                print(f"[homeContent] 抓取失败: {self.host}")
                return {"class": [], "list": []}
            classes = self._parse_classes(data)
            items = self._parse_list(data(self.CONFIG.SEL_ARTICLE_HOME))
            print(f"[homeContent] 分类 {len(classes)} 个，卡片 {len(items)} 张")
            return {"class": classes, "list": items}
        except Exception as e:
            print(f"[homeContent] 异常: {e}")
            return {"class": [], "list": []}

    def homeVideoContent(self):
        if not self.host:
            return {"list": []}
        try:
            r, data = self._get_soup(self.host)
            if data is None:
                return {"list": []}
            return {"list": self._parse_list(data(self.CONFIG.SEL_ARTICLE_HOME))}
        except Exception as e:
            print(f"[homeVideoContent] 异常: {e}")
            return {"list": []}

    def _parse_classes(self, data):
        classes, seen = [], set()

        def _add(href, name):
            href = (href or "").strip()
            name = (name or "").strip()
            if not href or not name or href == "#":
                return
            if href.startswith(("javascript:", "mailto:", "tel:", "data:")):
                return
            if not href.startswith("http"):
                href = "/" + href.lstrip("/")
            if href in seen:
                return
            seen.add(href)
            classes.append({"type_name": name, "type_id": href})

        for sel in self.CONFIG.SEL_NAV:
            hit = False
            try:
                for k in data(sel).items():
                    a = k if k.is_("a") else k("a").eq(0)
                    _add(a.attr("href"), a.text())
                    hit = True
            except Exception:
                continue
            if hit and classes:
                break

        for sel in self.CONFIG.SEL_SUB_NAV:
            try:
                for a in data(sel).items():
                    _add(a.attr("href"), a.attr("title") or a.text())
            except Exception:
                continue

        if not classes:
            classes = [dict(self.CONFIG.DEFAULT_CATEGORY)]
        return classes

    def categoryContent(self, tid, pg=1, filter=False, extend=None):
        if not self.host:
            return {"list": [], "page": 1, "pagecount": 1, "limit": 90, "total": 0}
        try:
            pg = int(pg or 1)
            if "@folder" in tid:
                v = self._parse_folder(tid.replace("@folder", ""))
                return {"list": v, "page": 1, "pagecount": 1, "limit": 90, "total": len(v)}
            url = self._build_page_url(tid, pg)
            r, data = self._get_soup(url)
            if data is None:
                print(f"[categoryContent] 抓取失败: {url}")
                return {"list": [], "page": pg, "pagecount": 9999, "limit": 90, "total": 0}
            items = self._parse_list(data(self.CONFIG.SEL_ARTICLE), tid)
            print(f"[categoryContent] tid={tid} pg={pg} 抓到 {len(items)} 张")
            return {"list": items, "page": pg, "pagecount": 9999,
                    "limit": 90, "total": 999999}
        except Exception as e:
            print(f"[categoryContent] 异常: {e}")
            return {"list": [], "page": pg, "pagecount": 9999, "limit": 90, "total": 0}

    def _build_page_url(self, tid, pg):
        if tid.startswith("http"):
            base = tid.rstrip("/")
        else:
            base = (self.host + "/" + tid.lstrip("/")).rstrip("/")
        if pg == 1:
            return base + "/"
        host_ns = self.host.rstrip("/")
        if base == host_ns:
            return "%s/page/%d/" % (host_ns, pg)
        if "/category/" in base or "/tag/" in base:
            return "%s/%d/" % (base, pg)
        if "/page/" in base:
            return "%s/%d/" % (base, pg)
        return "%s/page/%d/" % (base, pg)

    # ---- 列表（★ 单卡片异常隔离）----
    def _parse_list(self, data, tid=""):
        is_folder = "/mrdg" in (tid or "")
        videos = []
        try:
            items_iter = list(data.items())
        except Exception as e:
            print(f"[_parse_list] 选择器结果异常: {e}")
            return videos

        for k in items_iter:
            try:
                href = k.attr("href") or k("a").eq(0).attr("href")
                title = (k("h2").text() or k(".entry-title").text()
                         or k(".post-title").text() or "").strip()
                if not title and k.is_("a"):
                    title = (k.text() or "").strip()
                if not href or not title:
                    continue
                videos.append({
                    "vod_id":      "%s%s" % (href, "@folder" if is_folder else ""),
                    "vod_name":    title,
                    "vod_pic":     self._parse_pic(k),
                    "vod_remarks": self._parse_date(k),
                    "vod_tag":     "folder" if is_folder else "",
                    "style":       {"type": "rect", "ratio": 1.33},
                })
            except Exception as e:
                # 单张卡片失败不毁整页
                LOG.debug("单卡片解析失败: %s", e)
                continue
        return videos

    def _parse_folder(self, id):
        try:
            r, data = self._get_soup(self._abs(id))
        except Exception:
            return []
        if data is None:
            return []
        out = []
        try:
            for i, h2 in enumerate(data(".post-content h2").items()):
                p_txt = data(".post-content p").eq(i * 2)
                p_img = data(".post-content p").eq(i * 2 + 1)
                out.append({
                    "vod_id":      p_txt("a").attr("href"),
                    "vod_name":    p_txt.text().strip(),
                    "vod_pic":     self._parse_pic(p_img),
                    "vod_remarks": h2.text().strip(),
                })
        except Exception as e:
            LOG.debug("_parse_folder 异常: %s", e)
        return out

    def searchContent(self, key, quick=False, pg=1):
        if not self.host:
            return {"list": [], "page": 1, "pagecount": 1}
        try:
            pg  = int(pg or 1)
            url = "%s/search/%s/%s" % (self.host, key, ("%d/" % pg) if pg > 1 else "")
            r, data = self._get_soup(url)
            if data is None:
                return {"list": [], "page": pg, "pagecount": 9999}
            return {"list": self._parse_list(data(self.CONFIG.SEL_ARTICLE)),
                    "page": pg, "pagecount": 9999}
        except Exception:
            return {"list": [], "page": pg, "pagecount": 9999}

    def detailContent(self, ids):
        vid = str(ids[0] if isinstance(ids, (list, tuple)) else ids)
        if not self.host:
            return {"list": [{"vod_play_from": "91吃瓜中心", "vod_play_url": "获取失败"}]}
        try:
            url = vid if vid.startswith("http") else self.host + vid
            r, data = self._get_soup(url)
            if data is None:
                return {"list": [{"vod_play_from": "91吃瓜中心",
                                  "vod_play_url": "获取失败"}]}
            playlist = self._extract_playlist(data)
            play_url = "#".join(playlist) or "未找到视频源，请访问网页$%s" % url
            return {"list": [{
                "vod_play_from": "91吃瓜中心",
                "vod_play_url":  play_url,
                "vod_content":   self._extract_content(data),
            }]}
        except Exception as e:
            print(f"[detail] 异常: {e}")
            return {"list": [{"vod_play_from": "91吃瓜中心",
                              "vod_play_url": "获取失败"}]}

    def _extract_playlist(self, data):
        try:
            if data(self.CONFIG.SEL_PLAYER):
                pl = self._from_dplayer(data)
                if pl:
                    return pl
        except Exception:
            pass
        return self._from_links(data)

    def _from_dplayer(self, data):
        out, used = [], set()
        try:
            items = list(data(self.CONFIG.SEL_PLAYER).items())
        except Exception:
            return out
        for i, k in enumerate(items, 1):
            try:
                cfg = json.loads(k.attr("data-config") or "{}")
                url = cfg.get("video", {}).get("url", "")
                if not url:
                    continue
                base = self._near_heading(k) or "视频%d" % i
                out.append("%s$%s" % (self._unique(base, used), url))
            except Exception:
                continue
        return out

    def _from_links(self, data):
        out, used = [], set()
        try:
            links = list(data(self.CONFIG.SEL_CONTENT)("a").items())
        except Exception:
            return out
        for i, link in enumerate(links, 1):
            try:
                txt = (link.text() or "").strip()
                href = link.attr("href")
                if not href:
                    continue
                hit_text = any(kw in txt for kw in self.CONFIG.LINK_KEYWORDS)
                hit_url = any(re.search(p, href, re.I)
                              for p in self.CONFIG.LINK_URL_PATTERNS)
                if not (hit_text or hit_url):
                    continue
                name = (txt.replace("点击观看：", "").replace("点击观看", "").strip()
                        or "视频%d" % i)
                out.append("%s$%s" % (self._unique(name, used), self._abs(href)))
            except Exception:
                continue
        return out

    @staticmethod
    def _near_heading(k, levels=4):
        try:
            p = k.parents().eq(0)
        except Exception:
            return ""
        for _ in range(levels):
            if not p:
                break
            h = p.find("h2, h3, h4").eq(0).text().strip()
            if h:
                return h
            p = p.parents().eq(0)
        return ""

    def _extract_content(self, data):
        tags, seen = [], set()
        try:
            for k in data(self.CONFIG.SEL_TAGS).items():
                t, h = (k.text() or "").strip(), k.attr("href")
                if t and h and t not in seen:
                    seen.add(t)
                    target = json.dumps({"id": self._abs(h), "name": t})
                    tags.append("[a=cr:%s/]%s[/a]" % (target, t))
        except Exception:
            pass
        if tags:
            try:
                summary = (data(self.CONFIG.SEL_SUMMARY).text() or "")[:150]
            except Exception:
                summary = ""
            return " ".join(tags) + ("\n\n" + summary if summary else "")
        try:
            return data(self.CONFIG.SEL_TITLE).text() or "未命名"
        except Exception:
            return "未命名"

    # ---- 图片提取 ----
    def _parse_pic(self, k):
        try:
            return self._extract_img(k("script").text(), k)
        except Exception as e:
            LOG.debug("_parse_pic 异常: %s", e)
            return ""

    def _parse_date(self, k):
        try:
            t = k("time").text()
            if t:
                return t.strip()
            full = k.text()
            m = re.search(r"(\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日)", full)
            if not m:
                m = re.search(r"(\d{4}-\d{1,2}-\d{1,2})", full)
            return m.group(1) if m else ""
        except Exception:
            return ""

    def _extract_img(self, text, elem=None):
        if text:
            m = re.search(r"loadBannerDirect\('([^
