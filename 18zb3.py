# coding=utf-8
import os
import sys
import base64
import zlib
import re

# ===== 自动找 base 本地包，放哪都能用 =====
_here = os.path.dirname(os.path.abspath(__file__))
for _p in (
    _here,
    os.path.abspath(os.path.join(_here, '..')),
    os.path.abspath(os.path.join(_here, '..', '..')),
    os.path.abspath(os.path.join(_here, '..', '..', '..')),
):
    if _p not in sys.path:
        sys.path.append(_p)

from base.spider import Spider


def _decode(data):
    """解码隐藏数据：zlib + base64"""
    return zlib.decompress(base64.b64decode(data)).decode('utf-8')


def parse_raw(text):
    groups = []
    by_name = {}
    def get_group(gname):
        if gname not in by_name:
            g = {'name': gname, 'channels': []}
            by_name[gname] = g
            groups.append(g)
        return by_name[gname]
    current = None
    pending = None
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith('#EXTINF'):
            m = re.search(r'group-title="([^"]*)"', line)
            gname = m.group(1).strip() if m and m.group(1).strip() and m.group(1).strip() != '-' else '直播'
            name = line.rsplit(',', 1)[-1].strip() or '频道'
            pending = (gname, name)
            continue
        if line.startswith('#'):
            continue
        if '#genre#' in line:
            gname = line.split(',')[0].strip() or '直播'
            current = get_group(gname)
            continue
        if '://' in line:
            if pending:
                gname, name = pending
                get_group(gname)['channels'].append({'name': name, 'url': line})
                pending = None
            elif ',' in line and not line.startswith('http'):
                name, url = line.split(',', 1)
                (current or get_group('直播'))['channels'].append({'name': name.strip(), 'url': url.strip()})
            continue
        if ',' in line:
            name, url = line.split(',', 1)
            if url.strip():
                (current or get_group('直播'))['channels'].append({'name': name.strip(), 'url': url.strip()})
    return [g for g in groups if g['channels']]


class Spider(Spider):
    def getName(self):
        return "我的直播源"

    def init(self, extend=""):
        pass

    def isVideoFormat(self, url):
        return True

    def manualVideoCheck(self):
        return False

    def homeContent(self, filter):
        return {'class': CLASSES}

    def categoryContent(self, tid, pg, filter, extend):
        tid = int(tid)
        group = CHANNELS[tid]['channels']
        videos = []
        for idx, ch in enumerate(group):
            videos.append({
                'vod_id': f"{tid}_{idx}",
                'vod_name': ch['name'],
                'vod_pic': '',
                'vod_remarks': CHANNELS[tid]['name'],
                'vod_play_url': ch['name'] + '$' + ch['url']
            })
        return {
            'list': videos,
            'page': pg,
            'pagecount': 1,
            'limit': len(videos),
            'total': len(videos)
        }

    def detailContent(self, ids):
        vid = ids[0]
        tid, idx = vid.split('_')
        tid = int(tid)
        idx = int(idx)
        ch = CHANNELS[tid]['channels'][idx]
        vod = {
            'vod_id': vid,
            'vod_name': ch['name'],
            'vod_pic': '',
            'vod_remarks': CHANNELS[tid]['name'],
            'vod_content': ch['name'],
            'vod_play_from': '直播',
            'vod_play_url': ch['name'] + '$' + ch['url']
        }
        return {'list': [vod]}

    def playerContent(self, flag, id, vipFlags):
        return {
            'parse': 0,
            'playUrl': '',
            'url': id,
            'header': {'User-Agent': 'Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/120.0 Mobile Safari/537.36'}
        }


# ========= 隐藏数据，请勿手动修改 =========
_ENCODED = """
eNqdmF1v2zYYhe/zK4judoxjO0ndALuI46TpaqdG6mXeJW0xFmuaFPihykF/fElJ3rCb4bwzYAgGznmO+fXqlc7OfrlfrxbjP9rr
p6eHGz5kO2djxYMKWv72jr/79dYrYc7KEKqbwWA4uTq/Hp+Pri7Ph+MPN5OLi4tBpcVxIIqoAxdZO1CmkM35YRwn/8Wdio30bPUC
ojdZzkMN081u6iwpwOw2yQEHOKmPbC53QlNCsovr7EKDtE06lN+KcfL3b3aDo7MaZkfJHqNPvx0cECUvOwua4sTbm3R5ldl9dLaC
56k3pg3FZWuEE6ORIeA5nRyk3wlTHPHdtM1y/EzcSRMsW7P2ikZkLW/aCxgzs24rCWeiaPX4MGbR7wn0pAbB986um4Y9zkC0dLZp
Gl4WOD+oLbvC8UnOr2j0axr9mkZ/T6O/p9EnNPqERoe3TI+HN2TiE3cNYc80Qfgjgd7qYXjT5KEKwtycLGDEw+0yF+cRiH8VVS7J
Ixp9TKOPafRLGv2SRr81QtMChIF7hz5jOv2TFrHZfKcl3NlDpbQIyhpa0vYfIy1xLv0Gb0z7NN2ZaElL4WxxpAVVrYeWs5LSeFpM
yBY0RQblS5TfilGyk2Zbsrmt4V7vtbVwnS1gysfcn6cvmLDr5TCd0HftBKHr6ptgvIT3LTB+jzglwP//lACP4bMyqXFcr0H+PsnT
fQKEz9PpNwJE61YMkhcz9oNNo4/KQrf/Q8E3nRqfmjbj9+gM9hiYIr61YmLCZ+U9yN8nKZG+sLqwtWBDhH/oxHz4fxJGlIQRJeFZ
Cq2CCFKwxQxJcX8bKDGrlwkCD/WERJVvIjpwgUMrJizxp/kDXhwOSr+iYKkKadiLMOzRap2eRtGM1shrYXjZGcHEpyhcwMdishyf
qC8lvy3xQm0bgda4pfBeSUIJrVoDhW4NFW8Nx6v0UppQ2ugl+5hOJxpzMvFdMpGT+nGRw/rRkfO6EnKk5nWFBO32lsrsLb6FqyxH
0cm2sYRGpuoM+AlZOlWnipnbVfiYVJ0HD3mWBZurCu2FnSy4TnKcrtWuDPgAXO/AO7Ln6P1eHAV7slu05Xa9h5vkAXO+3q1Aut8G
lCmbYNnX9GCBviP02eGzAY0ohY4G36a+1aPwWKVe+IuR+AL7bOHWoPV2VTopvT2gb4HDSQ/yX6SJ6O6vsxblqloVLB8veGrqbMkn
AIxYr+cguWnQtxjrv9hCNCj2eIDvyhmsCGBFAC81vITNsdL/XsP0+QnGc1dd
"""

RAW = _decode(_ENCODED)
CHANNELS = parse_raw(RAW)
CLASSES = [{'type_name': g['name'], 'type_id': str(i)} for i, g in enumerate(CHANNELS)]