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
sys.path.append('..')
xurl = "https://www.fullhd.to"
headerx = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 6.1; WOW64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/50.0.2661.87 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
    'Accept-Language': 'zh-CN,zh;q=0.9',
    'Referer': xurl + '/',
          }
pm = ''
_PINFO_TTL = 900  # 15分钟缓存
# 网络超时优化，缩短等待，避免卡死
_FETCH_TIMEOUT_HTML = 8
_FETCH_TIMEOUT_HEAD = 1.8

class Spider(Spider):
    global xurl
    global headerx
    def getName(self):
        return "首页"
    def init(self, extend):
        self._pinfo = None
        # 持久session，复用TCP连接，大幅减少握手延迟
        self._sess = None
        pass

    def _get_session(self):
        if self._sess is None:
            sess = requests.Session()
            # http连接池复用，减少tcp握手
            adapter = requests.adapters.HTTPAdapter(
                pool_connections=8,
                pool_maxsize=8,
                max_retries=0
            )
            sess.mount("http://", adapter)
            sess.mount("https://", adapter)
            sess.headers.update(headerx)
            self._sess = sess
        return self._sess

    # ========== 画质过滤 ==========
    def _filter_sources(self, srcs):
        """只保留 720p / 1080p（2160p 视作 1080p），720p排第一默认播放。"""
        out, seen = [], set()
        for u, l in srcs:
            nl = (l or '').strip().lower()
            if nl == '2160p':
                nl = '1080p'
            if nl not in ('720p', '1080p') or nl in seen:
                continue
            seen.add(nl)
            out.append((u, nl))
        out.sort(key=lambda x: 0 if x[1] == '720p' else 1)
        return out

    def _resolve_head(self, url):
        """轻量HEAD；超时直接返回原url，不要阻塞起播！【关键优化：失败立刻放弃，不等待】"""
        if not url or not url.startswith('http'):
            return url
        sess = self._get_session()
        try:
            r = sess.head(url, timeout=_FETCH_TIMEOUT_HEAD, allow_redirects=True)
            if r.status_code in (200,206) and r.url:
                return r.url
        except Exception:
            # HEAD超时/失败直接返回原始地址，播放器自己处理重定向，不卡住起播
            pass
        return url

    def _make_play(self, pinfo, flag):
        """组装播放返回；直接把cookie丢header，播放器直接请求，不再额外网络IO"""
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
    # ========== 移植结束 ==========

    def isVideoFormat(self, url):
        pass
    def manualVideoCheck(self):
        pass
    def extract_middle_text(self, text, start_str, end_str, pl, start_index1: str = '', end_index2: str = ''):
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
                            ],
                 }
        return result
    def homeVideoContent(self):
        videos = []
        try:
            sess = self._get_session()
            detail = sess.get(url=xurl, headers=headerx, timeout=_FETCH_TIMEOUT_HTML)
            detail.encoding = "utf-8"
            res = detail.text
            doc = BeautifulSoup(res, "lxml")
            sections = {
                "latest-updates": "最新视频",
                "top-rated": "最佳视频",
                "most-popular": "热门影片"
            }

            for section_id, section_name in sections.items():
                section = doc.find('div', id=f"list_videos_videos_watched_right_now_items")
                if not section:
                    continue

                vods = section.find_all('div', class_="item")
                for vod in vods:
                    names = vod.find_all('a')
                    name = names[0]['title'] if names and 'title' in names[0].attrs else section_name
                    ids = vod.find_all('a')
                    id = ids[0]['href'] if ids else ""
                    pic = ""
                    pics = vod.find('img', class_="lazyload")
                    if pics and pics.get('data-src'):
                        pic = pics['data-src']
                    if not pic:
                        pics = vod.find('img', class_="thumb_img")
                        if pics and pics.get('src'):
                            pic = pics['src']

                    if pic and 'http' not in pic:
                        pic = xurl + pic
                    remarks = vod.find('span', class_="duration")
                    remark = remarks.text.strip() if remarks else ""
                    video = {
                        "vod_id": id,
                        "vod_name": name,
                        "vod_pic": pic,
                        "vod_remarks": remark
                    }
                    videos.append(video)
            result = {'list': videos}
            return result
        except Exception as e:
            return {'list': []}
    def categoryContent(self, cid, pg, filter, ext):
        result = {}
        videos = []
        try:
            if pg and int(pg) > 1:
                url = f'{xurl}/{cid}/{pg}/'
            else:
                url = f'{xurl}/{cid}/'
            sess = self._get_session()
            detail = sess.get(url=url, headers=headerx, timeout=_FETCH_TIMEOUT_HTML)
            detail.encoding = "utf-8"
            res = detail.text
            doc = BeautifulSoup(res, "lxml")
            section = doc.find('div', class_="list-videos")
            if section:
                vods = section.find_all('div', class_="item")
                for vod in vods:
                    names = vod.find_all('a')
                    name = names[0]['title'] if names and 'title' in names[0].attrs else ""
                    ids = vod.find_all('a')
                    id = ids[0]['href'] if ids else ""
                    pic = ""
                    pics = vod.find('img', class_="lazyload")
                    if pics and pics.get('data-src'):
                        pic = pics['data-src']
                    if not pic:
                        pics = vod.find('img', class_="thumb_img")
                        if pics and pics.get('src'):
                            pic = pics['src']

                    if pic and 'http' not in pic:
                        pic = xurl + pic
                    remarks = vod.find('span', class_="duration")
                    remark = remarks.text.strip() if remarks else ""
                    video = {
                        "vod_id": id,
                        "vod_name": name,
                        "vod_pic": pic,
                        "vod_remarks": remark
                    }
                    videos.append(video)
        except Exception as e:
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
            res1 = sess.get(url=did, headers=headerx, timeout=_FETCH_TIMEOUT_HTML)
            res1.encoding = "utf-8"
            res = res1.text
        except Exception:
            return {"list":[]}

        srcs_raw = re.findall(r"<source src='([^']+)'[^>]*label=\"([^\"]+)\"", res)
        srcs = self._filter_sources(srcs_raw)
        if srcs:
            # 仅对720p源做head预解析，其余清晰度不做，减少请求
            try:
                srcs[0] = (self._resolve_head(srcs[0][0]), srcs[0][1])
            except Exception:
                pass
        ck = '; '.join(f"{k}={v}" for k, v in res1.cookies.items())
        mvid = re.search(r'/videos/(\d+)/', did)
        vid_num = mvid.group(1) if mvid else ""
        # ✅修复BUG：缓存key使用数字vid，和playerContent解析出来vid保持一致，缓存真正生效！
        self._pinfo = (vid_num, srcs, ck, time.time())

        content = '👉' + self.extract_middle_text(res,'<h1>','</h1>', 0)
        yanuan = self.extract_middle_text(res, '<span>Pornstars:</span>','</div>',1, 'href=".*?">(.*?)</a>')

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
        # 快速缓存路径，命中直接返回，0网络请求！
        if pinfo and pinfo[0] == vid and pinfo[3] and (time.time() - pinfo[3]) < _PINFO_TTL:
            return self._make_play(pinfo, flag)

        # 缓存失效才重新拉页面
        try:
            if not u.startswith('http'):
                return {"url":""}
            sess = self._get_session()
            resp = sess.get(u, headers=headerx, timeout=_FETCH_TIMEOUT_HTML)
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

        # --------------------------
        # 兜底旧逻辑【重点优化：移除连续两次HEAD重定向探测，直接返回原始src，交给播放器处理302】
        # 原来两次HEAD是起播慢最大元凶，现在直接拿src返回，播放器内核自己follow跳转
        # --------------------------
        try:
            parts = id.split("http")
            if len(parts) > 1:
                after_https = 'http' + parts[1]
                sess = self._get_session()
                res = sess.get(url=after_https, headers=headerx, timeout=_FETCH_TIMEOUT_HTML)
                res = res.text
                url2 = self.extract_middle_text(res, '<video', '</video>', 0).replace('\\', '')
                soup = BeautifulSoup(url2, 'html.parser')
                first_source = soup.find('source')
                src_value = first_source.get('src')
                # !!! 删掉两次head探测！直接返回源地址，播放器内部处理重定向
                result = {}
                result["parse"] = 0
                result["playUrl"] = ''
                result["url"] = src_value
                result["header"] = headerx
                return result
        except Exception:
            pass
        return {"url":""}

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
            sess = self._get_session()
            detail = sess.get(url=url, headers=headerx, timeout=_FETCH_TIMEOUT_HTML)
            detail.encoding = "utf-8"
            res = detail.text
            doc = BeautifulSoup(res, "lxml")
            section = doc.find('div', class_="list-videos")
            if section:
                vods = section.find_all('div', class_="item")
                for vod in vods:
                    names = vod.find_all('a')
                    name = names[0]['title'] if names and 'title' in names[0].attrs else ""
                    ids = vod.find_all('a')
                    id = ids[0]['href'] if ids else ""
                    pic = ""
                    pics = vod.find('img', class_="lazyload")
                    if pics and pics.get('data-src'):
                        pic = pics['data-src']
                    if not pic:
                        pics = vod.find('img', class_="thumb_img")
                        if pics and pics.get('src'):
                            pic = pics['src']

                    if pic and 'http' not in pic:
                        pic = xurl + pic
                    remarks = vod.find('span', class_="duration")
                    remark = remarks.text.strip() if remarks else ""
                    video = {
                        "vod_id": id,
                        "vod_name": name,
                        "vod_pic": pic,
                        "vod_remarks": remark
                    }
                    videos.append(video)
        except Exception as e:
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
# ==============  万能一键加速（2026-10五星无探测双 CDN 版）  ==============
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
# 注册爬虫
if __name__ == '__main__':
    from base.spider import Spider as BaseSpider
    BaseSpider.register(Spider())
