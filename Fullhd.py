import requests
from bs4 import BeautifulSoup
import re
from base.spider import Spider
import sys
import json
import base64
import urllib.parse
from Crypto.Cipher import ARC4
from Crypto.Util.Padding import unpad
import binascii
import time
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

sys.path.append('..')
xurl = "https://www.fullhd.to"
headerx = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 6.1; WOW64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/50.0.2661.87 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
    'Accept-Language': 'zh-CN,zh;q=0.9',
    'Referer': 'https://www.fullhd.to/',
}
pm = ''

# -------------------------- 全局配置参数 --------------------------
_PINFO_TTL = 900        # 视频源缓存15分钟
_LIST_CACHE_TTL = 120   # 首页/列表缓存2分钟
_HTML_TIMEOUT = 8
_HEAD_TIMEOUT = 1.8
# urllib3 重试策略：4xx不重试；5xx/超时/连接错误重试，指数退避
_RETRY_STRATEGY = Retry(
    total=2,
    backoff_factor=0.4,
    status_forcelist=[500, 502, 503, 504],
    allowed_methods=["GET", "HEAD"],
    raise_on_status=False
)

class Spider(Spider):
    global xurl
    global headerx

    def getName(self):
        return "首页"

    def init(self, extend):
        self._sess = None
        self._pinfo = None  # 视频播放源缓存 (vid_num, src_list, cookies_str, timestamp)
        # 首页、分类列表内存缓存 key:url -> (resp_text, expire_time)
        self._list_cache = {}
        pass

    # ========== 连接层：带重试、连接池复用session ==========
    def _get_session(self):
        if self._sess is None:
            sess = requests.Session()
            adapter = HTTPAdapter(
                pool_connections=10,
                pool_maxsize=10,
                max_retries=_RETRY_STRATEGY
            )
            sess.mount("http://", adapter)
            sess.mount("https://", adapter)
            sess.headers.update(headerx)
            self._sess = sess
        return self._sess

    # ========== 缓存工具：列表页缓存读取/写入 ==========
    def _cache_get(self, cache_key):
        item = self._list_cache.get(cache_key)
        if not item:
            return None
        text, expire_ts = item
        if time.time() > expire_ts:
            del self._list_cache[cache_key]
            return None
        return text

    def _cache_set(self, cache_key, text):
        expire = time.time() + _LIST_CACHE_TTL
        self._list_cache[cache_key] = (text, expire)

    # ========== 11.py移植画质过滤逻辑 ==========
    def _filter_sources(self, srcs):
        """只保留720p/1080p；2160p视作1080p；720p排在首位默认播放"""
        out, seen = [], set()
        for u, l in srcs:
            nl = (l or "").strip().lower()
            if nl == "2160p":
                nl = "1080p"
            if nl not in ("720p", "1080p") or nl in seen:
                continue
            seen.add(nl)
            out.append((u, nl))
        out.sort(key=lambda x: 0 if x[1] == "720p" else 1)
        return out

    def _resolve_head(self, url):
        """预解析302跳转地址；超时直接返回原url，不阻塞起播；使用session复用连接"""
        if not url or not url.startswith("http"):
            return url
        sess = self._get_session()
        try:
            r = sess.head(url, timeout=_HEAD_TIMEOUT, allow_redirects=True)
            if r.status_code in (200, 206) and r.url:
                return r.url
        except Exception:
            pass
        return url

    def _make_play(self, pinfo, flag):
        """组装播放器返回数据；缓存命中时0网络IO"""
        hdr = headerx.copy()
        ck = pinfo[2]
        if ck:
            hdr["Cookie"] = ck
        for su, lab in pinfo[1]:
            if lab == flag:
                return {"parse": 0, "url": su, "header": hdr}
        if pinfo[1]:
            return {"parse": 0, "url": pinfo[1][0][0], "header": hdr}
        return {"url": ""}

    def isVideoFormat(self, url):
        pass

    def manualVideoCheck(self):
        pass

    def extract_middle_text(self, text, start_str, end_str, pl, start_index1: str = '', end_index2: str = ''):
        # 【完全保留原始代码，不做修改，防止解析逻辑错乱页面空白】
        if pl == 3:
            plx = []
            while True:
                start_index = text.find(start_str)
                if start_index == -1:
                    break
                end_index = text.find(end_str, start_index + len(start_str))
                if end_index == -1:
                    break
                middle_text = text[start_index + len(start_str):end_index]
                plx.append(middle_text)
                text = text.replace(start_str + middle_text + end_str, '')
            if len(plx) > 0:
                purl = ''
                for i in range(len(plx)):
                    matches = re.findall(start_index1, plx[i])
                    output = ""
                    for match in matches:
                        match3 = re.search(r'(?:^|[^0-9])(\d+)(?:[^0-9]|$)', match[1])
                        if match3:
                            number = match3.group(1)
                        else:
                            number = 0
                        if 'http' not in match[0]:
                            output += f"#{'📽️' + match[1]}${number}{xurl}{match[0]}"
                        else:
                            output += f"#{'📽️' + match[1]}${number}{match[0]}"
                    output = output[1:]
                    purl = purl + output + "$$$"
                purl = purl[:-3]
                return purl
            else:
                return ""
        else:
            start_index = text.find(start_str)
            if start_index == -1:
                return ""
            end_index = text.find(end_str, start_index + len(start_str))
            if end_index == -1:
                return ""
        if pl == 0:
            middle_text = text[start_index + len(start_str):end_index]
            return middle_text.replace("\\", "")
        if pl == 1:
            middle_text = text[start_index + len(start_str):end_index]
            matches = re.findall(start_index1, middle_text)
            if matches:
                jg = ' '.join(matches)
                return jg
        if pl == 2:
            middle_text = text[start_index + len(start_str):end_index]
            matches = re.findall(start_index1, middle_text)
            if matches:
                new_list = [f'✨{item}' for item in matches]
                jg = '$$$'.join(new_list)
                return jg

    def homeContent(self, filter):
        # 分类静态数据，完全原样保留
        result = {}
        result = {"class": [
       {"type_id": "latest-updates", "type_name": "新"},
        {"type_id": "top-rated", "type_name": "佳"},
        {"type_id": "most-popular", "type_name": "热"},
        {"type_id": "sites/kink-classics/", "type_name": "King"},
        {"type_id": "networks/brazzers-com/", "type_name": "Br"},
        {"type_id": "networks/private/", "type_name": "PR"},
        {"type_id": "networks/bangbros", "type_name": "Ba"},
        {"type_id": "networks/blacked/", "type_name": "Bl"},
        {"type_id": "categories/pregnant/", "type_name": "孕"}, 
        {"type_id": "categories/19-years-old/", "type_name": "嫩"},
        {"type_id": "categories/granny/", "type_name": "奶"},
        {"type_id": "categories/grandpa/", "type_name": "爷"},
        {"type_id": "categories/gagging", "type_name": "重"},
        {"type_id": "sites/vk-studio/", "type_name": "肛专"},
        {"type_id": "categories/threesome", "type_name": "三人"},
        {"type_id": "categories/public", "type_name": "公共"},
        {"type_id": "categories/swap", "type_name": "互换"},
        {"type_id": "categories/cumplay", "type_name": "多人"},
        {"type_id": "categories/anal-orgasm/", "type_name": "肛射"},
        {"type_id": "categories/anal/", "type_name": "休闲"},
        {"type_id": "sites/glory-hole/", "type_name": "墙洞"},
        {"type_id": "categories/gangbang/", "type_name": "群交"},
        {"type_id": "sites/kink-classics/", "type_name": "群干"},
        {"type_id": "categories/pov/", "type_name": "乳"},
        {"type_id": "categories/horror/", "type_name": "恐"},
        {"type_id": "sites/device-bondage/", "type_name": "虐"},
        {"type_id": "categories/yoga", "type_name": "瑜伽"},
        {"type_id": "categories/maid", "type_name": "女佣"},
       {"type_id": "categories/rough-sex", "type_name": "粗暴"},
        {"type_id": "categories/mmf/", "type_name": "群3"},
        {"type_id": "categories/mmmf", "type_name": "群5"},
       {"type_id": "categories/oiled/", "type_name": "推油"},
        {"type_id": "sites/pure-mature/", "type_name": "追"}, 
        {"type_id": "categories/ass-to-mouth", "type_name": "肛口"},
       {"type_id": "categories/anal-play", "type_name": "肛游"},
        {"type_id": "categories/first-anal", "type_name": "肛初"},
        {"type_id": "categories/striptease", "type_name": "脱衣"},
        {"type_id": "categories/mom", "type_name": "妈妈"},
        {"type_id": "female-orgasm", "type_name": "高潮"},
        {"type_id": "categories/cougar", "type_name": "徐娘"},
        {"type_id": "categories/doctor", "type_name": "原画"},
        {"type_id": "categories/jav-uncensored", "type_name": "日本"},
        {"type_id": "categories/ffm", "type_name": "4人"},
        {"type_id": "categories/cheating", "type_name": "出轨"},
        {"type_id": "categories/stepmom", "type_name": "继母"},
        {"type_id": "categories/police", "type_name": "警察"},
        {"type_id": "categories/group-sex", "type_name": "集体"},
        {"type_id": "categories/flogging", "type_name": "鞭打"},
        {"type_id": "networks/tushy-com/", "type_name": "Tu"},
        {"type_id": "networks/mylf-com", "type_name": "My"},
        {"type_id": "sites/my-dirty-maid/", "type_name": "Ma"},
        {"type_id": "categories/shaved/", "type_name": "剃毛"},
        {"type_id": "categories/slave/", "type_name": "奴"},
        {"type_id": "categories/cumshot/", "type_name": "内"},
        {"type_id": "categories/creampie/", "type_name": "体"},
        {"type_id": "sites/fake-taxi/", "type_name": "车"}, 
        {"type_id": "sites/passion-hd/", "type_name": "Pa"},
        {"type_id": "sites/lubed/", "type_name": "Lu"},
        {"type_id": "sites/tiny-4k/", "type_name": "T4K"},
        {"type_id": "sites/exotic-4k/", "type_name": "E4K"},
        {"type_id": "categories/jav-uncensored", "type_name": "JAV"},
        {"type_id": "categories/beach/", "type_name": "Be"},
        {"type_id": "networks/teamskeet-com", "type_name": "Tk"},
        {"type_id": "networks/tushy-com", "type_name": "Tu"},
        {"type_id": "networks/mofos-com", "type_name": "Mo"},
        {"type_id": "networks/private", "type_name": "Pr"},
        {"type_id": "networks/rk-com", "type_name": "Rk"},
        {"type_id": "sites/latina-girlx/", "type_name": "拉丁"},
        {"type_id": "sites/blacked/", "type_name": "黑白1"},
        {"type_id": "categories/bbc-big-black-cock/", "type_name": "黑白2"},
        {"type_id": "sites/stranded-teens/", "type_name": "外"},
        {"type_id": "categories/double-penetration/", "type_name": "双1"},
        {"type_id": "sites/dp-fanatics/", "type_name": "双2"},
        {"type_id": "categories/ass-fingering/", "type_name": "指"}, 
        {"type_id": "categories/fisting/", "type_name": "拳"},
        {"type_id": "categories/squirt/", "type_name": "潮"},
       {"type_id": "categories/double-pussy/", "type_name": "双"},
       {"type_id": "categories/bbc-big-black-cock/", "type_name": "屌"},
        {"type_id": "categories/rimming/", "type_name": "舔"},
        {"type_id": "categories/pussy-licking/", "type_name": "屄"},
        {"type_id": "sites/pure-mature/", "type_name": "白白"},
        {"type_id": "categories/gaping/", "type_name": "洞口"},
        {"type_id": "categories/shemale/", "type_name": "人妖"},
        {"type_id": "categories/shemale-fuck-guy/", "type_name": "干男"},
        {"type_id": "categories/shemale-fuck-shemale/", "type_name": "伪娘"},
        {"type_id": "categories/asian/", "type_name": "亚洲"},
        {"type_id": "categories/thai/", "type_name": "泰国"},
        {"type_id": "categories/jav-uncensored/", "type_name": "日本"},
        {"type_id": "categories/italian/", "type_name": "意哥"},
        {"type_id": "categories/brazilian/", "type_name": "巴西"},   
        {"type_id": "categories/mexican/", "type_name": "墨哥"},   
        {"type_id": "categories/latina/", "type_name": "拉美"},   
        {"type_id": "categories/hijab/", "type_name": "穆斯"},    
        {"type_id": "categories/cfnm", "type_name": "cfnm"}, 
        {"type_id": "networks/naughtyamerica-com", "type_name": "Naug🌠"},
        {"type_id": "sites/sexmex", "type_name": "Sexmex🌠"},
        {"type_id": "categories/animation", "type_name": "Animation🌠"},
        {"type_id": "categories/18-years-old", "type_name": "Teen🌠"},
        {"type_id": "categories/pawg", "type_name": "Pawg🌠"},
        {"type_id": "categories/thong", "type_name": "Thong🌠"},
        {"type_id": "categories/stockings", "type_name": "Stockings🌠"},
        {"type_id": "categories/pantyhose", "type_name": "Pantyhose🌠"}
        ], }
        return result

    def homeVideoContent(self):
        videos = []
        cache_key = f"home:{xurl}"
        html = self._cache_get(cache_key)
        sess = self._get_session()
        if html is None:
            try:
                resp = sess.get(url=xurl, timeout=_HTML_TIMEOUT)
                resp.encoding = "utf-8"
                html = resp.text
                self._cache_set(cache_key, html)
            except Exception:
                return {'list': []}
        # 解析层优化：lxml + css select，减少重复find_all遍历
        doc = BeautifulSoup(html, "lxml")
        sections = {
            "latest-updates": "最新视频",
            "top-rated": "最佳视频",
            "most-popular": "热门影片"
        }
        for _, section_name in sections.items():
            section = doc.select_one('#list_videos_videos_watched_right_now_items')
            if not section:
                continue
            item_nodes = section.select('div.item')
            for vod in item_nodes:
                a_tag = vod.select_one('a')
                if not a_tag:
                    continue
                name = a_tag.get("title", section_name).strip()
                href = a_tag.get("href", "")
                pic = ""
                img_lazy = vod.select_one('img.lazyload')
                if img_lazy and img_lazy.get("data-src"):
                    pic = img_lazy["data-src"]
                if not pic:
                    img_thumb = vod.select_one('img.thumb_img')
                    if img_thumb and img_thumb.get("src"):
                        pic = img_thumb["src"]
                if pic and not pic.startswith("http"):
                    pic = xurl + pic
                dur_span = vod.select_one('span.duration')
                remark = dur_span.get_text(strip=True) if dur_span else ""
                video = {
                    "vod_id": href,
                    "vod_name": name,
                    "vod_pic": pic,
                    "vod_remarks": remark
                }
                videos.append(video)
        return {'list': videos}

    def categoryContent(self, cid, pg, filter, ext):
        result = {}
        videos = []
        try:
            if pg and int(pg) > 1:
                url = f'{xurl}/{cid}/{pg}/'
            else:
                url = f'{xurl}/{cid}/'
            cache_key = f"cat:{url}"
            html = self._cache_get(cache_key)
            sess = self._get_session()
            if html is None:
                resp = sess.get(url=url, timeout=_HTML_TIMEOUT)
                resp.encoding = "utf-8"
                html = resp.text
                self._cache_set(cache_key, html)
            doc = BeautifulSoup(html, "lxml")
            section = doc.select_one('div.list-videos')
            if section:
                item_nodes = section.select('div.item')
                for vod in item_nodes:
                    a_tag = vod.select_one('a')
                    if not a_tag:
                        continue
                    name = a_tag.get("title", "").strip()
                    href = a_tag.get("href", "")
                    pic = ""
                    img_lazy = vod.select_one('img.lazyload')
                    if img_lazy and img_lazy.get("data-src"):
                        pic = img_lazy["data-src"]
                    if not pic:
                        img_thumb = vod.select_one('img.thumb_img')
                        if img_thumb and img_thumb.get("src"):
                            pic = img_thumb["src"]
                    if pic and not pic.startswith("http"):
                        pic = xurl + pic
                    dur_span = vod.select_one('span.duration')
                    remark = dur_span.get_text(strip=True) if dur_span else ""
                    video = {
                        "vod_id": href,
                        "vod_name": name,
                        "vod_pic": pic,
                        "vod_remarks": remark
                    }
                    videos.append(video)
        except Exception:
            pass
        result = {
            'list': videos,
            'page': pg,
            'pagecount': 9999,
            'limit': 90,
            'total': 999999
        }
        return result

    def detailContent(self, ids):
        global pm
        did = ids[0]
        result = {}
        videos = []
        if 'http' not in did:
            did = xurl + did
        sess = self._get_session()
        try:
            res1 = sess.get(url=did, timeout=_HTML_TIMEOUT)
            res1.encoding = "utf-8"
            res_html = res1.text
        except Exception:
            return {"list": []}

        # 提取多清晰度源
        srcs_raw = re.findall(r"<source src='([^']+)'[^>]*label=\"([^\"]+)\"", res_html)
        srcs = self._filter_sources(srcs_raw)
        if srcs:
            try:
                srcs[0] = (self._resolve_head(srcs[0][0]), srcs[0][1])
            except Exception:
                pass
        ck = '; '.join(f"{k}={v}" for k, v in res1.cookies.items())
        mvid = re.search(r'/videos/(\d+)/', did)
        vid_num = mvid.group(1) if mvid else ""
        self._pinfo = (vid_num, srcs, ck, time.time())

        # 【下面这部分完全沿用原始解析逻辑，不改动】
        content = '👉' + self.extract_middle_text(res_html, '<h1>', '</h1>', 0)
        yanuan = self.extract_middle_text(res_html, '<span>Pornstars:</span>', '</div>', 1, 'href=".*?">(.*?)</a>')
        if srcs:
            vod_play_from = "$$$".join(l for _, l in srcs)
            vod_play_url = "$$$".join(f"第1集${u}" for u, _ in srcs)
        else:
            vod_play_from = '老僧酿酒'
            vod_play_url = did
        videos.append({
            "vod_id": did,
            "vod_actor": yanuan,
            "vod_director": '',
            "vod_content": content,
            "vod_play_from": vod_play_from,
            "vod_play_url": vod_play_url
        })
        result['list'] = videos
        return result

    def playerContent(self, flag, id, vipFlags):
        u = str(id) if id else str(flag)
        m = re.search(r'/videos/(\d+)/', u)
        vid = m.group(1) if m else ''
        pinfo = self._pinfo
        # 缓存快速路径，命中直接返回，无网络请求
        if pinfo and pinfo[0] == vid and pinfo[3] and (time.time() - pinfo[3]) < _PINFO_TTL:
            return self._make_play(pinfo, flag)

        # 缓存过期，重新解析详情页
        try:
            if not u.startswith('http'):
                return {"url": ""}
            sess = self._get_session()
            resp = sess.get(u, timeout=_HTML_TIMEOUT)
            htm = resp.text
            srcs_raw = re.findall(r"<source src='([^']+)'[^>]*label=\"([^\"]+)\"", htm)
            srcs = self._filter_sources(srcs_raw)
            if srcs:
                try:
                    srcs[0] = (self._resolve_head(srcs[0][0]), srcs[0][1])
                except Exception:
                    pass
                ck = '; '.join(f"{k}={v}" for k, v in resp.cookies.items())
                self._pinfo = (vid, srcs, ck, time.time())
                return self._make_play(self._pinfo, flag)
        except Exception:
            pass

        # ===================== 【原始兜底逻辑完整保留，原样不动，防止源解析失败无播放】 =====================
        try:
            parts = id.split("http")
            xiutan = 0
            if xiutan == 0:
                if len(parts) > 1:
                    before_https, after_https = parts[0], 'http' + parts[1]
                sess = self._get_session()
                res = sess.get(url=after_https, headers=headerx, timeout=_HTML_TIMEOUT)
                res = res.text
                url2 = self.extract_middle_text(res, '<video', '</video>', 0).replace('\\', '')
                soup = BeautifulSoup(url2, 'html.parser')
                first_source = soup.find('source')
                src_value = first_source.get('src')
                response = sess.head(src_value, allow_redirects=False)
                if response.status_code == 302:
                    redirect_url = response.headers['Location']
                response = sess.head(redirect_url, allow_redirects=False)
                if response.status_code == 302:
                    redirect_url = response.headers['Location']
                result = {}
                result["parse"] = xiutan
                result["playUrl"] = ''
                result["url"] = redirect_url
                result["header"] = headerx
                return result
        except Exception:
            pass
        return {"url": ""}

    def searchContentPage(self, key, quick, page):
        result = {}
        videos = []
        if not page:
            page = '1'
        if page == '1':
            url = f'{xurl}/search/{key}/'
        else:
            url = f'{xurl}/search/{key}/{str(page)}/'
        try:
            cache_key = f"search:{url}"
            html = self._cache_get(cache_key)
            sess = self._get_session()
            if html is None:
                detail = sess.get(url=url, timeout=_HTML_TIMEOUT)
                detail.encoding = "utf-8"
                html = detail.text
                self._cache_set(cache_key, html)
            doc = BeautifulSoup(html, "lxml")
            section = doc.select_one('div.list-videos')
            if section:
                item_nodes = section.select('div.item')
                for vod in item_nodes:
                    a_tag = vod.select_one('a')
                    if not a_tag:
                        continue
                    name = a_tag.get("title", "").strip()
                    href = a_tag.get("href", "")
                    pic = ""
                    img_lazy = vod.select_one('img.lazyload')
                    if img_lazy and img_lazy.get("data-src"):
                        pic = img_lazy["data-src"]
                    if not pic:
                        img_thumb = vod.select_one('img.thumb_img')
                        if img_thumb and img_thumb.get("src"):
                            pic = img_thumb["src"]
                    if pic and not pic.startswith("http"):
                        pic = xurl + pic
                    dur_span = vod.select_one('span.duration')
                    remark = dur_span.get_text(strip=True) if dur_span else ""
                    video = {
                        "vod_id": href,
                        "vod_name": name,
                        "vod_pic": pic,
                        "vod_remarks": remark
                    }
                    videos.append(video)
        except Exception:
            pass
        result = {
            'list': videos,
            'page': page,
            'pagecount': 9999,
            'limit': 90,
            'total': 999999
        }
        return result

    def searchContent(self, key, quick):
        return self.searchContentPage(key, quick, '1')

    def localProxy(self, params):
        if params['type'] == "m3u8":
            return self.proxyM3u8(params)
        elif params['type'] == "media":
            return self.proxyMedia(params)
        elif params['type'] == "ts":
            return self.proxyTs(params)
        return None

# ============== 万能一键加速（2026‑10五星无探测双 CDN 版）【原样保留】 ==============
_PIC_CDN_POOL = ('lib.baomitu.com', 'open.oppomobile.com')
def _cover_fallback(self, pic_url):
    import urllib.parse
    raw = pic_url or ''
    parent_impl = getattr(super(Spider, self), '_cover_fallback', None)
    if callable(parent_impl):
        try:
            raw = parent_impl(pic_url) or raw
        except Exception:
            pass
    if not raw:
        return ''
    url = raw
    for cdn in _PIC_CDN_POOL:
        if cdn in raw:
            url = raw.replace(cdn, _PIC_CDN_POOL[0])
            break
    proxy_base = getattr(self, 'proxy_base', None)
    if proxy_base:
        url = f'{proxy_base}{urllib.parse.quote(url)}'
    return url

Spider._cover_fallback = _cover_fallback

if __name__ == '__main__':
    from base.spider import Spider as BaseSpider
    BaseSpider.register(Spider())
