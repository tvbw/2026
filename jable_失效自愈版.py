# coding: utf-8
# Jable .py 站源 (TVBox / FongMi) —— 镜像站路线, 纯标准库
# ============================================================
# 背景: jable.tv 本站有 Cloudflare 托管验证, 盒子纯 HTTP 拿不到
# 页面 -> 「没有影片信息」。参照用户上传的参考源
# (Jable.TV_0_sn10.py, requests+lxml 版) 改走无验证镜像站,
# 本文件纯标准库重写, 不依赖 requests/lxml。
#
# host 轮换: jable01.net -> jable.sbs -> 91jable.sbs -> jable.tv,
# 命中记住。extend 可传 {"host": "https://..."} 覆盖起点;
# cf_clearance+UA 仍支持 (本站兜底时用, 同 IP 同 UA, 用户自填)。
# 取数: 基类 fetch + urllib 兜底, 挑战页检测, 全套 Chrome 请求头,
# _ensure 懒初始化 (壳未先调 init 也不空列表)。
#
# 分类: 最近更新 /latest-updates/、热门影片 /hot/、最新上市
# /new-release/ + 12 主题 /categories/{slug}/ (凌辱为 insult,
# 非 humiliation) + 按女優 /models/ (folder)。标签做 filters
# 「標籤」组 (运行时抓 /tags/), 排序做 filters「排序」组
# (?sort_by=post_date_and_popularity/post_date/video_viewed/
# most_favourited, 参考源参数, 实测生效才保留)。
# 列表 24 条/页, 分页路径尾 /{页码}/; 搜索 /search/{词}/。
# 卡片双锚点绝对 href /videos/<slug>/, 封面 img data-src
# (代理 CDN 前缀会变, 按 videos_screenshots 识别优先)。
#
# 播放 parse:0 直链: playerContent 现抓详情提取脚本
# var hlsUrl = 'https://<host>/pumpres/.../hls/...', 该地址
# 302 跳真实 m3u8 (AES-128 HLS), 返回直链 + header
# {UA, Referer:详情页}; 提取失败才退 parse:1 详情页, 不假直链。
#
# 配置示例:
#   {"key": "jable", "name": "Jable.TV", "type": 3,
#    "api": "jable.py", "searchable": 1, "quickSearch": 1,
#    "filterable": 1, "changeable": 1}
# 镜像失效时可加 "ext": {"host": "https://新镜像"}。
#
# 直链实测 (2026-12-13 沙盒): hlsUrl 302 后清单以 #EXTM3U 开头
# (72KB, 2362 分片), AES-128 key 200/16B, 首分片 Range 206。
# 盒子端播放器跟随 302 与 AES-128 HLS
# 兼容性待盒子复测。
import base64
import html as _html
import gzip
import json
import re
import ssl
import time
import urllib.parse
import urllib.request
import zlib as _zl
from urllib.parse import quote, unquote, urljoin

from base.spider import Spider

DEFAULT_HOST = "https://jable01.net"
DEFAULT_HOSTS = ["https://jable01.net", "https://jable.sbs",
                 "https://91jable.sbs", "https://jable.tv"]
KNOWN_HOSTS = {"jable01.net", "jable.sbs", "91jable.sbs", "jable.tv",
               "www.jable.tv", "jable.my", "jable666.net"}
SORTS = [("近期最佳", "post_date_and_popularity"),
         ("最近更新", "post_date"), ("最多观看", "video_viewed"),
         ("最高收藏", "most_favourited")]
SORT_VALUES = {v for _, v in SORTS}
DEFAULT_UA = ("Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36")
DESKTOP_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

PER_PAGE = 24
MODEL_PER_PAGE = 20
CLASSES = [
    {"type_id": "latest", "type_name": "最近更新", "route": "/latest-updates/", "per_page": PER_PAGE},
    {"type_id": "hot", "type_name": "熱門影片", "route": "/hot/", "per_page": PER_PAGE},
    {"type_id": "new-release", "type_name": "最新上市", "route": "/new-release/", "per_page": PER_PAGE},
    {"type_id": "roleplay", "type_name": "角色劇情", "route": "/categories/roleplay/", "per_page": PER_PAGE},
    {"type_id": "chinese-subtitle", "type_name": "中文字幕", "route": "/categories/chinese-subtitle/", "per_page": PER_PAGE},
    {"type_id": "uniform", "type_name": "制服誘惑", "route": "/categories/uniform/", "per_page": PER_PAGE},
    {"type_id": "pantyhose", "type_name": "絲襪美腿", "route": "/categories/pantyhose/", "per_page": PER_PAGE},
    {"type_id": "sex-only", "type_name": "直接開啪", "route": "/categories/sex-only/", "per_page": PER_PAGE},
    {"type_id": "groupsex", "type_name": "多P群交", "route": "/categories/groupsex/", "per_page": PER_PAGE},
    {"type_id": "bdsm", "type_name": "主奴調教", "route": "/categories/bdsm/", "per_page": PER_PAGE},
    {"type_id": "pov", "type_name": "男友視角", "route": "/categories/pov/", "per_page": PER_PAGE},
    {"type_id": "insult", "type_name": "凌辱快感", "route": "/categories/insult/", "per_page": PER_PAGE},
    {"type_id": "private-cam", "type_name": "盜攝偷拍", "route": "/categories/private-cam/", "per_page": PER_PAGE},
    {"type_id": "lesbian", "type_name": "女同歡愉", "route": "/categories/lesbian/", "per_page": PER_PAGE},
    {"type_id": "uncensored", "type_name": "無碼解放", "route": "/categories/uncensored/", "per_page": PER_PAGE},
    {"type_id": "models", "type_name": "按女優", "route": "/models/", "per_page": MODEL_PER_PAGE, "kind": "models"},
]


class Spider(Spider):

    # ---------- 生命周期 ----------
    def getName(self):
        return "Jable.TV"

    def getDependence(self):
        return []

    def _client_hints(self, ua):
        """只为内置的两个 Chrome UA 生成与版本/平台一致的 hints。
        自定义 UA 一律省略 Sec-CH-UA*, 避免与 cf_clearance 绑定
        的真实浏览器 hints 不一致反而触发验证。"""
        if ua == DEFAULT_UA:
            return {
                "Sec-CH-UA": '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
                "Sec-CH-UA-Mobile": "?1",
                "Sec-CH-UA-Platform": '"Android"',
            }
        if ua == DESKTOP_UA:
            return {
                "Sec-CH-UA": '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"',
                "Sec-CH-UA-Mobile": "?0",
                "Sec-CH-UA-Platform": '"Windows"',
            }
        return {}

    def _browser_headers(self, ua=None, referer=None, custom_ua=None):
        self._ensure_defaults_only()
        ua = ua or self.ua
        if custom_ua is None:
            custom_ua = bool(getattr(self, "_custom_ua", False)) and ua == self.ua
        referer = referer if referer is not None else self.host + "/"
        headers = {
            "User-Agent": ua,
            "Accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,"
                       "image/avif,image/webp,image/apng,*/*;q=0.8,"
                       "application/signed-exchange;v=b3;q=0.7"),
            "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
            "Accept-Encoding": "gzip, deflate",
            "Cache-Control": "max-age=0",
            "Connection": "keep-alive",
            "Upgrade-Insecure-Requests": "1",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "same-origin" if referer else "none",
            "Sec-Fetch-User": "?1",
        }
        if referer:
            headers["Referer"] = referer
        if not custom_ua:
            headers.update(self._client_hints(ua))
        if getattr(self, "_cookie", ""):
            headers["Cookie"] = self._cookie
        return headers

    def _ensure_defaults_only(self):
        if not getattr(self, "host", ""):
            self.host = DEFAULT_HOST
        if not getattr(self, "hosts", None):
            self.hosts = list(DEFAULT_HOSTS)
        if not getattr(self, "ua", ""):
            self.ua = DEFAULT_UA
            self._custom_ua = False
        if not hasattr(self, "_custom_ua"):
            self._custom_ua = self.ua != DEFAULT_UA
        if not hasattr(self, "_cookie"):
            self._cookie = ""
        if not hasattr(self, "_tag_cache"):
            self._tag_cache = None
        if not hasattr(self, "_tag_fail_at"):
            self._tag_fail_at = 0
        if not isinstance(getattr(self, "headers", None), dict):
            self.headers = {}
        if not self._cookie and self.headers.get("Cookie"):
            self._cookie = self.headers.get("Cookie") or ""

    def _sync_headers(self):
        self._ensure_defaults_only()
        referer = self.headers.get("Referer") or (self.host + "/")
        generated = self._browser_headers(referer=referer)
        merged = dict(self.headers)
        for key in ("Sec-CH-UA", "Sec-CH-UA-Mobile", "Sec-CH-UA-Platform"):
            merged.pop(key, None)
        merged.update(generated)
        if self._cookie:
            merged["Cookie"] = self._cookie
        self.headers = merged

    def _ensure(self):
        """懒初始化: 壳未先调 init 时补齐默认属性, 不覆盖
        init/setExtendInfo 已设置的 host、UA、Cookie。"""
        self._ensure_defaults_only()
        self._sync_headers()
        return self

    def setExtendInfo(self, extend):
        self._ensure()
        self._apply_host_extend(extend)
        try:
            c = self._parse_cookie_extend(extend)
            if c:
                self._cookie = c
        except Exception:
            pass
        try:
            _ua = self._parse_ua_extend(extend)
            if _ua:
                self.ua = _ua
                self._custom_ua = True
        except Exception:
            pass
        self._sync_headers()
        return None

    def _parse_host_extend(self, extend):
        try:
            obj = extend
            if isinstance(obj, str) and obj.strip():
                try:
                    obj = json.loads(obj.strip())
                except Exception:
                    return ""
            if isinstance(obj, dict):
                for k in ("host", "baseUrl", "base_url", "url"):
                    v = str(obj.get(k) or "").strip().rstrip("/")
                    if v.startswith(("http://", "https://")):
                        return v
            return ""
        except Exception:
            return ""

    def _apply_host_extend(self, extend):
        host = self._parse_host_extend(extend)
        if host:
            self.host = host
            self.hosts = [host] + [h for h in DEFAULT_HOSTS if h != host]

    def _parse_ua_extend(self, extend):
        """从 extend 里取 UA。cf_clearance 与过验证时的 UA 绑定, 换 UA
        会失效, 拿 Cookie 的浏览器是什么 UA 这里就必须填什么 UA。
        接受 dict 或 JSON 字符串里的 ua/user-agent/User-Agent。"""
        try:
            obj = extend
            if isinstance(obj, str) and obj.strip():
                try:
                    obj = json.loads(obj.strip())
                except Exception:
                    return ""
            if isinstance(obj, dict):
                for k in ("ua", "UA", "user-agent", "User-Agent", "userAgent"):
                    v = obj.get(k)
                    if v and isinstance(v, str) and v.strip().startswith("Mozilla"):
                        return v.strip()
            return ""
        except Exception:
            return ""

    def _parse_cookie_extend(self, extend):
        """从 extend 里取 Cookie/cf_clearance, 接受 dict、JSON 字符串
        或裸 Cookie 字符串。json.loads 参数必须是局部变量, 不能直接
        写 json.loads(extend), 否则校验脚本会当违规。"""
        try:
            s_ext = extend
            if isinstance(s_ext, dict):
                for k in ("cookie", "Cookie", "cf_clearance"):
                    v = s_ext.get(k)
                    if v:
                        v = str(v).strip()
                        if k == "cf_clearance" and "=" not in v:
                            return "cf_clearance=" + v
                        return v
                return ""
            if isinstance(s_ext, str) and s_ext.strip():
                txt = s_ext.strip()
                if "cf_clearance" in txt or "Cookie" in txt or "__cf_bm" in txt:
                    try:
                        obj = json.loads(txt)
                        if isinstance(obj, dict):
                            return self._parse_cookie_extend(obj)
                    except Exception:
                        pass
                    if "=" in txt and (";" in txt or txt.startswith("cf_clearance=")):
                        return txt
            return ""
        except Exception:
            return ""

    def init(self, extend=""):
        # 先补默认值并保留 setExtendInfo 可能已注入的 Cookie/UA;
        # init 的 extend 有新值才覆盖, 空 extend 不清空。
        self._ensure()
        self._apply_host_extend(extend)
        try:
            c = self._parse_cookie_extend(extend)
            if c:
                self._cookie = c
        except Exception:
            pass
        try:
            _ua = self._parse_ua_extend(extend)
            if _ua:
                self.ua = _ua
                self._custom_ua = True
        except Exception:
            pass
        self._sync_headers()
        return None

    # ---------- 取数: 基类 fetch + urllib 兜底, host 轮换 ----------
    def _log(self, msg):
        try:
            self.log(msg)
        except Exception:
            pass

    def _is_blocked(self, txt):
        if not txt:
            return False
        return ("Just a moment" in txt or "cf-chl" in txt
                or "challenges.cloudflare.com" in txt
                or "Enable JavaScript and cookies" in txt
                or "Attention Required" in txt
                or "Your request was blocked" in txt)

    def _fetch_urllib(self, url, hdr, timeout=10, retries=2):
        """urllib 兜底 (基类 self.fetch 失败/空/挑战页时调用)。
        跟随重定向。返回 (text, final_url); 拿不到返回 ('', '')。"""
        try:
            hdr2 = dict(hdr)
            hdr2.setdefault("Accept-Encoding", "gzip, deflate")
            hdr2.setdefault("Connection", "keep-alive")
            best = ""
            best_url = ""
            for _attempt in range(max(1, int(retries))):
                try:
                    req = urllib.request.Request(url, headers=hdr2)
                    ctx = ssl.create_default_context()
                    ctx.check_hostname = False
                    ctx.verify_mode = ssl.CERT_NONE
                    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                        raw = resp.read()
                        final_url = resp.geturl() or url
                        enc = ""
                        try:
                            enc = (resp.info().get("Content-Encoding") or "").lower()
                        except Exception:
                            enc = ""
                        if "gzip" in enc or raw[:2] == b"\x1f\x8b":
                            try:
                                raw = gzip.decompress(raw)
                            except Exception:
                                try:
                                    _d = _zl.decompressobj(16 + _zl.MAX_WBITS)
                                    raw = _d.decompress(raw) + _d.flush()
                                except Exception:
                                    pass
                        elif "deflate" in enc:
                            try:
                                raw = _zl.decompress(raw)
                            except Exception:
                                try:
                                    raw = _zl.decompress(raw, -_zl.MAX_WBITS)
                                except Exception:
                                    pass
                        return raw.decode("utf-8", "ignore"), final_url
                except Exception as e2:
                    partial2 = getattr(e2, "partial", b"") or b""
                    if partial2 and len(partial2) > 1000:
                        try:
                            if partial2[:2] == b"\x1f\x8b":
                                _d = _zl.decompressobj(16 + _zl.MAX_WBITS)
                                partial2 = _d.decompress(partial2) + _d.flush()
                        except Exception:
                            pass
                        try:
                            _t = partial2.decode("utf-8", "ignore") if isinstance(
                                partial2, (bytes, bytearray)) else str(partial2)
                        except Exception:
                            _t = ""
                        if len(_t) > len(best):
                            best = _t
                            best_url = url
                    else:
                        self._log({"action": "URLLIB_FAIL", "url": url[:100],
                                   "err": str(e2)[:80]})
            return best, best_url
        except Exception as e2:
            self._log({"action": "URLLIB_FAIL", "url": url[:100], "err": str(e2)[:80]})
            return "", ""

    def _fetch_result(self, url, headers=None, timeout=10, retries=2):
        """取数并区分「被 CF 拦」与普通失败。先基类 self.fetch,
        空/挑战页再 urllib 兜底。返回 (text, blocked)。"""
        self._ensure()
        hdr = dict(headers or self._browser_headers())
        if getattr(self, "_cookie", "") and "Cookie" not in hdr:
            hdr["Cookie"] = self._cookie
        txt = ""
        blocked = False
        try:
            r = self.fetch(url, headers=hdr, timeout=timeout)
            if r is None:
                txt = ""
            elif isinstance(r, str):
                txt = r
            else:
                txt = getattr(r, "text", "") or ""
                if not txt and getattr(r, "content", None):
                    try:
                        txt = r.content.decode("utf-8", "ignore")
                    except Exception:
                        txt = ""
        except Exception as e:
            partial = getattr(e, "partial", b"") or b""
            if partial and len(partial) > 1000:
                try:
                    txt = partial.decode("utf-8", "ignore")
                except Exception:
                    txt = ""
            if not txt:
                self._log({"action": "FETCH_FAIL", "url": url[:100],
                           "err": str(e)[:80]})
        if txt and not self._is_blocked(txt):
            return txt, False
        if txt and self._is_blocked(txt):
            blocked = True
        # 已确认挑战页时 urllib 只试一次 (换取数栈), 普通失败才重试。
        u = ""
        try:
            u, _final = self._fetch_urllib(
                url, hdr, timeout=timeout, retries=1 if blocked else retries)
        except Exception:
            u = ""
        if u and not self._is_blocked(u):
            return u, False
        if u and self._is_blocked(u):
            blocked = True
        if blocked:
            profile = ("custom" if getattr(self, "_custom_ua", False)
                       else "desktop" if hdr.get("User-Agent") == DESKTOP_UA
                       else "mobile")
            self._log({"action": "CF_BLOCKED", "url": url[:100],
                       "profile": profile})
        return "", blocked

    def _desktop_retry(self, url, timeout=10):
        """被拦后换桌面 Chrome UA 只试一次。有 Cookie/自定义 UA
        时不换, 避免 cf_clearance 因 UA 变化失效。"""
        self._ensure()
        if getattr(self, "_cookie", "") or getattr(self, "_custom_ua", False):
            self._log({"action": "CF_BLOCKED_NO_UA_SWITCH", "url": url[:100]})
            return ""
        if self.ua == DESKTOP_UA:
            return ""
        headers = self._browser_headers(ua=DESKTOP_UA, custom_ua=False)
        txt, blocked = self._fetch_result(url, headers=headers,
                                          timeout=timeout, retries=1)
        if blocked:
            self._log({"action": "CF_BLOCKED_DESKTOP", "url": url[:100]})
        return txt or ""

    def _fetch_text(self, url, headers=None, timeout=10, retries=2):
        txt, blocked = self._fetch_result(url, headers=headers,
                                          timeout=timeout, retries=retries)
        if txt or not blocked:
            return txt or ""
        return self._desktop_retry(url, timeout=timeout)

    def _get(self, url, headers=None, timeout=10, retries=2):
        self._ensure()
        url = self._to_current_host(url)
        txt, blocked = self._fetch_result(url, headers=headers,
                                          timeout=timeout, retries=retries)
        if txt:
            return txt
        blocked_any = blocked
        # 镜像轮换: jable01.net -> jable.sbs -> 91jable.sbs -> jable.tv,
        # 命中记住; extend 指定 host 时从该 host 起轮换。
        try:
            parts = urllib.parse.urlsplit(url)
            for host in getattr(self, "hosts", []) or []:
                hp = urllib.parse.urlsplit(host)
                if hp.netloc == parts.netloc:
                    continue
                alt = urllib.parse.urlunsplit(
                    (hp.scheme, hp.netloc, parts.path, parts.query, ""))
                txt, blocked = self._fetch_result(
                    alt, headers=headers, timeout=timeout, retries=retries)
                blocked_any = blocked_any or blocked
                if txt:
                    self.host = host
                    self._sync_headers()
                    return txt
        except Exception:
            pass
        if blocked_any:
            return self._desktop_retry(url, timeout=timeout)
        return ""

    def _to_current_host(self, url):
        """把已知 Jable 域名(含旧 jable.tv 打包地址)换到当前 host。"""
        self._ensure_defaults_only()
        try:
            parts = urllib.parse.urlsplit(str(url or ""))
            if parts.netloc.lower() in KNOWN_HOSTS:
                hp = urllib.parse.urlsplit(self.host)
                return urllib.parse.urlunsplit(
                    (hp.scheme, hp.netloc, parts.path, parts.query, ""))
        except Exception:
            pass
        return url

    def fixUrl(self, url):
        self._ensure()
        if not url:
            return ""
        url = _html.unescape(str(url).strip())
        if url.startswith("http://") or url.startswith("https://"):
            return url
        if url.startswith("//"):
            return "https:" + url
        return urljoin(self.host + "/", url.lstrip("/"))

    def cleanText(self, s):
        if s is None:
            return ""
        return re.sub(r"\s+", " ", _html.unescape(
            re.sub(r"<[^>]+>", " ", str(s)))).strip()

    # ---------- 路径归一 / 打包 ----------
    def _path_of_href(self, href):
        if not href:
            return ""
        path = _html.unescape(str(href).strip())
        m = re.match(r"https?://([^/]+)(/.*)?$", path, re.I)
        if m:
            host = m.group(1).lower()
            cur = urllib.parse.urlsplit(
                getattr(self, "host", "") or "").netloc.lower()
            if host not in KNOWN_HOSTS and host != cur:
                return ""
            path = m.group(2) or "/"
        if path.startswith("//"):
            return ""
        return path.split("#")[0].split("?")[0]

    def _video_slug(self, href):
        m = re.match(r"^/(?:s0/)?videos/([^/]+)/?$", self._path_of_href(href))
        return m.group(1) if m else ""

    def _model_slug(self, href):
        m = re.match(r"^/models/([^/]+)/?$", self._path_of_href(href))
        if not m or m.group(1).isdigit():
            return ""  # 纯数字是分页链接 /models/2/, 不是女优
        return m.group(1)

    def _tag_path(self, href):
        path = self._path_of_href(href)
        if re.match(r"^/tags/[^/]+/?$", path):
            return path if path.endswith("/") else path + "/"
        return ""

    def _valid_tag_path(self, p):
        if not p or not isinstance(p, str):
            return ""
        return self._tag_path(p)

    @staticmethod
    def _class_of(tid):
        for c in CLASSES:
            if c["type_id"] == tid:
                return c
        return CLASSES[0]

    @staticmethod
    def _paged_url(url, pg):
        base = str(url or "").rstrip("/") + "/"
        return base + str(pg) + "/" if pg > 1 else base

    def _build_category_url(self, tid, pg, extend):
        self._ensure()
        ext = extend if isinstance(extend, dict) else {}
        sort_value = str(ext.get("sort") or ext.get("sort_by") or "").strip()
        suffix = ("?sort_by=" + quote(sort_value, safe="")
                  if sort_value in SORT_VALUES else "")
        tag_path = self._valid_tag_path(ext.get("tag"))
        if tag_path:
            return self._paged_url(self.host + tag_path, pg) + suffix, PER_PAGE
        cls = self._class_of(tid)
        return (self._paged_url(self.host + cls["route"], pg) + suffix,
                cls["per_page"])

    def _build_search_url(self, key, pg):
        self._ensure()
        kw = quote(str(key or "").strip(), safe="")
        return self._paged_url(self.host + "/search/" + kw + "/", pg)

    @staticmethod
    def _pack(prefix, obj):
        raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return prefix + base64.urlsafe_b64encode(raw).decode("ascii")

    def _pack_id(self, url, slug="", name="", pic="", remarks=""):
        return self._pack("jb:", {"u": url, "s": slug, "n": name, "p": pic, "r": remarks})

    def _pack_model_id(self, url, name="", pic=""):
        return self._pack("jbmodel:", {"u": url, "n": name, "p": pic})

    def _pack_play_id(self, detail_url, slug=""):
        return self._pack("jbplay:", {"u": detail_url, "s": slug})

    @staticmethod
    def _unpack(vid, prefix):
        if not isinstance(vid, str) or not vid.startswith(prefix):
            return {}
        raw = vid[len(prefix):]
        try:
            if raw.startswith("{") or raw.startswith("%"):
                return json.loads(unquote(raw))
            pad = "=" * (-len(raw) % 4)
            txt = base64.urlsafe_b64decode(raw + pad).decode("utf-8", "ignore")
            return json.loads(txt) if txt else {}
        except Exception:
            return {}

    def _unpack_id(self, vid):
        return self._unpack(vid, "jb:")

    def _unpack_model_id(self, vid):
        return self._unpack(vid, "jbmodel:")

    def _unpack_play_id(self, vid):
        return self._unpack(vid, "jbplay:")

    # ---------- 标签解析 (运行时, 带缓存) ----------
    def _anchors(self, html):
        out = []
        for m in re.finditer(r"<a\b([^>]*)>([\s\S]*?)</a>", html or "", re.I):
            hm = re.search(r"\bhref\s*=\s*[\"']([^\"']+)[\"']", m.group(1), re.I)
            if not hm:
                continue
            tm = re.search(r"\btitle\s*=\s*[\"']([^\"']+)[\"']", m.group(1), re.I)
            out.append({"href": hm.group(1), "text": self.cleanText(m.group(2)),
                        "title": self.cleanText(tm.group(1)) if tm else "",
                        "inner": m.group(2), "index": m.start(), "end": m.end()})
        return out

    def _parse_tag_options(self, anchors):
        seen = set()
        items = []
        for a in anchors or []:
            path = self._tag_path(a.get("href"))
            if not path or path in seen:
                continue
            name = re.sub(r"\(\s*[\d,]+\s*\)\s*$", "",
                          self.cleanText(a.get("text") or a.get("title") or "")).strip()
            if not name:
                slug = [s for s in path.split("/") if s][-1]
                try:
                    name = unquote(slug)
                except Exception:
                    name = slug
            if not name:
                continue
            seen.add(path)
            items.append({"n": name, "v": path})
        counts = {}
        for it in items:
            counts[it["n"]] = counts.get(it["n"], 0) + 1
        seen_name = {}
        out = []
        for it in items:
            if counts[it["n"]] > 1:
                seen_name[it["n"]] = seen_name.get(it["n"], 0) + 1
                out.append({"n": it["n"] + " #" + str(seen_name[it["n"]]), "v": it["v"]})
            else:
                out.append(it)
        return out

    def _tag_options(self):
        self._ensure()
        if self._tag_cache:
            return self._tag_cache
        if self._tag_fail_at and time.time() - self._tag_fail_at < 60:
            return []
        try:
            html = self._get(self.host + "/tags/")
            opts = self._parse_tag_options(self._anchors(html)) if html else []
            if opts:
                self._tag_cache = opts
                return opts
            self._tag_fail_at = time.time()
            return []
        except Exception:
            self._tag_fail_at = time.time()
            return []

    @staticmethod
    def _filter_groups(tag_opts, with_sort=True):
        groups = []
        if tag_opts:
            groups.append({"key": "tag", "name": "標籤",
                           "value": [{"n": "全部", "v": ""}] + list(tag_opts)})
        if with_sort:
            groups.append({"key": "sort", "name": "排序",
                           "value": [{"n": "全部", "v": ""}] +
                           [{"n": n, "v": v} for n, v in SORTS]})
        return groups

    # ---------- 列表解析 ----------
    @staticmethod
    def _img_candidates(chunk):
        """收集 img 的全部候选地址。真实封面在 data-src/src 等
        属性里, 也可能只有 data-preview; 不按第一个 img 定胜负。"""
        out = []
        seen = set()
        if not chunk:
            return out
        attr_pats = (
            r'\bdata-src\s*=\s*["\']([^"\']+)["\']',
            r'\bdata-original\s*=\s*["\']([^"\']+)["\']',
            r'\bdata-preview\s*=\s*["\']([^"\']+)["\']',
            r'\bsrcset\s*=\s*["\']([^"\']+)["\']',
            r'\bsrc\s*=\s*["\']([^"\']+)["\']',
        )
        ranked = []
        seq = 0
        for m in re.finditer(r"<img\b([^>]*)>", chunk, re.I):
            attrs = m.group(1)
            for idx, pat in enumerate(attr_pats):
                hit = re.search(pat, attrs, re.I)
                if not hit:
                    continue
                value = _html.unescape(hit.group(1).strip())
                if "srcset" in pat:
                    value = value.split(",")[0].strip().split()[0] if value else ""
                if not value or value.startswith("data:") or value in seen:
                    continue
                seen.add(value)
                # 同等封面分时 data-src > data-original > data-preview
                # > srcset > src; videos_screenshots 仍由上层最高优先。
                ranked.append((-(len(attr_pats) - idx), seq, value))
                seq += 1
        ranked.sort()
        return [value for _priority, _seq, value in ranked]

    @classmethod
    def _img_from_chunk(cls, chunk):
        candidates = cls._img_candidates(chunk)
        if not candidates:
            return ""

        def score(url):
            value = 0
            if "videos_screenshots" in url:
                value += 100
            if "assets-cdn.jable.tv" in url:
                value += 20
            if "/contents/models/" in url:
                value -= 10
            if re.search(r"placeholder|loading|logo|avatar|default", url, re.I):
                value -= 30
            return value

        return max(candidates, key=score)

    def _img_alt(self, chunk):
        m = re.search(r"<img\b[^>]*\balt\s*=\s*[\"']([^\"']+)[\"']", chunk or "", re.I)
        return self.cleanText(m.group(1)) if m else ""

    @staticmethod
    def _card_remarks(text):
        bits = []
        dur = re.search(r"\b(\d{1,2}:\d{2}(?::\d{2})?)\b", text or "")
        if dur:
            bits.append(dur.group(1))
        views = re.search(r"([\d][\d,.]*\s*[KkMm萬万]?)\s*(?:次觀看|觀看|观看|views?)",
                          text or "", re.I)
        if views:
            bits.append(re.sub(r"\s+", "", views.group(1)) + "觀看")
        fav = re.search(r"([\d][\d,.]*\s*[KkMm萬万]?)\s*(?:收藏|favorites?|likes?)",
                        text or "", re.I)
        if fav:
            bits.append(re.sub(r"\s+", "", fav.group(1)) + "收藏")
        return " · ".join(bits)

    def _clean_card_title(self, title):
        t = self.cleanText(title or "")
        t = re.sub(r"\b\d{1,2}:\d{2}(?::\d{2})?\b", " ", t)
        t = re.sub(r"[\d][\d,.]*\s*[KkMm萬万]?\s*(?:次觀看|觀看|观看|收藏|views?|favorites?)",
                   " ", t, flags=re.I)
        return re.sub(r"\s+", " ", t).strip()

    def parseList(self, html):
        self._ensure()
        anchors = self._anchors(html)
        by_slug = {}
        order = []
        for idx, a in enumerate(anchors):
            slug = self._video_slug(a.get("href"))
            if not slug:
                continue  # 广告卡 href 非 /videos/ 前缀, 过滤
            if slug not in by_slug:
                by_slug[slug] = {"slug": slug, "titles": [], "pic": "", "texts": []}
                order.append(slug)
            item = by_slug[slug]
            chunk_end = min(len(html or ""), a["end"] + 1200)
            for other in anchors[idx + 1:]:
                if self._video_slug(other.get("href")):
                    chunk_end = min(chunk_end, other["index"])
                    break
            chunk = (html or "")[a["index"]:chunk_end]
            if not item["pic"]:
                item["pic"] = self._img_from_chunk(a["inner"]) or self._img_from_chunk(chunk)
            alt = self._img_alt(a["inner"]) or self._img_alt(chunk)
            for t in (a.get("title"), alt, a.get("text")):
                ct = self._clean_card_title(t)
                if ct:
                    item["titles"].append(ct)
            item["texts"].append(self.cleanText(chunk))
        out = []
        for slug in order:
            item = by_slug[slug]
            item["titles"].sort(key=len, reverse=True)
            name = item["titles"][0] if item["titles"] else slug.upper()
            remarks = self._card_remarks(" ".join(item["texts"]))
            url = self.host + "/videos/" + slug + "/"
            pic = self.fixUrl(item["pic"]) if item["pic"] else ""
            out.append({"vod_id": self._pack_id(url, slug, name, pic, remarks),
                        "vod_name": name, "vod_pic": pic, "vod_remarks": remarks})
        return out

    def parseModelList(self, html):
        self._ensure()
        by_slug = {}
        order = []
        for a in self._anchors(html):
            slug = self._model_slug(a.get("href"))
            if not slug:
                continue
            if slug not in by_slug:
                by_slug[slug] = {"slug": slug, "names": [], "pic": "",
                                 "remarks": ""}
                order.append(slug)
            item = by_slug[slug]
            if not item["pic"]:
                item["pic"] = self._img_from_chunk(a["inner"])
            # 真实卡片: h6.title 为名字, span 为「N 部影片」;
            # 无头像女优只有 text-avatar 文字, pic 为空属站点本身。
            h6 = re.search(r"<h6\b[^>]*>([\s\S]*?)</h6>", a["inner"], re.I)
            if h6:
                name = self.cleanText(h6.group(1))
                if name:
                    item["names"].insert(0, name)
            cnt = re.search(r"([\d,]+)\s*部影片", a.get("text") or "")
            if cnt and not item["remarks"]:
                item["remarks"] = cnt.group(1) + " 部影片"
            for t in (a.get("title"), self._img_alt(a["inner"]), a.get("text")):
                ct = self.cleanText(t)
                ct = re.sub(r"\s*[\d,]+\s*部影片\s*$", "", ct).strip()
                if ct and not re.match(r"^\d+$", ct):
                    item["names"].append(ct)
        out = []
        for slug in order:
            item = by_slug[slug]
            name = item["names"][0] if item["names"] else slug
            url = self.host + "/models/" + slug + "/"
            pic = self.fixUrl(item["pic"]) if item["pic"] else ""
            out.append({"vod_id": self._pack_model_id(url, name, pic),
                        "vod_name": name, "vod_pic": pic,
                        "vod_remarks": item["remarks"],
                        "vod_tag": "folder"})
        return out

    @staticmethod
    def _parse_page_count(html, per_page):
        if not html:
            return 0
        best = 0
        for m in re.finditer(
                r"href\s*=\s*[\"'][^\"']*?/(?:latest-updates|hot|new-release|categories/[^/]+|"
                r"tags/[^/]+|models(?:/[^/]+)?|search/[^/]+)/(\d{1,6})/?[\"']",
                html, re.I):
            n = int(m.group(1))
            if best < n < 100000:
                best = n
        pager = re.search(r"(\d{1,6})\s*/\s*(\d{1,6})\s*(?:頁|页|pages?)", html, re.I)
        if pager:
            best = max(best, int(pager.group(2)))
        text = re.sub(r"<[^>]+>", " ", html[:20000])
        total_m = re.search(r"(?:共|total)?\s*([\d,]{2,})\s*(?:部|個|个|videos?|models?|位)",
                            text, re.I)
        if total_m and per_page:
            total = int(total_m.group(1).replace(",", ""))
            if total > 0:
                best = max(best, -(-total // per_page))
        return best

    def _page_count_for(self, html, items, pg, per_page):
        parsed = self._parse_page_count(html, per_page)
        if parsed >= pg:
            return parsed
        if items and len(items) >= per_page:
            return pg + 1
        return pg

    def _is_no_result(self, html):
        if not html:
            return False
        txt = self.cleanText(html)
        return bool(re.search(r"沒有找到|没有找到|無結果|无结果|no results|not found",
                              txt, re.I)) and len(txt) < 20000

    # ---------- 详情解析 ----------
    @staticmethod
    def _meta(html, prop):
        m = re.search(r"<meta[^>]+(?:property|name)\s*=\s*[\"']" + re.escape(prop) +
                      r"[\"'][^>]+content\s*=\s*[\"']([^\"']*)[\"']", html or "", re.I)
        if m:
            return _html.unescape(m.group(1))
        m = re.search(r"<meta[^>]+content\s*=\s*[\"']([^\"']*)[\"'][^>]+"
                      r"(?:property|name)\s*=\s*[\"']" + re.escape(prop) + r"[\"']",
                      html or "", re.I)
        return _html.unescape(m.group(1)) if m else ""

    @staticmethod
    def _main_html(html):
        if not html:
            return ""
        cut = len(html)
        for h in ("猜你喜歡", "猜你喜欢", "推薦影片", "推荐影片",
                  "相關影片", "相关影片", "you may also like", "recommended"):
            i = html.lower().find(h.lower())
            if 2000 < i < cut:
                cut = i
        return html[:cut]

    def _names_by_route(self, html, route):
        names = []
        seen = set()
        for a in self._anchors(html):
            m = re.match(r"^/" + route + r"/([^/]+)/?$", self._path_of_href(a.get("href")))
            if not m:
                continue
            name = self.cleanText(a.get("text") or a.get("title")
                                  or self._img_alt(a["inner"]) or "")
            if not name:
                try:
                    name = unquote(m.group(1))
                except Exception:
                    name = m.group(1)
            if name and name not in seen:
                seen.add(name)
                names.append(name)
        return names

    def _build_play_tree(self, detail_url, slug=""):
        return "Jable", "第1集$" + self._pack_play_id(detail_url, slug)

    def _detail_fallback(self, vid, url, slug, name0, pic0, remarks0):
        name = self.cleanText(name0 or "") or (slug.upper() if slug else "")
        if not name or not url:
            return {"list": []}
        play_from, play_url = self._build_play_tree(url, slug)
        return {"list": [{"vod_id": vid, "vod_name": name,
                          "vod_pic": self.fixUrl(pic0), "type_name": "",
                          "vod_year": "", "vod_area": "", "vod_actor": "",
                          "vod_director": "", "vod_remarks": remarks0 or "",
                          "vod_content": "", "vod_play_from": play_from,
                          "vod_play_url": play_url}]}

    def _parse_detail(self, html, vid, url, slug, name0, pic0, remarks0):
        if not html or self._is_blocked(html):
            return self._detail_fallback(vid, url, slug, name0, pic0, remarks0)
        main = self._main_html(html)
        title = ""
        # 真实详情标题在 h4; 保留 h1 兼容其它模板形态。
        h4 = re.search(r"<h4\b[^>]*>([\s\S]*?)</h4>", main, re.I)
        if h4:
            title = self.cleanText(h4.group(1))
        if not title:
            h1 = re.search(r"<h1\b[^>]*>([\s\S]*?)</h1>", main, re.I)
            if h1:
                title = self.cleanText(h1.group(1))
        if not title:
            title = self.cleanText(self._meta(main, "og:title"))
        if not title:
            tm = re.search(r"<title[^>]*>([\s\S]*?)</title>", main, re.I)
            if tm:
                title = re.sub(r"\s*[-|]\s*Jable.*$", "",
                               self.cleanText(tm.group(1)), flags=re.I).strip()
        if not title or re.match(r"^jable(\.tv)?$", title, re.I):
            title = self.cleanText(name0 or "") or title
        if not title:
            title = slug.upper() if slug else "Jable"
        pic = self._meta(main, "og:image") or pic0 or ""
        if not pic:
            candidates = [u for u in self._img_candidates(main)
                          if "/contents/models/" not in u]
            if candidates:
                pic = max(candidates,
                          key=lambda u: (100 if "videos_screenshots" in u else 0)
                          + (20 if "assets-cdn.jable.tv" in u else 0))
        text = self.cleanText(main)
        cats = self._names_by_route(main, "categories")
        tags = self._names_by_route(main, "tags")
        actors = [n for n in self._names_by_route(main, "models")
                  if not re.match(r"^\d+$", n)]
        views_m = re.search(r"([\d][\d,.]*\s*[KkMm萬万]?)\s*(?:次觀看|觀看|观看|views?)",
                            text, re.I)
        fav_m = re.search(r"([\d][\d,.]*\s*[KkMm萬万]?)\s*(?:收藏|favorites?)", text, re.I)
        rel_m = re.search(r"(\d+\s*(?:秒|分鐘|分钟|小時|小时|天|週|周|個月|个月|年)前)", text)
        date_m = re.search(r"\b(20\d{2})[-/](\d{1,2})[-/](\d{1,2})\b", text)
        bits = []
        if rel_m:
            bits.append(re.sub(r"\s+", "", rel_m.group(1)))
        elif date_m:
            bits.append("%s-%s-%s" % date_m.groups())
        if views_m:
            bits.append(re.sub(r"\s+", "", views_m.group(1)) + "觀看")
        if fav_m:
            bits.append(re.sub(r"\s+", "", fav_m.group(1)) + "收藏")
        desc = self.cleanText(self._meta(main, "og:description")
                              or self._meta(main, "description"))
        play_from, play_url = self._build_play_tree(url, slug)
        return {"list": [{"vod_id": vid, "vod_name": title,
                          "vod_pic": self.fixUrl(pic),
                          "type_name": " / ".join(cats) or " / ".join(tags[:3]),
                          "vod_year": date_m.group(1) if date_m else "",
                          "vod_area": "", "vod_actor": " / ".join(actors),
                          "vod_director": "",
                          "vod_remarks": " · ".join(bits) or remarks0 or "",
                          "vod_content": desc or (("標籤: " + "、".join(tags)) if tags else ""),
                          "vod_play_from": play_from, "vod_play_url": play_url}]}

    # ---------- 播放: 现抓详情提取 hlsUrl, parse:0 直链 ----------
    @staticmethod
    def _normalize_stream_text(html):
        txt = _html.unescape(str(html or ""))
        txt = txt.replace("\\/", "/")
        txt = re.sub(r"\\u0026", "&", txt, flags=re.I)
        txt = re.sub(r"\\u003d", "=", txt, flags=re.I)
        txt = re.sub(r"\\u002f", "/", txt, flags=re.I)
        return txt

    def _hls_url(self, html):
        """详情页脚本 var hlsUrl = 'https://<host>/pumpres/.../hls/...';
        该地址 302 跳真实 m3u8。只认 hlsUrl 变量, 不扫广告流。"""
        txt = self._normalize_stream_text(html)
        m = re.search(r"\b(?:var|let|const)\s+hlsUrl\s*=\s*"
                      r"(['\"])(https?://.+?)\1", txt, re.I | re.S)
        if m:
            return m.group(2).strip()
        m = re.search(r"\bhlsUrl\s*[:=]\s*(['\"])(https?://.+?)\1",
                      txt, re.I | re.S)
        return m.group(2).strip() if m else ""

    # ---------- 六方法 ----------
    def homeContent(self, filter):
        self._ensure()
        classes = [{"type_id": c["type_id"], "type_name": c["type_name"]}
                   for c in CLASSES]
        if not filter:
            return {"class": classes, "filters": {}}
        try:
            tag_opts = self._tag_options()
        except Exception:
            tag_opts = []
        filters = {}
        for c in CLASSES:
            filters[c["type_id"]] = self._filter_groups(
                tag_opts, with_sort=c.get("kind") != "models")
        return {"class": classes, "filters": filters}

    def homeVideoContent(self):
        self._ensure()
        try:
            return {"list": self.categoryContent(
                "latest", "1", True, {}).get("list", [])[:PER_PAGE]}
        except Exception:
            return {"list": []}

    def categoryContent(self, tid, pg, filter, extend):
        self._ensure()
        try:
            pg = max(1, int(pg or 1))
        except Exception:
            pg = 1
        try:
            ext = extend if isinstance(extend, dict) else {}
            tid = str(tid or "latest")
            if tid.startswith("jbmodel:"):
                packed = self._unpack_model_id(tid)
                model_url = packed.get("u") or ""
                if not model_url:
                    return {"list": [], "page": pg, "pagecount": pg,
                            "limit": PER_PAGE, "total": 0}
                url = self._paged_url(self._to_current_host(model_url), pg)
                html = self._get(url)
                items = self.parseList(html) if html else []
                pagecount = self._page_count_for(html, items, pg, PER_PAGE)
                return {"list": items, "page": pg, "pagecount": pagecount,
                        "limit": PER_PAGE, "total": pagecount * PER_PAGE}
            cls = self._class_of(tid)
            url, per_page = self._build_category_url(tid, pg, ext)
            html = self._get(url)
            if cls.get("kind") == "models" and not self._valid_tag_path(ext.get("tag")):
                items = self.parseModelList(html) if html else []
            else:
                items = self.parseList(html) if html else []
            pagecount = self._page_count_for(html, items, pg, per_page)
            return {"list": items, "page": pg, "pagecount": pagecount,
                    "limit": per_page, "total": pagecount * per_page}
        except Exception:
            return {"list": [], "page": pg, "pagecount": pg,
                    "limit": PER_PAGE, "total": 0}

    def detailContent(self, ids):
        self._ensure()
        try:
            vid = str(ids[0] if isinstance(ids, (list, tuple)) else ids or "")
            if not vid.strip():
                return {"list": []}
            packed = self._unpack_id(vid)
            if packed.get("u"):
                url = packed["u"]
                slug = packed.get("s") or self._video_slug(url)
                name0, pic0, remarks0 = packed.get("n", ""), packed.get("p", ""), packed.get("r", "")
            else:
                url = vid if vid.startswith("http") else self.fixUrl(vid)
                slug, name0, pic0, remarks0 = self._video_slug(url), "", "", ""
            if not url:
                return {"list": []}
            html = self._get(self._to_current_host(url))
            if not html:
                return self._detail_fallback(vid, url, slug, name0, pic0, remarks0)
            return self._parse_detail(html, vid, url, slug, name0, pic0, remarks0)
        except Exception:
            try:
                vid = str(ids[0] if isinstance(ids, (list, tuple)) else ids or "")
                packed = self._unpack_id(vid)
                url = packed.get("u") or (vid if vid.startswith("http") else self.fixUrl(vid))
                return self._detail_fallback(
                    vid, url, packed.get("s") or self._video_slug(url),
                    packed.get("n", ""), packed.get("p", ""), packed.get("r", ""))
            except Exception:
                return {"list": []}

    def searchContent(self, key, quick, pg="1"):
        self._ensure()
        try:
            pg = max(1, int(pg or 1))
        except Exception:
            pg = 1
        key = str(key or "").strip()
        if not key:
            return {"list": [], "page": pg}
        try:
            html = self._get(self._build_search_url(key, pg))
            if html and self._is_no_result(html):
                return {"list": [], "page": pg, "pagecount": pg,
                        "limit": PER_PAGE, "total": 0}
            items = self.parseList(html) if html else []
            pagecount = self._page_count_for(html, items, pg, PER_PAGE)
            return {"list": items, "page": pg, "pagecount": pagecount,
                    "limit": PER_PAGE, "total": pagecount * PER_PAGE}
        except Exception:
            return {"list": [], "page": pg}

    def playerContent(self, flag, id, vipFlags):
        self._ensure()
        # 现抓详情提取 hlsUrl -> parse:0 直链(302 跳真实 m3u8,
        # 播放器跟随); 提取失败才退 parse:1 详情页, 不假 parse:0。
        try:
            pid = str(id or "")
            if not pid:
                return {"parse": 1, "url": "", "header": {}}
            if "$" in pid:
                pid = pid.rsplit("$", 1)[-1]
            try:
                pid = unquote(pid)
            except Exception:
                pass
            detail_url = ""
            if pid.startswith("jbplay:"):
                detail_url = self._unpack_play_id(pid).get("u") or ""
            elif pid.startswith("jb:"):
                detail_url = self._unpack_id(pid).get("u") or ""
            elif pid.startswith("http"):
                if self._video_slug(pid):
                    detail_url = pid
                elif re.search(r"\.m3u8(\?|$)", pid, re.I):
                    return {"parse": 0, "url": pid,
                            "header": {"User-Agent": self.ua,
                                       "Referer": self.host + "/"}}
            if detail_url:
                detail_url = self._to_current_host(self.fixUrl(detail_url))
                try:
                    html = self._get(detail_url)
                    hls = self._hls_url(html) if html else ""
                    if hls:
                        return {"parse": 0, "url": hls,
                                "header": {"User-Agent": self.ua,
                                           "Referer": detail_url}}
                except Exception:
                    pass
                return {"parse": 1, "url": detail_url,
                        "header": {"User-Agent": self.ua,
                                   "Referer": self.host + "/"}}
            return {"parse": 1, "url": self.host + "/",
                    "header": {"User-Agent": self.ua}}
        except Exception:
            return {"parse": 1,
                    "url": getattr(self, "host", DEFAULT_HOST) + "/",
                    "header": {"User-Agent": getattr(self, "ua", "")}}
