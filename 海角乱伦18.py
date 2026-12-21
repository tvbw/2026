# 海角乱伦 FongMi 爬虫 v1.1.4（Rocky，2026-12-06）
import base64
import gzip
import hashlib
import html
import json
import re
from urllib.parse import quote, urljoin, urlsplit

from base.spider import Spider as BaseSpider

HOST = "https://b57d7a8eb2ac74.xyz/home"
RAW_PROXY = "https://huangguo-parser.yishengheqiu7679.workers.dev/raw?url="
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
PAGE = 50
SEARCH_PAGE = 20
PIC_RATIO = 1.78
IMG_ALPHA = "ABCD*EFGHIJKLMNOPQRSTUVWX#YZabcdefghijklmnopqrstuvwxyz1234567890"
IMG_IDX = dict((c, i) for i, c in enumerate(IMG_ALPHA))
BLOCK_MSG = "海角接口请求失败，请稍后重试"
NOT_FOUND_MSG = "未找到该帖子"
NO_VIDEO_MSG = "该帖暂无可播放视频"
CLASSES = [
    ("hot7", "热门推荐"),
    ("new3", "最新发布"),
    ("n1288", "伦理之爱"),
    ("n1001", "收费视频"),
    ("n2020", "海角视频"),
    ("n973", "激情时刻"),
]
SORT_FILTER = {"key": "sort", "name": "排序", "init": "3", "value": [{"n": "最新", "v": "3"}, {"n": "热门", "v": "1"}]}


def _dec3(s):
    t = s
    for _ in range(3):
        t = base64.b64decode(t).decode("utf-8", "ignore")
    return t


def _img_decode(txt):
    t = re.sub(r"[^A-Za-z0-9*#]", "", txt or "")
    out = bytearray()
    for i in range(0, len(t), 4):
        q = t[i:i + 4]
        if len(q) < 2:
            break
        o = IMG_IDX.get(q[0], 0)
        r = IMG_IDX.get(q[1], 0)
        s = IMG_IDX.get(q[2], 64) if len(q) > 2 else 64
        c = IMG_IDX.get(q[3], 64) if len(q) > 3 else 64
        out.append(((o << 2) | (r >> 4)) & 255)
        if s != 64:
            out.append((((r & 15) << 4) | (s >> 2)) & 255)
        if c != 64:
            out.append((((s & 3) << 6) | c) & 255)
    inner = bytes(out)
    m = re.match(rb"data:([^;,]+);base64,(.*)$", inner, re.S)
    if not m:
        return None, None
    try:
        return m.group(1).decode("utf-8", "ignore"), base64.b64decode(m.group(2))
    except Exception:
        return None, None


def _b64u(s):
    return base64.urlsafe_b64encode(s.encode("utf-8")).decode("utf-8")


def _ub64u(s):
    s = s or ""
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4)).decode("utf-8", "ignore")


def _abs(base, ref):
    if not ref:
        return ref
    if ref.startswith("http://") or ref.startswith("https://"):
        return ref
    return urljoin(base, ref)


def _clean_name(value):
    return str(value or "").replace("$", "＄").replace("#", "＃").strip()


def _clean_text(raw):
    txt = re.sub(r"<[^>]+>", "", raw or "")
    txt = html.unescape(txt)
    txt = txt.replace("\r", "\n")
    txt = re.sub(r"[ \t\xa0]+", " ", txt)
    txt = re.sub(r"\n\s*\n+", "\n", txt)
    return txt.strip()


def _banned(line):
    text = str(line or "")
    if "导演" in text or "已为您解析汇聚" in text:
        return True
    return bool(re.search(r"共\s*\d+\s*(集|首|部|个|条|话|片段)", text))


def _fold(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _summary_field(text):
    value = _fold(text).replace("导演", "")
    if _banned(value):
        return ""
    return _fold(value)


def _clean_desc(text):
    kept = []
    for line in str(text or "").splitlines():
        folded = _fold(line)
        if not folded or _banned(folded):
            continue
        kept.append(folded)
    body = _fold(" ".join(kept))
    if _banned(body):
        return ""
    return body


def _structured_body(title, cat, source, code, related):
    parts = []
    for label, value in (("标题：", title), ("分类：", cat), ("片源：", source), ("编号：", code)):
        clean = _summary_field(value)
        if clean:
            parts.append(label + clean)
    names = []
    for name in related or []:
        clean = _summary_field(name)
        if clean and clean not in names:
            names.append(clean)
        if len(names) >= 6:
            break
    if names:
        parts.append("相关推荐：" + "、".join(names))
    while parts:
        line = " · ".join(parts)
        if not _banned(line):
            return line
        parts = parts[:-1]
    return ""


def _summary_body(desc, title, cat, source, code, related):
    body = _clean_desc(desc)
    if body and not _banned(body):
        return body
    return _structured_body(title, cat, source, code, related)


def _brand_block(host):
    return "\n".join([
        "🦋 蝴蝶影视交流群: @tvshare23",
        "当前主站: " + host,
        "━" * 28,
    ])


def _remarks(node, hot, paid):
    meta = node or ""
    if hot:
        meta = ("热门 · " + meta) if meta else "热门"
    if paid:
        meta = (meta + " · 付费") if meta else "付费"
    if meta:
        return "蝴蝶影视 | " + meta
    return "蝴蝶影视"


def _page_result(items, page, pagecount, limit, total):
    if not items:
        return {"list": [], "page": page, "pagecount": 1, "limit": limit, "total": 0}
    return {"list": items, "page": page, "pagecount": max(1, pagecount), "limit": limit, "total": total}


class Spider(BaseSpider):
    def __init__(self):
        try:
            super().__init__()
        except Exception:
            pass
        self.token = ""
        self.uid = ""
        self.host = HOST
        self._imgcache = {}
        self._keycache = {}

    def init(self, extend=""):
        self.token = ""
        self.uid = ""
        self.host = HOST
        self._imgcache = {}
        self._keycache = {}
        cfg = extend
        if isinstance(cfg, str) and cfg:
            try:
                cfg = json.loads(cfg)
            except Exception:
                cfg = None
        if isinstance(cfg, dict):
            if cfg.get("token"):
                self.token = "%s" % cfg["token"]
            uid = cfg.get("user_id") or cfg.get("uid") or cfg.get("userId")
            if uid:
                self.uid = "%s" % uid
            if cfg.get("host"):
                self.host = ("%s" % cfg["host"]).rstrip("/")
        return None

    def _fetch(self, url, method="GET", body=None, headers=None, binary=False):
        h = {"User-Agent": UA}
        if headers:
            h.update(headers)
        data = None
        if body is not None:
            data = json.dumps(body)
            h["Content-Type"] = "application/json"
        last = None
        target = url
        if method == "GET" and urlsplit(url).netloc == urlsplit(self.host).netloc:
            target = RAW_PROXY + quote(url, safe="")
        for _attempt in range(3):
            try:
                result = self.net.req(target, {
                    "method": method,
                    "headers": h,
                    "data": data,
                    "timeout": 8000,
                    "buffer": 3,
                })
                if not isinstance(result, dict) or result.get("error"):
                    raise RuntimeError(BLOCK_MSG)
                code = int(result.get("code") or 0)
                if code < 200 or code >= 300:
                    raise RuntimeError(BLOCK_MSG)
                raw = result.get("content") or b""
                if isinstance(raw, str):
                    raw = raw.encode("utf-8", "ignore")
                if raw[:2] == b"\x1f\x8b":
                    try:
                        raw = gzip.decompress(raw)
                    except Exception:
                        pass
                if binary:
                    return raw
                return raw.decode("utf-8", "ignore")
            except Exception as exc:
                last = exc
        raise RuntimeError(str(last) if last else BLOCK_MSG)

    def _api(self, path, params=None, method="GET", body=None, headers=None):
        url = self.host + "/api" + path
        if params:
            url = url + "?" + "&".join("%s=%s" % (quote(str(k), safe=""), quote(str(v), safe="")) for k, v in params.items())
        txt = self._fetch(url, method=method, body=body, headers=headers)
        try:
            j = json.loads(txt)
        except Exception:
            raise RuntimeError(BLOCK_MSG)
        if not isinstance(j, dict):
            raise RuntimeError(BLOCK_MSG)
        message = str(j.get("message") or "")
        if j.get("success") is False:
            if "主题不存在" in message:
                raise ValueError(NOT_FOUND_MSG)
            raise RuntimeError(message or BLOCK_MSG)
        data = j.get("data")
        if isinstance(data, str) and j.get("isEncrypted"):
            try:
                data = json.loads(_dec3(data))
            except Exception:
                raise RuntimeError(BLOCK_MSG)
        return data

    def _pic(self, remote):
        if not remote:
            return ""
        return self.proxyUrl({"img": remote})

    def _card(self, item):
        pic = ""
        for a in item.get("attachments") or []:
            if a.get("category") == "images" and a.get("remoteUrl"):
                pic = self._pic(a["remoteUrl"])
                break
        node = item.get("node") or {}
        paid = item.get("money_type") == 2
        return {
            "vod_id": "vod/%s" % item.get("topicId"),
            "vod_name": item.get("title") or "",
            "vod_pic": pic,
            "vod_remarks": _remarks(node.get("name") or "", bool(item.get("is_hot")), paid),
            "style": {"type": "rect", "ratio": PIC_RATIO},
        }

    def _topic_list(self, params, pg):
        p = dict(params)
        p["page"] = pg
        p["limit"] = PAGE
        data = self._api("/topic/node/topics", params=p)
        if not isinstance(data, dict):
            raise RuntimeError(BLOCK_MSG)
        results = data.get("results") or []
        info = data.get("page") or {}
        total = int(info.get("total") or 0)
        cards = [self._card(r) for r in results if r.get("hasVideo")]
        return cards, total, len(results)

    def _paged(self, cards, pg, total, raw_count):
        if total > 0:
            pagecount = (total + PAGE - 1) // PAGE
        elif raw_count >= PAGE:
            pagecount = pg + 1
        else:
            pagecount = pg
        return _page_result(cards, pg, pagecount, PAGE, total)

    def _content(self, d, topic_id):
        intro = _clean_text(d.get("content") or "")
        node = d.get("node") or {}
        doors = [x for x in (d.get("doors") or []) if isinstance(x, dict) and x.get("title")]
        related = [str(x.get("title")) for x in doors[:6]]
        body = _summary_body(intro, d.get("title") or "", node.get("name") or "", "🦋 蝴蝶专线", "%s" % topic_id, related)
        content = _brand_block(self.host)
        if body:
            content = content + "\n" + body
        return content

    def _episodes(self, d, topic_id):
        eps = []
        for a in d.get("attachments") or []:
            if a.get("category") != "video":
                continue
            url = a.get("remoteUrl") or ""
            if url:
                name = "试看" if "preview" in url else "正片"
                eps.append("%s$p|%s" % (_clean_name(name), _b64u(url)))
        if self.token:
            for a in d.get("attachments") or []:
                if a.get("category") != "video" or not a.get("id"):
                    continue
                eps.append("%s$f|%s|%s" % (_clean_name("完整版"), topic_id, a.get("id")))
        for x in (d.get("doors") or []):
            if not isinstance(x, dict) or not x.get("id") or not x.get("dest_valid"):
                continue
            title = _clean_name(x.get("title") or "")
            if title:
                eps.append("%s$t|%s" % (_clean_name("相关：" + title), x.get("id")))
        return eps

    def _detail(self, raw_id):
        tid = str(raw_id or "").replace("vod/", "", 1).strip()
        if not tid:
            raise ValueError(NOT_FOUND_MSG)
        d = self._api("/topic/%s" % tid)
        if not isinstance(d, dict):
            raise RuntimeError(BLOCK_MSG)
        topic_id = d.get("topicId") or tid
        node = d.get("node") or {}
        sale = d.get("sale") or {}
        pic = ""
        for a in d.get("attachments") or []:
            if a.get("category") == "images" and a.get("remoteUrl") and not pic:
                pic = self._pic(a["remoteUrl"])
        eps = self._episodes(d, topic_id)
        if not eps:
            raise ValueError(NO_VIDEO_MSG)
        vod = {
            "vod_id": "vod/%s" % topic_id,
            "vod_name": d.get("title") or "海角帖子",
            "vod_pic": pic,
            "vod_bg": pic,
            "vod_background": pic,
            "vod_banner": pic,
            "vod_actor": "🦋 TG群: @tvshare23",
            "vod_director": "🦋 蝴蝶影视",
            "vod_remarks": _remarks(node.get("name") or "", bool(d.get("is_hot")), bool(sale)),
            "vod_content": self._content(d, topic_id),
            "vod_play_from": "蝴蝶专线",
            "vod_play_url": "#".join(eps),
        }
        if node.get("name"):
            vod["type_name"] = node.get("name")
        return vod

    def _attachment(self, topic_id, att_id):
        if not self.token:
            return ""
        headers = {
            "x-user-token": self.token,
            "x-user-id": self.uid,
            "X-HJ-Internal": "1",
            "pcver": "2",
        }
        try:
            att = int(att_id)
        except Exception:
            return ""
        body = {"id": att, "resource_id": 2174028, "resource_type": "topic", "line": "normal1"}
        txt = self._fetch(self.host + "/api/attachment", method="POST", body=body, headers=headers)
        j = json.loads(txt)
        data = j.get("data") if isinstance(j, dict) else None
        if isinstance(data, str):
            try:
                data = json.loads(_dec3(data))
            except Exception:
                data = None
        if isinstance(data, dict):
            return data.get("remoteUrl") or ""
        return ""

    def _play_result(self, remote):
        header = {"User-Agent": UA, "Referer": self.host + "/", "Origin": self.host}
        suffix = urlsplit(remote).path.lower()
        if suffix.endswith(".m3u8"):
            url = self.proxyUrl({"m": "pl", "u": _b64u(remote)})
            return {"parse": 0, "playUrl": "", "url": url, "header": header, "format": "hls"}
        result = {"parse": 0, "playUrl": "", "url": remote, "header": header}
        if not suffix.endswith((".mp4", ".flv", ".ts")):
            result["format"] = "hls"
        return result

    def _real_key(self, pl_url, key_url):
        key = self._fetch(key_url, binary=True)
        if not key:
            return None
        secret_url = re.sub(r"\.m3u8(\?.*)?$", ".jpg", pl_url)
        txt = self._fetch(secret_url)
        try:
            secret = base64.b64decode(re.sub(r"\s+", "", txt or ""))
        except Exception:
            return None
        if len(secret) < 16 or len(key) < 16:
            return None
        return bytes(key[i] ^ secret[i % 16] for i in range(16))

    def _proxy_playlist(self, url):
        txt = self._fetch(url)
        if "#EXT-X-STREAM-INF" in txt:
            out = []
            for line in txt.splitlines():
                s = line.strip()
                if s and not s.startswith("#"):
                    out.append(self.proxyUrl({"m": "pl", "u": _b64u(_abs(url, s))}))
                else:
                    out.append(line)
            return [200, "application/vnd.apple.mpegurl", "\n".join(out)]
        kid = hashlib.md5(url.encode("utf-8")).hexdigest()[:16]
        out = []
        for line in txt.splitlines():
            s = line.strip()
            if s.startswith("#EXT-X-KEY:") and "URI=" in s:
                m = re.search(r'URI="([^"]+)"', s)
                if m:
                    key_url = _abs(url, m.group(1))
                    try:
                        real = self._real_key(url, key_url)
                    except Exception:
                        real = None
                    if real:
                        self._keycache[kid] = real
                        key_proxy = self.proxyUrl({"m": "key", "k": kid, "u": _b64u(url)})
                        s = s[:m.start(1)] + key_proxy + s[m.end(1):]
                    else:
                        s = s[:m.start(1)] + key_url + s[m.end(1):]
                out.append(s)
            elif s and not s.startswith("#"):
                out.append(_abs(url, s))
            else:
                out.append(line)
        return [200, "application/vnd.apple.mpegurl", "\n".join(out)]

    def _proxy_key(self, param):
        kid = param.get("k") or ""
        if kid in self._keycache:
            return [200, "application/octet-stream", self._keycache[kid]]
        u = param.get("u") or ""
        if u:
            try:
                url = _ub64u(u)
                txt = self._fetch(url)
                m = re.search(r'URI="([^"]+)"', txt)
                if m:
                    real = self._real_key(url, _abs(url, m.group(1)))
                    if real:
                        if kid:
                            self._keycache[kid] = real
                        return [200, "application/octet-stream", real]
            except Exception:
                pass
        return [404, "text/plain", ""]

    def _proxy_img(self, remote):
        if remote in self._imgcache:
            return [200, self._imgcache[remote][0], self._imgcache[remote][1]]
        txt = self._fetch(remote)
        mime, data = _img_decode(txt)
        if not data:
            return [502, "text/plain", ""]
        if len(data) > 20 * 1024 * 1024:
            return [502, "text/plain", ""]
        if data[:3] == b"\xff\xd8\xff":
            mime = "image/jpeg"
        elif data[:8] == b"\x89PNG\r\n\x1a\n":
            mime = "image/png"
        elif data[:6] in (b"GIF87a", b"GIF89a"):
            mime = "image/gif"
        else:
            return [502, "text/plain", ""]
        if len(self._imgcache) > 16:
            self._imgcache.pop(next(iter(self._imgcache)))
        self._imgcache[remote] = (mime or "image/jpeg", data)
        return [200, mime or "image/jpeg", data]

    def homeContent(self, filter):
        classes = [{"type_id": tid, "type_name": name} for tid, name in CLASSES]
        result = {"class": classes}
        if filter:
            filters = {}
            for tid, _name in CLASSES:
                if tid.startswith("n") and tid[1:].isdigit():
                    filters[tid] = [dict(SORT_FILTER)]
            result["filters"] = filters
        return result

    def homeVideoContent(self):
        try:
            cards, _total, _raw = self._topic_list({"type": 7}, 1)
            return {"list": cards}
        except Exception:
            return {"list": [], "msg": BLOCK_MSG}

    def categoryContent(self, tid, pg, filter, extend):
        try:
            pg = int(pg)
        except Exception:
            pg = 1
        if pg < 1:
            pg = 1
        sort = "3"
        if isinstance(extend, dict) and extend.get("sort"):
            sort = "%s" % extend["sort"]
        try:
            if tid == "hot7":
                cards, total, raw_count = self._topic_list({"type": 7}, pg)
            elif tid == "new3":
                cards, total, raw_count = self._topic_list({"type": 3}, pg)
            elif str(tid or "").startswith("n") and str(tid)[1:].isdigit():
                cards, total, raw_count = self._topic_list({"type": int(sort), "nodeId": int(str(tid)[1:])}, pg)
            else:
                return _page_result([], pg, 1, PAGE, 0)
        except Exception:
            result = _page_result([], pg, 1, PAGE, 0)
            result["msg"] = BLOCK_MSG
            return result
        return self._paged(cards, pg, total, raw_count)

    def searchContent(self, key, quick, pg="1"):
        try:
            pg = int(pg)
        except Exception:
            pg = 1
        if pg < 1:
            pg = 1
        keyword = str(key or "").strip()
        if not keyword:
            return _page_result([], pg, 1, SEARCH_PAGE, 0)
        try:
            data = self._api("/topic/search", params={"keyword": keyword, "page": pg})
        except Exception:
            result = _page_result([], pg, 1, SEARCH_PAGE, 0)
            result["msg"] = BLOCK_MSG
            return result
        results = data if isinstance(data, list) else []
        cards = [self._card(r) for r in results if r.get("hasVideo")]
        if len(results) >= SEARCH_PAGE:
            pagecount = pg + 1
        elif results:
            pagecount = pg
        else:
            pagecount = 1
        return _page_result(cards, pg, pagecount, SEARCH_PAGE, 0)

    def detailContent(self, ids):
        vod_ids = [str(item) for item in (ids or [])]
        if not vod_ids:
            return {"list": []}
        vods = []
        try:
            for vod_id in vod_ids:
                vods.append(self._detail(vod_id))
        except Exception as exc:
            return {"list": [], "msg": str(exc)}
        return {"list": vods}

    def playerContent(self, flag, id, vipFlags):
        value = str(id or "")
        try:
            if value.startswith("p|"):
                remote = _ub64u(value[2:])
                if remote:
                    return self._play_result(remote)
                return {"parse": 0, "playUrl": "", "url": "", "msg": "播放地址无效"}
            if value.startswith("f|"):
                parts = value.split("|")
                remote = ""
                if len(parts) >= 3:
                    remote = self._attachment(parts[1], parts[2])
                if remote:
                    return self._play_result(remote)
                return {"parse": 0, "playUrl": "", "url": "", "msg": "取完整版失败：token 无效、已过期或该帖无完整版地址"}
            if value.startswith("t|"):
                topic = value[2:]
                try:
                    d = self._api("/topic/%s" % topic)
                except ValueError:
                    return {"parse": 0, "playUrl": "", "url": "", "msg": "相关帖不存在"}
                except Exception:
                    return {"parse": 0, "playUrl": "", "url": "", "msg": BLOCK_MSG}
                if isinstance(d, dict):
                    for a in d.get("attachments") or []:
                        if a.get("category") == "video" and a.get("remoteUrl"):
                            return self._play_result(a["remoteUrl"])
                return {"parse": 0, "playUrl": "", "url": "", "msg": "相关帖无试看地址"}
        except Exception:
            return {"parse": 0, "playUrl": "", "url": "", "msg": BLOCK_MSG}
        return {"parse": 0, "playUrl": "", "url": "", "msg": "未知播放标识"}

    def isVideoFormat(self, url):
        text = str(url or "")
        if "m=pl" in text:
            return True
        suffix = urlsplit(text).path.lower()
        return suffix.endswith((".m3u8", ".mp4"))

    def manualVideoCheck(self):
        return False

    def liveContent(self, url=""):
        return ""

    def action(self, action):
        return {"msg": "ok"}

    def destroy(self):
        self._imgcache = {}
        self._keycache = {}
        return None

    def proxy(self, params):
        params = params or {}
        try:
            if params.get("img"):
                return self._proxy_img(params["img"])
            m = params.get("m") or ""
            if m == "pl":
                return self._proxy_playlist(_ub64u(params.get("u") or ""))
            if m == "key":
                return self._proxy_key(params)
        except Exception:
            return [502, "text/plain", ""]
        return [404, "text/plain", ""]
