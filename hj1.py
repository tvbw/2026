# -*- coding: utf-8 -*-

import json
import re
import sys
from base64 import b64encode, b64decode
from html import unescape
from urllib.parse import urljoin, quote, unquote  # 已补 unquote（关联页模板依赖）

import requests
from bs4 import BeautifulSoup
from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad

sys.path.append('..')
from base.spider import Spider


class Spider(Spider):
    # 站点会从 hjsqw.com 重定向到 hjsqn.com，直接使用新域名避免 Referer/跳转问题
    host = 'https://hjsqn.com'

    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36',
        'Referer': 'https://hjsqn.com/',
        'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
    }

    def init(self, extend=''):
        self.proxies = json.loads(extend).get('proxy', {}) if extend else {}

    def getName(self):
        return 'hjsqw'

    # ---------- http ----------
    def abs_url(self, href: str) -> str:
        return urljoin(self.host + '/', href or '')

    def fetch(self, url: str, params=None) -> str:
        try:
            r = requests.get(url, headers=self.headers, params=params, proxies=self.proxies, timeout=15)
            r.encoding = 'utf-8'
            return r.text or ''
        except Exception:
            return ''

    def soup(self, html: str) -> BeautifulSoup:
        return BeautifulSoup(html or '', 'lxml')

    def build_list_url(self, tid: str, pg: str) -> str:
        tid = tid or '/'
        if not tid.startswith('/'):
            tid = '/' + tid
        if not tid.endswith('/'):
            tid += '/'
        if int(pg) <= 1:
            return self.abs_url(tid)
        if tid == '/':
            return self.abs_url(f'/page/{pg}/')
        return self.abs_url(f'{tid}page/{pg}/')

    # ---------- img proxy + decrypt (AES only) ----------
    def e64(self, text: str) -> str:
        return b64encode(str(text).encode()).decode()

    def d64(self, text: str) -> str:
        return b64decode(str(text).encode()).decode()

    def proxy_img(self, img_url: str) -> str:
        if not img_url:
            return ''
        if not str(img_url).startswith('http'):
            img_url = self.abs_url(img_url)
        return f"{self.getProxyUrl()}&url={self.e64(img_url)}&type=img"

    def aesimg(self, data: bytes) -> bytes:
        if not data or len(data) < 16:
            return data
        if data.startswith(b'\xff\xd8') or data.startswith(b'\x89PNG') or data.startswith(b'GIF8'):
            return data

        keys = [
            (b'f5d965df75336270', b'97b60394abc2fbe1'),
            (b'75336270f5d965df', b'abc2fbe197b60394'),
        ]
        for k, v in keys:
            try:
                dec = unpad(AES.new(k, AES.MODE_CBC, v).decrypt(data), 16)
                if dec.startswith(b'\xff\xd8') or dec.startswith(b'\x89PNG') or dec.startswith(b'GIF8'):
                    return dec
            except Exception:
                pass
            try:
                dec = unpad(AES.new(k, AES.MODE_ECB).decrypt(data), 16)
                if dec.startswith(b'\xff\xd8') or dec.startswith(b'\x89PNG') or dec.startswith(b'GIF8'):
                    return dec
            except Exception:
                pass
        return data

    # ---------- home ----------
    def homeContent(self, filter):
        html = self.fetch(self.host + '/')
        return {
            'class': [
                {'type_name': '海角首页', 'type_id': '/'},
                {'type_name': '海角热门', 'type_id': '/sort/hot/'},
                {'type_name': '今日更新', 'type_id': '/sort/today/'},
                {'type_name': '海角探花', 'type_id': '/category/hjth/'},
                {'type_name': '海角网黄', 'type_id': '/category/hjwh/'},
                {'type_name': '海角看片', 'type_id': '/category/kpzq/'},
                {'type_name': '海角吃瓜', 'type_id': '/category/hjcg/'},
                {'type_name': '海角原创', 'type_id': '/category/hjyc/'},
                {'type_name': '海角乱伦', 'type_id': '/category/hjll/'},
            ],
            'filters': {},
            'list': self._parse_video_list(html),
        }

    # ---------- list (精准：仅 .xqbj-list-rows) ----------
    def _parse_video_list(self, html: str):
        s = self.soup(html)
        videos = []
        seen = set()

        for a in s.select('.xqbj-list-rows a[href^="/archives/"]'):
            href = a.get('href') or ''
            if not href or 'embed' in href:
                continue
            if re.match(r'^/archives/\d+$', href):
                href += '/'
            if href in seen:
                continue

            title = (a.get('title') or '').strip()
            if not title:
                t = a.select_one('.xqbj-list-rows-image-title')
                title = t.get_text(' ', strip=True) if t else ''
            title = re.sub(r'\s+', ' ', title).strip()
            if not title:
                continue

            img = a.select_one('img[z-image-loader-url]')
            cover = (img.get('z-image-loader-url') if img else '') or ''

            seen.add(href)
            videos.append({
                'vod_id': href,
                'vod_name': title,
                'vod_pic': self.proxy_img(cover),
                'vod_remarks': '',
                'vod_tag': '',
                'style': {"type": "rect", "ratio": 1.01},
            })

        return videos

    def _parse_pagecount(self, tid: str, html: str) -> int:
        if not tid:
            tid = '/'
        if not tid.startswith('/'):
            tid = '/' + tid
        if not tid.endswith('/'):
            tid += '/'

        patt = re.escape(tid) + r'page/(\d+)/'
        pages = [int(x) for x in re.findall(patt, html)]
        return max(pages) if pages else 1

    # ---------- category/detail/player ----------
    def categoryContent(self, tid, pg, filter, extend):
        url = self.build_list_url(tid, pg)
        html = self.fetch(url)
        return {
            'list': self._parse_video_list(html),
            'page': pg,
            'pagecount': self._parse_pagecount(tid, html),
            'limit': 90,
            'total': 999999,
        }

    def detailContent(self, ids):
        vid = ids[0]
        url = self.abs_url(vid)
        html = self.fetch(url)
        s = self.soup(html)

        m = re.search(r'/archives/(\d+)', url)
        video_id = m.group(1) if m else ''

        title = (s.select_one('h1').get_text(strip=True) if s.select_one('h1') else '')
        if not title and s.title:
            title = s.title.get_text(strip=True)

        pic = ''
        og = s.select_one('meta[property="og:image"]')
        if og:
            pic = og.get('content') or ''
        if not pic:
            img = s.select_one('img[z-image-loader-url]')
            if img:
                pic = img.get('z-image-loader-url') or ''

        # 1) 标签：.tags-group2 a[href^="/tag/"] -> vod_content (a=cr:)
        tag_links = []
        tg = s.select_one('.tags-group2')
        if tg:
            for a in tg.select('a[href^="/tag/"]'):
                name = a.get_text(strip=True)
                href = a.get('href') or ''
                if name and href:
                    tag_links.append(f'[a=cr:{json.dumps({"id": href, "name": name})}/]{name}[/a]')

        # 2) 演员：可点击，写入 vod_actor
        actors = []
        author_wrap = s.select_one('.novel-info .text-title a[href^="/author/"]')
        if author_wrap:
            name_el = author_wrap.select_one('h2')
            name = (name_el.get_text(strip=True) if name_el else '').strip()
            href = (author_wrap.get('href') or '').strip()
            if name and href:
                actors.append(f'[a=cr:{json.dumps({"id": href, "name": name})}/]{name}[/a]')
        else:
            nu = s.select_one('.novel-info .nav-user')
            if nu:
                for a in nu.select('a[href^="/author/"]'):
                    name_el = a.select_one('h2')
                    name = (name_el.get_text(strip=True) if name_el else '').strip()
                    href = (a.get('href') or '').strip()
                    if name and href:
                        actors.append(f'[a=cr:{json.dumps({"id": href, "name": name})}/]{name}[/a]')

        # 3) 解析 dplayer 配置，直接拿视频地址（参考附件1）
        video_plays = []
        used_urls = set()
        dplayers = s.select('.dplayer[data-config]')
        for index, node in enumerate(dplayers, start=1):
            try:
                conf = json.loads(unescape(node.get('data-config') or ''))
            except Exception:
                conf = {}
            video = conf.get('video') if isinstance(conf, dict) else {}
            if not isinstance(video, dict):
                continue
            h264 = (video.get('url') or '').strip()
            h265 = (video.get('h_265') or video.get('h265') or '').strip()
            if h264 and not h264.startswith(('http://', 'https://')):
                h264 = self.abs_url(h264)
            if h265 and not h265.startswith(('http://', 'https://')):
                h265 = self.abs_url(h265)
            multi = len(dplayers) > 1
            if h264 and h264 not in used_urls:
                used_urls.add(h264)
                name = f'视频{index} H264' if multi else 'H264原画'
                video_plays.append(f'{name}${h264}')
            if h265 and h265 not in used_urls:
                used_urls.add(h265)
                name = f'视频{index} H265' if multi else 'H265原画'
                video_plays.append(f'{name}${h265}')

        # 无 dplayer 配置时回退到旧逻辑：标题$帖子ID，由 playerContent 走 embed 解析
        play_url = '#'.join(video_plays) if video_plays else f'{title}${video_id}'

        vod = {
            'vod_name': title,
            'vod_pic': self.proxy_img(pic),
            'vod_play_from': '海角',
            'vod_play_url': play_url,
        }
        if tag_links:
            vod['vod_content'] = ' '.join(tag_links)
        if actors:
            vod['vod_actor'] = ' '.join(actors)

        return {'list': [vod]}

    def searchContent(self, key, quick, pg='1'):
        params = {'text': key}
        if int(pg) > 1:
            params['p'] = pg
        html = self.fetch(self.host + '/search', params=params)
        return {'list': self._parse_video_list(html), 'page': pg}

    def playerContent(self, flag, id, vipFlags):
        value = str(id or '').strip()

        # 兼容旧格式：id 不是 http 地址时，通过 embed 接口解析出真实视频地址
        if not value.startswith(('http://', 'https://')):
            embed_url = f'{self.host}/archives/embed/?id={value}'
            html = self.fetch(embed_url)
            video_url = ''
            m = re.search(r"data-config='([^']+)'", html)
            if m:
                try:
                    conf = json.loads(unescape(m.group(1)))
                    video_url = (conf.get('video') or {}).get('url') or ''
                except Exception:
                    pass
            if not video_url:
                m2 = re.search(r'(https?://[^\s"\']+\.(?:m3u8|mp4)(?:\?[^"\']*)?)', html)
                if m2:
                    video_url = m2.group(1)
            if not video_url.startswith(('http://', 'https://')):
                return {'parse': 1, 'playUrl': '', 'url': self.host + '/', 'header': self.headers}
            value = video_url

        result = {
            'parse': 0,
            'playUrl': '',
            'url': value,
            'header': {
                'User-Agent': self.headers['User-Agent'],
                'Accept-Encoding': 'identity',
                'Referer': self.host + '/',
                'Origin': self.host,
            },
        }
        if '.m3u8' in value.lower():
            result['url'] = self.getProxyUrl() + '&type=hjsqn_m3u8&url=' + quote(value, safe='')
            result['type'] = 'm3u8'
            result['format'] = 'application/x-mpegURL'
            result['contentType'] = 'application/x-mpegURL'
        return result

    def localProxy(self, param):
        media_type = str(param.get('type') or '')
        if media_type in ('hjsqn_m3u8', 'hjsqn_media'):
            return self._media_proxy(param, media_type)
        if media_type != 'img':
            return [404, 'text/plain', b'']
        try:
            url = param.get('url')
            if not url:
                return [404, 'text/plain', b'']

            real_url = url if str(url).startswith('http') else self.d64(url)
            r = requests.get(real_url, headers=self.headers, proxies=self.proxies, timeout=15)
            content = self.aesimg(r.content or b'')

            ctype = 'image/jpeg'
            if content.startswith(b'\x89PNG'):
                ctype = 'image/png'
            elif content.startswith(b'GIF8'):
                ctype = 'image/gif'
            return [200, ctype, content]
        except Exception:
            return [404, 'text/plain', b'']

    # ---------- 媒体代理（参考附件1移植） ----------
    def _media_proxy(self, param, media_type):
        media_url = str(param.get('url') or '').strip()
        if not media_url.startswith(('http://', 'https://')):
            return [500, 'text/plain; charset=utf-8', b'invalid media url']
        try:
            r = requests.get(
                media_url,
                headers={
                    'User-Agent': self.headers['User-Agent'],
                    'Accept': '*/*',
                    # 该 CDN 的 gzip 分支会返回不可播放的 H264 载荷，
                    # 必须强制 identity 拿到站点原始的 Base64 清单
                    'Accept-Encoding': 'identity',
                    'Referer': self.host + '/',
                    'Origin': self.host,
                },
                proxies=self.proxies,
                timeout=35,
                allow_redirects=True,
            )
            r.raise_for_status()
            content = r.content

            if media_type == 'hjsqn_m3u8':
                content = self._decode_hls_manifest(content)
                if not content.lstrip().startswith(b'#EXTM3U'):
                    return [500, 'text/plain; charset=utf-8', b'invalid hls manifest']
                playlist = content.decode('utf-8-sig', errors='replace')
                lines = []
                for line in playlist.splitlines():
                    value = line.strip()
                    if value.startswith('#') and 'URI="' in value:
                        line = re.sub(
                            r'URI="([^"]+)"',
                            lambda match: 'URI="%s"' % urljoin(r.url, match.group(1)),
                            line,
                        )
                        lines.append(line)
                        continue
                    if value and not value.startswith('#'):
                        lines.append(urljoin(r.url, value))
                    else:
                        lines.append(line)
                body = ('\n'.join(lines) + '\n').encode('utf-8')
                return [200, 'application/vnd.apple.mpegurl', body, {
                    'Content-Type': 'application/vnd.apple.mpegurl',
                    'Cache-Control': 'no-cache',
                    'Access-Control-Allow-Origin': '*',
                }]

            content_type = str(r.headers.get('Content-Type') or '').lower()
            if content.startswith(b'\x47'):
                content_type = 'video/mp2t'
            elif not content_type or content_type == 'image/jpeg':
                content_type = 'application/octet-stream'
            return [200, content_type, content, {
                'Cache-Control': 'no-cache',
                'Access-Control-Allow-Origin': '*',
            }]
        except Exception:
            return [500, 'text/plain; charset=utf-8', b'media proxy failed']

    @staticmethod
    def _decode_hls_manifest(content):
        """解开站点嵌套的 Base64 H264 清单响应。"""
        value = bytes(content or '').strip()
        for _ in range(3):
            if value.lstrip().startswith(b'#EXTM3U'):
                return value
            match = re.match(rb'[A-Za-z0-9+/]+={0,2}', value)
            if not match:
                break
            encoded = match.group(0)
            # CDN 可能返回加密/二进制错误体，不能盲目前缀解码
            if len(encoded) < 16 or len(encoded) < len(value) * 0.9:
                break
            encoded += b'=' * ((4 - len(encoded) % 4) % 4)
            try:
                decoded = b64decode(encoded, validate=False)
            except Exception:
                break
            if not decoded or decoded == value:
                break
            value = decoded.strip()
        return value

    # ---------- unused placeholders ----------
    def isVideoFormat(self, url):
        pass

    def manualVideoCheck(self):
        pass

    def destroy(self):
        pass

    def homeVideoContent(self):
        pass

    def liveContent(self, url):
        pass


# ==================================================================
# ==================== 关联页推荐 通用模板 v2 =======================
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

    # ---------- 解析配置 ----------
    MAX_ITEMS       = int(opts.get("max_items", 20))
    ONLY_FIRST_SRC  = bool(opts.get("only_first_src", False))
    NID_PREFIX      = opts.get("nid_prefix", "nid:")
    PAGE_LIMIT      = max(1, int(opts.get("cache_page_limit", 30)))
    SRC_LIMIT       = max(1, int(opts.get("cache_src_limit", 50)))

    # ---------- 保存原始方法（后续包装会调用它们） ----------
    _orig_init    = getattr(_C, "init", None)
    _orig_home    = getattr(_C, "homeContent", None)
    _orig_homev   = getattr(_C, "homeVideoContent", None)
    _orig_cate    = getattr(_C, "categoryContent", None)
    _orig_detail  = getattr(_C, "detailContent", None)
    _orig_search  = getattr(_C, "searchContent", None)
    _orig_searchp = getattr(_C, "searchContentPage", None)
    _orig_player  = getattr(_C, "playerContent", None)

    # ==============================================================
    # 内部工具函数
    # ==============================================================
    def _ensure(self):
        """懒初始化缓存属性（不污染 __init__）"""
        if not hasattr(self, "page_cache"):
            self.page_cache = {}      # key -> [item, ...]
            self.page_index = {}      # vod_id -> key
            self.page_keys  = []      # 有序 key 列表（用于淘汰）
            self._src_cache = {}      # vod_id -> [(线路名, [(集名, url), ...]), ...]

    def _clean(s):
        """清洗名字里的分隔符，防止破坏 $$$ / # / $ 结构"""
        return str(s or "").replace("$", " ").replace("#", " ").strip()

    def _enc(s):
        try: return quote(str(s or ""), safe="")
        except Exception: return str(s or "")

    def _dec(s):
        try: return unquote(str(s or ""))
        except Exception: return str(s or "")

    def _cache_page(self, key, items):
        """登记一个列表页的 items，供关联查询"""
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
        # 淘汰最老的
        while len(self.page_keys) > PAGE_LIMIT:
            old = self.page_keys.pop(0)
            self.page_cache.pop(old, None)

    def _page_of(self, vid):
        """根据 vod_id 找到它所在的列表页 items"""
        _ensure(self)
        key = self.page_index.get(str(vid))
        return list(self.page_cache.get(key, [])) if key in self.page_cache else []

    def _as_result(r):
        """原方法返回 dict / json str / None，统一转 dict"""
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
        """
        解析 vod_play_from / vod_play_url（标准 CPS 格式）
          线路之间用 $$$  分隔
          集数之间用 #    分隔
          名称和地址用 $  分隔
        返回 [(线路名, [(集名, url), ...]), ...]
        """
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
        """安全调用原 detailContent（兼容 list / str 两种签名）"""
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
        """获取并缓存某个 vid 的播放源"""
        _ensure(self)
        vid = str(vid)
        if vid in self._src_cache:
            return self._src_cache[vid]
        r = self._pl_call_detail(vid)
        vod = ((r.get("list") or [None])[0]) or {}
        src = _split_sources(vod)
        # 淘汰
        if len(self._src_cache) >= SRC_LIMIT:
            try:
                self._src_cache.pop(next(iter(self._src_cache)))
            except Exception:
                pass
        self._src_cache[vid] = src
        return src

    def _item_parts(self, it, src_idx, current_sources, current_vid):
        """
        为单个关联 item 生成播放项（name$url 格式）

        - 如果 it 就是当前视频本身 → 展开它的所有集数
        - 否则 → 挂 nid 伪协议，点击时再回查真实地址
        """
        iid = str(it.get("vod_id") or "")
        if not iid:
            return []
        name = _clean(it.get("vod_name") or iid) or iid
        if iid == str(current_vid):
            # 当前视频：展开它自己的多集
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
            # 当前视频本身没解析出地址（极少见）→ 也挂 nid 回查
            return ["%s$%s%s" % (name, NID_PREFIX, _enc(iid))]
        # 关联视频：挂伪协议
        return ["%s$%s%s" % (name, NID_PREFIX, _enc(iid))]

    def _apply_playlist(self, vid, vod, items):
        """
        核心：把同页 items 拼进当前 vod 的播放源里

        v2 改进：sources 为空（detailContent 本身失败）时直接返回原 vod，
                  不再伪造假的 nid 源 → 避免播放页显示无用关联项
        """
        sources = _split_sources(vod)
        _ensure(self)
        self._src_cache[str(vid)] = sources
        if not items or not sources:
            return vod
        # 排序：当前视频优先
        ordered = [x for x in items if str(x.get("vod_id")) == str(vid)]
        ordered += [x for x in items if str(x.get("vod_id")) != str(vid)]
        # 去重
        plist, seen = [], set()
        for it in ordered:
            iid = str(it.get("vod_id") or "")
            if not iid or iid in seen:
                continue
            seen.add(iid)
            plist.append(it)
        if not plist:
            return vod
        # 决定挂哪几条线路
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

    # ==============================================================
    # 包装后的对外方法
    # ==============================================================
    def init(self, *a, **kw):
        _ensure(self)
        if _orig_init:
            return _orig_init(self, *a, **kw)

    def homeContent(self, *a, **kw):
        _ensure(self)
        r = _orig_home(self, *a, **kw) if _orig_home else {}
        try: _cache_page(self, ("home",), _as_result(r).get("list"))
        except Exception: pass
        return r

    def homeVideoContent(self, *a, **kw):
        _ensure(self)
        r = _orig_homev(self, *a, **kw) if _orig_homev else {"list": []}
        try: _cache_page(self, ("homev",), _as_result(r).get("list"))
        except Exception: pass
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
        except Exception: pass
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
        except Exception: pass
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
        except Exception: pass
        return r

    def detailContent(self, ids, *a, **kw):
        _ensure(self)
        # 解包 ids（兼容 list / str 两种调用方式）
        if isinstance(ids, (list, tuple)):
            vid = str(ids[0]) if ids else ""
            call_ids = list(ids)
        else:
            vid = str(ids)
            call_ids = [vid]
        # nid: 伪协议解码
        if vid.startswith(NID_PREFIX):
            vid = _dec(vid[len(NID_PREFIX):])
            call_ids[0] = vid
        cached = _page_of(self, vid)
        # 调原 detailContent
        if _orig_detail:
            try:
                r = _orig_detail(self, call_ids, *a, **kw)
            except TypeError:
                r = _orig_detail(self, call_ids)
        else:
            r = {"list": []}
        # 挂关联推荐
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
        # nid: 伪协议 → 解码 + 回查真实地址
        if s.startswith(NID_PREFIX):
            vid = _dec(s[len(NID_PREFIX):])
            sources = self._pl_load_src(vid)
            real = ""
            if sources:
                # 优先匹配同名线路
                picked = None
                for name, eps in sources:
                    if str(name) == str(flag) and eps:
                        picked = eps
                        break
                if not picked:
                    picked = sources[0][1]
                if picked:
                    real = picked[0][1]
            # v2 改进：回查失败时不再用原始 vid 硬塞（会污染原播放器）
            #          改为返回明确的空 url，让播放器提示错误
            if not real:
                return {"parse": 0, "jx": 0, "url": "", "err": "关联播放失败"}
            id = real
        # 交给原 playerContent
        if not _orig_player:
            return {"parse": 0, "url": id}
        try:
            return _orig_player(self, flag, id, vipFlags, *a, **kw)
        except TypeError:
            try:
                return _orig_player(self, flag, id, vipFlags)
            except TypeError:
                return _orig_player(self, flag, id)

    # ==============================================================
    # 绑定到目标类
    # ==============================================================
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
# 【改这里】调用入口：当前类名就是 Spider，无需修改
#   常用参数（不传就用默认值）：
#     max_items=20          关联项上限，0=不限
#     only_first_src=False  多线路时只在第一条挂关联，避免重复
#     nid_prefix="nid:"     伪协议前缀，某些播放器不认可改成 "pl:"
#     enable=True           总开关
# ==================================================================
try:
    _install_playlist_extension(Spider)
except Exception:
    pass
# ==================================================================
# ==================== 关联页推荐 模板结束 ==========================
# ==================================================================
