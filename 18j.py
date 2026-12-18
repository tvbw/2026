#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# 18J今日 (18J.TODAY) TVBox Python 蜘蛛
# 站点: https://tfjd.18jtoday12m20.buzz/luckily/ (MacCMS 伪静态 HTML)
# 2026-12-17 自行探站实测:
#   分类页 /label/sort.html 的 grid 区共 11 个资源组 205 个子类
#   (麻豆/大地/桃花/森林/杏吧/色猫/奶香/斯卡/乐播/番号/黄色仓库),
#   加顶部 国产(1)/日本(2)/AI短剧(321) 共 208 个分类;
#   其中 1/2 实测返回全库列表 (1925746 条), 321 为 AI成人短剧。
#   分类列表 /vodtype/{tid}/, 分页 /vodtype/{tid}-{pg}.html, 20 条/页,
#   页码区"共N条数据,当前x/y页"给真实总数。卡片 img data-src 直链封面。
#   详情 /voddetail/{id}/, 播放 /vodplay/{id}-{sid}-{nid}/,
#   播放页 player_data JSON (encrypt 0 明文/1 unescape/2 base64+unescape),
#   实测明文 m3u8, 首分片 h264 720x1280+AAC ffmpeg 解码退出 0。
#   搜索 /vodsearch/{词}-------------/ (13 个 -),
#   分页 /vodsearch/{词}----------{pg}---/。
# 分类优先实时拉 /label/sort.html 解析, 失败用内置 205 子类兜底。
# extend 可传新域名 (纯域名/带路径/{"siteUrl":...} 均可, 自动取域名)。
import base64
import gzip
import html as html_module
import io
import json
import re
import ssl
import time
from urllib.parse import quote, unquote, urljoin, urlparse

try:
    import requests
except Exception:
    requests = None

try:
    from base.spider import Spider as _BaseSpider
except Exception:
    class _BaseSpider:
        pass

DEFAULT_SITE = "https://tfjd.18jtoday12m20.buzz"
PAGE_SIZE = 20
UA = ("Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
      "Chrome/120.0.0.0 Mobile Safari/537.36")

# 顶部三类 + 205 子类兜底 (2026-12-17 从 /label/sort.html grid 区实抽)
TOP_CATS = [(1, "国产"), (2, "日本"), (321, "AI短剧")]
FALLBACK_CATS = [
    (424, "麻豆·麻豆视频"),
    (425, "麻豆·91制片厂"),
    (426, "麻豆·天美传媒"),
    (427, "麻豆·蜜桃传媒"),
    (428, "麻豆·皇家华人"),
    (429, "麻豆·星空传媒"),
    (430, "麻豆·精东影业"),
    (431, "麻豆·大象传媒"),
    (432, "麻豆·91茄子"),
    (433, "麻豆·性视界传媒"),
    (434, "麻豆·兔子先生"),
    (435, "麻豆·杏吧原创"),
    (436, "麻豆·玩偶姐姐"),
    (437, "麻豆·香蕉传媒"),
    (438, "麻豆·S国际传媒"),
    (439, "麻豆·EDmosaic"),
    (440, "麻豆·PsychPorn"),
    (441, "麻豆·糖心Vlog"),
    (442, "麻豆·葫芦影业"),
    (443, "麻豆·果冻传媒"),
    (19, "大地·日韩无码"),
    (20, "大地·强奸乱伦"),
    (21, "大地·欧美精品"),
    (22, "大地·人妻系列"),
    (23, "大地·中文字幕"),
    (24, "大地·动漫精品"),
    (25, "大地·日韩精品"),
    (26, "大地·伦理影片"),
    (27, "大地·制服诱惑"),
    (28, "大地·自拍偷拍"),
    (29, "大地·3P合辑"),
    (30, "大地·AV明星"),
    (31, "大地·巨乳系列"),
    (32, "大地·颜射系列"),
    (33, "大地·口交视频"),
    (34, "大地·自慰系列"),
    (35, "大地·国产精品"),
    (36, "大地·SM重味"),
    (37, "大地·教师学生"),
    (38, "大地·大秀视频"),
    (49, "桃花·国产精品"),
    (50, "桃花·华语AV"),
    (51, "桃花·黑料吃瓜"),
    (52, "桃花·欧美"),
    (53, "桃花·禁漫"),
    (54, "桃花·学生"),
    (55, "桃花·乱伦"),
    (56, "桃花·探花"),
    (57, "桃花·日本有码"),
    (58, "桃花·日本无码"),
    (59, "桃花·主播网红"),
    (60, "桃花·日本素人"),
    (62, "森林·精品推荐"),
    (63, "森林·国产色情"),
    (64, "森林·主播直播"),
    (65, "森林·亚洲无码"),
    (66, "森林·中文字幕"),
    (67, "森林·巨乳美乳"),
    (68, "森林·人妻熟女"),
    (69, "森林·欧美精品"),
    (70, "森林·强奸乱伦"),
    (71, "森林·萝莉少女"),
    (72, "森林·亚洲有码"),
    (73, "森林·伦理三级"),
    (74, "森林·成人动漫"),
    (75, "森林·自拍偷拍"),
    (76, "森林·制服丝袜"),
    (77, "森林·口交颜射"),
    (78, "森林·日本精品"),
    (79, "森林·Cosplay"),
    (80, "森林·素人自拍"),
    (81, "森林·台湾辣妹"),
    (133, "杏吧·日韩无码"),
    (134, "杏吧·国产精品"),
    (135, "杏吧·日韩精品"),
    (136, "杏吧·欧美精品"),
    (137, "杏吧·动漫精品"),
    (138, "杏吧·自拍偷拍"),
    (139, "杏吧·伦理影片"),
    (140, "杏吧·中文字幕"),
    (141, "杏吧·人妻系列"),
    (142, "杏吧·制服诱惑"),
    (143, "杏吧·强奸乱伦"),
    (144, "杏吧·AV明星"),
    (145, "杏吧·SM重味"),
    (146, "杏吧·巨乳系列"),
    (147, "杏吧·颜射系列"),
    (148, "杏吧·口交视频"),
    (149, "杏吧·自慰系列"),
    (150, "杏吧·教师学生"),
    (151, "杏吧·大秀视频"),
    (152, "杏吧·明星换脸"),
    (155, "色猫·国产自拍"),
    (156, "色猫·日本无码"),
    (157, "色猫·日本有码"),
    (158, "色猫·中文字幕"),
    (159, "色猫·欧美精品"),
    (160, "色猫·成人动漫"),
    (161, "色猫·日本素人"),
    (162, "色猫·高清名优"),
    (163, "色猫·三级伦理"),
    (164, "色猫·网红主播"),
    (165, "色猫·映画传媒"),
    (166, "色猫·人妻熟女"),
    (167, "色猫·口爆颜射"),
    (168, "色猫·萝莉少女"),
    (169, "色猫·SM调教"),
    (170, "色猫·美乳巨乳"),
    (171, "色猫·短视频"),
    (172, "色猫·制服诱惑"),
    (173, "色猫·女同性爱"),
    (175, "色猫·多人群交"),
    (274, "奶香·国产自拍"),
    (275, "奶香·主播诱惑"),
    (276, "奶香·探花约炮"),
    (277, "奶香·偷拍偷窥"),
    (278, "奶香·网曝吃瓜"),
    (279, "奶香·抖阴短片"),
    (280, "奶香·传媒剧情"),
    (281, "奶香·日韩主播"),
    (282, "奶香·日韩无码"),
    (283, "奶香·中文字幕"),
    (284, "奶香·AV解说"),
    (285, "奶香·换脸明星"),
    (286, "奶香·强奸乱伦"),
    (287, "奶香·女优明星"),
    (288, "奶香·欧美激情"),
    (289, "奶香·重口激情"),
    (290, "奶香·三级伦理"),
    (291, "奶香·剧情动漫"),
    (292, "奶香·SM调教"),
    (293, "奶香·女同性恋"),
    (297, "斯卡·国产视频"),
    (298, "斯卡·中文字幕"),
    (299, "斯卡·国产传媒"),
    (300, "斯卡·日本有码"),
    (301, "斯卡·日本无码"),
    (302, "斯卡·欧美无码"),
    (303, "斯卡·强奸乱伦"),
    (304, "斯卡·制服诱惑"),
    (305, "斯卡·国产主播"),
    (306, "斯卡·激情动漫"),
    (307, "斯卡·明星换脸"),
    (308, "斯卡·抖阴视频"),
    (309, "斯卡·女优明星"),
    (310, "斯卡·网曝黑料"),
    (311, "斯卡·伦理三级"),
    (312, "斯卡·AV解说"),
    (313, "斯卡·SM调教"),
    (314, "斯卡·萝莉少女"),
    (315, "斯卡·极品媚黑"),
    (316, "斯卡·女同性恋"),
    (348, "乐播·亚洲情色"),
    (349, "乐播·国产主播"),
    (350, "乐播·国产自拍"),
    (351, "乐播·无码专区"),
    (352, "乐播·欧美性爱"),
    (353, "乐播·熟女人妻"),
    (354, "乐播·强奸乱伦"),
    (355, "乐播·巨乳美乳"),
    (356, "乐播·中文字幕"),
    (357, "乐播·制服诱惑"),
    (358, "乐播·女同性恋"),
    (359, "乐播·卡通动画"),
    (360, "乐播·视频伦理"),
    (361, "乐播·少女萝莉"),
    (362, "乐播·重口色情"),
    (363, "乐播·人兽性交"),
    (364, "乐播·福利姬"),
    (366, "番号·制服丝袜"),
    (367, "番号·群交淫乱"),
    (368, "番号·无码专区"),
    (369, "番号·偷拍自拍"),
    (370, "番号·卡通动漫"),
    (371, "番号·中文字幕"),
    (372, "番号·欧美性爱"),
    (373, "番号·巨乳美乳"),
    (374, "番号·国产裸聊"),
    (375, "番号·国产自拍"),
    (376, "番号·国产盗摄"),
    (377, "番号·伦理三级"),
    (378, "番号·女同性恋"),
    (379, "番号·少女萝莉"),
    (380, "番号·人妖系列"),
    (381, "番号·虚拟VR"),
    (387, "黄仓·网红主播"),
    (388, "黄仓·国产传媒"),
    (389, "黄仓·探花系列"),
    (390, "黄仓·人妻熟女"),
    (391, "黄仓·日本无码"),
    (392, "黄仓·美乳巨乳"),
    (393, "黄仓·强制侵犯"),
    (394, "黄仓·制服诱惑"),
    (395, "黄仓·绝色佳人"),
    (396, "黄仓·风俗泡泡浴"),
    (397, "黄仓·家庭乱伦"),
    (398, "黄仓·AV解说"),
    (399, "黄仓·三级电影"),
    (400, "黄仓·少女萝莉"),
    (401, "黄仓·SM调教"),
    (402, "黄仓·绝顶潮吹"),
    (403, "黄仓·魔镜系列"),
    (404, "黄仓·时间停止"),
    (405, "黄仓·催眠洗脑"),
    (406, "黄仓·漫改系列"),]


class Spider(_BaseSpider):
    searchable = 1
    quickSearch = 1
    filterable = 1
    changeable = 1

    def __init__(self):
        self.site = DEFAULT_SITE
        self._session = None
        self._cats = None
        self._cats_time = 0
        self._search_cache = {}

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda *a, **k: None

    # ---------- 协议面 ----------
    def getName(self):
        return "18J今日"

    def init(self, extend=""):
        try:
            ext = extend.strip() if isinstance(extend, str) else ""
            if ext.startswith("{"):
                data = json.loads(ext)
                ext = str(data.get("siteUrl") or data.get("url") or "")
            for cand in ext.split(","):
                cand = cand.strip()
                if not cand:
                    continue
                if not cand.startswith("http"):
                    cand = "https://" + cand
                parsed = urlparse(cand)
                if parsed.netloc:
                    self.site = "%s://%s" % (parsed.scheme, parsed.netloc)
                    break
        except Exception:
            pass
        return None

    def manualVideoCheck(self):
        return False

    def destroy(self):
        pass

    def close(self):
        pass

    def getDependence(self):
        return []

    def proxy(self, param):
        return self.localProxy(param)

    def localProxy(self, param):
        url = ""
        if isinstance(param, dict):
            url = param.get("url") or ""
        elif isinstance(param, str):
            m = re.search(r"url=([^&]+)", param)
            if m:
                url = unquote(m.group(1))
        if not url:
            return [404, "text/plain", b"not found"]
        data = self._fetch_bytes(url)
        if data is None:
            return [502, "text/plain", b"proxy error"]
        return [200, "application/octet-stream", data]

    # ---------- 传输 ----------
    def _headers(self, referer=None):
        return {
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Accept-Encoding": "gzip, deflate",
            "Referer": referer or (self.site + "/luckily/"),
        }

    def _get_session(self):
        if self._session is None and requests is not None:
            self._session = requests.Session()
        return self._session

    def _fetch_bytes(self, url, referer=None):
        sess = self._get_session()
        if sess is not None:
            try:
                resp = sess.get(url, headers=self._headers(referer),
                                timeout=15, verify=False)
                if resp.status_code >= 400:
                    return None
                return resp.content
            except Exception:
                pass
        try:
            import urllib.request
            req = urllib.request.Request(url, headers=self._headers(referer))
            ctx = ssl._create_unverified_context()
            with urllib.request.urlopen(req, timeout=15, context=ctx) as resp:
                data = resp.read()
            if resp.headers.get("Content-Encoding") == "gzip":
                data = gzip.GzipFile(fileobj=io.BytesIO(data)).read()
            return data
        except Exception:
            return None

    def _fetch(self, url, referer=None):
        data = self._fetch_bytes(url, referer)
        if not data:
            return ""
        return data.decode("utf-8", "ignore")

    def _fetch_retry(self, url):
        page = self._fetch(url)
        if not page:
            page = self._fetch(url)
        return page

    # ---------- 解析 ----------
    @staticmethod
    def _clean(text):
        if not text:
            return ""
        text = re.sub(r"<[^>]+>", " ", str(text))
        return " ".join(html_module.unescape(text).split()).strip()

    def _abs(self, url):
        return urljoin(self.site + "/", html_module.unescape(url or ""))

    def _parse_cards(self, page_html, limit=0):
        items, seen = [], set()
        pattern = re.compile(
            r'href=["\']/voddetail/(\d+)/["\'][^>]*title=["\']([^"\']+)["\']',
            re.I)
        for match in pattern.finditer(page_html):
            vid, title = match.group(1), match.group(2)
            if vid in seen:
                continue
            chunk = page_html[match.end():match.end() + 900]
            img = (re.search(r'<img[^>]+data-src=["\']([^"\']+)["\']', chunk, re.I)
                   or re.search(r'<img[^>]+data-original=["\']([^"\']+)["\']', chunk, re.I)
                   or re.search(r'<img[^>]+src=["\']([^"\']+)["\']', chunk, re.I))
            if not img:
                continue
            seen.add(vid)
            remarks = ""
            date = re.search(r"添加时间[:：]?\s*</small>\s*<small>([^<]+)</small>", chunk)
            if date:
                remarks = self._clean(date.group(1))
            items.append({
                "vod_id": vid,
                "vod_name": self._clean(title),
                "vod_pic": self._abs(img.group(1)),
                "vod_remarks": remarks,
            })
            if limit and len(items) >= limit:
                break
        return items

    @staticmethod
    def _tip(page_html):
        m = re.search(r"共\s*([\d,]+)\s*条数据\s*,\s*当前\s*\d+\s*/\s*(\d+)\s*页",
                      page_html)
        if m:
            return int(m.group(1).replace(",", "")), int(m.group(2))
        return None, None

    def _categories(self):
        now = time.time()
        if self._cats and now - self._cats_time < 600:
            return self._cats
        cats = list(TOP_CATS)
        page = self._fetch(self.site + "/label/sort.html")
        if page:
            parts = re.split(r'<h4 class="block_title">([^<]+)</h4>', page)
            seen = set()
            parsed = []
            for i in range(1, len(parts), 2):
                gname = parts[i].replace("资源", "").strip()
                if gname in ("站长推荐", "热门标签"):
                    continue
                prefix = "黄仓" if gname == "黄色仓库" else gname
                for tid, name in re.findall(
                        r'grid-item" ><a href="/vodtype/(\d+)/"[^>]*>([^<]+)</a>',
                        parts[i + 1]):
                    if tid in seen:
                        continue
                    seen.add(tid)
                    parsed.append((int(tid), "%s·%s" % (prefix, name.strip())))
            if len(parsed) >= 100:
                cats = list(TOP_CATS) + parsed
        if len(cats) <= len(TOP_CATS):
            cats = list(TOP_CATS) + list(FALLBACK_CATS)
        self._cats, self._cats_time = cats, now
        return cats

    # ---------- 首页 ----------
    def homeContent(self, filter=False):
        try:
            cats = self._categories()
        except Exception:
            cats = list(TOP_CATS) + list(FALLBACK_CATS)
        return {"class": [{"type_id": str(t), "type_name": n} for t, n in cats],
                "filters": {}}

    def homeVideoContent(self):
        try:
            page = self._fetch_retry(self.site + "/luckily/")
            items = self._parse_cards(page, limit=36) if page else []
        except Exception:
            items = []
        if not items:
            items = [{"vod_id": "diag", "vod_name": "18J今日 首页拉取失败, 检查网络后重试",
                      "vod_pic": "", "vod_remarks": "诊断"}]
        return {"list": items}

    # ---------- 分类 ----------
    def categoryContent(self, tid, pg, filter=False, extend=None):
        try:
            pg = max(1, int(pg or 1))
        except Exception:
            pg = 1
        tid = str(tid)
        empty = {"list": [], "page": pg, "pagecount": 1,
                 "limit": PAGE_SIZE, "total": 0}
        if not tid.isdigit():
            return empty
        path = "/vodtype/%s/" % tid if pg == 1 else "/vodtype/%s-%d.html" % (tid, pg)
        try:
            page = self._fetch(self.site + path)
            items = self._parse_cards(page) if page else []
            if not items and pg == 1:
                page = self._fetch(self.site + path)
                items = self._parse_cards(page) if page else []
        except Exception:
            return empty
        total, pagecount = self._tip(page) if page else (None, None)
        if not items:
            if pg == 1:
                return empty
            pagecount = pagecount or max(1, pg - 1)
            total = total if total is not None else pagecount * PAGE_SIZE
            return {"list": [], "page": pg, "pagecount": pagecount,
                    "limit": PAGE_SIZE, "total": total}
        pagecount = max(pg, pagecount or pg)
        total = total if total is not None else pagecount * PAGE_SIZE
        return {"list": items, "page": pg, "pagecount": pagecount,
                "limit": PAGE_SIZE, "total": total}

    # ---------- 详情 ----------
    @staticmethod
    def _extract_id(value):
        text = str(value).strip()
        m = re.search(r"/voddetail/(\d+)", text) or re.search(r"/vodplay/(\d+)-", text)
        if m:
            return m.group(1)
        return text if text.isdigit() else ""

    def detailContent(self, ids):
        raw = ids[0] if isinstance(ids, (list, tuple)) else ids
        vid = self._extract_id(raw)
        if not vid:
            return {"list": []}
        try:
            page = self._fetch_retry("%s/voddetail/%s/" % (self.site, vid))
        except Exception:
            page = ""
        if not page:
            return {"list": [{"vod_id": vid, "vod_name": "详情拉取失败",
                              "vod_pic": "", "vod_remarks": "诊断",
                              "vod_content": "站点无响应, 稍后重试",
                              "vod_play_from": "18J今日",
                              "vod_play_url": "%s-1-1" % vid}]}
        name_m = re.search(r"<h1[^>]*>(.*?)</h1>", page, re.S | re.I)
        name = self._clean(name_m.group(1)) if name_m else ""
        pic_m = (re.search(r'detail-image-wrapper.*?<img[^>]+data-src=["\']([^"\']+)["\']',
                           page, re.S | re.I)
                 or re.search(r'<img[^>]+data-src=["\']([^"\']+)["\']', page, re.I))
        pic = self._abs(pic_m.group(1)) if pic_m else ""
        date_m = re.search(r"<h6[^>]*>\s*([\d-]+)", page, re.I)
        remarks = date_m.group(1) if date_m else ""
        type_m = re.search(r"当前位置.*?/vodtype/\d+/\"[^>]*title=[\"']([^\"']+)[\"']",
                           page, re.S | re.I)
        type_name = self._clean(type_m.group(1)) if type_m else ""
        content_m = re.search(r'class=["\']tx-text[^"\']*["\']\s*>\s*<p>(.*?)</p>',
                              page, re.S | re.I)
        content = self._clean(content_m.group(1)) if content_m else ""
        tags = []
        tags_m = re.search(r'id=["\']mdym["\'][^>]*>(.*?)</li>', page, re.S | re.I)
        if tags_m:
            tags = [self._clean(t) for t in
                    re.findall(r"<a[^>]*>([^<]+)</a>", tags_m.group(1))]
            tags = list(dict.fromkeys(t for t in tags if t))
        sources = {}
        for sid, nid in re.findall(r"/vodplay/%s-(\d+)-(\d+)/" % vid, page):
            sources.setdefault(int(sid), set()).add(int(nid))
        if not sources:
            sources = {1: {1}}
        play_from, play_url = [], []
        for sid in sorted(sources):
            eps = sorted(sources[sid])
            play_from.append("线路%d" % sid if len(sources) > 1 else "18J今日")
            if len(eps) == 1:
                play_url.append("%s-%d-%d" % (vid, sid, eps[0]))
            else:
                play_url.append("#".join(
                    "第%d集$%s-%d-%d" % (n, vid, sid, n) for n in eps))
        vod = {
            "vod_id": vid,
            "vod_name": name,
            "vod_pic": pic,
            "vod_remarks": remarks,
            "vod_year": remarks[:4] if re.match(r"\d{4}", remarks) else "",
            "vod_area": "",
            "vod_actor": "",
            "vod_director": "",
            "vod_content": content,
            "type_name": type_name,
            "vod_tag": ",".join(tags),
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
        }
        return {"list": [vod]}

    # ---------- 搜索 ----------
    def searchContent(self, key, quick=False, pg="1"):
        try:
            pg = max(1, int(pg or 1))
        except Exception:
            pg = 1
        kw_raw = str(key).strip()
        cache_key = (kw_raw, pg)
        now = time.time()
        hit = self._search_cache.get(cache_key)
        if hit and now - hit[0] < 60:
            return hit[1]
        kw = quote(kw_raw, safe="")
        empty = {"list": [], "page": pg, "pagecount": 1,
                 "limit": PAGE_SIZE, "total": 0}
        if not kw:
            return empty
        path = ("/vodsearch/%s-------------/" % kw if pg == 1
                else "/vodsearch/%s----------%d---/" % (kw, pg))
        try:
            page = self._fetch(self.site + path)
            items = self._parse_cards(page) if page else []
            if not items and pg == 1:
                page = self._fetch(self.site + path)
                items = self._parse_cards(page) if page else []
        except Exception:
            return empty
        total, pagecount = self._tip(page) if page else (None, None)
        if not items:
            result = empty if pg == 1 else {
                "list": [], "page": pg,
                "pagecount": pagecount or max(1, pg - 1),
                "limit": PAGE_SIZE,
                "total": total if total is not None
                else (pagecount or max(1, pg - 1)) * PAGE_SIZE}
            return result
        pagecount = max(pg, pagecount or pg)
        total = total if total is not None else pagecount * PAGE_SIZE
        result = {"list": items, "page": pg, "pagecount": pagecount,
                  "limit": PAGE_SIZE, "total": total}
        self._search_cache[cache_key] = (now, result)
        return result

    # ---------- 播放 ----------
    @staticmethod
    def _decode_play_url(url, encrypt):
        try:
            encrypt = int(encrypt or 0)
        except Exception:
            encrypt = 0
        if encrypt == 1:
            url = unquote(url)
        elif encrypt == 2:
            url = unquote(base64.b64decode(url).decode("utf-8", "ignore"))
        return url.replace("\\/", "/").strip()

    @staticmethod
    def _format_of(url):
        m = re.search(r"\.(m3u8|mp4|flv|mkv|avi|mov|ts)(\?|$)", url, re.I)
        return m.group(1).lower() if m else ""

    def isVideoFormat(self, url):
        return bool(re.search(r"\.(m3u8|mp4|flv|mkv|avi|mov|ts)(\?|$)",
                              str(url), re.I))

    def playerContent(self, flag, id, vipFlags=None):
        ep = str(id).strip()
        # 壳子可能传整行"集名$载荷", 先剥前缀
        if "$" in ep:
            head, _, tail = ep.partition("$")
            if "=" not in head and "&" not in head and tail:
                ep = tail.strip()
        if ep.startswith("http") and self.isVideoFormat(ep):
            return {"parse": 0, "playUrl": "", "url": ep,
                    "format": self._format_of(ep),
                    "header": {"User-Agent": UA, "Referer": self.site + "/"}}
        m = re.search(r"/vodplay/(\d+)-(\d+)-(\d+)", ep)
        if m:
            ep = "%s-%s-%s" % m.groups()
        elif ep.isdigit():
            ep = "%s-1-1" % ep
        if not re.fullmatch(r"\d+-\d+-\d+", ep):
            return {"parse": 1, "playUrl": "", "url": ep, "header": {}}
        try:
            page = self._fetch_retry("%s/vodplay/%s/" % (self.site, ep))
        except Exception:
            page = ""
        url = ""
        if page:
            data_m = re.search(r"var\s+player_data\s*=\s*(\{.*?\})\s*</script>",
                               page, re.S)
            if data_m:
                try:
                    data = json.loads(data_m.group(1))
                    url = self._decode_play_url(
                        str(data.get("url") or ""), data.get("encrypt"))
                except Exception:
                    url = ""
            if not url:
                direct = re.search(r'(https?:\\/\\/[^\s"\'<>]+\.m3u8[^\s"\'<>]*)', page)
                if direct:
                    url = direct.group(1).replace("\\/", "/")
        if url:
            if not url.startswith("http"):
                url = self._abs(url)
            return {"parse": 0, "playUrl": "", "url": url,
                    "format": self._format_of(url),
                    "header": {"User-Agent": UA, "Referer": self.site + "/"}}
        return {"parse": 1, "playUrl": "", "url": ep, "header": {}}
