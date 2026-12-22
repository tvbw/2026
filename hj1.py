# 海角社区 FongMi 爬虫 v1.1.5（Rocky，2026-12-15；修复线缆压缩未解压致全空）
import base64
import gzip
import hashlib
import html as html_lib
import json
import re
import time
import zlib
from urllib.parse import quote, urljoin, urlsplit

from base.spider import Spider as BaseSpider

DEFAULT_HOST = "https://hjsqn.com"
RAW_PROXY = "https://huangguo-parser.yishengheqiu7679.workers.dev/raw?url="
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36"
PAGE_SIZE = 15
SEARCH_PAGE_SIZE = 20
PIC_RATIO = 0.75
MAX_PROXY_BYTES = 20 * 1024 * 1024
RETRIES = 2
IMAGE_KEY = b"f5d965df75336270"
IMAGE_IV = b"97b60394abc2fbe1"
RECOMMEND_KEY = b"2acf7e91e9864673"
RECOMMEND_IV = b"1c29882d3ddfcfd6"
BLOCK_MSG = "海角社区暂时无法访问，请稍后再试"
NOT_FOUND_MSG = "未找到该帖子"
NO_VIDEO_MSG = "该帖暂无可播放视频"
CLASSES = [
    ("/", "全部更新"),
    ("/category/hjyc/", "海角原创"),
    ("/category/hjll/", "海角乱伦"),
    ("/category/hjcg/", "海角吃瓜"),
    ("/category/hjth/", "海角探花"),
    ("/category/hjwh/", "海角网黄"),
]
_AES_SBOX = (
    0x63,0x7c,0x77,0x7b,0xf2,0x6b,0x6f,0xc5,0x30,0x01,0x67,0x2b,0xfe,0xd7,0xab,0x76,
    0xca,0x82,0xc9,0x7d,0xfa,0x59,0x47,0xf0,0xad,0xd4,0xa2,0xaf,0x9c,0xa4,0x72,0xc0,
    0xb7,0xfd,0x93,0x26,0x36,0x3f,0xf7,0xcc,0x34,0xa5,0xe5,0xf1,0x71,0xd8,0x31,0x15,
    0x04,0xc7,0x23,0xc3,0x18,0x96,0x05,0x9a,0x07,0x12,0x80,0xe2,0xeb,0x27,0xb2,0x75,
    0x09,0x83,0x2c,0x1a,0x1b,0x6e,0x5a,0xa0,0x52,0x3b,0xd6,0xb3,0x29,0xe3,0x2f,0x84,
    0x53,0xd1,0x00,0xed,0x20,0xfc,0xb1,0x5b,0x6a,0xcb,0xbe,0x39,0x4a,0x4c,0x58,0xcf,
    0xd0,0xef,0xaa,0xfb,0x43,0x4d,0x33,0x85,0x45,0xf9,0x02,0x7f,0x50,0x3c,0x9f,0xa8,
    0x51,0xa3,0x40,0x8f,0x92,0x9d,0x38,0xf5,0xbc,0xb6,0xda,0x21,0x10,0xff,0xf3,0xd2,
    0xcd,0x0c,0x13,0xec,0x5f,0x97,0x44,0x17,0xc4,0xa7,0x7e,0x3d,0x64,0x5d,0x19,0x73,
    0x60,0x81,0x4f,0xdc,0x22,0x2a,0x90,0x88,0x46,0xee,0xb8,0x14,0xde,0x5e,0x0b,0xdb,
    0xe0,0x32,0x3a,0x0a,0x49,0x06,0x24,0x5c,0xc2,0xd3,0xac,0x62,0x91,0x95,0xe4,0x79,
    0xe7,0xc8,0x37,0x6d,0x8d,0xd5,0x4e,0xa9,0x6c,0x56,0xf4,0xea,0x65,0x7a,0xae,0x08,
    0xba,0x78,0x25,0x2e,0x1c,0xa6,0xb4,0xc6,0xe8,0xdd,0x74,0x1f,0x4b,0xbd,0x8b,0x8a,
    0x70,0x3e,0xb5,0x66,0x48,0x03,0xf6,0x0e,0x61,0x35,0x57,0xb9,0x86,0xc1,0x1d,0x9e,
    0xe1,0xf8,0x98,0x11,0x69,0xd9,0x8e,0x94,0x9b,0x1e,0x87,0xe9,0xce,0x55,0x28,0xdf,
    0x8c,0xa1,0x89,0x0d,0xbf,0xe6,0x42,0x68,0x41,0x99,0x2d,0x0f,0xb0,0x54,0xbb,0x16
)
_AES_INV_SBOX = [0] * 256
for _i, _v in enumerate(_AES_SBOX):
    _AES_INV_SBOX[_v] = _i
_AES_INV_SBOX = tuple(_AES_INV_SBOX)
_AES_RCON = (0x01,0x02,0x04,0x08,0x10,0x20,0x40,0x80,0x1b,0x36)


def _wire_decompress(body, headers=None):
    # AVBox buffer=3 返回线缆原始字节，Content-Encoding 没自动解；按头/魔数解 gzip/deflate/br
    if not body:
        return body
    enc = ""
    if headers:
        try:
            for _k, _v in headers.items():
                if str(_k).lower() == "content-encoding":
                    enc = str(_v or "").lower()
                    break
        except Exception:
            enc = ""
    tokens = set(x.strip() for x in enc.replace(";", ",").split(",") if x.strip())
    if "gzip" in tokens or body[:2] == b"\x1f\x8b":
        try:
            return gzip.decompress(body)
        except Exception:
            pass
    if "deflate" in tokens:
        try:
            return zlib.decompress(body)
        except Exception:
            try:
                return zlib.decompress(body, -zlib.MAX_WBITS)
            except Exception:
                pass
    if "br" in tokens:
        try:
            import brotli
            return brotli.decompress(body)
        except Exception:
            pass
    return body


def _aes_xtime(a):
    return (((a << 1) ^ 0x1b) & 0xff) if (a & 0x80) else ((a << 1) & 0xff)


def _aes_gmul(a, b):
    p = 0
    while b:
        if b & 1:
            p ^= a
        a = _aes_xtime(a)
        b >>= 1
    return p


_AES_M09 = tuple(_aes_gmul(i, 0x09) for i in range(256))
_AES_M0B = tuple(_aes_gmul(i, 0x0b) for i in range(256))
_AES_M0D = tuple(_aes_gmul(i, 0x0d) for i in range(256))
_AES_M0E = tuple(_aes_gmul(i, 0x0e) for i in range(256))


def _aes_expand_key(key):
    ek = list(key)
    for i in range(10):
        t = ek[-4:]
        t = t[1:] + t[:1]
        t = [_AES_SBOX[b] for b in t]
        t[0] ^= _AES_RCON[i]
        for _j in range(4):
            t = [t[k] ^ ek[-16+k] for k in range(4)]
            ek += t
    return [ek[i:i+16] for i in range(0, 176, 16)]


def _aes_decrypt_block(blk, rk):
    s = [a ^ b for a, b in zip(blk, rk[10])]
    for r in range(9, 0, -1):
        s = [s[0],s[13],s[10],s[7],s[4],s[1],s[14],s[11],s[8],s[5],s[2],s[15],s[12],s[9],s[6],s[3]]
        s = [_AES_INV_SBOX[b] for b in s]
        s = [a ^ b for a, b in zip(s, rk[r])]
        o = [0] * 16
        for c in range(4):
            a0, a1, a2, a3 = s[c*4], s[c*4+1], s[c*4+2], s[c*4+3]
            o[c*4]   = _AES_M0E[a0] ^ _AES_M0B[a1] ^ _AES_M0D[a2] ^ _AES_M09[a3]
            o[c*4+1] = _AES_M09[a0] ^ _AES_M0E[a1] ^ _AES_M0B[a2] ^ _AES_M0D[a3]
            o[c*4+2] = _AES_M0D[a0] ^ _AES_M09[a1] ^ _AES_M0E[a2] ^ _AES_M0B[a3]
            o[c*4+3] = _AES_M0B[a0] ^ _AES_M0D[a1] ^ _AES_M09[a2] ^ _AES_M0E[a3]
        s = o
    s = [s[0],s[13],s[10],s[7],s[4],s[1],s[14],s[11],s[8],s[5],s[2],s[15],s[12],s[9],s[6],s[3]]
    s = [_AES_INV_SBOX[b] for b in s]
    return bytes(a ^ b for a, b in zip(s, rk[0]))


class FastAesCbc(object):
    def __init__(self, key, iv):
        self.rk = _aes_expand_key(key)
        self.iv = bytes(iv)

    def decrypt(self, data):
        out = bytearray()
        prev = self.iv
        for i in range(0, len(data) - 15, 16):
            blk = _aes_decrypt_block(data[i:i+16], self.rk)
            out += bytes(a ^ b for a, b in zip(blk, prev))
            prev = data[i:i+16]
        if not out:
            return b""
        pad = out[-1]
        if 1 <= pad <= 16 and bytes(out[-pad:]) == bytes([pad]) * pad:
            del out[-pad:]
        return bytes(out)


_crypto = None


def _get_crypto():
    global _crypto
    if _crypto is not None:
        return _crypto
    try:
        from java import jclass
        _crypto = jclass("com.github.catvod.utils.Crypto")
    except Exception:
        _crypto = False
    return _crypto


def _aes_cbc_decrypt(data, key, iv):
    crypto = _get_crypto()
    if crypto:
        try:
            key_text = key.decode("ascii") if isinstance(key, (bytes, bytearray)) else str(key)
            iv_text = iv.decode("ascii") if isinstance(iv, (bytes, bytearray)) else str(iv)
            res = crypto.aes("AES/CBC", False, base64.b64encode(data).decode("ascii"), True, key_text, iv_text, True)
            res_text = str(res or "")
            if res_text and not res_text.startswith("String:"):
                return base64.b64decode(res_text)
        except Exception:
            pass
    return FastAesCbc(key, iv).decrypt(data)


_COUNT_RE = re.compile(r"共\s*\d+\s*(集|首|部|个|条|话|片段)")


def _banned(line):
    return "导演" in line or "已为您解析汇聚" in line or bool(_COUNT_RE.search(line))


def _fold(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _summary_field(text):
    value = _fold(text).replace("导演", "")
    if _banned(value):
        value = ""
    return _fold(value)


def _clean_desc(text):
    kept = []
    for line in str(text or "").splitlines():
        folded = _fold(line)
        if not folded or _banned(folded):
            continue
        kept.append(folded)
    joined = _fold(" ".join(kept))
    if _banned(joined):
        return ""
    return joined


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
    line = " · ".join(parts)
    if _banned(line):
        return ""
    return line


def _summary_body(desc, title, cat, source, code, related):
    body = _clean_desc(desc)
    if body:
        return body
    return _structured_body(title, cat, source, code, related)


def _brand_block(host):
    return "\n".join([
        "🦋 蝴蝶影视交流群: @tvshare23",
        "当前主站: " + host,
        "━" * 28,
    ])


def format_remarks(meta=""):
    clean = _fold(meta)
    if clean:
        return "蝴蝶影视 | " + clean
    return "蝴蝶影视"


def _text_of(raw):
    text = re.sub(r"<[^>]+>", " ", str(raw or ""))
    text = html_lib.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _is_standard_image(data):
    if not data:
        return False
    if data.startswith(b"\x89PNG\r\n\x1a\n") or data.startswith(b"GIF8") or data.startswith(b"\xff\xd8\xff"):
        return True
    return data.startswith(b"RIFF") and len(data) >= 12 and data[8:12] == b"WEBP"


def _image_mime(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"GIF8"):
        return "image/gif"
    if data.startswith(b"RIFF") and len(data) >= 12 and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


def _page_result(items, page, pagecount, limit, total, msg=""):
    if not items:
        result = {"list": [], "page": page, "pagecount": 1, "limit": limit, "total": 0}
        if msg:
            result["msg"] = msg
        return result
    return {"list": items, "page": page, "pagecount": max(1, pagecount), "limit": limit, "total": total}


class Spider(BaseSpider):
    def __init__(self):
        try:
            super().__init__()
        except Exception:
            pass
        self.host = DEFAULT_HOST
        self.cover_cache = {}
        self.recommend_cache = {}
        self.recommend_cache_at = 0.0
        self._aes_image = None
        self._aes_recommend = None

    def init(self, extend=""):
        self.host = DEFAULT_HOST
        self.cover_cache = {}
        self.recommend_cache = {}
        self.recommend_cache_at = 0.0
        self._aes_image = None
        self._aes_recommend = None
        data = {}
        if isinstance(extend, dict):
            data = extend
        elif isinstance(extend, str) and extend.strip().startswith("{"):
            try:
                parsed = json.loads(extend)
                if isinstance(parsed, dict):
                    data = parsed
            except Exception:
                data = {}
        host = str(data.get("host") or "").strip()
        if host.startswith("http"):
            self.host = host.rstrip("/")
        return None

    def _headers(self, referer=""):
        return {
            "User-Agent": UA,
            "Referer": referer or (self.host + "/"),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Accept-Encoding": "identity",
        }

    def _req(self, url, method="GET", headers=None, data=None, via_raw=None):
        same_host = urlsplit(url).netloc == urlsplit(self.host).netloc
        if via_raw is None:
            via_raw = method == "GET" and same_host
        use_raw = bool(via_raw) and method == "GET" and same_host
        current = RAW_PROXY + quote(url, safe="") if use_raw else url
        for hop in range(6):
            result = self.net.req(current, {
                "method": method,
                "headers": headers or self._headers(),
                "data": data,
                "timeout": 12000,
                "buffer": 3,
                "redirect": 0,
            })
            if not isinstance(result, dict) or result.get("error"):
                raise RuntimeError("请求失败: " + current)
            code = int(result.get("code") or 0)
            resp_headers = result.get("headers") or {}
            location = ""
            for key in resp_headers:
                if str(key).lower() == "location":
                    location = str(resp_headers[key] or "")
                    break
            if not use_raw and code in (301, 302, 303, 307, 308) and location:
                current = urljoin(current, location)
                if code == 303:
                    method = "GET"
                    data = None
                continue
            body = result.get("content") or b""
            if isinstance(body, str):
                body = body.encode("utf-8", "ignore")
            body = _wire_decompress(body, resp_headers)
            return code, body, url if use_raw else current
        raise RuntimeError("请求失败（重定向过多）: " + url)

    def _fetch(self, url, referer="", method="GET", data=None, extra_headers=None, via_raw=None):
        headers = self._headers(referer)
        if extra_headers:
            headers.update(extra_headers)
        same_host_get = method == "GET" and urlsplit(url).netloc == urlsplit(self.host).netloc
        if via_raw is not None:
            routes = [bool(via_raw)]
        elif same_host_get:
            # 先走原来的反代；反代在某些网络上会超时/报错/返回空，再直连兜底，最后回反代
            routes = [True, False, True][: RETRIES + 1]
        else:
            routes = [False] * (RETRIES + 1)
        last_error = None
        for attempt, route_raw in enumerate(routes):
            try:
                code, body, final_url = self._req(url, method=method, headers=headers, data=data, via_raw=route_raw)
                if code in (429, 451) and attempt < len(routes) - 1:
                    continue
                return code, body, final_url
            except Exception as exc:
                last_error = exc
        raise RuntimeError(str(last_error) if last_error else "请求失败: " + url)

    def _get_text(self, url, referer="", via_raw=None):
        code, body, final_url = self._fetch(url, referer=referer, via_raw=via_raw)
        if via_raw is None and (code < 200 or code >= 300 or not body):
            # 反代返回错误码或空响应时直连再试一次
            try:
                code2, body2, final2 = self._fetch(url, referer=referer, via_raw=False)
                if 200 <= code2 < 300 and body2:
                    code, body, final_url = code2, body2, final2
            except Exception:
                pass
        if code < 200 or code >= 300:
            return code, "", final_url
        return code, body.decode("utf-8", "ignore"), final_url

    def _get_bytes(self, url, referer=""):
        code, body, _final = self._fetch(url, referer=referer)
        if code < 200 or code >= 300:
            return None
        return body

    def _page_url(self, base_path, page):
        base = base_path if base_path.startswith("http") else self.host + base_path
        if page <= 1:
            return base
        if base.endswith("/"):
            return base + "page/" + str(page) + "/"
        return base + "/page/" + str(page) + "/"

    def _parse_cards(self, page_text):
        cards = []
        chunks = page_text.split('<div class="xqbj-list-rows">')
        for chunk in chunks[1:]:
            anchor = re.search(r'href="(/archives/\d+/)"[^>]*>(.*?)</a>', chunk, re.S)
            if not anchor:
                continue
            path = anchor.group(1)
            title = _text_of(anchor.group(2))
            if not title:
                title = "海角帖子"
            post_id = re.search(r"/archives/(\d+)/", path)
            pid = post_id.group(1) if post_id else ""
            category = ""
            date = ""
            count = ""
            meta_match = re.search(r'<div class="xqbj-list-title">(.*?)</div>', chunk, re.S)
            if meta_match:
                metas = re.findall(r"<span>(.*?)</span>", meta_match.group(1), re.S)
                values = [_text_of(m) for m in metas if _text_of(m)]
                if values:
                    category = values[0]
                if len(values) > 1:
                    date = values[1]
                if len(values) > 2:
                    count = values[2]
            meta = " · ".join([v for v in [category, date, count] if v])
            cards.append({
                "vod_id": self.host + path,
                "vod_name": title,
                "vod_pic": self.proxyUrl({"type": "himg", "id": pid}),
                "vod_remarks": format_remarks(meta),
                "style": {"type": "rect", "ratio": PIC_RATIO},
            })
        return cards

    def _pagecount_of(self, page_text):
        pages = [int(n) for n in re.findall(r"/page/(\d+)/", page_text)]
        return max(pages) if pages else 1

    def _category(self, tid, page):
        url = self._page_url(tid, page)
        code, text, _final = self._get_text(url)
        if code == 404:
            return _page_result([], page, 1, PAGE_SIZE, 0)
        cards = self._parse_cards(text) if 200 <= code < 300 and text else []
        complete = bool(text) and "</html>" in text.lower()
        if cards and complete and len(cards) >= PAGE_SIZE:
            return _page_result(cards, page, self._pagecount_of(text), PAGE_SIZE, 0)
        # 反代回了错误页/空页/截断页（缺尾或条数不对）时直连再试一次，取更完整的那份；解析不到帖子也不能直接当成“暂无内容”
        try:
            code2, text2, _final2 = self._get_text(url, via_raw=False)
        except Exception:
            code2, text2 = 0, ""
        if code2 == 404:
            return _page_result([], page, 1, PAGE_SIZE, 0)
        if 200 <= code2 < 300 and text2:
            cards2 = self._parse_cards(text2)
            if cards2 and len(cards2) >= len(cards):
                return _page_result(cards2, page, self._pagecount_of(text2), PAGE_SIZE, 0)
        if cards:
            return _page_result(cards, page, self._pagecount_of(text), PAGE_SIZE, 0)
        if code < 200 or code >= 300 or not text:
            raise RuntimeError(BLOCK_MSG)
        return _page_result([], page, 1, PAGE_SIZE, 0)

    def _recommendations(self):
        now = time.time()
        if self.recommend_cache and now - self.recommend_cache_at < 300:
            return self.recommend_cache
        url = self.host + "/wapi.php/contents/rand_archives"
        try:
            code, body, _final = self._fetch(url, method="POST", data="", extra_headers={
                "Content-Type": "application/x-www-form-urlencoded",
            })
            if code < 200 or code >= 300:
                return {}
            payload = json.loads(body.decode("utf-8", "ignore"))
            data = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(data, str) or not data:
                return {}
            plain = _aes_cbc_decrypt(base64.b64decode(data), RECOMMEND_KEY, RECOMMEND_IV)
            inner = json.loads(plain.decode("utf-8", "ignore"))
            items = None
            if isinstance(inner, dict):
                inner_data = inner.get("data")
                if isinstance(inner_data, dict):
                    items = inner_data.get("list")
                if items is None:
                    items = inner.get("list")
            elif isinstance(inner, list):
                items = inner
            if not isinstance(items, list):
                return {}
        except Exception:
            return {}
        result = {}
        for item in items:
            if not isinstance(item, dict):
                continue
            pid = item.get("cid") or item.get("id")
            title = _text_of(item.get("title") or "")
            if pid is None or not title:
                continue
            result[str(pid)] = {
                "vod_id": self.host + "/archives/" + str(pid) + "/",
                "vod_name": title,
            }
        self.recommend_cache = result
        self.recommend_cache_at = now
        return result

    def _content_scope(self, page_text):
        marker = 'class="text text-content"'
        start = page_text.find(marker)
        if start < 0:
            return page_text
        div_start = page_text.rfind("<div", 0, start)
        if div_start < 0:
            return page_text
        pos = div_start
        depth = 0
        pattern = re.compile(r"<div\b|</div>", re.I)
        for match in pattern.finditer(page_text, div_start):
            if match.group(0).lower().startswith("</"):
                depth -= 1
                if depth == 0:
                    pos = match.end()
                    break
            else:
                depth += 1
        return page_text[div_start:pos] if pos > div_start else page_text[div_start:]

    def _extract_images(self, scope):
        images = []
        for match in re.finditer(r'z-image-loader-url="`?(https?://[^"`]+)`?"', scope):
            url = match.group(1).strip("`")
            if url and url not in images:
                images.append(url)
        if images:
            return images
        for match in re.finditer(r'<img[^>]+src="(https?://[^"]+)"', scope, re.I):
            url = match.group(1)
            if url and url not in images:
                images.append(url)
        return images

    def _extract_videos(self, page_text, page_url):
        videos = []
        configs = re.findall(r"data-config='(.*?)'\s*>", page_text, re.S)
        for raw in configs:
            try:
                data = json.loads(html_lib.unescape(raw))
            except Exception:
                continue
            video = data.get("video") if isinstance(data, dict) else None
            if not isinstance(video, dict):
                continue
            h264 = str(video.get("url") or "").strip()
            h265 = str(video.get("h_265") or video.get("h265") or "").strip()
            if h264:
                videos.append(urljoin(page_url, h264))
            if h265:
                videos.append(urljoin(page_url, h265))
        return videos

    def _episodes(self, videos):
        episodes = []
        multi = len(videos) > 2
        for index, url in enumerate(videos):
            if multi:
                name = "视频" + str(index // 2 + 1) + (" H264" if index % 2 == 0 else " H265")
            else:
                name = "H264原画" if index == 0 else "H265原画"
            episodes.append(name.replace("$", "").replace("#", "") + "$" + url)
        return episodes

    def _detail(self, vod_id):
        target = str(vod_id or "").strip()
        if not target:
            raise ValueError(NOT_FOUND_MSG)
        if target.startswith("/"):
            target = self.host + target
        code, text, final_url = self._get_text(target)
        if code == 404:
            raise ValueError(NOT_FOUND_MSG)
        if code < 200 or code >= 300 or not text:
            raise RuntimeError("详情请求失败（HTTP " + str(code) + "）")
        page_url = final_url or target
        post_match = re.search(r"/archives/(\d+)/", page_url)
        pid = post_match.group(1) if post_match else ""
        title_match = re.search(r'<h1[^>]+class="novel-title"[^>]*>(.*?)</h1>', text, re.S)
        title = _text_of(title_match.group(1)) if title_match else "海角帖子"
        scope = self._content_scope(text)
        intro = _text_of(scope)[:1000]
        images = self._extract_images(scope)
        videos = self._extract_videos(text, page_url)
        if not videos:
            raise ValueError(NO_VIDEO_MSG)
        if pid and images:
            self.cover_cache[pid] = images[0]
        category_match = re.search(r"/(?:archives/)?category/([a-z0-9]+)", text)
        category = ""
        if category_match:
            slug = category_match.group(1)
            for _tid, name in CLASSES:
                if _tid.rstrip("/").endswith("/" + slug):
                    category = name
                    break
        poster = self.proxyUrl({"type": "himg", "id": pid}) if pid else ""
        lines = ["蝴蝶专线"]
        play_urls = ["#".join(self._episodes(videos))]
        recs = self._recommendations()
        rec_names = []
        rec_eps = []
        for rec_pid, rec in list(recs.items())[:4]:
            if rec_pid == pid:
                continue
            rec_names.append(rec["vod_name"])
            rec_eps.append(rec["vod_name"].replace("$", "").replace("#", "") + "$rel:" + rec["vod_id"])
        if rec_eps:
            lines.append("🦋 相关推荐")
            play_urls.append("#".join(rec_eps))
        body = _summary_body(intro, title, category, "海角视频", pid, rec_names)
        content = _brand_block(self.host)
        if body:
            content = content + "\n" + body
        return {
            "vod_id": page_url,
            "vod_name": title,
            "vod_pic": poster,
            "vod_bg": poster,
            "vod_background": poster,
            "vod_banner": poster,
            "vod_actor": "🦋 TG群: @tvshare23",
            "vod_director": "🦋 蝴蝶影视",
            "type_name": category,
            "vod_remarks": format_remarks(category),
            "vod_content": content,
            "vod_play_from": "$$$".join(lines),
            "vod_play_url": "$$$".join(play_urls),
        }

    def _search(self, keyword, page):
        query = "keyword=" + quote(keyword, safe="") + "&type=posts&page=" + str(page) + "&limit=" + str(SEARCH_PAGE_SIZE)
        url = self.host + "/Searchs/searchpagination/?" + query
        referer = self.host + "/search/" + quote(keyword, safe="") + "/"
        code, body, _final = self._fetch(url, referer=referer)
        if code < 200 or code >= 300:
            try:
                code, body, _final = self._fetch(url, referer=referer, via_raw=False)
            except Exception:
                pass
        if code < 200 or code >= 300:
            raise RuntimeError(BLOCK_MSG)
        try:
            payload = json.loads(body.decode("utf-8", "ignore"))
        except Exception:
            raise RuntimeError(BLOCK_MSG)
        items = payload.get("list") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            raise RuntimeError(BLOCK_MSG)
        total = payload.get("total")
        total = int(total) if isinstance(total, (int, float)) else 0
        cards = []
        for item in items:
            if not isinstance(item, dict):
                continue
            pid = item.get("cid") or item.get("id")
            title = _text_of(item.get("title") or "")
            if pid is None or not title:
                continue
            category = _text_of(item.get("category_name") or item.get("category") or "")
            cards.append({
                "vod_id": self.host + "/archives/" + str(pid) + "/",
                "vod_name": title,
                "vod_pic": self.proxyUrl({"type": "himg", "id": str(pid)}),
                "vod_remarks": format_remarks(category),
                "style": {"type": "rect", "ratio": PIC_RATIO},
            })
        if not cards:
            return _page_result([], page, 1, SEARCH_PAGE_SIZE, 0)
        if total > 0:
            pagecount = (total + SEARCH_PAGE_SIZE - 1) // SEARCH_PAGE_SIZE
        else:
            pagecount = page + 1 if len(items) >= SEARCH_PAGE_SIZE else page
        return _page_result(cards, page, pagecount, SEARCH_PAGE_SIZE, total)

    def _play_result(self, url):
        headers = {
            "User-Agent": UA,
            "Referer": self.host + "/",
            "Origin": self.host,
        }
        path = urlsplit(url).path.lower()
        if path.endswith(".m3u8"):
            proxy_url = self.proxyUrl({"type": "hjsqn_m3u8", "url": url})
            return {"parse": 0, "url": proxy_url, "header": headers, "format": "hls"}
        result = {"parse": 0, "url": url, "header": headers}
        if not path.endswith((".mp4", ".flv", ".ts")):
            result["format"] = "hls"
        return result

    def _decrypt_image(self, data):
        if _is_standard_image(data):
            return data
        if not data or len(data) % 16:
            return None
        try:
            plain = _aes_cbc_decrypt(data, IMAGE_KEY, IMAGE_IV)
        except Exception:
            return None
        return plain if _is_standard_image(plain) else None

    def _proxy_image_url(self, image_url):
        data = self._get_bytes(image_url, referer=self.host + "/")
        if not data:
            return [502, "text/plain; charset=utf-8", ""]
        plain = self._decrypt_image(data)
        if plain is None:
            return [502, "text/plain; charset=utf-8", ""]
        return [200, _image_mime(plain), plain]

    def _proxy_himg(self, pid):
        image_url = self.cover_cache.get(pid, "")
        if not image_url:
            code, text, final_url = self._get_text(self.host + "/archives/" + pid + "/")
            if code < 200 or code >= 300 or not text:
                return [502, "text/plain; charset=utf-8", ""]
            scope = self._content_scope(text)
            images = self._extract_images(scope)
            if not images:
                return [502, "text/plain; charset=utf-8", ""]
            image_url = images[0]
            self.cover_cache[pid] = image_url
        return self._proxy_image_url(image_url)

    def _decode_manifest(self, data):
        try:
            text = data.decode("utf-8")
        except Exception:
            return ""
        for _round in range(3):
            stripped = text.strip()
            if stripped.startswith("#EXTM3U"):
                return stripped
            try:
                decoded = base64.b64decode(stripped, validate=True).decode("utf-8")
            except Exception:
                return ""
            text = decoded
        return text.strip() if text.strip().startswith("#EXTM3U") else ""

    def _proxy_m3u8(self, url):
        code, body, final_url = self._fetch(url)
        if code < 200 or code >= 300:
            return [502, "text/plain; charset=utf-8", ""]
        text = self._decode_manifest(body)
        if not text:
            return [502, "text/plain; charset=utf-8", ""]
        lines = []
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("#"):
                def _uri(match):
                    return 'URI="' + urljoin(final_url, match.group(1)) + '"'
                lines.append(re.sub(r'URI="([^"]+)"', _uri, line))
            elif stripped:
                lines.append(urljoin(final_url, stripped))
            else:
                lines.append(line)
        return [200, "application/vnd.apple.mpegurl", "\n".join(lines)]

    def _proxy_media(self, url):
        data = self._get_bytes(url)
        if not data or len(data) > MAX_PROXY_BYTES:
            return [502, "text/plain; charset=utf-8", ""]
        mime = "video/mp2t" if data[:1] == b"\x47" else "application/octet-stream"
        return [200, mime, data]

    def homeContent(self, filter):
        return {"class": [{"type_id": tid, "type_name": name} for tid, name in CLASSES]}

    def homeVideoContent(self):
        try:
            return {"list": self._category("/", 1)["list"]}
        except Exception:
            return {"list": [], "msg": "分类请求失败，请稍后重试"}

    def categoryContent(self, tid, pg, filter, extend):
        try:
            page = int(pg)
        except Exception:
            page = 1
        if page < 1:
            page = 1
        target = str(tid or "/")
        try:
            return self._category(target, page)
        except Exception:
            return _page_result([], page, 1, PAGE_SIZE, 0, "分类请求失败，请稍后重试")

    def searchContent(self, key, quick, pg="1"):
        try:
            page = int(pg)
        except Exception:
            page = 1
        if page < 1:
            page = 1
        keyword = str(key or "").strip()
        if not keyword:
            return _page_result([], page, 1, SEARCH_PAGE_SIZE, 0)
        try:
            return self._search(keyword, page)
        except Exception:
            return _page_result([], page, 1, SEARCH_PAGE_SIZE, 0, "搜索请求失败，请稍后重试")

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
        value = str(id or "").strip()
        if value.startswith("rel:"):
            target = value[4:]
            try:
                code, text, final_url = self._get_text(target)
            except Exception:
                return {"parse": 0, "url": "", "msg": "相关帖子请求失败，请稍后重试"}
            if code == 404:
                return {"parse": 0, "url": "", "msg": NOT_FOUND_MSG}
            if code < 200 or code >= 300 or not text:
                return {"parse": 0, "url": "", "msg": "相关帖子请求失败（HTTP " + str(code) + "）"}
            videos = self._extract_videos(text, final_url or target)
            if not videos:
                return {"parse": 0, "url": "", "msg": NO_VIDEO_MSG}
            return self._play_result(videos[0])
        if value.startswith("http"):
            return self._play_result(value)
        return {"parse": 0, "url": "", "msg": "播放地址无效"}

    def isVideoFormat(self, url):
        text = str(url or "")
        if "type=hjsqn_m3u8" in text or "type=hjsqn_media" in text:
            return True
        suffix = urlsplit(text).path.lower()
        return suffix.endswith((".m3u8", ".mp4", ".flv", ".ts"))

    def manualVideoCheck(self):
        return False

    def liveContent(self, url=""):
        return ""

    def action(self, action):
        return {"code": 0, "msg": "ok"}

    def destroy(self):
        self.cover_cache = {}
        self.recommend_cache = {}
        return None

    def proxy(self, params):
        try:
            kind = str(params.get("type") or "")
            if kind == "himg":
                return self._proxy_himg(str(params.get("id") or ""))
            if kind == "img":
                return self._proxy_image_url(str(params.get("url") or ""))
            if kind == "hjsqn_m3u8":
                return self._proxy_m3u8(str(params.get("url") or ""))
            if kind == "hjsqn_media":
                return self._proxy_media(str(params.get("url") or ""))
            return [404, "text/plain; charset=utf-8", ""]
        except Exception:
            return [502, "text/plain; charset=utf-8", ""]
