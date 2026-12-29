# coding=utf-8
"""
TVBox / CatVod spider —— 18AV在线 (https://www.18av02.com/)
自研 CMS（18av / mm-cg 家族），老式 .html 路径 + 播放器双重加密。

实测结构（lang 段可用 /zh/ /en/ /ja/ /ko/，这里默认 /zh 拿中文界面）：
  列表   /zh/{模块}_list/all/{页}.html
  随机   /zh/{模块}_random/all/index.html
  题材   /zh/{模块}_category/{id}/{名}/{页}.html
         题材总览 /zh/{模块}_categorylist/list/index.html
  厂商   /zh/{模块}_makersr/{id}/{名}/{页}.html
  详情   /zh/{模块}_content/{id}/{slug}.html
  搜索   /zh/fc_search/all/{词}/{页}.html          （fc = 全站，其它见 SEARCH_SCOPE）
  每日   /zh/content_news/all/{yyyy-mm-dd}.html

模块：uncensored 无码 / censored 有码 / chinese 中文字幕 / reducing-mosaic 无码破解
      amateurjav 素人 / animation H动画 / dt 国产自拍
      （doujin 18H短篇 / 18H 18H长篇 / cg / cwp / novel 都是图集或小说，没有视频，故不收录）

坑（都踩过了）：
  1) 全站有年龄门：不带 Cookie: YES_Eighteen=IamOverEighteenYearsOld 只会拿到 1.8KB 的确认页。
  2) 属性用的是单引号 href='...'，用双引号正则会全空。
  3) 播放地址不在页面里。详情页 mvarr['10_1'] 里那串 "3gv32v35v…" 要两步解：
       a. 按分隔符切（分隔符 = chr(基数+97)，基数稳定为 21 → 'v'），
          每段当成 21 进制数 parseInt(段, 21)，再 ^12，再 fromCharCode → base64 密文
          基数/异或值/key/iv 都是每页随机的，必须从页面正则里取。
       b. AES-128-CBC 解密（key/iv 是 CryptoJS.enc.Utf8.parse 的 16 字节 ASCII）→ 64 位 token
     再把 token 拼进 //host/js/player/play.php?numresolution=1080&id={token} 才拿到 m3u8。
  4) 该 AES 用纯 Python 实现，TVBox 里不需要 pycryptodome。
  5) m3u8 直链无需 Referer，但分片是 AES-128（EXT-X-KEY），播放器自己会取 key。
  6) 1080/720 两个 numresolution 取到的 m3u8 完全一样，所以只保留一条线路。

用法：文件放 TVBox 的 csp 目录，接口写
  {"key":"csp_18av","name":"18AV在线","type":3,"api":"csp_18av"}
换域名/换语言可传 extend：{"host":"https://新域名","lang":"/zh"}
"""
import re
import sys
import json
import time
import base64
import html as htmlmod
import urllib.parse
sys.path.append('..')
from base.spider import Spider

HOST = "https://www.18av02.com/"
LANG = "/zh"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
COOKIE = "YES_Eighteen=IamOverEighteenYearsOld"

# 模块 -> 中文名
MODULES = [
    ("uncensored", "无码"),
    ("censored", "有码"),
    ("chinese", "中文字幕"),
    ("reducing-mosaic", "无码破解"),
    ("amateurjav", "素人"),
    ("animation", "H动画"),
    ("dt", "国产自拍"),
]
MOD_IDS = [m for m, _ in MODULES]

# 搜索范围（fc=全站，其余限定模块）
SEARCH_SCOPE = "fc"

_TXT_CLEAN = [
    (re.compile(r'18AV在線H成人影片.*$'), ''),
    (re.compile(r'\s*[-|]\s*$'), ''),
]

# ======================= 纯 Python AES（解密用） =======================
_DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"


def _aes_xt(a):
    a <<= 1
    return (a ^ 0x1B) & 0xFF if a & 0x100 else a


def _aes_mul(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        a = _aes_xt(a)
        b >>= 1
    return r & 0xFF


def _aes_tables():
    inv = [0] * 256
    for i in range(1, 256):
        for j in range(1, 256):
            if _aes_mul(i, j) == 1:
                inv[i] = j
                break
    sbox = [0] * 256
    for i in range(256):
        x = inv[i]
        s = x
        for _ in range(4):
            x = ((x << 1) | (x >> 7)) & 0xFF
            s ^= x
        sbox[i] = s ^ 0x63
    isbox = [0] * 256
    for i, v in enumerate(sbox):
        isbox[v] = i
    return sbox, isbox


_SBOX, _ISBOX = _aes_tables()


def _aes_expand(key):
    nk = len(key) // 4
    nr = nk + 6
    w = [list(key[4 * i:4 * i + 4]) for i in range(nk)]
    rcon = 1
    for i in range(nk, 4 * (nr + 1)):
        t = list(w[i - 1])
        if i % nk == 0:
            t = t[1:] + t[:1]
            t = [_SBOX[b] for b in t]
            t[0] ^= rcon
            rcon = _aes_xt(rcon)
        elif nk > 6 and i % nk == 4:
            t = [_SBOX[b] for b in t]
        w.append([w[i - nk][j] ^ t[j] for j in range(4)])
    return w, nr


def _aes_dec_block(block, w, nr):
    s = [[block[r + 4 * c] for c in range(4)] for r in range(4)]
    for c in range(4):
        for r in range(4):
            s[r][c] ^= w[4 * nr + c][r]
    for rnd in range(nr - 1, -1, -1):
        for r in range(1, 4):
            s[r] = s[r][-r:] + s[r][:-r]
        for r in range(4):
            for c in range(4):
                s[r][c] = _ISBOX[s[r][c]]
        for c in range(4):
            for r in range(4):
                s[r][c] ^= w[4 * rnd + c][r]
        if rnd:
            for c in range(4):
                a = [s[r][c] for r in range(4)]
                s[0][c] = _aes_mul(a[0], 14) ^ _aes_mul(a[1], 11) ^ _aes_mul(a[2], 13) ^ _aes_mul(a[3], 9)
                s[1][c] = _aes_mul(a[0], 9) ^ _aes_mul(a[1], 14) ^ _aes_mul(a[2], 11) ^ _aes_mul(a[3], 13)
                s[2][c] = _aes_mul(a[0], 13) ^ _aes_mul(a[1], 9) ^ _aes_mul(a[2], 14) ^ _aes_mul(a[3], 11)
                s[3][c] = _aes_mul(a[0], 11) ^ _aes_mul(a[1], 13) ^ _aes_mul(a[2], 9) ^ _aes_mul(a[3], 14)
    out = bytearray(16)
    for c in range(4):
        for r in range(4):
            out[4 * c + r] = s[r][c]
    return bytes(out)


def aes_cbc_decrypt(key, iv, data):
    if not data or len(data) < 16:
        return b''
    if len(data) % 16:
        data = data[:len(data) - (len(data) % 16)]
    w, nr = _aes_expand(key)
    prev = iv[:16]
    out = bytearray()
    for off in range(0, len(data), 16):
        blk = data[off:off + 16]
        dec = _aes_dec_block(blk, w, nr)
        out.extend(bytes(a ^ b for a, b in zip(dec, prev)))
        prev = blk
    if out and 1 <= out[-1] <= 16:
        out = out[:-out[-1]]
    return bytes(out)


class Spider(Spider):
    def init(self, extend=""):
        host, lang = HOST, LANG
        if extend:
            try:
                cfg = json.loads(extend) if isinstance(extend, str) else extend
                if isinstance(cfg, dict):
                    if cfg.get('host'):
                        host = str(cfg['host'])
                    if cfg.get('lang'):
                        lang = str(cfg['lang'])
                elif isinstance(extend, str) and extend.startswith('http'):
                    host = extend
            except Exception:
                if isinstance(extend, str) and extend.startswith('http'):
                    host = extend
        self.host = host.rstrip('/')
        self.lang = lang if lang.startswith('/') else '/' + lang
        self.base = self.host + self.lang
        self.headers = {
            'User-Agent': UA,
            'Cookie': COOKIE,
            'Referer': self.base + '/',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'zh-CN,zh;q=0.9',
            'Accept-Encoding': 'gzip',
        }
        self.categories = [{"type_id": k, "type_name": v} for k, v in MODULES]
        self.filters = {}
        self._cache = {}          # vod_id -> (name, pic, remark)
        self._playcache = {}      # token -> (t, m3u8)
        self._re_card = re.compile(
            r"([A-Za-z0-9\-]+)_content/(\d+)/([^\"'/]+?)\.html")
        self._re_maxpage = re.compile(r"_list/all/(\d+)\.html")

    # ---------------- 基础 ----------------
    def _get(self, url, retry=2, referer=None):
        hdr = dict(self.headers)
        if referer:
            hdr['Referer'] = referer
        for i in range(retry):
            try:
                r = self.fetch(url, headers=hdr)
                code = getattr(r, 'status_code', None)
                if code is None:
                    code = getattr(r, 'status', 200)
                txt = getattr(r, 'text', '') or ''
                if code == 200 and len(txt) > 2500:
                    return txt
                if code == 200 and 'IamOverEighteen' not in txt and txt:
                    return txt
            except Exception:
                pass
            if i < retry - 1:
                time.sleep(0.4)
        return ''

    def _txt(self, s):
        s = htmlmod.unescape(re.sub(r'<[^>]+>', ' ', s or ''))
        return re.sub(r'\s+', ' ', s).strip()

    def _abs(self, u):
        u = (u or '').strip()
        if not u:
            return ''
        if u.startswith('//'):
            return 'https:' + u
        if u.startswith('http'):
            return u
        return self.host + ('' if u.startswith('/') else '/') + u

    # ---------------- 列表解析 ----------------
    def _parse_list(self, html, limit=0):
        out, seen = [], set()
        for m in self._re_card.finditer(html):
            mod, vid, slug = m.group(1), m.group(2), m.group(3)
            if vid in seen:
                continue
            key = '%s_content/%s/%s.html' % (mod, vid, slug)
            if key in seen:
                continue
            seen.add(vid)
            block = html[m.start():m.start() + 1600]
            pic = re.search(r"<img[^>]+src=['\"]([^'\"]+)['\"]", block)
            nm = re.search(r"<h3[^>]*>[\s\S]{0,220}?<a[^>]*>([\s\S]{1,400}?)</a>", block)
            rem = re.search(r"class=['\"]meta['\"]>([^<]{1,24})<", block)
            name = self._txt(nm.group(1)) if nm else vid
            picu = self._abs(pic.group(1)) if pic else ''
            # 过滤占位图
            if picu and ('loading' in picu or picu.endswith('.svg')):
                picu = ''
            # 站点同时有 /s/（缩略）与 /b/（大图）两套，直接换大图更清晰
            if '/s/' in picu:
                picu = picu.replace('/s/', '/b/', 1)
            remark = self._txt(rem.group(1)) if rem else ''
            self._cache[key] = (name, picu, remark)
            out.append({"vod_id": key, "vod_name": name, "vod_pic": picu,
                        "vod_remarks": remark})
            if limit and len(out) >= limit:
                break
        return out

    def _maxpage(self, html, pg):
        n = 0
        for m in self._re_maxpage.finditer(html):
            try:
                n = max(n, int(m.group(1)))
            except Exception:
                pass
        if n <= 0:
            n = pg + 1
        return n

    # ---------------- 首页 ----------------
    def homeContent(self, filter):
        classes = [{"type_id": k, "type_name": v} for k, v in MODULES]
        videos, seen = [], set()
        for mod, _n in MODULES[:2]:
            html = self._get('%s/%s_list/all/1.html' % (self.base, mod))
            for v in self._parse_list(html):
                if v['vod_id'] in seen:
                    continue
                seen.add(v['vod_id'])
                videos.append(v)
        return {"class": classes, "filters": {}, "list": videos[:72]}

    # ---------------- 分类 ----------------
    def categoryContent(self, tid, pg, filter, extend):
        try:
            pg = int(pg or 1)
        except Exception:
            pg = 1
        pg = max(1, pg)
        mod = tid if tid in MOD_IDS else MOD_IDS[0]
        html = self._get('%s/%s_list/all/%d.html' % (self.base, mod, pg))
        videos = self._parse_list(html)
        if not videos and pg == 1:
            html = self._get('%s/%s_random/all/index.html' % (self.base, mod))
            videos = self._parse_list(html)
        return {"page": pg, "pagecount": self._maxpage(html, pg), "limit": 48,
                "total": 999999, "list": videos}

    # ---------------- 详情 ----------------
    def _token_from_page(self, html):
        """从详情页取加密播放串并解出 token"""
        enc = re.search(r"mvarr\['\d+_\d+'\]\s*=\s*\[\['[^']*','([^']+)'", html)
        if not enc:
            return ''
        enc = enc.group(1)
        try:
            xor_m = re.search(r'hadeedg252\s*=\s*(\d+)', html)
            base_m = re.search(r'hcdeedg252\s*=\s*(\d+)', html)
            key_m = re.search(r"argdeqweqweqwe\s*=\s*'([0-9A-Za-z]{8,64})'", html)
            iv_m = re.search(r"hdddedg252\s*=\s*'([0-9A-Za-z]{8,64})'", html)
            xorv = int(xor_m.group(1)) if xor_m else 12
            radix = int(base_m.group(1)) if base_m else 21
            if radix > 25:
                radix = radix % 25
            if radix < 2:
                radix = 21
            key = (key_m.group(1) if key_m else '9e8da99c1723bc8d').encode('utf-8')
            iv = (iv_m.group(1) if iv_m else 'fd38eedca2a55fea').encode('utf-8')
            sep = chr(radix + 97)
            buf = []
            for tok in enc.split(sep):
                if not tok:
                    continue
                v = 0
                bad = False
                for ch in tok:
                    idx = _DIGITS.find(ch)
                    if idx < 0 or idx >= radix:
                        bad = True
                        break
                    v = v * radix + idx
                if bad:
                    continue
                buf.append(chr((v ^ xorv) & 0xFF))
            b64 = ''.join(buf)
            b64 = urllib.parse.unquote(b64)
            raw = base64.b64decode(b64 + '=' * (-len(b64) % 4))
            tok = aes_cbc_decrypt(key, iv, raw)
            return tok.decode('utf-8', 'ignore').strip()
        except Exception:
            return ''

    def detailContent(self, ids):
        vid = ''
        if isinstance(ids, (list, tuple)):
            vid = ids[0] if ids else ''
        else:
            vid = str(ids or '')
        vid = str(vid).strip()
        if not vid:
            return {"list": []}
        if vid.startswith('http'):
            vid = vid.split(self.base + '/')[-1].split(self.lang + '/')[-1]
        url = self.base + '/' + vid.lstrip('/')
        html = self._get(url)
        if not html:
            return {"list": []}

        # 标题
        name = ''
        t = re.search(r'<title>(.*?)</title>', html, re.S)
        if t:
            name = self._txt(t.group(1))
            for rx, rep in _TXT_CLEAN:
                name = rx.sub(rep, name).strip()
        # ld+json
        desc = year = pic = area = ''
        j = re.search(r'<script type="application/ld\+json">([\s\S]*?)</script>', html)
        if j:
            try:
                d = json.loads(j.group(1))
                if not name and d.get('name'):
                    name = self._txt(d.get('name'))
                desc = self._txt(d.get('description') or '')
                year = (d.get('uploadDate') or '')[:10]
                pic = self._abs(d.get('thumbnailUrl') or '')
                area = d.get('keywords') or ''
            except Exception:
                pass
        if not pic:
            p = re.search(r"<img[^>]+src=['\"](https?://[^'\"]+(?:jpg|jpeg|png|webp))['\"]", html)
            if p:
                pic = self._abs(p.group(1))
        cached = self._cache.get(vid)
        if not name and cached:
            name = cached[0]
        if not pic and cached:
            pic = cached[1]

        token = self._token_from_page(html)
        play_url = '正片$' + (token if token else url)

        vod = {
            "vod_id": vid,
            "vod_name": name or vid,
            "vod_pic": pic,
            "vod_year": year,
            "vod_area": '国产' if vid.startswith('dt_content') else '日本',
            "vod_remarks": (cached[2] if cached and len(cached) > 2 else '') or year,
            "vod_actor": '',
            "vod_director": '',
            "vod_content": desc or name,
            "vod_play_from": '18AV',
            "vod_play_url": play_url,
        }
        return {"list": [vod]}

    # ---------------- 播放 ----------------
    def playerContent(self, flag, pid, vipFlags):
        pid = str(pid or '').strip()
        headers = {'User-Agent': UA, 'Referer': self.base + '/'}
        # 命中缓存
        c = self._playcache.get(pid)
        if c and time.time() - c[0] < 600:
            return {"parse": 0, "playUrl": "", "url": c[1], "header": headers}
        if pid.startswith('http'):
            return {"parse": 0, "playUrl": "", "url": pid, "header": headers}
        if not pid or '/' in pid:
            return {"parse": 1, "playUrl": pid, "url": pid, "header": headers}

        m3u8 = ''
        for res in ('1080', '720'):
            u = '%s/js/player/play.php?numresolution=%s&id=%s' % (self.host, res, pid)
            html = self._get(u, referer=self.base + '/')
            if not html:
                continue
            cands = re.findall(r"src\s*:\s*['\"](https?://[^'\"]+?\.m3u8[^'\"]*)['\"]", html)
            if not cands:
                cands = re.findall(r"['\"](https?://[^'\"\s]+?\.m3u8[^'\"\s]*)['\"]", html)
            if cands:
                # 优先体积最大（/1/ 通常是高清）
                m3u8 = sorted(set(cands))[0]
                if '/1/' in ' '.join(cands):
                    for x in cands:
                        if '/1/' in x:
                            m3u8 = x
                            break
                break
        if m3u8:
            self._playcache[pid] = (time.time(), m3u8)
            return {"parse": 0, "playUrl": "", "url": m3u8, "header": headers}
        # 兜底：交给播放器/嗅探
        return {"parse": 1, "playUrl": pid, "url": pid, "header": headers}

    # ---------------- 搜索 ----------------
    def searchContent(self, key, quick, pg="1"):
        try:
            pg = int(pg or 1)
        except Exception:
            pg = 1
        pg = max(1, pg)
        kw = urllib.parse.quote(str(key or '').strip())
        html = self._get('%s/%s_search/all/%s/%d.html' % (self.base, SEARCH_SCOPE, kw, pg))
        videos = self._parse_list(html)
        if not videos:
            # 换模块范围再试一次
            for mod in ('uncensored', 'chinese', 'censored'):
                html = self._get('%s/%s_search/all/%s/%d.html' % (self.base, mod, kw, pg))
                videos = self._parse_list(html)
                if videos:
                    break
        return {"list": videos}
