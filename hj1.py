# -*- coding: utf-8 -*-

import json
import re
import sys
from base64 import b64encode, b64decode
from html import unescape
from urllib.parse import urljoin, quote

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
            'class': [],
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
