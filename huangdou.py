# coding=utf-8
import sys
import os
import json
import gzip
import time
import hmac
import uuid
import hashlib
import struct
import urllib.parse
import urllib.request
import urllib.error
import threading
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.append('..')
try:
    from base.spider import Spider as BaseSpider
except Exception:
    class BaseSpider(object):
        def log(self, msg):
            print(msg)


BASE = "https://pmihlvee.cc"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
WEB_KEY = "7961beb44246e3012ce228d6b5ced05a"
IMG_KEY = b"525202f9149e061d"

ORDER_OPTS = [
    {"n": "精选", "v": "curated"},
    {"n": "热播", "v": "play_7d"},
    {"n": "新上线", "v": "new"},
    {"n": "播放最多", "v": "play"},
]

SBOX = [
    0x63, 0x7c, 0x77, 0x7b, 0xf2, 0x6b, 0x6f, 0xc5, 0x30, 0x01, 0x67, 0x2b, 0xfe, 0xd7, 0xab, 0x76,
    0xca, 0x82, 0xc9, 0x7d, 0xfa, 0x59, 0x47, 0xf0, 0xad, 0xd4, 0xa2, 0xaf, 0x9c, 0xa4, 0x72, 0xc0,
    0xb7, 0xfd, 0x93, 0x26, 0x36, 0x3f, 0xf7, 0xcc, 0x34, 0xa5, 0xe5, 0xf1, 0x71, 0xd8, 0x31, 0x15,
    0x04, 0xc7, 0x23, 0xc3, 0x18, 0x96, 0x05, 0x9a, 0x07, 0x12, 0x80, 0xe2, 0xeb, 0x27, 0xb2, 0x75,
    0x09, 0x83, 0x2c, 0x1a, 0x1b, 0x6e, 0x5a, 0xa0, 0x52, 0x3b, 0xd6, 0xb3, 0x29, 0xe3, 0x2f, 0x84,
    0x53, 0xd1, 0x00, 0xed, 0x20, 0xfc, 0xb1, 0x5b, 0x6a, 0xcb, 0xbe, 0x39, 0x4a, 0x4c, 0x58, 0xcf,
    0xd0, 0xef, 0xaa, 0xfb, 0x43, 0x4d, 0x33, 0x85, 0x45, 0xf9, 0x02, 0x7f, 0x50, 0x3c, 0x9f, 0xa8,
    0x51, 0xa3, 0x40, 0x8f, 0x92, 0x9d, 0x38, 0xf5, 0xbc, 0xb6, 0xda, 0x21, 0x10, 0xff, 0xf3, 0xd2,
    0xcd, 0x0c, 0x13, 0xec, 0x5f, 0x97, 0x44, 0x17, 0xc4, 0xa7, 0x7e, 0x3d, 0x64, 0x5d, 0x19, 0x73,
    0x60, 0x81, 0x4f, 0xdc, 0x22, 0x2a, 0x90, 0x88, 0x46, 0xee, 0xb8, 0x14, 0xde, 0x5e, 0x0b, 0xdb,
    0xe0, 0x32, 0x3a, 0x0a, 0x49, 0x06, 0x24, 0x5c, 0xc2, 0xd3, 0xac, 0x62, 0x91, 0x95, 0xe4, 0x79,
    0xe7, 0xc8, 0x37, 0x6d, 0x8d, 0xd5, 0x4e, 0xa9, 0x6c, 0x56, 0xf4, 0xea, 0x65, 0x7a, 0xae, 0x08,
    0xba, 0x78, 0x25, 0x2e, 0x1c, 0xa6, 0xb4, 0xc6, 0xe8, 0xdd, 0x74, 0x1f, 0x4b, 0xbd, 0x8b, 0x8a,
    0x70, 0x3e, 0xb5, 0x66, 0x48, 0x03, 0xf6, 0x0e, 0x61, 0x35, 0x57, 0xb9, 0x86, 0xc1, 0x1d, 0x9e,
    0xe1, 0xf8, 0x98, 0x11, 0x69, 0xd9, 0x8e, 0x94, 0x9b, 0x1e, 0x87, 0xe9, 0xce, 0x55, 0x28, 0xdf,
    0x8c, 0xa1, 0x89, 0x0d, 0xbf, 0xe6, 0x42, 0x68, 0x41, 0x99, 0x2d, 0x0f, 0xb0, 0x54, 0xbb, 0x16]
INV_SBOX = [0] * 256
for _i, _v in enumerate(SBOX):
    INV_SBOX[_v] = _i
RCON = [0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1b, 0x36, 0x6c, 0xd8, 0xab, 0x4d]


def _xtime(a):
    return ((a << 1) ^ 0x1b) & 0xff if a & 0x80 else a << 1


def _mul(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        a = _xtime(a)
        b >>= 1
    return r


def _expand_key(key):
    nk = len(key) // 4
    nr = nk + 6
    w = [list(key[i * 4:i * 4 + 4]) for i in range(nk)]
    for i in range(nk, 4 * (nr + 1)):
        t = list(w[i - 1])
        if i % nk == 0:
            t = t[1:] + t[:1]
            t = [SBOX[x] for x in t]
            t[0] ^= RCON[i // nk - 1]
        elif nk > 6 and i % nk == 4:
            t = [SBOX[x] for x in t]
        w.append([w[i - nk][j] ^ t[j] for j in range(4)])
    return [b for word in w for b in word], nr


def _encrypt_block(b, w, nr):
    s = [list(b[i::4]) for i in range(4)]
    s = [[s[r][c] ^ w[c * 4 + r] for c in range(4)] for r in range(4)]
    for rnd in range(1, nr + 1):
        s = [[SBOX[s[r][c]] for c in range(4)] for r in range(4)]
        s = [s[r][r:] + s[r][:r] for r in range(4)]
        if rnd != nr:
            for c in range(4):
                a0, a1, a2, a3 = s[0][c], s[1][c], s[2][c], s[3][c]
                s[0][c] = _mul(a0, 2) ^ _mul(a1, 3) ^ a2 ^ a3
                s[1][c] = a0 ^ _mul(a1, 2) ^ _mul(a2, 3) ^ a3
                s[2][c] = a0 ^ a1 ^ _mul(a2, 2) ^ _mul(a3, 3)
                s[3][c] = _mul(a0, 3) ^ a1 ^ a2 ^ _mul(a3, 2)
        s = [[s[r][c] ^ w[rnd * 16 + c * 4 + r] for c in range(4)] for r in range(4)]
    out = bytearray(16)
    for c in range(4):
        for r in range(4):
            out[c * 4 + r] = s[r][c]
    return bytes(out)


def _decrypt_block(b, w, nr):
    s = [list(b[i::4]) for i in range(4)]
    s = [[s[r][c] ^ w[nr * 16 + c * 4 + r] for c in range(4)] for r in range(4)]
    for rnd in range(nr - 1, -1, -1):
        s = [s[r][-r:] + s[r][:-r] if r else s[r] for r in range(4)]
        s = [[INV_SBOX[s[r][c]] for c in range(4)] for r in range(4)]
        s = [[s[r][c] ^ w[rnd * 16 + c * 4 + r] for c in range(4)] for r in range(4)]
        if rnd:
            for c in range(4):
                a0, a1, a2, a3 = s[0][c], s[1][c], s[2][c], s[3][c]
                s[0][c] = _mul(a0, 14) ^ _mul(a1, 11) ^ _mul(a2, 13) ^ _mul(a3, 9)
                s[1][c] = _mul(a0, 9) ^ _mul(a1, 14) ^ _mul(a2, 11) ^ _mul(a3, 13)
                s[2][c] = _mul(a0, 13) ^ _mul(a1, 9) ^ _mul(a2, 14) ^ _mul(a3, 11)
                s[3][c] = _mul(a0, 11) ^ _mul(a1, 13) ^ _mul(a2, 9) ^ _mul(a3, 14)
    out = bytearray(16)
    for c in range(4):
        for r in range(4):
            out[c * 4 + r] = s[r][c]
    return bytes(out)


def aes_cbc_encrypt(key, iv, data):
    w, nr = _expand_key(key)
    pad = 16 - len(data) % 16
    data = bytes(data) + bytes([pad]) * pad
    prev = bytes(iv)
    out = bytearray()
    for i in range(0, len(data), 16):
        blk = bytes(x ^ y for x, y in zip(data[i:i + 16], prev))
        prev = _encrypt_block(blk, w, nr)
        out += prev
    return bytes(out)


def aes_cbc_decrypt(key, iv, data):
    w, nr = _expand_key(key)
    prev = bytes(iv)
    out = bytearray()
    for i in range(0, len(data), 16):
        blk = _decrypt_block(bytes(data[i:i + 16]), w, nr)
        out += bytes(x ^ y for x, y in zip(blk, prev))
        prev = bytes(data[i:i + 16])
    pad = out[-1] if out else 0
    if 1 <= pad <= 16:
        out = out[:-pad]
    return bytes(out)


def _mix_table(cf):
    t = [0] * 256
    for x in range(256):
        v = INV_SBOX[x]
        t[x] = ((_mul(v, cf[0]) << 24) | (_mul(v, cf[1]) << 16) |
                (_mul(v, cf[2]) << 8) | _mul(v, cf[3]))
    return t


_TD0 = _mix_table((14, 9, 13, 11))
_TD1 = _mix_table((11, 14, 9, 13))
_TD2 = _mix_table((13, 11, 14, 9))
_TD3 = _mix_table((9, 13, 11, 14))
_SCHEDULES = {}


def _inv_mix_word(w):
    b0 = (w >> 24) & 0xff
    b1 = (w >> 16) & 0xff
    b2 = (w >> 8) & 0xff
    b3 = w & 0xff
    return (((_mul(b0, 14) ^ _mul(b1, 11) ^ _mul(b2, 13) ^ _mul(b3, 9)) << 24) |
            ((_mul(b0, 9) ^ _mul(b1, 14) ^ _mul(b2, 11) ^ _mul(b3, 13)) << 16) |
            ((_mul(b0, 13) ^ _mul(b1, 9) ^ _mul(b2, 14) ^ _mul(b3, 11)) << 8) |
            (_mul(b0, 11) ^ _mul(b1, 13) ^ _mul(b2, 9) ^ _mul(b3, 14)))


def _img_schedule(key):
    hit = _SCHEDULES.get(key)
    if hit is not None:
        return hit
    nk = len(key) // 4
    nr = nk + 6
    w = [int.from_bytes(key[4 * i:4 * i + 4], 'big') for i in range(nk)]
    for i in range(nk, 4 * (nr + 1)):
        t = w[i - 1]
        if i % nk == 0:
            t = ((SBOX[(t >> 16) & 0xff] << 24) | (SBOX[(t >> 8) & 0xff] << 16) |
                 (SBOX[t & 0xff] << 8) | SBOX[(t >> 24) & 0xff]) ^ (RCON[i // nk - 1] << 24)
        elif nk > 6 and i % nk == 4:
            t = ((SBOX[(t >> 24) & 0xff] << 24) | (SBOX[(t >> 16) & 0xff] << 16) |
                 (SBOX[(t >> 8) & 0xff] << 8) | SBOX[t & 0xff])
        w.append(w[i - nk] ^ t)
    mrk = [[_inv_mix_word(w[r * 4 + c]) for c in range(4)] for r in range(nr)]
    hit = (nr, w, mrk)
    _SCHEDULES[key] = hit
    return hit


def aes_ecb_decrypt(key, data):
    if not data or len(data) % 16:
        return b""
    nr, w, mrk = _img_schedule(key)
    t0, t1, t2, t3 = _TD0, _TD1, _TD2, _TD3
    inv = INV_SBOX
    out = bytearray(len(data))
    k = nr * 4
    for off in range(0, len(data), 16):
        a0, a1, a2, a3 = struct.unpack_from(">4I", data, off)
        a0 ^= w[k]
        a1 ^= w[k + 1]
        a2 ^= w[k + 2]
        a3 ^= w[k + 3]
        for r in range(nr - 1, 0, -1):
            m0, m1, m2, m3 = mrk[r]
            b0 = t0[a0 >> 24] ^ t1[(a3 >> 16) & 0xff] ^ t2[(a2 >> 8) & 0xff] ^ t3[a1 & 0xff] ^ m0
            b1 = t0[a1 >> 24] ^ t1[(a0 >> 16) & 0xff] ^ t2[(a3 >> 8) & 0xff] ^ t3[a2 & 0xff] ^ m1
            b2 = t0[a2 >> 24] ^ t1[(a1 >> 16) & 0xff] ^ t2[(a0 >> 8) & 0xff] ^ t3[a3 & 0xff] ^ m2
            b3 = t0[a3 >> 24] ^ t1[(a2 >> 16) & 0xff] ^ t2[(a1 >> 8) & 0xff] ^ t3[a0 & 0xff] ^ m3
            a0, a1, a2, a3 = b0, b1, b2, b3
        v0 = ((inv[a0 >> 24] << 24) | (inv[(a3 >> 16) & 0xff] << 16) |
              (inv[(a2 >> 8) & 0xff] << 8) | inv[a1 & 0xff]) ^ w[0]
        v1 = ((inv[a1 >> 24] << 24) | (inv[(a0 >> 16) & 0xff] << 16) |
              (inv[(a3 >> 8) & 0xff] << 8) | inv[a2 & 0xff]) ^ w[1]
        v2 = ((inv[a2 >> 24] << 24) | (inv[(a1 >> 16) & 0xff] << 16) |
              (inv[(a0 >> 8) & 0xff] << 8) | inv[a3 & 0xff]) ^ w[2]
        v3 = ((inv[a3 >> 24] << 24) | (inv[(a2 >> 16) & 0xff] << 16) |
              (inv[(a1 >> 8) & 0xff] << 8) | inv[a0 & 0xff]) ^ w[3]
        struct.pack_into(">4I", out, off, v0, v1, v2, v3)
    pad = out[-1]
    if 1 <= pad <= 16:
        out = out[:-pad]
    return bytes(out)


def _looks_image(b):
    return (b[:3] == b"\xff\xd8\xff" or b[:8] == b"\x89PNG\r\n\x1a\n" or
            b[:3] == b"GIF" or (b[:4] == b"RIFF" and b[8:12] == b"WEBP") or b[:2] == b"BM")


class _PicHandler(BaseHTTPRequestHandler):

    def do_GET(self):
        owner = getattr(_PicHandler, "spider", None)
        url = ""
        try:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            url = urllib.parse.unquote((qs.get("u") or [""])[0])
        except Exception:
            pass
        data = owner.image_bytes(url) if owner and url else b""
        if not data:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class Spider(BaseSpider):

    def __init__(self, *args, **kwargs):
        self.headers = {
            "User-Agent": UA,
            "Referer": BASE + "/",
            "Origin": BASE,
        }
        self._conf = None
        self._conf_at = 0
        self._device = "w" + str(int(time.time() * 1000))
        self._img_cache = OrderedDict()
        self._img_port = None

    def getName(self):
        return "黄豆短剧"

    def init(self, extend=""):
        self.log("pmihlvee init: " + str(extend))

    def isVideoFormat(self, url):
        return bool(url) and ".m3u8" in url

    def manualVideoCheck(self):
        return False

    def _key(self, rid):
        return hmac.new(WEB_KEY.encode(), bytes.fromhex(rid.replace("-", "")),
                        hashlib.sha256).digest()

    def _post_http(self, url, body, headers):
        try:
            import requests
            r = requests.post(url, data=body, headers=headers, timeout=20)
            if r.status_code != 200:
                raise RuntimeError("http %s" % r.status_code)
            return r.content
        except ImportError:
            pass
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.read()

    def _api_once(self, path, data):
        rid = str(uuid.uuid4())
        payload = {"token": "", "deviceId": self._device, "data": data}
        plain = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
        iv = os.urandom(16)
        key = self._key(rid)
        body = iv + aes_cbc_encrypt(key, iv, gzip.compress(plain.encode("utf-8")))
        ts = int(time.time())
        sign = hashlib.md5(("Dart|" + "|" + rid + "|" + str(ts) + "|" + path)
                           .encode("utf-8")).hexdigest() + "-" + str(ts)
        headers = {
            "User-Agent": UA,
            "Referer": BASE + "/home",
            "Origin": BASE,
            "Content-Type": "application/octet-stream",
            "version": "2.0.0",
            "deviceType": "web",
            "deviceKind": "web",
            "time": str(ts),
            "sign": sign,
            "requestId": rid,
            "sessionId": "",
            "deviceBrand": "",
            "deviceModel": "",
            "systemName": "",
            "systemVersion": "",
            "X-Lang": "zh",
        }
        raw = self._post_http(BASE + "/api" + path, body, headers)
        if len(raw) < 32:
            raise RuntimeError("bad body: " + raw.decode("utf-8", "ignore")[:120])
        out = aes_cbc_decrypt(key, raw[:16], raw[16:])
        try:
            out = gzip.decompress(out)
        except Exception:
            pass
        return json.loads(out.decode("utf-8"))

    def _api(self, path, data=None):
        last = None
        for _ in range(2):
            try:
                j = self._api_once(path, data or {})
                if j.get("status") == "y":
                    return j.get("data")
                last = RuntimeError(str(j.get("error") or j)[:150])
            except Exception as e:
                last = e
            time.sleep(0.4)
        raise last

    def _filters(self):
        now = time.time()
        if self._conf is None or now - self._conf_at > 600:
            data = self._api("/v2/drama/filterConf")
            self._conf = (data or {}).get("categories") or []
            self._conf_at = now
        return self._conf

    def _video(self, it):
        vid = str(it.get("drama_id") or it.get("id") or "")
        pic = it.get("img") or it.get("img_x") or it.get("img_y") or ""
        return {
            "vod_id": vid,
            "vod_name": it.get("name") or "",
            "vod_pic": self._pic(pic),
            "vod_remarks": it.get("update_label") or it.get("corner") or "",
        }

    def _ensure_img_server(self):
        if self._img_port is not None:
            return self._img_port
        try:
            _PicHandler.spider = self
            srv = ThreadingHTTPServer(("127.0.0.1", 0), _PicHandler)
            srv.daemon_threads = True
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            self._img_port = srv.server_address[1]
            self.log("image proxy on 127.0.0.1:%d" % self._img_port)
        except Exception as e:
            self.log("image proxy unavailable: " + str(e))
            self._img_port = 0
        return self._img_port

    def _pic(self, url):
        if not url:
            return ""
        port = self._ensure_img_server()
        if not port:
            return url
        return "http://127.0.0.1:%d/p?u=%s" % (port, urllib.parse.quote(url, safe=""))

    def image_bytes(self, url):
        hit = self._img_cache.get(url)
        if hit is not None:
            self._img_cache.move_to_end(url)
            return hit
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": BASE + "/"})
            with urllib.request.urlopen(req, timeout=20) as r:
                raw = r.read()
            data = raw if _looks_image(raw) else aes_ecb_decrypt(IMG_KEY, raw)
            if not _looks_image(data):
                data = b""
        except Exception as e:
            self.log("image fetch error: " + str(e))
            data = b""
        if data:
            self._img_cache[url] = data
            while len(self._img_cache) > 60:
                self._img_cache.popitem(last=False)
        return data

    def homeContent(self, filter):
        classes = []
        filters = {}
        try:
            for c in self._filters():
                tid = "c" + str(c.get("id") or "")
                classes.append({"type_id": tid, "type_name": c.get("name") or tid})
                vals = [{"n": "全部", "v": ""}]
                for t in c.get("tags") or []:
                    if t.get("id"):
                        vals.append({"n": t.get("name") or t.get("id"), "v": str(t.get("id"))})
                    elif t.get("order"):
                        vals.append({"n": t.get("name") or t.get("order"), "v": "o:" + str(t.get("order"))})
                filters[tid] = [
                    {"key": "tag", "name": "剧情", "value": vals},
                    {"key": "order", "name": "排序", "value": ORDER_OPTS},
                ]
        except Exception as e:
            self.log("homeContent error: " + str(e))
        if not classes:
            classes = [{"type_id": "c0", "type_name": "推荐"},
                       {"type_id": "c43754801", "type_name": "禁忌越界"},
                       {"type_id": "c43754802", "type_name": "NTR 多人"}]
        return {"class": classes, "filters": filters, "list": self._home_videos()}

    def _home_videos(self):
        try:
            data = self._api("/v2/drama/list", {"page": "1", "page_size": "12", "order": "curated"})
            out, seen = [], set()
            for it in (data or {}).get("list") or []:
                v = self._video(it)
                if v["vod_id"] and v["vod_id"] not in seen:
                    seen.add(v["vod_id"])
                    out.append(v)
            return out
        except Exception as e:
            self.log("home videos error: " + str(e))
            return []

    def homeVideoContent(self):
        return {"list": self._home_videos()}

    def _parse_tid(self, tid):
        tid = str(tid or "")
        cat, tag = "", ""
        if tid.startswith("c"):
            rest = tid[1:]
            if "_t" in rest:
                cat, tag = rest.split("_t", 1)
            else:
                cat = rest
        elif tid.startswith("t"):
            tag = tid[1:]
        else:
            cat = tid
        return cat, tag

    def categoryContent(self, tid, pg, filter, extend):
        pg = int(pg or 1)
        if pg < 1:
            pg = 1
        ext = extend or {}
        data = {"page": str(pg), "page_size": "20"}
        cat, tag = self._parse_tid(tid)
        if cat and cat != "0":
            data["cat_id"] = cat
            data["cat_union"] = "1"
        tag = str(ext.get("tag") or tag or "")
        if tag.startswith("o:"):
            data["order"] = tag[2:]
        elif tag:
            data["tag_id"] = tag
        order = str(ext.get("order") or "")
        if order:
            data["order"] = order
        elif "order" not in data:
            data["order"] = "play_7d" if conf_default(tid) else "curated"
        try:
            res = self._api("/v2/drama/list", data)
        except Exception as e:
            self.log("categoryContent error: " + str(e))
            return {"list": [], "page": pg, "pagecount": pg, "limit": 20, "total": 0}
        videos, seen = [], set()
        for it in (res or {}).get("list") or []:
            v = self._video(it)
            if not v["vod_id"] or v["vod_id"] in seen:
                continue
            seen.add(v["vod_id"])
            videos.append(v)
        total = int((res or {}).get("total") or len(videos))
        limit = int((res or {}).get("page_size") or 20)
        pagecount = (total + limit - 1) // limit if total else 1
        return {"list": videos, "page": pg, "pagecount": pagecount,
                "limit": limit, "total": total}

    def detailContent(self, ids):
        vid = str(ids[0])
        try:
            d = self._api("/drama/detail", {"id": vid}) or {}
        except Exception as e:
            self.log("detailContent error: " + str(e))
            return {"list": []}
        if not d.get("drama_id"):
            return {"list": []}
        eps = sorted(d.get("episodes") or [], key=lambda x: int(x.get("seq") or 0))
        play_url = "#".join("%s$%s|%s" % (e.get("name") or ("第%s集" % e.get("seq")),
                                          d.get("drama_id"), e.get("seq"))
                            for e in eps if e.get("seq") is not None)
        tags = " / ".join([str(t) for t in (d.get("tags") or []) if t])
        vod = {
            "vod_id": d.get("drama_id"),
            "vod_name": d.get("name") or "",
            "vod_pic": self._pic(d.get("img_x") or d.get("img_y") or (eps[0].get("cover") if eps else "")),
            "type_name": " / ".join([x for x in [d.get("category"), tags] if x]),
            "vod_year": str(d.get("issue_date") or "")[:4],
            "vod_area": "",
            "vod_remarks": d.get("update_label") or "",
            "vod_actor": "",
            "vod_director": "",
            "vod_content": d.get("description") or "",
            "vod_play_from": "黄豆短剧",
            "vod_play_url": play_url,
        }
        return {"list": [vod]}

    def _playable(self, url):
        fn = getattr(self, "fetch", None)
        if not callable(fn):
            return True
        try:
            r = fn(url, headers=self.headers, timeout=10)
            text = getattr(r, "text", None) or getattr(r, "content", b"")
            if isinstance(text, bytes):
                text = text.decode("utf-8", "ignore")
            return "#EXTM3U" in str(text)
        except Exception:
            return False

    def playerContent(self, flag, id, vipFlags):
        parts = str(id).split("|")
        vid = parts[0]
        seq = parts[1] if len(parts) > 1 else "1"
        try:
            d = self._api("/drama/play", {"id": vid, "seq": str(seq)}) or {}
        except Exception as e:
            self.log("playerContent error: " + str(e))
            return {"parse": 0, "url": "", "header": self.headers}
        urls = [l.get("url") for l in (d.get("lines") or []) if l.get("url")]
        if d.get("m3u8"):
            urls.append(d["m3u8"])
        for u in urls:
            if self._playable(u):
                return {"parse": 0, "url": u, "header": self.headers}
        return {"parse": 0, "url": urls[0] if urls else "", "header": self.headers}


def conf_default(tid):
    return str(tid).startswith("c0")


def _selftest():
    sp = Spider()
    sp.init("")
    ok = True

    def check(name, cond, extra=""):
        nonlocal ok
        print(("OK   " if cond else "FAIL ") + name + ((" | " + str(extra)) if extra else ""))
        if not cond:
            ok = False

    try:
        home = sp.homeContent(True)
        check("homeContent", len(home.get("class") or []) > 0 and len(home.get("list") or []) > 0,
              "class=%d filters=%d list=%d" % (len(home.get("class") or []),
                                               len(home.get("filters") or {}),
                                               len(home.get("list") or [])))
        hv = sp.homeVideoContent()
        check("homeVideoContent", len(hv.get("list") or []) > 0, "list=%d" % len(hv.get("list") or []))
        types = [c["type_id"] for c in home["class"]][:3]
        for tid in types:
            r = sp.categoryContent(tid, 1, True, {})
            check("categoryContent " + tid,
                  len(r.get("list") or []) > 0 and r.get("pagecount", 0) >= 1,
                  "n=%d pages=%s total=%s" % (len(r.get("list") or []), r.get("pagecount"), r.get("total")))
        fid = types[1] if len(types) > 1 else types[0]
        tag = ""
        for f in home["filters"].get(fid) or []:
            if f["key"] == "tag":
                tag = next((v["v"] for v in f["value"] if v["v"]), "")
        if tag:
            r = sp.categoryContent(fid, 1, True, {"tag": tag, "order": "new"})
            check("categoryContent filter " + tag, len(r.get("list") or []) > 0,
                  "n=%d total=%s" % (len(r.get("list") or []), r.get("total")))
        r2 = sp.categoryContent("t43755101", 1, True, {})
        check("categoryContent t43755101", len(r2.get("list") or []) > 0, "n=%d" % len(r2.get("list") or []))
        r3 = sp.categoryContent("c43754801_t43755102", 1, True, {})
        check("categoryContent cat+tag", len(r3.get("list") or []) > 0, "n=%d" % len(r3.get("list") or []))

        vid = (home.get("list") or [{}])[0].get("vod_id")
        pic = (home.get("list") or [{}])[0].get("vod_pic") or ""
        if pic.startswith("http://127.0.0.1"):
            try:
                with urllib.request.urlopen(pic, timeout=30) as r:
                    img = r.read()
                check("vod_pic proxy", _looks_image(img), "%d bytes ctype=%s" % (len(img), r.headers.get("Content-Type")))
            except Exception as e:
                check("vod_pic proxy", False, e)
        else:
            check("vod_pic proxy", False, "no proxy url: " + pic[:60])
        d = sp.detailContent([vid])
        vod = (d.get("list") or [{}])[0]
        check("detailContent", bool(vod.get("vod_name")) and "|" in str(vod.get("vod_play_url")),
              "%s eps=%d" % (vod.get("vod_name"), str(vod.get("vod_play_url") or "").count("$")))
        first = str(vod.get("vod_play_url") or "").split("#")[0].split("$")[-1]
        p = sp.playerContent("", first, [])
        check("playerContent", ".m3u8" in str(p.get("url")), p.get("url", "")[:90])
    except Exception as e:
        import traceback
        traceback.print_exc()
        ok = False
    print("SELFTEST " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(_selftest())
