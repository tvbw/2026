# -*- coding: utf-8 -*-
"""
91ds1 列表 → 详情 → 海报 + 链接  完整测试学习版
运行前安装依赖：
    pip install requests beautifulsoup4 lxml
如需 Playwright 兜底：
    pip install playwright && playwright install chromium
"""

import json
import random
import re
import time
from dataclasses import dataclass, field
from typing import List, Optional
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

# ============================================================
# 0. 配置区（只改这里即可适配不同站点）
# ============================================================
BASE_URL = "https://df2q5wu0gtfve.cloudfront.net/"
LIST_URL = f"{BASE_URL}/list"                    # 目录页地址

# --- 模式选择 ---
# "auto"     : 先尝试 JSON API，失败再走 HTML 解析
# "json_api" : 仅走苹果CMS / 自研 JSON 接口
# "html"     : 仅走 HTML 解析
MODE = "auto"

# --- 如果站点提供苹果CMS Provide 接口，填在这里 ---
JSON_API_URL = f"{BASE_URL}/api.php/provide/vod/"   # 没有就留空
JSON_API_PARAMS = {"ac": "detail", "pg": "1"}        # ac=detail 才带 vod_play_url / vod_pic
# 如果接口需要分类 ID 或 ids，按实际补：{"ac": "detail", "t": "1", "pg": "1"}

# --- HTML 选择器（换成你实际站点的结构）---
SELECTORS = {
    "list_item": "div.item, li.list-item, article, div.video-item",
    "detail_link": "a[href]",
    "poster": "img.poster, img.cover, img[data-src], meta[property='og:image']",
    "play_link": "a.play, a[href*='play'], video source, source[src]",
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/125.0.0.0 Safari/537.36"
    ),
    "Referer": BASE_URL,
    "Accept-Language": "zh-CN,zh;q=0.9",
}

session = requests.Session()
session.headers.update(HEADERS)


# ============================================================
# 1. 数据结构
# ============================================================
@dataclass
class VideoItem:
    detail_url: str = ""
    title: str = ""
    poster: str = ""
    play_links: List[str] = field(default_factory=list)
    source: str = ""          # "json_api" / "html" / "playwright"
    error: str = ""

    def to_dict(self):
        return {
            "detail_url": self.detail_url,
            "title": self.title,
            "poster": self.poster,
            "play_links": self.play_links,
            "source": self.source,
            "error": self.error,
        }


# ============================================================
# 2. 通用工具
# ============================================================
def make_absolute(raw: str, base: str = BASE_URL) -> str:
    """把相对路径、协议相对路径、懒加载占位统一转成绝对 URL。"""
    if not raw:
        return ""
    raw = raw.strip()
    if raw.startswith("//"):
        return "https:" + raw
    if raw.startswith("http://") or raw.startswith("https://"):
        return raw
    if raw.startswith("javascript:") or raw.startswith("data:"):
        return ""
    return urljoin(base, raw)


def safe_sleep(a=0.6, b=1.4):
    time.sleep(random.uniform(a, b))


# ============================================================
# 3. JSON API 路径（苹果CMS Provide 接口）
# ============================================================
def try_json_api() -> List[VideoItem]:
    """
    苹果CMS Provide 接口的关键：
    - ac=list 只有摘要，不含 vod_play_url / vod_pic
    - ac=detail 才返回全字段：vod_pic、vod_play_url 等
    参考：MacCMS API 文档[reference:0]
    """
    if not JSON_API_URL:
        return []

    items: List[VideoItem] = []
    try:
        resp = session.get(JSON_API_URL, params=JSON_API_PARAMS, timeout=15)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        print(f"[JSON API] 请求失败，回退 HTML：{e}")
        return []

    # 兼容 {list: [...]} 和直接数组
    raw_list = data.get("list") if isinstance(data, dict) else data
    if not raw_list:
        print("[JSON API] 未返回 list 字段，回退 HTML")
        return []

    for row in raw_list:
        if not isinstance(row, dict):
            continue

        title = str(row.get("vod_name") or "").strip()
        pic = str(row.get("vod_pic") or "").strip()
        play_raw = row.get("vod_play_url") or ""

        # vod_play_url 常见格式： "第1集$http://a.m3u8#第2集$http://b.m3u8"
        links = []
        if isinstance(play_raw, str) and play_raw:
            for seg in re.split(r"[#$]", play_raw):
                seg = seg.strip()
                if not seg:
                    continue
                url_part = seg.split("$")[-1] if "$" in seg else seg
                url_part = make_absolute(url_part)
                if url_part:
                    links.append(url_part)
        elif isinstance(play_raw, list):
            for entry in play_raw:
                if isinstance(entry, str):
                    links.append(make_absolute(entry))

        # 去重
        links = list(dict.fromkeys(links))

        items.append(VideoItem(
            detail_url=str(row.get("vod_id") or ""),
            title=title,
            poster=make_absolute(pic),
            play_links=links,
            source="json_api",
        ))

    print(f"[JSON API] 解析到 {len(items)} 条")
    return items


# ============================================================
# 4. HTML 路径：列表页 → 详情链接
# ============================================================
def fetch_list_links(list_url: str) -> List[str]:
    try:
        resp = session.get(list_url, timeout=15)
        resp.raise_for_status()
    except Exception as e:
        print(f"[列表层] 请求失败：{e}")
        return []

    soup = BeautifulSoup(resp.text, "lxml")

    links = []
    for item in soup.select(SELECTORS["list_item"]):
        a = item.select_one(SELECTORS["detail_link"])
        if not a:
            continue
        href = a.get("href", "").strip()
        if not href:
            continue
        # 过滤掉锚点、javascript、当前页自身
        if href.startswith("#") or href.startswith("javascript:"):
            continue
        full = make_absolute(href, base=resp.url)
        if full and full != list_url:
            links.append(full)

    links = list(dict.fromkeys(links))
    print(f"[列表层] 提取到详情链接 {len(links)} 条")
    return links


# ============================================================
# 5. HTML 路径：详情页 → 海报 + 链接
# ============================================================
def parse_detail_html(detail_url: str, html: Optional[str] = None) -> VideoItem:
    item = VideoItem(detail_url=detail_url, source="html")

    if html is None:
        try:
            resp = session.get(detail_url, timeout=15)
            resp.raise_for_status()
            html = resp.text
        except Exception as e:
            item.error = str(e)
            return item

    soup = BeautifulSoup(html, "lxml")

    # ---- 标题（尽量取，取不到不影响主流程）----
    h1 = soup.select_one("h1, .title, .video-title")
    if h1:
        item.title = h1.get_text(strip=True)

    # ---- 海报 ----
    poster_el = soup.select_one(SELECTORS["poster"])
    if poster_el:
        if poster_el.name == "meta":
            raw = poster_el.get("content", "")
        else:
            raw = (
                poster_el.get("data-src")
                or poster_el.get("data-original")
                or poster_el.get("src")
                or ""
            )
        item.poster = make_absolute(raw, base=detail_url)

    # ---- 播放/相关链接 ----
    links = []
    for a in soup.select(SELECTORS["play_link"]):
        href = a.get("href") or a.get("src") or ""
        href = make_absolute(href, base=detail_url)
        if href:
            links.append(href)

    item.play_links = list(dict.fromkeys(links))
    return item


# ============================================================
# 6. Playwright 兜底（仅当 HTML 里搜不到海报/链接时启用）
# ============================================================
def parse_detail_playwright(detail_url: str) -> VideoItem:
    """
    如果 requests 拿到的 HTML 里根本没有目标字段，
    说明数据是 JS 渲染的。Playwright 等 networkidle 后再取 DOM。
    参考两阶段列表→详情抓取模式
    """
    item = VideoItem(detail_url=detail_url, source="playwright")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        item.error = "未安装 playwright，跳过兜底"
        return item

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        try:
            page.goto(detail_url, wait_until="networkidle", timeout=20000)
            # 给动态内容一点额外渲染时间
            page.wait_for_timeout(1500)
            html = page.content()
        except Exception as e:
            item.error = str(e)
            html = ""
        finally:
            browser.close()

    if not html:
        return item

    parsed = parse_detail_html(detail_url, html=html)
    parsed.source = "playwright"
    return parsed


# ============================================================
# 7. 主流程
# ============================================================
def run():
    print("=" * 60)
    print(f"目标：{BASE_URL}")
    print(f"模式：{MODE}")
    print("=" * 60)

    results: List[VideoItem] = []

    # ---------- 路线 A：JSON API ----------
    if MODE in ("auto", "json_api"):
        results = try_json_api()
        if results:
            print("[流程] JSON API 成功，直接输出")
            print_results(results)
            return

    # ---------- 路线 B：HTML ----------
    if MODE in ("auto", "html"):
        links = fetch_list_links(LIST_URL)
        if not links:
            print("\n[诊断] 列表层没有拿到任何详情链接。")
            print("  ① 检查 SELECTORS['list_item'] 是否匹配实际 DOM")
            print("  ② 检查 SELECTORS['detail_link'] 是否在 item 内部")
            print("  ③ 如果页面是 JS 渲染，改用 Playwright 抓列表")
            return

        for i, link in enumerate(links, 1):
            print(f"\n[{i}/{len(links)}] {link}")
            item = parse_detail_html(link)

            # 如果 HTML 里海报和链接都空，尝试 Playwright 兜底
            if not item.poster and not item.play_links:
                print("    HTML 解析为空，尝试 Playwright 兜底...")
                item = parse_detail_playwright(link)

            results.append(item)
            print(f"    标题：{item.title or '—'}")
            print(f"    海报：{item.poster or '（未解析到）'}")
            print(f"    链接数：{len(item.play_links)}")
            if item.error:
                print(f"    错误：{item.error}")
            safe_sleep()

    print_results(results)


def print_results(results: List[VideoItem]):
    print("\n" + "=" * 60)
    print(f"最终输出 {len(results)} 条")
    print("=" * 60)
    for item in results:
        print(json.dumps(item.to_dict(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    run()
