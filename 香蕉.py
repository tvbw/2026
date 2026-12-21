#coding=utf-8
#!/usr/bin/python
# TVBox py 爬虫源 - 6182104.xyz
# 修复: detailContent不再fetch详情页(消除黑屏根因)、API域名更新、?300精确去除、httpurls数组兜底、搜索支持翻页

import sys
sys.path.append('..')

from base.spider import Spider
import re
import json
from urllib.parse import quote, unquote, parse_qs, urlparse

class Spider(Spider):

    def getName(self):
        return "6182104"

    def init(self, extend=""):
        self.host = "https://6182104.xyz"
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Referer': self.host + '/'
        }
        # API域名: h5.xxoo475.org 已迁移到 h5.xxoo459.org
        # 旧域名对无效m值返回307重定向, 对有效m值仍可直连; 新域名全路径可用
        self.api_host = "https://h5.xxoo459.org"
        self.api_host_fallback = "https://h5.xxoo475.org"
        # 分类列表: 名称 -> ID
        self.cateManual = {
            "全部视频": "1",
            "香蕉精品": "13",
            "制服诱惑": "22",
            "国产视频": "6",
            "清纯少女": "8",
            "辣妹大奶": "9",
            "女同专属": "10",
            "素人出演": "11",
            "角色扮演": "12",
            "人妻熟女": "20",
            "日韩剧情": "23",
            "经典伦理": "21",
            "成人动漫": "7",
            "精品二区": "14",
            "精品三区": "40"
        }

    # ===== XOR 128 解密 =====
    def decrypt(self, text):
        """对 km-script 加密文本进行 XOR 128 解密

        网站用 chr(128 ^ ord(ch)) 加密标题, 解密用同一操作。
        对任意 Unicode 字符都可逆, 不限于 ASCII。
        """
        if not text:
            return ""
        return ''.join([chr(128 ^ ord(ch)) for ch in text])

    # ===== 获取分类页 URL =====
    def get_cate_url(self, tid, pg=1, wd=None):
        if wd:
            return f"{self.host}/index.php/vod/type/id/{tid}/wd/{quote(wd)}/page/{pg}.html"
        else:
            return f"{self.host}/index.php/vod/type/id/{tid}/page/{pg}.html"

    # ===== 从 URL 路径提取并解密标题 =====
    def extract_title_from_path(self, parsed):
        """从 URL 路径提取标题, 与网站 JS 一致:
        location.pathname.slice(11,-5) → decodeURIComponent → XOR128

        路径格式: /html/dcdc/{加密标题}.html
        slice(11,-5) 去掉 "/html/dcdc/" (11字符) 和 ".html" (5字符)
        """
        path = unquote(parsed.path)
        m = re.search(r'/html/dcdc/(.+?)\.html', path)
        if m:
            try:
                return self.decrypt(m.group(1))
            except Exception:
                return m.group(1)
        return ""

    # ===== 解析视频列表页 (兼容两种页面结构) =====
    def parse_list(self, html):
        """解析视频列表页, 返回 (视频列表, 总页数)

        网站有两种页面结构:
        结构A (id=13等): <a class="vodbox" href="..."><div class="picbox">...<img data-original="..."/></div><p class="km-script">title</p></a>
        结构B (id=40等): <a href="..."><span class="img"><img data-original="..."/></span><span class="title km-script">title</span></a>

        href 中携带播放参数:
        v= 类型(13/14/40): v=m3u8直链 & b=封面图
        m= 类型(1/6/7/8/9/10/11/12/20/21/22/23): m=视频ID & b=封面图 (需API获取m3u8)
        """
        videos = []

        total_pages = 1
        m = re.search(r"totalPages='(\d+)'", html)
        if m:
            total_pages = int(m.group(1))

        pattern = r'<a[^>]*href="([^"]*\/html\/dcdc\/[^"]+)"[^>]*>(.*?)</a>'
        matches = re.findall(pattern, html, re.DOTALL)

        for href, inner in matches:
            try:
                href = href.replace('&amp;', '&')
                parsed = urlparse(href)
                params = parse_qs(parsed.query)
                b_url = params.get('b', [''])[0]

                pic = b_url
                if not pic:
                    img_match = re.search(r'data-original="([^"]+)"', inner)
                    if img_match:
                        pic = img_match.group(1)

                # 优先从 km-script 元素提取标题
                title = ""
                km_match = re.search(r'<(?:p|span)[^>]*class="[^"]*km-script[^"]*"[^>]*>(.*?)</(?:p|span)>', inner, re.DOTALL)
                if km_match:
                    title = self.decrypt(km_match.group(1).strip())
                # 兜底: 从 URL 路径提取 (与网站详情页 JS 一致)
                if not title:
                    title = self.extract_title_from_path(parsed)
                if not title:
                    title = "未知"

                vod_id = href if href.startswith('http') else self.host + href
                videos.append({
                    "vod_id": vod_id,
                    "vod_name": title,
                    "vod_pic": pic,
                    "vod_remarks": ""
                })
            except Exception:
                continue

        return videos, total_pages

    # ===== 首页内容 =====
    def homeContent(self, filter):
        result = {}
        classes = []
        for k in self.cateManual:
            classes.append({"type_name": k, "type_id": self.cateManual[k]})
        result['class'] = classes
        filters = {}
        for tid in self.cateManual.values():
            filters[tid] = []
        result['filters'] = filters
        try:
            url = self.get_cate_url("13", 1)
            rsp = self.fetch(url, headers=self.headers)
            html = rsp.text
            videos, _ = self.parse_list(html)
            result['list'] = videos
        except Exception:
            result['list'] = []
        return result

    def homeVideoContent(self):
        try:
            url = self.get_cate_url("13", 1)
            rsp = self.fetch(url, headers=self.headers)
            html = rsp.text
            videos, _ = self.parse_list(html)
            return {'list': videos}
        except:
            return {'list': []}

    # ===== 分类内容 =====
    def categoryContent(self, tid, pg, filter, extend):
        result = {}
        page = int(pg) if pg else 1
        wd = None
        if extend and isinstance(extend, dict):
            wd = extend.get('wd', '')
        try:
            url = self.get_cate_url(tid, page, wd)
            rsp = self.fetch(url, headers=self.headers)
            html = rsp.text
            videos, total_pages = self.parse_list(html)
            result['list'] = videos
            result['page'] = page
            result['pagecount'] = total_pages
            result['limit'] = len(videos)
            result['total'] = total_pages * len(videos)
        except Exception:
            result['list'] = []
            result['page'] = page
            result['pagecount'] = 1
            result['limit'] = 0
            result['total'] = 0
        return result

    # ===== 通过 m 参数 API 获取真实 m3u8 =====
    def get_m3u8_by_mk(self, mk):
        """通过 API 获取真实 m3u8 地址

        网站播放器逻辑 (详情页 JS):
        1. 创建隐藏 iframe 访问 API URL → 触发服务端验证 (Python 不需要)
        2. setTimeout 1200ms 后 fetch 同一 API → 获取 JSON 响应 (Python 不需要延迟)
        3. retcode==3 → httpurl_preview, 否则 → httpurl
        4. 去掉 URL 末尾 ?300 后缀
        5. initPlayer(streamUrl) 直接播放

        API 响应示例:
        {"retcode":0,"errmsg":"游客权限范围内免费播放","data":{
            "xxx_api_auth":"...","httpurl":"https://8u3m21v8a.mymb041.com/.https://lytvs.top/index.m3u8",
            "httpurls":[{"hdtype":"默认","httpurl":"https://8u3m21v8a.mymb041.com/.https://lytvs.top/index.m3u8"}]}}

        m3u8 播放链路:
        master playlist → 子播放列表(相对路径) → AES-128加密 + TS段(完整URL, 在 st21v8.mymb041.com)
        """
        for api_host in [self.api_host, self.api_host_fallback]:
            try:
                api_url = f"{api_host}/api/v2/vod/reqplay/{mk}"
                rsp = self.fetch(api_url, headers=self.headers)
                data = json.loads(rsp.text)
                if data.get('retcode') == 3:
                    vod_url = data.get('data', {}).get('httpurl_preview', '')
                else:
                    vod_url = data.get('data', {}).get('httpurl', '')
                # httpurl 为空时从 httpurls 数组兜底
                if not vod_url:
                    httpurls = data.get('data', {}).get('httpurls', [])
                    if httpurls and isinstance(httpurls, list):
                        vod_url = httpurls[0].get('httpurl', '')
                # 精确去除末尾 ?300 (不替换 URL 中间的 ?300)
                if vod_url and vod_url.endswith('?300'):
                    vod_url = vod_url[:-4]
                if vod_url:
                    return vod_url
            except Exception:
                continue
        return ""

    # ===== 详情内容 =====
    def detailContent(self, array):
        """构造视频详情和播放列表

        关键修复: 不再 fetch 详情页提取标题。
        原代码 self.fetch(vod_id) 访问含 Unicode 路径的详情页,
        一旦超时/编码异常就整个 try 块崩掉返回空列表 → 黑屏。
        现改为直接从 URL 路径 XOR 解密标题 (与网站 JS 一致)。
        """
        vod_id = array[0]
        result = {}
        try:
            vod_id = vod_id.replace('&amp;', '&')
            parsed = urlparse(vod_id)
            params = parse_qs(parsed.query)
            v_url = params.get('v', [''])[0]
            m_url = params.get('m', [''])[0]
            b_url = params.get('b', [''])[0]

            # 获取真实 m3u8 地址
            # v= 类型(13/14/40): 直接用 v 参数的 m3u8 直链
            # m= 类型(其余12个分类): 调用 API 获取
            if v_url:
                m3u8_url = v_url
            elif m_url:
                m3u8_url = self.get_m3u8_by_mk(m_url)
            else:
                m3u8_url = ""

            # 从 URL 路径提取标题 (与网站详情页 JS 一致, 无需网络请求)
            title = self.extract_title_from_path(parsed)
            if not title:
                title = "未知"

            play_from = "6182104"
            play_url = title + "$" + m3u8_url

            vod = {
                "vod_id": vod_id,
                "vod_name": title,
                "vod_pic": b_url,
                "type_name": "",
                "vod_year": "",
                "vod_area": "",
                "vod_remarks": "",
                "vod_actor": "",
                "vod_director": "",
                "vod_content": "",
                "vod_play_from": play_from,
                "vod_play_url": play_url
            }
            result['list'] = [vod]
        except Exception:
            result['list'] = []
        return result

    # ===== 搜索内容 =====
    def searchContent(self, key, quick, pg="1"):
        """搜索视频

        修复要点:
        1. 增加 pg 参数支持翻页 (TVBox 搜索翻页会传入 pg)
        2. 搜索 URL 使用站点真实的搜索入口 /index.php/vod/search/wd/{key}/page/{pg}.html
        3. quick 模式只返回首页结果, 减少请求
        4. 失败时降级用 type/id/2/wd 路径再试一次
        """
        result = {}
        page = int(pg) if pg else 1
        try:
            # 主路径: 站点标准搜索入口
            url = f"{self.host}/index.php/vod/search/wd/{quote(key)}/page/{page}.html"
            rsp = self.fetch(url, headers=self.headers)
            html = rsp.text
            videos, total_pages = self.parse_list(html)

            # 主路径无结果时, 降级到 type/id/2/wd 路径
            if not videos:
                url2 = self.get_cate_url("2", page, key)
                rsp2 = self.fetch(url2, headers=self.headers)
                videos, total_pages = self.parse_list(rsp2.text)

            # quick 模式只保留首页若干条
            if quick:
                videos = videos[:20]

            result['list'] = videos
            result['page'] = page
            result['pagecount'] = total_pages if videos else 1
            result['limit'] = len(videos)
            result['total'] = len(videos)
        except Exception:
            result['list'] = []
            result['page'] = page
            result['pagecount'] = 1
            result['limit'] = 0
            result['total'] = 0
        return result

    # ===== 播放内容 =====
    def playerContent(self, flag, id, vipFlags):
        # id 即为 m3u8 地址
        # m3u8/TS段/AES key 均无需 Referer 即可访问
        result = {
            "parse": 0,
            "playUrl": "",
            "url": id,
            "header": {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Referer": self.host + "/"
            }
        }
        return result

    def isVideoFormat(self, url):
        if re.search(r'\.(m3u8|mp4|flv|avi|mkv|rmvb|wmv)(\?|#|$)', url, re.IGNORECASE):
            return True
        return False

    def manualVideoCheck(self):
        return False

    def verifyLiveUrl(self, url):
        return url
