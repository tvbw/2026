# -*- coding: utf-8 -*-
import sys
import re
import time
import requests
from urllib.parse import quote
from requests.adapters import HTTPAdapter

sys.path.append('..')
try:
    from base.spider import Spider
except ImportError:
    class Spider:
        def fetch(self, url, headers=None, **kw):
            import requests as rq
            kw.pop('timeout', None)
            r = rq.get(url, headers=headers, timeout=15, **kw)
            r.encoding = 'utf-8'
            return r

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"
HOSTS = ["https://www.fullhd.to", "https://www.fullhd.xxx"]
HOST = HOSTS[0]
_CATS = None
_SKIP = {'vr-virtual-reality', 'danish', 'iranian', 'shemale-3p', 'shemale-fuck', 'partner-show', 'shemale-threesome', 'chinese'}
_PINFO_TTL = 900  # 15 分钟内复用缓存，播放秒开


class Spider(Spider):
    def init(self, extend=""):
        global HOST, _CATS
        _CATS = None
        self._sess = None
        self._pinfo = None
        ext = (extend or '').strip()
        if ext.startswith('http'):
            HOST = ext.rstrip('/')
            return
        for d in HOSTS:
            try:
                r = self.fetch(d + '/zh/', headers={"User-Agent": UA}, timeout=10000)
                u = getattr(r, 'url', '') or ''
                m = re.match(r'(https?://[^/]+)', u)
                if m:
                    HOST = m.group(1).rstrip('/')
                    return
                if getattr(r, 'status_code', 0) == 200:
                    HOST = d
                    return
            except:
                pass
        HOST = HOSTS[0]

    def _get_session(self):
        if self._sess is None:
            s = requests.Session()
            adapter = HTTPAdapter(pool_connections=10, pool_maxsize=10, max_retries=1)
            s.mount('http://', adapter)
            s.mount('https://', adapter)
            s.headers.update({
                "User-Agent": UA,
                "Referer": HOST + "/",
                "Accept-Language": "zh-CN,zh;q=0.9",
            })
            self._sess = s
        return self._sess

    def _cats(self):
        global _CATS
        if _CATS:
            return _CATS
        try:
            r = self.fetch(f"{HOST}/zh/categories/", headers={"User-Agent": UA}, timeout=20000)
            h = r.text if hasattr(r, 'text') else str(r)
            cats, seen = [], set()
            for m in re.finditer(r'href="[^"]*/zh/categories/([a-z0-9-]+)/"[^>]*title="([^"]+)"', h):
                s, n = m.group(1), m.group(2).strip()
                if s in seen or s in _SKIP:
                    continue
                seen.add(s)
                if n.count('（') > n.count('）'):
                    n = n.split('（')[0].strip()
                if n.count('(') > n.count(')'):
                    n = n.split('(')[0].strip()
                if re.search(r'[\u3040-\u30ff]', n):
                    n = s.replace('-', ' ').title()
                if n:
                    cats.append({"type_id": s, "type_name": n})
            _CATS = cats[:40] or [{"type_id": "latest-updates", "type_name": "最新更新"}]
        except:
            _CATS = [{"type_id": "latest-updates", "type_name": "最新更新"}]
        return _CATS

    def homeContent(self, filter=False):
        return {"class": self._cats(), "list": []}

    def homeVideoContent(self):
        try:
            r = self.fetch(f"{HOST}/zh/latest-updates/", headers={"User-Agent": UA}, timeout=30000)
            h = r.text if hasattr(r, 'text') else str(r)
            return {"list": self._items(h)}
        except:
            return {"list": []}

    def categoryContent(self, tid, pg=1, filter=False, extend=""):
        pn = 1
        try:
            pn = max(int(str(pg)), 1)
        except:
            pass
        try:
            url = f"{HOST}/zh/categories/{tid}/" if pn <= 1 else f"{HOST}/zh/categories/{tid}/{pn}/"
            r = self.fetch(url, headers={"User-Agent": UA}, timeout=30000)
            h = r.text if hasattr(r, 'text') else str(r)
            items = self._items(h)
            return {
                "page": pn,
                "pagecount": self._pagecount(h, pn),
                "limit": 24,
                "total": len(items),
                "list": items
            }
        except:
            return {"page": pn, "pagecount": 1, "limit": 24, "total": 0, "list": []}

    # ---------- 画质过滤 ----------
    def _filter_sources(self, srcs):
        """只保留 720p / 1080p（2160p 视作 1080p），720p 排第一（默认播放）。"""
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
        """对默认播放源做一次轻量 HEAD，跟随 302 拿最终 CDN 地址；失败就用原 URL。"""
        if not url or not url.startswith('http'):
            return url
        try:
            r = self._get_session().head(url, timeout=2, allow_redirects=True)
            if r.status_code in (200, 206) and r.url:
                return r.url
        except Exception:
            pass
        return url

    # ---------- 详情页 ----------
    def detailContent(self, ids):
        vid = str(ids[0] if isinstance(ids, list) else ids)
        m = re.search(r'(\d+)', vid)
        if not m:
            return {"list": []}
        vid = m.group(1)
        try:
            s = self._get_session()
            r = s.get(f"{HOST}/zh/videos/{vid}/x/", timeout=20000)
            h = r.text if hasattr(r, 'text') else str(r)
        except:
            return {"list": []}

        srcs = self._filter_sources(
            re.findall(r"<source src='([^']+)'[^>]*label=\"([^\"]+)\"", h)
        )
        if not srcs:
            return {"list": []}

        # 预解析默认源（720p），点击播放时无需再发任何网络请求 → 秒开
        try:
            srcs[0] = (self._resolve_head(srcs[0][0]), srcs[0][1])
        except Exception:
            pass

        ck = '; '.join(f"{k}={v}" for k, v in s.cookies.items())
        self._pinfo = (vid, srcs, ck, time.time())

        h1 = re.search(r'<h1[^>]*>(.*?)</h1>', h, re.S)
        name = re.sub(r'<[^>]+>', '', h1.group(1)).strip() if h1 else ""
        name = re.sub(r'\s*/\s*\d{2}\.\d{2}\.\d{4}\s*$', '', name).strip()
        if not name:
            return {"list": []}

        desc = re.search(r'property="og:description" content="([^"]+)"', h)
        content = desc.group(1) if desc else ""
        actors = []
        dm = re.search(r'由\s*([^。]+?)\s*主演', content)
        if dm:
            actors = [a.strip() for a in re.split(r'\s*(?:和|与|、|,)\s*', dm.group(1)) if a.strip()]
        tags = re.findall(r'<meta property="video:tag" content="([^"]+)"', h)[:10]
        dur = re.search(r'video:duration" content="(\d+)"', h)
        mins, secs = divmod(int(dur.group(1)) if dur else 0, 60)
        durstr = f"{mins:02d}:{secs:02d}"
        pic = re.search(r'property="og:image" content="([^"]+)"', h)
        vod = {
            "vod_id": vid, "vod_name": name[:80],
            "vod_pic": pic.group(1) if pic else "",
            "vod_year": "", "vod_area": "",
            "vod_class": ",".join(tags),
            "vod_director": "", "vod_actor": ",".join(actors),
            "vod_content": content,
            "vod_remarks": f"{durstr} {srcs[0][1]}",
            "vod_play_from": "$$$".join(l for _, l in srcs),
            "vod_play_url": "$$$".join(f"第1集${u}" for u, _ in srcs)
        }
        return {"list": [vod]}

    def searchContent(self, key, quick=False, pg="1"):
        pn = 1
        try:
            pn = max(int(str(pg)), 1)
        except:
            pass
        try:
            url = f"{HOST}/zh/search/{quote(key)}/" if pn <= 1 else f"{HOST}/zh/search/{quote(key)}/{pn}/"
            r = self.fetch(url, headers={"User-Agent": UA}, timeout=30000)
            h = r.text if hasattr(r, 'text') else str(r)
            return {"list": self._items(h)}
        except:
            return {"list": []}

    # ---------- 播放 ----------
    def _make_play(self, pinfo, flag):
        hdr = {"Referer": HOST + "/", "User-Agent": UA}
        if pinfo[2]:
            hdr["Cookie"] = pinfo[2]
        for su, lab in pinfo[1]:
            if lab == flag:
                return {"parse": 0, "url": su, "header": hdr}
        if pinfo[1]:
            return {"parse": 0, "url": pinfo[1][0][0], "header": hdr}
        return {"url": ""}

    def playerContent(self, flag, id, vipFlags=None):
        u = str(id) if id else str(flag)
        if not u.startswith('http'):
            return {"url": ""}
        m = re.search(r'/(\d+)_\d+m\.mp4', u) or re.search(r'/zh/videos/(\d+)/', u)
        vid = m.group(1) if m else ''

        # 快速路径：15 分钟内命中缓存，直接用预解析好的地址，零网络请求
        pinfo = self._pinfo
        if pinfo and pinfo[0] == vid and pinfo[3] and (time.time() - pinfo[3]) < _PINFO_TTL:
            return self._make_play(pinfo, flag)

        # 慢速路径：缓存过期/无缓存时刷新（罕见）
        try:
            s = self._get_session()
            r = s.get(f"{HOST}/zh/videos/{vid}/x/", timeout=15000)
            h = r.text if hasattr(r, 'text') else str(r)
            srcs = self._filter_sources(
                re.findall(r"<source src='([^']+)'[^>]*label=\"([^\"]+)\"", h)
            )
            if srcs:
                try:
                    srcs[0] = (self._resolve_head(srcs[0][0]), srcs[0][1])
                except Exception:
                    pass
                ck = '; '.join(f"{k}={v}" for k, v in s.cookies.items())
                self._pinfo = (vid, srcs, ck, time.time())
                return self._make_play(self._pinfo, flag)
        except Exception:
            pass
        return {"url": u}

    def localProxy(self, param):
        return []

    def _pagecount(self, html, current_page=1):
        m = re.search(r'class="last"><a href="[^"]*?/(\d+)/"', html)
        if m:
            return int(m.group(1))
        pages = re.findall(r'<li class="page"><a href="[^"]*?/(\d+)/"', html)
        max_page = current_page
        for p in pages:
            try:
                n = int(p)
                if n > max_page:
                    max_page = n
            except:
                pass
        if re.search(r'class="next"', html) and max_page <= current_page + 5:
            max_page = current_page + 5
        return max_page

    def _items(self, html):
        if '找不到网页' in html or 'Page not Found' in html:
            return []
        items, seen = [], set()
        starts = [m.start() for m in re.finditer(r'<div class="item">', html)]
        for i, st in enumerate(starts):
            en = starts[i + 1] if i + 1 < len(starts) else len(html)
            blk = html[st:en]
            m = re.search(r'<a href="[^"]*/zh/videos/(\d+)/[^"]*"[^>]*title="([^"]*)"', blk)
            if not m:
                continue
            vid, name = m.group(1), m.group(2).strip()
            if not vid or not name or vid in seen:
                continue
            seen.add(vid)
            pic = re.search(r'(?:data-src|src)="(https://img[^"]+)"', blk)
            dur = re.search(r'class="duration"[^>]*>([^<]+)<', blk)
            q = re.search(r'class="quality"[^>]*>([^<]+)<', blk)
            d = dur.group(1).strip() if dur else ""
            tm = re.search(r'(\d+:\d+)', d)
            rem = (q.group(1).strip() if q else "") + (" " + (tm.group(1) if tm else d) if d else "")
            items.append({
                "vod_id": vid,
                "vod_name": name[:60],
                "vod_pic": pic.group(1) if pic else "",
                "vod_remarks": rem.strip(),
            })
        return items
