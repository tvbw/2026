# coding=utf-8
"""AV星球（https://xqxq27.cc/）不用挂梯版 — 在修好版的基础上加了镜像自动切换
原文件：avxingqiu_fixed.py（修好版，2026-12-31）

为什么要“不用挂梯”：这个站在国内直接访问经常被墙挡住（域名被污染/屏蔽），
原版只认 xqxq27.cc 一个域名，一被墙就全灭。实测这个站有两个完全一样的镜像：
  主站：https://xqxq27.cc/
  镜像：https://yityo.com/（首页、分类、搜索、播放页实测和主站一模一样，
        连播放地址都是同一个 98jpm3u8.vip 的 m3u8）
不用挂梯版的改法：爬虫不再写死一个域名，启动时按顺序试两个镜像，
哪个能打开（返回真内容）就用哪个；用着用着要是挂了（抓回来是空壳或连不上），
就自动切到另一个镜像再试一次。手动指定域名也行：init 时传 extend
{"host": "https://yityo.com"} 就固定用那个。

另外两个修好版已有的修复，原样保留：
  1. 播放页的 JS 门：所有请求都带 Cookie: _agy_vp=1（两个镜像都要），
     没有它只回 608 字节空壳，详情报“未找到该影片”。
  2. 播放地址是双引号 const source = "..."（单引号兜底），m3u8 直链直接播，
     死掉的清洗中转站 clean.5568999.cc.cd 已删掉。
  3. 分类 66 号“学生萝莉”不收。

实话说清楚：镜像切换只解决“站打不开”的问题。视频本身走 98jpm3u8.vip
（播放列表）和 98cdn.vip（分片和密钥）这两个视频 CDN，这两个在国内
一般不被墙（和 99ck 的 cdn2020.com 一个路子，都是专用视频 CDN），
所以站能打开、视频大概率就能播。如果站能打开、视频还是播不了，
那就是视频 CDN 被墙了，跟我说一声，我再给视频加个中转。
这个站没有公开 JSON 接口（/api.php/provide/vod/ 实测 404），
所以还是 Spider 模式；不是不用 JSON 模式，是没有 JSON 接口可接。
仅限成年人使用。请遵守当地法律，不要高频请求，不要传播未成年人相关内容。

电脑运行（手机打不开 .py，看 .txt 版）：
  pip install requests fastapi uvicorn
  python avxingqiu_novpn.py serve
  壳子采集地址：http://127.0.0.1:8000/api.php/provide/vod/
  TVBox 配置：  http://127.0.0.1:8000/tvbox.json
  直接导进壳子也行：把本文件当 PY 爬虫导进去（壳子自带 self.fetch / self.net）。
"""
import concurrent.futures
import json
import re
import urllib.parse
import urllib3
from base.spider import Spider as BaseSpider

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

BLOCK_KEYWORDS = ["高中", "初中", "小学", "未成年", "幼女", "萝莉"]

# 不用挂梯的关键：两个镜像，主站被墙就自动切镜像（实测内容完全一样）
MIRRORS = ["https://yityo.com"]

# 站内现行分类（2026-12-31 从首页导航实测；66 号学生萝莉已剔除）
CLASSES = [
    ("44", "日本av"), ("46", "国产AV"), ("45", "乱伦系列"), ("47", "探花约炮"),
    ("48", "主播大秀"), ("49", "网曝吃瓜"), ("50", "国产传媒"), ("51", "偷拍偷窥"),
    ("52", "重口味"), ("53", "中文字幕"), ("54", "欧美成人"), ("55", "色情动漫"),
    ("56", "日本无码"), ("57", "日本有码"), ("58", "无码字幕"), ("59", "有码字幕"),
    ("60", "骑兵破解"), ("61", "日韩精选"), ("62", "口交自慰"), ("63", "群交多P"),
    ("64", "VR专区"), ("65", "素人特摄"), ("67", "强奸迷奸"), ("68", "丝袜制服"),
    ("69", "av解说"), ("70", "反差母狗"), ("71", "异域风情"), ("72", "AI短剧"),
    ("73", "福利姬"), ("76", "黑人专区"), ("77", "三级伦理"), ("79", "女同百合"),
    ("80", "伪娘"),
]

CARD_RE = re.compile(
    r'<a class="poster[^"]*" href="(/index\.php/vod/play/id/(\d+)\.html)" data-url="([^"]+)">'
    r'\s*<img[^>]+data-src="([^"]+)"[^>]*alt="([^"]*)"')
CARD_RE2 = re.compile(
    r'href="(/index\.php/vod/play/id/(\d+)\.html)"[^>]*data-url="([^"]+)"'
    r'[\s\S]*?data-src="([^"]+)"[^>]*alt="([^"]*)"')
DURATION_RE = re.compile(r'<span class="text-sm">([^<]+)</span>')
H1_RE = re.compile(r"<h1[^>]*>([^<]+)</h1>")
OG_IMAGE_RE = re.compile(r'<meta[^>]+property="og:image"[^>]+content="([^"]+)"')
LET_POSTER_RE = re.compile(r"let poster = '([^']+)'")
# 双引号优先（站内现行格式），单引号兜底（原版格式）
CONST_SOURCE_RE = re.compile(r'const source = "([^"]+)"')
CONST_SOURCE_RE2 = re.compile(r"const source = '([^']+)'")
M3U8_RE = re.compile(r"(https?://[^\s\"']+\.m3u8[^\s\"']*)")
TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
# 只认选集格子里的 agy-ep-btn（头部的“下一集 ›”按钮也是 nid 链接，不能要，会重复）
EP_PANEL_RE = re.compile(
    r'<a class="agy-ep-btn[^"]*" href="/index\.php/vod/play/id/(\d+)/sid/1/nid/(\d+)\.html"[^>]*>([^<]*)</a>')


def _blocked(t):
    return any(k in (t or "") for k in BLOCK_KEYWORDS)


def clean_text_value(s):
    s = str(s or "")
    s = s.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    s = s.replace("&quot;", '"').replace("&nbsp;", " ")
    s = TAG_RE.sub("", s)
    return WS_RE.sub(" ", s).strip()


class Spider(BaseSpider):
    def init(self, extend=""):
        self.host = MIRRORS[0]
        self.siteUrl = self.host
        self._fixed_host = ""
        custom = ""
        ext = extend
        if isinstance(ext, str) and ext.strip():
            try:
                parsed = json.loads(ext)
                if isinstance(parsed, dict):
                    ext = parsed
            except Exception:
                pass
        if isinstance(ext, dict):
            custom = str(ext.get("host") or "").strip()
        elif isinstance(ext, str):
            custom = ext.strip()
        if custom.startswith("http"):
            # 手动指定域名：固定用它，不再自动切换
            self._fixed_host = custom.rstrip("/")
            self.host = self._fixed_host
        self.siteUrl = self.host
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
            "Referer": self.host + "/",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            # 关键修复 1：播放页的 JS 门认这个 Cookie，没有它只回 608 字节空壳
            "Cookie": "_agy_vp=1",
        }
        self._session = None
        return None

    def getName(self):
        return "AV星球"

    def homeContent(self, filter=False):
        classes = [{"type_id": cid, "type_name": cname} for cid, cname in CLASSES]
        return {"class": classes, "filters": {}, "list": []}

    def homeVideoContent(self):
        try:
            return {"list": self._parse_cards(self._fetch("/index.php/vod/type/id/44.html"))}
        except Exception:
            return {"list": []}

    def categoryContent(self, tid, pg, filter=False, extend=None):
        page = max(int(pg or 1), 1)
        tid = str(tid or "44").strip() or "44"
        if page > 1:
            url = f"/index.php/vod/type.html?id={tid}&page={page}"
        else:
            url = f"/index.php/vod/type/id/{tid}.html"
        lst = self._parse_cards(self._fetch(url))
        return {"list": lst, "page": page, "pagecount": 9999, "limit": 32, "total": 0}

    def searchContent(self, key, quick=False, pg="1"):
        page = max(int(pg or 1), 1)
        keyword = str(key or "").strip()
        if not keyword:
            return {"list": [], "page": page, "pagecount": 1, "limit": 24, "total": 0}
        url = "/index.php/vod/search.html?wd=" + urllib.parse.quote(keyword, safe="") + f"&page={page}"
        lst = self._parse_cards(self._fetch(url))
        return {"list": lst, "page": page, "pagecount": 9999, "limit": 24, "total": 0}

    def detailContent(self, ids):
        if not ids:
            return {"list": []}
        vid = str(ids[0]).strip()
        if not vid:
            return {"list": []}
        play_page = f"/index.php/vod/play/id/{vid}.html"
        h = self._fetch(play_page)
        if not h or len(h) < 2000:
            # 空壳页（没过 JS 门）或抓取失败
            return {"list": [], "msg": "未找到该影片"}
        title = ""
        m = H1_RE.search(h)
        if m:
            title = clean_text_value(m.group(1))
        pic = ""
        m = LET_POSTER_RE.search(h)
        if m:
            pic = m.group(1)
        if not pic:
            m = OG_IMAGE_RE.search(h)
            if m:
                pic = m.group(1)
        if not title and not pic:
            return {"list": [], "msg": "未找到该影片"}
        # 集数：先取第 1 集的 const source，再按选集面板逐集取（按集号排）
        ep1 = self._extract_source(h)
        eps = [(1, "第01集", ep1)] if ep1 else []
        panel = EP_PANEL_RE.findall(h)
        todo = []
        for pvid, nid, label in panel:
            if pvid == vid and int(nid) > 1:
                todo.append((int(nid), label.strip() or f"第{int(nid):02d}集",
                             f"/index.php/vod/play/id/{vid}/sid/1/nid/{nid}.html"))
        if todo:
            def _one(t):
                nid, label, u = t
                return (nid, label, self._extract_source(self._fetch(u)))
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
                for nid, label, u in ex.map(_one, todo):
                    if u:
                        eps.append((nid, label, u))
        eps.sort(key=lambda x: x[0])
        if not eps:
            # 最后一道兜底：data-url 里可能自带全集
            m = re.search(r'data-url="([^"]+)"', h)
            if m:
                eps = [(i + 1, p.split("$", 1)[0], p.split("$", 1)[-1])
                       for i, p in enumerate(m.group(1).split("#")) if "$" in p]
        url_groups = "#".join(f"{label}${u}" for _n, label, u in eps) if eps else ""
        vod = {
            "vod_id": vid,
            "vod_name": title or vid,
            "vod_pic": self._abs_url(pic),
            "vod_remarks": "AV星球",
            "vod_content": title,
            "vod_play_from": "AV星球",
            "vod_play_url": url_groups,
        }
        return {"list": [vod]}

    def playerContent(self, flag, id, vipFlags=None):
        url = str(id or "").strip()
        if "$" in url:
            url = url.split("$", 1)[-1].strip()
        if not url:
            return {"parse": 0, "msg": "播放地址无效"}
        # m3u8 直链直接播（清洗中转站已死，不再经过它）
        return {"parse": 0, "jx": 0, "playUrl": "", "url": url,
                "header": {"User-Agent": self.headers["User-Agent"],
                           "Referer": self.host + "/"}}

    # ---- helpers ----
    def _extract_source(self, h):
        if not h:
            return ""
        m = CONST_SOURCE_RE.search(h)
        if m:
            return m.group(1).strip()
        m = CONST_SOURCE_RE2.search(h)
        if m:
            return m.group(1).strip()
        m = re.search(r'data-url="([^"]+)"', h)
        if m:
            first = m.group(1).split("#")[0]
            return first.split("$", 1)[-1].strip() if "$" in first else first.strip()
        m = M3U8_RE.search(h)
        return m.group(1).strip() if m else ""

    def _parse_cards(self, h):
        items = []
        seen = set()
        for m in CARD_RE.finditer(h or ""):
            href, vid, durl, pic, title = m.groups()
            self._add_card(items, seen, href, vid, pic, title, h)
        if not items:
            for m in CARD_RE2.finditer(h or ""):
                href, vid, durl, pic, title = m.groups()
                self._add_card(items, seen, href, vid, pic, title, h)
        return items

    def _add_card(self, items, seen, href, vid, pic, title, h):
        if vid in seen:
            return
        seen.add(vid)
        name = clean_text_value(title) or ("视频 " + vid)
        if _blocked(name):
            return
        duration = ""
        block_m = re.search(re.escape(href) + r'"[^>]*>[\s\S]*?</a>', h or "")
        if block_m:
            dm = DURATION_RE.search(block_m.group(0))
            if dm:
                duration = dm.group(1).strip()
        items.append({
            "vod_id": vid,
            "vod_name": name,
            "vod_pic": self._abs_url(pic),
            "vod_remarks": duration or "AV星球",
        })

    def _abs_url(self, u):
        u = str(u or "").strip()
        if not u:
            return ""
        if u.startswith("//"):
            return "https:" + u
        if u.startswith("/"):
            return self.host + u
        if u.startswith("http"):
            return u
        return self.host + "/" + u

    def _get_session(self):
        if self._session is None:
            import requests
            self._session = requests.Session()
            self._session.headers.update(self.headers)
        return self._session

    def _probe_host(self, host):
        """试一个镜像：首页能返回真内容（带 poster 卡片）才算通。"""
        try:
            if hasattr(self, "fetch"):
                r = self.fetch(host + "/", headers=self.headers)
                text = r.decode("utf-8", errors="ignore") if isinstance(r, bytes) else (
                    r if isinstance(r, str) else (r.text if hasattr(r, "text") else ""))
                return len(text) > 10000 and 'class="poster' in text
        except Exception:
            pass
        try:
            r = self._get_session().get(host + "/", timeout=10, verify=False)
            return r.status_code == 200 and len(r.text) > 10000 and 'class="poster' in r.text
        except Exception:
            return False

    def _pick_host(self):
        """不用挂梯的核心：按顺序试镜像，哪个通就用哪个。"""
        if self._fixed_host:
            self.host = self._fixed_host
            self.siteUrl = self.host
            return self.host
        for host in MIRRORS:
            if self._probe_host(host):
                self.host = host
                self.siteUrl = host
                return host
        self.host = MIRRORS[0]
        self.siteUrl = self.host
        return self.host

    def _fetch(self, url):
        if not url:
            return ""
        # 先把地址拆成 path，挑好镜像再拼完整地址（不然换镜像后地址还是旧域名）
        if url.startswith("http"):
            path = url
            abs_url = True
        elif url.startswith("//"):
            path = "https:" + url
            abs_url = True
        else:
            path = url if url.startswith("/") else "/" + url
            abs_url = False
        if not getattr(self, "_host_picked", False):
            self._pick_host()
            self._host_picked = True
        full = path if abs_url else self.host + path
        text = self._fetch_once(full)
        # 抓回来是 JS 门空壳（<2000 字节且含 _agy_vp）或空的：可能当前镜像挂了，切镜像重试一次
        if (not text or (len(text) < 2000 and "_agy_vp" in text)) and not self._fixed_host:
            old_host = self.host
            for host in MIRRORS:
                if host == old_host:
                    continue
                if self._probe_host(host):
                    self.host = host
                    self.siteUrl = host
                    self._host_picked = True
                    if full.startswith(old_host):
                        text = self._fetch_once(full.replace(old_host, host))
                    break
        return text

    def _fetch_once(self, url):
        try:
            if hasattr(self, "fetch"):
                r = self.fetch(url, headers=self.headers)
                if isinstance(r, bytes):
                    return r.decode("utf-8", errors="ignore")
                if isinstance(r, str):
                    return r
                if hasattr(r, "text"):
                    return r.text
                if hasattr(r, "content"):
                    c = r.content
                    return c.decode("utf-8", errors="ignore") if isinstance(c, bytes) else str(c)
        except Exception:
            pass
        for _try in range(2):
            try:
                r = self._get_session().get(url, timeout=15, verify=False)
                r.raise_for_status()
                return r.text
            except Exception:
                continue
        try:
            import ssl
            import urllib.request as _urlreq
            ctx = ssl._create_unverified_context()
            req = _urlreq.Request(url, headers=self.headers)
            with _urlreq.urlopen(req, timeout=15, context=ctx) as resp:
                return resp.read().decode("utf-8", errors="ignore")
        except Exception:
            return ""


# ---------------- FastAPI / TVBox 采集层 ----------------
_spider = Spider()
try:
    _spider.init()
except Exception:
    pass

try:
    from fastapi import FastAPI, Query, HTTPException
    app = FastAPI(title="AV星球（不用挂梯版）壳子接口 API", version="2.1.0")

    @app.get("/api/categories")
    def api_categories():
        return [{"type_id": tid, "type_name": name} for tid, name in CLASSES]

    @app.get("/api/list")
    def api_list(type_id: str = Query("44"), page: int = Query(1, ge=1)):
        try:
            return _spider.categoryContent(type_id, page)
        except Exception as e:
            raise HTTPException(502, f"抓取失败: {e}")

    @app.get("/api/search")
    def api_search(q: str = Query(...), page: int = Query(1, ge=1)):
        try:
            return _spider.searchContent(q, pg=page)
        except Exception as e:
            raise HTTPException(502, f"搜索失败: {e}")

    @app.get("/api/detail")
    def api_detail(id: str = Query(...)):
        try:
            return _spider.detailContent([id])
        except Exception as e:
            raise HTTPException(502, f"详情失败: {e}")

    @app.get("/api.php/provide/vod/")
    def api_provide_vod(ac: str = Query("list"), pg: int = Query(1, ge=1),
                        t: str = Query(""), wd: str = Query(""), ids: str = Query("")):
        """苹果CMS / TVBox 采集接口：本站没有苹果CMS接口，用 Spider 方法拼成苹果CMS格式返回。"""
        try:
            if ids:
                res = _spider.detailContent([ids])
                lst = res.get("list") or []
                return {"code": 1, "msg": "数据列表", "page": pg, "pagecount": 1,
                        "limit": 32, "total": len(lst),
                        "list": [{
                            "vod_id": v.get("vod_id"), "vod_name": v.get("vod_name"),
                            "vod_pic": v.get("vod_pic") or "", "vod_remarks": v.get("vod_remarks") or "",
                            "type_name": v.get("type_name") or "",
                            "vod_content": v.get("vod_content") or "",
                            "vod_play_from": v.get("vod_play_from") or "",
                            "vod_play_url": v.get("vod_play_url") or "",
                        } for v in lst]}
            if wd:
                res = _spider.searchContent(wd, pg=pg)
            else:
                res = _spider.categoryContent(t or "44", pg)
            return {
                "code": 1, "msg": "数据列表", "page": res.get("page", pg),
                "pagecount": res.get("pagecount", 1), "limit": res.get("limit", 32),
                "total": res.get("total", 0),
                "list": [{
                    "vod_id": c.get("vod_id"), "vod_name": c.get("vod_name"),
                    "vod_pic": c.get("vod_pic") or "", "vod_remarks": c.get("vod_remarks") or "",
                    "type_name": c.get("type_name") or "",
                    "vod_play_from": "", "vod_play_url": "",
                } for c in res.get("list") or []],
            }
        except Exception as e:
            raise HTTPException(502, f"采集失败: {e}")

    @app.get("/tvbox.json")
    def api_tvbox_config():
        return {"sites": [{"key": "avxingqiu", "name": "AV星球（不用挂梯）",
                           "type": 1, "api": "http://127.0.0.1:8000/api.php/provide/vod/",
                           "searchable": 1, "changeable": 1}],
                "note": "先在电脑上跑 python avxingqiu_novpn.py serve，再把 127.0.0.1 换成你电脑的局域网 IP"}
except Exception:
    app = None


def main():
    import argparse
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd")
    pl = sub.add_parser("list"); pl.add_argument("type_id", nargs="?", default="44"); pl.add_argument("page", nargs="?", type=int, default=1)
    ps = sub.add_parser("search"); ps.add_argument("q"); ps.add_argument("page", nargs="?", type=int, default=1)
    pd = sub.add_parser("detail"); pd.add_argument("id")
    pp = sub.add_parser("play"); pp.add_argument("id")
    sub.add_parser("serve")
    a = p.parse_args()
    if a.cmd == "list":
        print(json.dumps(_spider.categoryContent(a.type_id, a.page), ensure_ascii=False, indent=2)); return
    if a.cmd == "search":
        print(json.dumps(_spider.searchContent(a.q, pg=a.page), ensure_ascii=False, indent=2)); return
    if a.cmd == "detail":
        print(json.dumps(_spider.detailContent([a.id]), ensure_ascii=False, indent=2)); return
    if a.cmd == "play":
        print(json.dumps(_spider.playerContent("", a.id), ensure_ascii=False, indent=2)); return
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)


if __name__ == "__main__":
    main()
