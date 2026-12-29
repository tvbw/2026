# -*- coding: utf-8 -*-
# 泄欲中心 xn--r20a.xyzxsp.asia · TVBox Python Spider
# 遮天法判定: 道宫境 DaoGong_ShenZang (Lv1, MacCMS v8 + 雷池 WAF robot_verify + 详情页直出 m3u8)
# 九秘: 临(请求头) 斗(列表解析/修图) 者(分级异常) 皆(m3u8清洗) 前(播放提取) 列(Referer) 阵(localProxy)
# 实测 2026-12-28: 首页/分类/详情/搜索均可达; 首访需 POST /ajax.php?action=robot_verify 拿 c6s_RobotVerify cookie。
import html as html_module
import json
import re
from urllib.parse import quote, unquote, urljoin, urlparse

import requests

try:
    from base.spider import Spider
except ImportError:
    class Spider(object):
        pass


DEFAULT_CONFIG = {
    "name": "泄欲中心",
    "host": "https://xn--r20a.xyzxsp.asia",
    "channel": "8ctzjm53i",
    "realm": "道宫·五脏神藏",
    "defense_level": 1,
    "endpoints": {
        "home": "/index.php?m=vod-index-pg-{pg}.htm",
        "category": "/index.php?m=vod-type-id-{tid}-pg-{pg}.htm",
        "detail": "/index.php?m=vod-detail-id-{id}.htm",
        "search": "/index.php?m=vod-search-wd-{key}.htm",
        "search_page": "/index.php?m=vod-search-pg-{pg}-wd-{key}.htm",
        "robot_verify": "/ajax.php?action=robot_verify",
    },
    "headers": {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
    },
    # 站点导航分类(2026-12-28 实测); 不收录涉及非自愿主题的分类
    "classes": [
        {"type_id": "921", "type_name": "国产情色"},
        {"type_id": "922", "type_name": "主播直播"},
        {"type_id": "923", "type_name": "日本无码"},
        {"type_id": "924", "type_name": "日本有码"},
        {"type_id": "925", "type_name": "中文字幕"},
        {"type_id": "927", "type_name": "巨乳美乳"},
        {"type_id": "928", "type_name": "制服诱惑"},
        {"type_id": "929", "type_name": "熟女人妻"},
        {"type_id": "931", "type_name": "精品传媒"},
        {"type_id": "932", "type_name": "动漫精品"},
        {"type_id": "933", "type_name": "欧美情色"},
        {"type_id": "2212", "type_name": "网曝事件"},
        {"type_id": "1119", "type_name": "三级伦理"},
    ],
    "m3u8_clean": {"ad_keywords": ["ad", "ads", "advert", "/gg/", "promo"], "min_duration": 1.2},
    "timeout": 15,
    "debug": False,
}


class DouZiMi(object):
    @staticmethod
    def clean_text(raw):
        text = html_module.unescape(str(raw or ""))
        text = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", " ", text, flags=re.I)
        text = re.sub(r"<[^>]+>", " ", text)
        return re.sub(r"\s+", " ", text).strip()

    @staticmethod
    def fix_pic(url, host=""):
        if not url:
            return ""
        fixed = html_module.unescape(str(url)).replace("\\/", "/").strip()
        if fixed.startswith("//"):
            fixed = "https:" + fixed
        return urljoin(host.rstrip("/") + "/", fixed) if host else fixed


class JieZiMi(object):
    @staticmethod
    def clean_m3u8(text, base_url="", config=None):
        cfg = (config or {}).get("m3u8_clean", {}) if isinstance(config, dict) else {}
        keywords = cfg.get("ad_keywords", [])
        lines = []
        for line in str(text or "").splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and base_url:
                lines.append(urljoin(base_url, stripped))
            elif 'URI="' in line and base_url:
                lines.append(re.sub(r'URI="([^"]+)"',
                                    lambda m: 'URI="' + urljoin(base_url, m.group(1)) + '"', line))
            else:
                lines.append(line)
        out, i, removed = [], 0, 0
        while i < len(lines):
            line = lines[i]
            if line.startswith("#EXTINF:") and i + 1 < len(lines):
                uri = lines[i + 1].strip()
                try:
                    duration = float(re.search(r"#EXTINF:([\d.]+)", line).group(1))
                except (AttributeError, ValueError):
                    duration = 999.0
                if any(k.lower() in uri.lower() for k in keywords) and duration <= 3.0:
                    removed += 1
                    i += 2
                    continue
                out.extend([line, lines[i + 1]])
                i += 2
                continue
            out.append(line)
            i += 1
        if removed:
            adjusted = []
            for line in out:
                if line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
                    try:
                        line = "#EXT-X-MEDIA-SEQUENCE:" + str(
                            int(line.split(":", 1)[1].strip()) + removed)
                    except ValueError:
                        pass
                adjusted.append(line)
            out = adjusted
        return "\n".join(out)


class Spider(Spider):
    realm_name = DEFAULT_CONFIG["realm"]
    defense_level = DEFAULT_CONFIG["defense_level"]

    def __init__(self):
        self.config = json.loads(json.dumps(DEFAULT_CONFIG))
        self.siteUrl = self.config["host"]
        self.headers = dict(self.config["headers"])
        self.headers["Referer"] = self.siteUrl + "/"
        self.session = requests.Session()
        self.session.headers.update(self.headers)
        self._verified = False

    def getName(self):
        return self.config.get("name", "泄欲中心")

    def init(self, extend=""):
        if not extend:
            return
        try:
            data = json.loads(extend) if isinstance(extend, str) else extend
        except json.JSONDecodeError:
            data = {}
        if isinstance(data, dict):
            if data.get("host"):
                self.siteUrl = str(data["host"]).rstrip("/")
                self.headers["Referer"] = self.siteUrl + "/"
                self.session.headers.update(self.headers)
                self._verified = False
            if data.get("channel"):
                self.config["channel"] = str(data["channel"])
            if data.get("proxy"):
                proxy = str(data["proxy"])
                self.session.proxies.update({"http": proxy, "https": proxy})

    def isVideoFormat(self, url):
        video_exts = [".m3u8", ".mp4", ".flv", ".mkv", ".avi", ".ts", ".mpg"]
        return any(ext in str(url or "").lower() for ext in video_exts)

    def manualVideoCheck(self):
        return False

    def _log(self, msg):
        if self.config.get("debug"):
            print("[%s] %s" % (self.getName(), msg))

    def _endpoint(self, name, **kwargs):
        path = self.config["endpoints"][name].format(**kwargs)
        return self.siteUrl.rstrip("/") + path

    @staticmethod
    def _is_waf_page(html_text):
        text = html_text or ""
        return "robot_verify" in text or "slg-box" in text or "正在进行安全检测" in text

    def _raw_get(self, url, referer=None):
        headers = dict(self.headers)
        if referer:
            headers["Referer"] = referer
        try:
            resp = self.session.get(url, headers=headers, timeout=self.config["timeout"])
            resp.raise_for_status()
            resp.encoding = resp.apparent_encoding or "utf-8"
            return resp.text
        except requests.Timeout:
            self._log("请求超时: " + url)
        except requests.HTTPError as exc:
            self._log("HTTP错误 %s" % (exc.response.status_code if exc.response else "?"))
        except requests.RequestException as exc:
            self._log("网络错误 %s" % type(exc).__name__)
        return ""

    def _robot_verify(self, source_search):
        """雷池 WAF: POST robot_verify 拿 c6s_RobotVerify cookie。"""
        headers = dict(self.headers)
        headers.update({"Referer": self.siteUrl + "/" + source_search,
                        "X-Requested-With": "XMLHttpRequest"})
        try:
            resp = self.session.post(self._endpoint("robot_verify"),
                                     data={"source": source_search}, headers=headers,
                                     timeout=self.config["timeout"])
            resp.raise_for_status()
            ok = resp.text.strip() == "ok"
            self._verified = ok
            return ok
        except requests.Timeout:
            self._log("robot_verify 超时")
        except requests.HTTPError as exc:
            self._log("robot_verify HTTP错误 %s" % (exc.response.status_code if exc.response else "?"))
        except requests.RequestException as exc:
            self._log("robot_verify 失败 %s" % type(exc).__name__)
        return False

    def _fetch(self, url, referer=None):
        html_text = self._raw_get(url, referer=referer)
        if self._is_waf_page(html_text):
            channel = self.config.get("channel", "")
            source = ("?channel=" + channel) if channel else urlparse(url).query
            if source and not source.startswith("?"):
                source = "?" + source
            if self._robot_verify(source):
                html_text = self._raw_get(url, referer=referer)
        return html_text

    def homeContent(self, filter=False):
        # filter 参数: 本站无筛选体系, 明确返回空 filters 以保持契约
        result = {"class": list(self.config["classes"])}
        if filter:
            result["filters"] = {}
        return result

    def homeVideoContent(self):
        html_text = self._fetch(self._endpoint("home", pg=1))
        return {"list": self._parse_list(html_text)[:30]}

    def _pagecount(self, html_text, pattern, pg):
        pages = [int(x) for x in re.findall(pattern, html_text or "")]
        return max(pages + [int(pg or 1)])

    def categoryContent(self, tid, pg, filter, extend):
        page = int(pg or 1)
        # filter/extend: 本站分类页无筛选参数, 忽略但保留签名兼容
        if filter and extend:
            self._log("忽略不支持的筛选: %s" % extend)
        url = self._endpoint("category", tid=tid, pg=page)
        html_text = self._fetch(url)
        vods = self._parse_list(html_text)
        pattern = r"vod-type-id-" + re.escape(str(tid)) + r"-pg-(\d+)\.htm"
        pagecount = self._pagecount(html_text, pattern, page) if vods else page
        return {"list": vods, "page": page, "pagecount": pagecount,
                "limit": len(vods), "total": pagecount * len(vods) if vods else 0}

    def _parse_list(self, html_text):
        vods, seen = [], set()
        for block in re.findall(r"<div class=\"video\">([\s\S]*?)</article>", html_text or ""):
            try:
                href = re.search(r"href=\"([^\"]*vod-detail-id-(\d+)\.htm)\"", block)
                if not href:
                    continue
                vod_id = DouZiMi.fix_pic(href.group(1), self.siteUrl)
                if vod_id in seen:
                    continue
                seen.add(vod_id)
                title_m = re.search(r"<h1[^>]*>([\s\S]*?)</h1>", block)
                pic_m = re.search(r"data-src=\"([^\"]+)\"", block)
                title = DouZiMi.clean_text(title_m.group(1)) if title_m else ""
                if title:
                    vods.append({
                        "vod_id": vod_id,
                        "vod_name": title,
                        "vod_pic": DouZiMi.fix_pic(pic_m.group(1), self.siteUrl) if pic_m else "",
                        "vod_remarks": "",
                    })
            except (AttributeError, IndexError, ValueError) as exc:
                self._log("列表单条解析失败 %s" % type(exc).__name__)
        return vods

    def detailContent(self, ids):
        results = []
        for vod_id in (ids or []):
            if not vod_id:
                continue
            url = vod_id if str(vod_id).startswith("http") else self._endpoint("detail", id=vod_id)
            html_text = self._fetch(url)
            if html_text and not self._is_waf_page(html_text):
                results.append(self._parse_detail(url, html_text))
        return {"list": results}

    def _parse_detail(self, url, html_text):
        title = ""
        title_m = re.search(r"<title>(.*?)\s*_\s*泄欲中心</title>", html_text, re.S)
        if title_m:
            title = DouZiMi.clean_text(title_m.group(1))
        if not title:
            h1s = [DouZiMi.clean_text(x) for x in re.findall(r"<h1[^>]*>([\s\S]*?)</h1>", html_text)]
            h1s = [x for x in h1s if x and x != self.getName()]
            title = h1s[0] if h1s else ""
        pic_m = re.search(r"video-image[^\"]*\"[^>]*data-src=\"([^\"]+)\"", html_text)
        date_m = re.search(r"author-date\">[\s\S]*?</span>\s*([^<]+)", html_text)
        media = self._extract_media(html_text)
        play_from = "默认" if media else ""
        play_url = ("正片$" + media) if media else ""
        return {
            "vod_id": url,
            "vod_name": title,
            "vod_pic": DouZiMi.fix_pic(pic_m.group(1), self.siteUrl) if pic_m else "",
            "vod_remarks": DouZiMi.clean_text(date_m.group(1)) if date_m else "",
            "vod_play_from": play_from,
            "vod_play_url": play_url,
        }

    @staticmethod
    def _extract_media(html_text):
        # xgplayer 配置: "url": "https://.../index.m3u8"
        match = re.search(r"\"url\"\s*:\s*\"(https?:\\?/\\?/[^\"']+?\.(?:m3u8|mp4)[^\"']*)\"",
                          html_text or "", re.I)
        if match:
            return match.group(1).replace("\\/", "/")
        match = re.search(r"(https?:\\?/\\?/[^\"'\s]+?\.(?:m3u8|mp4)(?:\?[^\"'\s]*)?)",
                          html_text or "", re.I)
        return match.group(1).replace("\\/", "/") if match else ""

    def searchContent(self, key, quick, pg="1"):
        page = int(pg or 1)
        encoded = quote(str(key or ""))
        if page == 1:
            url = self._endpoint("search", key=encoded)
        else:
            url = self._endpoint("search_page", pg=page, key=encoded)
        html_text = self._fetch(url)
        vods = self._parse_list(html_text)
        if str(quick) == "1":
            vods = vods[:20]
        pattern = r"vod-search-pg-(\d+)-wd-"
        pagecount = self._pagecount(html_text, pattern, page) if vods else page
        return {"list": vods, "page": page, "pagecount": pagecount,
                "limit": len(vods), "total": pagecount * len(vods) if vods else 0}

    def _probe_media(self, url):
        try:
            resp = self.session.get(url, headers={"User-Agent": self.headers["User-Agent"]},
                                    timeout=8, stream=True)
            try:
                if resp.status_code != 200:
                    return False
                if ".m3u8" in url.lower():
                    head = next(resp.iter_content(chunk_size=2048), b"")
                    return b"#EXTM3U" in head
                content_type = resp.headers.get("Content-Type", "")
                return "video" in content_type or "octet-stream" in content_type
            finally:
                resp.close()
        except requests.Timeout:
            self._log("媒体探测超时")
        except requests.RequestException as exc:
            self._log("媒体探测失败 %s" % type(exc).__name__)
        return False

    def playerContent(self, flag, id, vipFlags):
        play_id = str(id or "")
        if vipFlags:
            self._log("vipFlags=%s flag=%s" % (vipFlags, flag))
        url = play_id
        if not self.isVideoFormat(play_id):
            html_text = self._fetch(play_id)
            url = self._extract_media(html_text)
        if url and self.isVideoFormat(url):
            header = {"User-Agent": self.headers["User-Agent"]}
            if self._probe_media(url):
                return {"parse": 0, "url": url, "header": header}
            self._log("线路 %s 直链未通过门禁, 回退嗅探" % (flag or "默认"))
            return {"parse": 1, "url": url, "header": dict(self.headers)}
        return {"parse": 1, "url": play_id, "header": dict(self.headers)}

    def localProxy(self, param):
        params = param if isinstance(param, dict) else {}
        url = unquote(str(params.get("url", "") or ""))
        kind = str(params.get("kind", "") or "")
        if not url.startswith("http"):
            return [400, "text/plain", b"Bad Request"]
        try:
            resp = self.session.get(url, headers=dict(self.headers),
                                    timeout=self.config["timeout"])
            resp.raise_for_status()
            if kind == "hls" or ".m3u8" in url.lower():
                cleaned = JieZiMi.clean_m3u8(resp.text, url, config=self.config)
                return [200, "application/vnd.apple.mpegurl", cleaned.encode("utf-8")]
            return [200, resp.headers.get("Content-Type", "application/octet-stream"), resp.content]
        except requests.Timeout:
            return [504, "text/plain", b"Gateway Timeout"]
        except requests.HTTPError as exc:
            return [exc.response.status_code if exc.response else 502,
                    "text/plain", b"Upstream Error"]
        except requests.RequestException as exc:
            self._log("localProxy失败 %s" % type(exc).__name__)
            return [502, "text/plain", b"Bad Gateway"]


if __name__ == "__main__":
    spider = Spider()
    spider.siteUrl = "https://xn--r20a.xyzxsp.asia"
    print("=== homeContent ===")
    print(json.dumps(spider.homeContent(), ensure_ascii=False, indent=2))
    print("=== categoryContent ===")
    result = spider.categoryContent("921", "1", False, {})
    print(json.dumps({k: (v[:2] if k == "list" else v) for k, v in result.items()},
                     ensure_ascii=False, indent=2))
