#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
全站聚合 v1 —— 影探4K / 搜剧AI / 星光影库 / 免扫云盘 / 红果短剧 五源合并为一条线路

功能
1) 影片按季显示：每条线路名 = “源-提供方-第N季《片名》”，多季自动合并，另加“全季连播 N集”。
2) 分类统一去重，新增“今日热榜”，分类页 pagecount 固定 999 无限下拉。
3) 播放前实时探测画质（HLS/TS/MP4/MKV：分辨率/HDR/杜比声道），有 4K 时只显示 4K 线路，
   普通线路隐藏；4K 线路播不出来时自动用隐藏线路顶上。

部署
  把本文件放到 /sdcard/py/全站聚合.py，TVBox 配置：
  {"key":"全站聚合","name":"全站聚合","type":3,"api":"py/全站聚合.py","searchable":1,
   "quickSearch":1,"filterable":1,"ext":{}}

ext 可选项（都可省略）
  hide_sd      1/0   探测到 4K 后隐藏普通线路（默认 1）
  probe        1/0   实时画质探测（默认 1）
  probe_max    8     最多同时探测多少条候选线路
  probe_budget 9     探测总预算（秒）
  season_merge 1/0   跨源/跨季合并（默认 1）
  sources      "yt,sj,xg,wp,hg"  启用的源
  pan_sites    "多多,木偶,欧歌"   网盘源参与列表/搜索的站

自愈（v1.1 新增，均可关）
  heal            1/0     总开关（健康度熔断 + 传输重试 + 地址保活）
  heal_transport  1/0     是否给内嵌源自动套重试/换域名的请求层
  heal_retry      1       单次 HTTP 失败后的重试次数
  heal_backoff    0.35    重试退避基数（秒，指数增长）
  heal_dead_base  25      单源首次熔断冷却（秒），连败则指数升到 heal_dead_max
  heal_dead_max   600     冷却上限
  url_ttl         4       播放地址保活结果缓存（秒）
  remote_cfg      ""      远程 JSON 地址，热改域名/端点/重试参数（600 秒拉一次）
  endpoints       {}      端点覆盖，如 {"yt":{"HOST":"http://新域名","PARSE_API":"..."},
                          "sj":{"SITE":"https://..."}}（键名 = 内嵌源里的同名常量）
  host_map        {}      域名池，如 {"cms.lyyytv.cn":["cms2.x.cn","cms3.x.cn"]}
                          → 主域连不上时请求层自动换备用域并记住能用的那个

播放加速（本次新增，均可关）
  play_warm      1/0     播放成功后后台预取同一线路的下一集（默认 1，连看几乎秒开）
  warm_eps       3       详情返回后预热首条线路的前几集（默认 3，设 1 只预热首集）
  probe_timeout  1.5     播放前探活超时（秒，默认 1.5；刚解析的地址 30 秒内不再探活）
  auto_1080      1/0     4K 线路实测带宽不足时，自动切同季 1080P 线（默认 1）
  auto_1080_mbps 2.5     带宽判定阈值（MB/s，默认 2.5；4K 实测低于它就降 1080P）
"""
'''本次改动（相对「全站聚合[优化版+全季连播+自愈]-远航.py」）
  1) 内嵌的「影探4K」源整体替换为最新《影探4K-融合优化版.py》(1945 行)：
     - 线路名治理：4K 源自动带（4K）、重名编号、跨线路去重
     - 站点页识别 is_site_url：腾讯/爱奇艺等页面强制走解析
     - 缓存三档 CACHE_MODE（auto/24h/permanent），永久档命中先探活
     - L1 规则自愈 + L2 升级日志（level=2，含 L1 现场快照）
     - 失败日志 .yingtan4k_errorlog.jsonl、修复回执 .repair_agent_ack.json
  2) 聚合器自身的全季连播 / 画质探测 / 多源合并 / heal 包装全部保持不动
  3) 内嵌源的状态文件落在聚合脚本同目录：.yingtan4k_hosts.json / .yingtan4k_play_cache.json

注意：内嵌源只负责写日志；要让模型真正改代码，需在电脑/NAS 同目录跑「影探4K-外挂自修代理.py」。
'''
import base64
import hashlib
import json
import os
import re
import sys
import tempfile
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor, wait

import requests

try:
    from base.spider import Spider as _BaseSpider
except Exception:
    try:
        sys.path.append('..')
        from base.spider import Spider as _BaseSpider
    except Exception:
        class _BaseSpider(object):
            pass

# =============================================================================
# 一、内嵌的五个源（原文件原样保留，各自独立命名空间，互不污染）
# =============================================================================
_EMBED = {}
_EMBED['yt'] = ('影探4K.py',
    b"eNrNvWl3U1e2KPrdv2IfJxxJhSw3GCrxi5PhIk6FGwI8IKeqrvHVEJZsqyxbKkm28QmcYQfc4o7ENDamMaFLwDYECG7x"
    b"GPf+kyrtLelT7k94s1lr77UbySZFzitGVby192rnmmuuOeeazXta1e+qtLZkNN7T0aD1ZturPsA3Fe9p+vZzY/pe/Rda"
    b"4faUPjuW27qhT17Lj4/9sjVWfL6lf/9C64+d7cz2afkn8/lv1o0Xj/XhB/m5x9qJgWxnskc7lYpHY+lftsb/Pjin6cPL"
    b"2MbaYMV70LQxMZHbfJBbu2zcemBszOYXLhWv7uj3L+nrPxtjs1Aqt7n9y9akPvy4ePGxvnLbeHW58PpKcXAB+q6rqTtU"
    b"VVtbVfcBNP3L1gI0p2l/v3LXHC+U0afv0EDHNfHv71eWzO9VhdEf9YnHxveD0CwUs8rc0/Jb3+nLN+rq9WczxvWf4aNo"
    b"/XsNKuV2VkQlKmU8W8utD3MDf79y32w/DEWNS2NKy1TggYAjvt+vGYtPjadLDFMCSSP+02Dq/xgcym/sFF6v5tam8+Oj"
    b"AB7+hiOpDWiF1YfGxeHi0iv9/gKXq8YnKgjTNu6+zu3cyl+dB8j0JaPhVCIyEG5PJ7uhT/N3bzqhYaXNS7AE+swVBPX3"
    b"L/Tl2eLopD6zmr/50ph+oI+NVnIHlb9s3cTe6wIav9BnpwqPLhUmL8LgoR9jbdiYHtfe197T3n//fS2/PK6PjRQX5ozn"
    b"S8ad73A+P2xglaUHosFjlfASEAuGzGuhrz2ETsZw7cbxG0Fd04qjU1iPiuS3rukzr6FQYfhNYWVVq9bEQx2hwWRubUof"
    b"mdJHN/LTzxCB1n7KL16Gl8boN4BeufXn+bsCrmI2BwCWrx+LCU1vQl8wFX0WGhrUF5/pt+C/jwFIubUfuQwO5v4UYIU+"
    b"8yPAN//0KZQ0bi1B38WhHX14qjK3MWeW1od/Brzl5uAlzFRCsT4gNgysYWF1RB97Av3yXKrzY8/1B6OF8Y3qwsS3xu3F"
    b"akCQ4vDr6j9ADYQrVCneuqeP3ddXYGAblfntK/DKXKVJfWtDH/u58OpZ4dH3xu1ZBksOmr/3RN/+Dta1+N2bfwx+oyLc"
    b"xiTAm4uby8FYDrCG7QlvnPtlv2ZiOMDeRM6DAQ12POz0x8bzu/mNR4WhOSQVmzcKK/e12v+qq+H9qt+/pj//prC9Ykzd"
    b"4371O3dgmWEY+sgwfDImx/WhB/rGa33jIRfDdnF2V7Zza8v61IvCyrPCy4cCnocCmlkchpYfmTOuLUM/B8+dq64/dw63"
    b"FOw0qCW/TOq3ZmCqxvS3+tiz4o07+rM3QHf0kdf61Ev8OjWhbw3iUr+6zHVFR79XOirMbudv3oBeCEVhQ0yLTUNDzK1N"
    b"YJewk+YeQ08ABV4o7feAtoD3HzLKYpezq4y4uc1pnGWtBg/6/ZfG+BPR6wcBzRjcLN67lF+5bkw/guVFGE5dRbpwMKMV"
    b"fh4GlIR5A9gBWFrtBxmrPPRhLA7CdBkL9KklmDHvdK7nwIW1cdysRNxgzPAz/2hKn/lef3Mpt7lZHMQxM0ZodfWdGqJC"
    b"tWZSQRUVPgxoh5sOf94c/vL4p81aoxbpzSZNXMCZj40AgminTx+FyQjYHMwwUaj9oAafGFm1WvqhDy/qG1e1QzUZ6EUQ"
    b"B+VfI44Hyf6w2M/5zTuwdPBWY0IOXcJS6ONTQKCNl5slGknF0t2RnlhPliY/VdgZNRbvQNXYuVRjDW7zW3e5vj7yAjfg"
    b"9lVoGhBAbjbZaG79Dqw9HHBAQXira7Fz2VhPFAjaZG7rrvZ1ZVukrTMW7k5GY5UNWiWMvvKClr+4DDSX9ywizty6cW00"
    b"t/kzI0JtDSAC9c5Eo7KupgaW/fPTXx4FWv7cuDoGQAQasMD4BCessbwJEIR9D3XgQa7rTbFifIatziCmEtYWL27rw2Pc"
    b"ByGGVgvnDZdjfIfzBVBHH5knAL2E2fMI8Ty7uQMblfG6sHMz//gy0Bzj1iDAgpEPBqT9j1PHj2lQHTDSjnn6zZuwysbs"
    b"Yv7lPThlYfMh8aEjEuALAFSQqxaOIS6J+w2wk9gDIMqFnTn95m1YdwAEIsPOdv7qAy3VUZ2Id8ez2D7shfsLWl2NBmQb"
    b"f1+/q6UiHbG2ZC+uOQ5drKBx/RFiN3yM90Sysag/oOH+GV2Gk6w4eFfLJrORRLVZV/v7yLcaHAhanQZ947kNz7X4rK8Q"
    b"E0NHR25tDtACOi3OzyLrc3lcbHH4B4cWIAssOVB12Nx0NCzn1qHEGPbSWAvDNbujX2Z3PG0YmCAq6z/DsYZd05kmFhIO"
    b"O334RXFupbA6pW9/i2fc5DVE3dWrvG8Kj74tbD8F2gcPuOGmN6FF4+4WTEb736814/JTOH3hBGJ2Dv7HYK/UN0a03Pa8"
    b"vv6yEp/50Y+H48akvvx9oBJ5ksWnGsFcYDKcgLAV81uDPADmhuDMhSXVt67yXkdq8fAaTKMaacXzTf4GRwNwOnBYGI+X"
    b"8i8m9Mn14vAUTprA/DG3+rE+OazPPkH6vjFDQKFeD0q00be+0dfW5Da5md+cZ5LIu17fWq8U5e4/L7x8UClw+tUzHhge"
    b"FVOjeLzRGeg8TefwNAVWcW3TxOPc2n041VQMhiPraK0GLJQ+Ns/NIF9zaQHBMDIMvQG0xmbhF5+Y4pSERXr5gFANXvBh"
    b"hqBbG4btxLsUf357n49TPs/gDQPZdpLBv8NfnsIjIz+0TC3iLtte4Zpwuuo7I3ikwBl45wFSDAVuavHZaQTh7KKz8cLE"
    b"N8arIRg5EGwND/UZ5J25FCLX1FUmEWJDHoDp4gfCVDhlj9ZpDGJgFYzJb3Kb3+dnR6C1o3g6TvGy0DCAlGiJWF8s0VgH"
    b"W/aBvnMdkXn2CUKXdtSGvvMkP/wI6hJnIk9vHANNFRgVi9sUFPHqM3hVHJxlflq/eZcRID/3PD/3qnDpSvWxplNwVE4A"
    b"V/mPwUlTqOCxspTAIw6lBv4xOFV4dhGQVb99GVhT4IBza0NWj4AuxaHvjLtLxR8nEZg3bxNtvYmoAxgNswulY6lIPB2G"
    b"rd+TDUfaukJ/zSR7EOOJszQmAUzrjMpMZBhwDEv8d/T44aaj4aY/Nh87Hf5T0xfNjafTvTEN6FBh5QfGOOTuXj/X5+4X"
    b"R76FVvM3V/TtqxLmY8YSHHv3aM5wJiEDMA7LtgEyhjE5pH0WSWRiAB+xdsirjF9Gfn4YKTOAnWXAUCaWaD9JM/EHcImI"
    b"TTVRghoYEkWj8UhHTzITo4I5OLyA7ZwAvmqCS3XGIolsZxjAkkxn/QHHMTK8TMwCsN4X9dcPAMOAyvE+NGWoWuRNAPkL"
    b"q6+N59/oE3dhO9pYpjEm/sw4aQc0PoOQTv2f63D4ZPDPQY3xR/s7nBLIsADCLsF5a1KbOjit4z3xrJ8PfoDL3CoCjE5A"
    b"oFmwe4yxa4JnXHrCQgJvSmoYWmHyx9RPv31RX3xD78cqQZathP/cQ8qEotfL6xIKIIIbl2ZQIoOjk05mRI2hhUo8WGBF"
    b"7w5VAtYixRm7gsLs3DrTctgusEVh3Qo7s4Ul4Bnv5Cd+NgaHkHGlTVHN5KZaDk45KmG3PxzKQw1oeOUHRnWzO2aaaEPb"
    b"tvJY/vLT/JPLkr+ZBOEeeSXb/pJoBf0gN/Ti6i/ERJhTM+beADfL6KhVZ6JtkXS0OjVQLXckbD9ziELgIrhrkVRcA5hr"
    b"7fFErKG6ukTVeDdimHY2kokdqpe/cPPJ52RGPqVj8ikzYL7MxrvN1yBvJ+JnQ6lIOhOrsGr9rTeWyWYqSDo/nB5IZZOh"
    b"w/FUZyytiSJNzadsX7/KxhOhE5Eo6mpkmd6eVCRaUZFNDzRU4FSpPI46lKENJcvx9qqInWuLpbLaEXrZnE4n01xNmQD+"
    b"hL8w3GxnKJJKAf76faGQL7CX9iu+aP4LsNK+ARhiNtJT3+Wr+Pz4qdP4qjObTQG827ozocTAwEC2L9TW46sAnA+LOv0n"
    b"Dp7tO5dsOzDQ9/vPkn/4f5uPffY/e5s+q2n+6i/p+qOnB3wVsKBV7+4ftCYE32kmV2PtA8rYYM++MW7c1VFiGSc81KdH"
    b"9JmfWMqduVHYwSPugD+3sRSg4+hg9SHrx++rP7B+HKr+kP5auiuN+Sft934WfwIgSn3or/8ioLHYSKj7e4CKKuKb2o/y"
    b"igKhJSAlBnXbfaD3A40ZdhAEpKDyIbQO8hYLWtD0QHd9119RXr4Me1nrTtVXd3f1Mb8xNFccXMhtXAEZAMapT00Dmwo/"
    b"8fn+D/mdLfr00my79r/qgQ7Xwq4HnpE4W/3mBkhMhZ0b2sEaFKX057dzG9OVQJ6Kg9/AvkTlRQ5lF5LVnz03ZXWh1pkh"
    b"3cvlaziD6y/5uDEWp/SJJf3qCAgerB1CgeT5XWA48EybuQJd04E1iLrGzan8JSKHI/NAqLmFd4lLJ5pOnmoON504oqC6"
    b"DZ2qge5Ux3uisXOfwKaKRxtra2pqav+9D7ZN8qt0otEnmjjyafjLI8eglVrlRdOfUcitefcbQL8/ipKx5IaQ7b7xUyVA"
    b"lF9V8oK+yz5xw396/MumI8dOwZz8SB2CAQt89NL8BV+wQPj0yb+Ejx758ggSkoP86rOmI0fDpz8/2Xzq8+NHP0Xw8PvD"
    b"x+Hn8T8hBA/UEMRYW8IHPus98AR69K3QR5E2CBjF4uCdwusXIPWLwZw+8mXz8a+4R27k6ZKgFwq3wO2IKn/46tM/NmON"
    b"2jrx5mTTYVSA1Ft6hvdIJzG+joLEzBVj4p4+dRc2nL6yDZwpqyBhhMBv6KN3QWYSui9kR3aeCA3Ys+cs9NH6ITeM+qeF"
    b"S/k7y8XBweLQjmtYTYe/OP7ZZzCOmlDtQQSJxQEJbRJMjTVJ1UJggDfACqOC5+pLYMOc3NFPS8biuFvRVLi4DZwQcE2o"
    b"Af72Dg4B19sCZW0NvTjZfPrkkeZTtGr42wLcoYqKz5ubPm0+iR+/9n2ViaWrmpD79TVovmQX7qzq+lBtXajGd8Ek4DyV"
    b"agAJLuX9lzip1fXi9iwwXBpSsxOfm2pareM/4ykQUZ7rz2cEfPbaYVDzNbXh+VnV3MM3JlgGNnBPNp4dgPHAgM5G4tHe"
    b"UFuyR8i4wGHqqyMgOBVHZ5D15WENZOuRlUf4fNp8OHziZPNnR/4sKUcGSIfZTPVvcOqx+k3IjKSEk/iC54L9xFngc4PO"
    b"EIAhlNb0neHi0qaxOgdsNuAczooPs4Mk7aGMNrNqfIvkmwRAkGxe/1QplOqvf2JtVaXsTjmCxBGTX0ZWl94A/V/OL4/j"
    b"IFG3q+jweKisJPz86CnUI95ZNha+4VnRVxbYuWX4aH55l8D8U/Mfwjg4JBJf1IvHD4HunDp9srnpS/ECsP6zpqNHcR+K"
    b"N4dqkK9liRN45i3EDVNvmNuc9tQbqmpD5fILtatSh4kaElaBotRwmVcat+3048IUXgjw6iLUSipc5cqgkle2WxgE2cF5"
    b"OYbSBOuHccPtUflKTZuqVtF0qds1Ww+qTra8LrbCpn32IYB8FQD4cF3956Qt1n6nHTgEq3Ti5PE/qJS+TtZs+nMYRGZB"
    b"o4BnEe9PNf0HHMjHTjef/I8msbACoZBvIxU5cDmLIHnmLy7DjFjkwP11dR5vwcbmWVWV295BoYbUXrBlUJkyuAVwFxtU"
    b"076uJGkhDEwDaoh/DUNRGWT5pxI47nA02R2J92SgrZZKL0a8slWWNvu1FX67nq3G4tFwd7wHWqoNil+Rc/CrrgZ+9sfO"
    b"hrPZBPw8CL+66sUPwMegHAZKUcneLBa5UHGy+cvjp5vhgD/22ZE/hr86iQvg8zley+31G/BKDr3eqViivYq1GnLHFB49"
    b"xDP91hKJtXbFXbXUueGVNqvoWJMFTPTKAh75IJd/P8gvqTXuCcTy3PYit1acv0/Sh9D+IW9ufHu/ODdo0/nRa0UtmFub"
    b"5n0jKL63wo8nIDV3ubX7eD9NIyiMvtCfXSkuzAFYNTooJgXL4Nbi4da88ZOxfA/oTH5zsXh1h1l24+pwcWGRbk+RlWce"
    b"4x2v0MnmE01HTiL3rG5RoLTiw9Hjf7Q4aVkYNvqJ5pPhU82nTh05zkyj/IZMyl8s1qSeuTexKrPTPAdeY7RgsHOEQnYB"
    b"3g72+fL3wAAgH4LXc1ywwqmZgx5InUadKGo3vEy8+CK/OGRMjzOi5DY3QfAhWK4ac+saqvRYPSq4wSlYr+dIWVipp6he"
    b"Kk41H/0sDJQMDiKVjH1QU0OcqYKIsGiw5Op8YIWZrav49EjTHxWqCTzbCZiIyaEDeD87chRaDx9r+pIo6NekO/C1JSKZ"
    b"DPJMfDohQxVJxyL4Boc7uYFvEhHmqwqry4XHg/hmIBZJU5n1l7nNbV+QG0vEstkYv1++bqxOYcmzA/ibVf/4O5NMEx9X"
    b"XNqgNxUXQEj4EogFUXNBK+RhwCty5NinzX92fqoAHvpU86F6wAl4nY4BZ9adiidi/rTP/0lDS1PV/4xU/WdN1Yf7q1u/"
    b"rr8Q+J3rZd2Fxsbz9lcHLjQGPvEFKsJHP0UsdLf8v4gZ/ASobyIKZPMMfEomu6thXlDsCFT8shkWwqPimRD0DwL8eWTa"
    b"Pjnfnug7H+mLnwdx/nw2c7472Xe+vxv+Hzvbfb67vu98dyoaeN9qVXAupZqlJh1VDh89/tWnYRK/PAH0v86fCQXgb1t3"
    b"rC2R7I3CVHrOt3W3tfUl8TkJ44h39NLbVKTnTKg/Sc++Cq3Mv7QvG0vEoPJfM9xGW3agt4cqdoteag98yJ9qP/iQPvw1"
    b"DsjVm+RyyW51Dp+CEBD+HDYFCqA+k09FLLKe6mvq8U9PMqu1J3t7oviD1S242Zdv6IuP8RUwv6iepN1IDRDvW5ybL6yu"
    b"cn0t09vWSSpIxIBTR+AA2x18fWdCf/ubgNeZkPIr/rf4QFx86Mj28dNAsrerlx/LAjLtOxtPxPH/ZtP2F9neaFI0lEl2"
    b"9pqlrB+7tJ9KyTElYvy3P5KBqtm+87Uf1hwUDSb74vw1cCb0ibIw9V/sATSsvDrfGaU/Gf7TzS+7++hPXxf+gcaZj0F8"
    b"sHpBczdxLUr3HAt8/UnXCXg5at6GAiEvPBoCsaRw+blxbdS4Owp8ekX4xFfHDnsNseVM5kzvAWCP/vfrf1zcbICGg0BJ"
    b"odl/DILoPR36ZWvo337ZuvMJ0FkgsnihMfuPwStnWs60fn3ho4//MTjxj8HLlWd8//XL9u2/D86dqQpXn2/d7wuQ+guO"
    b"g9vF+eHczpIxtAriJfLKy9fzTx/SpeMyjK6aKWM1SPLwhFxK+E/HT37qGmevzyJNZ3rrYzU1VWd6P2xvb2+FrirCncnu"
    b"WJhkDyTlFyrYikx9AXQ9yy/CmUhfjDQNNfA62RZJhIlTJOE6di4F1Bg+wR6IZ2PdeBa0tF5w8Fa8AMBWFHausEZQlfJh"
    b"lsbd13Q5OpbfnOfDyri8o09votpi+p5pzETzTaWTZ3FQ3akEDdaXjvTjiYDbsAtGRs8wA3HRlslGslwOp2QOlu7d8Zec"
    b"K3JhWAqIKL5G0tBF35lHIAMgY2xWn8CLEdbhLLC9D9qy8b3P8BjyQNgUQDiTJVB6baD3gIAQo3ZeFe18xMcJyyi6DWSZ"
    b"kVWtKHEpxmdY5tmVwtoP+q0r5lwTyQ7os6VVTAkv6cKwgm1d8BYZ7xD+xw8I8O4VEHc28kuD+muAwet33Hg01q5lQWz2"
    b"90USvbEA326kY9nedA8stBZv1+iDFs9ox5I9MS2GLFcmmxblQ/AYT9GksSW0uQgn222NdfPe6Y5k2zrxVMz8rmV/Vesn"
    b"Z6L7Ead274LvUXqglXhP1t8d6kgne1P+mkAAa3Zz6Rp12HD2+0F86qECPVygVgwwEYeVcwxQVBODaIdxgOSXjfS0xbhY"
    b"kGoFuCFYfm4pefavsTZXW57Vo/G2rPju7K90JQCAUse8r5L/SN7DPYV3bKFEMhLNiIGYxcTdVTP9iSd77A2IUQA1crwR"
    b"LdsHxS/FVBgSoqbVDsOlJ5nuDnfFBmxgqaysdNvTsBJEtaTh2xP49WwGb/PJZoEsa/Lz23CW8OEBJwHs1tzGNBu1CGML"
    b"0l3BJ+iJb+RwU1p4LeGMnEjGtRQ+PpDbOmGWvMXp6i6ZhleAdWqNtmQU6V0yHfW3dVqwhqb5C1Dyc3h+2YFNLZuXg5pP"
    b"WaQEVK0599lnNbXaR43cyEeN9OZgc5lG2jrTfipchWWbm2sCapuZWNmqARNEPl/or8l4j58KBACP+mNpf0BdWPOoDmV6"
    b"z/rxHMjI3Q7UP5biI8Dfm4rCn4y13sbEROHyA339J1h1WEyQfU0Cy7fl8jYbqPpmFchlVWTMMclcYPHWfHHzBt9pyyXF"
    b"C1YYMncYRl4wjK/8tsWlQrBw+CzG5FzuCteGgmIRPpmV9UyKK93YOdj9GT8+B+xQdW1K/NcfxwEAoKkGULg0gCwm9N+N"
    b"PvIY8AW0SEZrb/BkA8VgLPrSHgKZL+oHggfzUsa4+x73nhu+CTFszGWzCE13Ck07EYr7NV8IflrMqjU1eA0z69/jzIhE"
    b"RXu7U37sOqi1Y7VMbzoWjmTa4vFGkuOtIQDg4cRNRIDsUD8E+Yrys02BoPxbHLweltJjQgG5cpsvTNFe882twqtr+v1r"
    b"xYuP2UANje++m373t4GkEdCae6Ip2LXZz8m6x8+oomy91RnYZSZfx5uusLKkj40Yt3aQVyROC10agDkE4X98CiSyX7Zu"
    b"FnZu5zeXhVYEjb3H9MEt5Xp5TFp9k6kJdcef9JkfjRurlcbCN6hvAYCsbaJ5zOrVSmG3PfUyv/mdcQu4smnhwjDzDerZ"
    b"tuFEwJ6pLVb2cYukt2ErbLd9ubiaAunQoCsSY+ge8sEwmY1ZHJmAA4+QKFUYrYvCYT8ybYh9DL8M4GIknghnO9OxTGcy"
    b"EW2sCwIJhodkf08jkHFlw2PNkFkQ9oi9pr2cbENrNJuzFwhn7HsSz5oYHjXm0OxbSFRqibUSG53sElw0DkI84sYMA9vN"
    b"L4gNJz6Vy1q/ZZUQMOcWgDKJZFZAB3hkN7ciBhDKxLJQPtKbyPrt/EgcuIN3NrCANbJklzUs4MSAWvW0DTRCIXVtAChi"
    b"gDgNnID1rQUH1artRwsB5SX1htCssRW1xtoqpDLlqxx2q5Pjl4PFRtXh9sfiHZ3ZxlplrICX/PbjWo35mMr80go5qEjj"
    b"DhRMaQ/ijnv4jfb56dMntIPnzkk1qc3oQzkg9wAKMWsAhuCSkafm8QQCrqmaMFInqxyRVoMfNzo2iAN9XZBVWgTaats0"
    b"FjgjfdB65CxI3FhAAWJPsr/UqFBMRh7OTwuQCdDW4mdi5QQeUzl/QMzCNjhgv6D9VnuTIVSN+oGvbUxEus9GI1pXX4Pm"
    b"r+rqa6ltZQwLauIHgySoyY8m1lCJmlYF0GJztaB4bI4zjOOkTlstUCBw4Jj9bwXEx3uFg4SCUvnXzFFYqTqmCNOOKVy5"
    b"pJbYHE4DasSifjEbB4OmbAbsvtX+Uagu/D7eSLm1Zf++aCbg0/axpAkbBGiTEyhVKrSVpbT98wSmivIkQfnYds1nb4Tm"
    b"a8oKMOx9VXVRIION+6JEX/DvvgyOUqysRL+MhXo0Nzee+c70CH6fOhGEizgUzZgcyq0Ps1iGrjWkeWHXGtXfyhh/gsXN"
    b"NYud81oz0R9Ki34/ivJIh8zzwRyxPCXMkV/whmdZzFXIL4rBgvwip6kMSEgHikTLrKhDNHcICbJvQPcgyuvYO3HPous9"
    b"iAOs+EJ8gkYCXry7//RAKkampUHtP1BYpeeAu6m2JKBSj9AZlJ4YjNNzXiWbKHdklJyXPFb5IDFXFCcKAwh1xLJ+fEUy"
    b"S43HNlFPYNGCRF5bG/TSs5VfDT6F3gA340RdOEzdylW+S1b5U7TCXvmBWVs0uiHeszg6ZVx7prK2cDqz7Vnh3hNuBL1r"
    b"134ktwnbwV2akvfYmBTER9s2IAWHCxlLkXOE5J6Pbe7dxjntzieV5q8EVYADXsgxJ2PdyWzscLKnPd7hlmJuD+VXBtk6"
    b"RNqFLKDieuyZ8Ix79rzwcCR/8xr7SRaX1tGu7vIOXi2NPYOvrESwDEcGt0yxxTT9F66ei4+lYTbdE1+Rxn6TaOi/+Di/"
    b"eAcvpWeuQRtsD5lbmyv8PFzYGWWDsHFjfMq4PC59dnYXQXrRhBXkZ8FMZxpR9RnUstlE4yG33IEe6EKfBY8B+0fZBJQg"
    b"gmv+JnWBozB0gC1lEw55pK29Q9a3NeqoHmaFQVSsubKV2hGDxOQAR9tiQqx30WA5IU91JNXZC3fDbVFHWqQnSkWrHGP8"
    b"yJzyHvpyTg8aLK19FUoV6ZNApErOK6gJK5zGDwLkfuQPOHem9zFE88Df7k3YHUt30KjKLZC9sNTw0EHoJr/KonN5VxEB"
    b"JbSW2KNKmZQwnkA28QQILt9yCUyRJ2tvzE6Cecfy9obdhltHy23dxYgZC5dMMz+iCkShx/lWBy3a59b17e/08SnYqkCG"
    b"mTaQtdik2YE++1Afmzc/8R6vzE8/w0vCwa3i6CQb7BZWHxTnViqx1XE4Ce4YV8ec4paEYwvMBKmdpdV37U97ERMkEncE"
    b"MERpogdOMiB3mW0fQC3rOMAVRTRyjCueoe2CbXpuBXtxT9lfzoJwXR0paoMFJtnoucv8LCjNWkyTOWD9LNN18Y0t4Mwv"
    b"bN6vfoycs31s+nNQbVXsPbOIsLoRZYQJHXwVhqjiPRvTwWu2SQ1WXGBS7LKVM1XfwKTgpG2QCAID2i8IeSeI1Ooa2kgI"
    b"XzUxW4ituGFq03fuyuJIdpsrS3U4DEZdeMIL7vkj/LZbdZxBifof08eyDdguuQTMcPlSIMdKXiWRRHW+hKS59EH70qMp"
    b"5IcfMkA64+4agA9BOz6oNWgiNGFFokwGuaXOOC6ZOt5sbwrtECI9HTG/KLZfqw0QjgtfSsAhqOpQwSpzC2p1QXSlCJg1"
    b"6rv2WOG3uDk2PVUWCivPctszarANVDRRAQysMzzGHqv68M+57Xl3VBEOMGRMoorXePkGyCFfuv0mGu7Pk5nsCYSOjStk"
    b"u3+ykPP7+vv7ySAOyAhaHHRn8E/7AP3pxv/0+QIl2a+eSHeMmLBMUANUwgtLYsesuyX6GUnARglHY+l4X4xcgZ0UGdtB"
    b"ZgH+ODTA3CgqgPnJ/tnqB4Uv84e9kNo7RgVRfjrZFpgIqkiYQ2RVTy+eCvQhLq74ewOt5bXQ/LIjmYyyqbCliItGLb41"
    b"45CW2An2+s+FnW303hicLw6OS89XPLnFOY0hiBRmno9tx3Fqjlve0zu6w3+9Jifs4qt6iUb1skTco8CmoQQDhN+kqqU3"
    b"4K0OR4Z7L+pwYv28NeBOdffZSFRViHuqu+3dOmR0uxDwVhpuq++3UHCrMAZR5N8aFVTxuqgQKARlvW4xIn0xcWvsrTp/"
    b"q6lbGu3akqppDwc4l37aDhe7etrmKOdCOpTNSgPEa195f/eGCykpwmeFYms3RQWbtxvjg8jJKkbuGClubbh482e+WCis"
    b"LLEGwlROcMX/VuWECnHSTexV+VAahfeiezARLgliT5ZWZU+g1XduGNPjler5aTp9ki6ICB+rgOD0ZBNqPjod0MTp72X7"
    b"ODDFA0t2k9e8hTCvKdvoGhawy2xmFefuLKWZ4I2B51w6m0HDAb9fuvni2Sz99nyBwC70w6LJcP45Ry3OPTwt/BZFD7gg"
    b"Lc7gBocCMZtGKd7kwNWiQeJ5y0nuVD2o+bHzIDOOAQ+1o3mkUXlvk49SR1rpo837UFPBohxrjjXGrwpYmaEQi8uGn/at"
    b"kNucZgtSwUwy70d2vRjeCl4S5qNSbHMYBGk+3wUfQCpT1MhxdLfrP8t4Rc6jv7SFmxoOAhUs9OAneInhvqXNm3KTJAxJ"
    b"ua8Q/iKODtZM2XwpxGEUF+BzKJNKxLN+X8hnw7IE2ftAsQDIGnW79ZpOJrFXaIRvY6hmS1Vdg3JtBkKsx6VXOmZSV8kM"
    b"u0grFmps5FG31LTu8RaAN7JvH+7KfZmQvGFiwGTaOmMCLLhzYQdDJ0Gah2uLiCpkQoQ4q/4GxsFX7XOPCDvf36gWLdHq"
    b"33pjXrcRor7vEx+c1mpRW0kAqbkrVFolFgg+K/etMPQ42UaJnUFR0ZxaGQzsYbInSJ9cGkossRs6lD5dk2nYnbQJlOJl"
    b"jg9RXs7SKqZOljC+pdeiTDQLojE2xq7VVsd18dvboPlVvizgcaIHy3qk0L8qRxt0j7R7NUctcXf09t2ZHG/ABfUQqxn9"
    b"OHv3kaJKY/ZFMOHKXQn6ikDGy3838hLkBV0XXXuTdsfqKpSdkFMTjK4V/AEJE32xmVbTKxfyc9stDcIuhAoF9n45D4SD"
    b"bkUs5ghYJnw3TnTEFJaD6gmP9MS4ftcXsFM53M0m+GhXNZS7sLTtZfVm32dez/k8Wc6SF/Jl7uM1bV/G+zKe5L9/+jKe"
    b"pU+Lx3PAWzW5/RpgTnDE7k0ANygAvuC4G/duU9jVOvQSTkKGpcpelLsO8H/KEvatrGB56JJNJc6ArunpBtkLSIE9swzC"
    b"sFQsS7tYlnA0nvYjlKgx88pSNWzmEKC5bXFxyRo2DiEH4hneKVLkuF+2bmLEv1cYBbQwtKDPjunzyCZpYbZwDmvGjdXc"
    b"1o8YIxm9+ieLg4MY+I6uOLgJY+yaEtBLYatwLzFt79H80pwZRo6DNn9HzmbIilr2FwgE0QIXQNfWH0XlpM9q21fOIwHw"
    b"hDrDM58eBEkjm3HfR5GOjoaB7Mc+vuaSvcczCEks7kEYJWkSZWmvYNGgZoJ+j6to43i8mvVVo6Wz2rBp4u4wNvdQ50tL"
    b"eQd++EJmVC9yWMrQbaBvN1NmyydBDIEMTRPJDtsABOdRwhjea4pOBCCgw8ooo4zhvQL0RANFswu5pkwdzRGlY21wXtDA"
    b"etMxf39nDLlBqB1kKUfcgXCsyVprf7DF8OZ3xu1L+uQ1VkVYgShdESELq5v6ykXj1gN97L5xbbnwcAhDWjwc8gqcNy4v"
    b"3XNrg4Ul4WhAdgKot16+bqy8gl2Y1ap5VPCXRg1/uzMd8N/sWfhPW/acbEaToycvFEf4UXQXv38JRqivTOY2RtAoc3M4"
    b"9+amMf0tRwC1NVEnm0An2Wfb+sRNMywnag5WXzuC/fHc0KZg+oExflmOCGMIMGVhu4MDNTVf/EETwcY3F8haa0MLoVf7"
    b"qMgHQJHXzfQAbDStL902Npc4DiB64H7zWDVXUP0sHHhXUfIwKOVWIUP7pSNtsbORti6lQpvp5C7/+fDODi/EVPM6O0Pn"
    b"I3iKYvTsLEBrCgXoCKAfgZaG+hoHY+iDJZeFAGmpiKtMFh0V/ebYQ0BMuyPZMOxbf4Dlw0BLVe3BmpqGVoQKtOO6LHMY"
    b"ZtH+QLcuuZ0cPQL2QZeslfBUNdicr6zKF8rSZC83FhsJBkqfif9nTHz5GPFK+51WW1NX76bIimsGn+mmo0itL/BrrARc"
    b"PEJkjzxCe6g/HQdexvQtyQCf3ubpWILjO7M73RUnfRjDvxC5Rn5aXkOJ+yUlGBvfOclAMfDNTYoDFWG+lHY3R+/Ne0uM"
    b"4xZU7sVLNSfIL/aLZNlvqeK81HBir9pMbewOb1aJt1PUCV2BLAYAlpp+S8UUSrNrKMj75sBhav+qA4cWfVZsQaFia/BQ"
    b"nZWZJiLa7mEL3/0lrwxVv2DlCcCkEyLnwpgShn58v1a8ukMFOI8MB1ZSg029a+di4eb+T3NQlg/9r2OjSP6xGpHDkIed"
    b"a5Rvf9z9anlHyDqmJ6+/fW+Tq3gLy2alhre6ybRzRtvm0obOXkeM0jeWL2l9HDuXCoot2A7zzFJpFtIw0oGw8g0yNbC+"
    b"QQ2fhwWxsKw2i8Fv5lgdw1G+km2xOEHxlHa1iREOJDmy6lLcAxY8KYCB/RYh4QUB+60AnbeoIsaPAbyRrNsjdFBjpACk"
    b"pba1HCBa6lqlMtrs6QB17hggFNwrLLxm7FRplrNOh2kJy2O6wHDafZJSw9qWbMGApvKtSgQMAg3hQYNGahZazgb2CZBh"
    b"KfDPHhSAFr91NplGOzMnKtJrgYsX3la+ZFpD+huF1rjtYdEhfmQeA3CSoaP0hV7ggGKYTGDmR4zqt/gjhyIzbi2BsI8J"
    b"C27hzW1ubaI4P4vFiLZzNhFF8u9IJM9GEpozzkiZ7V/CoNYVqeQjzSOynyeZ8QhyIm1q3yHRjSTYOMbhS2mjZHQ9qB4g"
    b"0nPETclwbxDStSpIy28R/TwuU2gA0rQTSzqvhagAMtauUImeunvUxLFPE1WUYyXrUA+fKxorRuXpiwHzyDZKLQ2uruyu"
    b"TxJoZE0s+v3vcgGnvn87H3B2aCoubaCEOzGh2RJZSJZo0kpDJT2d3JhlU7XaJTW03eNINopRYEi4QjllUixMwW4sc0CP"
    b"ohf2KJ7w3ZQMaypP5m6OSkHE07zO9lnlUHQxQ3wGPOM8UBMYUYX+otqOwoDCGtfVd+IfMwapTwqwHCeUx5TNJsKw8fxI"
    b"hRWFKMcmvf4zcJ1A3SjyqmBSqzkpFgU/xXgg93+AV1acUyV46Zg7odTwYm57hhM22W+SBSBUCEma0i3icygTcXGLNa7C"
    b"OHlXMREaVRbmk7KRYxq5eFrTWlUYGQelkTHI2EEKlxdwNQQyRSzSXa4xLiEatILnQoOl2myPJBKoySjXqiwj2lWD8Dpa"
    b"dlWVptVB07QaKxxis1ZWpXYmexNRjjClSIB4FMJht7peqV+cyS/e0X/8Nrf9XbWIbUxRdskjmmLCWem2qK6IGHp1hM0R"
    b"8ttX9OEXuc37+fFJwBspAoJIFjp3DgOxdvwny2ahVGfqk2yyK9bTGAqFAIUw8+GNVe7aTLPBnkKcROzhUOE1xTvfforB"
    b"f+e3CxPPtbr/OiACfJJSc1Fk79r8vrD0WMS0m39cuLiNyHxxm0M8czArjpzu1LyZvHwYh462LH5P60PLc4V4z7BABlke"
    b"eRd42x2LxiOlGzENhWxUTxhE+MsYXWBrAYethJ2k7CqVWRMQL86iVsQeFzGUiUXSbZ1+7MjSfXRmuxPhKN4EpTMpC4Mw"
    b"u1tue4TN2TjLG4dSxsgUi+PkYX8bQ1SYud+qObwgZoEzxqdQw7xs4ZX+ZgyjY1CAMMrucKD3g2pyOsOg09ADAqIaxyLU"
    b"rIuXtcPAAwJRqUJjfY0zuOkPthltOVKFc7ltgG/r7O1BO3GYVigd6efbrrqa+g9IpumMZCLZbBonjYJlpF8S4bOKncrZ"
    b"ZJQMjrGlUDSG4YH84kwm7XwynWn0xTt6kunYr18wadcAfZUv5fuIlB6kS6GRIaKEEJLOV6l6+5v3ALhQzny5O/pEegb8"
    b"nXJGZlvICFL8JitYpYlHAEJSy/nhwUIjdHOuzD99Wlu8OfK+JB99ob/9DUP/VQOpqNQKO/P5R1My5exPlAL2GuZRBcq1"
    b"clvm5vzGc42z8ozGTi0+Ed+G2uN4vUzWNTZjgzgKcTXEh/reJ5BkWxriDkaUGm6JN7hcd0rt439y/6pXQd2x7rOxNPoz"
    b"0OEvIl/ADBt9PguyqvOBI9DfGObgo8+F1QfCH2HtO8yMTJ855sVltCuQAQE5FKC+clEBtJQa4tHdhQYzJmELjrhVeOLY"
    b"HJ8FHbTjibou+NK+CGZkQjSGOC+sAvB3kA7hgGc/iqBg1kdhoc4ZQsyUbBSJRpZvaTjkZedlG1QolUz5u5xmjXZ7AgmW"
    b"MA8eR91gDpmlbmoLmFkSHawRvA37SrVI6vAzR8zwceMM8e6jG8bYDTamRfnYgSF4s6YiFceMk/x+8ckNxDJ6R14tnO9O"
    b"xCzyMEREhxxpT6p46PDkaMiWKZbXsVkCXVJpmLZw9zLXQxgneCCKUD5ILFNDHFomfu1sXIcPgBA4Tg9xUpqtYDHFWihC"
    b"g6XhyCVnFzTsnTu3SbFYnlRY+CB6s16opktlxoBl9yzCKRE+BJKErGAwNMSWVrtrMZbe40jMDaj0Ygfgr2xPtaWSETEp"
    b"nioJvXaet7C9WRydkQl2F06iyxlpfWauabWavny9MIH+58RgWtmHmTshHobTWkPV+poD1fU19fD/g9X1tSgoGWPXBCck"
    b"+CI0MVlZB/6HWCM01CLuutrBP/PYnJlHOGAzNku5bJi14WPQypk7NmtPm2vex+MMX13GxIkbTzjIPSfGRIehRyO5tQ1M"
    b"jHN1zLyf5jLGxDUKIEYBvh5sc6v/PLtsv3TIpJw+3KRcBHyD9cs0EomzZbwJarRMjb6zA9lYprGmqtYXKKtylJ7gtrwZ"
    b"0q0sDfx5OtaWzZDWhq6GgYtnFY4z3iRyhUilezNhfONSf1ExaXADCBHUACPwPwfhP7XKdm7LInsq2RBoVcyWyZHKw/oc"
    b"egIBce6R2BHkf4kjoUYbPFVMOCYH027mdZr5sbBy3+LIK/Pj6/qbIZEJ4OZdi8nWGBHUlQu1JSjrpXOtqd+9MTEkAPEu"
    b"RUcQ0hlE2Q1X0WKQErFR1VFLb12bthKLuXow9eqoBFfvKlBrF5RUFn7EWfHHunJm9vD5I089rSwvolx6aifV4dLB7/Zo"
    b"cI4R9d4eNzOqOpz1x7GYEOJRTvSryg+WPF2zpKiofAmiWndoVdznx1ot5v9ElMDkRneWMa+OmSmddn7x4jZI4Ga6bRPw"
    b"1lCkvYVKbxXIqOaOaTz4fDJ5JYY7oj5Y1WCSPSCSZL6K6LgNnILIBgK8Krv4MOmko9unDtUn9cgeMBB6M3OW6rXWHlbM"
    b"+1rBTi+cqyp+K6CQB1OvQHnuiSifyb8r0UgUi3eB6ujWKiOsuu/IZUkMNCLMjhUBSEYfsXSFyv6okfU+MmFl98OTYUvU"
    b"CyOheX/7qyLzAkjpgy8RnHA2o1v3pjti9utjDFWxNoypRuCEBTwFafD1TyJ7zMIlof6kuxtK9I5nMpTPz47wPQ5Gv3U6"
    b"mqn8qPddDVJS5EO7WCAIan1lbzmcsoa/z4GakuQ433MgvIBc7D7lOtaKkEzyCI6oDPFRERkGYC+9G1YLDEYJCSvKxYim"
    b"kyl5gQS4ZBPj0Xl9+o7+6DKzMrx/0X4OVkLwJx5wt1boxqo++5CT9Opjd2F1cxsjblETuiynAXGfGwgLqOSAhv3k2CM0"
    b"SF9Gd7y/hT0JsWAcAuk3sAjBw5bi4ti4LUFxBMNUW4d3Wtl0HNgsJQGiqjK+Jqw7F/QhjNiEATLh1GAVMOYO+25K35jD"
    b"xGsyzSMnIOLbHzNjI6YhG1YVNmI8aK0l0hyiGCZe2vwoxMsKRaQSyjjcF5EsrE6KGDIOJyEcK8SsAnbpRZR2aHVw32cS"
    b"sVjKXxM6oP1OlgqUtsbYjacVfy1A46jqzJ8Bb97URUIc7CiqqA56KSwkWCiCKQu6pTjZsnYELm8AbAXZQ9fIvOMnyQAl"
    b"8LGizPg0E2/KjdTJWOJ1p4P7le3uyzRI95BYKBym2BbhMDyh5i0cJp7fH2P9jdjfkTigltm2jU/hvMtkE0BkigQnsQvG"
    b"TF8blrMVU8Fkj2muST5xyiaaulrYXuFEa89u0eZYMCOGsOsymhzItKXWtQsLl8LSiFQIpF4O45IEtbO9GfRoyfBLTDpv"
    b"f6NRhOgN3kqFpcf5+xss13LXN1aLgxiZWmjvb6zyvKFHIMO5tQV9Yol192T4PSYk0YvD+sgrvGihnHL23HPi0sWYuJnf"
    b"nM+tTegY2m3cKU7a9zCeNeiY4woGYOVfdTlZWLajIcV/0O0vaFlwkhH+7j6Drk2RjqHZKV7hy2FWlQrYIIrCYV4bOuiJ"
    b"pvQH1cC8zGgQ+GzbbvNzFkTTrl3joZmUHRCfbt1SnSn4m6rel/lEbAP231CxsbzNjkmn4j1+JTVuUEwr4H1M/Lq9SopC"
    b"2zjl9vx9jcPuSllpClxhX0fPJVOqJLscFYSUbzkt4QufO71EyThenjE6k11Cy4d16VoED6C6mpp/LpAmNWsPnqcgb7Kr"
    b"JPkVXiERVHR6Uzgrz7IZABvH3mgSN5pJhQdZD1KKIqfYo/ZI34QBRXfGtF9PR7ozqpAD1MCe7bk0PUTfLVd+Sk4IaBIf"
    b"Ea17RKRwtHR4Mz+iRMsJJXdu62+uA136x+AQk1Z9dsx4cdUMcwl9sU4beiQ8UKkg0siJB/AMtfEa+/J4cfOKeQ/l8OzA"
    b"2bK/Oz5YnnS0FT187cm2h9K/QHkhfZhEny4VJTlznTIVyonsjbjOU9ntRqGUpXMRPlcoTrgiM5Pf550qVHVXs0ZdR8Ou"
    b"Kz/uXcdeiqvgOdSVqSQnUlfhQYbrcE3wgeXcWKYtgiHvpf8BQ/1rH44XhVq2M6Zxw0/6e2F3PoKgxXCyh2fwYiP+W7PC"
    b"4g0PJSjjTEAcMJdua6rVDK3V7nSsMksr7DHecpyfdfWlcWOakgzPAyPBPlz65DV242JNY+HZRYzDv7mZ276q338kva9u"
    b"oi5+4rGIbgWyIPl2CuXkGKUpHXvNpiK4zX4Dw/loPNKBKOp3XhqgjQqACJYRlVfM2ox/x9PWeiJ9piCr+VmU5YSqQa0w"
    b"eB2Dt60+yT/6Nqgx+Qiol9U1HtoGF8/i92ZzavlaBq03WgMt8sD0ZGlUYTlIEbKM63dFSB0lfJivZKaekowGzF7Y9SAO"
    b"8yEuWQg1C6vFNtR630k5GAX7iPFMdWgyszUB8pqqQQP2X8H3CzjJuGcWJ4BvbD4sbzkUfXWrMAZbbgNkG1+FQ/29h/rm"
    b"TT+hI5sPeCOkkkgQ4zSrCQnZOEKYRJFORmQ5JzdmKJnbukE3bub2deEwo0dQbGkVazkITFAarNtSGDIM0V4GpwLz8fhK"
    b"SkH6bMsSxikQUcMV74lazsxo98npC0uuiY/y4Nw10y4Wdm5gPFmafWFnFAmsVDUk2BDaChTpMCdkTYNiZVohLP4pHo3r"
    b"YrSloa7VdbMJhRV76RSam/hVxzSPTWy6pdFOVuOAJBN9mAcOxAHYfvg3k0r2ROn2gpuEA88vV4SUrtCjQx7hRhpKRa9i"
    b"na22L6qJcAywjeBFhQegqVxG02+NolT86Ht9dEMmRshY0SWkVT5yDIjFPXhzFI3FUk6TfE5bxNjM5yTa+om7xyEFv8eo"
    b"Ng4WzcwwkiYjOK04p9VkAVNI6hMP9CsTZDOh4C1H1LBs15NdQa07YzJVFvlXSrcQI6AkAcJKPkoMilV9UBeV4On0hTL6"
    b"Y3k319JHeELaY1VPKYO2UWpGl67YzAlijggr8ZgqLPfZZDaCOng2bDHbVqQ9Hw1DFGEjeeWjuOTyaAEolGcNsrHGL+q0"
    b"eKrWPNiVR+6uVlH/gm0+iDzO6aB1K+eu6O3211px7lT7byXcnQy/30V+BDX2YZZtqL5rj+3giERSGAkkZSwyXUzA0bV3"
    b"DejUWeGCpayPpdTLM6SeiHT8hM7zjfazQaEWAp7k66rgrNWI8MQ227KllOT6jpgDguOHs7ujIwaSaqQNT2sZI1T6vVgZ"
    b"W1Vd/NfkY85a1Wy6nXaEb99fqvZ1V2EYl88b9n3ZsO8UnhI+0b70Ehc/nab9onOEJl6+yLHwLJRBSEMRVtg7PpLZkPmr"
    b"pepk84mmIyfDR4//ER04Glp38UzwWXXRx8D69TYmWaowJebaKO3/2SqLj1d68PRmsrP1CyrrTqw5x5dUQ1Lya5WrF/dm"
    b"9EPy815sPiaDu/PAqY0kaszaRL66McYfYSSIjREeFVH2RTyOieE3rq0bUyvG8n195IW+ssBMhipAKBpC9sqCaXHIeO1Q"
    b"DVrl4JXfDEWrEFkfhlCfunMz//gycDT6/QXtQI2m5qvje5Xi1R10iLj+0rg6XFxYpODy3+ljz1jLSVoAu9T+dg5bamJm"
    b"Dm+FKa00gVVfHjlW0mvLbeRrNe5olvM7U2xV2XDTn8Mnmk+GTzWfOnXk+LEybXuP0HIOK9EVBQLl44u3WQlLvB6Ra1ql"
    b"hpzoBZW3CsUTL23K17DNfFTpzIz/xIiNzImaYpERHVkPakIJjypTVSsykxXRlUakcmLKJ/u43NamzoHxBhMDU/cZj4qs"
    b"NG1sWISd28jI03WLUupytewI1oYBNJgz4bs3mHZ74ZK5tX0qRGQidNt1un269HKX+dI1Os7XuLWkUg6eL/MKlj9ZWd5K"
    b"hsroKt8l6U2I9rBAjeqSaLdUmHRnymXglaHY2ROBNS6FN2/2EFc2t4Z5LwvbK8LuhNSQ1SIKJ0nLztVTldNKkFti7W3o"
    b"Zvu6hwVWaDiTYzbNdg/PkdKsNCCVSDiW6gkjpTD3vvhj/s4DX2BPIrqzE6b6gBlAj3Nry2x1SEHpKBSYKoBLulOWw6jw"
    b"MB6yabNa9mVazfat+r5ftm6KQG+yKSmawGpz1eLSupylesFvds2ntCCMIhKfIrZQGxxICXcdYNbqZuHNdyANAViLw1P6"
    b"7JgQFkVljeM+2I1NBNFXWAi33T9LtuqsERG2r7JAa0UDdJcgOfgK7Vc6EvMvVwsrS3xbZ75FBSBBj7hTayAouHseC4oh"
    b"ivT29Ry/M4gfrpVmv/FhE6ksZSDjR8EDttrWkL9Jzq81YF82d1A/5l4BsDGb6oENQezekgwoS29ya0l/M8xnDBoTsYOJ"
    b"1J7k3txkVam0XxlDXaZwcHUsq0rry2gxbANsIa0JHszwt1QREqewDD7IuXZHBrAIspRAg9u6FExFRovuR1jAFuwUsEn6"
    b"2Ejx2zum6gdwIj/9jC6mKS3qAmbzIp9eRimYHpMNJKTbz/Xvpli7UsoF3hrMbhyV5fRu1QH26VTz0c/Chz9vPvzFXpze"
    b"laoWX2PjUvZ0Hnldp9muPVRwyiuP/38SZeefPs1tTOrPv5Ga9QV9ajS/8QgTsdmjm5mh1ATVunoFrQE2RozxqcKrZ4Wd"
    b"+eLoJOfN1jRmJKAxR/w1YJuYU2f/D3mGsHCw9hBjrQH66Isb+s6T/PAjfWTeDMXGVJJap39YJT/3qnDpSvWxJsS2CfQY"
    b"YQBrkQ50RQZiyrVQB/TsIl8QAG0tLAH6DeGt28Zcceg74+5S8cdJlAJu3oYe7V3w9HEgIUGeqO0wRhZDRbaGWqLxR3ji"
    b"U4hIdnjCCNsAwFnK+TsJ8FyHfYAoT9eJKNMQkH+Lywd0Av6N4g16AqB0sEEK3BOxyIgMHmGN0Bk1QhoseoU+cx1pQvn2"
    b"TiP57B61VLk6LJMQToR625s5O5RTA0a2w1BjaeZXRIDG7kyHquucZqTMP1nV1MIBLbdzC7PBAlc3+hIPnpXrxourlMgd"
    b"JeVKgY8kvZJnNjmiqAp5MkELZXrP+tMch+uThurqM6f2UyDQ3nTiY5+IaYMjammoq5G3ILaaZ6JU4T1My2M/ZC2vKSXQ"
    b"H8bcbfiA2DmBOLXhTE8klelMsmeTzbcMY0MgmYDpEaXIbdzPb85rR+vw8oKDS7J2gEJPVmIQVoo0qZ3t7dBQoX9jFeQ+"
    b"dmtB8rYxUlnK61Ouj113xLsgo+hsaGtJ8w/kboI2jR9HQMTjhcuLOIgetUmkJm0tB1TaS/AKyVS2NBxwx0L0CmFRtoIp"
    b"gGAdVfIt14klmGAtu1hcri/y2yirauYcb15hgva6t9Ta5j4zb+dLBUB1qM4s7MNgoHRkYQgS2EF8VgoF1YL7vALUVI9R"
    b"62KBr8aoOjtAquF/U2YUTw9iQAJQOi3Y1wixKgqtFenWUHWBJBrxqj2lpFTLlnOoKKw+YPKgv/7JWBwX+jdxwlluFa6D"
    b"jB0h48I3EvCAMNh8gSFu4knhjeKDtqFhnzuwtqVqSkUGcEYy0g2H1lSyoorvLSKwKDKydfYP7Sl6255ylK+l1y4S42hW"
    b"ctCmzzcjsE3c9AqiKxqQEXTrPGVPRJTXP5lslsmBmaF0JcuFsM4vj4MswYSNl0MRfdpTLQ0HJQkW7Ht/pCvGR7T9iFec"
    b"pjxK2iP9Fi4/UEeCUXMXH8PpwWGryVxpjm+AOfyGCEr7/Qt9eTY/varfu4iqU2L79bn7xZFv9ZWLhddXWN0A06yqQuMd"
    b"RU8rMnoOvyheX0Y6Tu3B+cbZPLVMZyyBARvyS0+Bj0PdLboyoukUiHfG0mTx1j3JBBoXX+QXh9Cvg1js3OamPoFWXKiq"
    b"3Ros4Yh49PjhpqPhpj82Hzsd/lPTF817jpAL5x3IVW0xJTBqeX6Ltiwxp417Y7ok0lS5oyyHMK63S+yws07UV/k86dYc"
    b"QieIdWrJDGSgfqytN4uX00EeMIyFl61stoa2/mijcyo8hjKVMtkomnkoA/m0+T+OfXX0KBK7KGwsj097FJfevRXUo+/1"
    b"1ZHfgHHnsB9kqHOo3q9m1m1LxCI9Nv4qQ/yV5MW4rI2Z5iqCmw7/oelU86F6jMzS3ptIdEeybZ1+KhEo7fjoxQjx2EJn"
    b"D9WLGCXcyN5OYsWKE2qnB1LZcKIP1t02VdQ0rK4Xt2e1/3EKi32VThzvAUKxQEX3s5w4PlV7CH3ZquEMhqd4n9bUfKr6"
    b"8B8OV5/44vCp38u9nUzHO+I9ETNKLfejQkmWUEPR+rgnDxsRWVptAU2Xv2j+S/myNlCCMIJz55zQtiWXdVoOqdmEREdm"
    b"NU/jC1t3FAKSEliK0bU01B5qDQmDUCkDWR30KSVrDzUcqHOVlXEuRCmOTlnHQo6aILMtnuqkQAuwHqGeWD87KOIPjF4W"
    b"hhUKQndKdIUEm8L39qRA1OLaIYEcfnPGAW7ibCIJciMGvLalxOlNUBoobKlk5BwRkM4XCHHIX6dVC7RhQwGO5eIJaS69"
    b"12AIzuVh9Ffd3lXkt+HJXpJoqRtf6c6e+om0hiL3E8t0IpMDKapF2Z5YFsD7ViGFzLkkot2Rc67J2MJDHf0UbxmB/jDt"
    b"UQcfcNIEbI0/YlLlVLazscbyYqUX2sfawVLxpZWo1Mp+Z8Rwbzk1cLUo4ww57UF0Rcnd0S3gCHZgQcoz2oGMUS31JCbU"
    b"cADYsTrchNBxkLMnbNsS8LDhFFMFrEUkoaWhoaq2NGEoTamohdqyZIqsoWGI1i4GdlUdpnuoe6UgpgO/SkIwrkMknY4M"
    b"lCYjSiWSLKhqC0BAnUSN9hF9dgCVkSgh60AJW8QmQYUouISfygR+BTEyk3GrO4EbF1uBUlqL0HEWMnERoXTaE4FyBoPC"
    b"EFauHWw7i7EEHMaYD2dzWgQfIX87dnXIrS0bk1f00Q3E0WoU5aFwdSLe01VNBrHw1hX7w1Scyc3uFfdadcxE9CVqho7M"
    b"aEPI3eAj9qRSbDzTqFl7yAfRf58nGjLRsMlMdriwLIvz8Vlh7RLJZBcsRhxEKdrYSgjNn67nrz5g5bK4C6JYg6iRIqmJ"
    b"b4r4RlreDo0JA4C1h/lv1kHQMq7f5Yhl+HJ8Ko8iDL38YSM/v22/L1KSUdpwS8bc9zjjSB7n4GS99Kzx814jsZQPOtjr"
    b"Clb2zwQZ5ABbFIvCF6JhWm9wfpzkUZliyMpfwDop+IZLaPM4xwurzXlhD0KGPKjW2UDxFpYov7GqfXXyKOs8MAqPK8Yc"
    b"hpYzDZrQjWVsxIrNs7oOC4krt3ydF4/S9P6E0uvlLdwtlSKhgdpqtRWu7vlm/uqavn3PvDtkD6TpTZRvqUFggYVWd2MW"
    b"xHQMVkn4ZEzdg/bVUJyuGIaukHYY+k8EqlMCP0TidKKG0iJ/5vuw32oxg0qrFzeFxffKS2FZdZWz5m052RkLs0QMCOhQ"
    b"T1hkSRQ9gSUpzf0WRku69sy4/ii3dj//aIqJFJAtMQD4lh/HW66vK5E8VzbU1dQFK0ntWNmQRRvmSqRVDZVyfc9G4tHe"
    b"UFuypxrEPuPaaOUF4dqG7njVUBsWfRsV7aTEw/sv0RGFXKKOkGJUNnzNDcPaXrigGWPXRDhR9hqjpgEzZGxUeAFV3WPQ"
    b"eNUtOSi3PQWYSiGm430U8WQ+t3ZZSGoat2sXj2yQFIEnCQ8I0LtGipTJ5U3Tczz3oKCsiM82BPi6bO4xk801cyhklIFY"
    b"4fN6yUPApMdczeVDTuU8ItwrY6Uib5vw5j2552ZWYYfpk8OF7zG6qL51VZ95Xc202AUV81nuE/HXV3kGKaEEmFrMhNqn"
    b"zYfDnCbWdiISsTUrtCCDpZZsdUYwpwSYXryMm/Ni3hArlBcXmb0KnwXsEsWRESy9wCoX6dYfmI0F8bimWTkDiv8qtvCd"
    b"SJfvRMJ8OynTW9J8y9RM7tgSEbSasIBtLm4iko33VNV6BJl1jV8YohBWwYFB3DyFRvLYbr9mtXZdMey1/Fq9s/V6+zV7"
    b"J+vmoLDip0VS4m520/wYUC7ffwOVJ/AzubVN49VQ/vFlMhG5CvwGe1pjLgsZtjO/8agwNIdvhh9DAXa2/g10pZbDEhlj"
    b"SW8lhzc4GnWzSzoNl5xJ2TGNHY7M2ORBeac3fUe/eTeoibAVMqgF+mEujgMbkV+eC5i8HrBs2gGtuLSuT24A01fJNuJs"
    b"9FQt6i5v4vVybm26UmZg38xjVKMR9Gq9tUSOXlTjm+LwFNvfVppc3ux0YXAYr9o25vBabmLCuPrStBBmZ3EnT8c+Yla2"
    b"LvTgoiA18J790cxPb+dIZuMLoA2nW5pZukIJ/YBDMaPMCw6cv5j500ynzrqgdkBEN2AunQM77Mv8O1XMHIk27qNMsDin"
    b"oF0p9rfeZDbmd/P4QQ2zUjVW/pvPH/hdZYDwJLCnaJLciBV8xxFLUvqlytg7b+GHSilV38rJNKiIQ+9pxtzP+tgz9nnW"
    b"KPgNuzfn7w5hqD1ysRQi5OJjRlngVw8Cq1pfcwAz0lYiLm3MmlhXaco2Cs4uST7WI2LQvzXaQxyrEysdLShoRa1XeU57"
    b"NKDyfCe0b0X5CZaIgi99FJk5cYoRb7tQQCcAsGyArNnNjzE3pTUGxTuSjkn5o+zhYR0YwjfTp05LHYcMiXXXuDrm35cJ"
    b"kIs0TIgwxMy3giasQRThA0HbbS9mwhTJGyS5zBC9lHEDZTBn9g3NBM3YNIDqkQ6b/YP+bMYYX9fXMXCXMXFPn7qLZPUZ"
    b"RnhkolopDOGJsFbCl8KreySZYRRnJseAbnyrrcTUoDoyLi63pCG8NCn63ixcfoAxpDnEbal8E+R8fKPwcIjDTQIpLuyM"
    b"UhewC9QkEyBaixBza1MylO9kfnFIZobIrc2JzBAyLQSMkfJAWL5F4jCRZwhurNIHB3y/uIizQiLkpNuqM24LbXcP/5j2"
    b"dLIbg9O09abTsZ5sqL0XECSWkVfRpzvRYA2TVDbT1S1Gg4ng5kODX2B0d1G9uKvDWPjOTiYix/MWR6+Ic15hB0r7G9tc"
    b"jW0nt/NGJuUUVwR84CiCRsw9osb083ROfo9p5MFz56rrz50TLuhw+GKKYQpSvrrORzHgDmLCzCwmA16c0ifQmNm4dbE4"
    b"OqXVaSIWzNQLdheyJ0uPxTs68biq47HjdO25LXkIJn2sx4x0dBrX2hoSTuEUlYjgwi0HvAQ3DorJZwk874s2SLO6SIeM"
    b"408jsQHWnshFQizgGYLV/NpQbpB7HBxro0x+ywzVahuyEsKfO0l2MRxcQQ4qvDpUyagpXHtgtYwEKC4okBiyiNxgy0Pm"
    b"6YMvlVzKgD42iaWXJEf01PResEXpCpQS/BByKsIHlQjyIoZAUOtIAnvS34kHqdyWzlFCkZLCJVVnl33poK/UhHZ3nQyU"
    b"CVTsYeSC7OCuda0FRlYM9yfTXchjYZyw+qC1JuK+BkYaljMO85VcTdDzdkvSQyChsXN4Z9Ydz/rJmg+h41zUVttqQ11y"
    b"OlfopV+0Z4+4WBM6GCwRus2Zlc4zspdz8aCTEEuMfs/YXiXkxnJ5GzuSWXNHC6C5K4sPQQlfDM2Co3JigzuE3K/Bkb3k"
    b"DcAL8sRAGVUhLmpnbzaa7O/x90fiWZkkGqk8CG8sLDFjgbR78Sm6ttGOQ/+ae0+My9dy2zNvK5hbG4bhZcdvAT2H4rot"
    b"kmkDwcHyFMLIilGQKBwCqkh7fx/EZpacWdJWY5dp/+c6YS084uWQi/siHfO4yUiB8PZOc2+M/1Aq9wZwZNRjXQCE52vo"
    b"P0L+g+pFCvdJ5ufDUMCYHBdS38mmw82avrINndk5yUl0v955ol/ZRr+/qRfMYsmuDkBX5peVZ4WXD837Mm0/zXu/8NWE"
    b"sVNMGnJ1BLnIuPnSuPbMMyMNq+E5L43sqD6gGXdmLVlb8nAguDN4hx/nh9g73gStDPM2iWcdV/tpybg0k1vHTkFsM8Yv"
    b"y/YPBqiJx5f1meta7QcZKzBdfuOhcesOgmzsWf6bda6GWXYIEMVBdFlWdRVOXlQN1GPXauhj14GJDWB4LMH3Ylyh3NpP"
    b"7HgP44GiJcwjveIlI60XXty/OhqOQpKVnC0NTj4gnEkkRfKdCoXKWG7kJSN+iiQQHPSTbidoG9qjAfM7JlT98SjPxNRb"
    b"kPBEr02lBaJvUKsNah/Y08uUS48TkPqZDBX0Vr04NS8Vlosk5r4jThmBFevp7Y6l0X4dG7THI94Lb1KOL0Hco10vHNJt"
    b"Is3ij7BLTDdP6hzOQBqcI1q5/czw0ks5GXibVsnzfANGkaK8mvlZqX/AsFqh/ETfUBqd93U09mq/kIY3PpvQYkph9iiZ"
    b"IHJlSCCyOLH+zngiJj98ROOhpQ/8JtwirAqdAuNPjJkZNLa4tuzBQLoPapmbjobWwqNtEIPez9huTzArvzXSjKi6vR/i"
    b"EhBSQZG+2qVeoEpvoV8IeIt6rMERzzAk/LEnFte2u0CGsCGbWahM+rNAWa5ZTMIpsNI4nWnFdhmIfb3sDv4oYFGFCheD"
    b"zf2b9nde2SLfPsGOzV7vy+ZPjzQpmRx3zSlJlmgBa0yZeDbm6BVdt6TlS2Xh0Ujx3hVUmT+Z5yxFlehmPvymsLJanR97"
    b"rj8YLYxvVBcmvjVuL1bntm4Uh19X/wEK/30QDv3xvw/Owf/YQkLfGS4ubaIHqmCeJjlpJxzshZ3bpVy7hOHKrhNjw8h3"
    b"kSPTMlZhGJ86crq5bMZMd3rQd7K2IuXsP7G49V3hTLI33ebIi4XJUchUCTjOge76rr+eg/PjMiXhTNVXd3f1aVJHN8b5"
    b"OdkHD/Mdodru4ZC5hsBCufIDv/2s30lCVJnJjULp1H/huWClE7TKHC7OTWrKZ+41ftf3d+/iAtCYXcy/vMf3frBbC6vL"
    b"wNUis739LSaAnrwmfLr3a7CkwF5CYTSNEKLCGLwEMcW4u6bvXJRxpsb/1WZJwbTiPR3krtPBKYgy6NDVEWusVUgYgaKa"
    b"58YaYs6EDdJNJaeshR+YE0vKLiKElNaUSmnG9bvF+VmUQC6PC/c5Nt4aX1dQPcFBhUVAURqIzSpRiW5HMUYbsIYSLQ7H"
    b"DC9rHa/YNdX+PhHvjmeFB2YC6ROyVjJx4YmmPzaHjx758sjpoHd4QKwhg87JVNG0L8KcwaZfCZFhxbnF2BASo0SoUH39"
    b"J30UjeM44w7LKhgYY+dW/uq8vnzdWHmFjCkb4YxcB/YUlYmvJvUH1zVMYeZJK/pdCUVNgYG9vTFug49H7MPgzEgTYGr9"
    b"qENMYVA2X61POBzydWaLO2jJHuK+ui1esbJ0Fbcl3upLRsNxjHPoSsDkyRHDqCS7SH6SmLCnL2BLLkRti4RCJJXhBZ4v"
    b"y2nibE4KvVbEvkhPl1hCsQ16kuluxbL15po+/AKkd2P6W9Yw6CuTIEGy4zkwucJKDR4mh/XZJ/gw/HNu85qyRrTf2pJp"
    b"BoYCLaLEjdRjuCs24LcDB7+qnqMIW6rANTytnGqcpVX1vDIzR7Va+wKmuwXVTtO6Yzue1eqcOHegpD8VcNqoaBQwRhs+"
    b"gsge2QyqZsb4jUV7U4JqielkYjE0prFipZXEYaqlGE8TX08HpBszXXIblsagnSzHY6e7IC0WCUWiUX+fqrRWUNkKtuhC"
    b"TeDFIokwCZxqIi8+dcZHMUwXnT0YoubhNSDDxvTjwtQsnlXjU+jVCoRmbAS4Rv6KrAgHLTykoW5NJh7XFx8zhTIzA+wx"
    b"wReb6JhjbKHwq60ce9W1gPaStAi+VjPsZakwefQtBItDqVkF9elMdsfCfRgMzEaD9qx9tSc0R3sEVqS3CYduIBdMlxBt"
    b"2lS6hz37kWvi8AdYFTpuafiglYwbHfXtWvcs44zobw/ac5Vuc45yItuUJw4v5rMi27Gg3UHrgMOv1nkmsx7bxEkvuLqo"
    b"+j+lpN/DQpBHJQm/cku3lKTspch6KUdb2vLq2jG1cIQxicuDCald3H0syeQI0uvcC4lxjXgiHmV4SzhVdeyCfeTYp81/"
    b"Dp8+fdRmASeakhFPifMmm8JUh5MzM5MtgcyoD4+xFtvBpgrjaTihlBduztWyTli5bby6XFh9oLAu3IllV16FeUGAB2Qi"
    b"pA8t6MvA5/2kT64Xh0kFvrOdv/oABlxNGClU3fcXzGy/GAxR6oepueEXxbmVwupUcRSKjud/2DDublUbl5+ixfH/fk3R"
    b"q0l1rdVozIeaeXvHB3ObDzgeE5qPDS1U5nc2kSW1+C3i4/WpF/rMqp1D1WeQKxVmcwpvalML95vng2nGiQwmXe93xBCz"
    b"Uh2BXTgxldduaWVG26xDrX2sXsm+J4zyOCBAfvGOsUyOGmMjTMZ5jUwoq0kBEXSrcw52G28EoIWllb2Ny4sqC1aXA4F5"
    b"+03LGi62eC+GSLb2Y2WCdlhYKUMlTha2n6oIrcZodMdPJJZG4bjk+JQEuRmL9zEfgOD0R6WwXObezhsIxHft8TJOAbz3"
    b"wFAYoQYBaepUpIFju/DmYv7OsvCWGZkCQFnB6kbQSo4BhZknVyaNqy9hy2FQ0s37iFUbc/rqulCBA1tAu1ls8fEpfWoC"
    b"5BKUWiiFmeX7wXnj4+cEUFsaRK4+a5jV1VpdoIzVfH88GnOBjBvdK9BEEy2tLmxsiVtHAZWS/C2ytSbb7eK5SwHfznfD"
    b"Rl1EryQAcn7jEZJjBQ+Nx0v5FxOSKI6JLY0rMoUXXrCfn83ktq4DhHPrd9CXaXYR3quALYld6qRsXOKeZ/frcPE97Wgt"
    b"CkBo/2bFucPona4Q2JgJx8yyzuiX35yX0aMRJ43FjdzWAhwDGBmPk62Piwg72tE6b/ArZMIzdZEz45JKKTxjgpflwMpT"
    b"NHu8Qy/yWDa9W11D+VZidS6Zes9gcGRlMqV+qx6ykoAbNgVAquMCB4PqjzoOAVVItktfQlquKHGoKIqlf0lln9DNElb+"
    b"KyrpSOBgNt2yTOWI1+zD5NuHUctAHhImcV80/0UESuFagofn6GN0a42FrQTxZlsBy0WLiiKa8SOaIX6sMrAu9kaUq3Xr"
    b"m3oifSy1YLIjlFOkikkRu4SIHk9kOaGtiCSIknOYM8hYUv27VEbtIrnb8qNbMqFiUYdNOxQHVE4Q2d0ueO2KhxazD3ug"
    b"gaylagi7zPM81Q1YjFQOWVuId9Y0OfujsbpDG4T/dPzkp4rqH4sFnNamlX+/slQJ/7lXKdx3N1bzTx8Cy85aBzaHMW68"
    b"yd/fMMZmK/ntwQOVZPHxxHi+ZNz5Lr98szg4btydsbUtBuvjKozaWcVYS2CP1KF8bcIO82YgPbPm1kCNXVAZiawt9qVj"
    b"8XjbqKqfjnSyN5WxcxfCQx9T3Z2NJXCBPjty9HTzyfCxpi+bT0lZ1Q4wzpbiSGjDVzPnWNg9R+7IYvOazvyBkHBGDqIt"
    b"LXr0t3q3S9k9ELVDaD0NVTPsyp9xJ1fn9x6WcjRXE66ewrU4N3D63t8F3Ak0JYrEe0hR4fOV+E7jgwItX/uIbHAGQNRx"
    b"9DEVaQUpWnzsE2/7Llhg5fl5xO66YEN1nq4dDIIQtQAioeDORSps7nZfC9VPg0REGIGoBu/Ek5maxqXxUWhwi0l/sS+/"
    b"XUvw+fEvm8OHmw5/3oxKgqDoP1Dh9r+rMA8L1os1uAgx8YdhRY3kJMh9iD3/jNZ/L0SWOnGqnRS1q03vZAa1FPc+9FXe"
    b"vQBHEe+JoEKZI9EKj6ZYlPgOxYWDSZGQnIW6BNMrb4xo5j0RJS9FnedNkLjx4/qd/OYt4NMr9dFlkKiLg3crOYEAtFLy"
    b"7soFHpHhsj8s9AVWAbq08tQlmMXZDVU8WzyejHtim61bFie9i0irq44L9YMi3mrF2yTVle3VmBF56MVHNpdYWchSPXpc"
    b"Bog5MdydA7Ru7n7NIJ1t82A7IxnbW3upj0Wp0iXwUtzWBK0A/vSeHd0Z2labbxEVi39oTpayaqiLTNrIHnLs468Uhazm"
    b"raCh9mJLmWOfDXZlFlUUG6KmfX3ETMSy2LKHyAp+wtgqNM79ncCI/eb9qUmWWngLtArMd7yXyXQarWVRSjAWt9LOgyfl"
    b"Cw+P1K34ZKsj0vckRM5aNSmuyLYM1KQjmR7wEweR6qAYuTEz8UEJnZ/CxZnsluChsnG3ItAiWyZZa2m9oCoEuVOU//jB"
    b"Tln5pVfgbakz1FduF+eH0fyYoNNYV6PJy/mx3NZdrfYDDaTuwr0nrD6UukPUn3KkEUx5X1dDIU1f5e8OoUw+OmLPyyxv"
    b"IZjXItkRFW00iTLXEM7YRirLpFzIITJLmPJ8LVaowsnDEP7yE94JRBIJnyvmBgy6RZywVLLCc0Fs9ywik7QludK9I+nm"
    b"w2jLR7ylnw2DgsIm1LoxljGMCo8uFSYv6pPXUGcyvam9D6v0/vvva2i3DyfSwhzzwOiM98MGXudtzovKx5BJrv9CQ8fz"
    b"UUzwi/kC8Pfd0cLKMzU7I0U7IFjxaHijChEEiajrGydt52hIPqURM/hby/vvte5n50o2EbTFDXAUPpP5ui54QS1d2pia"
    b"avp4hsLBmUBHkb6cEe3UIWMMLCvAHNlYxymEnNTIEhrQe5EBFfpya2txAPsbMU3KGOqSx22JZuFjS0NdfasZ6wqXORPv"
    b"AOzAwMc26y+xwtObqPeae4xaUcp7gOs8c81YnSneHGHLc9hWZlIUDK4koiaZlyQc/kYobF+v6FvfKIubwot7O08W64ED"
    b"xxQTcFBSOnjPh3GbW63ZCtdjqhEy4xkFbEHgRBlr6T/591b/Jw3EHZ7Pnsfpn0d+FMhPdyrQeKZfhgW0h62hgUqpgX11"
    b"a+ukI7005zwvUs5QYbmnMKwZyS1qMLZd582FlZmrFwkpc9IYQYfmbNcPpohvsUnwVL4FPwEqNrTuJrvb5uvbl3lfjfPP"
    b"bTVAY+jPbg//6uzHkZbnPS8QRWMYO8qPbmINJYLKkY8zMdRBLdubSsRsvHmUVcbSDSzh5POFNYNNu6CYRdgsFyw7iF1A"
    b"5Lq9DvM8SPqg0wPeXgioYebKqG2UdBO7LQ0gFOuRLLYFNd+wVcJoAxPmAkpv8FWGXve4eKZWXHfP5VtE6psxwZeMWqOg"
    b"uP8onfsssR5OBPvclXmL2QRJyHBMnQlkhsO/YKkyed2ssi0ukfhrn6IoybTEyZYhLsz86Z0ZbwX2PpLiBq33QoXnhXtQ"
    b"67X7bJQAARN0GwTsOopWmye4Q/sCtR1vVPMfWzY7ugIVjriLj/X7C7m1H5l68x2pcf1nfebH/NV5DExPIQrNK+LK3Mac"
    b"WRpjvKCPu4g+V2mNJRPjaxVFdelwZGHg2+EiFsTtQOFAfMlieKB+SbdIPkRNylriIHX06ek46dk8HAqUVMB9PjrbxZKe"
    b"ZlKl25bmUlA14KUS3IUHc2gocY1np/SJu/rGjD7zGr0D2eqe/7BTGz/WatXysc7ut8Ah7rEzO5TNhW/BIshdWq8I2via"
    b"8pvsdzi/A2hctW0GAE496L6MJvglbtNZ2xFADneMPJ1Ic+tED/OrbdVgd7Y4qBTOirYnn0vUcqkKiFuO8tiVVRwOHtkv"
    b"VPJW8iRYxfOvZxWu+Bqy3f6/4nURrgOdGeF41OF5m98cwxQTPI1htueZBE7UeDXEd7mqeU8l8q+zU++LwCaYf4jiMf3E"
    b"5kQz10CU4Zwwaro/szpHla+moL1aYXBIiePIF+Qir4As332g94Pq7lRU+ExwJ9N3jLuvcxv3xZDnH6OYdGeZ75TNquiH"
    b"IR0thB+G4oSB3jOqty87HhtT9ziMCsdQYW/Q4uAg2gpN3+HmzA7y21dQEBa+HqW8doSnjrsvEd0FZ2h2ZUzcNG5MY4pV"
    b"upe2LZMzjr9cTEfMUlnMyfeaQf7drK+IbWoG3jeZUGdEaGKQhY8fl0W/x1oSsZwRT61g6zKTgOOQUucjI6Aq7+zcsdmf"
    b"V94Cj2xHnLK9gWIkMF9CLAoHsoJfxNPZwlkFLph2Hbao0mbPVi9iaDIiuBKl2j5MK6K6V84C91zRto9PJxFlV4n8w3nz"
    b"MMfM2JXc5tPcxiOOJMJ7APYfbFLhwz12nyMkicu0yzv6ykV0GRh/gvZ1atbn3ZJA8Bo2VFebMfPxORD4DQBuOVN5AJxd"
    b"qEmKF/rFuN29rkwdzBSmHvzC5U7623lsXN6xDn86e7+Wr1KZnrmUz0Mjqo6NLUPd6VVlwyLHqpraSM1MWqFc4ou4IJgR"
    b"mV94NmJe5NsjYpRZSav4nlfUdHoXQFBMfHvF6JTBWU+yfGAv41Kq7WFUzlhMGSU2moxU4YSXjHpLYRyVHJ1qdmDEIMqp"
    b"zpEh0LrJTBterWac5mzmiFqz02xxy9ZOFWXDNzntlkRUbTouZAw09tt1DN7llZEeCGrdyXRs13mbYTpONp9oOnIyfLL5"
    b"9Mm/iOgBAS8PemqRn/ZTF05XZisWHYyiwhkqrjxyWOvGY8tmE43wf8rrThN1BM2icTg0vS5b0X0ZPrcFKRRBqycLr18U"
    b"dkZlDnp2etiYJfaaO+dowtRFILAnJFXiMb3l1kGdJV33qG6THvTGPTtUB5PvKKMJHgQYNWPQ5GGU3Gm+/0cTLLmYV0vV"
    b"AVQ/7XXDtkcSibORti4fOY6LvIG4Rp81HT36h6bDX+AN9W+wnVVIEY3fE6j+NeeS6e3ujqTJaMu1Gg0ftFIID58WCoX0"
    b"4ef7ogIjVVS0Al2L3x9rH0jNjDg6LJs/Yhx58RmphQ2FyRagGSpFIuRsxxim7NktdBAws5xj3fJZP1XvTMwiaIFE5MDE"
    b"BKI0WNojYq614sOeMoteCKrq+0Y7DWu0Drx0JA6AME0sPelAKQio+dUZWGKtTEdwW1p6xRmr8OwigIyAqIQxqtbMPkxx"
    b"AFbXnW1evcgRKmCzlYYzPfsyZ3rkf0VcJHirSiSiUP0Xtp/4X5qMZXLizm4a9E5eGlTMVNx5V4NeuVWVFeKFlB/MizOQ"
    b"+hMDwrTKnpECDYGkqaJmzK0ak0MASkqzgtbnmEBx0swfgKYZa4MYzhC9ABhSAEIzCJE+PGXMrWNygc2fve/Iyt9PWakC"
    b"29o7LHUem2KUjvPPhS2LMrMT4iR9yE2LKykK7WFvyo9ZaJGJbh+gPxilBf709/fjn+6QjREXw6LEtdFkdyROG6sFmmy9"
    b"YMuI197hOa3uZNS8WoUyYq+RCVI33QqWiApA9SgbTaQ3i/ejvrr6TspKE0t3R3piaLCh2Ddh0xngT8k03dZBkJoKuLPc"
    b"MCqKyWNooe54j/kYOUePjqDKeCCEgW7jY1c9P7k0aILVlOUk7Ze/lYBHdmsmMTAEOFnCtnfwFbK4XvTzqeFzhkd3TJ1M"
    b"BGVdK5uVMBiyVkBZzkA5QCrluF3bK0UNqOx31KaWKuo1GHMlyo9FKSaGorxRR6ISGXMs7rK7hcdSqZESI8v5GciSGkGr"
    b"glIFW9mWAaUV0NBHOnXwvTpQ2xfTxMdKuO5OeFou/XpYyb/ONW30IuyVfl2dL47Grx6PMjm2YOCUyXsWBR4zYEE53MVb"
    b"DhsIEgOqgrlPGP04M3XTovCxEu5SrbOkJ7Ajz1RYVmoJd1ES4j5lAEHsBwfhHClC3yfAEHCb0bq8NMKyUgsam8DAWuXw"
    b"+wJvG/wwkewwU9nyiMRxBh98gQr35Ry8d13Mha06Lj+djhLOp60tVUIGO3r8j+Evm/7c0FrhPWYTeb5GJTkZlmqnAARA"
    b"q/mPtPyEQxdmcIwuSECu9Mg09n/vTD/VJI/ks+Ie04GMdaT9U6PPfr2eaA85bZQsSxIapO20VyoElF4y/4F3wp8l4fiQ"
    b"3XlGuHFFk7HagIOnN5Kgdg6TmsR7piKBo6yFRrKHkz1ZTATN/bK9rrsi+V54Dx8/ccdKS94tsEGuVVWamdnHYNqc8WAc"
    b"tmc2V4sSVmpWD3zPbm/fMh6w5d4zDQus2mzwb69Nx9jfeuNtXdhlo6+2bJYj6QZkd12uKOsM5XQtEH5boxvFObTGxSBX"
    b"D4eMiZuYYZ4Sb1OYzof62Ly+tV6phi+oFJnEN+fRpopiqxg3X+ozl/UH27uoC9RmFJFA+pB+UOO4Z/PysIpZjlU0c9Oz"
    b"yjN4tJf/rbAuVJaEr/cdSJvAQNKIA33x1Gfww2N96TYorqIGnd0n0slzA6IZsnMrkRhZqMWqqqpskgtmddvY0F8/kLdI"
    b"Y2zShJFUNx7x6lSzXFS4hA6RaG747CLHlMCLKgvTEu0nWd8l5kTeeRhPShkRRdO5rE+A2PZQn7nCyjS7Zk76ec+sFlY3"
    b"cXj03ph4oF+ZUMQASb4s50ClXdM5kOKG0aNb8+MQb5QtF4909CQzMTGRaCyWKjmP3PZ3xveDVn4WFGWqNRGZQ5Ec8R6L"
    b"013wTBDjl6/nnz6ka4Bxx8R4TGQCATM0x0Mjwf+4w1fzONibnmRkL7nRajrolIFtFAf2SHLASQUzEUxIYfFeyvp6Maph"
    b"Ki+ZLk/+sUSRTDaWEm+/Vg/tBvU4dh+yJZK0W+wOckgNzE7Id8wYEO/FPNCujQB/5dkG8l3lmzAZIqFVMpkdjOjx/wEZ"
    b"wboI"
)

_EMBED['sj'] = ('搜剧Ai_酒亓.py',
    b"eNrtPGt3E0eW3/Urak0m3Q2yLGNjwImS9TBOwiYQTuzMZNd4ddpSSe5Y6m66W2DHx+cQCA9nIbAZyEyAnQyThJAEAjObh9c4yTnD"
    b"TxlLsj/xF/bequru6pdsyGR3P6xzDpKqbt26dd+3HtlB+nf2k4pVNcz6KGl5tf592JLr6+vrXL7RXv5s7OCjtfOu1XqzNThUqFjN"
    b"R2vLk7/+pTU/8IJl1g8ZpH3xaueDc+sPvu1ceh/+/dvJU7lc98sPu6f+q/P7e+Q1qlc8hNm8+U179Ur3yu1Haxc6V+93Ln7VPnN7"
    b"45v77ZVb5KVDYwdI9+4P7csXu9feIf808eph0nnv0/aljx+tXcsR8uL4JCEDxwcHapRWB2atJiWZf5u3PsCpzp9tX1iVh8441gmX"
    b"DlR0T29Y9edtvU6fbhhNw3t6zjCrTx+Doe3zv9u4eZsMEFh49+s/yaPFsIFnjepzGRNv3LvVOX0GeNW+/CWwbfP6WeJZc9QEfmVh"
    b"GqC24VpV6j5v1Wou9ThBhI+GJcBC5KF2Q1+Y0StzAw51rcZxOvAsm0AmqPP+3c6VH7qrP258d48vBxAceXViMhVBf8Mw6fPHDXqi"
    b"BIK1UVIbn33c+cNlgh1ly/YMy3TJ5rkLKBYxaHRggHQ/vQ1CZgIDCaH4+ideGtu9Z0R1acWhXp70HRqffOnVXx01bd2bff5YizoL"
    b"R03PaFLX05v2UdO0zArt00AZcqAEZL5fN/qbFpDSHwCBIKRmNiDa5Bp1U/daDiXrK8vrK1+0P/katQ80N2c0bcvxyKzuzjaMmeBn"
    b"U6/43990LdP/brn+N4f639yFoBEpytUcq0laTgPQFWzdcSkRvcdalkfzpGX6X5zGm5Zhsi8MMBciBz64npvL7SCdG8vrq9c7X621"
    b"715GnQHlWblDfmnQAy3jFQo603n3XXJkwZu1TBLYxMbaSvvcavfqt+TgxKv9+/bt2d8/iBIDLq6v3AUr7Nw4vfHVu+urp7p/WkNW"
    b"7ODjEMHR1hvwRza+X+7+8DlYZvfrK2Rs4sBBsO4LgAIGtD+83Tn53ubqGvzcPP395ql3AKx9GVCfXF/5S/vu79pnTqPxLp9cf/Ap"
    b"kldtNW2XtK+vtr+61jl/mVDTBWGUdbdiGKVJp0WRBM9ZGM2hapYtx6gbZpmPKjEBFNiPHOuv0hrhY8uuXqMcTrVm3syTnbpTd+Fj"
    b"59wJ/KZxhPjHG6YUeWplGrDj9AEUaGTLMaMUpGPmpCTIKJQ9q6ov8HYZu1EjpuWROvV0z3PUcE15oshjlDx5QW+4VCI9hAWEiRlz"
    b"dL5CbY+Msw8wQz7Q1l1gF+hmAe2qoNs2NauqUigoGtfQGd2lBdc2qtTxFXSC/crlJg5OjsNUyqzn2S5YseTTFdAU8NmbD/7QXr7Y"
    b"/fJe9+ad7ne3QSdAc7r3vwczb987u/nv90FTK7Mtc84d4BZY0Z1qv9Nihk02Pr6JiuY6pL2ysnnuEjq+ifEDr4H7KpEZpTa0v7p3"
    b"SNf36iPDu0d2F4cqVUoHaW1w78zQYHVoZi/V91V2D9WGK3v2V0Z260P6Pl0vwihK99C9+6tK7vUxQKQqh6y3jEZDH9hTKBL1N+C8"
    b"wbGTw5NksFgoPkOgYWT4GTI/MqyRMdtu0N/QmZcNb2DP0N7C0AhRBP8V9eWXJg+9kgdPN0fJi7QyZ2nkwCywkA4MDg0XivgfmdBr"
    b"umOIscDiI2MvjpcnDv4L8nGomBs/UpZbdheLuVcOHh4vH3lt/IWDbyCvN8+8v776279+p+RePnj4VxPQNKUqjHegEUr3yjft7/+s"
    b"aHlYlUsdg7qideOzsxAEeIduAnOxvf3u7c7al9AYqBD0Hgf6qLfAxj1Y21he5YOqVqXVpKanO7xr9Yv291e7y+fEXLOgF+Wqozd1"
    b"1vvRXTbbdC6XqzRAw4TKqPwDdDYwUMM0PPDxjVqe0HkPdK/U1yfpNJiD4RomuG9w1iqHyJOqUfEkIPzjXcAO7BOAWgBBG+mIXM/R"
    b"iA7jeEMBfhu2GkMdOJzU+ZjVNSy96iZm5XBpVpeKaXFJotelGeuToJBthaBDfLGcBMis5XoAgOYa7agaDq145eZQax9alGU1VAln"
    b"AZwQCD6EUTQtOt52rHnQMRibGCa6FA0JOmyZVBYpergIAhSBJJ4ENvQwqGkoryhfYnQsctBRmaAp3jadF54qvTfOM6qDpjKUkfmU"
    b"18Gu+sfqYApRPJzQFvTyTrbw18fy0dFjFdQDGKmAp20YkLuBTgygDuWJB4gwo8JQv3Ngp5I6tP8V3ay3INdEHG/N9h84nH9r9plj"
    b"pWJhf3zAa7RGHeoAIHPUu4gyEAd5lcUvARH2xXjhUtcFMoEXfsJRmOBNqpYK6XOv0LKruifkKdo0WRFk6aXI1UcnICLoRJsWuhIQ"
    b"wGG9ybslLRGxWvGLj79+x32oKsKVpnAUO0h/8EfaH612P3lPauEw/wgK6hmVJoU0qhomGTVjvty03jRm9Dmqohil6Zl1QCTHZlQJ"
    b"RdESpoDt+EU3F9TKLPhEaKpBG/+uPDz98NTDTx5++vDWw88efv7wthKzAbFCN5fpsYBAij7CLVATKjOqKg1Yh9k/qGiFKuUtrFKT"
    b"iOvtuRJzwlqQfOVoa5gWiwp5toTkw7/Qsr9WqynSihg56YtgXbnELJz7LJbEmV9pUN1UKw2XW1CM9dBeSJFPQjuIUsAkW0VRuRok"
    b"PA2IS5qkXWUsDkSk4iTkCaZM5WNy+uj54jZMT8UkpoD/qBrZCdlEsSg5UF5+lKBUKLQc8H9WUx0c0cBK5iWjarp1AKkpi3xGMAAb"
    b"oqi2dNRcFHPjV4/9yxAuKYGE4/IE+gEXViwFk55QeSKVxynyfllTcGd1qLkYFVWjDpauJji1qKSVVuBCPExR4/UVtLPPfCLsKWl1"
    b"F7pUo74kcV14nDK6yBTu5yFqVRdKGGDyrKyyWl5pcI8kkdCRM7fBxRhlJ0elZZsP6HZ0BCmBXmMVrCTjuZhwSjlgmRAYvP7JBZuy"
    b"EiLh85XEYCeMpoHzg+itCg/OlyxmKInPcOHiM8nsrD9wp3oprBtUZCbPILRYGpNISDKoxSj4WMQ+psOJpxJAQgGdcssto9qT50pk"
    b"uFjcemhCxgJISucQdYXLMOYkQdEdCpEa9Ft7EvpD9QZ2yarNWeZh4l4akpQYXaeBnhM8RZ2qTX1eHRRwWsyPokgDZY9Yj/Li+KQS"
    b"13XBRjbKcFkUQhLTZM3oR8D4YAOEPUie5fQkRzI36DYotdViYTjpUGRzR2VPMgTV8udjC7Njear/i9yJZid8XzGenfBwCBW0YJ7h"
    b"RSspJF/Ksg0vtZJKs5bjBmYPhseTXKPKs1v/N5aMuumV/XYl9GsmJGQB23mk9kd5htegUUSm5TT1hvEWrZZFbyJXQkpEtoS4tybd"
    b"pbqLe44h+aKFTz01HYNk1DKAqeI0z1E5gkSN4gMJLjIfKddeDm3qzpybsXzRy6ngyGTyyg19hjZ8fibVIprHH7eqyP1RZE8+2YWc"
    b"wkgMHym9tlGBTp8utEDqlFtOMHnKEJ/4UX+RKTALVMfagyVDAjdrSiw4bFUiexE+It2hul9rxZjIunoMbYBfyBja8OuoXjNXPAvX"
    b"oORFdhhOjD2BCmlTo4O7p9Mw8Oo5A4nfKeMZSaDxIH3wJZjEAbWmQ2UEw6l0iDiWwYsqdSuOwYJWCjuWYt7FFe4FnZ3kOzDxAOwU"
    b"LWhqGr/K2SNz1R76ahXH8XkZtoD2qC0D1aHloE8zvIRfRhg0S/ic8m1gmrs5k5GSdLfYWtCrVTUyRkvAwWr8zVAAStgfdIdcwfMj"
    b"kewJ1tSMhkflrYpI+AmCvhI5gpKsnBU61EUXTptuhK3prHVpJcZbaGGHLRnsZaxnFFVSZBFnNLKUASQZipplmNLeOA9q4L1jji+Y"
    b"KeHaeXVSFZVTAOeHEwafkD1rTSGHc86X3SI3H+YbFeT0qALhGCbLRw2LYVuKThKqbMbSt1TRJ1fTx1FVNgvqSarC4irmKKRPLKDg"
    b"jGzjOKYNPbiGp5mMawxLhGsM5VIiRjNiUiPzosJmgqGoxkrDcD3/O9ShOBuetv7xbX5W2/nL+xs/Xmlf/0Pn6krnt9eUpVwmusBg"
    b"fJyMBslzQdVF65azELVTDxXBrvsG6+9BywV9oJcezzzANfrbxAEQnv0ClMg/sfS36wg7KOcv3JIRtGK1TE+YM/7O5SJ6jdvQuuO5"
    b"JwxvVhVKG9/1ZFQB6NSe0ensPHdrR/PE/sPfwEszWGARFsguZ1hPHyDgRrOVOmJhGHoq6RYwA6nAXKRHZvVgj611VPCQm2ky4CYg"
    b"MjxFic3izbI9mow7AaVF/HeJn8SXFoPjnSUl7tHYLIm1Mfy7SkRh1wpKaIjsXFjFnxAK9BotKTGJpitBSuGXwmAW1eN8xHOVQDPg"
    b"t2HqYbIgpbxxtjPDwPIHlgfz18Vuvu6Wm5YjUi+VU4EOMoAwwQ7LNsvONMH2qKEEDkA2d7B+m++M44f4xUgRTex7ylYUkw36M2py"
    b"ajR0dBYIERr3sz/JlUDu6lRmo46E+cZjLaMyh/6kpAzKFrsd9zB3QrgZwJTlZoR7nTuR4Vtld9qbEUtbJCap2nystCg074TQu74+"
    b"benp3koec4A9le0xFO3nVLL/bR2LlPobn/9n5/SZ9FLfv+wjdBBrv3hSTtllgCnKnDyNuXh/fODi48etfmXLTkiF48YLQniymyU0"
    b"gbTcQ3hs1ViQoyX40mCNZc5JNgAZBeRLNsLvNMFAvyvoOTFrQL4p+p8VEyDVQdOeYnxXEJUjS/P9O1VC4RlnA40PLlkp29hnrSni"
    b"KlZpkX8GRiKf9S/FHDi7ExEXHBL8dxScnNrjdMnQkwypwHRx3KmyMVGqBbN3cQGlAIjppJXEtSSxxhQ90mIGnme3Z7St6N+6PmVs"
    b"hiXGjv8tlESUi4liBGAyc/nUCilI7mFojIth5Ul7151ldqmOJeG+D2D0Sazo6+vjF/C6d+6sr5zcvH62828/ts/f7353DS/04W27"
    b"8+3LFzofnupeud35YI2wDaGGvlDGyz+P1pb/dvIUXn/bRnqZuEwYpiosfWaUhQlLuDS+ACaViDgsO75fIF8izMhLk9ucAJ+6z5kp"
    b"mpQ9S8Dhb9m4jDvS7lzQJ9q2cgryENuxjuONGF5QRdEFUoiXyrhEJBGNm30RlSTnY3KRvN3XKRyRUCsOEmpWlXq60YimOEZVPujk"
    b"O8JSLhz1QACcJyoGTtDJlg31O3dGRryOPh7UV9CFO64ZuQ+/wdNzdGbCdDxeYCQzpqXcdlTcDwuhZoeRQUnZrGaoxG51qMWi9tlG"
    b"EidqYp4DZNXEsVjP6Q5SgzApSNobB5WdCKAAGUwJN8fjCqJlyZFknmJ9aRoXWrOy+eD3G19c5K5GmU6xd/lu2y5sZ3aPn4E6T4fr"
    b"qztWy07xE+Us5bexgovCB/s61Xko9m3m8M1Wkzp4rwRTirQDmuReFrVjZSygrCngYxcBMeaiS+BplZRaDgjyDbHWt8h3nZ5apHbA"
    b"8qW+qLHzRQf3MneI/V+Gyb+eEO5FPdGxgLywhJZqmQcGUp6+nSMD6TggHPkEW//h4CfY/JdCyTa2/8NTjnQckSOclAzYseoQC90y"
    b"3jh5vGMGaZE/5aAhRPNTjhpCLD/psEEipudxQ6hmQQAEap566ilBD7f0zAGohRF4bkFa2u22hNMFLNNpVRh/BbHd62DMowIdmDYk"
    b"L6KhBWBPJJmVbCcMY/ItGJZSlWGyORpuXuIP8O7U9mZLxWjWF31bsXHr7S0ebZDOpeud85e7Nz5q37vVvnG//R8nH61daF+6t8Eu"
    b"7gOC9tmLAANJZPvPn8SyQhEOOEHMGJAk8hwZSg1yUtYQCbbh4b+yvcclkPovKnxWtoePX6TtaLYuuTbFBiVeLGF35Ag37baqBI9I"
    b"eh2cS6sDqYr0BAf1kLQ0G/RH9h5DQWZd+xNXGiIaAlimsAiLDp8WyoIRKpEDwhD5IgbgYYoslE1k3XlSa+h1+QpGg9X/sqEzCHlJ"
    b"2CCvSQr7sSUJbPjByI9ATifYhUJgAd7iBQMrF/xHRqmVsSUkl0hlGKr0lGwpvpbRRDohSpUUJP8DBcU2igpFST2Y4oSVUhYVLztt"
    b"L+jeQSAH7dxY7lw41/7qGs/uHq1da7/zRfvM+e71rzdPfkzwtji6jzPfdu7c9NvsYXzsc+Nk+4cLneWLUG9u3jgJfkXUp9fewTdg"
    b"22OqsKswffWdbbxOihsTv0fOd4Z8dgFMGffS+aGFwi66Z17wkRnxs9K4LQr8W0c4O+TtofmiSlEndiYNQsYqDjcK7RfgR+TeKmaf"
    b"QSm1xQY0A84oX9gDNXDGxbB86b5zs3P1PAiYR1EeXJSIVTGMW3Ih4vBQxS10e62GJzYXcj9xm4JhSSvnfJcSjyXxvYg4o0T3Fqwa"
    b"BFbxrEW6p08UfmESE2180RK5Qi8VfVzNpJizg4AZdi4sc1+6+fYKGB38u75ycX3lLsbwC8ubfzzbXr208fkt6ALjbJ+/zzeFCDKd"
    b"cPmEWm447PWICNFBWIgGhPDmAtiWgbf0mV9mg6dhSbKH9rkJTLL8W3V8ltgVq6SzlkwunCjGXv3E9uwOADMDbcSfxhxENNIqaQUj"
    b"S4NKOENaEN5ycpaFAEQCs+xTYgGff2zn0i5HEkf/GI4ouq0qVH07g/8umr+1MwCMcu4c6eOuECFGU7I0/Jbh+hoWqhVbJXsaoDyv"
    b"aOByC9COF8JldkBTAYp1wYgCfznFd+v8d0/So6pt+FHOImGAjjW/wJb4mIxKQwn/bsvR8IyQzZzGwMRdanwz6isqmNARHPk6mOFj"
    b"3pXGjDT+PERZRORLT0OffxwpJKfJh5JYyZYY59OquRt3Op9/tP7g4+7ls6knaw2rojeOSOsF1unNnpdpGUSvsmBquDiMJ37BIy/Q"
    b"9BlF2hazkWahiAyb2IfB1wOZBYPsEfgddebvpPGs3tBSzPXJqITxgtD0XEk2y+bQkUBb0xF4bo/hnpsyfCs6e9XlEoPA/aW80cLY"
    b"0Tv1cbcq+QBOQS/OjoO2eDKF04pX/mr0Xdy2USSfqvAn2mgkI8Ox3VC2V45etqSQnUTtx9jkauQXZDh2fYRW8DkoQ1EAbrFH5DMj"
    b"w+IRBCAqiOcPqtKPDnsXMCxoKWMLhLHsl2XxRQJc9o16Wtmm02Av2dMfjqH0fWVMc2DhG6GkC8wl3vX47yqneUCIAxRsy1b9h555"
    b"tpug9Xp2kvqEhnnmzKczu4uP6Umn9hR3b2XW8Zc0/8Den6eji8H2RM0ePpbI9l7T5GIhJBFw5ePc5FEA2/EBjcI5+ThscdXkISHb"
    b"kJETlh3jb0z2v9H/8vg/i+sHGQCHxo6kJUVir8mBMa0Z1VFef+1gqU+d+te+6V1an4K3L5szVZ00oR5iXb9w+xSwPPH/9lBxuXkC"
    b"Lhs3K9VBTcszjPF8ThAeJBNJInvQFp0riV46eI52+lIHdchHH7EdN6s4pEELTZvWMdQAwFFT7Lzi6674c0SpSPX9+/9bZJrZZJoa"
    b"NvgL4ze3xTtDKVNgOe9A096N65UsT+K+4f4agV7AJzfpebGggP1vATDPQKXz81kWm0TexWYEBRiOtMpvZ5u62dIbbL4Ds7Qyl/FE"
    b"m/0PTeRDaMBlLcSBEwKLiKrSsFy67USTxYz/BiMSfH4="
)
_EMBED['xg'] = ('星光影库-TVBox.py',
    b"eNrtfWt33MaR6Pf5FTiSKADUcB4UJVtjjXRpmZZ1JVmyRDnJHY3ngDMgCXNmAAMYPixyj3Zj2ZJt+ZE4Xj90nWTXj2wS23Jyk8iS"
    b"ZZ+zPyXhkNKn7E+4VdUNoBvoGY5s5ew591ytNwM0uqurqqurqqurm7u1ifEJrem2nO5CReuF8xOPYklut7b13i/7V671737Vv/1z"
    b"zVhdWlvquMuOXWi6HVP76+V3tNlnH3dXtaL2pNtdOO1o3lq46Ha1wHNatg/tm1Zotd0FraIV7VWv7fp2UfOsBVszWvBlYlyzwtAP"
    b"TE1r2aHltLEedVA83Os5rSNFAOG1rbU5q7kEiDWhoxd6lr+kWV23u9Zxe4HW89vaxBGt7Tattub57uqaZniWb7Xbdlvzre6CHeS1"
    b"f5osrZq5nNPxXD/Ung/cbvTs29FT6HSS50XftpAbUQH00nbmCgA4sHPzvtsBbnWbPd+3u2Fhvhf2fDvQeN1ZanzWddszq3azF7p+"
    b"XluxnJC1WwxDrxDY/rLtRw0etwL7qdnZs+fsF3p2ED5ldVttGxrNRljgx/PUJJfgTXUDBnQOIBQY0yOg59kQ5B6fPj+jVTUd+w0q"
    b"xaI0hnruxOnjjXQVpwMjFBTCTmuu4PoLei53YRq+G/pp90Wn3baKBwolzfiR0225K4H29KxWLhVKj2lQcHDqMW314JSpTXte2/6R"
    b"PXfSCYsH9j9S2H9Q03Ma/dONk0/Nnj6V19rOkq0dt5tLrqkdWwQy7GJ5f7lQwv/Tzlvzlu/wtroJGDQuHPvhSKj6jhBD3HrNiWbb"
    b"7bUmWr6zbBcnCwcKk6UYuxLiNvXooYOF8sGSNtO2m6HvdovlRwv7oeLUxNzUI49OHSpDPRl/qYtji1a3a7eLXnNpqeGGi7bfaC4y"
    b"Cp85+Y+nkObPfxuRuQvHGtNnT4jS5jUnLM8p9JqFJvRSJMwIMT33zMl0Zfow4TULREa2Re7s9HGU5cmp3OyJ0zNnLszCS/lAbubH"
    b"Z6effqLx+IUnjs9g0aHcqRPnZxuzs6ewckkb1w6WcmdPTf8kKpoq5XLPnnhi5kzjHMLzabp4Tts2fP1iweh4U+udpeX1MFiHybQ+"
    b"315et5ad9ZXO8npnanl9xZ7rrPud5bn1jrcA/2/D/0xCXSdw10NvfX5q2dyj5xHqCTN3/qnpczOZboiZPiP8KFBuHK0QjReBUxeR"
    b"8KBYK00csiZenJ74X/V9657Vvci4ovhqQuuLR2vP7bqoHz5yMaiPm0dR4o4piEt3YkhwoBUMSrZVpvdMs7M/ekLRrnZ0bx1w81Za"
    b"QEAQrLh+y6yKbS9NbWDr3LHp2fPQuEZsMXTSYMBB/b9++cbvte13/gQmCl/5k5nn9cJlVunnt7X+tc/uf/gyr3Tvs5fhPalndUH7"
    b"s6qv39L6r/5m65vf4St/iusFi+4K7/ZjbfvON/eu3SaI7Cmu1nKbHNh1bfv2b/t3f7F97RWqGL9A3Xoud3zm6XMzRBh2tXn3BnX6"
    b"7g1EDqtf/Wrrp1fo6bO3+1/fwaetf/n99rtv09NPX936lw/o66tfbt/9LbW99hlvAfC236EW/U9eobbJ/ISyl392//3/IChX39u8"
    b"fY2e/vmtrcvvUosv/ty//Tk9vfFy/80/4NP9X/5x8+u3ZCLw5cYvN2/f3v7sMtV+8+N7/069b33+6ea3v9KBRBDuaU7hx5/df59G"
    b"4P6n72/d+pK1uLn19bcE6Ns3+h/epbb/+snWjd+zPv+Dl9177avo6x9/QU+Ctul/+5fo40tvQi/9q0TZvU++237z8+1r71NH12/2"
    b"b3/KANzktTe/e2n77r9uvcswefVXW699B62pzrd/ZHA2b38QEdE4PX0W6LiUYxruab2iCSRt3vocoPJ36cuxRadrqSrLZf3rb9z7"
    b"8nOxLMdH6kr/xs1UXUU3T53E94Sz/Ekqm/0RtYl5zp+EMtbnhfNYlowIf5LK/udZfE/Gij9JZSfPUf/xKPInoYz1d/xxLEvGmD9J"
    b"ZU8SrGj04yep7IkZoiUWB/4klLH+TsxSO1FYkpf0lxlihiRMyYv8hUNnohELHH+SymafYpjfjKm5GVNzU8D03AUskwT1fLYoeZG/"
    b"cFGdpr5F+U5e0l+mCbok/+n5kPme28jlci17XmuExrLV7tlmhZkvGxzjrqbrmjOv0QfNAU/G7dqa3Q5sLQh9Xr8Aj45nmBEcXBYY"
    b"zcVedymvda1OBLDD7EdgW35zES1xoGv7qAL8+Hp1lwE2DqzbLsCZWpsiHo1e1w6almcbncKC7/Y8o2yaiFqHoaPrUfdxRZGaADqP"
    b"CaQSaKrv1bWuG2oOLHoqsUriHQZxO0S6NwcY791tXGztMx8DBNtWZ65laZ0KoOobTjcU0TLzWmCqmq9y6zg/PfFkfWdAea18UAA2"
    b"7/qaldfmEF/D0Pe+0HNDBKHvAoMEhmvv7v2H8H2Xvou9W54bSAXducCjFlpk7qR/UKPNIB7mEBfY6xH+anVY8726aSYMQyKDgm/D"
    b"Yq9pG4ihNHJBNDDw3elmRiVmz+Hac0fq40cYevlktCRgce2Lwb64ZjzigZkRxjUQN6nPtBjCkJKfMqjH1NgKIleK+nA6CwYsMmGg"
    b"nBftqr6yf2pS573hCpckDx5iuUOZg/eMyOl6VAO+AiGWHwYrTrho6MWiLjCcAeV+NU4iKIhlmhaAyfoPhQXrg+zo6bUh/5YGHPP4"
    b"udiBrT1XrCO/oxVnXovpUbQrhkWvuAJTBUeIXhBJZI7QjtOMqHM2YgVpqEJ/LcGtCz3Mt12LDxISVGKQ7NWm7YXaDP04bncIX7va"
    b"4apWGlrhCKw5SpNTsHwbH9f2Z6uOFcrzx3VtTDO6WlGsag6AMamCUZo/rYAxKbGGqp1MVYsF2/YabWvObhu2x9lFqrSqnCJxWW3P"
    b"7vW6MMWgNXLy0oZZWLBDQ0cYMLmTeUSCAx73/X97mzEJRwlFmkYr3RwLdTPmBNW1ui2SeEn31y4G47WLrUJ9Hz6cPH28Dr8XETPE"
    b"gK+uhMFnpOljgVYbC+qMJ1QRu5C4hsWxJfJtS5IoJjoKU4AIUskg2eBvkS9J5FIDNMhX/rx55109Hhrf7sBiynBCu8P7nXNC1HW1"
    b"etQffmMsQwUlTm6sWrA8z+62DLSxWLPGatUTzibtg6br24MA6H997woKLDKMAWLV62YuU3X77tvbH76np6Bby9ZcG+BzK9v/9sq9"
    b"X3+iy3Kq/edfNL3wvAvaHSHGfKCIW4OHEQ0MHXI03V6YcCOwbZzbAXSX2DlyAFA/gSDMO92W1W6jiQCN6DTbNlmKZhsWndVd5DTQ"
    b"knKiafktet0F4nXxfH386OEib4FmRUCAsHdaKAmit6JTYNO3A7fnN+0Jp6WT/Cvq4KcYUuiEbVsNiz4NhBL3xKvFELlEIorQEh9Z"
    b"H/CCZeiwANcqkglvut3Q6fbsxC5DlYLVahnQREBWVKpUYC2gbGJgtQD6tRUYKjqgEiNDr9UFRAfrXgE0H2iBMCdwumDfuuAvYB2M"
    b"eAWhuVPjtOk+DIYXRWFf4De5+7gv7T4qSaZJENsTBbl8UglGRiD2WZz2M77v+mqopUIpGYMQfCa1aDRBOYV2a8IKBX7yQoQyGP2k"
    b"EjonGPsudJbwhz2D1vDojTqvVcqH6tDn2E8mxjoTY63ZsacqY6crY+dRzZOSJhS5RzPauKqwhDkdqZJLUmUd5koFxVb2OJmpqTDB"
    b"Tn0ClQFfVDyDbhdcfy3tvuqo6akJanxVQ7fXDbFduiEJdkWrrZLaWcWpRYKHWjAR0tU8rndMsmWr9RQI0s0V7moq+mYaPt0xE7EK"
    b"k5o0/Yy/8JU/pb57ThM73HFJlO6SK3MlaxNNXwVDG/o9W2i+ISl8GOrYZ3P9kEwUzOG5tWjpiDHvKs1p9i02W3NrBJ3TnqhiaFAg"
    b"UEv2WpUviVYrmjGxGlusvIYvkh202wnImGWjAY2qq8EG9ghgSkgQ4scZV2dcL4sQ2XOqs8gEywsb6CZi6rILShgL5KV4LZlXOlRp"
    b"0LwCeA5Clj/xuQUf6Sn9mcsPrlugCr7VzVQV5sPg1IjcmVVeZSOZKYhjHbDerU38sH/iFiBAU24Wtp3uUqDBBMcdPjcErdHSQlf7"
    b"p3KpdPLxYqB5to82sGs3UWEVoJaNO5C0q+j12u1Ae/zUmWMnyWNs8d1FzcWtvLPT56ZPnZo5pQVuc8kGTw2n+YoPohsgFNyiay4B"
    b"LKDY9Vu4uxe4mgWAugtgk3GPE4CAfrCtjraA7WEyLiy218BlX0UA0L7bWnFa4WIhl7twfqZx9tyZH/8EZsgszLIcw6qqTR44qB0+"
    b"DG1yT81MP9GIig9O8dIYS9ohIRCNs2fO0SbJo4cm9+dyjdMnTmOU/pK+7LRst7g60bFC3w2WKILZWaJ4OvvU8aaoDH6EsklUu3oY"
    b"SAFa9vGFntMkG0PNXAEU7pdgIf3GpdB3QE/4yVp2FCBXJ+bby/gZf6SGEysd+oA/Anr2AsN5Qd/INWZ+PJvQi7RVtCzZeUZiRSQb"
    b"y6aWU2VyMARZUJHYkmdEV7LsyHPKKxI/0gCRA5Usb/KM+IrMkjyjvJJhSRoqsqIi8YcIthWluKEl07wBAnP2zBmUp+yut9GxVhsr"
    b"rr9k+0E1ljxaoTZAMKexVbzRXqDZC957Y/bMyZmnccPg0gZ/aZyfeQa9uFI9B4/nnp05B28YRYxeG1zOE2inYBYmAZzADgJDiBfB"
    b"BCPjxdAAyrACUIgwk4VnFKuUo1TRxnvhPLQBJWEkjldQAJMXhA27uwwVn7RAlcffWFcF7AgXKurglu/O2SwKtAh0ANs4zovQpOU0"
    b"QyMqZqU1/RxqILAaYLzm1kDVVEsTJT0b9/BpsU1MoCWZ2EV1MU+pD2CQq8ajeW2yZOa5Iqqibhnm9buwKpMcOJWHXaSAJwYQCrxL"
    b"tizEtYbdDSdIi/J1geDF8lHoVDIxxqjbVFRNqkdm3cf4V9gLGk23ZaOFnyyVhoMbgGLb7i6EixlfntzYcM1Dh31QU/wcE1cIvLYD"
    b"Hx/TTRDmKDwCor9i+4YMl8sGIZdnvcTfYTELa9nUYPiFZtsNbGPEeFYpL4S759o4XUSpyFOU+IHFb6wFqwOKrAgh3FGFrww4TR1Q"
    b"SZ8keZmB5eF3A0YXxfdgag3oWw64VCfO0GrLkJomLJ/rzQOaSITl+9aaMBgUSSBHpQDG3G/wgTXKZFIfSXUGcAr2aogrmKaZ5jnx"
    b"yIAqPEaRHsZkCMVxAd8J6CcnWBoVeYbzHQ42kixMA4xGd5G9cIZjQTI0g6Vk3lnFKRHHcOA9G1qAQgWrxYhuPNC4UHZWWSjQgEUF"
    b"hvvS4KQwchbcMKIAvNjbALYoBBw4TTEgrXEWnTxDnYrFOQ76OXSbbrsBDh+qfpR7rFwsF0DrUhUctra70OiAvFsLsHy22/N5bdzy"
    b"FwJBUjDVIanfchvorVFdcUsEXgsNyhQz2FQQWxyfmR3WgIyP0IIXM3SQBQ23217LRkepRsGzwM3kuuoo6SpSYEXQYD5TWvyZVSnC"
    b"eJbN2kS5Lg0WzntmzEmGsIcIaIGAZiQAW6XiIYhOANOpYdP0nSpNqfTkkDANZwpMSDaD0mgA1iJHRoxeyCPI4DPmsl5AB6j5LFqb"
    b"ZHpRaca+RLYlqdcUzUmaewREYaHzMSDuYQybSSkDTB8ZdjjJ6ElRg+GFNVhXgN/3Rzo95gdKk0PHnDa5gOXdFsZn/dBhTkme83oC"
    b"l9OyM8ZdFHDxyUNhtgvclHFzgv4X5JmQkCz6ObWfkvVRaH+1qol7sNHzZMa/sbIOCdHDRcQyM5+BTv5xjiI1cyxmEBOb9YPmBvcB"
    b"LrohcIpBHdSnuouE5bQUTdHHOjpSVQ20PNi+HXhuF8zfVPmgOaQeGxRDP8Y9LDYuee6CaONF5oFQfw8C5xRz8gBQSR/QLmkWGNkq"
    b"KbFkPOs4XYMkM2aemRtCO7gvyLWIpzSy4Neo2qTxn8VZlk8mYLy6JfEFhRT5mdIC3hwGerqJyo9xOIhZLAs/R3XQFN5htMhh5CNm"
    b"iBOZDd8odMfjhjtdyPQJLnT7tHIagHoAgYpYVVeGaRqqlYxr1I0QayFlAzWGrJoQCO1VoWFyPbvLDROnPupjVEs03FNT+GEGc8SA"
    b"aGxKEhZ5ZGr3bJiLlnXTvq+r9r1Y47ngyM3TTmA8NvtwCC5txHVWFh2MsLkB7ttjBYzMwYrOgHamdjiO3KXY2gtr0AbRpQgH7n13"
    b"wGcQffLI2BMWKBDYyT4tJQkyI6lKldUZLCPxogOpktcdU6VD6RVOLN4r80BqgaKO4vJDuV4kyOKSkTyOnp9iZYqNWIGxUTHhxe6B"
    b"fwXP9QxoAI6iHfTaoWFmZCoZlSxF/6gRGDgKEQPiD4l/R7Io+nfCOkxaIQ/0pkZdLatWzNJ0erCV8/daMGfEYuRldLQRwRewNG8b"
    b"FD6Pwm8LbXcODBsP3FERpidpYiRPWutHET8nILzlgJyYQYCJRpVisTz5CB0hKVcYb3l7fuSmYbVaII1BTVir4GSjIzO4yMcxMpLA"
    b"eF4TguT7MJcu5WCnZy5NBn85DohKp3cMQ4/Rw2QC6BQGjS09U/ErpvPPnFfsESs36nm/hZZld9xug0VCA5VTlgRJGYYGDBJIWRVb"
    b"E5MawBB7GbcollZw4Vq9pHtuu90A5xA+w0qgopUK+zcUyX/iP4YIE0WWh5YSqCSUCz0/yIgi2+T00ljcXO8fLW3KAY9lbLEXttyV"
    b"rsI5TImhaoYNt/PxqlPNQwqHMzYQBxqgLqTsISvAFaA0I8XEJfw+KG9pCMuSAD0GCUBzJgZjyV6jdKtV0nCGXHNcmzx4YGpq/4FH"
    b"DpZNba9WWp3n/8wU7PM1AFTnLk7KGqEV57VM7Yh2MBXdjaIPaIe64AAjP/y4gSnG++N0uaC4XBwLCmMBYY1cySMlecHDAkh8GUgO"
    b"dBxCYifuDPbD2U7WA2aOEzYaynhNwHYRohGUvvWayuIXlpTFDb5lPuBLwwrTeSX0Dbc1QRlkNizYVzS1qo0VudaiS8EjRc/4ZWDP"
    b"bWuNbfPI5aG7ZHcD9iVmIrKQW2AWX63q+mBeRlEfMKEXpk0FV6UKjQvHTAWL5TrPnByWDNTzcGVVICwZfg8eSfrBO+ATdLiUAfsf"
    b"aJ+dZscOF92WGKgCanqWOfKeVpbUIZtcI1CagImCKz2vZYHDeEm/ALpxYnoBnFywMD0LzyKw9edMlx1Nxr3HhRcdL4+0tKGRvmFm"
    b"U+4TYnG2MpGR9hxQTBPniR8TxIhPEH3z7Xnbt316S3l5KTQvTCdongLfoWct0O72i4sTx57Ov7j42AvVUuGQviE5Ywx6yh0H/5CV"
    b"k4fI66SXqIB+qlnEPmlrJs6ox91GDMLQb2LS+OkLYc6IHSk2PhOAo0yzjMz4gUf5/cO2f/hvZomAbUXUcfUGZSNt7WE9mwsPMlV8"
    b"Rf1NJ931AYEcqh7CZE4FLh9AyAcwIp5u35Mfo9H+sIgQvKx4ZsH6KWxgtqc4v+bc1lp6lsWTKjON2KShzA7PaztNC9EoIkzgASBc"
    b"pKMeeW28OJ7JWZBCXgoIjzUXMW04rF6YfRIGeOMfP416zZ2lH5nGhhuT5aqULNvqdbzAQM6ZSing2km5N4xDS2NgquYJ4SbY1uEj"
    b"zkFGFveHmaLo1gdBYKIE7pQL1HVX0LvAjFPKNpUWrYJXw/L/VzC0Jzk0h7XoGLeSnKRy4jiiL5v4NpVMvFp0igbOKgE1mFdCerHK"
    b"r5JWYBnpoNswIlWKCoFuY9in6fGFGXpikOJvqRAfd/1U2fIsRrvABSKFKsoNNB0QToo8SomBgzxL1SAqA0/D3c5BDB7m1AC9lK1o"
    b"hE5LEC5c15Pr3mDHPKAaLvHxJHlm2GmxgkS0Bo45NB+kE3+o56YFoK9scT8R3wOuXFNnDubdHgbI+ZGHWj0vHHuIyMY8R6Q1ulog"
    b"Pv+QgoX/qG5VyATGgmSj9+LFYjYrJ4KfPUEwODgRnSQg8NKnJYdC6nqvSSdH6FqCKH+IavNcZMrm1FOBUmBGlDNuIKA8ISfE/Mjf"
    b"F3OzqQ1LvIWVaJV1XK9V9idzg/z/4W0YMnKz6DxaE+boC0vCeNKShg8nQ9Jbod3KIKAAWiWzag4q9B+tQlUtEmvqhLH6YCsncisA"
    b"jrzBAdVQi8IvUnBEnK9K3YkVhSCZ5TnMmuMOArvEIx+ZPtIxbBD5KLJdBXZ9Rz5aUglDYgEUdqOLsiUttwSukvLLXAPCrgzR1SCS"
    b"60WsbnxZSCI7aIFjtiXeDFBJ6pXmH/tfnDFFYuzRRiOsshBUfGaCMVAb18qlUsncISSmgdsDo8iSrmk49Wg8sYA/bowAJbtUihYP"
    b"lYhdG2y4BE+GiGAH1+j2JRbNwCcWzkhO4FFNcWuQNnKxUKXKmdRFYRqJL/u0QxhjZm2zazUqFqbJitVeys4SVi0P1gQW/SUdV39e"
    b"uFgt4UzvOGGVwtioXtKOZnwqDH7ItONv1n0Tlad0qoxTTt3BjJlEJs0nR6fwFSNQ6KXjDjdho5xLeNghowfnxRNV/49NL4/AXTj2"
    b"OFpwkMoBQHpNz3eFVswVKiuifC7bq1OwmJ0bNjByl5617E6xo55fHQv2zvtVr7mXTT98Z1KFT17L8RvzVKqrpp6+F8xA066W9jYQ"
    b"LKiAvXRytXoASvBURxX3vRq4716xgmae3tDlwDclRNzxwQH3/Lx0s1gBj+PbBiBpKj/weURTgfsFsiXFhYTkTNJy40H0RVVWGgND"
    b"3nQmBxkvnPmjZcxArYJHeVhRygndOe4ddZb1XqOsMYULO+fb1lJmV9UhH3BAk+zJQifM08aeYsd1oKcTH6/lrHCks7niPzzvxrNF"
    b"2ZCRAlSovgbGrqP9/RYeBONaCTe7dzIXkq8H8wdWUdGUYnpTsUEa+XnD1dsOqk5KQkrwpwNi6ItE92tFvp5EJZ9DeMJwMPOUhwVV"
    b"JwQHgKaoyNaN3/bfvtt/67o+mJXE9opiHAa3YEZUakOqCVVNI7KwQ9rTOfhKzDd2LJ4yBNWNshkbbZ5AEaDqPFAaZYqQCpa2ccTz"
    b"erGhxk0unPNZY02aaZ6LLdexUqT+oVq6VPWUZbDygnEje5hX2ziFQeH31KEziAJTjChGaxLbNWZU9BQH17AexbiAGXQwFH7x+Cy+"
    b"NiKxqDEmYbnkE+YGykPUMlIKeuDZdqvnNXhAFiNhQqxLPoKoZMgzJ/M7WfKEI/wyPiVHwLL+N7JiYye3nqwgx2ZEc/ggWpVwUuxV"
    b"OC3owQnX9IwvzgMrKi9c9j0FU4Rt+CF3FgTPBG6ilTz49/iRp23HBjgaMNwa1k3lmj6rIpK8sRE3aGKih3Iwy3AW1trINNrND3E2"
    b"W3iRw/N2k85WRgc6F/FSDIrpTZUn83RQMtqeaLrukmOz054YcXd8u5WB/rzlR/ICq3al9uFKJ3tuSOUWkVOAg6A/Fl1nAZ5plS/k"
    b"mwUeiSqwm0OSPC/Ao8ARVmTf7uggJd3qKlekuaRuwge3ph+jrlkC99KgABgKyMAjFixp8KFEj/nlwbG1AeF9GqN7qdhx1PFfb/xG"
    b"uqZY2Kdwgmcx0fVJ1+9YwlZgFsic67YNhTuClU3hGEXH6vasNgE9tmg3lwbgxEKacSvcBOdbFhwJUKBhnCMwYiCcNtnTgfBof32k"
    b"QDhWTlL9MGfBJq/6ko5rF6Z38Sw/vXHHqcuOauM1bOCGNqMAqpA9RaQE8kY+nlznoJma9o01yjuOXxjYtSTniminQ6CMAYWwQ7ch"
    b"PKiLm/k3EPCEVsaD9mWzPjBknBCcTroloqOYRy2XDdHAJ1SHxGbMd+b81Le/utP/6DUswWQBstkK8nRSEGgbGQf1/pXf3P/pb3TO"
    b"Q7DzdWAM/7jASxcYUxcQZ3axaF0RTIpRo/suBMz6N272X7/9UDGzeKnFMLMQM7oPdChidO+BiNjX/2fzzt2HgxhJ5rDO59bErrfe"
    b"+Fn/9psP3PX9O+/d++JjoWv0OujL1o3L9757u3/lE9RU0ffocofhoT8O4d6XL/Wvvhy3ZTdBbKQZKgalMfmWDDgTxko098kPI0GG"
    b"Mv60oUjgyWeSeRjMPKqiTO4nfZKVH1OYggY0K2lXiPUQ7VxlPCUxFk9F7N4MvOSFheP5xb+ZWPwlFneo8Bsx2GUjzJWCZUmtcrBU"
    b"N4U0o+hyGFldhxRuWYj0dpSCJJ3oo9AVHqcBnUJHieMr1J7AsWJXpXkLbM0pHkwI2R1SIe1eCdu1ITtowB9kX5AV8tBEZqt3B5Y2"
    b"rVD8mmydiTYHPlRUW4w7DQQ8JGMArqLPr0pjGPMDYSSGcniZqo7cIwMMBdA13b5TF3YqYDJl+yRlJ3eJRQ9CI4EgIvGpLhm7bIf8"
    b"xh6xQywauUM0k8mtMtgrPtbTgywKdAqDObyqyMycPMSoAF0MIwlvkEivwWru0+gudTyxpBWL9GJm5B1T7uGRBSMlkHS8jJYhVIPB"
    b"GScwFdacvShmrMeSqBhgeqOrl3gRzlyKRcE7AsjqTH5gsRIdf5RVAKImTnnm7ckTnnwAup8D531VL+sPZ67j/eZMVHB/LnPwn8cf"
    b"sZY6PWMIa8oCW/Bwf8SDUkJ/rb4hbhvCYtJ1KSsYN5Frshe0ynY5JA0i48RPDMf3AymvMQCKiGaHXaqoWF86cRRvVXGFg9VdMyIA"
    b"8QE2QjCUpr8iRkjEKWBLE4fYAIYApJ0VUKu8dMLz/08c9cRh2yvyxHFa4jl3RTy9BVgYCBasas9r2+norkOHFmrwUx+8KYfjv8w2"
    b"4qCiDGA5MqfLokUTsFlW5XgoA/lChJnNBEYxQTYHOhrQakMMlbI2jD3LjsJpUKT+sL+BMxYUMWyg2AhCOMOzgjix1AXnFj/2g0UD"
    b"tEt8I9gyOjziLWBJAbv3Sx8Q3qEq/Kgac1Y/3frplfu//tPWtZ9v3rre/+by1tV3+3/5w+at17Y++vMwIJgd3sA/bkNe85tvbX98"
    b"e8fqGNjC2n/49da1b/tXb9777n1YAWxfe+Xv37x+77t3+h9+tHX93zZvXd689dvtOz/f+ujGnq7btYWgU3RHrD74vsjFMrtj2mD3"
    b"g14q5SdLpY2j5uHiYjm+IXTI6XDeBb/JWnV/DR+6rL7M4EL3Hh752+VXjxq15/52+bXDRv1SOX+wtGHCy1G8DdfgV1NfNDOoicgM"
    b"up4ahj2RVqeZZY0h4uP5rmf74Vp1l7tQoYuid10M9nFpkC7XzGJC15IKsDKtAJICvp7ZBs1ynCGuvOkwCRzDt+EDz/6wxvYXlzfv"
    b"vBYPfRl4ffSwl5aIciQS3igSwfveWSKw4g4S0QFtQ6Na3YW1fYcChrs0mZ3jAwZBfd9ShN9QBqYx2frmnXv//Pr99/7U/+LrWuXv"
    b"33xQP1wM8A8JLQh8mnoQNlnN0PWD4YyKPHuqOpASg35BYV5k6Q30yq+7RE9A37x1B/AHpPHOcQYsl9pXwzZ45mhqsqQcTfypVabK"
    b"j2LQQf/r5U95WJJMlMv2RAarWxZ9St+zCI94rduBUklx9X5K82L/+SGaNKs1BTXI0g+TBH+WjZgZIJRJ9i1lgt1WTQZPh163bvx+"
    b"+3fvb/3qlXtf3Pzb5dfZNdD3/vTS1u23/nb5Oqno90B1Q+HmrVfZTdJQyDQ2qPF7X/4C/mMaW2W+oMOExW2nKxBAbwZDNUMBfRyJ"
    b"ADAnW//71/2rL2/e/t39V15HM3PjWv/NL7d+9vn2By+xC87//s3V/scf9K+/Ckau//FXW7+4+vdvrg03P4OIUWNDA0no7Nmzh28x"
    b"UFJi7LUTQWZuB2LE1uXBrdPMJZ+G85NcGs7VhIHPu3OpaLDnuu2dbwjkTjR6xlN5mmMctLiIpQBtnOVJaxSFAHb43vK5GfWWDv0J"
    b"K1NKMVV5ip0R/URvpSXd95JLLXDgI/vrV4N7ZEc5aDUUQYmyNqM/TSJtWwGPa8jW6FA8k3PbcwIAFEg78pQuSpl5QiHby5EzSVuY"
    b"E1dNJcRldrladK6jARXxbxqSK28gOgVY0QYGZqZEZxekv7k26nE4JRLKPHJGfnTiFpGpirdeMeG1KB8qtXQAdEHO0FLizhviTlkS"
    b"6QWu7alzjqAFNmxlTkgN3RVk0KBtfBuCIhVq9N0+JXJEb5wNjRTmsaJpZhVjiiUgGfYqrMySNkii3e11bB/PxeDa2G4Z1AGFR4Rb"
    b"jPF6RFIimVQdpcDhVIFe5J1r/CsULGWwf+X69vt3BmUM9j++1b/yGq+jmrOAuiIUgETHfNHHAgONz2f/vvXRWyausKj7nTaZdFjC"
    b"wPqFqf89Y8E6/Le+nk3RpkmlSKlSqo6mjZcKZwYSh8T2aAi8oFbZXyrVFboI28Z/emEs4DhF/+nD6QGkpb//IekM26tRglOdPbJ0"
    b"i3pEW24ob8da9z98eTe/2IJxlrQ5oWvmmajR5TzghOzmNoh9zK6qCbpgeSINN1IufZzxLOQpD0+mj5waRa5zdIF2XX1URZ25J2wd"
    b"syueU9vAbWsBYyYYGPCehBfpksAokJGKzEN5gcI6hr5HRxe0lF7uYDusxW+526On7uYjGHQDiE57XeiEmAMDjn5g8zBi5Chi0hBl"
    b"AcBb5jzsxoYUywpkXNaFEAU/9kFxJUpW4a41vRNhsVMu/SWZnpBmxEwvg1DOQihnrOe8kzSYzDaYzDaIhIi12Z9tsz/Thqs51mIq"
    b"22Iq0yIK16y0HuI4CDs+zUW7ER8tSVRESnVR8t7g4yUowrS1EMP7nkdMpEySfPqWQnbyJE+/k/x3P/+dqg/Jb9tpvsuUcaznVeFA"
    b"CcEYYJz1ODzfMR3GDhRuwm6wOS+uVZjJWvWAbXZLs8Loz2DT36JWm/yh6iY5qKE87reTnXxoM//B+Yh2rlQXrA57jS2PirXJAm5p"
    b"4Km9H06H+g5NiTJTdcARJkstniiKkzHRXxvOD5sOypzepAPScZOKzF5aJ7HlXBAKDSIvnTa+1QIgVMaLU5aia1LSd7te4txk2Md3"
    b"XlUSQjLbCewm0AojTbH9gDerVLTk0kLGgviqFUULvO2uwv8AYiU6NWojSgMnKWmBZIjZX42opm/NoYOI8Z9ZUKhrajeysqbaktQJ"
    b"UjasncjchLfiBgMnd3gm9gN6Rg/qFfHsv1SDjGodQYON7NOre+YmPp+Y7eGKRe3MjazohTufYXzZFdLRoV3f6mQzA9k1TckOGoZE"
    b"1zIXAwn3WEmrtICcNvESjjh1PkmOH+G+quiSD/UVV8kVLQ/hlirVjSHJDTyDrjIa5Wqg/wscG3Gx"
)
_EMBED['wp'] = ('免扫云盘.py',
    b"eNrsvWtfW8e1MP6eT7EftY2lGHQBTGwakuM4bpvTXHxip+05mOonJGEUhES1JQNx+f8gDjbYYIjju3F8N44dLs7FxmDMi+ebNOwt"
    b"8apf4VmX2XvPvknCcdL2/Jtfa7Rnz14zs2bNus2aNb/4P5GSWoh0Z3KRdO6oMjBc7M3nWhp+oTS92qQk86lM7ki7Uir2NO3GkoZA"
    b"INBQXv+8fPVSZeyKNjsRHhhW/jZ6Tom9ppQfXuay8uTE359NlNe+0L/8TJv5tDw+r5SvL2iT8+Ynf3822dBQOf5Yu3qqcnNK6VDK"
    b"Z77Sxh5H9Ln7+Ee7cwX+F9G/ntcXpiKbq1Pa8kykcvmMfuHziLbxUL90I1I59UibfgI1V8oTjyOx5paINn0T/gd/vtUm1iL61Elt"
    b"+mJEm5nSL12PlCcela8+i1Tmx6Hjkcrj2/CnofzpU+6CNnFSn74F3YeS8txpbeJE+RFA+P6Jfuru359d1Wfnyt/d2lwZ1b++Cb+1"
    b"8ftbx+9D7b8/m6IxzlXmz+o3Tmor96BQm52GTxo+2qdU5m/rX85q44/K5+7Dx5tr6/ACyvWzC/q559rMg8r3y/rFG1uXoc50+fKa"
    b"NrUBH5evfrf1xXNA3+bKGeXjREEpX/lM6ekJhhSAUTn5HWAO2oXxKpurOAv8LX/1w+inDQ3/efCD95Xy6kblyZJ24rL+7XmAtQWV"
    b"1he3Tk5Bq/rUp5WNyziaazfFdHFlwNvMEoG/0nCsQVECfenhQLsSkGc70Igvcon+tPWGy4rDA1jWQg+JgQy+D0cGhiMOYuHaajpR"
    b"SPYmurP4TYyK/lLKJPsOUrlZ1pPJFtMFWzX4KnckbStKDxXhN3YZHvrzKeobtQPPpWQ8mc/3ZWyFfyklCn0e5UxNVnl3txpXM6mO"
    b"oaGhXyv4UMz3pXP4aHwBE7Gd6j0JFfsaiBkFiWQynXWXxIu9hXQihS/2tAXgxUjDSENl6Tv90hmcniYFhwm/AgFYO4xb/f5N7dkM"
    b"kBgMGUs/2seksbnyBdHqVR41voJhauOnHa8bCFmNXAnp7+n1yuIdLNspPozgg2I9DCRyUHESm9opQMJqo24wVKRHRTELtx5MVZbG"
    b"KksLm08nN1dWA/rEBfj+Ci6JiQsMYHNtDcn8+DosEiDIzY1r5fMEpkkxJxKaludP0S8tQQ8iDOCH0VkmuB9GP8eVw3VgODxaWCRI"
    b"6jNLmyvT2s2HRO04cnniAb45qwic3/0wOkaLbuXO5soDaKWyuKpdu0qDxIZw/a6fN5ubgtXLHeLewDrXxr/lgSANwLA318bliQvA"
    b"szFlEfgtz1GgvHB1a3QS+Agu/Q5cxNfv6nOTyD2+eK6fuYvj2+DRTEU7tkZncW0vnQck4puTJzbXT+jjt+A994BIDLrAbegrK9ri"
    b"LeYglVsPgR9tjV7XLz5G9jT3tTa3rD19rM18vrl2uzx7AuDFFO3ZqBJVYECMP5liFa6sn1/Gmk2x5t3Qpa21S0hKe9rMHuCcS6wP"
    b"aNLG6niaAMJAsgl4SQT4QDqSyg/msnlswsYoBUSJI06c2Fx9yK8FZ51ZAtxhPZReDZn+gXyhqKjDqvEzb/76WM3njN/FTH/a+N2b"
    b"UHuzmW7jsWC+4GGDkDQK/lJKl9JKQlXi9Kuhp5DvV0qFLHwdHkgU1LRiVswX041KKWf8KGTTORC44pNkPpcsFQrpXDHcUyqWCmnV"
    b"+PAQNXkgn8/uH0onS8V8oVEZTGSKjdAqLIr+gWy6mE41WH2FjqhFtaFYGG4nHkPwjeJwIpUYAC5rgv/doUMH9nKZVZsH0BIuFTPZ"
    b"cCENoIzqH+JDQ3oomR4oKvvpTyaf44YkUDDF7+dzaSqmT4yCBpgHQEyxN5wYGEjnUsEd4fCOkKOz3Qk1HVYHMikAJNo9SE9Gw+9Q"
    b"4f5CIV/gz5LZhKqKSlyC/6XSPUomlykG1XS2p1EByQEtdgQCIasK/jcA3zY4u6C2Gk2/lU4AHnpK2YP50oBvD2y1zNG+98Fb77y7"
    b"P/7RXigJBt7Lf5LJZhORXeGoEnw3kyuB4NibSxXymZQSi/1aea85Gn3tP1sO7lPeKmWyqciHv/+vWBjKdje3haPR5l8rg0dDSsDW"
    b"dyWwdwAo4I/p7t9nipFdLa+FW9qU4O9/d+i9dxuVbKYvrfw2nezLh5Q/wJzDTEVaoe19vTDEdOS118LRcMvutl3hWHPUBfe9//qv"
    b"twr5QTVdiLSFm5VDbx2MRFt3vRZrVd7Ld8MKVQ4mehKFjGgzEGo4sM9znH/M5GAtq8r7h5RYNBz9tQIFba2/VobaWkNKnZ2X+gZC"
    b"qSmZzZdSTalC5mg60hzeBSgyhhSLQhPh1t172sKxtqiyP5tOFgsw6tjucAtUbG3qbn1td+ueGNSzAbWNBYAlcrl0NjKQ7OuL54u9"
    b"6UIc1JRQw6E/VJvJj6TJhLn6pLcpmfu18ofm5pbde8WE/qE19to7H9rHY0dBSzjmiQEnzqEedOjtvR8e4i4F3k4UioCM2J5gCn61"
    b"Z/Ih4H1/eOft/R/E9//pEHZ6R7h/oHVHowJ/+47S36JKfzJqnv4W+o9204/E0QzXy3O9/oH0EfED/trpZEd4sJ9rtRwZ4K/VHq7c"
    b"yuU9Wf57NM/Q1WKhn5vn+j1YzwU03c2V+ptFL/NHjgKjQEvl5f0H0Fhis2DVF25rE6AdTVSW7unHx7dufr81egVkiT4zq81cQCvm"
    b"5bZ+YO/78Q/3H4TJ6aTxBwMf7Qs0wo9COoycHWY8WAj0FosD6pvtkQgR/OFwKXk4nMxF1EhntGlPoumTvU3/07Uz+Gb74TcHBlMd"
    b"hwd3ht4MhEKNAiJLfYTqDRTUusNh0rC2A7V8+bm2eq8G1O5EJlU6jK9tYOOHm6pABsnuDxa+GhwcPBwOvQm/oCY081f407a7Ff8A"
    b"J8M/e2LN+GfXnubQ4TDUAzh/TeZC2IfDg2bbnX8+HNjx+huH1a5Xbe1XNsa3rj6pMbKhUi6bzphDY7A2pH9V3njmD4QY2OFwbPce"
    b"Qjp0qBj5K5B8RO1NFNKH30S9oCMEcG1Qty5tgFFXJ3YS2cxwKUck81f4Dd0OSf21wS3Pr2mn7lfpbQJBQXdb9jAIABARELoaGhpQ"
    b"zPYn+tJxNa2ijAmWEh2m4BOyVgUiN3WQg6JeiF+Fe0HBAfEULg2kEsV08FjgI5A6TXuPgDYENlEpMcIVMz02FSOjKrl8kQStksil"
    b"hJ4hlVpS3pTtxn8FoZPQN8FivpjIdsQaQfEAZtvTE+9JJEHP6oiGmxsVtZgoltR4T74Aem9GLXZ0tjbvaVR2RaP4TzP+09IVskFP"
    b"mEqQ1N9gf2Ioju1m0moHtd+oDIBWBzocCJskqlFqx25RBnXVzCfpjpZmO2QVeHIpVwzy5MDcwKyJ1qpU9KnnrcXZtCKBq1Ihp6hi"
    b"puPpnAr6aRx0xKCaKabFBIOurZ88q5+5pX9/euv8nHYcjNMrW/cu6F/fBA6qTSxXlu6C/QSWhj45rfxu/963Fa4M7LZFVSqPx+EV"
    b"2zTaqRuV9XV97vrW1cfIntfmUJEXFIBNho+kYWTYg3i+T9bmuKv0mO8D9P8mkVVZCYXpU0qgDNL3nQH8N9BVhUBENSbUQBeRaLDU"
    b"SFZCvlTsiIV3AUaz2fwgzGkqU4AJVDsOFUrpkAcY6GigC7pTsr2jHuInttJu0Pb76pwioJwi6B4MgJsykNIlwwa04ZrI91mf/0Jh"
    b"xxZP1dbx9crGl2Alb66cgmkrnzinX1hQdilgXG2dvY4G7tPT2uwZfWkGppOnJ8J+MjC8QHBWnnxb2TiJVvYJsMDWywuTDXYMxFOA"
    b"vzgQZIYxgWgM4z9g/u1UWqJRQVxIrXGcXYF5spMsrMPyELyiAxc4LNhMLlEY7qB5FnSAy058TXRiAyD+WmDEXwXI45hgM4UwGWZg"
    b"5AGkHeQL3SEvhEIY8Q68CfHKHVDS0D68KIKJ0YD/vWwtBSxo4VkjNyN5OGRP45R+7W7l5APtzHVRj2dH+F5fbm/Y1vpo39soWxjn"
    b"oPrvPfAOqqEGX2JTHnQVlG8xFngkjHghf3Bg//vOT/JgD+JHrNjzp1z74O/2frgfNCWSIfVoRkFZiQmZukYQlQ2U9g0NhnkYj6OB"
    b"GI8LE5E9OnYTEd+EhYOoQ9Swv4yr5PqLJxPJXqxzbMTxvh9eZHLpOMp10zbkZWghFlbk1zCrUonVS0GmaO/3g+BEqC62pxwLfJju"
    b"SRfSBXQkGliVkdmoBPYZ7kt5VED8AXxpE7tkzo00uPuQyFXpgRsEwN2bRPbVtF8sK+weGOrADIrD2GyNXst9GMirxTh6bcR80eLu"
    b"zqeGnYzBWPDNUamXvakC6iE+vdzHq7rpEPu2AwkwzDLJBLLdCDb5ayXZix6dYgfxhIA1ycAHROt2/oztGUqNqBCSUKYOyEoRDo2Z"
    b"FTbWYR8UQnJxMTssmWsFuIfO6aFqzKMMjJLCyZ5rgVJYKPFMqpHkP+mhtsUAHQT4PYFjRD+87kdYbeV/BxJH0hGC92Y8Xuw4lgEl"
    b"ROb2rypge0dDI1bncKQ0K9wyoN7oQsDoA5aJn0ysFu5xOMTxcZ1Z5CERBr9yrKCQhTyYngS6JOGzMHoc1SDCtN7z4kYLGmuy7oG/"
    b"AiEhNbiIqyE9B0IyZXC5Q7twcY1OHjPKRi52zh222Gi8sxYENC3g1DV90B+uQKqQqxcuJZkUP9/OmrXjjRaWqLpMVs4ehZxDcw4K"
    b"tez4UeAQeVUMisHRnErjQg9Jf6bYIS9x0BQrG+e0q18qncd29GRSOxp3oDs5jptY8BuVavxD8OA1dxFKuJP4iktGrMFRI29EFVJd"
    b"n4MmyyXK5sqDyvyJrVuf417a2BxuvNGWhza3ql9e0san9fPf6Tc+3xqb1s6cADFsKLH4X7+BKEO0hXmPLGiOlOncRkmow/V7TlGn"
    b"1VsD26gHwm9opz98pJAvDQRjoUbzt2RWDCShjry6jC+pA1U0ZNuEy4RoTniyXlvDPQwxXK/F464MvBB9KF0OqTuYyPaZnWFIsDqj"
    b"QDekAqagJ70dUYOK6F8XbUJNabURRPs6M+AOgBGAFCUD9yJQGBi9U95QYs2I4yBTE1qwWUAe8nXljQ7+MuQ1cmvmgNXCuGNmwWAv"
    b"+ghR7bd/x0w7WItrp9LFRCb75kCh46N9wvX7Sk+hYyDpcA3zfz2BVxgHHcf478grjIuOY7TFEeSn0MgrBmqgovg14geRrOyO6Ctx"
    b"7BDUh39HXomTKbwLStV8odhB6xk3oNsTarLRXN34FLBbXwVZvpq2gCFTveWCZOJFHdCqSVhJkBTCJIHsH4MV1K/WlCHI+bhIImZp"
    b"ORCUdhfu7DajYe4CUQGT9/kEAGaKoh+ZgnNHpI51ZHwNsxmgVRWSKR+Mupig/pALcjortY7zB0NG8jeKQOdKH8kXhqEYBhAEQM0+"
    b"/YMGjX2kY9STdme/AqFGzy9tWx0mDdm+N8oAij73QPt8XZudrgsckqsEiR4blWhdn9oFkwzF8abesbmVKtUAzT9GQl7EUYUpeU+F"
    b"gzcZYOBjosCQ8rqyK1oP6RJX24lszW0hcTDN1hfPlRhuaNtDaHiLGQStlwVlbCeTf8S0YCw23iP+YezaFQpt+RFGHch71mbrvOWs"
    b"n96wtYBOrDuPKt/dZV2k/NXq5so3gR8jTUMOcVxdnprQAh5qNoxShdnvhL9djQo9mtTWaaIAXzlpp8FNr3ZaQuoaSKdTpQHDF0zx"
    b"NiM1zAfbhn9V+bNdbZ9mehu6fqKAMsOLR7t1E6jrqZgEXHYX1OyMdgmIEpnwIhYza5LqQDYxTB0f7s+X1G3QqUGgfwEzS8RbTJzQ"
    b"zy0BsVZur/A6AcaMIRfane+QRse/3Tq3iLQtTHAcu9Q/qLzj8OEdsLb2vf2+AoRcWT6+Nfmdfu14ZfGOtnjcodSmssbUuFebT/+d"
    b"OE1lPVEKtiFa3kBMoK6RO7WdPRY8z4Y7wzHtIw11gEllPcjaBPtjHRopxGHg8OHAiOTFUIvA9PrjiWzmaFpMb0ryUbbZZ5W95ArO"
    b"AE8hBinN3ivPXcfAqe/HtJOr2sLFyqlPYZo+xGg5JdoUxQk23OsYnSSiEGfBPnmiP/qUpn+SA7b4v8pnVzD8Z/lR5cnn2tx9rl9Z"
    b"fK7dOck+4crG5a2TU6aXOFK59VA/fRY9jwz6Mvoi9RtPys++0E58oy+sKX87cVbRJu6gV3hmCWrJpFJ9ui23vffmjVOtS0la3YvM"
    b"WE0pKpGGx9zijCPiKShwuJhWO2AGAiM1wDIV0J5BFc+OuVFQCIuNKDLTUC9qxh2o5mibU0tNZvNq2qF+GtZM3/YMMp6Il+/OloPl"
    b"JI+2FdtKXmuoiGGxH+1TtEXgVfe1pafl+WXgcEBp2t2L+tyqNvEYJTGFgIGOVtk4qc9dZ8Jj6fzovPZsFFYIG+rSGxEwNrOkzVyg"
    b"YuJwxqKBcqB0aP9vl8YV5pLlB2PlG7BqrnAA3ebK6cr6Oqg072XeUojTPuZoW1g8CkiwUnKgkFfM0Nut0StbY1/QSpoCsIoCSxF9"
    b"9ysPFHu0W/nhUvnTp/r0LX1iFuEMJAEz/RT8ERlMd+N3FJc3iUoJrNCbUwbE5uhv30L2r92Z1y+c3Fx7XB6fh/UIgzc1JG3xEuAc"
    b"9wmePEJB8Z8Hla2xk+jRaG6JxnYrm0+v4yCAvzx7GuARMihALIANCJ4h0EJzSHgDaQDg4LsfRmc3gVUsXRNu8h9GP0fFbG5aO3UT"
    b"Rga4YewD2yrfP62QDADks+GJPww0AKvZunyivLYAvdBmPqcBxuNqKpNSIvBjoHRE5b1CfXJ0c+0uMycgEYAqdkVWHmgrK1tfrSli"
    b"sxlI6ZvK90/0a3dNnoUOnVOnRFcp4Pr7J+W1yyZD47EqCgwBaHDr09uV50+3rt0whGUH43UnsgCY6ZOEChaPpP8heqBj4iMpVvQO"
    b"FDHxIm+cnYJ2fqpdmv/CwI6qGzXkaW8aSHIMiPduTc39F1cQSc0NGGMP0lryMG8mwfPqQVICKTM1yUtOrLLpm7zqEGUI5e134wc+"
    b"xBGhnvhy93WEDusfuuCsWSOSgbdUQjU3j15ka8i5I9NLur7H1grMlTnXfps+svvawpJjc6PT2EzqMtQ+Bw6FEOm1ZoUriC47e4yW"
    b"1voX2uQ0sxBY0LaQblxd+ulJ1Hg2xrdurmkr94AE/jZ6Dv6njT/TFp8q3J//BDUY5UYqk0Qn7Z3y/LS2fksfHZMVEFAEi6rdaZhE"
    b"MQvqRKJY5L6FzU3oAPdCBXzh9lLIXzdBz4aayYGsziXTwWRfI3XDw33BHQA7tzPwK7XjV2pA+ZUShOpHQ+S8wV8o5ZN9YbKfgyG7"
    b"Qwg3nN1A8cskf+ZtpVOrhstEajgZRlcHrJPw0US2lA5tO0ikFrXYGpZquRyugV8rgfDH+QyYDPhJ6H/15p+Nd/z8G4B2FkOS2VSn"
    b"WDiDtNUmLpavLuJxBw/u86+/fehcwNv0MMjOhXocDHWp3cdGGmUvwr83IP+1NiDFMZSJi2ia02JiWcZGCKywH7s1+e+dxH/vJP6L"
    b"7CSSJv+vvYvoolcrylCS3tW3F6vtK9a1t1hrf7H6qvDeafn3nuS/9yT/vSf50vYk3TuSrAj47EgCCRf6zSMTXqLAoVUQbLaNK/fG"
    b"DHfYTuEOE2eVDW+WPjmNh3BtzkU+/Mz/6d/cBAWlsnGSdXv94mNtfAJKRN6DU6dEQ08+Lx+nY8Wz97SJy+bukGJubDr2gJA6VeKN"
    b"RYlD/bymtdwHsJ/70sMuNd3bfDY+PMbmsGxOj7ygQRzg2QkgFAJfVQ67VaMa6kdnl0v7iG3LdndvkGdyPfntbI7bt8GZ9jc3bupj"
    b"uO94jHbZGgW/4VQSI3jSGxUCpbyG7nnhRJedfA6i+gfslhuIl5aoY3G+zI11NwPc7o45vyZf6Ihr0/yf08Z9qZvuErgMjo233N0b"
    b"wLzpa6oZPpvxXpEOQoDmikGbEKUvvORooJrwDoRGGl5ObErVKJRtrjPZ3rbzA5+u8MhefiSDHK5g21BCSWTbdzLLr+Jeyso93jNQ"
    b"WmPN/6zBCXJcQq+/Q3L7ZyZsjv0Ru+yVPK6G9902PKe/2O7cT/bVGUkhjbn3nzDg4UUjEF50mhr8Qgd8N2O84gh+opl0S4W67Vw5"
    b"3qK3cRuRDEIyoJNdSp0h//cLpXxmSbt1HFazfm5JnxoT0BVt5lP9/DLoqVujo6B56pcXt0avKL/dfwhZwsyD8tzp8qnH+uhY+caY"
    b"sTO43XG8vCAMb1R6RmbUNtxtKuU/YTCHnDYIlqeZOcidbyigTZ+vbHypn7nLaYcCGDWwcLsyf9uI96DAgsUvYRlvPr+mTy8CmOZo"
    b"c1tTLNYUi+Ku+uwU7pzPTvG54B9GxziQQv/mcnnxEXKGmdsiqRnu3DcpGDMyPo9HkenwvPLBwYO4mQqfc2SDsjscfe+tiIqQps9s"
    b"rqzygVhlj1lcGX9eWVwyi1ux2ADOYSwcSmIMTR87qy1eUaLhGEGAEfxtcmJ3NPr77gEjZmH6lvLRXiWi4I9eUL/w57mnijqA2y3j"
    b"0wpzNTqgu85RVbYGlVikNbI7EmsT6ZeUjjeoOfga87nQn9faMLFVuHWPIjpRXt3QR+e1mRvaqRscbaAofzt5FnSDLyqLq1Z6KAri"
    b"MAfzw+jnPFUYxsGKw7UvQcZqn18qL1won78rTmzfucL1Oa0c6BtgWaK5+QsOLtu4rJ2dCnAQRXl+GuBh9ggMVnmyWHlyDUX33H2e"
    b"UoBWGZ3CKBo887p2mQNLKutfw8IG6sJ5EsnHHsBb7cz18uRJKyhF//IxZiFcerq1PmsE7DJ9chAKjBNLN59e1+cmlTdT+Q4QSq+g"
    b"G7CD/P2v4HHlDuLIr4TD4Vc431PHr1KvJHtLuT5yIcIDCLyOX6lGm0a8SGVxY+vioiJO3MeaMb0OzEv765gq6I2IGnldzaTeQPlE"
    b"SwQDHt5X9Gs3y6e/Lj88LRDIy+j0pKDrxe9hxPrUpLY6o134VI5OMeJ+BJtkmokoxkYmPcOs7R/KHwA1LF1ARQoUJEW8kCJ5MA3b"
    b"+nlsbeEuhy0D3QGPBU5rKmIwmaDjhyn5VwdI25kl/fx3m+tfYHDUxQWG9fLDV97NJxPZgyQADhTyQ4KpxtEJYDtG+x9UvT9d7M2n"
    b"GqzMT4arIKva3eZQEGYgGdWRKYKTSRmvO/B30OXKNyv4xJs4g0ziauGonBHLekEJpjqUqKPY8My6DhKr6b94VM/mSTUwk5OFAW99"
    b"zhAVkbGtQ2lrlZIAELkJxkVZ3AQbWJrhwvLqPeQtyESIXcDH/AKY2i5mhrK4pZa6RX/adu1qaTNbMvnj0ox27SKufVLiuNWt8xv8"
    b"dnPl1NbNVaB2QdCsvlECUbfnzYgr83SviTQVoLQddceaGKEKNDOeKUOk6bblaHC7pUTKOFj1YW6M0sH1ql61VMBMuihVc4h2UDvS"
    b"hqrS4CBKXBDx3yVyqSyMB+CH30qoaUww8iEHJ4lXXrEmhXwxn8xn40c5CRi6OvDDSCwcCzS49xlwCzR/JN4PqlLiiKGxv5oI+cWU"
    b"GH4kJ5BUPo6JPpzIdzm4oB4ocsGQLxR8WwUIYQ0MLEIAV/RE3kGmBUB6+JCxVt7LDL2Ta8T5CiNKuIpHO6lEuj+fE3kPVa/MHeTK"
    b"EBlBSmo6nkilCoBBo6rX/juxBaNbmPtIiAx2zZuzHfL4VnAOE5CgPaPVzph9s8biDTzyYDFRABW4w/E9prlJA5gaTvy+QfgaY60H"
    b"8tkscD5A/9EE2oCgf4w0ClxxOhTUmAtF73BkGwpr+Oj8+KhbwTXoBrMIcpYaz1wFAZec/lUKY6Es9FqgCukjGbUo2IgIPLKHHJFm"
    b"AKZAId0D6O+lUrtZK96gpjWztDU6yccplGBIaXpDCebSgxxegD+McCEQukLZkXz/ZrwqxuRjvLOIjWOXB2oFpo8ftIhrF1mio+F0"
    b"7Ya2eBx0Tg5J1i8si8DLtQXt83UP21jEDtDuOSHFzlJDtU6/DGaKvZKE8pxQkGc75Y1nThmDYirwq+juIQpOC1p1X1Wa23a1trbs"
    b"eq0tFlJeUaJDvxH/ea0REqOdKke1GL4/wrLwU6C7FjcRgvY0MNvYT8sVg/hTOAEVY5bhlfg14rX9JHUvpLyh7GlrN8XkzANOg6vP"
    b"jVY2MNcsZlS99A0ISJzCi99VNmYrN6e0E+PawiX98X3PEMA+NE1x31ZuyNgH6Wxv3d1VbWuVaw/kBzAc0b4nYzgIMylJ86HsWbS7"
    b"LpaHLdoA6ApkOtgO+ugaDIJS4Z5h4d6umF4OOrdkU10Vyl99wUGWdterJwFmip38ustfZqNDh+YdKxuk4Eji1dspvDFIPJI/pvpR"
    b"FARI6Z5qe0iCuxuVWLPDt97PMdYihqcQiAQPp3aGDquv/hJkQsGMLyYk2PBleF9DTnrr99hoN1EErSEJW4E99s+TRXJ6eLZKkZKu"
    b"1pJF7+aSlDGcXFDFn8lVso2NOpN0XI59YV+g2yeTdBgYcfKBxguI/mBvqgBTi0tB1v5R9jUq6RwyNJAOnGkODPkY4oofKHVU1ObD"
    b"A1jtVamCqRFI49VQE/0LxAEf1TP3KnSndiiXrCcrHbgzRvvuaW++kRNklA55sxXEAraZGApGBZIABznv2owsE1EekRqqTzeMdogp"
    b"M0eu0gJ3GEeY5jnwnRyCa5sgfkkYgf+/Ibpr75XfOLBBePU6g/X6hl64YxQNUvKwhASHpeh4T2OoPzHcDZTKIsmHTbM2EBHqBagN"
    b"+vkJTAy+fBw9FeJbcQoUDyhdwKNYYPlbLgsw61Y3yvdPm7nJ9FOnts6NoTfOaIeP5ohqE08ACOb5u/idNv54c/0yl5cXJkFRgbfa"
    b"4hTnl8McrBeWyQ0xtTW2gT6yPW2KBWh2CgMYrn6pr84yUA9txljchoQO1eH4F4YsfKqmi4DIRCmLiQcLWA5Lzmlwh+yqj1vpQdKR"
    b"gpmbzE4ZU5NOxRNF0v6BQGK72lknmLjCoyKn2gSmz594iFnoBRZBK2R/m4fbm0fVnc9nzW1LFE8hZ3aKTkcXHEn6arNsWScmlHWa"
    b"mO4KEi8N4qbYMe/QHvjae02b8hTTJxayvnVMIW5Ido/Efj7IcRlyL+6Sd1gg8Z50MdkbJ3+IEUgMthkuvUZpQTuWIeaunzUdIj+M"
    b"fq5PTQpvCCwyPPt47aLpqBH5+y8tmR4bw12DS8UAwucZUdGfuUBf287+8nkafWxZu7sOFfS1m8pgIldUjF22K+XrC5WltYh+YQEP"
    b"7tGK1E5cRm/7mTU0Qxa/0mbPIHSwNjir5LnLm+vT+vR17dqMHHWEN73AhzMT+NXjcTxW+MW0tnrOVP3eTeeOFHvR5fnopn79C6Uv"
    b"nR5oon1D5HF09PO0ON1HH/LxH/Qf37muLT/aOjkNKJLHhv7N1mhLpDUWhf8343UYHraUYUhdoSCoJ6ZppJ2YhrWFDu6Jh8TLLleW"
    b"lrZufq+tf4GbUdOLJhpkhqP2CvFixclleopGpICh6R94/7dgwz2o3B6nzckrzMMR/9+PCd/qzLfl+TUExzNhcRecnQ6SFk1C6u2U"
    b"JAyaAIkiaPEDFG3J+klLqI7dvnr0Yj/d+FepJjagg0aP1F5WffBXyGdHTt2+2hwDHaIlGvLkI/YNOmL78iadN4/xREV1VbR+VuHL"
    b"MlyuSLuMzhRD/sCMxK/yvql+ekObWDZJF5f/yWmSDJeZZ1Tjgd0Bd7hxdwn41ZE8B8Q3Sk5n12mzAp5RK8RFWtQg+X19ei+EcbL2"
    b"2DwrQJ+M4Nqk94xgh3d2kJXtUwO6gJVAa8N15N8RdxhoVWLxJ5T6iMSTQOrpqzWFfG4OcARGPtbv+jFiTaIMS6CpuUxPj4/+iOon"
    b"7akCP1N2Aa9lrqVdHNfP3MKbeuaua4tfojy78YzuLhL3aWHGiIVLlY2rFBfuZN7icD8B1ie/whP9s9OcD4AzS2xu3KSj7bRpzEfq"
    b"m/coW1dPmEdvhHq4cEmbuy/rooqCNyH87cTZ9w60gsjB6xEi8E8Llvz+D7RPB5LzlJ1T74TKinZ2yln6+z+Is6Zbl76B15XlWe6z"
    b"eemQqQEb32D3J+/qZyblJBog61l4MvIq87e15TGoD3V2xUQ+ZvMoER3Wf16+swqqolKePyvjbnN1HiQTm/okfrroljFLxrB0kTZh"
    b"JnFUkq2Om8Y0ZYps8rvDaAJMFelUgGP7q0a4kqZp1O9yutF7eYequ1rsp6jDPJMVLJZwqFRhTvZYjCRtd93xn/aYXQthjQ7PhXBD"
    b"YufJRUs6pnXqgPRqwwlTzW3gggBfOqL65u6bS0mbnFZadxuL6cS4tngFyINnRlt8CjRTXnhOJzcnLNJ6dmXr5mMgLSXf0wOmixJ1"
    b"uIZFjswgjbRRoTFiUit6hqGakECF1FbvAQWj93hyGrNJnEG7j9vcfHYJNCa77mMBZJ+HnVhwwA6bCKphabgnA1y9O3B4KJY4PNS6"
    b"6/BQqufwUAJvgwAorbtDsrDb/9Z771LaDlh3NmgfO6D1QEc8INgijnBFd+eHlPKjNe1LzEdPKBcYx+xI+BJ9Qk4LC8bzMfLmVnIF"
    b"oFwL7lZeJ90vjLcIxUkzoknu/BhUtdb2jzH6tztzBAjlddyJ9ZCSOIKmWL35aH6BU6XgKKHfRj8VyisxwYlCXDH02OMo9Tj4MViZ"
    b"rUiyGewOddGjR445zcAQKFgiMtTUnygW8mpfItDgOkzDmPGBpojWXG+NRkQLdE0gan4Bg3gAkTsRkfBvWxe6proDfykG2FEjPgI+"
    b"7tEf+ri9RXzzm3f/EGiv1fpQU0/2qAcoVC4QHJ0/aXntNUImwY8S+OhQq1QW273bo7TltTaztGZH+geaizWH9M7bLQGcSy5t7iLV"
    b"F9dTD6yjnm5YBeZDi/zQ7HXSyuxAopTKYAfSR1weFarjCJ0QnzkDN8Lx9FAx3o++BGR2LueWRGFVWacNil37MHWD8TltFa/BxGv1"
    b"5u4r/YkjmaQCWgguipOr+jXcC6PL9WyCjEPi8+JyMnUgm8Gg9mDQOkDLhcHAm4EQZnPL5gdxEywk77Sa0bGoS2AYp0WQsGhQ27AK"
    b"pcWD75DS2u2E5xFTHi6qMtjmIsNtKe12Ji04mkuhppxN0+1NFKLtAS5xNGPrkUq/GGhe6pC1DkdI2AFqGuXRhVxOD5bJhqbo7+6w"
    b"4kLIt6Evfo8uLorkdU+SyvvpVbKxeJygAROzWCipxTheeNvh8PBtQzPwukTGOp5ud/V4OHks8zyTS2Sz9QTfUt9/xE6ItFNR6h+Q"
    b"JmMQDyP4zwlmRerkl/CuS8EbcydmywuTqA0sz5AHaeqPGLrm9lQFKuuLlfWvA9rsZ5WTD+xeJ0v/0E5cLj9cwri2axe11ZnK8y9Q"
    b"WcUAIwIrvFast4MudBqVF74/U1u5py2uK3+bnICq//ei4e1ymQ2UtIvcKtOV4+tASgH07UBHFqfKX3+txBSgNO0EGBAX8LEZHwNo"
    b"M396G5NmgWI9NyluzeW+zN3Xnn6jf7dmV+Z5sCCLoDqG6J24jAfvjq8DBtktDnoa3io2c8PIPSUsFSuQioZihVLBQGxHn2j/wN/X"
    b"80exrxJrVPrB9qOtDynaCzgXKBm4z7hbcpi8JT5qaX6tbXejYn7EgVv4DVnw1gc5ekNnhblDOwFGkwKKdiSivGWTC6ImqBPRqoYA"
    b"mPkpW8waGBmpTNG+mvHdsCMODuQCpUkK5Pgm4CifnhqAn7S0Rxps9z8O5gt9wKcHQ2624BVK4rsOq7OdOrlNfWt3W33LpIag7qCr"
    b"3O8Ev22HAifB3wHCIDh5QoKuQ0I0d/G5aGj2dXO2jZI3OoyqNDldQCd/bK8aTIE9CON1psFouCXkW5XSmMh9QJ2VGxR9qN6Mty+H"
    b"kG1suEFfEeKrEj3bpg3XDKwwWIjAOM0F4FlXHJCrKhiA7YbY9weTLV9lRpqslz+uzlmjNdMJQ+kSh+oaquIe2s30DMdBIvm4OBEp"
    b"OzuUP9rP8nvJsKruMY+h+o/BV/Bt051mc4kPWs5wnMg/NhqkE3K6xn1i5ZiVNCoU+xYcbAzViHRz4aLamqwxs/xp0L667AvQ/k74"
    b"vokaqi0Nw3K1La/qrudaC9Zrsdo7V8+y9V+yzPJsEKstQ0IBxTPBh74RClLvOpjmPWIP6ls1xtEyaN57eN5DI6UsPFgAw4MycoR8"
    b"avRkS2pv8IUytHku2yqUZ59Gn5hXN0LcAQrGKbzPyrMnvLMYWrG7jUqvK5LZtZTQSkNXD9eUjDbTPlOLhcxAMBBxxCgZif/kLyLu"
    b"OCY08TkBnfJ/OhRKr0OPaOEb20oBTFoQGCjku9NeJrTRNxVERhwzr+VzwM9ao62h6lXFqb6AfU9UJDTx/dT6UvUgSY9MGP35FMWt"
    b"pggZMDQ3UfjFbpqnrOWAQbq1L5MKeeeI+ZdDD0ZP0W1tHcYUmzGaoLdvjV7RR+fBwNFvj/IBRLBRlOZdbW+hDUHXALGvfSef9dk6"
    b"vg6fUDzv/ObqCb4jEU2CswteYRsipYCvj7t5165QnQhtjkbpnkKESKrFrmjzNjFMkX6NdvdCPllMF5t4gzbwojMGnwdxoWHnQqEX"
    b"nTwxOm9Wa4CQmSs1Vw8NSA5/3I81T6iS7513sUBM2DaCtLGZ8vwaujAMf5S0S2WfaMO041akKFpsqsk/gMAVUURw3AaXP01snwR+"
    b"okVmi48UgfdyTKWAa4s/FdGuRrClDV6WulnFXObeqgwfd5owMKpaM46YYJ8l1kbeaRMurTNYeFU+9lljZrop2nSiCReh94bj02u3"
    b"qY52xDl1GhWJLdqaCGyjh85VCw8hFy2aOGjfHn0xto1uKRRLEpHDSYhIjDn37rU/9QnKQh8YMlAbT/D20VXXqbxjZ3yWWvRnXmr1"
    b"+gZf+jnwWHOLsrlaJaW/uKSWzuX2p8GkinRH+sMfJ44mFOCZ+p3pnyoL+oFEDjrXXl8u8x95x3xQ3AYfsvnEfZJ0m/sFBXdqCOhE"
    b"mJvHXiI95AuZI5lctTpuD/9ANlEE47cfv8ILduNmAebtwIwWCZHR4u29Hx7inBYg55vESUH8rMV+AyvyZ2dWVGlILzkfKSVSsXwh"
    b"felhW/C6DATe4bJQUXUNBsK9xf6sUy3nz+HfzvamXbZMp/bsTwPOgPvON1/pgmmGin89iOM4MJgKcTb7gIQGj5ENOIbFTQ14jEAM"
    b"GDpHOXLqykZrd9tvjZ7V1s9SHBhGvmgnxs2Ms/KdmNl03C/5bLqYOIJPLdAL+CtnynGknTW6aZfb1iS7phc++DHJV432SP2Vk67W"
    b"n2fVAgF9BZqP21Os+mVWfcmJU72Wbg4YYWIgI9Kognh/U6Ryi0ZfOSClMEX/REdTzC/tab4APOat4Q5zYrnkbbqdHhZzR0JNvsJj"
    b"/w1UeQdTqRqY8M2lSn36fXq44xjgb+QVg/opXevIi9+3aEuIumubFy16yt+fLDtq9fSo7+R68u9SitSfJUcqmF98IIHPYhlZSRuV"
    b"Jg9fNCUxtGrjpL9vJiDzsqMIunB34MfGJrfFV//wztv7P4jv/9Oh+rKfEq+RkqAx3b1QElQaDDJYK/Hp9vOeHtxG3lNkhtKn+/Gx"
    b"3o4TB5XbbYEl9JvsNiDYUtNZgN4WxR8ZOddGauSy5WN6OKsx2jRxFUdNF7BXG7WT8Fps1TXJUVf+3VDVZKzA714gG6t3qAjlnksR"
    b"6wvKuJQvI6Dcx/J9dyLQo5CGr5PpYCDe3Ar/c6wX/Kxk1XmFMtJTKumO2CuDHc2tr/TiP8UCMLo4YKeD2XxTsbfU351LZLJSvhkH"
    b"6CrZ1UrVr6n7qRRIP10SaKaQ53TGdWuRIz+B0VF+eLn86dMtsDPWMVlUbDeW0NEXzNckGRxGlZdtYRx859D+g6i2EOqOBYjdAY+6"
    b"r409BuyYaSCtokBR3DEymO4m6WqgPYDJhzBXqDk9MDXhtra25j2x8NDwJ5RTULyBUtubBidpSBPcX8qXwgS70eNFQs0kAl3GbXXG"
    b"AMpnvnIOwCyyBpA/csS/89gC1gjn0kVby1g2NJTP58PJHucLpETzndEro1N4fOjOFVunzKJtYLV4NDw8nFKH1TDua0gdsF4kk47y"
    b"5ljrrmbGtbNX+tfz+sKUfa6Nom30ajCfB1QNwT/pUjhfOGLHjPGup5RzvWhtie5qjnr2bXN1SluesfXNLNpO32Aqm4cyiTxOjwNp"
    b"9vJqdJguYNVPet0wTPieL9NDgwM4I87BVS6f0S98bhucWeQxOMe4AHLL7vBrbeHYntfCsdea22Nte9r2uGlu46F+6Yad5oyiF2mk"
    b"GcjIPZJTj7TpJ/aRGEW1GzEw2PvxJ72gOScyhEH34lkpTzx2LB5RZLbR3a36gu/r+WSY1nKXSSdkHsfV4nCWvsY9NZOISsk4qJMq"
    b"SacYvt2DkJvxF+a3AYEAv0i2tgr50EjO9XPfa+uPItrk/NbVE5Hy2rPK5GpEO3Vff/ZQABZQO48FSLBwTYRzlGEDHPGqfH0B3pqv"
    b"mqVXDNF81eK+rtOAQT0wK7bK4Kmr5qs9gREnzoF/I8ItjHOBHd1VmD8sq54hQ3pLOUNjYQDnOw1ggBWG/eeh2ZyH1t3mROxqtmbi"
    b"tRedCgdCbPi2zxK0bL1r/T2m8bt6yXy7q63e6dhVbU5fc0+INn0T/mdfBEaROSt9fYBi/2WAb1WaFDf0b7WJNQd0UWRC/zjT572E"
    b"EwOZcKlU6kt4wtanTmrTF+1SxigyYX/Sm8n5dL2175OcFxPVZqb0S9ftfTaKTLhqbymROzKECW69YMco9KUZc9g6wZcnHpWvPrPr"
    b"EUaRCT6RqYZweksE7+Sa8+NMNRLXNIpM2P1VYdPbsJp3w3582wXbKDJh/6XkB7sbBXUWtHnPuQQw+uycHSlGkQkcqSxf8oTOr8K5"
    b"fEZNY1CSJ+IJIK1qexvNdTai5sMgq6Itu0zFoquh4TfvvHto/4cH43/c/xb5dzEQs8FgBWj0+TKDmD8zkNewY3178GWf1W5jzKsP"
    b"tPXz5cmTFp+oIhWA2QhWGqDtAlm20Gl2s6oE5P10sSebGTJfGc9+fEs/fkr/9IpZXTxa8PRPvy6z4nJUerShTD8+br4Xj75ccuz5"
    b"1pXnZm3xKEE7cXbr8lcWNH60cdLN9TnrPT/6tjb/ufZ0zWqNHyVoF+ZkhItHaUImHsljE49+rWl3T8qtiUcJk2Oz+ugFC5P8KL2f"
    b"uLS5Omm950ffsZ1aKq8/sPrGjzZMlc+tyZjCR+n9zJ3KbWne+NGXShbubT6/YfWNH6W+XzteWT5tvedHqbXFx9rqgtUaP/pi8swJ"
    b"beYbqzY/WtA2n92oLC6b78Wj9b6ycE+bsnAjHn3H9ui6/lSaF36UoI1NaXPWyheP1vut699uPp0134tHf0xOVSa+lDBJj1JrG7Mw"
    b"V1Zr/CjP6yNt46I0r/Toi8nZKUM4HpWfpZmbvlVZtbiVeDQZD6j1ibr4jnZnfuuyxTrFo4Sle5f1lSULS/zo7LdJnMv60+cScdKj"
    b"tDCfn9GurlvEz4/ylHwlvxePPo3pF+/qc19bGOBHaUZOP5KBiUcJg98uy+/Fo19j3563Vz5vB6ZNL2MGanPk/Ch15u5GeWahPHnZ"
    b"6o9Z4tPk5sZn5fWL+gUL+VaJTFc3cIPujsQOzRK/sTz/Ft5qE19trkoCRC6UkPTZDBdbFc0SPyJ4/kRGlXiUejz+eHPNWrfi0aTc"
    b"YTA+qlEungEQLzFwZDgkXvHDCO14DFuR2ZjtvVGJ7dmzh7Y0jFa6h6U29LlRTPFktMHH0iwUzI2Wj1s8sDcDJopEsg8vaRMntLvr"
    b"laXPzDpqMg9mNQ5pRFJxPvjtb73UGx91xKG4fJLPHRnO+BsnKXjfD8qjr3rj1mE+zmRLAxn8Zvvqip9AryWifYSij8CuVyHwE9E+"
    b"zNVH9akl0F9MTP1oge+jnryYwK+lqOlfPoDxWt/zo29rNZTMWkpqeW1GG1+xcMOPfq1tXTurX7prSQd+lFq7cFJeMeLxRVWnWspM"
    b"LYHvXm9Wyb+4mPYThp6N1RTDNcT4tnSCWrLHT+bXEuPecrSqbPwRkr+6TP//qxx96Vt92uxnYrdv9NOt8Wm6AmMCTw6P31XQeyG2"
    b"+DDdGJ/PxDPDdLC4vHZ9c2WUsg199vJ3ACnOKNGtBjHheKPSW0gbIX4i+gNL3OnHA0YVfM1nx0ToWiQS8ElXrrYHYHj4gf/HHt9i"
    b"x2p9h+A9PjW/sYOCZgyADQ0H3t37381v7z+09513PQIrMaAyk0ulhw6HB3oHIqE3j+ZTEdydj2RSnN2488+HAzu6XsWAyQaRUTrO"
    b"N0hT+nZr0x5vhjv9VP9ybt97B417V29+jzeE4THqE2eVytI90A3MMiNgDaP57J00IvscQXvuUEQxbCP1JA2fMlGaZ4dobDg0cexI"
    b"FOMoqUTGXk/gGEIYsT6iejxYxMcxKzBwhCMYDZykh4qFRLIYR48d37do4mRz7czm2howM+V3h957N/KfBz94XwFpCnx56+SUPjOL"
    b"Z9zXMS5XwtQxgKPNTgMzwBitcDjcNWJgqydfonh8cei6R8QCNSqFIeQvB/a+Dwg82G47W9lPnGeIsu5gLjjqocCsIxBOit+MhsIF"
    b"cUzr8GGggXDjr0Puo1gl48AVdUzOxMrd6vQ6rkh1O7FClxGPVArZpgIrWFxKkQjr/k392gbwFmPDTYkouDVt3uNLE9KfSCb71bi4"
    b"FzqTVoPIg6yFj0+dASN3VIfYLHcRlmxtdBpWho1mnC5XqRb2Xr9xUjuJuc7Kj9aUTIomF+8gnl/WJh5yWijMxbt6RpvCMAlmotrS"
    b"s8rEA6AOzOTEmaQIANWfbNi391B877vv7D1IkQ3CAsK9IyUouXXhDypHIpiJdpTgveXbhZqV+RPCrBCJIODBqN8i4Jl2k3b/EXp0"
    b"jPetAp5pN1matzZ9c2v0illzl4Aka3D8YHWuDeoEJdev9nxRPIRQWsVxyAd//86B+IEP9//mnT9hZFBAv/qdiC2wpLF+/W55jjxw"
    b"W/cuAKMxmZZBLBQIFO9PDMj0gDk1Tp4VFxuaZIXSTEJ+5eZ95RhPJ89wuzhplEmNGOktMKuGQag4j+a00x2JZ0A1rJx8gHKQ7g3g"
    b"HHl8gxhG49/7lINQFEZ6R/OeCCNBv3iDb/GC/ylc1LErwjjsaI5K+WJFIDEe3+7g8fD9EniHD13Mt3Xtsj46BmPhxHeYTVRU1CdA"
    b"5cbbKsrPVvFaLolwOypLd2E4+jc39blJexIMSjCHOAWUUoI5RGu7+0YCXG1mPV5ARfgp51GwhY0al1nQBSE4U1JMb4ZSGEuhnD10"
    b"/LPYy8c+Izj9Dhau9uYHkYHHPOPOvQ+MQEU8wgqCN86HJ+msLesumH2OCzj78U5q34qZ3b3dAFfPtJqA3LfSiVIx01PKHgSOXP10"
    b"voo1OuxfBHEUtDndnw1T1FrBI7SUMtLS5MEnwMGzGJUXSHSiAvFqxw7CIM4dYnAHjNz+xsDtji6/cETXrQmGagEzJUJ3ESBH23kf"
    b"ARexskFRvZgpZsUBLCqJUzYoElZ82t9MCkXyy/cgfD9HVwLwaqlhgeAMKRWUM/Pjd3XdXG7J4LQlgws7Xk90/vmNrldx7B2Bzj8H"
    b"ul4lhIJGhtj+KyI2JKlh8D5AH7wRDL/6Zuj1SOKNHbVDVU1ixttvwgd9pkjgF2ep1A1T9Do2tPMNmhL5CoKaGH2JuMTzGVi/VtBp"
    b"MptO5DB3N90Sjslw7dfbI/YLeJqABgmz4AFVjJ+iqs3Y0cNDiSgTpRRPmutWB34tSr1wIZRUIx6aIEqavFOUce51s3shWoYwkjpZ"
    b"BFYNJ1KATAuE45IQxI6Jcq9adOUeVHIwRWbPx0ZcEfBqEWAkshlQlVXsrqSPhClYOBjyXgK2SeAmMZAFDYJrt/heOYwNvXcBE4h/"
    b"vr65ssAZLP1oLZEbDhLfIpgmFxNdq5IlA8cma6o0ooLzdHyNAwg8zwjK655cU2Or3HqoP3miP8E7Vzn+DaTr1u0zlVOPtq4+0Ocm"
    b"8FZRCllDqXtrXBtfLj98Wpk5xRel6lOT+vGlzed4rWhzpCXS2lEz7seWi4PuKYShWRMQN7E/4nXI4BjHfzVz7BFFHY1Q1syUTzYQ"
    b"g1A4fClmhi81m9FLLWbwUqu4L9lfIDq1AqfqgEmp4IesgtMzq3mFtJrPHk3HTXUPVDWS3HiOFG8RlzQ+D82c9RyRVjeTAgWJcv6A"
    b"ulS+syqUoIs39IU7/BmlCxsDfUlfOr117jJdbT2tnZiG3/ql51JyPDEoHyXUUKSoluvKS/OCkUJQDIHSiduUuylx6/LF+cpN6MOq"
    b"Ezuc/cGCYGjFditp2NS2GvGoCR3AGjjSiLkXrRx0/IBnuPkHHbZpYEaDtPaXUr6YDvJLcViatkGkG+h5wOis9axPXlxXdXTAma1y"
    b"RfLJyTfb00IddtTqHnbVqcP+Myw3BQQyymEFcz4je7qSSTVhD5u6h5toZE3ZRO5IUzZdBJkOf46ms014AqIJe+ecxJ7AMWp4B57Y"
    b"6xqJCOCRY4zukaZjCBr+dA/DP4DQEbJojw0cwR/HEKThdzAZN92hQchEFyNiCbMrD8tDsYxnPpmjL35febJUPvcIk3x/tQqP5bkx"
    b"ui1YpL8DNV8/P8FJiSvzn1WmjotbP7GdSPdwhEaOqgkONWIbKnoQnON0K+O2bKUI1emG2IlQItQeI8X2Rfewd33oGuIu4LhO1rsy"
    b"D4LQHGhwvkRvj5gVHiROgg0ujtobML6J8GwFXK4qdM9Jc+hDGd7mi7tHNi+UWM6co4EvmKPFjHUs14fLpPDkN8K82p5RgfRsmWZ8"
    b"Wi7d77Iswv35VCmbbsKXss2QzeT4Pp90v6gbh67Z6zcNZJKKOOXnqpiwn+4leGKAnAQPP2BVD3PnBqxCywhxqA1Sn2gpUdx3eWHS"
    b"cENdkTun8O0r+tSnmNr29cQbeC2KJdrQaKk5Psm08a04kMfrLm31LfsY8FMPDjP9R3xaoTcSPfQnCrWnBQ2wGr2meqAzpT1mifJd"
    b"M4IABBbZDD3HpCCdmecY3Qev4DWfa3S4qmkbQDLbG6WGJAPU4/wfgRSBmtxNb6uTbpDCQXDCa0aIczQ+ZwypDZgZbAL+WEdam9RC"
    b"kiHZi/m8WCLreEe1qSs4zaIjPs3x5Kp0Hyb+8h2VoAJPaCM27zzODan1KFEVbeW49mhUe7KoPfuUUz832A/TVmEPyUQhRUTTqBhF"
    b"7EJwFPJRYD+mUo2xJJzZx7zXjn1BOMnWQUMeZocwLl1UTaafOW+JLC4g+7TZ6Mc1Ma6GbOtim8ugk7vfFap1/FVeC+Tir6N6nWRd"
    b"J+lWo+NAYMS2kYAo8dZ2hXAseqq5LGjR4yTrueJQufDwU999Nho6o12dgaPC0+mpbxrHhSxyMdusYsVwHbvtzp+5BLlNmJPskry4"
    b"dO3QA8uMMXzPYN6wg5mVP9me4S1xuuLiaUNdHtLtmBcCwba5q6rP2CfVyGJC7/nM85H6d3s4/YOXdk5gI7YdZVK53sQcC2y7QGuh"
    b"kVfUUjfmhLD0vZrY8cq0X33E/l11qIvca1NJjAyC6ih1VlI/6+/lz605Ivf3FQ2SHPBQIPFTXz5vaGGuSr0tvKJdL7zUM4e65frG"
    b"R4dyw6Zz5k2ZXE++KVEaqqsHpGl5alDUuX8iVclfU/px6s8/g4rTIGOYMrbXWrq+EkngnWIH+CNrJmxxBGYABYcN4G4xRQ6Iu7Rs"
    b"URU1V7ZjxqUmpdwvIoGPI+igvo2p7W9IkY8yP+i77OGdIH+3fheHurTRlB+0rZ1OoqFkNjPQnUeFEr/v8lbnCITn3alCe6MKEmXa"
    b"ofokbqkZoeHoSWFICn+p4sT2j7eolqcdByMHbHAQRvX07F7RGpJYQHBUhdR+44KXK/r575BSF25rE5cbbKAAm/aAGdcaoWq8dqQg"
    b"ED4LCuoKH/JU9h54xx71QeXVdAFv6YnJnVDnKhWSaTUyUOrOZpJvDnBmpyMjr3C2p+bWVxiwTe7zWhPJjTC1URizleCIqglU21g7"
    b"JU29J9DX135MZGrZkUntgBYcfE3mr0ZKFysRj5dtKXHWgCc0i0Wij7iAuA8GbbClK9dDSkSJRV9rea01tru5tVGJASPeqQR+Gxjx"
    b"SZXkmaAJqLRLMEGetLq08h81ff/LpsqcoGQhDbija6ENj3lneyza9ePmg8WBmA1oIWttnhSEkUJlRkRdewBJobNJXLe0HTTXM58R"
    b"3MMaMaIDUuLuBHfarwbeZc6plrASSmHKyNWLBhWWSexa8H970FxNnm3j1fh9yCuZZ05lzonaLVbqktkmvm5vkCu7eCOhMFXqH1CD"
    b"KUyDSmExCTWZyXTQ7SV2CsVPGo2xptJqElQc3GCz9kBSnnRo47J4Jh64LJ12dzNZPCFfjcf+2Kln0G8C0MF8wW5lGfNfZ/I3qmbP"
    b"/OaxkM0szkRwEmlUWc1WnETkzXS/ESZhQJLcfD9igZuphAdgaOk4xX83itXd5ru6GTVShjF5WOYa54PlP8csDnpOYH93sfb0URLa"
    b"VLx7OM7pluUl7rXTQMwNIAu0JU3O1tneEu2y5Y80kIO5dpHKnAqldYMzKDQr90SU7o2x8pXPOGluZf42xu6tnsAdsiffVjZO2vOW"
    b"eeWBdoWLYPBcqpA5mg6XkphmUo0EDN2s5N2fhhqevlKj3VVtdIO97tiPktkNH7+anUJd7rWP9jEC/N1sxB/qEuc/lsbEjdZqxJL2"
    b"/+YQL4FDmEHXlFIDJIHIluGWBZRioxobEVclHAsIdg69pgoBg0AIwZhHDwUSrnMqiGEN6JZqPDbYU93BdEMxEhT9PshpJGO7MFNG"
    b"vlB8a5jOu8AvzqvHafhIHlIB3bqL7TKO6K57O8GFcYst6CQ6HiiAQJLtwLFJIZ81/NRGntVjgQ9cef7s+UjqjOlTAh+6swraIBn9"
    b"FUvVKwUr5tI1F0gyn0IugTeqyKke7X49X85bfaVlKQmrYMj2JI8yr2z0yj39wsywoeYGxgsv03qWa13L1lq1nhzVWIuclgfWIuXb"
    b"ca9EKv4pBXp//mgG1HEh1//iKdY9zaTEQPux/jqtpP5a+6QSuvsNoj2aLvjXtdAu6sN0S+D58qtCULwsJIrGfLvZZ7/DemKMuOwn"
    b"nomXLQBr8YQqU4ZLT7KHDYbZ0RJ1SkvvsdXQ0mxY+Ocng23NNiHGPrH/YMNYzKk4k2aziu1mLx2KyDpIFqq8C2Je9eHEA1mH1moU"
    b"sG4ghdAZ3sT2hhdyddrdnCG/OwJzav3+TfkommV1VwtFN+o4TqC9mGkOKK7bOjenQx3O5QfUjOqywTlRGnB7yoCGh3+efKNP38Kr"
    b"Mg7mS0r52zVt9kz54RKGfs6NKsV8Xzpnlwdx+jJObzzOvnH7/NrjXKkRdUuvu9zHc7w0JoToRbEMxFKUpHTyKa+M8Pa2Lc+N6Ctz"
    b"JF92ZLRmqBH+kcaudgK2iDwHCsSGTS0pS9WRUFzol2mLiv0UrF8o+oVlnl6+JllbuKjNfKqfX9YvLSl9g3h71cV5sEQVoVMrlVsP"
    b"tY318vm7m8ZVEtr4/fLDywrSJh/0EpDpkPUcwjnGyMO0k3RrD/x6H7DmsLnhdSnZrnTiCdRGzo9pPsG/IyPbVKAtz0AtLZc0bDAb"
    b"Bk2LwVT6R+rWtIeaaBqaeBLbGe8jrmNaXopxDRcjmk9qJqcWE7lkGh1zKGRDtAGCkzM5oU+OaU+/1SYuVm7edwQ+mSfYgrhfhtpm"
    b"SNKjU0wF9oNE7C9JeftFpG7ZwcNrCzo9JAoFbAOdJOKkhqzB41tDlzH0ap9zNSbETNHjRI1xr4KFIbzYCQ8bhmqo8oXEoMMiCMl5"
    b"8T3lEN9z4nbpOKqV8GaRHK1z26U1dQkt2lk0JRb00rWB6LVxaLRonajm8y81DjTRwaecdZHlR/sCYvFVc1ONP95cvyxOks+Nli+v"
    b"aevnK+tfawuX6KwpOm30swum1wpDe06uOtvE4BhojqIJEK/4N/Am/Orwc02JoGeqw7eO0CIwPGba08eVjau8NU2tntZXVpSP9il8"
    b"C1Vk68EU9Grr+Hpl8Y5Ns/A+COUiGPMAVMkd4lHduLN8YnZzz1ZECmnIeXNQfd43jn4Q3jbyvTW+iLloOvFMa9HRaamH7PixB4eA"
    b"AML+hvBa3xbHDQ4W3XlbnZzDFg/bw4oaKABzt7SM//ndO+/DUtm39xAl2PfOWvJJKTOUyflnZU5lErlhzsXnl0jUno3049LHct6u"
    b"Qx8caN4VtZKk5AfwccSQ15xxt+6Qvzri/YwRVdmP7M7n+1SK1R/BNBwgBKUTBLTQjuDVRWaM5zYDscRMxQcHjFudXEFxYthV9JSa"
    b"zTkH9aZqt/h5YGRMpjr8RlZ3hz3f/WNOLFQ7CI0zaz/mjG/ge9cpZqcotB1/RjCdf450vRo5nNpJPw5TSN4v/8q08yaWB2y5anz5"
    b"X6b/CLXvH3xmcEP30ekgVHTEHiM4OfY4UT3w2NBnzcB9YDb0gPfFNL+Y284dekZ48OCttV1y1gjNIDKzxIotc468Pr5sRhqjCGoU"
    b"16ORhtQo09NRpCd7xBi0drTTGLB5YbVb2JmyTapt1zuk+5yO2hYbXbNmbelSynBg40YicLutaOUPf6ksQ4Sheu7kviLt2NiYBLZC"
    b"WxG+vELqbV18ffus7sX7Vq3Kz8XOqmjsFm/DLAR0HXwgIRgNr2w3ZzPOBcjU60xPFQzgNaEcbID87xf4T38iky3mXWd3XGzAxp9e"
    b"kNW0OiIzBFPEUXod3zCadDJAVqIc3OCFeuAaJUwdUqEPc5PboJqCH2Az+GwmYorwrWAShHr1YwQTaqgHQz58GQF4MOHO9t3Rrn8S"
    b"TiwpsZ3tbVF5L/NPmVIur7z11kGlsriqXbtK91BN8BUrGNHW3MJBtHgklm67xZupDiRyf0x306WKv/9NRHqC6hYLBaBgMB5497/j"
    b"h/b/iZXhgP7Z9cryLf3us82VNQPwGGdawoMXle8/01dntTsP9NtnyRyjd+jkO/e4chGzIMDX8D964YWDAJhvW+cul698xqDw+t5z"
    b"S/rU2ObKKNhYlAuJGq88v1o5fU9qg85vaM8n9LnJ8rn7+B11lTsJy3zvu/s/PBQ/uP9dSrKUyhwN9wOrxDvd3gAL/ij/G05k0wUy"
    b"6R2vjReO+yodcFS+8bIarN5d8lsr+Vx3t2pd12u5NXtpk9naELUtMeN67XdBbpTYixT4pLdp3/uNn/T++i8d0fAeEbzYG+Y9uaDl"
    b"IiWHr9Gi6WuUqa1XdA179hINDR4BXeHSZTtNtG15Bpy/1N9E9kiTcWbYZ2UZrjM3mu2SEF/7yUB8V/s4juAF8t04xNn4lqJaR3PE"
    b"+Q9Zo7CG5uE/qwYFv6mlo9RtojW+FBR6v/zH2EPZjMsgKmXDRRBbiRQ6PWGZZjMB+/W8wWzGbpA4nPTE8CmhTj/eS8g7sTj5eDMW"
    b"R2O6vieJQHsqNSRegoL1bd9bfEstdX8MxfCUaJTYGRFgS1x66zbhEj+NHhMo35vBHLeIZY/zOz4Gn2OACeiyXYiLo6yy0G2sodzQ"
    b"yXpx2SgetamWf9Rqwp4GjTOP4tdZS2PZvsXnzgpWRywH24Sy0gH/Nm5HWTDXXimXzSf74oCNeE+6aHIyZAj2Qzm41wK6wvztrXNj"
    b"W1dmQXYLATt7hndiOLkRpf6kjZsbMKP5vkxa0S8+5mwBYsfmzHWoKuWMqcltjM7INzXXZj+C/KoKuMDr5YenMQyYBveG6fnFLrlT"
    b"0OIZDa8sb8wimoxEbybuqqdyNcFl+gfyhSLmS07l++2xZKl80rghidIN8adke2EZuQOJjw/wZUsOYRcQWgaG/xD0cLI3n0mmgw5F"
    b"LkRgMkAHmP1rOG59ZuYxQrXDjWl+1Rn4U9OHfN12OtX0R1hGvMv4p/fe/R1MqngVcG+u1rWThoVNHPrfJKelbYpVEe+227hF/JpB"
    b"ML3eN37/RGTovy2L+zcNToIwopahKfdhOceqFD2uax0z8jEZbodEeT/R6TbSZFG6ysLUVLdtEoKrOthtgr923GFOdn2W8565P7JZ"
    b"/omsw6fpm7GxplvTsfkVoNjlDCekJhYSKVoF1YIwoMeGRKBvQYQoKEISWUuMQgnm7zJlaaihKpz6PxUzHzicC4Q/zmdyQYJDPNCk"
    b"hl8ovHm109rSmp3Qnj7eXFlVaNNLpiFzx4mietQ32yORzj8fVg8Hdrz+RtfOUCf8PNh1LNrYEh1504QHpe1/f3al69VgZ6Lpk71N"
    b"/xNt2tN1rHUk5LmKs4n+7lRC6e9vh/+b6x7xJrbpdlrlzXiUE5NR2zRPd65q50m7l5YUvjJ2BbClHARGnC68ZOiUvkmADvIfI6wO"
    b"6Ago4O00kkMat5/xQvSQl4Zs1s/kMkWqZhhrHbbc2K4UsTzfUhiXMPEckQFcSiQYIuVKWH2kftlNwIb6ssVyw9J+P132XkJV7KN9"
    b"b+NpAgRrnIGIs7ZhBTua7+QXITuwv5T4tPp/4V8HSHr3QlDxYtTmFsz1Tj+kiJ9fKP35VBqWQCAAr5lm9Ps3tWczf392FQ9y0Nh4"
    b"C3tz5Qty3VzlnuAr7c6KNn7a8VoCboj9UrKRvwFFbPPp9criHSzbKeBE8EGxHvDuSFDHsOWdooWZKe4VNyLnipua1CZObF05V/76"
    b"njZxUp+YLZ/+GnSoyhKmzyh/87x8c5ETfGPA1tgG9FVbmN1c+aaytMSJLjkHB3YBWsfSZ6PQMGb7NikQY1covm+IODrFKmAwo4l7"
    b"RKLAPNDkIKwKL35tpTLFLaZAo5zcFHrnKlOMEhHP2Mg2xJCDALHxuIiSs6dfxZxI3PdXQHcrkR2CyB1xbnbIUMhliZEIfnB4ouoH"
    b"xVMYcNMkGFBZVCu78/ls0P5lyJ7R00ZgEx/tU/SJCxZ1yHNFYHoSajHek8kW0xQeJc8UvqKQDvR4ot0bo6CJzbVxmfgD8Gwetykv"
    b"XN0aZY/dVbkn+uxc+btbEf3M/cr0rD52FsSS9mxVvz2qf39aolDuo76yoi3eArMDRBrmJZ2b1k7dLD9cAvoNaNPnKxtfYgKBrcuz"
    b"W6PXrWSAY2e1xStKNByLvvdWRMX2nz7WZj4vr27oo/PazA3t1A1Yu1Jjsba/nTgbCzf/MDrW0gw/m8Ot8LOtFX62htvg5x6s0Bbe"
    b"BT9jzbvh955ws8LAMeuMPjm6uXYXxqrPfa3NLXNzm2u3y7Mn9FOn5FEZfeYuQ18wi/mdK1z4w+iniWQyne2IKtoiZluvfL9cub3C"
    b"w4dh0Ms4mylKZfk4t6OfXzayqZtTyTXzOec8UrkxkUakh7H2rPgdMkh60HVB973mxRkUFzEW8kNIie/mk4nswSJ0q/8AFoVNaRLy"
    b"l0cWBOGboZQUQ8FYo9IPig2guRE6U3T0XYweO7SnjVn5nrZQqF5Z5NXonjb7qOJ4mUg8mUj2pklu4bx9tC/CBMmqFaebBGIqP/tC"
    b"W7ikHAPVvF0JajNL+tmFRrSUty5+p09826gcOvRuyMF44irg2wGfpzhAWffvAaEzeQS0iTtAyfZG8GupCRd02suzQzezcDiGYQAW"
    b"AeAA/FhfBrMiWJd4VGkJLRPVLtkp2TKS0MF3DrkOHwNNYEhgBrR5NeR6JZloRAh0ZJcKHEIh2cf5Us3w3U4Mz+8akQW5M9RNteVS"
    b"wlvSSbVJ9nkEelNf7D6GLjLi93ED7fDZiEf32aHUgW3R3cfoA2cujBdmcI7orfNz2nHcLCnPXdcXbleWnuiPPgUE65PT5n0Obnol"
    b"RHcCXNxOxyawwQZZcXw/0e9SGXHYDjmHowAJNeKZcss6KFkLhJBMPmBk5aYKKL8+7PT+3qjA4YKBBmHpWNq1S9+6Yi7SrQdTlaUx"
    b"qS59/NG++MEP9/HeF2USo2s+znwlfvHlFbQt9fW8vkBqxubqlLY8Q5tilFWTflGGbPqCcmLzt7hJZ4RANpp3wrMdfHD/3g/3/S5+"
    b"6J339n/w0SHoQCxKKhnLRZGGe+aCNnoZ5Kc+uoYL8PIs3nMxf1aIm/FbmPWZU3eee649O85pz/TTF0BoaI9GqZ0/7P/wnd/8t9xO"
    b"M0dU4+VVHMXoAZpKtBPjUEE7uYpYWP68vHiRfzDa/wOYezGT7E8Xe/MpkwzjSKbxFCwZeZtLeB3LJ87pFxZwUojGI0z5nA26snES"
    b"r43BOZvahWnIt85ehw4IXyMdVcbbQC59oy/c0hfWUIVYmtG/vrl1fB0GrK/drDweh25Lnkg5mXSmPx3Gf4K45y0dJMCOxku5YgbF"
    b"YTRUdWToibVGhjEKSbWjJRoNuWLzJaiU+FtqfSd9Zi3bONg6KGkS3dm0sOPs6XPQWWsoRoA53u/U5x4APvS56wCvcnxdm9rQZqe1"
    b"R+dB/Ybpqsyf2Lr1ObzicpYqIJWAnKBw39vvg1r1ncjEPbMESoesOLD0EjKhrRf0DaQqKtRmHohyoFWeIZ4SXI5rc/qpC9qp+2AE"
    b"6NdGtdkzW+c3oIP64wmYX8espHMcc2QXszQltuxywC6wKqcIs3DYhKWdsS6YyiD+au4yAkbhKaS8oTSzndqmvKq0tNkmSKIJ/DJq"
    b"+aTyKFBon8ZfWTHOmwnTNYz7SHHKhKYGyZXIOVtiLslDH3pImaJI26nKPTGdnVmpqVR+MIcGO7r/4okcyMMMSJuBQY6uwujgzkCP"
    b"9ZPThUCBcRDEbVLRgMl6SGXZxjfaUkmHiyeyaEGnsvVqVR4YdE4xahS4IoL5vkZ5ShvNuUJs5UU2M5w650rO90lrh436msuHRYm1"
    b"iCY2V85gKDdr19rS0/L8Mt9a4F5d/15a/4ClRfP6s60ubu3lLzAwjEkeo2H35HO8L+vrm3YSQUlI9w2C4BJ24tyk0goSunLygf7Z"
    b"hDbxBM9UicxkU5WNy3i52tyY8v9Fw7uaYmqEtYPqS/ufdvW6122jgoaHffWCjc/aHupDX54GWxgWrLZ6DlOaGEvaQ+Jz3x0MAlcA"
    b"dhFbIRtA6LDcYf5Else0YqwO0wZtIke2lSp67XWe1uA7Mxf067P6tZvlq4t47A04TkQ4NBQ58yEs9BZj0TMTQP/dG6yltxtn2ERX"
    b"+XnEb8lbZh8teaNf21j2sd3RaD2L2rWCi+amOhtZzlUqnAqcwocCLfGMG+95ih+YgsVra8fYy4D557taYeHwLryiz31dWX2oLT9C"
    b"o9mG1ClWHcF4ZsrBjeEZPHmKNxjCqlz/AugKrGHtzJp+6gtXmzTJirCV2iko1ZwDeBrx3K5Cwqo3XyIRoXROyvD00eRIZ7ZcpOXZ"
    b"004EZx4Jds07hxbRLCDdU660gHfaL7xpp6NaNrVaqCLnJanX6Aflk3ky8qz35pCpzohXbwlBZtLpRpECOVSt677ZSf8hA6AbGzK1"
    b"0F3ljP7P1VuvC+CsDvrsYf98nawuveperU422SlGQHKNoNhEm0uCURVZJqQLmZ5hRIlNIHBAO8BPsvihXVwWb2oHr/iQU1o8KJ+/"
    b"rK3cIx99xHTOsztDeOqufMbiBFRHCzb65iobV1HBWLjLXg6HHgsmIugZssygu0Xzhb7gUcdSSmT5HICpizmlHg/P72CH8anHZn8f"
    b"rmVCQLsPtezssJonYuiTs3M4AtGolhuScb2tTZGRPrPQ5vstTlWDQ/yMztqUkCVMFLu5tob3f3MJYRhEDDpJSKPf1vjxfYnPMnsi"
    b"INTZ3tzlK0ksPY21FqCzKuLCb5SemMMoOuUQ+cgPgD65fyidLBXzhWB/YiiO9IOxMrE2kFkqLFB7m33p9ABF/KnovQ/jtWH4Ba8N"
    b"98LqPMrHjhoZUZ9kBoK8iBAOa21d7nVXStZedj7rDPWxl72sbMqnzBq8e2f9dLIG90j7M0PplBisD3cxApnsLr9GRZooGyoqTzDb"
    b"gukJpI3bCYqk3ZobRQzF1UwqijeKVRaX0eGG8fqTskWrX5zXxq7o354H7UtfmtlceYDXB89+BuZL5fsnFNP/oLy6Ub5/Wn90g+/i"
    b"goZM3+Um2D+nTunnv6usL7ITT94BZ3MHLXSycrTxR4B8hgnQ0AYnL6fhvZxKqHG8Hz6bLqZT6G9H3yVa+BNgt6P1RP5Bw136WFt+"
    b"Ls8cH4OTWA3NBzrvSgNoouQLRYF+aZ815OEb5wgJnkZ5q31pBmiMRyKbLmAT6ueXt67MyPwFSsQu5a0vwdbHAMylGfEKZgbsyaXz"
    b"YIkDQEPZRaetvMFobPkLR+7sFNAw+ojvzJs7+YAetE8Xp3BH9fx3m+tfCAzdmNbPwCyPcdINbWwGXb5WtDDRmPBq4q9Xjf069BIQ"
    b"1qTF7StncEUYIoZ2NojfHRVuWaQ7r2t1pShQX/ZtXsHoa6m8BDlXRdbVw++3K/Nqy71qCKhT/MnBxS80oh8hxV5IklXtsB8yat9p"
    b"7fVleggmuoYcFH+rbHb3lDgSEsQh37tiSMSQ/citW3nqoThIicEFEZbF8sVfD2R5Ur+R/KYnXEirmKPKN0KyUP3ybo8DvQU3rNo4"
    b"t0XQ1v4EqyKfs7F8Zl/6qavKIcbG/kIhX+AkVLyPhRtM4/Ny+pAevIgs64qRC6u9pSJ6BIODiUxRpMRyObNK0vZrRv0Deip/ky/0"
    b"J4qenmjjIsVC1oi0CAO6+JzCH955e/8H8f1/OiQJ/v5ErpTIEtR9uGp9ggFZXzO/ymIQBoVfiE4MJAqJftU/iNC2e7q5skbR/Fc+"
    b"2scbqB3iWIC4cOkqx/l0xHbDu8rxx9rVU4BfNrgxudfKPZAnIEw46sdjr3Xfu3sPHtwvEm/QdbIc6v7Rvq17F6BpZPpULM5GBDhA"
    b"KOCZO8kGIeb6VKTsoKQbUsVmV0WRqqN2Gy3uNugaY1cbre426KLjOtrY5W5j9YG2fr48edI9lDZ3ZboFCzOJ8OSCksszKW4MxuuC"
    b"eXs7iJ6UkIKeSTVbOqLol25oy5/RZ3/84Le/pQu/39t7wLoi2cx5YtyUTDlNjMuSP8nnjgxnfAL4+RblFFTpZ0/fLvo+ky0NZLgA"
    b"hoI1Soncx0cDIw3yrit5czggLV7ID8qe1w7kShJtY/D3b95599D+Dw/GcRB0qItUDdrf8rxOyziiZXy2/62Dv9v74X7XeqFcwNhJ"
    b"cdoRQ6KMySXcUjaXRLaERT2dRrUujyk3QfElvxatnwUF2QEGqlQFYV5TbFIA6YnOzlCtqoCM+4vNQc0ta1OrDjhUqSoY43ZjE8zT"
    b"7zbX1h1gqFLXiGTQ9eb70/s4L7aYX55xj1AWI/jR6aVm/w+PtJ2rWhxnxKlHMngP6Q8UhuypwLf68Il21Eo8CJHvX+qkoXdh/mFz"
    b"0j2UChX3j/BbEUmU7DSXclc7N0v3h5ktSuwSr8uTqlNTJssc8TLjoT3rgj5ESdqhqlYL0hIfWEfeLJ4j4o8cbAdK6Zecw8k5IQLo"
    b"SEONSRBIsoeU1eqxK8Krbr+xNOe+86yGfD+zcCTonwOFDernU+71pMY2l4eRkQqs263j980UUVEpe5QcYGu8jwHPH9lGP81AZHOh"
    b"srv0RbqKh/ovz/p11RbKVUd3BQHIoW44ArdWmfWP6VPNg+mq36R7NLM9Hq8ax9xHuurpGye3CvxEnZGymjm64+I84neDB8ewsWNW"
    b"PSWe7FYij3F+dHaxu9VJQ2001Uk8cCAplJhk7+YU65SmcikcF1OTvNUHNbWZz52qpBE6RafjKObM5gf0TmBgeACnz6M+NHMB3V43"
    b"vzcvEzU6ScHq6FChm4Ar3y/L+hF002C8uL1fWXyu8PQo8Bn3eGvtUmXxTiDgDnv0D45zJHBtlDl1XKTnNa4hDb0kuC+6g1sPV+XT"
    b"PhTl631YSB5CsRCECQuZgk9WP72XC8C0FCyDc8ufdRpAuxRzF476Krb6xVuPdaumfZsMD+QHgtZqJN3T8y5jaxOySmKNbW/OCsj1"
    b"3DvmhW3vofkRRx0B9I6AyFCDR2cliLaW+PR6rFnSAI0R2bVAc2DMtTxWdHW1cCCfx0CfTimEOtPFyWNlRQtjgDGSyCyjql2ObSA2"
    b"RiMyC2PvOectZnamn54E3oI+Wz7bQml10cH9/RhzHrLB+JZBbeYBxidT4DGCWXwscmafeyqfy5Fbx69mMU52c/WONjOpP3kCZgNG"
    b"O3z9tRJTtEczIhbizhX92l3y2F/lnsKHmxvX9KkxOrKPrniH06O2h0ty9CJeQw7vrNu9ZYbUWHwaWLQ0q8dG+O75lMjgKlRaXqVi"
    b"qn19jaQMYkfs89RdSval0Tlm0mCj05/q6RRLUVZj3OxGp4/DwUYjscdse1+ZSZ66lK+zzNcdZzjFodtqbc+cPUufWt1HerRTeNS7"
    b"TAaf8bJR5Dx/NUAKHJtJ/Hw05Pocfy7nn69nrh7vnCGsnDTlhjTYm8mmjaH4+cPVoreL35iBbpyBqjCcGUS6SY5EQ1XvO+2u5fZW"
    b"TYdrtzcg0Se+l71YhyiobzQ0El6ZzpY9rxn21xit3Oh4wGvgCAqtWEiUJvOlXFHcqERxn/B7D963ZGR9j4442KNjN1M/iwcNeNPQ"
    b"3IJ0bxq69wnF1qRxlEJfu8kblI7mmKmKA4xAYpX1dQR94gnG7Urnqn4YHePe8OPW8fXyV6usX8baFO6Z8n8vKrFmVTG35EhEAFBg"
    b"51AbQFTujemTp7VT9zkkVN4mFaOnzVL91ClxGnBmVptYVlqazcMcqHrzWZLzy5WTD7ZGP9VWz+FhyeWxrZuPleaoOMTIQ+FoVUDI"
    b"1vqsXa7jcsCTec0wGSgPiDE6d5yt5M2RiNLmoPR8X1xwZts+OW9w19jaPlq0trNbmkMNnvxQNOCmQZUuOjnKepy0ydjgwTHNNKci"
    b"/1Zq5D+OHe3cwcU7ukYCfh8ZKXukL5W/Ksd4a3OHVGNHo7IDL5QRBzADyl8dPXEuGTGuutbNnj17/FbOHvpvpKH6VmzRETbqve/q"
    b"ZQfWtlt+Ssujbv3bV03+6RVxswUKePVtoI4bCWvA9ws8FA3Uc+VTjRZ8vRqiiboymddow8qc699O3dl1a7SFHiTfRmqnSqzf8HIb"
    b"SNWVJXf9XygeJ+1B5rH/AU2L63RE+eINK9QJGf7GQ75bBU/zd0TpZO8ohqlXls6T0AQ5eGJz/QTIQdkGYYteHqXNApO3VrzXaqOx"
    b"oDjC2c2hhStAygJipRnwn/c6Q62IfTnSG7iCrqr1hv2lP1eHDGes1CmfpNw+4gpTbpGc8pNaTs5tlyzmFZXbkCdu/x8fZsVQSVIn"
    b"4JGd2nzKEy+otc61ehxn9XT6kavLyNMpufzs2TqlwyPkkxNHAMiXaPRqAt3WFNcHChb85jg3x3kqX8lUv1QSmBYSyTPFqB2qn+wR"
    b"gFju1AnHQ8IIMP73YbuheMkRAabKBY5uOHzSwxNOlStZ3XDEIRJPQNXuiHZD6vcfWf92RuYpBwWgatdauCH5SjvDgVYj670bolum"
    b"CVC+KW+rZZziD+xeOvqOcg7i5x2YV6ReBx2GKMgpYchoE0wCnenH16EcuQWHTpJ5V9k4Sec3pSOdIpqSTgPRqcpLbM5wECOWnFnb"
    b"OjktB68a6XEm2G8HAtM8b4/tnZh2GI9oRAGzMkxLm51oj2KtbFwygyo3V24BK7M1ili00vqFvHcya/v13XPkfOOvgdd0R9mkmY3n"
    b"ehPK9jw+tf3H/mqPpzwkX7LPSOr0ftnyqqJn2rYjnshJ+CiUcpjmOJHNprNBCnCXjCfakVODIbDIaJIblZq+Qzp76WEMU6tVrGEP"
    b"2ztENC0nDKB497IRrV6+8pmf0fy/0F4esQUip/Jey6j+xea90KovMs8F9qKLq4oK+GNUwXomxQTygnPjWGHbDMmtj1+458dJEdtb"
    b"vqm899odqZomxAadjp8DI8iZi9axF81bRpPz8C/UovohkD5GcH15/qx2Ylz/5iaeWFicwpMq47c219Yw/xlpyixeZI2Vr1l0mpbb"
    b"2tyhXsu7O3VEMuMQ7TdCikuI695iMRDUsI0tFV/5xVgwHNXWbspLCU7+MVHD3DEPY4nTc6H9PnoFYwn4RkRONEYpV5WdmIAMc1Fy"
    b"Ogov84hPaNqVs0ShkBgOuW65pOL6vXnivHUHfyefBMc8uv9hJtvmeu3uvcut0TE8+HLmujZ/2n5S+4o4qU0nss1B8yD5NCQNmtwc"
    b"Rha8yQbnOVXvgLHtX+vMA6hytzPfvozUz1U9jye6k1uJk4TXvhQnfcRArpTH55WPEwUKxD1QUnsVto7La5cxH1xl48uIdnFcP3Mr"
    b"wjdPKpsrk3habXWj8mSp9i6LlK6ef9ivwrGV1bjf0REDhh9gaoieQr6f4k6ps7/85S+5u/CDO7xNcJhADe9d58QYvzzGPRwBcDVL"
    b"MKSsOj0z/+8uZbIpdKUHjeGbaBB3bdLpLvnUML4UJ4VRI6LqRmbR/6Cb0mu409V/UXc6nwAvJAbjIj/59k/Xe2YcNyA6s467s5hT"
    b"KIDnmSbzOiwpMTnfK9EbE5fROF+IWwRDnnddkCpoNhlwK0h8c4THiyQzXO+XAqrP8V26FsPVTzxQWMqmm1CGNmGzdEuG55DClCKn"
    b"KZkH00Fx3xkm58npP1JlA95+8YZ1t5XtyivzPg7vNnI9+aqjgffwT7EAj3STUpNAnO/QYKGZVTybtDCPwH2nlXrmNa11J8WwGtpO"
    b"agxxtwcjV4BorNKH6pkirD5sJ1+ErQ+OS6SdmTbIXSinZDGTtAiXmw+LcAvfbQlglxCunfXELomNLA5VBi+jT1Rv9EaHmqYL0bu7"
    b"VSUinHfww/K7gdA2c6mysqYv3NYmLtdmntvNouHde0NKefOaOu6AeGHu7H3pgteS7231WdO1WLN31JTg9L2+C7zXl2kbKqp+7fjW"
    b"5VmM2X38LV3xYM4L3WZEN8fw7eO2t/4UaE1IT6CydFf4K+dGK/fGxC3m393TZp7g0fOlJ9rcfdpC21xZ2AJFdn1RIU+HSFdbvwa5"
    b"XQXPvK8JVZgX0uvA+CjfWX0hLS6gzz3QJ59rE8uyYv/LHMz3i+tqHmvCrbBVN+rqi17fGp3cunpCv/Qchq/NTuOqf3J968qMNjkP"
    b"j2CN4dvzy/BDXxnXLy9rq/fw94WTm2uPtTvz2vKM00Lz8Rj09BfjauaTdFD9pNrVDeonJOWA9D/BCY3Wne0av4va3PGf4KXqsehr"
    b"La+1xnY3t3piB90+n+AVk1a1cKxn5LcBJyQlWuP71t27Xmv7f9Vde1MUVxb/30/R1Wo5hGEeQJBQwa1syt3asrRMLPefgZ3i0Qgl"
    b"4DA9bOEaUmgEBmUAExFBUCTEx6KC0QjyyFTtRzHTM8O32PO43XP7MQ+Mm2yqEpzp6Xv79r33PO8559cUCHUNn3aX8hVFfKMnz0bP"
    b"nD+N4gH5uXRbADN8e3o1X1yNnNNbWzqvhP21w5GTWquPPtcNV6lVftO+OhcKnww1eDdvacdWkbOx1j9ZTVvarcbYHNrCkE+eLdZF"
    b"7tmzFv2jQmv9owjugsUH+fUl4979VrOzwwrc2QA/eXfzD6uHiBKIttS0SoMQ7UNhpf4UjCXUEBgaGiryQpHCSFxdcDeRUAMLRbl4"
    b"ihaL6oNdXT1DZqodC2ncg80hP4lsO4wIeqooSdaiBmNmKofW+YK89zNgwT9eB5NdhVVvDMWU/2wq4UDtX1UOOMBmz+ewpsfmjxiY"
    b"YLY0Nl7iUex4ylhNGTeWZWdWe5uuyfg0LQEZa6bWXz98RAhDegeBhGuWtOevBc/YgAPqq76uNhT7qjbcAH9pwF8dxwuR+sbWyKmL"
    b"rdArPr9AZwN2BR/2f9+Afe8PUMob9niW8oBP4ejwMfS18ZQ6THp034BAuglVBQZjMUwG9yvSRcma7BoiQFMCFxogUecboACKAatQ"
    b"v/TmVS4xSNTPvLTAZ+CPPYvkXw6WAU+tRrmGKwhkPCy7Fx2T2BLwOdekChfF57Uitqf2aaWe2qdZKEHmHA2rpjuJmGx2eZdQTW4Y"
    b"L6dh050+9ffg6bP170Yeye4h89S0a8hOAJ09OkoqK82AhIoghJ7OIYkaBvucacawQ1k48LNRGjQrhJA7YrlmsFLnwnVje5pUgGQ4"
    b"EDiDQQ6TE0JAJOfyD59wHL6jqM67u6NK9uHk/tKK8f0rLpHDlPPLyEx2cc3Y+BndwLMbdOWWsfcdy6Hs1o/ZB99ZMBTW0PAAaGfe"
    b"HMikNONmjOsu023QIshgduIput9I6EkNahRj6gGmFdzczSZn1OzNp9m5H/a/v2+kxpXQJ7hqx0MNp/FfWAdEZeHhZu+u4wUKag3X"
    b"otg0Rp8wJ4FulHp7NGsNZlKJSZpJ8TTmFh9gq+lNqvCdFBmF5EQ0pteI6Tce54XHCaOulcbjgUA4VGd/Z4V6T24a06n9R0kRZ4Nw"
    b"xOm7MEyckfW3NPLZUT5rRlcsLShmfdAkOtcKNkgQN4tiTF+Ddcikl3KziLSS3/iG3uRtZieV2V3m82heFp75zF4aboDubAEncW+n"
    b"LAYjofCHvVkxzoXcFJrZCQCGbWf/eIttj2d2pqx1yL9Y5W2GeXovVvEFxrcxptjc4DxbKCDPnMFqCo44mg/KyCkze6iQml3QHezv"
    b"T9COlk1p5+UmDyqqYuNkF4DKXH58mC1pPgtqqlWhq4yyKoH8dmCtHE33M4qT+SUWrq3jz1YOiy2PBZox2l2kVRb4ma0djI3gPQsb"
    b"G5gGkw7yClis5JxFQHwPLuKLb2Db7+/NMOXI7JMqSFiueI7MsCqsYinqpRXoQHAgql+A1yceg3Wcvfca86KAV019i2WrJlJyx4zR"
    b"2081hWzVIfElHXa/5ylPqWLs2LFZL/pjuQ5xZQc+ZtfuyoNFSk1rMbodVV7akJJ8ETugJxE51gVaG9llx7CINMjzMF7ns1RkIMeq"
    b"qoAKitlZ0Lmjk+FoVFzCg9lq+swFq62vjjLVRY99xYL0+MXZnQbcQYsjpDifBbodK+auNbNQfFQkPKZjIPphAUuIXz1O3KBv3crJ"
    b"M1kR19cW76aaE1R10GGJauX4CCxXjp+ZUIq4kiwqwhYu4Clp48uHT5NmAfmZyez963ZyIeltaslgMHIFlh2mNSRGpkciNyBJPO8j"
    b"8gRJQHS7cB31Z2CjoTCyUdAqco9TrgJvSsHmDLL0hvY85vz4v43Nl8y4ubfM1qqllqAf4rNYTKFC4jfzP22COEe15clD/LuMGgIG"
    b"Qm2+MHX5chRrRqq+D9W667z/ToTrHV1UdNt5byW4CfriDYVJppRP+qm8BeU646W3vXfFuHZLlfdkMB4dWQxGRQaDJiKqs/B/kXy9"
    b"mEXPwG5624ePfPH1gbiOWs5L1KUWZUzuIUny8ABs5rBSOCN3kW657cxQPe+xlxkm0rWZ/1A7OEanm75SkqZXk8WLlmi7UJA1dRe1"
    b"y+X2gLX+KO+wJQFeIxkckxEYUELqbV1aM0UVVbJZf7XgvRLDI2QPjF5LDzvAHrQ8qH7F9Ie6M5EPCw+isbqANg5rY6BDTaRAq8Kd"
    b"K6lRIpqVeTgYdVuPuO0hx3L7OlDDhMfpVfZ1FxVMC8omLFazAOUdalJqhiKh1irHvrDeojDP5z/PzmEk7BV4zjAM4fAVmk/nxJkv"
    b"bTakAR10rDZ1+P2GK/Ajf7MhFzbL+44YOshso7P8Vw33sJKb/xmVg3x6dP/eZtBYfZpL7wb376ZB8Adzj3eMG08UY2l8f3FEnFXs"
    b"PSPgCUxAzd5exzIBdpXHDDdDu88RfGIeWJgvU+Qd7aRgnisgSahWwXOM9BF2/eaPxurL7GwSg7uTdzI7o9nFCX6p3PMJa9x8sMDU"
    b"kV/fzKdvG/fuZ1Mr7IrhowaPeMDyZya2mBiy31T5NLrJMucOlT9COXLkiAnUbV6u8rtPSxy3YflIz6wainrB0F5RIz7Ji4TJzQ5g"
    b"0RvLhIg64Z1JgwCUKKNkABYBdghrFb/UrjV/0lgXqvcr7YOdwCybQ4G6jx0JNlMroKFS9WwcArtQ4K8FXgnD/KTh1J/J6zL3Bg8L"
    b"oA8dBvoq/3gss7VNWWZJGeA1t/1ICeuypEaVWmBgUjS/QEqqKyAlLRgzj4zkPKHr8K8MT5zZXci/eArKdGZ7EhOQBDDTXSO9hknV"
    b"6+vQLXqycNCjK6rDPbY9hWWtabaN+SfGdDJ7M20kZSzWJLuNEGS2AAML2xOa8txjQVJMwXsDLMjh6JFhWwpYoO+D1FQpZAs+BeNA"
    b"44MaSx9KFEQQXXx5Y/V6bmbMAudjVL6gsXvN2NrK3XiTHbmKBdF/2hBARfde5568QqIzZ8OcBMVIjxqph9nnO8V9Wt1mcSCx3eys"
    b"rTuiftnWf4EKZ2GNxISmN4dqjnaqylHFR/sS3t6hIydCdqA9+3SQ52lgUNMTujnB1lZv7iaYc62tzxFd72vwK+GQOy0wHsBjvEEs"
    b"PdupWU742lDIr9SGGjzha+pDdUGEdULOdXse9h0WY9ldyN1/tj/3Gnbfzfzenmq8mBSQYMlVnvDc8lXcwStruFP3vkOQ4PQas2N0"
    b"Ci9Nw+QjxezMW7v0APV/Ax29l3TN90EiYovnuV64lLAdP8oClWodxgM9WGhPsFNfXe3xhsaqoiEiVMS69Jl8T/+g5nkDDqW6mQyy"
    b"jqJBUnjTiWZmf8Wf0w775eLvONcSOdOAlRAxCJ+dQyRC6ANh5n2AyspFgYotADBGHy6Fk4J3yFhfWJFYIAqaWZudBVJzShXCz2ZG"
    b"g0ho3+NBI7KerZH9qyklSIsT/BS6OMEay/7IAh8iAllwM6xeujQiU4bsthc8DLj74rPs4jYwZ8HhCFkcuRo9FbrNp8eNmSnFhUia"
    b"ST/M7Oy8G7kN/7HwwQr/pHeAzoZVPub3UBBwHQ1QSbZnmK866sLZFwzWqS2RiIspUsW0XboYbUsQPikw+7oivN6G5+HaiKx0qUd1"
    b"MXdHdWKmEhA2escptrSK1sa+U3WZgZ7zBGTWA4n4INi+Wv8/TSA5e7mUNVjA3CsqmEWz7+LQEmt2pATYGLRH6pSdIzc3Ax8OlTff"
    b"vYmyPEG6iJFA74olrUhLWEpCWfh4BzrZcRT/Fnh3XXFN75Y1O3bPYA01/sM+F49TTVBwWHH+ZWQGBA5YooxziVJofYmhlH8ZuYUH"
    b"m3yCYCmehMln4vm+VppPKD67PklnzjYa3EphjLs1HNbzJbUf1SZ0Zt54gqEByTmBvpJayd7ZUKiJIL8X91FfoV/5OvQ9JQ88t3ML"
    b"lEdZu+PrmLCZWgH6zs49Fi1BeUFp7asPh2pDmInDz8aKarfXsUTb9Pr+0jJOABXiyd55a+xO22haxMB6IEviTz7vtajiarjiG/sJ"
    b"7RUWWM/oulSBX6qQglPEy6p2JxIxvSkYjLX1i587+oO64ArmCNkLW+cC+bT5pNhrhsCYVBmhy5n64RUeXNHUVAiyWVwgH5CQCQ/U"
    b"R0PkGh6iCAWYZs7jR7Eanb3e6OUqlrXzSypPNwOT6Vq85rMLbDye/Tx6/jPg8J914OhqTvYD56KMb0WFJQIdJnHZGXGnfql1aXEt"
    b"jvd4rZ9UB7rjon2aOcpQANn7bKZFh4Nxge4tEO5R0HdcdMr1TqRpPx2OuieLfcwiOM0LprckP/JE7SUnhGXxAn8SLAdjCdB4A7qc"
    b"eWRZm1xacXQFxfHttyBwWJPgmlgsduj0c4GtZGN6Gc00Yag6DE72HEmGqeAzpomdvfotMBW0ekJs+00ibiv9pLybSGLgE19P8mGP"
    b"leSToDy8YEf3YP9FihsAJpJ9mHQOwLH5i/G0BcGbQfXYHgsyMBV8gqt2PiavMhcLs3grYswm54Sqwkz2Zhou0mCZK46l8uuztuEh"
    b"+tneLJuH5J8pKGsYY5seBx0I9J79kRHJXp7MpJfy61fz46+MjVseqHROgWEZyC7BVmQLVUijV1SKaMYychjjrl8oFMDmoeanNrEY"
    b"ANnA7FmCecICOck7MNOEFlEYdU9c60gQjcu9slOnk2Ko6Z3gm3g5F2Onl2wDXtAbLSLp+SHFFbzDinurunboAtYCYmaAZX/Q1EyP"
    b"gt6KJ5BjKdBP0ZeE8MJh05VBui5i7tooyFl8bn80BVtOHNdw/3jsuLtg3ELXnMjnS69h7upWCjYaRSmlOFZauBvGXsFYScdPWU4G"
    b"zzxtmaWR0WNNoOTRknZS8URusXAOWx1NgqUfwJygQkmEFru6kNuZReH/0lk9gjiFRJXm7OI3IkWYB3RKgfHPCOOg8gjjY/KagHe+"
    b"dz+/8Y0zSomOeG9OGEtzlvOghDrEq16NipEYQG7nuSjmxMaJaQVlN7by6UUlfKo9qCvo9F1MOpMp4xrRGWL3kfe6qQIaJGinQ+7a"
    b"AZKBEdcugAoC8sdF5X7zkc3i3yKgX51lVtKzlaSEC/PTM62keEeeLEN4bMGe0iuwpYqAolhswUs5GD5gMLsYeQl3MQUiTOS2HzNb"
    b"xkOF2jpFyFMPBzEKbC3uAOXobbsg/PiUN9kT+wtckWnMyvVlZ+7CdTlf1S4MC9muEzZQCOiRkqE4o1RtqnQ5xLCGPTvjrNRynYUr"
    b"60xktpbprBYhrYfK9iquoQ0bTzAeFCl4zlwrKYsaRKojhVokSXPwB599i1JayAUmjdE3mb15PnKxzk5cjk0pqpc0zD+BitkZB6Jp"
    b"CQx2tLCNoFrLfxCwsVLBWmZ37+kbK3JiXvrUnBtiPgX+LjvJveInxaBpoG39l/ov910a1Cl0g1kghVtQ/IX1sQLTpZQucv5zXl/e"
    b"aG49RB2uaPHAPmhhgfnhVs9tTv4xFlA2Q/6XSycHJ1e+fGc5fISgp6JfnjTX8tculkdUStHVkiecFCtzakVGsBSeoZbHF5YfT49k"
    b"AeUzO43YO2z9oK7xUutjnTBXuDil+sK0P85sM3kqarYL1xyH6CyCVU+ub2EAqoHuRJ/wNfAAj1AiIgmdavN+/Nn8iJKIDribDjJg"
    b"98uj+ba17TpSd1o9LMLVsrLri6/dkku25kFaffE1HrVHkciqmQ6rZT+gI7xyEkGEJlK53RFjchuG71RYvb27XLldDDBS2+TmEKh/"
    b"2ZwRwtLmiumBuKjvUA1Ms9ajGBMpuNiHWQgiGqVKEJGaMAX/4XdcQLyFPXr4yT1QPeEwc4lFlTNwZdavJyRnVckicXFHJfjKmBnH"
    b"z/D6H8Qy9qJiggpvOsggzCgeecuCzqwNS0+K4fYrLLdt7epLVMoQ4cLUnByYHzeZAYQchQOb1dyqvdrfOqsx4q2aIt2q0XSplpmY"
    b"G1ECfYqD/RziRs+I1HtJk8IO8GCYnb2/9aLDCNxeELfIkibuRLNS18TJAtKEuWlbYY+9whuK2YEcTgEUb7nJBnxV5n3JMeCmTqov"
    b"TcE826FWv/gUtj7Vtv4WpOxWF/8/CNqM3zs4MVdAyCWJuBT5lhoxjDf7aja/PmYk1zCZhD0ZdLyLQKGHYL6iUd5yJBGj0b62nn5Y"
    b"MB6bjtUNzsV6Cp5vPRbo6cdFvmLG1CHaGS5cLCDDUBYOG2Nx9HerDHjLef7Z2Y0mlaulYRsLYVOchFvRDbYfC7MlelSgCxnYsfCN"
    b"o7iFF13c3dJPoGoM8GAVSx1/mNnezqRfZHbmM7vLaMiLtxK7MRawV2xVHS1gCBz3glVbqWH75agoYiSOoKy6g9BlhJPmpXcRt8Nj"
    b"Ep1aVxuWWZOqEBaqJFUROUox/aJhpOjdrRiuEZangAPApMmXRoQhdVzwGX8UnfPTmKbcQ+/q4UmSfpRNCfOhz57xqSj2S00ihXBB"
    b"hDH5yn7dKp7o/gnfMdLUGIKV/S9ghPYq"
)
_EMBED['hg'] = ('红果_4K融合版.py',
    b"eNrsvWl7U8eyKPzdv2Jd5U0iBVnW5DGYXAMm4YRpg5N9znG89cjSsq1YUyTZmAznMUkMNmAgYZ5CIEyHxJjsJMTYGJ7n/pQTL0n+"
    b"lL9wa+heq9cg2WRnn3M/vOwda61e3dXV3dXVVdXV1a9orW+0aqlCOpMf7dEmKiOtXZjS8or2vyuTw4Wp1nJhopTS4b33T/wH4GrL"
    b"t6vfXNfi72r1b+aNs7O1udnfn81Gw9GO1kikNdqtQZrx9Mnvz+Ygs7F8wVi+//uzq1wqVDwCeSfbtWJJzxaSaW3t2WVjZtY4c7H6"
    b"y1Fti2bMLFRvfVc7v1L/+QG+fvdT/fjD9enPjeXz8Fp/9Ny4cxxSql/OCvCiqqvrM1+vLZ8DVGpXv/xt+pQxe8xY+O636Xl4qP24"
    b"srZ0mlNqP982nl34/dk1Y+YBvNZffFP9eqF6/mlt9dH6rSdrS+frvzyGlkEGAM7/assv6r8uGmfnq6fmAHLt+k3j0TeMIcCvfnu8"
    b"+tMDQKC+eK/6xcz65SfVR79UT99eW5qu/nCLgD+vPrhlfHPy92enqtfntGikI6xV5+aNY1eoolNmRZFwV1irzR2vLp+Fj/UnM9Wl"
    b"GSyEwKAdjzHx+EPjxANEnzpsfeVy/dEd6DCCCnlrz5ZFBZee1M+uEsjfpj/HQSO40A/V03eNM99Vrz80zlwGtMcK+dHRiUJ6Ipn/"
    b"cCKUKuS02upX67d+qX2/CB0+8lG+MKlntb5iUeMqoSwD/FOJaqQEFScSIxOViZKeSGiZXLFQqmjJfL5QSVYyhXy5RSQNJ8t6R9x8"
    b"y+ST5VQmY72X9VRFvo0ly2PZzLB8/bBcyMvnggkw+3EuKZ9LyXy6kDPfdPlULqTGdRNsuVKasCopHzFBVfRccSSTNYulCvnURKmk"
    b"5yshbpmZc/TjTJEbnSpks4AyNlG2Oq1/NGHCmJjIpE34YyU9idPdTMjkdBeYUHI4JUHtTRaLmJ/yjFUqxVBZL03qJfl9O/TmOwMD"
    b"Bw5ileXKO9D+rF4KagOyJvx4iIpIGLmsLDyR18upZFHXkmUtgR8SMsXKGyomS2WrvncG9u45QCmcpXIE0ZNf+/JHOHmilIVx47Ly"
    b"I70kPioHtY8mChU9iJn0PLA/fqTP1shRc8otldKRnhacW9xJpSPFSmG0lCyOHQmNJWHgK6FiKZPLVDKTutn9SDUwUpssFUplimN6"
    b"ySy9g16DWjI7WihlKmM5QDgHSJZb9KmUXqxouylff6lUKDFqXJ/Wq+0r5HVKYRiQYgGBF4Iis9kbtoNQDIlysjf7D+HI8Dd4aYiA"
    b"mcMbOM64ULmYSVugD/EbjjtSEL9K+P30A5TIMExg+M+aM1QY5478hC8w4pWxENCsnk/7faGQL2B+fjlUsIQ3OvgvlU2WbfmtT/iv"
    b"CF9bgMPtAta4N9M28P72wpQGy4q2YywJtFc8otVOLxq3v0Ae+mLGWLpnIxHgwsadq9ULj2HtMs48xM/FI5wBeIsuuPHKTVggjBlk"
    b"xVBg/egLY2a+/viL2vkHtc+f1q79DFx67fmN+i8XqzeBaU+vLT00ls9h2cyIJI9MWQPuSCPG+MMIJrb37Xi3f99OGEmfipSvRc9i"
    b"SXOkNyqsooyFy97Z8lDe19IiOvQAsDjIEIl2cWafz1dbXtQOHKnAKoNFW+ETNHft+bXqpW9t3dKmYoudDb23tvoC+gMaDXBaCGAC"
    b"SdRvDlZ3dzASjQcjEfyNBaPxaDAS7oT3SDDS3RmMdwXhIRwLxuFbezwYjbQHI52QFOkKgrQSjMTC8Avv0Xb4Hg52dQfhazQeDpo1"
    b"RDqhaASydsB/nVC8vQOesUr4rxvSuhB0LBiJdwZjXUGopAPx6AS48WA7lgPQ0W5IwmoRVkcwDq8RqwoE1B2MAexuyAtvgAlWFA9C"
    b"S6AFUUA22hGMQo4YtLMTkiKdQXiKRYJxaBR8wiaHg91hqA5aEQ22Yw1xtRXdQUAgChkBtUgsGkS0w91BaH8MEI9CG7B9ABY7DCBC"
    b"p0UAXntnsBPw6Ah2YY9hq+CXsICS7ZFgR6dVCZSGlEgsFuzA9sJ/gHtnsCscBKQigFKkoyvYBTmgh7AH49hr0JtQB3RqNA5thloi"
    b"gH4Umg1goKui7dglMauSaASHDLICcKgh1hHsxr4CTBAxSMPhgSZCr3RgU6BXcICgf9qD+A2GAvoiGg0HY/Egkgv0YASgdCpjHo0h"
    b"GtCzUFU0GuzG0QacsBiMKXQKfA4HgTA6glg/YoK0BdV1Qm74iE3B9kdx9KAoDFQUMIG2WCMCnR/BIQGawBGFLgNRLdiFHQHAALkI"
    b"ESaOSjyI+CDygDWMIOTBEpAAfRvpxoZDn0WRwAAjhbKQXruQUPA/JJtoEMkYxwCoH5BFUgUw8SBMFiDiLiQ4KIO1Y7dBsXYkPhwD"
    b"KE4kAkXb1eGABOpG/A4ECggBnUZjSF5ANe3BOHYijjQSJ5IH0h+Ax24ByoDaYaJ04BjCNMUfqAMKqsQLaEWj9MqrQeLgjv37kA+E"
    b"p6BX4U8E/0TxTxz/dMGfCH6I4p84/unCP5Ht8CfWEWBWktZHQODM5DOVRMJf1rMjQW1cP9KjDR+p6OWAsmKNaCBm+OFbQPtfvVqk"
    b"w75WlJIgcWrvJ7MTOq2ofp9gc1ohnz2irF9YRShRGgfE+VGfKoK0RYAVjERqE4TKJoRDZtphSMtmyhWGZi6ZBVgktEwexdpR3R8P"
    b"avF4wI5+JRzUKhH4Lwr/xQDK4cHW+FAQf2L8E+WfyJCtHPRKRntVi4MWoIXtID3BlgcrEQAEP1H+ifFPeMijrPY32UIc6cGM1tam"
    b"xe0ZURBAEshorVo8oL2hxW2fD4f0qQrKEP7Dg5h1SPsb4cRvoNdEKCWipEQpJaqkxCglFrA6tKSDEJ/XDvN4/e8yqiapnA6rW9oa"
    b"wSkUyv3JHuj4SkBr3Ya/PU4Qfn9S27pViwSgCqTMgPYa/O7ahR0Ln/ClKxzQcN1V8nIehVxA/sVlMzGcBQVFEA09S7LB+unJTj9E"
    b"K5RRaZxFmqXxRjQU6XAQUHkwM4TjVRqHB1upUj6tlAsCy3MWhfoGBSUPDg9RoWEsUh7yyDcYJoppp78RfonwW5z+dnMSvwB5uQgL"
    b"krs4DxMfU2InJ/EL02gHP0eG7HggfillOgXcdJ8BVFMuasR/SRiYoJYCGkzTdMhQHRkiRfkUNZ9iHtMC1QGglmH4LwVTREu7skxg"
    b"FnfNODwVKMBdLcgTIQVceYe98nKN7sypsFduxs2dO+2VGRK1CXfejbsHW2r1qA1AYWQEviL1vQHc2jWCzYjZQdAIaYumkPVmKPZP"
    b"odZ/gFJfYsKincjWPsGciGH4ywqfSesvz2ewXG4i68dxcuBQhD4Ku0YmYWHd5TW3RqCvX9Mi7i8M8m9exD+WoWnD/NRjavRqDubq"
    b"Ve1YxrtOmlnIvT3m0bZtICvYJQXu3GLLP58TuwbWxY+7gxpMnNaIJ0sWxCuIT1Bvp0K8EZV4gfqa8Np2hYDFBBAU3K1QcGxoqOHS"
    b"sLvZ2vBPnOz/8yyfsOuVkwgk234UF/B1mF63y1esA953yvc0vXZ7MlYWflSo3Xao/Q6o2+1QdzaCGrVD3WmH2u2A2m+Hur0R1Jgd"
    b"6nY71J0OqN12qP2Blj+Xsv84VW+Kov+YsOXi2i0tiiUG64O6KxPFrO7/ZBLEUq4mqE1iTXp+IqeXkhXdby8T+AzrciAUbe8IIHyS"
    b"c4toqU9VSgmxOPgtbQWovjCRr+gl8z2drCQbrBXAYNESRTlcbfL5WhQlTEANaFttephIxonIT6HshxPAVkEdBggfhIUWZhmxPAsN"
    b"9kQ6uFOTZGZV+sNSq6C98CmDBv1SIZfgPhcAgppvODMqKitMoMCG35OlUvKIn1OxP4HRlPWK1alAudg2bH8ApGR1zMcRD8AmZJfz"
    b"AYlQpSAqx0ZyvRaxM5aYD2c7Lm1+f4SWuWgXdD8kWVnHJvK43GD1g4xaj8AQinZYVAYNkkpVCibZOPNG0FGxJR9nin6CBO9lgYiN"
    b"LKG0g3CGU56Ek5n8k2mG+hVUVZVgME22uUfJ1ar57UUCGxJEsaRPkiI6SfQja81MBjSUADpYhYNXb5psTCaZTVEIEYRsSqYn4xg0"
    b"6GFBQXYJziFwKGOLEnmREAAWWpRjC6WD1FSFyETLCVTzAYf6/xsZhc1C7TSDq+Ipf8CZwgZ1v7XbEgIgNMZi7ya0Y+CgyX0CIbOs"
    b"32UbMD+FJoppZKtMTFuUDyOZfDKb+VgXhT1QthnfFZYlt4VMM34orx/225YIQDqofN+7f2d/ApAPQtflU3ov9BPMsXymkklmE5No"
    b"teoVzTKhuJrE1cpGc4PUAfdcCcyR5SG108J/x9z/55DB9h04tf/HKEBUYR9/zyHfviNIXGejUbMPBZaxBuzQ7oF+3OTBfeNyT1ub"
    b"y1XAhw4YZxbXp+dqXyysvXhk3JlHTwxySjBmflq/tPDb9OeQwbj+oLpwx7jzZXX2ovbO24mD/Xv3DwCS+/ft2v124r2De8SGmnHm"
    b"8vrxM+sz87XVR+jp8OuPuOtGW9Davxzav4/3ztZWZoyZo/VHS8ajy7XVr9rYocG4edM4O//b9NG1pZXq9eXalVV4NeYvGF+fqs3N"
    b"Vq//YJz5FbeelubXlk7WV1cBlerc/fqtU2srK2urF+ovrtcenFxb+a727VGsJuGJZq9WwMV4MlMq5EOjesXv88oGU8znC4TKlRKw"
    b"zoAHqIEBBNUBWkOsIxwOhT2y7N29L/F23wHM5p2hbwCVaM9Pe/bveBdFPrmHHzq4B5m+FyaHBvoG3sNNtU94w07PJ4ezetoHc69Q"
    b"yPo9ewFmg68wDllw85AFZF8FXmGZ8uloA4dnZDO+ZLGYzRCwQRCkP4OhY/+d6rfH64vHjIVL1Ue/wCDVX5yFYahev1k9+az+3UyP"
    b"Vl0+W3t0y3j0ZP270+tX/tN4dqF67nT1xAkosX7jNlCIG4y2tnQaaKG2cr2++Gv1x8+Ns6dqpx8bs3fWlpbXv79szP9oPH1SPXmv"
    b"Ovuwev6JsXqhJbFz987Eu/3/hgSe1iczKd0Hc9SXyKR9Lf0Hdh/CWXTgYP+u3f9KU2C0VS9mysAEWicjPUT3RHya8HrS6r/8Chhq"
    b"k5l0AlV6rXr+aXX2rDYZSYRCISDZO7W5U0B+6EfD9Lq2Ms/7m7hTvHAJSwryXrpTuz9fe3YRCHb9i1Um9fqLa8bMXfYmWj/3/Pdn"
    b"19jdyDjxLdLypSdrz64aK8u170+uLZ+qT89UL39rPP4S2szuVVwTefHYq0u8v3tn//7EbtzMLek4p4sZ0BNKPv9bPR+kt3wK+A/2"
    b"tf57svXjcGt3onXoE9qQ/CzgMxn62CiuI9Bs0T/QgX5aWHrQnYOZN5BSj01EINqSVYdGJrLZXLKSGvPDlOHCGjBkZQ6R1iEdz6qL"
    b"Z9avHavfP7Z++yv2rKqemqsuzVSvPDaW79VfnDeufYM78Ddu1U7+AD3C/lu/P5uFydYW7wq3tcfDbZ3RcBs6R7Wx49Qc+2EBaCiG"
    b"W/a5ZCafmChlgSaGk6nxiSK9GGdOaTt27iNqI9jQ/8biseqNs9WLV6A/6y+urB8/BYRgorO2eh1IEECzFwHgxehUr/68fv3v6Mh1"
    b"bMZ4fHT95k9t0KL66gPglfX73wFQLVHSD8M6pCdyhcIkOnQZd/6z9uUTY+bB+hcP1l7cqF240sQTi9zznp8zji/XFi7WLtzVGnnz"
    b"wSSpzj+qXl5E3zZyEoNn4+y9GkxI4a722/Q8s07j2DzQEU+/2q0fANE6UOiJazyzoIshBRjo2vKd2soVplbjygPoXkY0OVEpaG1a"
    b"IY/ugFyV4hDH2CLecsSugSYCWauPl6Bu87OYJk9vwsqC/hLK0oGLS/zd3ghUwk9hrX7vWO3aRUDNmJmHSckcXmCUoEyJA/v37N5B"
    b"jAAR9MnkHX073unvIQvdIFKs9ilxPDRIDNKDmRF4xQ7gJwfJO8HXNgmCdKHUpldSyAXbCumc+Vw+Uq7orlelgDqvxg4nxvTJVKJY"
    b"KgyDrGCfSj6frzr3fe2nldrKTXQCBUmfF070GJx7vn7jm/rqIg4HrKAw2fVCG8LSeIBgUHB6XHsknCuk0pHOlPQUSChHUPB3tc6S"
    b"Q2w+Pfgvn8yRjgTLI/YXwPGbsCwJqbFHDmvk+UomP6HbzCEIGJGhCnqce5AoCPrxEzCKZKlSPgxim9+X09OZZIL6pOwLaMl8morD"
    b"wp0WOUJTuSwozG5rngsH9geqjHHbyD3pw0Imb7UuSLDt5itX99CeJNSsFYqgyCEUGP0SkAA5sMES3esj/11MwRW03OvLjOYLJR3R"
    b"L2sj3vbnCuhsgNdICNd5vx2F5l3dsKmvaH37Dx0gZye1F7G/NJxrV78E5qBt3YvfdhDRYet70Y9P792mwZJcW3juMqFWkqOkzeoo"
    b"+aaT2SwsMFthhbHAfAr/wW8p8MHw4N+2Db2xDXoCm+e9D+CzCNpHNADAoQ7vXvJsJ/7L8ZpXBtUblp7S69QSn3/wb76hLQHf60EE"
    b"6bHrhegmiCxhsudCo6XCRNEfCSBeOdb2ceHKFg7rJX/AC3tE2ILykkiDDEXTGlYg7e1CYTSrw6L0eX36C/RJPv0YncqenwRuWXt0"
    b"yatuv2+UCvmwy5Sm4HI7MpIr6qOOL57Ykc0ASpQLIxUPSNabbVqmoiGYiqUCSFiBZmAbFC/kpkICea+Z27TXhNwxUBLfxPuuJAyX"
    b"wnDj44lUsogSsJPbFgvZTOoImvFBQrEvG9gRtG6Y0opt8EFbEMU8VIf4uzDB7aKOrXBmhMpDD/t9EVwxCnn8W4F24O8RHfibSzs0"
    b"W6mWDlPpkRH8GcFm40O+4FGcO0WUF+0mEFx35OUQsAHg6sMviYO6HA+Gh9B10XJb9GS3zhK9XsvpJlclNywLOZs4a8+H6zgm/eW9"
    b"vj27B/4tsWf3vn7LedHvQ6EHm2+cvlk7v+ILBEU6yqSYzt7/VjrIq5Cs+UCZsaWDLEvpwHmN48es9HiXSP/laO2Ckj/WIdK/Obo+"
    b"fRPTAyBMCZWdHPyrt75bW50XBwqusoCNQu3fb1nC2qUntfM/aomyjj7niY8mQAGoHNH4cILj2IE8PMHSo3HsSnVhhc89qMcpjIXL"
    b"IPji8kK1g8BZO38TFCjIVr9/lIZP1JLIJo8UJipSfNvZv6vvvT0Dsp9RiKOubbH1fGJf397+xMD+xF9MVfcV0ZRb31UvP6/dWYbK"
    b"AJv6uRvGzBzLu2p3gLaGCx8WYelLjFuPZo4kF1VTYHarb+PqG/2a7wxTjDmkSioQow0pPP5ymCGBBp7LiTGGRB51ObiQwMPN8BS4"
    b"CE0CZRgITkJlOBa4GKNKsECNh1FthX94NsdYOGsez+lB5cZY+M6Yuw8qrHH3khDYMS8U2VMojB8oFTSgMzyes/Dd//nVPEMD+dEU"
    b"8OyMSS1BDRSL6sljAABzE2AQ6sVxmuWzXGht6WFt5WfQsoKgP0yvrdwlz+orxiNYDU9VL/zM4PzG6jljbh5RcxwumnmytnoFTwFR"
    b"x1OKdSgowAR8QNcR79+mj5IGB7/G6o+gqq2tnIPn/e/ym599xQPa2rNvWTNnnRytFnfugwR5hA87Ld0GMkeoIHPo2bbtIA7pJbR+"
    b"1U98HrQ6UOiIoKp/fUorAsWT9rm2eq52fxGX+Dv3jcc/onP53H9yVkAFdGIoUPtPNH0FyUDxxdrKD2yHAL0WAOORpBu3oD9Rh5rn"
    b"glDp3H0oisCOgT55ip5//f/IPjDPXYBWltnv+QwScwrqZLWHHx1FOyBhwNMJc888CKKahrrbvaPG46+qp+e472EQRO/CHDOmn/WQ"
    b"ZugHhsC2IKHSgWJ6cSEAw16EMQCu7ec6MWVUz+ulTMpf+/vz2qPpAIz/xadrz1/UH39RX7wgecOhd/r37Ens6fu3/e8N2LU79Quz"
    b"bHn0wSYMgKQKi3HaS/UiFVnYZojO29jwhOorNA9RoLxu7dquV29Bsbo6+yuy18vPYQoYMz9BP4HuywwT+8RL3cYKCD6ZWaH1ULRH"
    b"89CF8VQYml1tQkvv67AWvy5hSA3wTxNV/qCw8Q+IOuLdWzpzYyyVhiYyCRmcvC0r6gnA6unb1V9O/v5sVl3oql9/XX98+vdncw2N"
    b"LoJHiKN4P9SXaXot3TPtRniWj6rh9QemJxAN0JB6oBAn8c2760fP4elLIKe2SDwurFrA2f9r+p5peKleur8+vVJ//hXwIxNRdS3m"
    b"o4dXvwQSBZ4Ok7Z66nP+Uvv8KRofT68ALutXZqByPqf4X9Pn4f8awlm4hEb28yvrN/CgYu2He2LpP/0YmF2PZjsYefKFyY3X711E"
    b"juF9VHIWT2wCcwB2+PSJceYr5Ltfra4tLdSenQNhYf3aE55vpumO/8F0Ed12fRoXz1vfQSnAsUczhZf/Ova1kD9YosF391lLTiaB"
    b"xs+CAIgA+EBwA5LF/CWxa/ce3iSxJJRUMjWmh/C0oU9kshv8RaLLTK9Y6f+S2Nu/t0dLZ1KVQaDdIFmhUPj85DPx/WB/304UdwZp"
    b"Cg0pjOujBBoYmGlBWY9TWGK22Awa8uwiTnh8RhMO8FWrkYENDlUJoHhUR0EFlz1GxZLZhUwv2gDCshNIixS8rSzQUnOyC3uM2lZ1"
    b"ZxBTPCHa+mBT5hgv64twHsDhDVHrRjbXMyqKmXImD7ptPsW7g0Ea6IBniXwBnfvRWzZELrOWh8C4cOFBCKEMjFnZH2iiFFXw5CSa"
    b"iwDpin8SdZQgMczJwcjQH7bRQYM+Yk4qJVuSMYXVDXBvhYq1rZo5D9zaFdE6Url/PEDGVcLUTtHl5KTuJKM/SgbePSqG9ZPxHuhV"
    b"tXtNFGUfcwXYMuxEtW2fucmskkNnV0J1i+YLwavPgwQhGXru8CYpkEgvPZErCuIZwWJl3M6ls9C9xBEU745yqKSDEAnERvUgMhuR"
    b"LB+BVAYAxYByJt2DFGPnLCA91BdXmC0Dq3wIL8RCvw2g8ka7MdrrSByvt72OtAE/rytmZzFaCNuDlZjdZLFMK5vKYSyChEFCqjBH"
    b"jTAH4oIaFO8VOREhd4+Xm67Pp2ZViAWGnWcQFsVJhH4+G1F3qFgomkgEiYYDG9SqSDRUU2QoYOfxE9aAwHSxBsbGZ0XXohj0kSX0"
    b"2Keq5yR5uU63T2NsJE9kq9toRtth8Jy2N4pMM5Nms1Ijoz3yDDuvg335I0Mu+mMZAoUJe7gFpj6HQGAnRjqt+2P957ttKANceiIJ"
    b"1oNEJxuTqG3Ko6tIFkmQrNQJeuWdTRp8ZPV+aBiOySefBYINTaHCPyWZzmbyeq9Kglu0SKgLz8GTvNHL46k4ohQOl636UXJIkLci"
    b"Y0J/XRMBy2w0ET4CcaBEzNNh+fFjaWnUcDnEfNR4kRDm8j8kWRRGAItSBn1eTXp5acoxZmarN+8y80JSAIVLyqMgd9bPrspP1wA0"
    b"qO/LoF/jTiyxOf6mEAoJfmlzTRI801yV+LOrXZy8SUr7yFrx5FyhxpqVfOScqoJRALnY/H8+UjvTZlrzf5RLTln8hDyHB5GKgvw8"
    b"ZM07l7SNhoHjy5qfvYJYdwlq67ee1JbvS62f2wF19PJMhG49z5o0Ks8od6+tnDZtcX7MA+Xm67/8yvYbjM1igaBZrKE3z6Vvsbz4"
    b"J8CwYA9F15bPu4rC5J9FJeD0bRD4UVvT1NIm0uRWdIp1AZtlEOlAKAS8FU24atIAGnDq1zg6UDE5eNFEICHJaWtwjTwdEXHZkqVs"
    b"rqYNiuOUoqJNQhqM9Ax5QhNnPkXhQWv2cl/4gMlvaQ7TXUShukw5IQ07bgOL4MMo82v1Ww9qd5bZzMImIJcFURqzSPQRBdg2JO1j"
    b"0h5z5mHt+klhO3zwk/HoavXG3eryWVBTv7yKmvjxh6CMo4L8/EvQOdWAE7is3LgkP6GvB4MBJZc5BlXAFqz14+Rp9uyqceZyEC2l"
    b"68fn66urXAc8o2cSKNloRTpV/fbX2sq56jfXJb2sPT0JGjK6E8mQGBraAUGOA46SOoz6FBSuPboEijlgH9SqUOGN27XvF43Z4/UX"
    b"x6sXj6+tPDEWn9YXb1RvHUPrTx9vvHEXfPdTdf425DN+vbu2er127ZGxesE4expQEZEm5u4j5rN3qrNn2ZQbpC4Fff7xj4CzaZ1c"
    b"v3qmen0ZmmicuihNsMbplerpOSfpj2YLw8ms5m17a5GrprK/ZrPdbbDFhjuvWJpWGEFSSHPCSOhhN+LK0M9S5Fb1Ug/joCtahupI"
    b"2bhNxKLp5MeQW0zgjzLYCbU7gQp4IhHYlHTu9JDw+xRixeYrryEOc+Jrph9Cn2D/A8XB00RWJ2rzu50bhNoFH5MVQBoyQ10SdXZ9"
    b"FCNiW94VecOumTXuD1JUNquZmn3yisaGIpyfy9eQ2Ofm168Ah7j/prD4+9eWVur3juKGjtiVCJgG7QacRdIzOsglQfApj+nZbJnc"
    b"fUYK+dFchmyVGHUNH1LJymQhTdt7cq+ALJrj/OprJPOpxFuJg5CdSmYT5RRQPNRIwdzKQrzKsog3WDQtmkgK5K/P/cgEN5ZBBxEk"
    b"3WT+iJ+OakB+you//FpmdZf38dXmBUw7jKe9HICr6wO+CuZeLoI4YToEVgrjqOLiX6dUQYIZ/FFECuB6r9u9Lbd+tK1nK8g5215H"
    b"76XqN8CTQMIwLaUk9QUootsz49HT6qX71W+fGc/OuMAQCEVaGy6k5Y4+ISdsxZIV4GfVAcHuFKqewWA4+DOI5zScGc012ddDzhKY"
    b"0So9BgI+uppksgJGiHrPD5mD6kEdPIcKWUOZcjozCt8DntK6BU0dGrnvh+DJrs3Oq+yVip4kdsdQCr9z5pRx9it2IyXr9iI6KqIk"
    b"jLydQ8ThntHMD8azaePxV+vHzzA4kIrYIIsbeFQcoIm9qfMPuOLq5dOwRmEwuZnrxvIFlKhoYnK2tZV5DMKHOPH+p7R2s8lVdi9I"
    b"G32Hmvs6/7V/O2769h04oJpSkd4sSyp8xDyQtXEee5V7+9AlOB7u7lCEmZKe03PDesmkepCok2X/YX04QUoJaB9BDXib+ebQ1TEj"
    b"CumYJZMWZClKOzYx2GonYDm+qVoEg7T50ExGEryLQyyBqvIiKC87gLvbbTFSuDJpYnB0vj02xxisFHSgyZ7LNKS4etu9VhSy6QTU"
    b"GKQHaAcyOX2KbDIlB1hptQu4fY4cGdFGYwJ2m2gUCcGiGVojBRIBlCgEAG//JEdZWSGUdVZoR22Qe5eiHtCgtXhDHOSvmI9LKASK"
    b"nxq7aJs68aRJfF5+2JK8JpvRDX7dPO0oUpQyFtitpNoib1dagc36U1vhmh1/WmscRKK2RjpQCDXyrvHiEjooE4PFLdzV2xgT7hrZ"
    b"H64hyxU+FGaI1XY8b9CjsaM4e8Jb/jXXfzCuP2bbBG/SoVe73F/j0HJc8xYuv4V1LfQZqH13FCrEmgkm1/8mKU0XrjB+KtJ+UH7r"
    b"L76qn7xrPP179catAO/CV09/Xb0JagmoJ7UHJ9enp1Fvm/+p+mTWuPMj7w2u31o2lu6xE7vY/pu+D6y+dvYYNGv6KB/ZWT96Ceu9"
    b"/oDxQq9UoIGUnk/xHpsmdJf54yDdgQaDa8Vp07P70MDB/r69MEBvC5bdEcaaeUlhrx7qs/rqIsiHuOcX6wgXUZA4T04WZJJAl6T5"
    b"2+QltIjmBSxCvkqs/ZueTvYK2WucBX8HKo12/dSlJA0yWEPaJnv7ierFBR6D+pc/Vi+c+R30NVK8WIrV8LAS6IzG0lL9/lHj+EJ1"
    b"/hEflCHrxUPu+PXzV+qLi7UfV3h1lXKRcCt2zh71G7rNTgz7S3w07K2etrbBv31Q/sD3+tAWlF23TpSypgevRzlruvj8b2UCfj5/"
    b"AxP6U9oWy2bpEf5LgXie0T8F3W+sUMp8TJFgPy0Xk7i+fop7UXq+ksADej4V5OAH5aE3Bnt7hujhU35F5N6ixx76Gxj822sflIOf"
    b"CaSV8h9EerfyGOhp2YqgEn9MzHFMHuyJxsPqThV0mp7MgeQ+qlixhXlNWibHknnxmCv38GYCPA7LR6+VozDOB7LELih5iRMM3Hn2"
    b"OUQJJJBHj9nZR2xdL59EgwBGELZYjJjC6J1D0zygkoBrp9SDit17HVYGqcZ94moNHRUjYzagP0IGbd+rudZX09qr7/S8urfn1UM+"
    b"D5s4enz7ejRpRcd+HwJC+0ikSQ9EplSP4tjpIi8+iowMxp07V/ZR+C5/royH3XLD8FoqTEB7eOsnN4wAwqEwfI16VUfH48gttDAe"
    b"4GNxkKBMbkiA2iPRsKP6z+wyB24k2Dt2sKfVzduGXm43zyLSBO0iEv0gw7LM4mcuworA3N3O8Im1gyCvUsvGBOK0P1oZVcaX1UeT"
    b"KeE+gcdTR11bvqggEo9vskTwosbrH68PfnOBqP/6lTDuz/9knFkM2Gz3+XQGz+sq9hoKm1MQu2ZmY3xtuO3aNlHWS23hNlCZQ2wC"
    b"kN7tocJ4ZbKNWqHwFVGK/rxkmcY1vXw9niXK6VSylG4TRsKXxXGTpZuV3Vk4nMctRfFNEcKsYZEsxea1gqMTJOcbSyqQkTBsTGwD"
    b"OA28X7wBb9IwR4YyNKqYVTexvgmdTSKFwrUwgG3y5I5qClROYTUAgdXZjkT5faFcMY6LN/koNDph4XmyyeZokCtM6va+Zf8aMiR6"
    b"n/vY+KySq383aQ9s+ZPj1NN5yWdPjacXjIWzfPaOjCN0HwIaLOqLX9YfLWttIhc7+NFNBeiFJ96uHth/aECTp+qTxUx7a75QyiWz"
    b"rdmPQiLiPh7FbaMnnEs5kHMgn3xsw9Ft+wRWws/aJiNtpvcbWZa04YlyJq+Xy4lispTMhWAZGmeTAnv6arxrStYG0n4SHO8lgWsx"
    b"5Ko9vARYgn5R+/wpLoAmdLElQ+5G+Id2lgeHQgKpEIcuDSnQcH9t8fva/a+hB9DMFBIiWwhlJ9VnT4uFyxpvPnD1qB8sn4GlBx1h"
    b"V2bQq/nhpbWl86TmJz6a0EtHEulkPpccn+ANbkJ+K7SRvAsZe6uGOdxwMR7hoVPj8XP087vyaH366trSwvr0eQF8Zb62cr+2srC2"
    b"dBIwYTRIWUG9aOG5cXaeLnm4K45vgx5w9gtxCJlS1j//zrh7yZhZqN39Bho+WiiNFvJtOT09UU6yl2L93lFxgG6qNZtMF/LaFnhK"
    b"lkYnyiaqmFIut5YrE8NQOefCErG4Vl99pO3SobF6FnqFitGnYqlQKQxPjPhBLWQhP4AbmCbIQ5lcId/aEdfwKoyVL2lzs709Alrd"
    b"5bVV9B1dXzhfvfC4zXj2eXX2Ypsx/TV0PWCM+UQw29Yd23ew4sb/oI9ww+nql/LU2Wntncw4erLPzWr/ckhbnz4LmNRPfA49WT/+"
    b"Myq3Z0/hBt7MXXjgbSO09C2dNLuizdUVoMoYMw9q15ZqC3Pcgca1bzGOBO9TrazyqMDar3mEaMcduKc361+sssbLgcT/dHaQ2Lk3"
    b"0b+vb/ue/p1CNleP6lWnV9A6OvMTqmfk123MXiF/fr20g6eCJt28P2eOQRDfQf6ADusNWYOP8v11976d+/+a2IsHi2Jh+GfVvHgG"
    b"N/JAdLvwmElZnYtUGORGAQCLR8MK2ten8SQCaLeQak5JYnT3QOFFOlr/+iYRNJ6trt1cAM4CWicwFwmcHV4jXSZKJnBuJotn1etz"
    b"1QsgxRETRcxQN4WRWlsm31/WVx49xUkze9Y4cZO3SWUdu/p27xEVxdttVUBZ8ulBh2Yqgpbq0ycxG1dTW7mBbtonTghpkHKvnz9a"
    b"XVgx5k8Yj8+Ads+dZIbhCIeiXUodeGQFClJj2BN57enJ9Us/I67QfY/PwPP61fOyYUS9cyeMnx6vX/674BdXzoJcTbUc6Hu7P/HX"
    b"/Qff7acj5FF1GKtzT9kDmozy1njCAxqJrsyvrZ6uffMDmiMoGwE82D9w8N8SO/v39KGLcEcobAL8+pu1pRNcNcjDgCGM9NrTGTSD"
    b"3LortrGJtPp2D9AIat4DWP91sXb+R6YUmJ+MGRofYKCAdh5/Bc0mQNCBBwCN/oNI0MiqfRKQfR7AfNUERxdcDHXU6aPClNKGd3xg"
    b"7ICREe6y9w69g0pG3x77vHtFW799w7hzEfcavvsJOUIk2hkCVS0U6enu7uxqS9IlKbAWi017DFowfRTPMom9CCauQ7t3wgxptG8A"
    b"GUR0AOuz9YSeRkrO/vf79w0cUrNaxp/+SWi7khfVpkOeTuHYZmALjb3GzQx9h8zQMKKj+neqtZMOq9QplLF3dg80y7XBZ+oOaWeL"
    b"q10oErsi3VFuIuCX6D9I9MBsbMf+fQP9/zpgaxXtfYL6x5MADyWdBZ7wuLb8ovbgpIjrcfVLYcE68QQIxbxGg+fB2vLXsHRUf7xV"
    b"vXmuharBGEsc8IWiSVEEvzF9yu9LxyJ6rDPSFe3qSkbC0c7hZHK4vXskEu9IhruT3RiUQZbf/b67uJ4EPpcMx2IdejrWHh1JpaNx"
    b"PZ5uD4cjXUm9PS6KH9q9d/8+bwRGUp1dejjZ3dHemQynOuNdKb090t7e3R2OpVIj4Vh7JAwJ6VhqZCQai6Y7I7F4TAdkY9FIqj0W"
    b"ljXsxVXdDTw60jkCJeWvyDwA3NMzv54cGY6mRvSu9o6u9kh3xGwA72c2qKMrgr49mO29WBTJb2qX+Gfauxv90w7tjTXNwN23N8a9"
    b"7w9Pdca6wpGOjl0Y5DPeHYlvj27HgLZTkc5oPB7d2YnPO/u6+sId4bDTOhOe6uvu2BULY4AsKNERi8S6+vrwuT/WtbO/P74Tn7eH"
    b"d20P98f7TfNEOpcAMSsbi4rI7kFt3CPC+7j2GqzEEXUXbtxlBcFwxKKjWtwh4ccD2qcYlHjbNs0PPdkKCYGAUsLCp5yLJVIj/knm"
    b"kBiQ2QyfBlzSws6y7KDr5qDfP5yV0W4xbu0Q1hqNU7X2LxwqFsNGdsBXpR/d+aKUrwuBuL7FhhT8PWKcWraWD9X0oNahhoGe+hDH"
    b"/vDghxi/sgND8/NzNz4qw8OpGOA10m7rOOtuAGEA8ANIW9GpD6mQOzEag0QPpdRVLQWW7QyYyHWoTWfl93CEBgG+yzZsgTFw9pDS"
    b"Ex1xGYWS4wkHMTKjTl7/o0ENXXEmvTqwQw1WXKEZ2dm9Y0ccpjSS5ocUQ5U9dOBLX1dn986uPitcbRnRVNrnV2cAdFMUvZDxlgQl"
    b"HWjwQ+1VDVqqNAf7QwGLvAGB2/qYAarbyR86QrxSA0fUEPi2T6Oj8EmH5BH4b9SyENgivpow6IKFYTHPXtNSTPr05Ibq1+HDCGX5"
    b"D3xUQoJUKthJfiL2NPyHrdsCAwxD60V4lQo23g9Qt2hjlD2C2RvkTtNQw4DjqRR4UroLErsDQaQHwMByJCF6wLMg6J1lKwCJESwB"
    b"VONHLGydX8FLL7oDHomRTtcEMn1BcRzoDJE60nRVAB0nsqWmKDXqSE1Tqo052Hm1X6cccUe5EUptd6SOUmqHI3WMUjvV1CE7B/U3"
    b"iTRZKGWQAszYq+ynWB61RWy1fZGshW7vEB1GF+7hwBO4V0E6Igd+ceIW7TLtHdYJ2DQQvihjUS4mbyG5StYjorVSJFlgs37M0SoL"
    b"BgLOfHxjYaiYBFHRt+0vviC37Q3g2Jx3Uoait5Zaz1C02BcAN4BXstg4zKRgF3JRws0tIEJcAyBfiz1GJ9sF7UjtBqSm2I1tCuub"
    b"DDiWumJJH8lMdTQbMLn7rgxtYLCnY6ihCAK4aXi6duFS/cXZ2iPchfePZYJathCgWG/AjeEzuoZ7yiUSvYmOeFb3D3svv+Tp1iO8"
    b"9pAOhnF9HMKVUiyUvMh2KSlRsewqSTFznbbPSLrhwC9zxVW47S64HW64nQ3gSqlEdIcyGNTaBIWmQ+GD2hfEGMI91rRw7Ns41iZ1"
    b"XcfYw3JBpqOIJPl0Ad18GAjIpSAubsKhA3fyu/9DuvyHxSNxMY6J5FRHHCU1gdyweHIOiGxkEuHCwkLx4ZODEX5RjlwBxGQ6vSmY"
    b"NMgEYwvBsEaJatlCtcCPP0LBogvaNnPl59U44Oh/laNBdkWesJADSVNBrlEz/f+RdLHs/0ja+bVT4rW1Oe9J1nmkQH/e5G3491XJ"
    b"rVAMdtwSpfY6d3fAljUW9cobobxhNe9WW1aeCTyWQNJ5XuAlRZEsnQ94ioQ8LzmvUjLcvKRdusBDh3mUPKNuhBhszgNsbgOEwraS"
    b"keYlG09ZGMjSJgZS4Z9y6IFCgEe2anJ4eWQpuhGuFP+eeGc3yZaxnTu64ztifTJ5z35KDsc7dnZ0dm1XeTmaoxMfD2cqfi8VSjbC"
    b"ggNNHsem0nwZp0EX7MBCAbtlnHqfeiXiqk/etsbKkkMvGtePmBeoeS57cZBiowHnqV6lZwHCIN5FhkQaC3jkQ35Ep29lzthQ02wK"
    b"bHqPKHtnAEKyTFlG/WVeIOuJ4zkcANH8oCHGmPc7RkdergYDHkXxMKZyCXuQf6jM3eN8Z4G/WDGpjoJ9m/2vEN4UrP0oSxcrxBLg"
    b"JzLkNQ72QYACU5b8W1I1FuiAqYjNf7rU5f7cpdyVhxOuFMEJ9xrkJTTgNSJe1RPyUxFlsOQvtGAkELQlKxVFA2Lgh5RhnEKDl43m"
    b"qRsCGxtMcFdmx/YdaNK/9K1x63tjZqaRjOKSVWQAdjk8/9MB2AGPlwu9LhD3Cr0On5xB1zHpvzHcuuxVSyvY7DUUf8YtFOISin/u"
    b"VRN8vwPr4VgazRLmPRG2ayhcV0bwWLsvNGl8HQXkc904AWnN75sAKi+Op8qdzVQFlFlADnb3tQqaBmiLqGEwP4QXTeY3np5yQ1Yz"
    b"jl0xZu42n5fi6uSduQNQwvJyoj0k3L4wgdWeXeTIvbiZSBskYpN8/ieuh185dA5uwuJeLALV5CbsnHqVsuv+U4fIbt1ZOpLRs+my"
    b"6tJq/w6jN2z7bMKfFFfFZdJTwmg6mcxaa75PtNrnXaOpFkBxuq4MPfIAABBm2H0pJ5ZUWoZIuWp30kNDBKhJsn5rLjfHMEpIIjkp"
    b"QPi6nQ2wLbswRQcJy/fXA08FDtfEONBhJvS6DVEgEd0vw4gol/mVkof/SM80qFFcFiGBF929Xp4AVckE+LINmhimu44mRvxqG0SS"
    b"SbeOuwe9eZ3J7xDweCafJnqEdR4AZvJ2am9x2nknkyWkP4BMbUPbCSpxCAZEhE6HaxNKqvjF+3pcJzwkanv0ZpfhUnDgYfNmQKKu"
    b"QUB9aEPwSJKY3cP9SmG1lMP7UjEHc7VgKxo/tQId1uXstlgJe5G/pm4KmZtD1okgzoWXJsnr453mAc7xKt9i9Sn9WPYn+tbWRsVb"
    b"HCXVghuzb/asadPYL2VTQhVLvMVkOq2n/cXhBmsOqxkunWTQMiHZ9gmRzQW1hh+7Nggd0rAgLHJNwEbjgaGXEBiQtorDZA+0SQt8"
    b"MWPGfi1jqmJvvxCW/BYyxWGyntkQFGkw27oCLEcr56Qc9qgUKxBEsE3yRNQ8zUidaMFEdFhH1307KzPPZRSHReNY9sC8Cuei+3lR"
    b"6DA3ard4UQ6KrMruLJ9TnRixjcNEfrCna8hzNLp4sk/kVf9NKG9OISiboQ0zgcUg3uLdNWRZ0GQBELX0UlmKzOKIq9I66izIiAgP"
    b"+5IFn70vk2W9Ix4a7oiLZci+f7zFUxNR9uiDmrXhzsdW+c4lBKUODzsCkp+jn57FwQoKrO4OVaWcbKHcjhO/+Nl2IOwt24F5LkzH"
    b"PiLKod5X6FAvLdheeeVx3lfoOK+M0MH+waWKLCpzveazXz3PgcxKlQ2isDFnwYwSUK/Ptp+GyicG0evV3DHn5SHhXmGXx7wYvkOq"
    b"LjjhtG1axHac3xWTx5ws5cxo3jYY6MuYGNOnxGulLOSCJB6QoadsJqXny3gAiBNaPAMhiTNCAox1Usg6CBPEaZDmJZwgoQ3KTgIy"
    b"3JGVz1ryzDQ8qQQvhVwIf3CtQx0+Eu+Md8U64p3WnEiMJctjys6H3KOwu0fIDmB7tnzj7nSVFDs6UhNhCm9QDX10SXoU/oXIe1M1"
    b"IKMivkRMzW8lhib52vbOzu54uCvSFYCEKNoy4DemdrVSpIymMhjYADy1B61Bw/cOdaBtZTqD3rM5qPmQC2WAQyLZSv97UaoLP4fj"
    b"Ifx/e2thstW8XQAQ7AbMYzBg8Y54OBBCkTcSFuowbXth4yJBaWyXzY0iecL3qJJMZWNBa7wFuHhQGRwlP0jAkfag1Z+iG0XvRUTv"
    b"0S85quzo7I7279ixw944VN4tEsfui4YpMm1ep/ZFAWZnrMtebzSm1lvGen37kOP+i09U3xXp7sDHeJBuxO4P7+wKhwO2Toi2B2X7"
    b"FXuweyFU+TCJSlKeyaXb5Ww3JSBauXiqjdmlimhXl+dSlgNORDseuONIEAPqojZW4cuRCyVZIRrXLAWBAtQ12oezTOwARmzG8ZNt"
    b"N85MUrbjzLRG+3GW4d/MGrfBb3fD7/CA39kEvsvQz2sOWZEHqeUoOdJDl3wgqY+eotKhZBhnRBetU7kiyU30IEyvEh6lReVHeaex"
    b"Y7Ri6l7wVDeOsHXd+lSX3Vg+3GUzvZqfeYdtCr5OdTs+QyohONXFm3MZxXgOaEn5ZsoL7JQAqtpku9FMb9cKP2x8/TwMij/DV+my"
    b"2vfhEO3PMDZN9isJ68YblpaIFkZbdpf1LkeFYgTYdwTHKq6Jx1a0Mbs6Vi6lbO+2yaBoJekwtQWyq+RqvVr0aqUpBGslelCsupLL"
    b"GuzQIx7Qo17QPeabCNwaceAfiTqqiHnUEYl7VRJp31wbUBexV9LtVUfYs45Io5Y0m1NjYcFSMoIEJVOR7za2IhPtjEWmNmMtYxG1"
    b"HkcdEa86op51NGOPlQIsa7Y5nw7bdrzStDdjTU8eYuiCv3FZYgVjEfNV3Z0hcpbTHgEp0x6rkdPeW7t16opYwlQUXR8jm9QixfIo"
    b"bN4oPShrZNO9ljGpMXussML0n0w3NWUD4bn9lSyjNhQnszb8vpzSD3A9tH7LnOTmTsSSgsImEHjJXvObaoNTWVD0CBRJ42pPmmK/"
    b"2Grx+15Nt9L/fdBFfgw0bYFjwdVlOZWmm1E9L/QCdGqlEDwomHnl5n0O75FHaTGbGQ7BGPoZaiAEg5nOjOrlCp45dd3U61KmJQ64"
    b"OeKlFaMGlsBIUCA72zQxcT5Q7PBtRqHytjDJHke3/o6OqGtMiCAjke5opBN9QWAg8OCA0MFxEwtVKiWgraBUUIwwrJjSQaT5q90j"
    b"A3PZdFHRVPNqH9pDoWN0Jf2j1komNa5XxOF/ku4jYZB5g2rW8bFSIV8om5nsX2kQ8fy+B1G6CCgoiFkokKN6BZ+GMxVQWNi9LaH4"
    b"FYAsYKuKxGxRlVOdZk06SIHcqSK1ZnM0bWoDw/5Mar5Y3h55DLpt0GeeOPQNkXVkYrjFEVIMsm1sN+UzQJszmFKD/HYS9Ahzgodp"
    b"+bQUnn66tmw8uspKF+9yKQdvO0OxUHcI/fUcm12qvGz1tFlz76vl15Kp3sOZkcxrGBkir2d7pzLJQi6TQNJOdMRfg77uxWcrxojv"
    b"NYymRPcF0ok8PLTymtRUcTr2dsa6Y9HXVOW1V2KoghFoFLPJClBGrldosK8VyuZjuZzLTPUmZVa6aDEai0Q7D+wL79jhAWwY6U20"
    b"4bUskNlEclTv/XgMgCaSxUxvLI5PArXeSFwFkUvmMyMw0RIejSnp5UJ2okKFouHwG9GOzvBraQDYHg2rMHgD3gvCWAEgJ4czvclS"
    b"riPeOtkFrSolRyGT2rjiGOq4CsDiZIKPigkwGKQwm8HLExJA6JWJcm/4tbyupxNFqLKQT2YTJZ3PJKd7IzZABCVRLlD48t7Iaxno"
    b"Ee5mtMBipEVdz/eK1uAiapKJurUM3akEdzFPU5vWLjxSnZOrlYPL2vmpF8t1xVxG1sl/h9T4HHxaunrpCR46fHgJ5wcdzLOC7lPc"
    b"eOAV2BfQx3RMOpMfKQQ1WKJLSTX4hbyfysZB7efIgSnZg7n4xMFywTTNfnBsS/iw17M6VA3YJNITJQriQ9eF2/O5zqKLGCyyQxW4"
    b"nyk8U5w+F/ExoUxHOOLxGUkLPkbDtm8TeVwYutVEus8zYYs24/oqgMXUcuR5XUoIHgJfcZVRvxdKWFdEZcnCrG7e51D2i4HwutAB"
    b"SQ1HooLXw/p9QYzV0ONrIK+w/a/Xi9cGGq+Z4nh+q2gfX+CeogFrQyTfxOBFJRifXnFbrVX0PWh/ax9IM9hI7PUQT226m1bNmExh"
    b"uAYv6D61awR+0p3HW6xhiabR4ic2XUpZup5HRFt4tbxBVAXIMBlpe+vVMkmI8jQ2hW4TBj8hrcDMoIhWkFaulEOH4B1a4re+hiql"
    b"CZhyfKuWddGVDIWsntdUwuio5zyVUO6jyaLcPBJHkkHet19LYYNos/5T6W3OnWjPWB4cmSmr60U/lnrZS4VtATqcR1KdV6447iQq"
    b"FwsgzdAGN3ReERYLPwweC8S9PNBi9HvFb5BAgtrQGw0HnG5VCaSphATrlw9CoUGXsOyRJgFZCIlUtlDe/FWhZuOhy103/Ii7CPhi"
    b"HIqhQTer4dT1WfeRhUUgSHVXIgOd8k4hPzo6UTiQnRjN5Pvximi/Tw0xQpfmgiyjCbp1VhBUqsxBy2ANM69zC6hLQEJqSvTLV1Rw"
    b"MUzg0M6N20ZSOd2j5wHS9moHo35ygvtEiK+4mDlDM1EIY7WwhSqtd9zGwSHXnppSN0Cxqtxgn01wCpz3hcOyfymJaxK4elckcjau"
    b"TMJWoPDajSfARJAVs07gl5urspBvViMBt1XIx/F7xVdZIaVyjQ5UlC9Kpyipdgxt2FGuRugpu7UybgwBx3TXXYRNzvy54TQqKzrQ"
    b"vpfrSQhsiHGOC6c6+kJNbDpYnLFRb5g1KjBYWEKXSA69Q/WpEpStaSK36/rkDSApQFxMUtSVkzq9AIPB8VxM0z8AUgWxrqD2Pjrk"
    b"0HOgMUBrAwHFfGdfY5qjp62kpv2M2Rr1sqhJLY98xzucIVNijxIg0h5BMJecQoZutskpGWcz4yhmJYSUKxqWzoyOJlg0DThLlApZ"
    b"s4Q6UlLGxu8snapFRVBBlP0dbFhlJ5aCYOtD0hU8i9EXW16hZwu9g+qzz3hWP5z8XSgkjryU5rEYWJrYiF5JjTVRxTZj4XLHPpTh"
    b"qDjMChk1MLKNQ7uCXKx7VU9juCT01B38hAhBy5U/GzLvG2kar8p4fGZt+XRtYQ4D3lDgKjX4VnVuXlxkIqJW8d01HLrKDFq19uwq"
    b"Y6TGrWLUAFmM7vnFKt5Au3CneuYsXrx59Hp14Xaj+zmU+BwtUoQT4TlC2SRKsyXuN2tNdjoGl3WK80/cBP4K9no4k0+LOwvQAGyP"
    b"XuQwLzuiE4ndynKlULQJ0vbbNDg6KjDq1ESphFxiZAKIUS+HBiimyAH43j+lpybw4ABMzMThQmkcRUln/J0NQ/xxRaaQY8MCG4Lm"
    b"WpdDvWh+gB2bbPW54gBiQz2cP6EV47bU4SSQP4b6ZtiDWHEP1b7FVcuQ6w4ObIbnUiCE8YlspWz39lYbSUo5XWaASPyBWIGiBvUc"
    b"kzSsBF0R6ppreBuFE8QbFCGtMS4NiBwFBigXaFhOLC3qpOlp7pJpD3+zYQWOTvIPDgWJXYJMvhl/YTED6J4QGG4MvZzLVMy+Fjrt"
    b"Zju7WcvcJDH08jTF6CIEgfg/TlYMKMSpflNZbP//Kcc1ckHNz0RhsxHKgz00pkEJ1jugKBb3bgXxd7yXk7S1RrksR0a+8ZLFK0Cc"
    b"30CkGsINx/ZwuGnHIgjy5tfzzfvUM4yq3QSg50PJdNpvczl2VakKiPjiztqQZEk6MKVn6nKWrZqJDSxyeXTCywjabgzCru+vaGvP"
    b"T/7+7GqkHWMLQiYWOoR5GUv2RsKxaEdnrowhNefm8W6w6zfFNeKWxOKAubSAJmsXKKLCLRTGEIPlvZhZv7XCETmNs19R9K+LUmrx"
    b"mEpIVmRaCWtbzUZt7WXa9m66ECjMa6VdNiFlmXTf/tVwXJnVjk1UYFGGhT+ZqTgv5H1JUxoTGNqPkRB7s8nccDqpTfVoUzwpAi7Z"
    b"23by+3DZr8hpHrG+T9807p+U4u2scfZ7Dcdzrr76Q3X2LN8aYVx5UL91CkiBxNba/a9BxEA1oy1VyBZKbThRld0E9iFwG2rYhPOn"
    b"GmTct5jJyWRqhdBFgX9AI3XMDcWYYNbQ3CCxeaOCcmLlE5/YAeGw8zk8jxLBgPP0Cw94Qxhb6SPem/Q+Ghr83tHZ2RlFl1RVX/3M"
    b"RjVQs+o/UEGT+6S6LWvt35tWagpV6Dq/RbfbmgEB5c0nQkm0OSmAumqvKKjqE3TFQaHxJQeN0OBrXcx7iCQixBroziGZwtcNqZEL"
    b"e1wLYyGbpqUEpp6etorSGRQ5D+n8NF8L4Gg3+c2rFtSKJEQPXqxjIMhEgXzPraCR8nohz5uIrCJCjkfgZmIoU06Q+tXgKiITVXEL"
    b"UaMrj2RmgdAmc3PUyc3mtiJQbrbEJrPalSaMbDvHIWXXls5XL31bX1zEywEvvDBv+cVliSLGVmcvGkv3RHzJq19WL93ngutfrGKM"
    b"2psL1p3BdE+MceYE3h59/GH1y1l1mapUsmJEMVItWjiICSI5Io0SkQs/fSWkbYtrmAYn+V6nT6z7M+TF2j4CibulbHfxEVB415m1"
    b"+QAHLFPJWlYtIhM3qU0qtxVzFs+1jz6FWLm3ZrQA4GmMEccz7BYZkbix4xEuomKSITMO4uRM6eaVKLy82tkUGnJOvuBbwa21beke"
    b"DxssXxxP1Di9sn58nr1FsBZc22Cgq3/Hm1MwAPXjH42ZWRZThIWGgo2a9h3CpJcC0GII3hertQviOun146d+mz61tnQC4wTLiMR4"
    b"oaQMSowBS4/PVy8+FvGDRTjaa+KeWox/jLv6TK8r87Uvn6BpSpKSRX8EGIhSfjXjImNgZsrCcVG5AhH7F9p17isMSC3DHTstQsoV"
    b"WuYtcxvdUf2JSYqob5h06MtlyrC8j2IZ32fCSCSoQ9RhvbtrsihJncl/vwWT2foGoyv8EWAwoTm8LYZXHT27iiImCKrhcAS7a/b7"
    b"6i8P6z8/5V7fbBPyBa1sYt9o8aH1DCM6NF8EzcnNzIEXDyor1gmYr5RZjLVSYgQ0sDHqM6wJuYhjE9gNzFx0QDDGGm0bwwxPciOe"
    b"Vl6HwwjgprkHKxZ6OlEuJg/jBpPJS2zLlLlE2WQls5xj/0PU6Yid7LczfgsjyTCpXEsT4MS+2BroXCxtxs6mQr/cnbSZpW22lU0a"
    b"VaQ4TJKQt5GCkJLX7yoWCCBXaYMQ1/DiXNJzxcoRnyckmEWXT9duPaLI4p/jFQDMHHjVI/Pz3foiMM5r1YXvjKUlDDZDrHRtaR7v"
    b"sL4zX507xxPNSzOTByR56tEpScQdkeLquB75obGy3tTi43RasEc/b6y2b/7SEZdfwz9t8NVt0sYE0JQ6N7YK/nFagpeWP2QuE4IJ"
    b"14Z81dN+pZI+sSRPonhFM2Z/hUWTlz3g9PISQYzlX199hJKa3KpZWz0Gi6K4C0AR2WoP5mH5580TvJh98YKnZUEMK8fFVPUiIc/z"
    b"SiFcDAKuiBE2DSeodIKyoWoyM96l8FeSJQDdK/gRem3ouUKe5IsAH022ghiRvGLz6nFNFGazmJEMES/tyKIG1DQbr1oX5K23TOsN"
    b"xT+H8maJEPIuWo813nUJraeyJ330VI1Pxu5vdO2slcVUApVY9R7hOqwMpHQoV80qoAKuO1ytj4MSzSGnvGNXiSmxMGLXvU2X6A1U"
    b"73LFhhDRqF1+kzYKvgOaZgkOQus2S/ziK5t7NPPCZ795Dyk0ELn+2UWaO6fri/eqX8ys3/qFhVhj4d7a02/draEjh47xFwjTHpqr"
    b"QDk5qW+uwFQum9DLqWRR93O8HFePvaL96949WiQUpmtWWFG7c9+4cxVWn+rp+8bsE2PhUu2He3R7+Kwxd379yh2bvHzjlvHsc1j6"
    b"xKVPz740bpypXvh5bWUVIZu3wmf5DLV5LebgB1PhcCv86YL/tsN/O+C/fkiI7BoifqpE6rGH+yRQoZJezCZTOsYDCKK3ea74pi9g"
    b"pW6l1GzFlriNEkcx0UbBZo7Xfa9jjo8mCvaCr3MdxUL5TYoTZPZvpYBdjBcmVhJeNhrnYSVQHbZrte+vUKcL7zS6ih26dCdbsXdl"
    b"kzl9L6wsegkvyTr7JV68cfpm7fzN6vnF6qmj7uvZB83GvL71LUBHk57rPhhWn0bOr8BAe33vDexq7fK9te11xdl0a2bbVkSfnXO3"
    b"jbEX3dY2JY2+Z9LbXi1zMjxuJX2lkN8W3tomHxU/8q255FQ2k8tUtnXjP8gj37cSk8Ri/LAVeHqWvP8xzXrZys7K28ZbJyErP1sV"
    b"vOokbjEAwqPDZVa1m3kdF9NLg+LrW9Nasdf3aig6EowEo+3BV9PBMP/PR21Pb3vdU1R4VROXXkIVg2yVxIiSwsQ6KMyMQzL2oYU1"
    b"56ctHBktUkXIt7Uts80eNUQGhuZTP063Zhtdom+nvwkpCoiKZ7Wjl7w8rJvVWZwojyX4UpKJUlbMhUnv5Q2PrvCVMmcW61+sog/G"
    b"4or9upuQ2NVBYYRuqqkff2j8+iPdHoTXN7NUDfK3eU+NaXHg65bWb39ZX11F5fb6A5Z91q8dq7+gm4m/XkBTxMws3W90kj9RKDnb"
    b"hTv1e0erN+7iQZqnN9GJ5JfHxuzj+osr68dP8X1FVBve7bx6zri+bDz+EXBBfMldxQFbzPbls8atb2orV1BfIETwPs4XVzgbKd/H"
    b"6y+OG6dX0PqC/TNfRxMJ3YB1466yw1Odm15bwcbXX9wEtH6bRr0dL3y5dsz49e+1lTPG8W9r979mKwDfUPrb9FGzKmgSfKrf/t7a"
    b"vqD+hZxYPyH72/Q82gnm5rlZbHV5+mRt6bxYKOiaMQC2fvU8DsGjX9irBpc7LDEr8L68KOoE8fP5rLFwVhpy5pwmFWXXV7m+SEhA"
    b"6KcuHicbiEH5wmEPL2qCethU/RXrq2p3CKP6H42HPQFbZaTWDBCVYHqlibyqGrvETAx0gg3AY3tFPCCgZXLFQqmi4Vqjo1qQoCeX"
    b"gT2RaXzo3qHYxUNhT21ZWoPNO9bDGKzGbhSJhb3VIMElVIXYTi9MlEAya8vH2JvKeDEDo+8WEQuVMT5OMUhmFG08qJE8agXVt2zc"
    b"xIH8HC1gXPtfvTjgQ55tE1BRGUJnQvHubiB0jncL5R6T1ULgEThlzNl0/QFPH/RsW/y5evk0pDBzacOsf7/FcxZ6wj06pKzI0xU9"
    b"bW2eV229lS70lnQyNL1GB7wE63sN7wXt9aGzEhEHO/uXkyN6r8/nHmoSft2nLZC4yvzSYJeXPzY4jNEoN1ITN886YxALtHgT0Mtq"
    b"Vbb501AFhEnXRP/b8LLnRP+B3YcwNi0rC563j+HVYfIOL5n97ff6Du602dkO2m+o14uZMiySCTrV7X3JOZ9hs1VjbTdLtsoPeJ3z"
    b"lcfG8j3jzENxO/ONW+xxCesLUOH6uef1Xxf9QJJAp3z919oSLh5rK9/Vzh5jK64x86PjTmp2JPG9Wv5UnIgQ53cIyYCiTtnabVMt"
    b"SVe09SKpix1xz43CBMUFFjuGPOttZc1Z7+k7IwAgM8AfaZDFfTzsZz3dcB/PXonYE2NkGu+LNWidPZ5+8800EQ3YUb/c97T1I+b0"
    b"dDX0hDEI5Ye8brhzcG0sLGkSQ8llyomRJJ0RR1GwUMjaJEE14jMetLGHow46QkBbt5IDY8ONrQQf6rZEP3ECieeV9ikbttkt1OQY"
    b"8ix8R9gpnsJCc+Hn6sXjaytPmMpBisCQv6BYw9w4es649s369DSw5B0792nGUbzPrnpxAbh0G0p/p2ZQvrtztb54AcQgkjVsWzzV"
    b"ExeNEw9QYGPPZbHzxMLImNyfkCcAlU0JafLrUWx6tqaZqkeSbsmuKMFK7HHrxPeXO3AWDnVob8ii/9DJM1dNJfWoHhIpLTbmcTKL"
    b"yYtfe+2lEJ3CSkDLxZFjv8t0WZKXG/c0WCWsHPY5YLkNHpzIY/XieFftP5eNc/PG8nlfY7MdWVydVlIForTY8iEyO3wHBbIdlGml"
    b"Rxwjk5DM6VAsFYb1hGhGAljIaGXsD06KWNh+70MzurQfFFSHEjNvNJZBLZnNFg4nSno6U9JTlTIvpy22weNhpdPqGL8p7JCnUrhR"
    b"VwrJU6lk/hWKVOse6gZxFsWeRR6ozYosTqIBsMjq6WhSNkC3vo9mPH02pHsXqN2p7Kavobd13JjVxQElcdB3EGcwxX7wEY/qDbcq"
    b"J/o3mDrN5k6q1LjXuNJmnVayciibHK8wH9UAR5A3Y/F2dRx9bbSblHLMCBlwKFWS4THbfIHB1siQy1lLRgLFApscDsqrtHmTlOJT"
    b"uljYsW0kQIQhhhujb3puy74kOYhSYdOuUTicp0M9zMOticxekxzBQM/L8Dpe09s+r5XgBVSChmpo4wnuRYRWmB7hnwyI2Jepl1qU"
    b"/uQlwcU05AneaDgc1KLhDi+i8eDChKiGYobguTao9jrFOVrvdcTzVo5mNdPGMHcUGeYc3Mna+C+J+PD/8Cq0eTkg2o7h8uR4brFF"
    b"0H9JcaBxp79abn21rI0kM1k9LVc8hdaC1vJnrn+5iWwlY02bArqr/rHlrxuoRBxBkklxD3s63qU9ewzdqZ8+qd86xUu15fQze4Ul"
    b"RXMtN+YvsI6kqEJWqIeG66sMyNZofTfbZs0Kis8ZNt/FAL2iGXceokPR7MXq9Ye1m3fXL7wA5e73Z1dr136unr6LeydLJ1tUNote"
    b"2mHERrxpUQrRFI2LH9c+l4dQ7oGfOWslXtyNd+4DdlrkP6J7t6Mtk/oKXRGunDVmn7BayKMC3YEml2hQw5Yio5UfANV4IKjJEGap"
    b"sYn8uMgdsaPOZaPORG5oW5usSm4BIVUq52P4QI10Pub9S07byiDsF0T2UmUMu1WLCCYOk4cRbLVdhkRVmadDFAYbUJ2ZqHq6fBJv"
    b"1OJpVaoIAlc5vHVk1ja3ScN++SN5sluQrxRNRU451VS27QvZHe/lGSfb0hbU2LhEV6A6SSXgfcINL1KVK4nd92OoxePoEskd7qYm"
    b"kZHnYEFED2JE3WNdENctoSvYREUeVgp4sDTo+0HqbJMdN2aEr2jMMgSnIDbxZ8wkZzR6K0CgvccU8SOjp3QRnpxX2rJN+ObvngaC"
    b"P4anGvheRCOkOmwXMlHsejGRYGaGQ93tNv/Cy6erl5+jwffRKWBaLf84RrZQh1i796Lyz11PVMuaMYN7THibEBMKMUgsYi4izK3J"
    b"8H3H+PFz9H1euseKIq5BZJdYW7ptnJrhvRDm8cbsnerCykstQH+S4cElWMhQMA3W7cZDZnamyYycwlYDQcu6OOq/X8v37AKbXNXV"
    b"WKzarEeQhzhlPPx6bfXc5swILa9ovR7/NN6EMG7eNM7OGyceVKePGqcuemZF15VHl6sXn3IR3inFLY07V9eWHhpPfwJarp/4vPb5"
    b"U38ZjzLms5m8nmwbbkuFQiFYt9eWzqPb19UzxvXHxqnlttrcLO65nrkMFQa12q0fxEVb8xfWlqYZITSrXboHjapemGWzGhqpaato"
    b"/dxztMydps0+3F3B/VPjKKAyV1u+X7//XfWbsz0aVFD94Rbusi7ewP3LW4/qj+4YZxZr5x/ghGMn8ersWeMEnp7jSv3VU0fXns4A"
    b"VjSPoc211a/Q3ebGbZydP9+m1GMztdVHxvSV9em5N6H+2sJzKCqM4jQIuJEF/Tl/m7drsYsIPA9UUHPUaixcRr9z8pSrXXtkrF7A"
    b"HjuJPuxnFwEQT3HAG9v7/u6d/fsTeAPensSBvoF3UHkT4bV4r7mNJ95kJq0XEniPXxaDa/lEQQysldjRt2/n7p19A/2H8OAn86lk"
    b"MdPemi+UcslsqzWGw6GRjwg46D85cUKgQdbk5rOmHFkDKnLoRd+roVUy1hEO25wQaTi4z3g4uM9wj/jCC3/t/td2QLv39u9/b4CA"
    b"ObwZCRCDqJ44h9uNT9C+yyASCgy0jntuzKiZ3t6/fyd5hbpcfe0kuP7wVH3xKJOgOfg2SDt3H9qx//3+g4IDW5D8jCbvhge1QS4L"
    b"k2vIjsrO/r6dMgaEDZWd+w5pPDNw2Ti+XL1x10QBqI1RPCbWFKZTYhwYP1JDAvx6QXQ8dbnirIa0Os/eai2Jd95mPPb272U/WWnT"
    b"H01QJEpiS6OFgnBPM53G5BKvlHcWJR81fPJy/5CxNNTytFVjRwgtPtQix7lBR1XpTDkF5Fnyu09urq2cFlzh3kVgDNo7A3v3aMB+"
    b"qie+Vdkp05Z/feUyMB2gPz7vwX3HGwZBTfAKOucCS1L9lm0zTbbIgzqUnTQHqVoLSCqZGtPpYFsjAGgK5Uxo9bLvbfMHuglZs09N"
    b"l2Yospp3x06QWiTUKVe0Oaf959DugX5YFH1tPksccE/h5pduSfPRJ/aAiO/1fabeIEiRpO0nH1C2IWpAwUbHK0vTyWzWX/L5B5Ot"
    b"H4dbu4fE7wetH4SG3vhAcq0PkG0FfM2xEg0O0eFVJjfHBQcFiuCCP5IOQ9nCYb3kNo1SVhwlehBWL+/D9ub5eczqpWXB+Egd1MrS"
    b"WBBxDOgGVNeAl/ltZ+cIpE0+pxTnJExmM64Jb20xwjRBlrZ++8vawrWehqyNl876rz/VXxwHQeM6iC5zPP+MFzO1L58IP/WrX6qL"
    b"uDILN2ivHBv0CHRwYU+lqkEgnTJuN1MoKoQ2fAQdFh0DKACYB+cbj9gGKLuGCXD1IBgbwtbIsFSBWcsezJFlIr4TtcdaVLyFLk9Z"
    b"q4GUpfGZQVSaaChpOQOFhwd58+OFK4+DJ+LizSfoS8BF7Gfo5dj6B7Fg0HMZG0JnGvfC4eYNW9hDwVMMs92yw3yhwVLlYhGN2AM1"
    b"xxHoDZPck58mGjaciqvt5i7JeE5KESFK0AnDQK8MLOKcyrlkadyayUGtMM7nSN0+nNVvj9cfPRZiMZFNdfp+j8aPoAbAx7XVM0AH"
    b"JvHIddSYvQJrM9OceRgUPV1OzzVfVU0C2HiuF8YbzyMhBGIrlbiI2HeuTJxrQ1CWB6Nar1seQvHlvT4ssLfwcSabTba1h8Kaf08m"
    b"PzH1ptbHwba1SDSAQduz+l/14Xczlbb2WGco1qH530UJBuPaj+va23pqvBDQdoyVCjm9LRLtADiHkiPJUkZk97X0HTiQ4Mow3nBx"
    b"rKDnM1MUcLitMx6NRc1631Oq7nhT+3gssWPfm1q0PdweOzgQ79zxprZ9IpNNt20/EO0LQXJHGLCORUJ9sTe1HSWgiUrbwMA+vfI+"
    b"u573hOMd7Z2d3e1aNBztaA1HWqMx7S8TmZT8nuro1Lu7YnH83t4a7m4NdwV8LXv7d+7ua4qwD4Tc6i+/rl8+z0uA8H2q/vTAOHYK"
    b"zyyTVBeordzESG/AxjpDkVAshNdk4Z3Pqp6FcqA2Bh1Z0viwnVRzf+UA+UGoin1G2A8L9ML6o+fGneO/TZ8S9UngWptwi4SUeCgK"
    b"Kb9Nz9dvf7/+3Wk8Q7F6DnkonZJAnTDxzu53+w82bGYk9v/cuOC/BFJeYlf/wI53En0DA/17DwygPhqzf0EHov27diUO9e/Yv28n"
    b"ZoiE2iHLwb59b/d7l1Y/uYuHQ10t4gZwjwi/qpVFMGV27iOGhsKcX9y5Ky+KduowdPyHLr91KhkEYiRTglXgDcpR9oCC/JeLAwMW"
    b"uRrEcqWvQc3PsTtoC9jp6saGbVzy1HoDdg7lBukdCcYJzLXGUWnefp8oZX0el+XacmQ2yFEupTbIYVoXN64ul8zkN5FtOJkanyi+"
    b"VMZEZIOsaJfBS5dKG/ZIVkRQtmdrFmjXGhOLNu1uNpTBUxrlT86rRYlKveN491jK20EZ2huJF4hYTgFObeS75dAHJRZchs6X2PQR"
    b"K0CQ65hr4xDdKGMuLbGBFxSC6uVF7V8O7d/nC7DLPEARbcSdhLFKTj1c8kZQGrtNi74Xl7LPWGlqLfwRUzrtYFq1Bpp6T1jh2m1K"
    b"tIum0Mze0lBN9g5d5NCdGwQ46qObBFr3iCtOMErDx2OtO/YFPx5786PecKjbQyv+LOjpeEDu3eFGlL4ZanLlkwfTqIOcaciN+YxR"
    b"g7nA+XEabbQrgCOtvaLhLUPlDJ7rKZYKU0faQCnBA2dp8m/AnUjPzYOC2D4olJxqvrJJoG3VnJTR/N6AJium5/ZDw/kz4qPj9KaP"
    b"xidATJ/JyWO1QcyhEoyiXqIAxX6cS/boVez7DtxBuCPlRPRUPLOpJ0upMbS1vNXDwVQ/CAXeShzc/94ASDKgFPV9UH6jF/7zBTUE"
    b"bItOkrMHQG3MC9h0zyeWQKqrnf8RD6HOP/J5sCOx9CXk5SDINHbSRV+gbuH1swlx7ReiM0gohFCRCmg9Qzau5Sj9svyLcVaxZeMG"
    b"qzkqG/MO5Sbagf0f+GP18QFSESnCZqgh2HILVU9nkrj+8fG+Hik0WINuGggwacgW7BlXYzLo0Cqqscmgev4Juk6Tqq+RF/b1x8YN"
    b"dMlee35NWFdlBILqpW9rz24Ys8er87dtt07RamfVygq9eazqcDI77hTg7FvgLy1iIVtPjWX4EAKDdh+kwWop0x8Uveh4EwfZZNkq"
    b"qJEABT8oJcGPTRSCd1PeaWymVIWdoGaXaIKaIrZQZVI2adA6S47BswibuBvAU2CRTkqYhczS+CAsGl6SjDXm0q5B57vNOFF09Tr3"
    b"mtUhL9twtc3UVqR3aipCtx8mFzKVc440nSKmJIGTibbO7VPLVgGmomEeeomyy0v5aO8FGP6u3WLH42A/c1p0hQFWTqy2N/QJHkSO"
    b"ffbBvwekjRsYsHgMtQ69IVMDb/nUbZFUIT+SYcNDQ/1HMVx56T/SchUqcYIvZA855cY/NDKRzRKjZTsHAQyFyN3YbkGxxFdeaYd1"
    b"6ki2rbP3sVIbuqJwHjqgiWCT+SN+RIKSMYEe+PRXGQ1Dfl8r+xDzB6A0JXlEptM5JIbcCDl5wx/aidz9izcmEb1YnSxd6fHonhl+"
    b"jbzpbb2vBMn01D6VttMU0bZp7ZFoIyztcd7xeCnaTQExehaTzGGxdNIJFwvhM81CJcqYQEZmKafGdBBlBIHggSy+O8onT+dKQ6jI"
    b"PwGyqgDp5bGFWVBpP1wopZVSI6XkaE7cRCJrphOz0o2YnXzi8VjArUarnaMQrTU0HBjMrB0SJFiMPIHO7woqfKdVszoa2/c9yYmk"
    b"Vouc8JqvIxgpplDRxZjI+342v06D/oT212+OGo/PrM/M11Yf1a6sol12HsNTra2srK1eYIdTY+FS9dEvwhOJwvGJg7sLeDYeDw1+"
    b"e7Q6dx8dnmZE5CrlfDb6eQrkhN6P5JCUMdSQHCKbEWRqXyysvXhk3JlnZDUGo3FU47WlZS0iqE8YgXHvEeS9v/ZvT+w9EAex+VA/"
    b"XxWA7MdmLS5GIvFE4v32xPv88VDQnWbZkV2ldvYPYHjAvgO71XIHDvbv2d+3E5O9ix3Y0/dvIAs7ih3sf3v3IZSR3zu4pyGSoL+5"
    b"Ab3Xx+Z+vAIOJXuHjEQbURmKpefJkexDBBmFkUSZA2rQZTxfAZmsgaOt3l5KNJeANoUf2AYCMppbw2RhbStODGczKWsCimaYoS0s"
    b"jMzFqGxdocJYK7Za3sOy1gRFEKMvQQ5xoWyoi3gztImDwnUI5XCQdcr+kUwWAxMx+/C7lkteHyblqlUe7OnA6Bw2TkjQHTsCLqpD"
    b"RxSUQDlgTaB5brmLYJofGnVco04hH9uMjsFexaHzjHqdq9+X1iugI0ohit+QHvy+YklXRVHxqpq12CgGmqPMQm9cuqSPZjBYjfwm"
    b"32V5ZVD4osENyZWaEXCFh0a7T/Po0CiKigP3vWYTGw2TNc15qbRL+goc2R+NACmcYSNI3G0NAZkcxAXHKZR7MxhHMQfpcLeybpVL"
    b"NJQClAkossn779Clk1N6bBG8kH7Rc5W/NZzyJjQOnsobDs45j12EAr68HNdzyotvXtoXHTQSchXnsl0i2CAAOUknHqUwvWnYcvRD"
    b"MaXeku+D9Cftwa7PfEHCgw+oubJsARH+gxD8Bj6JBmOYmfQStwbJIRFpHtv4xc7+93fv6PdanDy+ME3xBw9lkOuQd4h+4lPvJPb1"
    b"UDNgTqu3NEMq/mzoTuPzuOXYguh5jbL4/FkTXkmbZmYQMVCWPpC7Zx/w9hn068auPmb8d8feG4baYAQdlQaaT9k/E6vNY2ZWHmi6"
    b"YjSeUiQSC/ni5SU2GVlokSVPlip98pAT52GfYTq0j7dsicsq7syjpHrpvnD6WXhuHF/GuE60hVp9cMv45qQ8iy92+duFC60jBIX1"
    b"gcMI40orvS2kqwO3T5G2bXJ2QsRd8TeKl23zYWIHweqlb6vn5tdWr6NcvbRinHggRNh3BgYOHBJmMGgz3vhxco4voqYI15fWr5yl"
    b"3Q3ROx6eDqBVH+zfu3+gXyrXfQNOrdv+Hdh+T0tDvyVZzGvJ9YQVcHomuTJ5+Ce58hwa6Bt475DFVQrjMLXFFc1WwGhBItxdJPZT"
    b"jIe56oVZ0ZWAkO+zQOPmbQpF75hQNFNGdQ7khFcDN+p5GWjI4zvxdwSyVfPoTXkLMRQm4hIx7F35MHy1p26JpOdv2Ll8/+S4TxGU"
    b"PHHkSFWe7p0b7k55kkhQceHsa3JVtWuTyrGzJHeV/PGg1hVwhyBgemlxbzbxNinv/6jni0HzjDqjEmxe/0SK0/g4tRf0gDPujZlJ"
    b"nAVFE01He3us4w8iUH8yg65yHfF3tytqlnXtvNfGq/eWgnlDegO/gM1ixNuxxuLT+o+3FJQERxXCYxPbReCfwEpca6hPzyeHszpe"
    b"Ro9WNqA6YjbiGQmPIhBYs99jU99iSUi1on3wKp7sBT7bvJen61TSf38/SKb7kh3B62Q6mar48VTSYE+kIzy0UT/YvE/LReARCbJt"
    b"bs6arucpulBC3MFqGu196ge77KJehapk8iJ8B3T7bazCQcaqkpFP+igGplXQ8VH4CAErzExaR8LH9SN+zjLcEVd8oZXIm0lckPCz"
    b"ldFm8YUMFGlqM0KZwAYPldduLkjlqgtNHxJSq4a/uAvxN6x7MCIfojAEW7R4p6wbismT5hH4AK/bTCjKzqsDeEQtrsVeCms++86u"
    b"cRJ3Moer52cJZ61H4DQkswW1yWHI19Ue1KLxDtMIksmn9SnLY2NSDZoIqvxkpjCBlqZJvkyXMr8GoGlxnhy2bSzKj/a5OZmk4oDl"
    b"IOUYaqKnE4aeedVE9LlvjUagL4fpID2kBUJ0v7HfF/HhGPlNzP9mKxkIAH7hqV27GvrrAESK3xqayI/pU9nMyBE/n69lMJGeWGwo"
    b"EBJ75T7KKkUKeQeY5dcTtMCxy91LbJSbhLp4bP3ru9UbZ6sXr6AkfWHW7euDZzsSw4UpPx0h1XKwupSOTGb0w3QcoZRK9fB8UsOw"
    b"OAOrwJ+hnkZUgd4acVE6wPfPYlUUKNIepguTubO1HgEFpswQChsCleY2qXLmY2FamEhVYBCKoIn5fdt2+4IqaKhWgh8KwEy1xb0h"
    b"CL1AoxzvhlGIRHGumog77uj2rvQv9kq3WJUSQFfNxA4IFvy2J8LhMP6noIFobzFzNEDGDMQjSgSpgMp/WyNBjLhDQw+jnsBYKy89"
    b"9FZO4czFWPDV4kHZJXbSkjAlJbQ4DigPitvat0BX9GjmC8IaUu6L34ZMkxgIh1/nQGC4d5SolLDr2Z2mUJi0NUjMWVTNGRAHEWpR"
    b"KJmM/kjJbOBu+mhSva39aIFUqgAO7Qpwaxmdy5XhbEL2WMLWXYg9TH8fZsHTXypM6B5rF8ECsVFd5Y9pGZQDbtVQ/piiv5uAAqJA"
    b"qtCgQKrgVSBV6Ih7FsAP3jWUU41QSnkWSGYatAE+NChQaFTAsw3oZ5Y/IvaI5e1ANqdjP/ZXkHAPEkL0t8A3GfiVWCXQexIAzmDq"
    b"HZHgNNQ7xypZBk2uwkOmXHcmIrNBpymJtgLYP64C2AfOAjBlkhPZSqIJu8TaB+M9XRabKicxbEiCVspmhbp6VOaGVZTNk9T4b1Ct"
    b"fUh7wwbYthgo+WyrviPWSkNMgGtvEZzwDeK+kQ41wc6BG6xdKnKWDM7FlHg7iQrqA9QtOPIjJgWYg0GIIxmoQ6aWdQ4Sf2vW3Upp"
    b"+1Dxh8OZdAU9CuON8elSuLY9iE0mz5t4Ip6IfdlV6nVpNV1KF6t49NAXv7kABuzf7QFt7MqPbzgz6vOyTXiMl9JrAeV6AtAVSkc2"
    b"ot2UvRexTEa3d4t/M5SXGlQ7AaiwR7ORopgfwc3BchR1krELWNPuUfpB7R7uNaZ1anB4yBwea16a8IKan5S4BOUIihlcThT1EifR"
    b"Pd16fiKnl1CBFj0ZcAaIEummhBQZwopBybEUAvb3RWFHAhEzyYGb5W2IwaXM9ipochAqjElFwdRUQnHe6qv2xiC90T05zlaaq1Ji"
    b"JJscFRf9qrMGv4HQH8eb+5CGrXUskfq/7L3nuiLX1S76v69isQibgqZFLGCRc86ZPg0UUECRCihyeqQty8rBtqxgy5Zk2ZIcFGx/"
    b"suSWZN3Lt7VWd//yLZyaFaAIK/Qn+Tz7x/EjrwZq1sxzpDnGO0YDgvJ2JlcUHM9tLRv9SM3VUkEBoKZyX5aeaC7nIiz1REbTDZ0H"
    b"3eFUQK89KHDlwdh7i1qSs/2ObI8N2+AlVJ99DDbYpuljZJ8teBXpB0aWI/3TsOfjHnQdfd904cDP8pIqmd1IrcdRfsAs2GYaKCed"
    b"TTNXiGgkp75iI+FHNxJ+ZCPhxzcSTeU3XEHHlgZHjlJ4jm46nNl0+HYqgBbCrezyIe1S3WNj4tZ8tt/O7mhBClhOfcYdx6d9EYqc"
    b"bkYsNl3Kyg46QKtoVw+WQ2g5bGlHl6FW/TbLVW/vkpPb2/Nxm9PN27tSEBNAQGdEKtJqE6OjbSw1FLj7Rj/rohPm857fdg8nsCF9"
    b"988F7gNmS46pZlsItELBPdC5jNknuwhpbPEdneNIAgJKrduUPtu+KKX2F8gkTWX3QCeHXZHSOi75DNqbDwCWsz8bP9qoSe2ArP70"
    b"h46cW5bUWNU3Mhls7BSbV2lTBfv1UGKl+ehOcenJDtU8tC6caLaWBfD+5caEa5ZQDdaufFoboOjpNe/RR4tsjX4FpCM7JRkAsAzJ"
    b"KaBHsuvcURxBG9wuFln81mWJRY7uIzVrO6aty52eulhBu9wTBY7p1qTMPUkcUzJDFTkFaQdM+CYWOYcr7GDMcbQddi+GhAlV3Bpi"
    b"qfW4tXsHRpYB9PhmLYai6hMmSOa7Z7fmaqAEFxmETfrzvrFmazVh2wRKMyh7CtLZsH3aVgROA1CAt9UZT3Q37SJ46eThP1548MuX"
    b"OD0E8KEH3bjLafKM27502/S9raGHycVFWWy4uDvAmELHWF1JHqiCrPHlcJIYWwL5uLUx0dC17lAM6sEhudhNXkF3dxOmAb5Buw+3"
    b"HaYrlFJnZ9u326xViNnkIK/wRpyXb8R3+mVS+mEm6NCPfceURg9yrz+AtNGlj2JkHjXKHvJDitHdjB3SWJ1kg9tbUY5QO+pQBmZ2"
    b"EmjoT/CMHOVWCNu/wd2pHwQ5bCUGZjNzfpFuGzRzj+I1Aydfoq+SybJ3OdWdHa/7HkcyoTpHy5vs8rHjPvx1o/cUGe2M/sI0sKOJ"
    b"MYuw33MaJBYg0nPePMyOdVTNZjSkIiNwH00nszMgs+lg9vefU8IntW7H07/snp59rgpevMut8mgyK3bQjEn9ioW9Ial978uLd/6y"
    b"Q8iumYVdNeF/0ubDfz1z/sIfv//u/YunPgOo0c++Cly//vH3I+3TsjMzReDAbFrenaoNIdnp/JhhTQR47e52G55xtqSUUa7ZdkBN"
    b"96A77eboGB4CZSsCBPT/kR8KD+AWjnpCygi6S4La7rILeLa3lIDWUxl4KsNBkSGH4kuzkTGc/DY5RgY9Wnxd/Yfzc/jL5hXToTh2"
    b"cMTJQoqDEpyJNXFW74hT6T7B31THYvDvl7ix9MA6HT786ANSdAE5Gykxht7qXHmiPKrVKIQozkUyPYs3Ydl0RQBTYYgPUEo2o9yA"
    b"KoSYU/umFEcLOHj8GK2Cc7B9/RATmaEFVG5iClGWirsFoTtffXgSR8l30MHZyaOnPz5/7qcP//XPB9+8xcC8jjWyclVWRbD2TMZg"
    b"Y8qoSAKI8yaIvTn/9W9P1HIVwL45f+Xri1eeB2koX3uJdtJ78OcXz5/7GqRuOPnvJ18n/wNgrheffHDx1menF+++xiQte+E9gJzM"
    b"ZFR6CmAe/+9/UvA5L56/+tzDp7+9+Pknp8Db871/nv/6PeDnSaP+eF02pysOoib2kAFZUKDVrVtsisBoJJ6kcWOARUevB9DOClKB"
    b"ICVBNkEhDQx0/s2T58/8/d/f/ArIUWRZsHeoXLog29UJSI3+zVsgDeg7f7l45/4JlWDjhMr099yjD984/+qj8+/+TMdGXfz8t9vE"
    b"hxT6KJO9kk9O/7PAwROM/08g6RpZGADuvnmyyfUHEDnJ/gB/0BdeoPFvL17/58Vzr9EuMyfnL4M8qI+efJKc/U3aNjGVSjUKoAqg"
    b"h08+BQbzr5+AFqNxl9sVp1NjMhPChBhu5sfhTYUBEKrixGgkl2vzO5jjYjQesbvYhwp48zCZDHJwd/Ty7WshW5Z8kkj4ImHwSL15"
    b"AJySXGd74AHUCoJIPXLt5CDimcoiTH6hI25OmQSCBPnLYrXa1HU5ditTwJ7yBZ03zdW38861CfvIilCkQx47rF2ls/ZROJm04nVV"
    b"tj7aoeuwscMseYeDuDRV3mGavMOXr86Vx+TJ2wzicbLlHWkLpMy7Ybq8Y8P8n+TMO9IL4Hy1GdFjps87rO7upqrHzaQ3xEmGNUbb"
    b"QOeiceq5yjml3u26obApIBh3FOq1sysLblXDjS2VqxRuTIE61lICwPLPbuJzQha8uzFucuyaO2Yc2rq3ka8479BGk23796Cjnipn"
    b"tw4lW8ZODzNi7W6PL5eir3Bl2emXjtsvBXzci2bHBnDYHrUym5QfdG205wjrKMJxtmYbMx24s1DVsLuFUk6KTPKkK3NHVckdCOC2"
    b"z+g0xbuQRByfEMY4tPVv2ksesMNOIW6Jx0ohhU57aGWIVpn8JrJNshTFD4dROgoHx8VSol3DAZOC78h3r2LoSeJeHO8uKSm4fH2f"
    b"BpZ89NY/Lj79gpRwQJaGb3/x6O3XSL59dnL+m1dJOeUJCrLk5fe//xZgPV+89Pz583/8/tu3AUTtp2+SfP/Rk+/SQgyFmE0y7g3/"
    b"v3jxDZAHnJIC2DiVLb0AwBU0qNGmr7Kj0QcbV3b2DeB7eVliKg4cEfnfMemYFgjpFBU0MC7dwz3Fazu1VC4cNpcDlcjnDsmuN93Z"
    b"DcA8nq2Sg2h0FYrfkYyVB2hZfJBTA0TJ0Dk2FDBxQmqN579/9+yEHsfD75599MvvwMJ++sfNUpCyG/309snD9z9+8Mrn3391/3ST"
    b"45wrip4ertTxAIjdHGfXZlBhnCQ5SGvUhyMYVI8DL3UstPVozMM1OdV2mjmyaw49wA+3ET1/bO61I524AhPsYBzA6YkbzLCfp41/"
    b"wgDCUZlTGLR1KqHrv7/5Nfnh+/uv0L2iLdYAYZ9NtkJjdW5P6ev/IE/pxXN/AsknKJszdwcweijVHeAndXRyTSZK1wHCE8WyyMJA"
    b"mmEp44861/R4aFvJibD6BEOVN+3e3jb7OPPN5i2T39q3MNAZ3jhLcV0Oyl04DTaPJLe2PepAapvAfsctcWewyS5JamzQ3SvyS5Jv"
    b"X5Vekh0YFdRAlj0wp+7l/6JWiMrWdu2Yd3JQnt66rFW6NogRfcmPnMyU1MW1/MAXm1xIJrfZrR9G2ll0MYDLugfEQGOxnD3xRIOu"
    b"qTpCus0RwBXag2bgA4BhNqvMqx8wuVtee+U2pdV/+gWdvQIAe9Oo7F98zoB+U8qsGByud94l1fuLV37H5kigz+7FU787//3LgFJT"
    b"iVXOn3sW5Nb681sXXz0DUfi3oMdOX9zlSBZT4aQvSMG8yjkhmhO0TF2JUdA6FODBJon69VLSJqIEgKJQaXDorDAA3vetVy7eeBZk"
    b"KiEH/sw75/cBNMr5ay8BAeD1zy5eeookFOefvHlCtgnggi/eAJjAJ2NF8c6dOyfff/37B8+/BAZA1Q4mj1P84Yt/OP/yb+fvfPzw"
    b"sw8vnn6GET2+vv/gzy9evPXe+ec/AXaEb34FjA0v/w7o+dRc0nXSk3jxxYtkb6i6wQK89yU9ZXtIaiSFANX8FMAL//eT79Bxkw/u"
    b"f0Z35b+f/A0wrbz50cV771P5Sz67+M2TLN3boK4hE3I+2Xh3ZnqPBbmDZcDYQC/whU1sj1XFdCWMvyFJITEQl0Q5atFv3WPNfUxr"
    b"pDrKVAfIKQVOj7Sx6pEquVkx2HpZoZzb6laS0TEy4rXy4WNIZ9dIZocQQ48rWFFXJOwAKVK6Ge3ZPi07Ol2b8tdd+tCwG6dC4gny"
    b"P7D375Bni+Iue2g6/RE+RLf1giuvGmo65YaYHshtVD7MHwhxetzed/uEUVfOuEmXr4AnZef8MjTeayS168FFqLHuSAg7ohe1s+ky"
    b"RxOdbyHh9kF8dwkfwHZ5fLK3Z4Rb7iH1v/ACl3qT8tTDD54BqOQ/f2mXDdDY54CIUHH4D77+xcVvf3L7hOQLIHKf1azIsg8+fpGk"
    b"RSCQ//V/clM6kCPY4rwcI+TbwewE8zEvXu5BxXxfMBA4FLzh2cndxRYq8IythAK4qZGnDawr2D9g15+u7q3YqaZAU4vA1s5Ry2+q"
    b"gO+baxj/HrDwt7eJYncU/9vAEnrECks5gLLtmo7Oy54cc/n1CC0lXDz5NSMaU1hfBx4WG1mQ62ixvY3nhsuwRg8qX8qe1Ysa7W6k"
    b"FGs1MrGeGbu7f6cLR65zuf05uFXa2mlYTFm29E1mhpyKi+f/RQostB/Ho/f/cf7X//3g1z8/PeY4wrmPOTHffPYPfUYur5Yx2u3P"
    b"IQsOB5q8veMUQ9vhqPKPcXtFu0oUj2zGQ4ebgz5eszNB/0Fhyt3osRaDmqg9nefBXz7cRa49MgfgM3t88QEpZ3eRNgCZ7iDDYhfA"
    b"fhw4I9I3lD2c2BjYKDfeS1yp6GxhzC0o/S5F9X71kxNwr/dEjWzp5OFnX5OU8vyVd88/evH8178mJS6y6w/eAxdGyLiieKIB/pAE"
    b"Dzl58Mnz9A0RSxjLbby8MalSrmib/oGFJGWGjcsbp+vAsimXQ8yKYtXpde6DoAmyJdZzEPSaVLXIF/edBi/zF2Snab8419pMNrCP"
    b"V9QZbu3F5OO79CuMq+CeqZglGJ0tmGMZhN7TXnjc/1M/ot3KmP0AcAYp1I12W6yiQiArwPtMqaXlKVAXWS10adpR8uF2YNRsMh3d"
    b"2GuP3Phe7dhJc1cQKD5+AvSQlN7fIncIgDCk9sz3X30CMlaRutKnv6UTZ26MFSB95r9eZO4Cwd45Of/sG5L9nr/6J3BT+cHnj979"
    b"O2cL0ct73fJzHUeZqSMfXL/8u7Zw1llys4CUa+XlJ49qBCwSOAdcAAucoP0d/8cDQP4/HgA4vscGsNkgkwEAL6SEBzqm8yg9OeI/"
    b"SRHMyx0L2Nv9Q58C7pPjDgEgsen931389p1Hv/ntiUKuk5Nfv3v45We0L8CjX/8U5Ld5/eOT8riiFNvJd9MOJXTy4KOnyH222ZSu"
    b"KUmqqaSkWLMFkrQBZfP+T8knm2v187eZ/KYXL/zh5NRNoc6T1PqEkrVIDYXkHMgJHU0+oI8kGNspfVNObuuHn/4emGfv//rivWfP"
    b"n/3pw49++uh3P2M78GtaCwaMGvTz5Pzzv9JZuclfzp/5x/mnT9OOHwCf9KtnLt7+nOQelEEBIGHZ7EEXk5bJEXG6HJQnAbMdmX2p"
    b"oj402F8a6Jh9JKc/jHty/SmzB8anq1tFW8rpixQTtlA06Nqpltok1LsVGV0tyn7AeyOCfkQu4Ckd3NkZUB+qdBwpSZbBo400SrE5"
    b"Wqrl+Jhw9xUpLN3lCpuA5lDw64xE8+xL56/9hJ7Mh99+DKK0qicborPHqABNOLn423c0daKJ1S6rYnJC01tsu2npvp1xOrOTo/EG"
    b"/quH5xv0FET0HHqp0kdcfdUR37TI0nDORV7xBg7tW1/2g+vCTQ3ARYKCAmaKS7ePzJc5qR+xek+LG7/4vWo4htnLI542PaYvOulP"
    b"+xH7tMxi2jy9dZmnJBVcdHBHS78OGjCzHb7JBe2OF9+lfacrP9s0ciTUdRNNw17Vgmlny3OePFbvNlfZnF6wnv/McA96sdV6xAfC"
    b"x9mxHJ10C8dZy3Fn0R2X+oPJ2Q72HikLqkHrp9c4+G27DaQj5iMjXB2jYmdHwhXA6aZySzJ33YfLfMTvj80rS729Q9AA7iAIyD1k"
    b"khtIPfotCkP/KAnc5XgADo1+uJUBqe/UII/zgA0Loi8rqJc3veypt53kBF4c4v5d/PK/AAt949nvv/4HgMR67cOHT3/78Hd/ppnY"
    b"1jGMYk0kiaV1HBbS7qSGkGSO0rDO3/mYruX8+ZdJ1rxLdlnfSEB9AUT9BpTEuOMmdICC9zh6+x61ul5tZyGSdpeUC46xD4yxs2i7"
    b"mFC0h+lwf1dwFb0toMf1njQU2MdOVMZ207B+pTf0s/mRQjBooJIfMwTjxlEWl4dM0J36vzNkYnMl97hBE9TLwEPyxMSNXZBxttKO"
    b"/8KmOCeWgv5Byu2IeWvZuClqHuV/zHV7B/6473xMS2bnP30GuH2++d7F338JDKzfvEo7Lp9CezEZoPTdbafOLung/x+R8QMjMn70"
    b"oIeD5f+PRj3QalZxjFaG+GAjox/t8mOGRRwKGEycBBsScXUEBENvud5zYLvcPjk6tN1xQNcGK1wXPHPTyITjMQ47AVjEjY2Y33/1"
    b"yY3CEdipIfDBcBecmHlyi81wWkxQjsgJ2kN6JwUX7Zv+6MnXzn/zJo0qfP7Ce2STJ6GomqQwD//1z++/epH8S3aE6gKdhgvks33n"
    b"c67q/vC73zIixybLVrEIlqNY5MSho+3abe79IX1DcutIlArLwnc9Thgkq0Pb/5EHBzUwkIsg6QUnf85OfwhuPoydexom+v1oprBN"
    b"xRuXnqsCZ39I8Cw7iXfoqzAuKj/7M3E8O8Vd8hFIUn53RJHTEaWGUMXJb3fvUe4mo3ucE8M/Of/9s+AaDgQdfPDg67fBJgQzCsyJ"
    b"tBEIBIHd//PFO3+it8ztE9qE8+jJV7//5j3KvZEUZ4ETArnP6HG98jW5j7j+UlSvt/Nn2s7lbhHOhHJ8f8hvu8XYW7KtL8zm0c49"
    b"0RFmvi1ESqNYl7rd2DfJQUdK0/r3zm3HhtVzJnMzS8zUUQecrKZbYcPp3v+YnbKHX3xOzxed8g/ckn4IEpt/86uNjYzcFQfTuI2C"
    b"PZSIuaIwtLtnabCRe7t1cYCSQEQAQM6gIEXIz2DncNvbe7NCUhp6KbnuDxuigE572ACtikHZPYWIe0+zfRV4CHPrNZ8cCSzhEJ0e"
    b"lRCBojQndLzTzuVNGQEJbFldYPco00sJSjCLyIRbbcBIaVZJi0CAxZbJU0weMvqfIqmmN4Zi7vTRzUH0pZecg1tMKQB7e38Lf8jg"
    b"rnDmeE962NXKDpg39827RzjbJaF4HODBkxuaQbavbOEaqRm+HrWAEuwAZhEzl+yYqBk7cIBk3F92G6OmdeNYvtmFLaxHFqfrlh27"
    b"EqZEPyqG71DCEe9hqOxOLgvTAnoAmnniCZK0H0oZohOxmA6DUuqo1d/zrSTpFFO9At5BftkqXFUmgy3VjBDEU+08Z0nUtcGf+9Tz"
    b"9pGVoWbj8AErlLGdkW7jNshTcZedYOq8nNGrJGNPj+IedFVO35tVAVQ7MNC7TA/Odk2poJhxjxKzSB9m0z7VP7t054GKbu8Xv3QL"
    b"UpBau40eLPCNh7fHdA4x5tgq9lnYprb9B9K9Q83JegpCkYoM1h9FHo/Fi+xfN7HO019TIaEPv3v24p13L557Azg/f/HUxZv/OH/m"
    b"OeCI+dpLNF+jZQZQFly7PPfa+QvvMlkqXnvl4aeff//tq6RQS5ag40e5LGzX2Y+VZvZFlq2UA+QVIFptSt46dJg+O7GTk31VGMmN"
    b"PeaOOqkxXo8HzhBcV7e98Jc96gn0A7KGx1UOuZ673391/8Ef7x/RCDmC4qZDh4f8SDgzMrmkMoa50u/sgNseSzPBIRZ7Nt/r8Owv"
    b"i2a4Ud73r8k9yJ2f8988S3u5njGxBttaOXIJBlKNXXs4zvbDtEwnu1LkTiCd0XTIR4kh3mMoySasbDe89jhXKzMhh9Q6cE7yJpqM"
    b"rHf3jRnIy0W/t29wYQLMGJ8LYL7bDVhlQmnpwNV9l0E6GcMR3H3g6Im0sSEd2wpcQ8GF8SlFUU53VVDGGMyUJ4uyn8gjsfnYPSnG"
    b"UragL5krBn1hVzFsC7mKyUgxxmS7pWpnHIXZgFTKH3VJrzPHM5CpEzoMrt3NkcDGEHNiO6lY5Lvb6OJ7t/ZiakFH74J/NzG2WymZ"
    b"focNqqWwHkEyAFYIhu7tbQ72hUsiY5nn1DZgSh6JXgWmKKbgJd7KtJGALnOLG39wiT8fhWRFTzUFtw6m+fQWxweY/rJNWHw0rSR7"
    b"7q4O7CNVJSqqbhtttxte9+iDVy5e+Yj2WAdR/2++Rxagg3VYRWlrl/jVT+gndHQDWR9wQ/3iy4e/+/Oj158imRFJOB988jxDBBi/"
    b"7R3FBfBTNeMGDk7DkE3ixPT1/NU/nT/z1MNPvzpRB8A+p1wk6ECxi/c/ePT2yw/ufwRiAZ75x/ffvr1xLvj+qz9cvPcNqRYD/fq5"
    b"Lx89+fzFi3+kXWVZlogPqhRZvsts3Y3f++bMkNOuVMByzr0K9c4mPxd9+DY3OROkC7QMcltSxXYMGNwBm7f+qlfcIXCiIR9++NTF"
    b"87+gew9ybr1G4xR88O9vXqKjregVe4LOynXxwhvnL3wM4u6oIA4QtPDsJw8/A3gOF7/5A1iebz8FjiHbhvbirx785S+0RMGYrpjA"
    b"lc//ev7a08DDQyNXnjz4yT9IeYNUk0/pUD3GhsIVN47GjyoPb69vMjXHdaNKrU6bKkhquV/r0bBHergPX/wDsyvoZDn3f7pJn0Oj"
    b"ZQAvrw/fIKeJ5mpgoM+/fPHqa+fk3w+evHj3D/T0/Pub5x4++/fzz3/26M3/evSr109g+cmDj37OoEscROdfnb/MRCWaPnSQPyYP"
    b"0WbTIc54atOJAIFf0sah40ABoSZqUXT6nMWAK3dGvX6X/QqgMal0LO02ScpPmafcn+6tDo3hl+ZN3tWyCOJ6AY/ymwej4aRI5bAW"
    b"svdHHFo3LMdEn7vDkRcZPgGsNWgb2A+YN8TFrSN6kdJE6Sapv9Dtk8sq3FLfS5PH7/AahpAfZNS5VE7lkPfHFFe5GfgefHOf3JT0"
    b"Vj4itJJcjJwP+rKR/Xw4C1dAAzETcPfeEY+KPTn/ugHRiBdUFy7Hmbj0EBwoNmBILDAjPekgfIGjK7CNQZfWx+zrwzm+ugsHG50L"
    b"obDpHuPWsTuVl1e8W45lO9vooSO0jeQZtDwBFMfP/0pFkj3FSOwb2kaT+xdeAGFvVOwgycWB/gkS0T745dsgRP6LL8kdRRK+Y6Ts"
    b"YJVvMp4rF/ESp3Hqgn4b78FZx0vc24/97zr17Ojhvrspv68e7x0DVkfelr8cLoURbjZJx25+9flYKt2+aren2HHtO6BHN72CfWyV"
    b"8pJ2Kf5LEyrGv5qSaKjNt9mQYJdSYiXtikN+vnjjcyAAUe/RwE7g5uPVlwHT/tm34ELvzY8efPOL80/eOsp9qdSrbLpsGsgd61KB"
    b"eeDenOU1B6HIR2bosau6LCaNCg889Le6JDb9ppHpQoK5OuI66AIYDCpKllLQD14iFTma5YH74tund5o4qTuDO09SgbrMvwuCoCut"
    b"j/uC/OUelvsBQntzfh3Po0Xk8+d+TZK+41YI6NbO3SSlalHOgRSHAnSGPNyMmyD7062jF4/UXTPgKzeK6uJcRjEsmZNAi71h3uib"
    b"u+q7+NbRAMzLMtYdu3BijcsKeO+K99jt7u5vR250TZtPu9e5pi3d5MKX/1gWANraQ1/W0A8p8K1j+GZXKPpddEolCRxsa4Eu0fyJ"
    b"XXgprgq/p9UfNej8B005IMyJ3uvPAOWPVNdfe4lGS/n+q789fP+ljbooPn/5l48++C05wke/+wlJNMkt+ODjF89//tLW3ZFW1qmA"
    b"dJK2grTOFBF+4uLF56kNwPFt/L/VgnTV9rm5zWZ7rOlnW8PRldYcFp3sCvi5TTptzhoAqAEKt0i8Y2ohV+pwaUj29ujtP51/+vSD"
    b"T57fgBadnVy88+T5739F/nYCEyDMAij5X/6VXHumOfH5U384v/8liBf++h2A3MjuChDC8eFTJ4q1krh9woQpUdkbL55+5vynX5Aa"
    b"Lij3xeegLQro8DYVbvn7X1HN/YvNhA1sEBDLYhmKDQZ+B6n0R+TMsfHzJviO/HAOrzZ/ssdlby/siI58EJ/36PWnLt55F2BcvPoZ"
    b"EAO+/BuwN3E3O8kL/vAtGOdLpMZO952+2adTmO/ldT26z37AXvth++2SPfdDp7EGPNzbnKmklo2UY1CEQMWXGairA5J+7hE1LuW6"
    b"zfbxbI+DHcbasTAoVCDmt1+f3//lBhvj4su3Lv76ORDhNsIgJeS9yLFCUdYsQK3YHc0hUj8acQH5wm+40mBZCa6/1z4Q42EFgBdt"
    b"KmAZEJt1cIDSug69AFfP+aVs5UiE44vfAcAXmr5QKiCtGp6/8zFAiH31c1IRZCgEdWjE9BLQJ50JLAas5MM3Ln6zaxFkDtSz9x+8"
    b"/vWj3/xug6/y/T9fPKepyWe/AXnhN5Bfr/5spxaw7s+D5bzNghhw7JdPXDzzO9pWSfYV1EUl2d5DcqUlji1+2MW7r+2Bh5FVH4Wx"
    b"NTB0WUrzShrd9eLTLx4++SaFKfen7Zy9/TGgwP96hh7WPiQLde076oqPOLscqLyXyQqXHNjrzWwbq8NOU1tIzCT1SUwKeOTWNZHd"
    b"BDE9aAfv0ubGO5ToJ4ZuXd0S1cqtWwxQXCqcsCV9CbcPhGyA4zbqEsgQI2oYUGFOd3JoMol8geGL2bhbH0Nqwsgtu9motCsWszfO"
    b"f/9f5EzTKGI7CIf/58mnwCz/+5vnzr/79sEv//Dvb56/eO6Nk2Od49CHISkAAmcUOvfiLmDOnTY+ISXDXegGsjw9OwQgFmIGxuT0"
    b"ikyLRA8FsUTgzbvw2b07DFzW7VMQLrUDzgMwuGSnrDEIvHd5rW20Rg6c8nsC0ihZlq1YRuFw7bBhsuwBAA316mVwXPut7UBtdaiM"
    b"xkMxVQPELN2BhkwXPx55cmRNjkImnMiYam5vviv2B3ZsCIeJSelrNRrjqzZkFb8q8xs9EgogaHdWaGF1t23G65D1R9k85ORLBa2Z"
    b"GVdIys+d/mX3Svq6yWA5/WaL7/sUe0mRoU1uUOBo4U0mowz6DfMztMEwGeIVHHhRDRiJ5RQUfkJxR8FcK1JgztznjbqMJkgcj+I2"
    b"Xi92SPKEbG7pJSTxIM7AST1C4rgrwHUQHCAdYuuAuAW4AdeVR/KEkNoj9Zn2yOshQ07MDTlYOjaSoih9Qky/dYf6fVtsg4ZFnnLq"
    b"EY0MR/5Mw8FxfmN/unt6ehA9CrbbhvPuJgTfNsD0APRzHxZPptic/DunO5WzIDi72SjH1IXLpm6sdhwxamNVYtSq072klgzfIKvi"
    b"Dr7PjpO6xTySJ3J7IcR9rbo/QXuN7dwVcV/ELn9xxdkeNQRrM5sLWJQYDxBm1x1PPLb1wCUPSJEFAaRiCKEjBWh8qi0uYHLWQ8n1"
    b"OQXE+QnKD8xwUmmAVRyaRsOaTHd6k1oYdEFqF1OQH0yXuaawo2930QoFZ0T2oNLGCXS/tW1xQnwFYBdVdlLD2ugdymt60/6+tBBJ"
    b"HLmxoLk4uwhVnAIz2p5Raq6BetXF+8jZSVgnV5LUjg6TPL//C5INP/z86fOffUsKaLudL1KEhYK6NFHmPminFY8r+SM3Qt+UcvYT"
    b"9QxMYHu4cUsmC9IxCEc2EhCKqbQBQCX+7OuHn71w8cYn/waeCy8zAgdzpYpVSWkDo/46cLyFoSArAm3De+4NJo0Dqalw5IybqJQU"
    b"yeVC7QPWtKMz0KeJekodJzl0+xIrPxeSn4vizqlmU4KqarGCVns9TWuKoYjTFdzHv+fezC5OmYypbDublxw2h9dFSgcSyfY30Hpi"
    b"vxnKbA7KOF1Jmy94ZGaqKIADpaIrQBP7L9At7dXqDDF5BXZrQrodpDWiO05T0U3PyTfYPoMEB+SYih2kx3maIGliyBblzBPlyUZd"
    b"Cw3wCXUVBP4Fti+SVjMyPWCc1VGnR/sgUZIXPqFXAG+dQvdIziDneNf2kBm4PwA93CWuZOEzOmqGJFdYB2X2B8dJguo4zbfPmN20"
    b"R6CpVStSiubpGb2GFK4amF765+J2OZlZ36uCmUHwnP5EVjBAK8DozAyYnhSyAP1h7/0dV4dTOuuDuOj1FOOuUCQJYtnDbp+H2imp"
    b"BMTlE1wUGHJ6mgTevQMmFjB+as6AkESMBmgRISoYRtOc25THfXdoUkLA358csfj0csK+4R9Kufxx2AepbLexCgJo+ROgXz8KE6Hi"
    b"uq/mIGDFZKCCAd4G/ejiMgqD5vQ/wncoDI3q7AaOuQcMaZtm8CYc6ZArMaSc2XKPR8u/+ef5P38Jrlpe/ytJy58AjjEdCyk3me7c"
    b"ERH0P7XO0DTttJdg7faI9o8pigKo0/EPk0THG/BWcs/tI62OubeLxEFDxKW10lBfYm5h8ie2MDkzdHlKPwbfdlVjapEOWqteLk0f"
    b"lMWuk7wZWFvoMn2VlgUo+VENsDvLpx2M5G7d+gk1u9fkUKVa2Bfr6fkj90qRYQZ4bTPJoKu7T3am/tC+Q3IPry95lyx1by866zHt"
    b"OYwzx+cvPHr2ZapaN+CAyWTwEC2dvgOnLXLAdPXZqxd/ef/R09+ef3P//DkGY52UWx5+9CGwv739GscDkrmgeOdJysHwRQrx+cuL"
    b"Nz4HBsJXP7t461/n34A4wxPaQ02x59xXQfeWl/qNXWBG36CcKBXbcwYgWFFmwsFLY2D9IihoUfAHA38mCDY0gUFnbL7kbaZ16i+H"
    b"SAF/X9o3fIgyuwv8xDS/s7OobU92Axz7031BgWIyoDdDvAgKUA5axN7t/ZBkAEBjvo4B7KQXv6ol8nTRQ79pa+QLlzb2gxkb1eJ/"
    b"iHnZKhVSAGW5l8zWJkmKLELh7QC+JPmP8TA2ScCVmZWv17F2WdrNFSxGY7kBCxvgI+pIHOE81N8dYGtQdscwCRgdrfqcHiWWO8oR"
    b"lY/gGip5vIlq56rqWYZ9k/pp0Ri0QS4d0wIFa30VraeQlMCbNXzUvYbS09YnNpCDNUYd7A3697sUX773o7GZIxuKvUHcsbJuzJUH"
    b"cbz7nnb03fK1jtRX+thxrjH3riBuXe7QyJme25cWW1zpFbm1LzHVbV2Or3xv18TEdoXrkHz5+6vb146JtZZdUgv0GKAkN3ODvmIT"
    b"HHH3P//ybw++fvX8tacvvn6fDs3Ycxcgf2ESOmrkytsn3LQ6j/74l++/eoEJ1rikoYdPUnkR3/oMXI198jy4Hf/lfz389lNupqQH"
    b"v/oJfcX2/T/fvXjxjYtXjjq1c/wIt1uUZLV0Pvi9EHNmtxtPNHfkV7iCbjMTye8oNZf7dR4Nd74yjppzHX8Im3QNaghwctpUUKPA"
    b"M09vKtVxyAm1XuXrqjtCV4BIyuZ9oerbyX9yPNcLg5fPhZWiacemss3l/Z3Dy53t2+R8Hbu9ODLIXSFEvR+4/eMYaK+uiZ6K20zi"
    b"gRMJk47nknHeUNw5ld+k/StElWvElSMLvr0P2qZoQKu7C0PdBYjle6u4Gyx9VDiEj9TzmLYQOiMNxbevkf56zKIQm1V5fEPJXh47"
    b"6PhOPbt6jQ6dZfc2zWEBehNRqfaeOMi2t396LgvH/0/IqZRkQGfP3HgJ3eFG2G5vzG9gt2FCVPfImdg+wFtoN4r1UIoM3j7ZbvI4"
    b"iDaifj0mtlHbHxj/mNL7Xu9X08ujLki78sgRVs7OAnTz7mw8nsi52jYKrklpdw6MzQPyWA5DlN3+3tEb8QNLP1sa2omaA79xUi4e"
    b"pE4GN2snR35W7OOzXWK1AyMEc8D6iYCL4gQ9bvHpJvcxBd49ADf/uxfRj2fgO8qm6S7coX1RirS/CnEsNOIyVxamAlr7IKcMHYNo"
    b"+Ut9Wy7xzKLnnsLdHQyvduGiEiHTDsHg47HF3VTCfJcz26sMqzkuMPvoD4xnShH8SxeDtr9LTSenJuDDLZYBbRv8BpE0SH3EL5KF"
    b"BEAIFFbfIdukobzpd7gOPuI0aIQ50GWsS1nR7+wf5d3qgHc3UkOL+9UyAyT3aaVRJEUqBnJlf4wMlWsgBCkjDsQHLwB2AjrFVQEP"
    b"Ct2hfXdMJ+15B7kDutHpkSyNELND1mmYvhXt5HFweIuRsKto12mgHeC2S+q9dWvvrQ10zf9aZHpqXaIwbelNnqDVJSeGGUQLKxKh"
    b"clInaBriskl4wS808FFNG/P50imt0TWRwA6VRTSOxbWlNDYN+fJevXc2T8TDULU+1HiJiLsNSaxwIzH1dPoaxPa/6KZi/UrSbx65"
    b"skNVBbFYpQWpVGcsjasZJKFAeAWxVdXDvOFCyokihdFwLurAuugkALURiVqVknTCueTaNleNM/G4PmQd6YUl87KEJ0dpW2cBZ8uY"
    b"1mhfBJmmpHrhyrVYxNXDjCEswJKjUbTuL40Mw7yl7+LDtYVfVA8t5m3ckc3jHlmjP8JDTb5PQQxyFrto3dNP6+XUvGzlaSTqhLaD"
    b"iGZ8M5bCMxA88BftkVnQ12ObmkacM6cr4nWmZpB3UBA0XC686hQ0yp5BPuZzjXSlZLnoNazz5nQoE8ho1j1ZIxIe5v04JhmJhhFT"
    b"B9bzyIdaV0maKbmFAzucL5n1fknCL7TN+/UuYmgyTfVmwWkeM8wqfiS0bhpxoXep5U1KltzM1dFicC/UzUxHE/W8tLbDqUB8OclZ"
    b"lfW2EcsO/M7qoqiQCPo9A1YOhVdTX9Ao8WACxFdM4hFdF3Pmlxl4NFfwmKaEUKQ2UvVr8b6ioegVi/L6ctz3iC0GJKqF+SWZxJoh"
    b"kuVERa/j2YI61WRYVPcLYW8/0cpZnKIWrlFhxYVb3123i4tpQeNYeJe1kM2XVddKk7LWFW/mVTN2rfiGdMg70kRN/rFKNOsVZLaE"
    b"M5nNOYSC5DSs7VqaMtOUyMlhLTwLxSA0g+ZaHpXfaTQXzcOFt2HzTR0FtdiiE6UrqalpNBX3B/WKz5ZNaXI4UbHMFQIx05S7X4su"
    b"IaVgjIpFq9HEIB5NqxGzC66GQt1CSatHkx1H0W7qtyL2wsyksOmIGGYM1TPrmrOakQ/Vi4LR1wwV/JapUZRXhKBeLiIauWy8WXxi"
    b"CfeKLhxb4ExTaX3VKUzb4Kmkbm7yGxqDeiXl+4LdNZ8fa2jSOpmwXXLUKzP5SOuM88ICuTYm59szeT1WiRoRTQoLSrwJPpYxxLD4"
    b"AhoNdaKKHis7hvECIWuMp0mjXeNjt0XeLTGqQnNYp/EtNPauXIVqrSKncIoicilux3wmvm1WUOmcKq1WaIyNQnlZRCJMjg26pSmr"
    b"bVntcf2a3D+updUyFc7bMVXYpYd1CYM0Z40Ekr6IohuPsdtCEG13PErYlfGIGkRQbNMFxvOBJKGxzUT1SbwQIzSu6LLd8VcMMJpd"
    b"aKQqsyyjihaysVwOWmYRo2YsKJR6yy6SDmYKEvXUjCdrgpVFKVzAZefK0F5MekxTqexUZF5EjP71dLU0i3lpha6nV03tmaJG6uXP"
    b"0JFcNY43XYlg1imw6RezdGzShHziMN6ImCPxQbIZddkWFqctJa9OE1leQKvWKhahijc7CWMyrwGX1BILpilbYSS0zJYeLy/e5M+C"
    b"o+CwxMONgRqUE+d7YXVyrjLWIiW+wOnSlt0yId53EkOJqujM1HXdPOaqBeWRusCI6bPxOjG1KAsecl82c8FcdolAQ5vHvEQa7ASK"
    b"HeOkeqDreqSoomJKJTR8o0Hdx9BYoONejflBbKBxLau4xdkI550JRKWsLnV+q7TZRERRD3+1IMwx2zBjjaYFKUvfJFZkXfoKPy0o"
    b"TurSck+UFtkh1MU0NVm6tEKR1VTLqGFhIJZcNqYyWFzQWg2ehG0Uw9K2QKa5EJjCRmcLlyZHhbWoWFe3RMPMLCmNYzY7SggrC6Wn"
    b"ncfm3bWs0xa2RV7UEdPmdPqFZOFuuP0CdlvY5ElNpKXPJfspXq7kjjjl6XbbqFd5bKmxa7Ko8fkJTRixFo0iWb3g0Bmy4ajB3yXU"
    b"UXVJ7xFFRumZ3r2YoSt9L5912z1IeqH39DME6s5mna2xzD8c8JmmsqWxRmJMr0bazNxmDbZ9vmEvLQoKnd0Rz15KtueFWkSwFKld"
    b"lUGhprG2l9GWxNIuxeStkqkk9utXnWSUh0+zgaVGWjdjbiS9lBWGBnNKikp6q15qSnjqTFNxo8FhtRmtfLtFUfZV64KZTzqzwbZp"
    b"TqmqRBGF0qbV891jiGdqyMNST5yQB+pyra608k+1cKvVcSst2lItJQgOdR2VVWMOpnpaKFRBIm6VsI36YyGbOM00Nec3DVGHIMxT"
    b"5iaYsydwV/MulR2GkLA9l0LEyTCCz3TZtak8s3uRckHSHeuFklW8plFXkGJZbsvi8aJHhVjhGD/v7qUKsGWtSuhF3SU+cyZNM6kM"
    b"STSYprpFa2falxsCLd8irDYhkaZ8IvMYkoqFZtlMtdaDXm60WndFUzQbCccXU+vENJnivmakoSpUJj2YLynOw/PAxNMZCusJ/cDi"
    b"1lVCzUBS0LYvywOpRjGzK5mmTJN8WlubaZ2Lklip55fI3sV8iLDRgTDCHHAWBzN+0SuRuSXLvEUYG+syg6Y1a6rii55JMlW551bt"
    b"JKG1ysvrtaxrTdWqaGEW7A9jjo5FHik5EbjblbGscaCP4nVlrWlzT3LGOtouiXhSgdMWdgbztZIv0Kir7XlPtOrKZRVdnm6QkNZj"
    b"2nZ0YVkEImrNmEiNlNWEViJte8qVliUokdX1ik7PhYyFaaE/pzB0rNpymWmKt9ZJrOJoxzcVNEJqqBVz8mVhfbtIpHSpXmzWN/B5"
    b"ykocVnsG+pXK7uv00+IorwePJpaA0FUQrktKtyQqy/hiqtFE1vK11B2jzhrPuTUZabaBx6alHtzaiDE+/sK10pl9/tYsJuzDahXc"
    b"deuH/CAxN6zKgkZPsyhCgqJzkkcrOqdo6u+l1DyZmFiVFQpl2BfQKrPD8WDgySqVq9laVcQG+EIU6jZcSZvUiQQsWYxljTG5vyiq"
    b"ulG/hq+tBfitoRYtoNaKwqnFIkRVmxOsJ0Q86ef3sWVB3ODPMlXlyu1L6ex6n6cwN2a16sIwIoNHA3HBkVeobJlSyl12LKKo0Arh"
    b"vrBaE+qz/Crqrfb1Tl6gPEclUUuDF3FAqj5m57Utan0mYYEG3jHuGbqnSK8ETRSmYU1nC8U0vtrAo+LpJeJRrGcWyfRyLSQRN3ni"
    b"fraJBcvRAn9lXU5UqpbavS5pO0xTgXUtWI4Lq5a5sNEWhyQhPnmopOhc5FQJ/M5cXWNzK8fOUNTlUnoM1aEsyqsPXbw+4lcrhMnm"
    b"tN5IWH321CTl8pXt9qXNr7Y0+it7EBn7pYWlu0C4dHKW4Y+CNotdD3d5Oawi1TczMbiMBKdLaVRubzoC/ijs6AScQ42HIDKEAkdb"
    b"Xo8aq02DtoCnJEHLiMsk07Twcsi+is4NcXnc1Q/Lpqu+SpgR2CVNu8W1sAntTFPKUGMeUAhH+KgzVwx7SGmhrzQD/XoOF1sVy7k4"
    b"DEVRz9iHldtd86CVsLWHBmuymVfDnbRLFp1G4gqDQe5s473ejMjl28Y2FrDHA/GhRS/IRRGDVJVcRZimhi2xcuBYiKv5WGnWkQ76"
    b"0cJyMpBHfGYU9ixtvOjSUrYrktqJozyvyRVDcdeV8gzcmSYaag+Q/GodEWa7JC0q+ZoWVbaR9zfV6kGhayqkFdKwSN0uTz3sBMp5"
    b"U8g6UkQaSo9GowvM8XlxGh8XrHFpol5yzLUeiXcwGBlHkCokCnlRZJDCdZK+KdlZ9s1ufjWfUYqsnoHGq51kCVHQNreoJy5tKTWx"
    b"J+MtNJSTTUTrKSuz56JDE9lhsU5fq/XQuLWK5O1esxQT6W2x7Fxnq5tjuTXksPEqHW/da7Q5kTGWhzTVnH/UlK4a07YXwbuNUnvu"
    b"EoyXybzSbRmuFFgAnqgM06kKK7U0LBdW1Ug9qgEJ9PW2Rt9rdvW8zGwmdmCJDlTzJfvNZtHrgMt2ybQfTqWtbmHBYPN7FqIwf9Tz"
    b"zqH+Qol6hv6FKj2UrC1duFP2aSyq4VAkajXbiYK/VdLYAiy1IIYOkZu3Qsci8cwyEdmb/F7QOB25+/l23RGt2kyW6FieGGocemup"
    b"VxBKV+ZouuQIqUWZLGazmXpCgzfhKvh0jZm3bPWW/e1ARy+2G0WD8dRXzfh5caSUYZpq2JOKKn+B8s2VuX6mJ1L6vNnt1GQaI0u1"
    b"OasK5oUgYe2sB0SRr7JJ0gJLw93uROCefDRf6yZRmSwoFfGTelkWywb8altMqBvImwFFGW5I9BlMIJNoim2mqQi/XucFhDPhqCMO"
    b"dOOdCGRS+tsVtzS7akS1nu5ibLVlpHqe1OJUiwhVdT7xW4wruWPuJrwTyFfqW2v86UorrEMJxxiLm6rCEC/eGcldsBrq6SC8uvYb"
    b"mKZKI1t6qmpMxflOUpS3a9zhIj8sS+hdOK8u9IzmsbKwjCMK20AT97aSkqXF7UxqVPLBtDytzm3LVK4snyTsHaE21rV2UdRan5vM"
    b"05TJuCjK+onaRDPCgmxToYlyaM1KfNaxpj5DIwbbfFIYd/u8Zj5oRFEHP+fBZ3Gh2+2pB6ZasyOZE+YWgqarm0w1Om2XeZxBRNN4"
    b"oYqgvvowmtAPralpSKpxipuxYawY4HfMCyzFTqAlKA4SLZVRFBClOgQvrRbz5AsRPLfyRgW5T6jEWuPQyDG2hIR4IZ5SY0F9qm1K"
    b"9kuxvjW3rLcXuDu9jtYXKt6QL7eYo+WCtbZU4VJnqxJUlUwpkUivZ2ULBdZLGVpiWBCeK+GqSprVt5zKLGKADDVTv1PCkjqeVRQb"
    b"SSp+DVa0equGjDoSVvIL1vVguMSxuKtXVcwr8lpwHORXxeLAEIHtPtXY1pWlrdN8GrbUJ0xTdrfULOGr8uOOAMvLRZKgeuqumaOw"
    b"xk1YJyKpgz8JFQi1oh33t5NmVSQVkHqXhZC4vah3BrYOX5L24RLfAoKhUng+gHndzoSvbRsQkyHZhdsz5TihNbG6sHpdcxUHekgv"
    b"Emjj3UQHSXnbqCsE1QlPHEqhUZ8yb0AnEbkltVB7m4Vwohe15APJhKI7W5PHGMYk/nHIZ5/Wmh2YF/TpPJlsAiqq156oPFkptaxx"
    b"b5uVLSxeyWwuj+NSYbzkXy68Q8IlnJLba9mSLDR4cZqvOWXq8hAdjBxIQ4H2rIpxewwXRo6ZYlVa1HoZtdJakoZGhrSlLZhFR82q"
    b"xbis1sWzbNdFOCC+wiJmZfZ5wMeDMv5FEZdJ5yWhuW71ODLIaqzXKRrLycwzNQnxMC5Qexx5DwEPZYLObBFfr9NJSLYcyqeRjtsr"
    b"6Xgk63md4A/toqgh38F7Mce6oBS2zAt51dhbqZimZtgoluK32sJ+yOq34gpCILfYfAIpUhqO4v5hWt1QTh1OJBKyKWFY0g2tXMqF"
    b"QeCvpEORZLXtGob9Y6vFJ1MGhVZl35R2pAYzIhNa1dxCDHHKUWlvCLH8SldxphOYoCnXq4qqrMjuDpbLRrTRlJl9k1p+qWu0Khp4"
    b"2MVEyqg90atB5sZE5TDNZRZpK1bmV5WwGFdoEaLVN2fU0cHKIOf5XXwrMY249Z2ZEmoYDRV2rfpJuOcRCFuwtGZyNzJIR7+qxOLZ"
    b"fFgzaacEwpRiXMkvmr4BNio0xPKQZBobdNZl9XQstUFKSWOxlERSeW+cWNaWkMcVQESS+hrKKJPDpJXokVLE2t+DWVWuKZij2lhD"
    b"Rkq8VW1NYkyOEbPaYHA3LM5ST4FVEjrYLcFs+vmwKcs4BWatXlgn7HyFu+xZFM2aIJFDLFlYb9URqml1UXYNjOG1IGcuwbmUnD+a"
    b"yiGplGmqKLT2FJl1YqTr+EaihHPW7PI8mthgqQssw2X9yu/2482YFO4VDBPpKAm3u7PAMJ8wqdB2HCo12uauO10kjHChYZCKVRI1"
    b"lHOXDaNoQ0m4xIZpa2LCxazaPcgNw+qEdV6d2bWieRHJxPIGuVDukqh1oZIVsSVd1bg1rVBJmwZNrpG2dDGvNGVU+dIJqNVejs1d"
    b"QzIFu8RNj07dKUjyQ6XXLZzlYbleqRgoNRMbjo5ZGljrtKywu+EhfO1QQOEg0jp/R20xy1ZERt1NFaf4eCVEFjGD3GNvm6VCGW9A"
    b"KqadQWQC85zF+UwVmCBwYT1wtHoFm8KhWMr8Y0lbHzL1xEM8B5uby+zKzTQl8ksyMpcgiJcCknDV6MK9EVlypTSoCASvCBqCtaOO"
    b"WJxKo0Sk8dbV8CStKohGK9TfaGWXSL2FJnQGhz2gxZLZUJtn5c1V/GxNOZXMJV03ZNeGCylTmhVj7IpVNpEpzgVDf2MwlYidncFA"
    b"nO+hsKUcwl2plbcq0HT7cmXVoLOnCI9MzzMZPRF5fFnAyqqeVC4srWaj4njt56cUs95YM2sZJ35zRCJB7esklitlQwn2XDUnPOWw"
    b"7rK6K+VwQu+NY/xVnZCYHfFMut7MSzPeINEOCYOLebCd1RkjkpSk5U1GFPJyIMYbzMXilJA3H3U7C4khpR6XaqZhCyt6coluUZyx"
    b"KWO6qCnV0jJN5RLhUGkscCyShXCc553qkZZKGanBrlioMMYGLVFoWOTVE45Jb7isGO1TbVAcjeHpeUww7EkUgli3aJhUVvX1bD6R"
    b"VUfOzKgxLhUTMYPVkIGIScjaUafZI5zR2dB5ussP6wVozps3t8wpm2tQ85jnsM+nXCgqsnBQ4VlDvkLHzIctsNAUrlam6a6T38VU"
    b"o8wIg5pTvUNtyqxbwdwygkrK6CSxDOskPNuSPxULeNJOnN0WdcSZWthEqE2U9K+zk1jJ3RaGB9Ws2pdQyEeYspSpuWLrshc1L+Wt"
    b"mX5giKGBssyc8dpLragxL5UNyrIxLJSvVR2thcBKYoEzKk7V0+FylqjYZHNtUsRui2w/t+znelINYenJhml9wJYsCYM9kcbtkY6r"
    b"ggAREfTNYru0nDe6sPV8IFVB5WFUZ5bl0+RiRYbRSH6oS857Xb0WjUknwYY+2eZB0HS+kJWVq1bLBWWZplx+j8JjtCmzzTq09qFm"
    b"lS/qjzoNPpgYWSWGsHg15+FaacNcsbUXTVclrzT23INqo1IOyEQ+oY6H2RK2td5eGjvnwbBqnClVdDqV0Z4UhAr1hErGFxUyrNYY"
    b"RKIej2fpMgxF5LGBqgarvR0U5SSqZGLtxjv4dJYTplfRlomXkJlC6cKiVFR7yyFZQ5/r6ZIOSV6xkizaRl4KiuaC1mbFapJh8kUs"
    b"AC96Lt1MZXPwy6zpsa2fVSeK8rSASKxWfOFaLNr4PDbtSOZlZdEg0g/FWkvWVxn0sgJxcT4dV8Yel0UpVvdCHr6smBdCI21InOWb"
    b"hpZ035nqdKeCfis61fTUKhEaWHqsqMElYZoqN2PBAC8lFMJJfMR35JuT7jIjSy6jyZVNF3REEXHQqu0KFR1zu+bwq8KoPBxw2j11"
    b"bLgK5vBIokO0FWhNHnW1252mxOon+AN4IteRSyYtJ1C8IyhKWDFGsxzAObVzuvJHkZ6jGLct0rbkUprvBVwu3GZVQyV1Au51HAFP"
    b"Ip9MDuLhuN2a1spGFWfZo+6GCri/bYMaei1RapjXFRHmWCixOq+q4IeIpdLV86mNPdZyplm0pCOklypnRfKlQA/j0mBKnPZJ07mm"
    b"Z5ju+9KCVENV0voxm6WbS9qwkjmdkJadUk9CXBhW2xrpNAB3/WJRWTNNrfEJppxMh/7JKFbLh/ShyGQqT4hyrNYYWg7tYUVUWkzk"
    b"+PaEwzGJ9lPqVkabEusqcreIpO9uxbRi0ytqkJ0/ny/qQZWEP9Fi80a3b5bgsnFl0QnaNLFkIef2SQaYQmmTevCkWKImnEuDE1Nt"
    b"ZPZqdWzreGRtWdaQt6VxzbRWDyk7/CDWUyZrGWHLb6lKhja/c4Qb7HJXJbPqDARV6boW8xkXPMwTQ+XLKTJ0rdCUemIixvaeN26s"
    b"RcVwBnfPRO6kLuxJ61gzsSgm1eYMwk554szObMNQc8EvxONdy9Sgq8QnqmIiEEk1YjmEJ+0rIpm+r92E/PlBJFlQjAT2kUGQW6i6"
    b"rllFyxfrI2h7MOpB6tkUnqxWyq4/7lRHlhDB2m4H9kVR2q1VAxqUpG72TCmvt/vwqtQXmhCVdmraFfPKPWVU7tAmnLqiy6boS312"
    b"rDUbJb2u2YSnmo58fiQ5rpV1Fa0rWqkXFTGeY+2TJkclQTVWWAyd7KjqqXjBbTUse2mf2KzvpvVBdWWokbk8kphyHGlol7Fxzloj"
    b"RrLOVG2ClIKMyCu0jyVwtNXHeVmI8KSaecmEFGEr7ZHCHiC5Q2XcEbWLNjUvhoSaXiO0ZJvqrmFlQKYXa7spz3iUhQzymHtcI5rF"
    b"4qjh00UMrWrNGFSlJb5ofD53emvL9kwTl+YEC54r5rFEe51gJ1+ZabuLkUaQQuSxkU+snOWJvqEfTVcdqx7aL8hZQdpo7TXnRGlB"
    b"2PomF+YZ6fMj6USQ98gJQmzQKGq68gSqYjptvqwZS8N1WOusIQmvyRchdf0cBg9bw0I/5Y0btHVxy5JGa6NSYYrHwmp+ChLK/HaD"
    b"zhVixZhYsoR4RN5S0I3Hdf3ISllGC3Cp3gkZuhZvMZnSR9QhyO6CxfPweDoTDZ2xQGAVt3pmFkQ3GKe040ZeAElRjM+LxfxST3MW"
    b"ViyTJiggE7o93phtFRKzcuDCEZBOh+q4IJer56KtvFTsz2ARtW+SHHX6TunYWrOYoEnRMa4NYyHEnHS36hEvau1Huu54wuUfZlP+"
    b"3kgazHbjkjDJ8WM6VVu56CiMPG1lrJaigXm8xxq/lWLBxBjzyzSRKBqDE2VCVcJTRB2XJXz4qoSEfJq4Vq53DZeqVnkywxuBYb/V"
    b"mulkCSycktVFxmwf00xFPJm3EcHDE127pqrHV966zzFNj7Eiv5Vw6CFWkLbzbDNp2oLbtVrPQNV3xKKunrtELExS4WKtJcl2bC7s"
    b"JCx+waCpi/v8jb6ktVYHiO7Y7s5jkFtpMjb15bEhXKoEtIopUSXFMaiEdWoRzzjig2eOoH7I2gNFJTSLKPgJc29M9FISUYrUbpG6"
    b"Y1wXtwOtjrTZDmDdVc+dnlWyLjgonIjHXpFiVUZ8+oZ90ptjZp+xohqbI2oYNlp80XI+ZhL44+uJdtqTtCRpN1Kpslx4LLBbndLY"
    b"rEWktCbYrCUVJeGiqJEnmnqhNTtHbbZIH+uZ+LW+ZdbqqvuQUrx0Ly3ebiqtMXiE5rZH0lnZRoZp1B1Ti0l5G5IpEs6C3j50N12F"
    b"iGW+YtXuUWrJ68DeGX+uDJlT5XY9GUQRt7CkqyngSStpNqYwaTLRW6FaeU7Vhq352aQpd45No1hVEtBbAnGkLpsFvU1Mzo/ySr2V"
    b"udYNlF1lC2pFO2vCnB0OZwGmKShZQQPemGyd7M5JflIf9DDZVJk0BEyzULEgTJQwpwvlKRbtprDO86yH1aivsnIr0tqubqULtyTr"
    b"iVKbIHdOPCDm83n2fMHqgWXZmKtszDYdnZkfzSzZi4psVm7Wk/tLPLJ7tGrEIdLUQw3jalkM6qzxQWQ8VPS7hcAsoLFKUFJAdIZC"
    b"yNKr7rR7aHZtiFpdvkmBL9QJ3IQqI9HMAryIpDHvV8qygrXn7UzLuYgFY6VbkVA95VXMaHElcxu7mXjDHheqTEpSuHJ4icLCGNBO"
    b"JZ2lUaWE+RM9b16aoYOMYjVFNansCLPYlGhTn/PgWWE9WQ7KVdUkT+wSEzWz0ONJwHnVWFju21hrjFpUdcBirWcUsyER7cJkHgjl"
    b"3aw1JhlWhLFCOeTSTHkF3KRHlc6spxOvpi3DgCSPllKScbXgqEAY7DEJle0RnLCplPqmmpRvVEqVObZCMnBklfSFV1E/y69yBVeg"
    b"g9m8k+Eqj2abBrsAihoyqr6nWZPM4YA5Di8I9aiGIEKBWouKqiolstAKtaWCCWk3jeFoI29tDOaNiQHhK3RZHn+uMmTN7WrEhxe1"
    b"xZI+Gqqx1MKog9f6eEChiCidA6U1XUP7fgiruAZiPN1YNAcNidHjwv3L4XCpKQTNOJzR5sOOmq6Jy1qIRaI0jiW2wThjUeraBFQw"
    b"myv6eWauXvb8BUEF9xaLmvXKxBrpmuRBIfg9ZALrawuDpDJR+nn90SC00MYmCE/QxcMayJjjK7AMYejrUo61Ei83jIjKONQHZ666"
    b"a9o3zly1pDrUETukQZegAxMqQTqhLwdatRjkysiXVvZSqT0jeo6qp7qSrIKzBGLq4Kt2p5DSGoSNClwsS0otic0cTVZ6kAvPN6JW"
    b"KDRrjizz2aoyhqfyqtwvrVfXWpl9hhFB3zJizq6N2YKyrJWOZllLYbKMzdgb1Ape1U2HyREpE41ifLsrHQlmrYV83u+cdQpJm8hT"
    b"SEWqMntYJWq6I8J5D1H0bTF7TKAUBCY5d1Bb71YsimXYMbSnoIqmLpHOpBGL3hPtCuX26HjoyonyrEU6p5fDwfxiPHE5FRJbQNPz"
    b"pNwQypPU5O5o3Sl2VQipWx43Qv1+vAUVMpWBrVFHiig/hgTIkQ+doaY8hsmhmSPNC4hsolVaOs9N9RM+kvTikTmcIQphVkFFV9ag"
    b"ZlpoV+fWVrETC+lN1UZimnMPJAFFr+oWmYJxlTsZm5s68oHT7HUM/fGI0FTWa6OqkAnL4XG9Rq5wSWvLeaNVbdplnbZm1M4F/Z2Z"
    b"wJBdQf6UQMqas+azcNJELEX5aLkgisfxqEubmQ3nw4IGK8iwWcQdiyyUXUWoaRvAOozfzjVj4bxZbUJxPCid90Iil9rfGsNh2Bbo"
    b"O5t649xp043L5obLrfSqapCr0e+xl7U+QUmk0K+nvWVg2IgFzLrh0hmxueXuvsiW6iZDoxocK3VLaSLtEhfVwbWLV2mv3DFn3ZSR"
    b"Wr2+1qji08eUwmjOnC31IW2U166Za9GOWjTLakSIsJwPuFg3nM7KHR9MvXVeWyGY6WdGND3LZFLBbNuJO5RNvjU77WQ9EancbU4Q"
    b"glGrKVoPJ3ZDr2hp2JCyMWSxVbK6gEtpjpVW+lB9qM8pVRG3yibKFs24BzN2+QYBe1lrd2XR7lxubUyFWotUIUhAVnFRJIpI67qp"
    b"ce0ye7JJ8zCFmoM2zxquahdmpSltswiaSmLcafr0wW4F8aSz0VozsPDra86Af6Ul5ROtMDEzGPNBc95SN7BMRDvI9ZeViDmEFGxi"
    b"Xo0I9iqlyFgs0GnEpiLiT1a8c/O4Nm5CuqCvXBy30L69WcWqVSTWFjjqhNUwtbWsMmGvmdca0l2fG3dqJ2ilotZGm8Z4FG+5UiaW"
    b"NbYWDaFP6jEn1HOjLbI0NIQtXckfbBjNOoUrSOjW/JGiNdLNrGqLwjWPr9bOgiJbkRXyykXJ1Ai1beHynFjgMN+aUCZ5RVm5sE6X"
    b"5tOYuhWwFzpet8QwYLVGOGf1Go0Owo/wI329ISdJwrBMKo5k7JGyZC2QNTw5cUDLr1saomAqmlw0Uqp0EpYoMblYOsLipHQlWgwy"
    b"Za1lpqtIEFxr1PW7baHbylPNGwuduyTw1FljQhmWQC1NEzZXRTNxpibOifq6+WwWsLfHs1UxJ/IthLwaX+CsD4iV2xzzNCSNrnLF"
    b"z4SJIcyLWSZzYU+egbvNOElp5zAiDeNG+TjB85jCPHWugEv7MglrpJs5BdYeD1sKfNbSImsYK2rZZUszl/gXSSSoiwfKUJI37mHF"
    b"elVg6UQSVQ8kVPUramyqhhO1qAHNh/g+TCw2STMoT0gE+qqUI9txubDSAs0ZxKVBp9pnmYjeIJ4pFnAX62eaAuk8itbVllCuWHTF"
    b"0cgy4GkqVz5hOFK2dzBXYLpw2Hm4KeEbq/MpZcAfCTWIQj7WLxNavNzWF5Y6aJHtI+GeVCxX6UUFuVyeQAoNdgKVauFIkfBUyREV"
    b"Rc3GUlFYzlVDYVBmmkYlad5IOCmWBD60npqOzSq9tTWSIn7M0Vc4ZxkYmbUXiWAqHVfCukUlrxXgDXGuse6RJ86hd6hKZntBh6ma"
    b"7A6s1GdIUiGpCg1p0VRpiXnyiZ5/FpZatRFLpgjNM9mwSu3C0bmwYlwW1J2RsRiI4o74uIm3OrAe86ttDn+ppPNDkwC8WOqrQZNy"
    b"4YDXolrCW+Gt1VNRx8uaiTsFrIM4l665u4JPeOnCbOnwrZPwSlEiHN5Fvh8sBT3LwbitTaHBYSSSs2JVa7kiWMirXbfD7pmIV6ue"
    b"pmWT9O0SS71gG2s0qkQYzawdkZKe3xuso+s+q6AqxXOFuS+SyrJCid+PljP8YsipNg4KUh/iMod1mXyLN4JkA2Ig1niVfEhhNmAO"
    b"g1Wi8xXsRklx2TcllcPIsNeRBkxuVCWMKkuzDjE3eOIavacsMhMD9lqzxW9PMN5UFVOELIVY0VjxYYQ3NU/6c4Kwag7Z9GkokBCO"
    b"UjNbR1+yzEepLB7TjV11eVebGbR9lrbE5tbN52a0O4p4TVmJvrISt9FAwybrxwxqWFnk8dkjHEUtA0OoqA5PalVYVsoW3WUeHE3K"
    b"DPOhTBoxFfzzkswfV6StdrXPjMalDVwuJ2DUadC764lg36uYpIVWd0FQJ8zl4nxaG4/a46Vh7pugeU26XK4gAjt7e0BY+XbY74rP"
    b"Y2MiFdO4I4MsbE4i/Hg6We5YWx25eDT0iAKookGqZkbH2LvoeGYiX7BmT9rkuC6fV8xCi6nQW4gMNM0a7LeYgjJdtZRDlB2TeJT0"
    b"RMROhHVYiYSgcnyesU7tVbFq2srMQtpESyMyi+bVgc6ktWWljrKOh6XGJYvA0ZesnMnItGye5UpjraOqKLTtboknlvRWjO1Sx6yr"
    b"jLKSwrLaKfcGfO1wCPsFwxIrszegimguV9WJlRnN9HH92k4457mJLp2HhyK9cVCslIvRoBEbKQJrUc84VUfKqYi1C4mKvbRY7I3q"
    b"mmKeOjNZycoya1vFb85xf2Gegfy4Gg5LB0giNW+gTFO4ejJIJvJ1Q9CvaKh9iyU/JhRrZX4j7FxaBYSqJ4o4U7jRpC22hBGT3Oqw"
    b"xRMLnaFYy4ngQdRPzGJENWzSOpMjoiKZd2rJRIavl6FCVx1z6QMxW0vTYo9wlA8RwsbSXrIItSQ/btuc/y9P1758rttFr8WQoaaZ"
    b"DogplSSFUjn7owNJJxE6OF77+3lnfr434EF777XW3ms/7TZ/tOI22DKyiz33TvJi/z6XtwyvO9lBc5emduDdrle+IFPJN2P80MZ3"
    b"pQNAjhShYJFnMn2OtW22ypMKt3q0Kp2e+muoLrdCDjjjWJk1hy+DqNhubzyJJvO7mmt9uYVmlG8vCL/dEIcTd307aZEdNvVRA38D"
    b"PnI7aqUbM5zRZw4OHfL02dPS0yGyXlou4s2WYrzn162aPyI9hYjPhX0vo9WjZpHX6HPoZ6x4GXfY0+LSlY1mag+QbcPqmv2VjbHe"
    b"aPlH07muAixXUXcn+D49n77sOrh59m5rQ8tr7HobfOo+M0SIeFmpSmT6qxbw5yj1JE2dECopY9X7ZVI2xh87GQJnRRghLbRrEdm0"
    b"UcDb3m60X7/1cMC2iDop0Z/L30Od3lvoiW5al0AXy+2HBA3i030hs0f0jZ8luH0mwp+Xcy0UI3z9+h4uJNic0iQz7A8VF5dCyNvx"
    b"7z/e9KHMCUIP+2d0Pw17nN2YlCjKPY1KnMaILtxelv6SQpoO1IrweW65vb48RwZfhkn4O0gQJqIPP2jkfX37YHnHHbdNkexhOnd6"
    b"cGlzexL003vsGZ3+GuP3zL7F1b+7WuOCTNZwAbP87TD/BH/B4u6nU70TLEM43w4sZd6nImyrjVYzYp7NvCOwrYE/w8r1NSf5XQPe"
    b"1ldBbqF7YIEed0rHmPY0LYxo5ln6zsJn8cTgBoq80mvDUCm3nr357eduojgWzva5EfvwHeiEnbV8XfX6oH6WN8hRxd4RkUdM/xeB"
    b"7rqrA0mv66zXfeFOYsAW9zoUFK9qzeFqAUwh/rFoFgpvFjJUwy+N43GWrt72XUyN76MuItXBW0o3t3Xi4d4HVEk3rrZXj/PaZ5b1"
    b"yDZaz+n4FxZIpl5aon2aAE+TRon+9iY3973LSDcXLxBv6R7ioUl0xK0wLU4BWm3sTHj1FpipxsvHrzST48PeoMNtujk49bh+2PTn"
    b"JEfemax1rtL92cuRRj/PmQfdrtK+ex0vClDlqvpB41AVPHXfR3ptwO2Y3ZunhoH74kX4cjoWoAOJaMQZ1J93R9ZJmY0RnwEPt+z7"
    b"FHurMVpAW2DzbAL1qX0r7Vhyagwh9b+jZvtnpXqpGq5rFeuDfGaA4/qphSe83BVTeThmhOdpUuozAFeW31j4GlbNrF9vTLdLGWuX"
    b"c3hh64jnk+u1g6DJlUjhvBWop3WRGcNWq0PtTgvj19IPIVlk7Ac85TvvFUmdhArxoDt/9cgsesRpxuIcfG73Tit04mooDAcLKmpf"
    b"zm2upsvSuUSVhN1r4lXR1+yYQAsPdaZDhWysWCh8cefAFS/X6uK3J3KeAnd8o/hHJaLsvux0BJEonoSVm3o7c27xkZT4l62A07NQ"
    b"CZJwzuHSYIetG2zDCu/WAecgYfncK/QHiPmBFuv2BZ3MXsziu2/wl4XobZDZDxp7WLNyC6q9D5xF55LRC4g0Fd0/DOgJnSpra3tu"
    b"NCxy7oYeZ6tlYaYDffGdgM0Z0FvtkeL1fYCG2DtY92zW5l6RNymRDTOvW977T8hjfTxS4nX2S2EgqMO3PXRENkncbTCTTk1RP41B"
    b"x3aq1xytRxLQW4JQQNwG9/je6DUvCvjq10ZulSIKBf2QFYw21alG0lJUrWGYEk40izunsGlNpVqjNFrNfysp+nrrX/fL/mf0SGhM"
    b"bjy7oFAbBcz8tc1odv3ySpjdS6jgcfnDmB2275wlA1k2Wndg5XpCSO6dcnK/RVCzgS75Ce/b5PywPdamxwtfDs2WLHP9X49pOZbP"
    b"jwCGdxGn5LRkTaFn7Kdb6fCC7ZNi5951eovC5i6az6X143CsQ/T13WW0KwXfSwNxJieRN5IagPIXtN7W3MDUm5ROJkbRGrN38b80"
    b"u3x+pj2+sxBUvTXUQbW19Z4zrMn7aqM6n/HUWbvMS63hjSb6hwoMt5Ld0owZXWAgutKWsKIJfVaPEsvjwJNdA6NSKZ7ByelWSeqb"
    b"6TWwlSGLC9joIP0brKPDdmdfLmm6M/AjfDb7q65xgfq8UjQuuU4UjlpRxnViVxLU835DmyGbvFO7rZOt+gjXQsSDNhPT1weKaJYm"
    b"aUdXcQ83w1thTFTltI42pZ8JgnhY8C286ocuYsTJYiAD2/HpNYc2whF62SfbEisLd5q+V+fP6/v3wGe91o6zqgW+s0ezzD/5f0SL"
    b"a271PhPfJZcUeN/4voXZN1PIHfGZ9YKB9qvsyjxJcaR4oOzqDLSv70Z23L02VwchfaU5aAWS19STrLEyvPJxDhOsPBa2HTyzTLz3"
    b"Rye6aX+ztTcVeSd+u5g2W42ndm0Ftw9RQ78m1/yDLJLsR6TV15FiuHsNHLNiHVfz422ECT0HyD35j7uU+RdyKy5FaUMjB6jffEO8"
    b"MhYWo719G4+DTe9yHwJEqs9nOtWgI1FbjXrePIuAk+52Rm8BC3rosj//DZWUF77vMXqHUJNTeYUXO2lwNLG4T2IFOu8u40vzPs/V"
    b"1yjtKB0udfux611XkyLeLW1a2R07r7Qxl9chCVHr6Z92mPHXIFaMpyMRY7Y8qQ1Xn+t/R6GVbtSNfTp42FfltKfa2B9lqa/xxwPI"
    b"jaaPbMCRaz+KkanZMNJgMq8lhO1b1YIOQbM1DlfdRoftGqyAEP3bQs4JMPCOGdCA1O8uAvuz56u0oH94dc+ocGZs6tkl2CKtBXiY"
    b"q0qbjKReQ1HODO/0tb+awzRzHGbJLjTIgElEDIJSUZlMK7cnE7NS41t5I9bEmmkmGW6b/dmGGhc2Yvid9H17f5Uf5US/TXF3SR1H"
    b"MyY3GpGxkscHey7ULbEfn95yw9w6eNMp4aPo4z8+e/Y9Xq106drtPQy/lXzKKfe+WUOo9eKJEjmc0mqsS/tTu49R0eaZzeloBPye"
    b"FawVhdU1KO5lNAl8kOyj8mV1n9cuh8q0KWsRV4Sj4f3xl3Sa0nyszw/p2yinobg99luml9jndHDwB/zSmC0/1aNjvsdHzOf0zzVZ"
    b"2pcTUGThb6wJmQ7T0sn2Szkw0Z8gqLa99+5wMYH8Fto3eIbgMMU7ZWav9/brrqv5dfgLVDPHN/Nnuu/uELgfo021X/B3q+O/Q/2j"
    b"1qSiu39aK/ji9RURfPf/O6ryJZlcnq99dHUF/OnwVK1a92CJIy7cefolRj9WSr0mnbfFBfCIT3ADjze+7x3UTdwRp4Whk01RvV5U"
    b"526Qd9DvI1OXOI4/fS9C/6rLYNqzTOPXpEOJPR2SGE7F+rJcH1OHznPbhcoYAjjvUG2FDDw7Hah6nzRvzUZr8Nykf2ndbvOmvMwX"
    b"z5bI0AtpL4p/hA4WwRq4b5oU2Xh15uWsVVs9Bbxy/027B5ugA+PD+WHEDbe+oIzdbTMCqzJ9OyHUyh1e8klJ+2N0larb9SiqPp90"
    b"9rruAbVrmbLAfk/d9Lzx0ORTfN5ZIdqmpBf6LWBn0HDUNW99eulclJ88GJTefywI8Qm+X/oEJaE7RV7X8vtAzk9Kp+iUl1CF4Rm2"
    b"HXLXPgH9wdraaF4rUa0lmOcogVztxs8s+Om7ZsO5426d2h1Sb3iYqO72XB1Peqr8C3a5WzuSRIcbebKWF+UmONLnxqytaRl0qQ+f"
    b"k6r2rdD9psQ7dbsTTd+15dAuzzS+lbocffVIbb0My3Wxz9PcrTsud84Ta147O5vbjfbSgBg39ugPRB7g7Mumpar1XOtw7axBKfF4"
    b"SRzENAkpWoqGdgnBiChQBgzyBGN7r/r8e5jcvN37Oe8VtPWqA5j3zfZyL6hCan9y/5Yaz4RY8PIU3+aF5w653/QgXW1u/oSYtB/p"
    b"czDdrLU7I/Wv/rt0j3y5J0Nlj63se1rZPftaHG6YA7xf3tyKPaKbr2tDr3VgITwzo3E1aR290avpQnINo7IwQfxJ7dCujLf5b08E"
    b"cgCkhRQIQLvUxR/2J2PjykwUQXgsXmEVCYmPfhQLY9EAa44RrmIenO0esw1S85/FPes08/2o7l/Gi4Cq4JV4nuXAg+h6S2ABVmjt"
    b"4G4mQ/kX7PPv4uQ18UnYJpBRowV+p0VprMbFxfL58gzHGWjsvF2Hn7WdPxbAN46HS5zR31rKLiY0edgOS768tBcJ92A3whXilCkl"
    b"EdvTOVxn2SFvWJ7YHP6c3+ft87LQZ9PLPDOl/g3t7Y4Da+Wi/JRNGA8K4eOjmcFTk1OBi9bfGcnOqJg7yHYnfu8B3J+s32FX1dLX"
    b"K2rwbCYALOi8h9lx/33QNi56clL/oTCMtqt/0ZJeLvpuKDxVg1q9qrk0NjHwT1JIDH4mzk72HSxUs3w4vsZ7Wr74abcBGQxLnqDx"
    b"JuB14fx62h8jfNnUouOG9gmPtmcAzWpQLTeV9c/HxLxqNzFVt6Lp6bcMchVhAgqrzlfqfCr3dL9U5n9f0T5Fe0wn3pvXOWpipjIu"
    b"MCADhaUsks3pxusxLXC38IIvCB/DodGAe+zuO27bgY0G1evR+hWmMoTkfd8dv+2b+VkF7ITW6M1jqPbGHbmBC3ytFqe3FSLNQSh6"
    b"fNAK275I0B5odGx7b+wgVXwgmdu4kX8V6+pbdUicEt1prTITj8Mx7uizkv5rJgD3ZTSJFwn1Zbo170lqCw5NN09YnRTj1RGTiV0N"
    b"8JYjoqIs22Ovn+zJsZAOnP12L84MoJm15sKXkdOWJHvi0enUxsE67CqH/arLT30Zp+5a87eSkrMcVbN0/rTXat/JvnrPZ8DqGXsx"
    b"u56XoYJ7M+vXflYg2jCgJ+uWUQaKWZ85j2TSyuHoBLd5ZVPHAgfUphlp9vFzEWBLbVNUGmlHfPTlO4j82ln0fLfMjfGchu6FPFsx"
    b"xwHeJi+H9EXYI7OsAZtL5RofDwc0KI+10/tyLk/56XNJWGI+L2hlRD6b3tF8zjLnkC0eAwyJL2o056ps1QuNlZKT2qH5a34z1yib"
    b"ALTeXRzsVJ2YMnYt4VdLaL3ZZrU7TOm7Oqio6mHUhfuRdmplm/mBKiGHwoanKbCOmUNf7HYNfjctEf1HSfUQ1/A1obrfOEG75A3U"
    b"ww9Eog2IPkva/Dbx+2ljyw6HE8jqOrR+0U91e22NJkdILH8c1uKT2uI9gt1zc3I6VA3rVr932aV1Nk/2sLpN3r3Rip2T3lenwctA"
    b"G1VLrzIu6s9z+aevtHZz967eM1IPrFF5PVmHd17KU0vI0ho92TzfhxlfA6+dNZ28EO0UPyirAnPVcemcX/ensGqpFj93anUvJztj"
    b"NVzP4k+0YCEC+4vYfWddupT431y4MganammefG6DdZWuk+xqtMLTyfIRG0GADBdJLaEhKJcTIh+e/6TjvqmErfllOaQ6dUPcj0ds"
    b"UE8srl/g60QQxL/gmc+9cOsgYGmw8VWJGUPxf0cZ1wE5EG8ftpztL4Qxm2bH2obv4HI+7ePBjCNrBajoUfbytq9m1dzdfO6ohMK4"
    b"7XcH8NGFtrVxRf3T2tRBPIrdykMIR++nrTRDU9bvQKN1nDZmv8G6QCllg9zPv9LYcdnnXhiTw6/9xZppOVq3Uf+IpgXdXM9IAKi6"
    b"vW2vMfpcW7vhYNcaCe0pN6FQlO8mEQzukck8D8XadmIvAGgc3j2xVJpcrM5Pdpf9uIwcyY7PAOT83tM75SsivdrXoF5rDmT/uRsp"
    b"deKbflN5a8ATzGekJYcP3sEFFci6PSvH2bB/fVCZi+t7z0Lqrj07QtHFqNwaJ77U7Nwo5DftZt+HevmxmvWGZW90IgfrRgraKn3L"
    b"otyxnU61nG/P6orsdPbBzD+8ZmluT0fm+rjNrdbzYOS8WHsYHf8+qvfv16kUrDuT10PBRCxcAv7FSB8e9kvhLCW5XHQq0ha+coXx"
    b"CLr3FxOs+/kBZphgknNHDtwBzq6zYT/gjAuIQahr/ERnS+UTD7duG5Yw/KW0IlknajPZDBdkFpgyTOuFETJwYtnJ6zcT2Y3e8ONR"
    b"FJsm/XgN5ovzWBrijc1wbebEZ9C998LqWqL+qAk/6maDdXu2W7NXqpU0ID6HALGedXIoCuCX/HyOtw03fY8A2sjPJM6Ox1x02ijd"
    b"0i8CdWNYwQbqn/LA8khblJp1ZXOpeicSvsif5ahyCYz4eWy6m3hVzAoeBJ7H7dcX3TX4+sDEonputA4n7swHlR0LElbidxJgtcRB"
    b"qJXY0Tl0+0vn5yYuQ2S3e17dWsahrmSYfdfSuV9maQW4TIDhaEKp90lRaZrZGiLXZag5fpJOfymuG10SJNDQOE3W2xYrp+K3V5yx"
    b"MZtCnfbrwHqfvKX20O2rR2v7H+CPDtkMsYvSBVU7ry/39pj9ZGJ1h1u2Pl3YE6q2NN5rNy5MOl1kFCAg5SvXX1od/IVd4XPVo3G/"
    b"PVwEiUhKEF2DFrjZ1F/GB2ohig2urfLU/bWJGSqihN4WSWedtTq409139a19vnIh4U92g2Ft83OY7fq09HLjm/u0x2xC3cLPYAqU"
    b"iaQeVaEpZF6HyF5IFPBwPcsNnokWtUMnGO2rc8NGp6vH/J8Sye7Gi4VHpQN+pNwaXt7q3hR/BABIx1uRs9/UsAIfwGbvLmlWGSrn"
    b"lVMRdVoDCr+wrwP1R7d36C03xe0h7p1FYI689PtURu50wcO4fMNayW/NoZ7w3e8Zu25WhAEIuVjr5dZQXgiJ3JM0ok03pHlw6RoJ"
    b"syFgflvKHCoS7yhMfGbEY4AP4nlNiVZHhKS0vH613odAfe2Ey8SCjhFDvizNovyflCPwOtX08w3XRlo0thAPq8Y9l1WsVBAD9WX5"
    b"4HDXXd6deC9uvEVtBhSNrFc/rqad/Yg+ZCabGLcKK6aHaJo8CwPAzvs3Rbj3nV8tM1F5Yok4iP76gafZEq+dM3YP7YbsfNAeVY7j"
    b"+cIZy9JjQvRK2z+qRhacLnY2t55zIqjX04Th4ZKHRI+AhtkiKC2o8TLxvIF0msvjdVto85ecp0DYpDd4r0QBv92Dy4rBF8taq1Ea"
    b"qMAmuqFCkKWOJOy99nq5PU7uVwRIvtd5pjZCNau7Tu9ZcxJ8Kk7SjXryL7XXogLzjce75rwWu/Fzt68FcwjTqsEUwGufyErf7q/P"
    b"bsJ72NpVhTjOi/PXCuaHeybVb61pnL53hXRhFPr8nRlNy57ggOxaG+pq6Fu0WeSpHmJBVeDDO3RbEJupJXY655ZIDIo97H7g+ga2"
    b"D+7l+v61s9pHDBtAt2nMc0UtmxhFa5DMkCh22LMwWMDgrCVmE/T7sPW/o8wlI3vt0eaQIfsHHsAtG7vqHCdMBr120Hvy+XXDP0tF"
    b"5yiycdG0uc6ZrfOf278up1E6Z1/D2Pl1l8FQymvwYX736p1ptrx1A7G6SC/5qNmZVJebQKZarXqpRPdcYDznO+QSfQ2mSL0okTys"
    b"oeGcLt3QVV3txqzyZCx/wV425+fPXLS8KObu2hmblZJ6YSqdqglFJkfG7HVUm8EAfN5dZ/kLFfKnWUqD/FRr6Be/c+XzRfR8ffcP"
    b"BM4sc434EXKVTnF65gIk6iuHubC+AzejWvbf4m+3u8S2MkKBhu9vGb362hVJqR3WrrgCD00ywAkPFKNXJejg3CycEukSa66Ask+M"
    b"UCkI9R2Cu80cmIKlIYA8+E6kV+gNRJAbYnH7UsqEnW87JOf8c2eBaKtgykZ3cmUXvSnuDMhX7TIaQ705NdptD11t6Z8ZtJ7OWhsz"
    b"A4Qxz0YJUo78EPW45TUMruVl+CYAh22f8Mdhg3zl1jV4/xUSXt2UwuXI+oke6bFX8cHdKXYnKIUZF6s9pgIL0+0L6Zfp7lWT5R35"
    b"NCFQnrfFxWtp9uqa/0Xbmz4K0Z/pqrXHC4huQYS5udjPLTyuKMVtFBSHyfZrVSvPYvAq/bvMRTp0m9+KfqduxH1ZG5XUIPXaY3ra"
    b"GpJqK2pu9lSMi3Ff2p4P8zk737vLZc1f+cj0NndkdfsIP5yqf/n7IKqeJqZ+7HamvgCijX0TKrZpZsXwz2/h5EdhsFHXlUJmDtZj"
    b"ZA8ubnR9yGZVx9vS6XD5EtG9w5pzpLxIDw3sAGrr3phlh5syUzu/LgOerQ2rORWtz/GIIQqdrHdRx9zb9+RgmOiSSH+20fOu/XxG"
    b"f59jsELk8WK/6qTtRlcYXDqrqQSZdXBG48AidokvDiDAY0G5XNBRt6fPlAWoA12MsGIwMY3RH5FV3hTy7peO3kuU/aB/7l/hyooN"
    b"f9DIQfM7tV4b2Untx+Nyr8OVS/I0K/W5ifdJu6gisySYn+bi3wnH6uXB2tfxaenAwbiQWvVjSMbErtFI8nyYy1x7G+a2GMUavVs2"
    b"1dkcUU7ORPpRTmx0WgwYZPmK0PAFgrA/GmLHW/A9stADgxA1m1w2vUjk66TaaRxnfLqsedKm35YKbyjVAVQ7vE6BWm+cxGGfWNSF"
    b"Slw86DreudvF8cxX+fWz8mNM6o4kWgAGp27s95rjzXb9V2uqi/fatPV+daaXXQGGws++dhWRA9lcIZ+9Kl0PLvjYfSqdh9pGzUBc"
    b"JY0eUb1Pj2yv8Wm1zjTGMdz+wTcao6OmbP5daEWxutC9iXfuVKpW2w9k99GCxkTZMCFowYx6qbSPeOc1q8Av/3W6fL1WD4n0TYKK"
    b"YbaFjzbfI2VjuEzFYZpStcoerH4k3DuHVQQFCfKetE4/hT+YLjnK7VO1UAlgzAe1e3wZqY+yc5/1sZfdmSdzJfxM/oqDg0ilxw1v"
    b"oPU5dSD7Re27nnaeZRda7jaTblNW+qe7OOy6R7nNXBavjXvjenukoQk/aLzYmjLKehSKKaAfxqdebzm9OsTbv+nsxcqy+r4yvCYE"
    b"wHCTUFRltkhg6ft0GlsxeCCmw1USky73ry7IjQ1eC4zekthpojjZKAqU7U23npd+hanvnyfgavA9LKAmQEx6ImJjJHh7vjcof/OE"
    b"1y3h40NvK3X6a6YbD/K1dqAfIsdj2gUZejuQckR1LUDd9lyT12NwKY9kQgE+jeA53Ajwg/2+Vj9y9nznA+042E6u5NGa21bdIxfD"
    b"auck2dYVzKUKvGxUn0nTmm8vy2b0R4p6clwbyXP/MW1VXhZwxqPDQ1ieLik66I2cSuM+rNnUVKNZhClzCFC99381cDG4hhg8ur/B"
    b"ivsJ2xG8qoV84/DQ4uUbRm61M3/inthC+hNFy1YvretTt8QIDTUlmFbiPvjsFi0Tn18In5pGp29y2/JaL+JATSQ7mlEiWgTibyUl"
    b"qlPArGj3ASqc7tHVqJrIw/uj1Z61piU6mHvlCryeHD/NkiT5vErXWxe+5V5TTV09GB2joyweU3iJdOpn88mQVg93Dm78lxOMNi8Z"
    b"g2MZP4PMb9oNEjsOKwnruHwwmqhRPN3+9TPYHaUzCCVzq9xbDU4nyjMd1HciJKbRZabVjPaLSR4Teztp4oc6nEdm2R32kUOXnuD2"
    b"+d6IVCJl+/SW2urG5cctBLi0mXWgyUqTsnt3jA+2/iRuCgayXl0mbrMhI1fVcBZkmY/zrW3LRAY9Tdm8ue3yA0W0zvh5KL0fZyUD"
    b"FWW5uvuwcZie/gjgu3tF4+5KiFTlN2vck9fcN/TZJSwgszT1HJICN15qwmp5t1wQhAdRwWG1EBoxaU0kvLqJZumdoTXMUedlbtfl"
    b"wBL4wjp+CTS9U7fm0wtpsqnjp9qmG4NR3oYno9+ojB2o7VAbx4rMrc/WdBTaMb3qPedMqLmfK6a0RKBf+HmvGXp+ZVa/1hYJcWLL"
    b"q/tg43YMRwiIdgnuxnkrzUubqIV2yj22ry525QRBnBoohN76RzkV3OllXuZFLcDQHOFAy+D+4pteZ3SluaFU1atIS30w4mJ3YteN"
    b"2kzUlVbvXlqP2RMChWabrC18N6+k2/cgB0LTt0ztixBnnIf6jaz7mtdXtV/zG54LMwiKB+Go5DyvEmBSjzhBtZIRT51Rutx9W8qp"
    b"mf5hUv04EZ376f0e2EN3tAvVE3hnwWjYsGzgqkC6+ggb50OHao7DB/YJ7e+ALI2LPl0Z/7oxQanRPi76LapZbil9oXGULZzcRuUa"
    b"l07qzmLXerGz+LIeJJt1PpKQ5GZGe7WCdQHPjWJAbcwW3fgMaPOLbA38TBgeRX/T4xkCKWblWgKMMqD0y6tieSQBYno3d0lTbUh8"
    b"AqN/MvOaRJX5iNi8gv09bkJKxaBYILsZpWvc+cPhk/dXiThvLTHW5mRHSig5VZfaPKyuo3KL1du+DUDu2ZyI1k3Bw99GxX5NDJpM"
    b"UVFcsUjdWU6Hu4qRfaR2TsdUbQOty6HnVpyCsnio1n0cesf36GgOpqHbiNdp/1XGX5C93DRO5cUGuYqgvQ4Hda64nJngD9b97oXF"
    b"fym86W7RIzD0mmVhIh8st2ODO6vjDKuYPHdbUe6sZzW1YaG3OTR0jQwL/4qcMMGE/JaSkEK5Pb0bpkiTzh/f7Tc93u+GRnHPjlSX"
    b"J8OotEv1UfLzs5PCsdxxGpXGcZxRbS4vl0RyBifWKJkvP3RbzOoNI55dJjaC2cn4VBCC5llSFEaYrXU0/vv/i/m04YTgGnpfrhN1"
    b"oZ/7KSzUvvgqbNJjJisz/g/wvSFuNdWE7kRPWCvplTe26MHt6e3KPmoGcowccDe00b/qUx7Op91b3xSKzeq6K/WvznFe9FzJwVtM"
    b"JQ8TDoyVvjfSpb1ZUdtg6eBMckbhyqdfR1qaBp1sv9drcNIoRzx7FLwVqJiHRiOYoE+6saA/ZRM5XNLufffHCksXmkIA8bXCn14X"
    b"N0dTWNlM7vJ7fDS8CRRum73atNQpVfH67fX8nFb9AMl/ttE12BqMOLRcHps4t60lI3kJ3k3GP9yYZG8vtb7SOF5PfxlyURH5+e2M"
    b"7K4ei/nq0sYjwKjSh8tQ0ZfjqDoYelpzDpCrTtlj5w4rXU9Fo9gcG//utzjjVL131JZLWDlcLzIqzf0GF+5VFP8U11M9E4X1yfVK"
    b"JQRM7merfBaJ8HQNpFqj/ZodVh222lEWGxe66u6LbUNcNs6C9SaqE6fO4IMmT4PnrN9cmKrYeWwY8C5TikroH3jcC9BdRRgtYm8x"
    b"RvxJ+JEQZo4JsifwXDO+ifix02a015/I1fMuKkbH5Gm5LeotHqm+HXSXofTe73dp3FMD7Rk0bt9fXs3HpuBWuJu/4OkzW26PFzkN"
    b"7UeZubnJ5P2Jxqq0rVvyxxK69SHkgxei3JxUETk+VP4+a92pYCVn7ozkfqEQe4Y19AeJq1nn+u0dUfC4bIObxm/NoSjVkpMswYr1"
    b"AFaz+rA9ZIvh5QFvSeJ1ffma5SaPz+2EPrGj/DAaATSUaEn57KN5cWE4ZV9XCCIvs08sGkOL2vRj9kCiub0kbeS+tHwHy1evH16R"
    b"8fzVNEU533Xf+E3RTHibrRAj9KxIbskZILWfp66Mn0f1GqgUCtS5z3adIh56pXA3c5vzx24YRzetsuxfT1BlHMwGL2jKyR12cAqS"
    b"q7woPvRvMRRu77vsbfsSAOQwG4mxGa1hJK/nq1iahpvNuVn7Qoyz0iprm1r3wRuzus/II9Chqs/SHntUJ37VWXbmXSFO5XIrBask"
    b"sf1exLm50Q/lYTfCudXvWWnbjdATp3w8RPepU+UGn7sftKZvh2PE4WJz+9CycECbw0Z/pgaNT8yPIwU1WgTWnSjsmSWboswceaRZ"
    b"vNcy6BJW/zmswwO6d3lX5edk24bd6FctxtYDnh8n/qUmalFGnA5c6p/seL2N9pfXGPIWt/k0GfXMnKTImT7cfsD5XMeV7nX491t0"
    b"zHBuFNRCg0VY7gHDUds5NsdLHR/RFOaiBUYDntz+/aox9qzYRtqm+GZ/2e9FfTeBQ+lwPZ5OES0hci3WFnBFfgpP+XFadffti8q9"
    b"sYHN7wZtYu3RelN/sPezna7CecexGp2wcOCTTlWP4dQY3oOPXvqxW2Ewfi/wQoiS82wQ7IfTNm2Q5CbZJle4rC7PHRA49nGb6TdR"
    b"/QTb/eWBvHn2PGtbXUAXH7cC4wCM3psfId3pQa8HNcRUkZ45pVDl+Nu98u/5b921ekHXpL8I/HLALa4Af/or6tQa+C5zflN4S/OE"
    b"q2ui2Y2jtpJugtW6qYm0QkJ4i4X4QqsSD0Pi33f1PeiPY2n3F6ZgZ2/vrcFFyy6nT54dm8z3v6OGxtTkbfZznLalJ9ZnXtoHwfp4"
    b"f7rsnaIT1No7SlvCbrkJFvvP+LXl9nV+E/X9FndiGE3NbtN5rcsu18j7iu6FD724wIfdWen9hR8CANR99cx/5GzVchYwVrPUaR29"
    b"9knkq3wDRqmKw9fqVKDJ1qzDjJ/yxGxempxKa6Q8XObwYfwa9hCgXdTGb9t5ruSVN4lW46R6Xmn5m2K8Y8+uudHeGc/phfIzQbyC"
    b"riB1vhIUEOSA49Z95TMeT2eJWFtWtsEQ3nfjxrHalDrDGf5lSrhjVhKHsijGVPLydHoctBZrsWCI4K3f4YjsP50331OhS0ohoZq5"
    b"4+iu/QP8fAxvK36vYbdbrNp8ed/Gmi0P61F375bblnk+U7Nu/x0eK+AgNeiVNaf1S59G5MrzxvPnih1MOuMlWTnUARoVkhid9PVx"
    b"ot5ntBW/brGFq96vpX/S+qdDi7m+AOozZR4AlDHC6Vjp2tq16itbzZCWxtW5vuLNoFeMuFHkVbu3h320hUSv5DeqRbmUVOuMlkIP"
    b"y6BDt6jUJuv+I1Hl7caYITNejn5/YL1wW3Gl+9hc0lvXr6+/3pd6of0mkF9eH4x5z6ZN9NuNeXhsKEFkh5fybnT1r6cnVpacHdw5"
    b"KknVWhefwKk9m0xrch3WWiBdYvnKjmdhRGBcgPo16aBvo7TNpENPBEq7F0t+6RIwngrdJ/adN169Sd3X3uwTIIfQLt12oaVthFsG"
    b"vjHftloU9qzE6Lb3crKLRB0zJfBdgCSrjcDSonl2HNPYvL34rfzLRRwVRa1wzucXFAov2Z9Fnejee4+mI1OBz/sdE90kWE7lCgtl"
    b"QwUOVATtb5iSs7DnkzaHIAQ83G2y3ZDN2kxOHNDNLOKb/CIvL6Gjubm/mz99VfPmj0l9VnnXFWP16l5SMFpK3cr0qAk35D0YrpKL"
    b"LarViecc5TIaVzQz0+uNoXo+Ik1O8hijH3XEvZb+aYi1MRhmDvJezMbaMD1e7BXhsld88esxMRWg1io6Q6gtgO1Ke9DMbB2l6LKL"
    b"D434jayY2E2og42u351aNovM/DYTOFc7mPX9snkZDc3akiT0xYwZJHtsUu4Itl3aRdclUdPMz0cb4Hvlh1dHR8zfWF3n6EUx7twS"
    b"4PlFdkMaHIyagcKVHs+PucfNastuCfyLb6i1PdlE7OOCvM+JmfXsGGe5LlxuNRw+T8jWKW0z4Tx8aGKJbL+3Q8b5oP3fCiVYNa+B"
    b"I2qtqi1gWXdGtdjZtg2R8ij59umeyKNx/Xw5SQ/dQhpICSodDXFZkLfqcFmbtlvlgWSk1WY3IJwtDWH2YM4OShnv9zNyspbrg3Sc"
    b"YL+xphS5Flr6+8ZAuskqmj6ob6uyxYzbZiPrHyZYpf3lB8dTuzQMoy/ssNw6ppD90dqAo7w0qELy0UA13J0vlCXZwL8384054OPV"
    b"4Uqv27gi7Yl7+8cDB9fBeL8avgBXOJ1EsjUdRcWhbSw9Ob+/w5zH62J9Cg8tdSJ1dw3Xv+Yg+3YfGFu0SbRX5ZyiY9vt/vsrzOBb"
    b"XRqeU7CA/Oefhpvo2/ymt2T0J+UMPVGaUPB5z1u9+FFC1Bf9jeaCL9au6KbTk6l+DazxmLpWv7X0poNdA0pk8AOKQJI22sJWQWeH"
    b"q1+Ll3y/vZVy0a2km9McHKvAaisoNWx25n/WeZK0rAjZ9TB4sDHCp0OEOmU0HvdvtajDj06tur3icDZYQR8P2De3m+OIGtzAg25S"
    b"MbHSfLgzn9RqQTQtSi3lzi21cmgKre2WRF26Z49saXCWfy4S7vpixHu1fcL5YpCH5h0bJ2SP18l7lgzi9gu0h1ZyKud/dararbzP"
    b"wIFRZ5Haph/P7wgbnhc0nC56f+J4MQ6Bp+QeRUE3Rp0/AWMP9NblvKSCX/O7jR7FLrV3lvrTZOMyJTTTwe0WK0v22WTbTYW9Mr11"
    b"qzE6p/nqc8lu7wYAXi7nlAHD13TVcXrnjwzsa9d30jk01oM75bTZVpcZxEuozgA99b0l/m1URPS0s54Fp9EeF0Nsu12IlXoaHM7s"
    b"9DtpjnvQO8poQjrb1kB8rgaa82HUkLvskxH5wfzQywreFZ8zOp0brYVQpKo9ELx6Jg+9yOxXJ/FRPf/yalYdfbEDJZ7Ei10PnAtn"
    b"T8sHt3ADotKeVps2OdBEdCHqx3SLnV89saygksfZA7dqHAmFHAh3r3b8KgPg8SH55jpe12FJIAXrnrdi8K6Y1Srzs87PpsJttvRf"
    b"tDCv0MGnBx+bx/LzfRoxt6z2NGvjtSzSndmaeW80WQl6QxtniBu1X6NrHiidKISrx/rpT7xXBfK2tWFzY8/mgifLd9AHsrL8Nnu/"
    b"rbJexkL9VTHvtb3XAoZsduOqZ9SbQtZsZsly1Csmah+n73+KJECh4bnnGiK1vK12YLN1i55NfLk8Xazq6sgIxxfdrHhvXMe2o0Zm"
    b"nfYP5EtJm9pvB5VZ0Kdn/41XwGdnOkkWbOW1ZEFzj5xrQVvblXtLy515vHHdo/3gwc39sVyOpWiGDfQz+l1nhDhqAVCXK1NV2Xmt"
    b"q7dg1G1GvfXCYc0g7Wsrc/qbX9mNeKvMqOyuJtpy93Sxd4mfKpSkEQJE76Zgb8Lo7U1/uZAoYKto4LE+ubcykeFlE5KhlEwUnBpT"
    b"x3CQ0H/IA7r3m7/PGluzJ5UTiSnJ++7x1yY2u7d2nbCCQb1q1TqPg9Jypmn+jU88usWU/XUdCb24FQvzWnPA1zenUh39PI7NUCe/"
    b"22m/HTbcg4L2i104rmD61Pl0TftoTRGtAcN7nHjjx/byR2NiHMsqzLOjF5v707okNmtfG0NHeJbERczTWQ4JuV+vQjbZZzC9PC0+"
    b"56czZYcaNDQm7yst33qBcn7ehrte+ieWyvHCJn2giibEatm8+Z59af5uLupGYr69YxfjuLT3tnC+oTlDTClWVE1YYFocyB6mfzTj"
    b"lYDraqYvYhK+3ZhGjgKRrDGlXaL7MWEsWllXvmSWK2xOKNlq26DWGLbOSQxZk/73Z1wezP8q1ZPn0WkeKANEceWq5mJ7UqsZVDzp"
    b"GiXkUhEVf3GMv1G6dzvXm+8yFD8jwz3FdaSERj85lxe1+qTaiGbMJtvaWXOvVZnhQ996hAJFg19eWST8pzlOuGJ3e7uLoufceGA+"
    b"zEFt4cWJCt9psZRErf2TCYeX9dlwTTQC2euQyMd0BCstwd2gGYYTWtaEpfRVfg9ydGkPfWgjxVUF+uODu+7veoZ269PFyyoWFc5f"
    b"kRzhoqrwp1JvmU85+PgM1Pnr1Ku3MQeGc7BzMvLisRwWCYHchfZ+je28Q8cytafXOX4v0/1x4dGNd3vuXHrH7vxKFG11xyM/E4Qn"
    b"tFBqJTmNs09IPqYIu6Q8kSLfnXaoOjhXqPZFP74CDOzOSn43GMwB/erNE6Fo39YXcj48HL797aNahhWuc7mfJSncmK6199fcefdy"
    b"Uxhz7d+0+2zZ9XKjXf1ESOnZ+aOeNXBa1vl5q11j/fmKbwGDZ0/T23fDap7vpzsIL6lvBcCvWMhDHptC91qfQiGUS871Uuh9r7qm"
    b"tnUKpbfOZswKdLOm/yY9GodqyO0WwlvZA3ZjcDj6aJ4w3+B9sjQayHrr/9fXI12+1GTWQ32qzlYhyG+Hdx90XKEfAIC8XHJz/jMw"
    b"Kui2c2OTqrAYjWpvosmo7L0FNz3nty+M2Y3lbhc0ztCqL+5i2+frvOEGwEIMvM4mH2zV6+W9qjCNyvqd1w553ee/Yu4pQjLLKpPW"
    b"yohla7yY0Bs9k0bLi6i659nhUbGbqYfoShLeT/+2NbVsvoQYd7hgnCGy/czoyk5kl9LFjrcMew70/Rcm3C/YPOKlsgoOLanySNuw"
    b"7njdQXu+hRqWdFGuIxYt9mh4X7fNO7ELmofGojsLJuyruj0Z5k81lluwXu6WD6ukp6a8PCPRlB44r1iCWq38reOOV6t/1V1WWRTk"
    b"tj7UJaVr0qGtu809WTvBT3hJNoVXhI4c/0wnt0m/THKf+/eYFtIK53f31Fv8pNwcCnR8Vls489JVLi0nR078dirZ2FkbePRkq9M+"
    b"faJyLfa1jjt8TUaxTJ6I1zebu/uLk1oCGDLiaSzN2sbi3VhnTJOvuXfjE08dwlCRb6Ehs9+votPCtsYzyzsI1wF3gKr9vVfiavnM"
    b"t3b7HtJOEFgP+q2LNU/l+sFfdDHAmfPn142J1sKY8YIIvQnv2+Xj+WOrV3cNm4sgxo/o26htjfNHIY5+o7JlUZrTy/qmdDi9lFX0"
    b"h6mu1ugbVWcXDPmqMOBGNrjeiJWVthZraEoBYMZPq6vrq/VSMyTfhW0uf+7i+kj9xiGhPPwr+/xG8hrYr6naag9mnX/vPQhr3TE9"
    b"225pbTcYE9PAID8Zj+vDijz2tXayxIwufmZ0LvtT9sYRMloqaojb+2q41OvdyXy4S5nFopyR+MP0lm+5dREZYLuIm/f1ZWcs1sWz"
    b"IfxSuJkNLJMp1uUoNrhmRNbHM1oDtq+ZBy+fOqdOHgFwvfd3KUUKXZiWnnJe1Ev8qnkYNirQPvSU25yvIu8DCqIwaOfOQ86lOzrC"
    b"sYBi1wnrfev/2K2KyYm9U/FLbug1bzrBWRgcSF0cXC7On7xW++xwG+we2bSkgj4lfML4uZLsccKlh06pVX88aiQAg0f24Z6K/grD"
    b"5HuCYecYM+tmPXkTn5vxW3dFJ6TXOV1G1cl66ExYoNS6lPEXHvcr+6IuuCHeODclbwriZsXAwXHacLhmhrCzpzb99q6ZsFmgS3Z1"
    b"KjM1cxI2781anaFXkqmWWt6+2S2wKbv8N6wdfk7G7FMv5eAbmBKcQ46VzWN+zjt/SnBSkmnimuDTF19NB2+VR9D1XXtdP8hjs6cJ"
    b"lXwt+g3zsffCysac8nR3fa376bbce3CJaH026Rt/b/HfqldQKUa+DuvK0ijW47X4rK7/SAQavse0vR0k6jWiEAI5Jo8r21rWoqiz"
    b"l9zbTILfqZ4clN6EdNT9yz1W0Wje5ei3MMpW3be1G7n+fVM32whvcb+rNPCjt2bd3np9X74KStvevKSqbHhlPuaa6pLv5NoYHp++"
    b"0vIpsrrQATxi8D1Bo6v6GOUddxJNZY4hzv1YCpNOg5F6XamFUw9BksvHKPVBa5gVP4eq+DDKmdALN3J9g5s9vPsaHaVqv78aMKPq"
    b"2nxFKcNhyGF9AqNwJwbLZqC772mN9EcC3fAWq6pSS9UEONvPR5foPW4vt1xln0kT6Lr0uDnyAvP9UyIkVLUfJeD5ccDeN7X+Co/f"
    b"rlY/lZ1rccN681qjiLLzCd6p0L4IybFXuQDoiU2Xw/ejbEhYaFVe+Ku2CgBymlLXPyTOirjFndD2aGC3EDMntszPTUwsLBt/Zp3D"
    b"kayseru5ea1W42rrAzE6WdTjXWtI46v+lFye4QbeHK59cvSZMiTByYpEr53ZedK/dJumRfr2w3ZGLNUYDNoiP0yQoFHd7w7oYv2T"
    b"cu69ahuon/ajnD8czZjErZWlsdxqNas/WGBqcX7h7FovaXGuLsZ1L2ugsEzfkowI/2KZbXCjvVEfi3N+HSDcun0OsZV18trpvWGN"
    b"9kRdBLTgd0XNRWDQhFvhd7W820jdkZE9E46tzzK3DO+jOC+PTWyu0bU+mq65zbY8x7n14gFH/ORrVOHYXNnjDaQdveVtVlkdoWHk"
    b"zmoehrd2l63+6t9z1f93b4y9K5iFwsyBzS0OXuBucXOuPpkwr2AN8seiqanTXqVxzt/8/UP4R3KXBNJwlo0m6Cw4ENxkXKk0Yqv2"
    b"FaHFBIR9r4ynJyhdHU4Y+pbKNr52Rr8IbPdlcsb/4XWM6ds/Ls2vqJWzybe1ygKOyGff7CxrL17cx9YVe9/Qvo6EbPVE8agyrQ/F"
    b"NbIzH6pJjIdnjoasx19S+2St1Sg07IWPcYznPlH3t0Z+atG+HpD1a+/+vdyDO0eOESAvbeIEkAW1tRkt1cPk/Syjh7b90P/+p0qv"
    b"P6hLdbaV2CDzlwndMQ8FRB6VMmuVw9fOIAEabMPpjtzmowTCwWb18zHVyKtI0Px2fdbc1kAkuu2A6sx3XXR0KcZXifijuNFFwSI+"
    b"zuybuGU30mYZlyxKhEQYxxLnukna+GK227QUTa1OeWpawewVXEwWxp9g/1Znt9tvguqFmx2/JeML2oz1I6abvTuD8zPgVN+1xG5+"
    b"f5Pvfvt5exjb1OPUzvkl7U83mVL6fJd8rC/elZQ7YCzr1vobYTCfz6Zz85Wn9zi97gbZoXYi27+xZlfsALOdiJXjfOIlpNJ8Xve1"
    b"o3wYxVVLZbd8m970V68eJvZLs72PoFA4qsiVVnfdU1dQvE1sz6Zw2gDoaF4JD+FCvJ6uhVOeWnueGR0Vbny//l7ycXZLyCyL/uLM"
    b"lReDW39QNJ3GTS7gs8ZP3bGkYqVe+TZh+gyK+lwd142O0yBky1TBS5PC7nk94QBkf64pD3Ob2/deqbP6Yni6vMnfRJI21db331so"
    b"77KOwsPNrV71Trvu/3i62mb1vDb6WZpklDGToocpkRA90QPKi5CoFMlDSPXZ7/Ofufu9PmdOh73b11rrWuvalF7+7naf7+wKVOb8"
    b"TG4e9PnsLgRDVgBqKnvGNoJpPXo20ZoMRp7BX9hjz3l9QaQYiOTtVKom5XWyuR+8oi3rs6TT4i3rB6QXToS2tYlkq691gJ3xFfCq"
    b"9SvNoCKYu0DBAeI2q3Nb3dkevdZNfkk3o+N8useXMTFH7OhbW1ZSTq/LHSJ5d1atKld6Xt+7Fds8JK9ttn0IBb77x0SqU+q0VmfE"
    b"YUUgRdCsLdE7UUufFHc67e6o/qERG8rp3tjxg1SdcuwC51t43Bhdpnk4w5XL4ghB39Cv/wG7bm0W784P3M7ZITNuekI8l5RF7xfL"
    b"u44c1+wmh9an5yp3vcGsUqreco/vhrtpNz1IlPeryjaJYW4nHmzLeMqamUmdwn8OwFv5vn8KVFW9n0Cplkl3nSlbTHGW3/h1dvAP"
    b"I/4jIn31pzFtL/t5TehTxh3+Y4G4sPjjCs5OWAyIxZGdLue0ta3IMy+ffU+bkyQ1DabLHYZ6b9ABs/PORbactexctFZFlAalJz83"
    b"6y8EMNp1y5P7+9a924Dnv0EGcIl/yVrFEPdSAPrjwcOvB9MZaqt/FWJRxp63a/xYW2/YrCtDv8cFE5+sXx+x0YcgLMWQd7cxDGmC"
    b"0OeODhiV5PBfd/ld76+yN3c7UrVYBPlfA7AZ4vCCncHtyL0frb81C+Ib1zmUz8pND63hkD20rtREMCez+ovi6aHfYHvDSyE+JzDF"
    b"3J/6KJTCdhGcqCxGrlLRatw9O72NVuZdJ9kE98dJ8hvA2HwdW9NOzFagAfkN7EjE6+/5tREZ/03JxA8OeYOIq3+FFe/wxlk/FfsK"
    b"1n4Pe1g/UltnRPpjKotVPQo5EYvXyhwgcvG25c3JfWlXOu5CLX8uP4lkj9wD281Mu98XRufuo7k4u9XicdkRyfZwqk1f88awVJ6M"
    b"9lEJeeFRqwKtErXXI9nwRbXX92msGeYSmIyRkVnxxtEo+2MqN7kHrDj3Sp/vgCM1frqFvmht9JdxHdrR8L9rdGAn49OKflBrx/0z"
    b"7bU3W0TumffmqCrYnbKsY940nM7nQ3EYvXBoBHqO61OyDpW+FeQGaovibrYn+3pl6/p2Y9W+ezPvZ53P9gWxe6JqnW2v6jPQXHfk"
    b"yjaYiX7PopjRI0aDo3Y7L21DOd+IDD5mD7oY9SWZxJr6Ka60CrT40Dur59Kb+FRzP1Y9VzvM4Y66dPlRyf8AVfqb8fO63l4C224s"
    b"EdCiauJ8EzBNvcbv7UkClSVMecarTjS1u/1aAHWuw0aFSeZc6dTbL+MQvGcLfBMqJr5U+vUpLY9HCUpxlhLeT9zy8mya38rGhX5A"
    b"er3fLg9pQExPfr04wIo8858xzqj19Jn8MW+7BK8XjxnX3anNV3VcbN/FPYeGi6cEJofFq10emT4TUCl2eC3afFVfm7zcaU6p70lA"
    b"d++DcBm/5F9TqQVpB35if9ac/FXZRQvfzS5MwDXFh0hB2xfb2Ijo4PJU7xmzn7DNJojtv7t1InAgVOEfNjMioMFuz599oU+Kdi0r"
    b"jVEOV8FrH+v3NmkMn7J/E8Hq4BAIB+l+fB4wRbhv7b3h24bIaqlZH1v9G5lt+hVYFx8D4dZYvpnr/tlYj8fhYMz3R9PlFhK2A7Ek"
    b"lLC5XXVMiGrUBvD+dYnXgG21ANIYUAb8Uzkj+FF71s4GND/cRn7C01323gLCr7qOiLqq5myCrSZK0parURVpHJrWknpivVUXIB7C"
    b"NX5yeHf4bWrx3lLjkzSZkOwJqgyOt42jza4mFJ5tF/hFKC8DJwFPl8Td04e5MqZnk5LDX70/Ytz9Q5ZzaEKntZLBlWdPYAoPi4np"
    b"VbsxyuA6qx8x+ouSWhqyhE19uHjTnveRp7c6Y3b+xKt5sN2Vjvlm/SOo/LKFolRmbbo8Xj5sW4OnYAcEHbKX9cp6KFGodlqhyUKH"
    b"mZSQUoFkqxuKyuTW9e7T5WT+psxF1BkX+NSYn5k/WkTbd35YPRjTdsengm45c1c/lXOWsHMj9v3BmnVH0z2QpWMYqStZuWNXpxol"
    b"8qym2IRnYN8d9vWacfENKb/aqNwd+WIcPfzGESmkRp25722RgLG8RN7esFu1I22p4faA15fT3yiN9pnsOOyLPRY9S56fXKHrDg3+"
    b"fcFcsHy9Fl1m9XLAy3yoPSMoxIEPU3ouysBgOxMmKZRjcafoNg5eo7NoOSawIpJmpj16EhY4vZ5weJwu10rrJ+nzI2RpzsKRSJmz"
    b"zvYuP+be2F0K5bEsp6lN9vTS89xavOu4aF06cvcEBQHZ97Tj/Xtcxqbsvl5FfhsFA2FdvutZcd6XteOwUjLNAHQ368PY2F5/JvNn"
    b"DrcuQE86MbfG9blWaTt/RWnLpadzFhxW7xy1vP/t3ZTnbR5mJ0fgD3Jl2UL+hh/uaD1sMJkOJ2f+eGsYRu/w6j+31GXO4WvDuUpX"
    b"tL5lXPgHzo7zmvRcoNlaGeeboI+g3cmm8m6cHrUB0Gvx4/kKmOXs8wgreTmTP+0XA8d2T7Kp8I5Y6vPOs6s6d+v57o2HDyN1HGEn"
    b"TLLfdy9+NUfy+biXXz+ZeErw0zByAAPHfQu5VCpTB03raVrwZ0VSL+V+qaFvAXSNddjJtE0s8B02edWgIQpehuhX2a6gN4JFWW+M"
    b"aVLveQCJwWhcK9Vn6y3EPICEJhn95yKhy3PsUnfizFpMmCemqRPlTr32y8HmLd6dmraptEqM9y3fGG9/6VxkNB6ep/Xz/jvsJntG"
    b"gE9b+qkjZa03rz/mWf0sYsSx6FrlUJo8xUrZnWOnXw/f46NF7dgBDlNj3dpUxIe20UurV/ItVhtPvyzM9UurKdnfCZpdge3nDmMv"
    b"zdJfK+PQHkIGAejsWRnjVI+qVkyeOo6DlzeH8Ck8ny8GcsH7e7z+E1QHO71Namaff85Vaaqb0NKsTMhnBbr3vzxVgkN/KLzc5vI+"
    b"G2PK+TpBm24WD4iosij8+nuUcKz2wvDybKoPiKNb6a9bk64CL/uOQXE2ZKn1ZPAzw5ahzo09kxd4qDiSoCSNetArDx7VsQVFLgFs"
    b"0i3+kpfC+NanTSvWqBNOh8hgYl1a38ROX6es6dr1bPtcj1L8i5Y9K77LmtFcDECvS3Y2eR2Ef3eVyTPQvmDc4CVULHsDt23xnd7e"
    b"yWNnci1pdEfZWhalu2AU8dC1QYxGc3G8xL597MgpLbVUbJlL6J8BH5qjErKtBgV12a/Snsgt9ZyfXOXldcz/Mj352D0zIH93p3tN"
    b"pdSbHzpajARBr9X3X7QWQUEvKM1O7VqODFJ4wlXLq0/IJ/3NI6ClRv1G2+Sh18tv+Wk8+iJxVCuF7c7s9D3HibTvqOQiWf/Q7YhY"
    b"9eqXRrTb/6HDxbS86xCY7eFV696w1bQWdmuBwaP2atXznLHht61DsoDsvFlnrEWV5Afq/u+t5tqWQo3eCJhMcue67G4GDXJw0svm"
    b"5JW52C8YynfkszttGOp3LZyJMFxOyn88ynvR9TYlVvc8cR5ln77W7IH6ZtP1o8mtFMdov9UWMXmcqYketk/ti6JI7sdudPooQg+v"
    b"Q8wv749H0cpsaFyGf9rtrAtPse12d8D5zwd1AbHOu5ddSzOh45GtRhga6uTxfZHUASwa+fz59x1k5VmQZLlN7hKH0OZgd32s24FU"
    b"fUyX0B8QuF8exYqtC73sjzaFw2Ty2+x/CMbsvVQWEKAR6/LeJdesGWhMqyPVXjrLQUXbRMMVZDl/qwKgD4cYLPeBcqTvFC1OV2Nk"
    b"c1u+/EV3cu6U89WbrwgG4bmFXiAnvwvco/1hkf4g5xIZ4Pp++0rVTjC4vN2DUtWbeINrFevGkNkBc43y8nOk12ZU3Nr9VdF1j25c"
    b"h1LUVz/t1L49ul+0Kl47U9ueNb6dXlwHc32yIcfkFmiOymntcf5VYQbrxO/lvIZcY7vYd29mr9FkmUby2KB/mFed+9Xvmea5asw9"
    b"Svf1paJdT0yKafsPe93mglUl0q1M64P61XjlpLR5JO9to9RCXxb5+lauRyQ/9H5D/Wz8e5Y9GlU4EE5FTLMdUpqr6yHOlaHCGK1n"
    b"uxqpRXeeCZwuiuyAr4WRqWp7cm08OwHvhxNGKSm3o61cao61htIB6RMPi9Zqz0G2hRhlk/kNnQgqoOzE2EcgdKa5qp76AZUUx5h+"
    b"Txl7FWAYE9sXYKD0l+tRZdp9xgPBI9XSvqhxa31SbNOvywEWCjbo3rMtLftlfDLBziF0mXyqaQrGsvCW/umBz+r+2dpfgive3Oip"
    b"tW0Fx3PuBFdyJXpZsh0ATj8Zdg8N26e7xzG0YWSEr7weSpV2Hhh8qB4+qV9eK41HHpzOZWcR3R/bkIyWK+P2RvsB/fZ+nrPrOJ3P"
    b"Fj2rO3HygWVvsTZLzh2ny1TxbB+Bi3aKoLIo0gz/YS4asgfgVS80K9zMRHw9Azc3YOXboLk62casE39uDae1HeVoYZZ2O2ttmEdk"
    b"+sPs2gwAds9mwwQb+/1NTpxhc5LWG2d72L8saqwizi/Ce9bImyTRRIGdNGcB8PFaXap/u6wWDS4fGek6HbmgYf9g0FlRSFQBjFsC"
    b"AkldAcd8V3V+JnN8MWLUKt0eDhNCJXVQ3qgt/tGbpWuh96xWpd36sWHagDVC/1DwLbIh6NJyu2uEkSc2dGK6kgpCQN32aolb7+3K"
    b"tzdjnPK7clvH3LNGJ6f0/W92VndabfVfalxa3CzHSh6T42Gb4XrxpvrOKxWp8pwZNTrExwLZ6mBXjlgpzameKHKvPmcqk1t/Ye5h"
    b"wAZsFR/57EtH05UG4CLw4dziwW2Lir94/f+jJs/PVUjunSXvEZUZQt/bFJ3y+jvQj8f0EG8skq6CnbfbuAFOq0Qu9wxIHrciVnlE"
    b"uR0BG64yOpDlvlu/f0r14PjQdDV2a+pe8kQuroJyeVX5Xfa2/QyrBpiNmoJvj1vv42RLcKevja1abG9TU0BojEEn8fZleLw3rUDA"
    b"K3zj1vLiY/MbFIztdO1aFiYdHK+spiBa/94z63yjr+b4IQEXpztR6OjnzopBVBvhO2g2eVm+64OzcYEJH4OrRO8bouCGoYp5GalW"
    b"MEiZd5XcGuQys1m/Rp2gu+8Sjn7v+tZJBK7KgJwbLFgO46EeO3NFhPmzWgOBdX75nRa53xrLSLCcclx9x1duJQ+tcUOrlQePBDYu"
    b"4y2Amd1mK0lb5fGJP1Z7BLK9SoZqFMCdW3YHn0awW6pHHhGQRffyVXVVKSrYk+VuiPw88l3Mo3+B6+lurFwbn07AZZ7KtjZtFr7V"
    b"MZakncYtOvQXo+1R0naJ1qYmgHE+LyWidGq/pL706bTZyZ559HfdaTHqcYa/bgCMgUhG2ASftZs6OlFhRs7n8c+K+Fe5y9VqcwO3"
    b"mhviWgxu2cgBtBqCQ1xX8RdneFMc+jDbD2P0aaT2KLldqB5PtAu8Yt5mY4/tDRR/V912JBhp+VdvQ+xPCIqTzWvRWPXIxyd/Nv9d"
    b"+iuG9XHx5BX9OG6xRW2xoyo6dZfob/SpW7tnWdVmqjR+lSebVi3sxWr8xK/pGanFKt3LWuzwm8yLobg5RFrjPnp4pQX46UAM5ZKN"
    b"tOovl1X61wAMt23AZ6+f9ax/0MHLXXpM5Xs8nZ/9joL19LpCBaNur7RcudR1rHCv2TJ4jq58l4dTp6k+r3mK+HMUvm77mFMapOp/"
    b"N/Va9yvBrA4FPaduj0P4G/3Ebh+fyuhZXgPNAxk0eCBp9TEGS0/4SuUXS7xOhjfcNnKji6aEpbVpGevAntaj5uC0NqwVoeYfvsYf"
    b"nY3UqM703rFTblHG931s7wiyEJBj/fabRVI3wcq97Q7mh4VbFbBxRwKgS5vDvGEXF9fwptmHSkyIF/mzs6sTKmQA9v0zKa0U3hy+"
    b"AoE+v9aB1nmxFj2JNAmi9Ne208XXDUjmW8NpdR4L7V94I+Fmj/h83bzeNGgPizh7UA+p+tVjvnWATCBu6Dmlqn55Ho0YoHnZ0NbA"
    b"UXZLty/Z/IK5SVYpcB5I1oxiolNFiqbWD7lIg+8Ym37yxwFoSZtfA5AByltgOhPebpU49CFH0Ez/2nz0dq7q61wuxzc8qzXvjCvC"
    b"TbojqzUsq4xsvfPRsbqodirTrBzIsXJ35hI9OBBuOukjj9U7vb+6M3nn/tXU1g+z07PD/gC/KmzrhCfhd0aUd8DsLYOjQ6nmRK+n"
    b"1zGf8gUHUkUbq2Q+ZGerNXE1Fkb8zG4aBYZ6LA0yJ4mkejvUpOlWO54aU5V7OXGVCcpPLVB/aoxba5rzgs9fzevimzAiMB/Dy8ms"
    b"ZozEfBW2WehjNEpdZCJadgLGJ4QL/cuuUXRH30J6txZ+Rfsw6j6/0Yty5xWN70gn2yN/f3Izw2/VW7VW42e/Hj43WwO72023eYgU"
    b"yLSVQ+d29LiD1HF18xv5CxldWkzRtjhlwa6PSL+zR6QdcegpNtWQ+tPcu7XXU6068VUl4UbJe0gdVdnqgOq5TlHPC7uo3H+5RtRn"
    b"UZicru9xnejVyf3zFZBGhx9yJ6fM4beWNj69XJsqy9uilVpCKd6/invV4N9fUKs0907ITF5BsVwoL3DgVhjJr0GSO810IWJK2b67"
    b"e9XIn0x8ug+jXko2AzuWrX2+Oeilu/gt8OqCgdCL4JXlyUacpEuNntA5bLIadEw3JCBNNaRWH3WszUDtctQcUSpu8U4+V/ldKSGw"
    b"sL3KQjl7TRL2pv2mCxhnlqWmy4UM5+f3oYVS166XD7DJKR73ps/q6DjlrcupGN0N95MqIDrw4v5817PKmHQ53Gkx4UQO0rMsK61O"
    b"UdCSrsYDtlaLB0HVyfvpPakOmr+nmpOfqdmwwmTRqVD3STrV7tahCKu1CSfWLxgM6NwDAaubvPx0xs3W7lpuHEanrl/LW6PJIdH7"
    b"1VMTqQu3I4pq0z2MijUoEafuxmNOxESnbsbw/MOB3YxCB5ABMiC1Rut10Pm+Lqc6WniX2efgMCM70UsZ7i2X/K59Piv9jC/ivBy0"
    b"tBY2ktBiOzI0PARXh9O2JMNMbRt1xJoDTzLToUokvMq8JfqLD3lWlZ012D/uIN2t7+2MDhxIOaskwCVRa/CMg23PylBvusk+PHVm"
    b"pGKlmGG9teYQuCePYKqiIbHp8DJ4xwmUaNRculFgWEueP4bLKNT3VWT5u/S3mr+7Hpf029lleaKh2txr0fXaIFc4bhjm7c8uf88W"
    b"GFwlHpeLso57tDKheA89fdqwaRyJM9nXKWd5/xbHreOOH3n7S5UnO5Z01JP3jGBUHia/F5gQNASokWTF68Y6SPuXQWLV1sVsVt60"
    b"NWF+raLT9Wew1ysC6WJiMC1dzrSnZJw4G08vH7f33l5DfgdYpVREATrQ5s+V72Jwa9TcR2c5v5KL2j/X4+uThKVoOlqyjUZIhZeI"
    b"3pPdc8lqH5N0KgR34Ool1mchVieds2+3TaW5GpsPeTiZTN3nfDYJzKVHheMopeaWsG9HlJTC3RNjdEeDBWkbegT/RLrrHIP/mOiJ"
    b"GdIZ+Ywifrbeug0RwYHLeIwuGC9SbMT6K7a6JKZes3Sa2v0x+WIXvg++SNBkJW+8UyYMfsy9e/UWFHRUaZ32FfJrdODsYIFS9pMe"
    b"4czsF2xnfVshTqPbrXVIyJ8nfuMuuC9x9FcR2Bprpq3lWoHzHf0JhEoyb5riRp+3FB5bVtk02nBYCSzNdl2NWscw6qQJUDmg9ntm"
    b"/0HcCiD/IpTxVdwhz82q1juThwFXPyLlSyO7d9CGmFdxxNhpj0F5mcSbzUHmBm7KWineHR6IMPBqCDPTeWMbRudLc7jatUN9QGyp"
    b"eNb0JnQxTw6G3qrO0tZPD3SD7ylp7LvhjS3lhFY3p02nWfCmbqy97abxttn02G6sXn2DD7t7hz5+9ckk+Izuh422yw6my65PJlIu"
    b"scCkXV7g1uJxir9MWfleVrjyWLWkJPxt9vGUDkWRqBRAByBnWhnl26v5XQaVR1UPnt05XO8p/f6KWofgAZ7r1cydhW0tigtlg95C"
    b"Gk+02Sa9VawTikyQRHz4ucsbkZJuih7jPEuVOHN/L9B+VdrLcDqwb4eR/jmH54x9ySJ4eb4wNSQdGE8Uvhf2E39kJDcD2TWuNld6"
    b"y4Ipyp9Vq3ns+ZfRMqNS7tEpWwOQOdrSOai3LqWHjw5blRU+DX9FxJ44xah1ssfRDr4upVAZ9zBycK86fGkBFFL6/jzr3ak33CxF"
    b"PWV6SvBsqszaLA/Rb1D/fEtHufd3QignwLGZZ68n8xTWKLeJNrfZAYcSm0Wlyy/9Ih3FuHetsPJ7E7L69fJSXMLRkHF1OmnS6onY"
    b"4AAbq1dh913Sk0mvnjEpw2a40BoE9zxTThR/bQGbDMJX50oGRxs/Fw2H25CdLgxB81I3c9V/RrA7NJ8Nd15xLKn91KvAlC6dlrqG"
    b"jWTICUZgohp4v8Th7+Za3QfuTtMqEYBOtXa5hlWq6Ul3GofpsXcP1D7U17eaMNPvVZhqL818Y/LE671t/UhPCU0zYDtE9BUMPS+D"
    b"SlAEcNw8kSfu1KvfB7AJbd1ls8e8Pqh9vJXu3XNSbWDNVuxJr5fTqFX2TbOduGGHOPD0VqcQxgq0tU7vGFMd67vhWN3+gDTPbNii"
    b"w81HLzT4zHkXOMDpVX6+Yj+ft+dplLUhvjvKcf2pVT/emyUH60o5hta1r6aWfUHpb9baxfJ1+4bd3egOFi30TIyMWtlBS4+uVH19"
    b"2z8vp7vPDzM4FAejEjcQF3ON51KyCo/I80Bn5lvjLEXipVEqlmGdHN86x73uAtsImnW/oL+AXsxgv9BexuBYr43O8vuGT3h+nK3i"
    b"hJAWp3gfiAOk8tuBewjW6/vZ1lyXLH9CQPPm4JtfBM4kdp3R37lRHG+uOn7vo+Mi8sEHXxuSwac+GnLm2Rs1Bj7jfgHDyqOv2eHr"
    b"Yp0VrIcgUIPlzE2x+ui/FW/9WOPFFmbpHOqu8uHCJcFtJy35KsStFknU6S70d1iiqirFEK2R+p02k4jt1OB47ygyfxKOjaIiJ+xc"
    b"J1ECUdfd0oWVtqZfbSyDJl4o0KS3L6+dw7/L3i4TzgKDu78JTien7bil5u7vZM9GGwILH3i1j4U+msEI6mh78JRgNBq8VFf+Y6AY"
    b"nPGtuagDd4qdkIxykyZILxFTXSNWS9p105Nh571KG/1pt7stfBYEyGpvyCGTQI9XaTPAWabCywk2Pk909TYwRmDzeWrj+x2rmesP"
    b"Hu4SYr4eCtwlrXWNm6VXQPSbxCh7AyT45AehVf/ebpE3Pgy5Vsj9M1jaBQ9Pg++qtB1m4zSzDFrlTrCdttvrBfiViZJx8ZrME5zv"
    b"m220Oh4+8WctLIQtMbFff+tb89gZqM4aSWOW7YbkH/GsfV7QY3mmtgtT8u2g7lb+pcpiTi/OdrEM0DvL1F4C89mCNxCtb2s9byZV"
    b"cB6bfKWmmWMdbIljpe+rrXQiLoe8t6MHQMUV9yX+3GyocaP2dRav6SZfpHguCHu3XYitZor5PxzoAbNN6zrDq8rTHZnzfs82sr6Y"
    b"Tz9i1Pag0visYZHg8nHPeOYrw1HSiKtWAuqRyEmBPKEsrvezKTQtxPvCkUykdBoKx5lzP4lzv/xulVQMrf8cPwv/HSPnsC9AyhoW"
    b"RZl7U/Q9SRqjNcvMppUpYVSiDzaZQfSlb1WnN2elapPLtkJqm4gPonxnirHXeBxjr6WUD/qXr5a65+aoHJje5zTn/rhl4zdHepNx"
    b"lYNR3vcbR/lIivq9xCT0+0zXXEDpWPUkoFWPNWpO9zQdz+xvXqMaBBxvJwj4JmTMvT8HVHvS7NUsPEavwn2X0PqRplenTqUccJ8v"
    b"OO8ftN9pMWj9lSg+Iuk7dv5m0SCg/fNOqo41L2S/0Ig/joZuRu2Yhjbb5c0V2VIMPw+lvy30ByXeQCx6yCuZcxGOzyfqLuUSdpEq"
    b"UGX/rFWLajME0M1PpEv3KfbAFTYYiL45/xyLKEUHoR12WGV8pYCpXaLGp1kxRsw7mofTINlr/VfZRvd1TpPG2v4GrEJUJoShvca9"
    b"Y6HTPYZfW/mkRP7xoR6d3lLqB6TTYy935GURQqm/TO162rz2MW8Z9V+wYHYu4WS9AssOU7qNxeVLQb5Bm269VucVXPaeguXtnD31"
    b"qWjgVsbj7JzMKYqb7zU40sMWQdSmu0cV9f4RVJACxcPCXqlQbC/AcH8drqotj1afD0+cC3zJlkJoTUtyKb9Ip12cX/JSu6SEGNvS"
    b"8Wt0cOkBtZyBPlIybZAkd8vDdYAPVGz5vhZb5sbc5ea/0+KrSN/XXXtig6lXUJz0CD/D6HGaAdbpI8VbG7jnHWraWA+K6ee6NzeC"
    b"CvZlFFeJls6RWSSuTYrbxcvDhKZpZwGtb8fW5V6n9sOG1gxH1+wK/tAtqz+z8NgpjyGk0MwFk0s7kn++Dk2crrBpKulCRx67ejWI"
    b"1/Wrf9jty/zzFBH9sdJeo4Nx/rKpiU9UmsulF0TBdzSeDp1yL8NKxmLT/9qra3D9fZQ16D3EFJ8V5QdTOKLl1rIaCExX67TXOAru"
    b"itxAt4Z03UeNDNytGsulPluV07lkXkpX8XInTHvXFPY7YEZDiwdPG/2F7yZaCWQnbml8072vgv4C17XHIQFr2rW45ndvu12oalhC"
    b"PsjLFQJX1c8dO1UwXhF9Yll84UiDLna6CoTdwZ/XNV2YTGdr9rMP78V+nnmnKRQSMQ4wp4V9N/1ly3xsnz7wm6X/8KJEGd9nE21Z"
    b"Q1s4LoHnYTt12eixRLa3dkN1q2Nf5Rsl2j8I5Wbk7cxTfd0qSXJ/gR4utWg2RBvgLpzHYMN4QfQmrsg0QZVu8vTa8pwJYix/buJW"
    b"ykKtyVyTe7YvT/eorjTrHVlw7vS7A+5HIngK6MkGmzZGKTygleeDdOqYuT8hA9jeozvx2vA9XRBak2Vb6z4ouI/B+7Rm2/oleY4a"
    b"l3XjvPwJquZ5mOqlle3zvbKz2ghNXIOKvF2+OybgEhNjmPoZmDEA7DaZ7Wp/c81+1+l3X5PSRsy3F6/SKI3Ol/zMBK3h7CWEl1Pn"
    b"WDlspdaXmsJ1H6+xwa/X6M1qHKnd5pAIfI7lefkETN//3VILe3IiORJzwmqEEZersZ8IsAh5zQVNrZfuWZVvqOm88/04CuD6472M"
    b"u0cuzg8YuqlACalXTEd9MI3nrmL/GoBxT+BuE/ziN0c4QNREbj53X0V3pWGD25Loy++O0J0lbZj99K6LO3t59ib7TIxW5DQbaiz/"
    b"chZKIUFASYLLm8ibfe6bToM9u5BeW7vT6jVAbJf8N4BRi8zaeDP+TLyeJp5B4nMQYnpejLWaw5DSaOFOfU5gJ1+rXaY3i+886jJR"
    b"N7ApXQW2deIibYPaCHJuuJTe6jsQ76JHMzycxHLTiBVnfEU6v1wjrElZfdzOqsN2pA14dHQStk1mMwKszmm84h/PHD5qfvhYOGy5"
    b"0UvibrsDlD6JGXtyq7NjxxA8P7KLJkLOuAZIXBSkVC67mrB5xdh4qc+fs/P3Z287g4bi6DIxfIeFWDkNi31z/ZJAJhg2c0xe0Q+9"
    b"S1md96tex4bkS99HPu+P0V1AHfmgvD8tLiPEnJrVSy0Z22VrPiOZagD0F2stBEjH/b7G/eVvACNhPfPHoYnexstLbyD0KiIhSyVK"
    b"ghL5GVJ+WZ0/tdGEOXB/wObw0PvgQUbhQcQGr9LkSpbGl0e315hEIfq86MGJWR9OletUFHc5joqXySKYoOAP3T7+sG4n/GiOevan"
    b"WspGW5WyjDJR7I9J1x6d61E8/wrks26L05ihHm1hI7PE2l7F82Y+nH4+pYDUDgP1GN2AxTnWO353/TiPY5+gIftJTCyg+wtFrZEW"
    b"KJ6U8Y0113zCkaXlc3+0NyB/4xF5bT24UW+PGkoFa2CC/vJdawP4zMUNR9vG4j5fXBbdUtnfvU6Vsjm6fbBmH25jiHG53VPKTMBJ"
    b"omrjn8W3fu4bRHuALnmo0KnR4e6OQGIQHlFqIWLqNGS34uCVjV4uOukKAy67kTPkCqVsJbzWCEnb4XfTquji9rNVk+6oJA9QLOX4"
    b"/POpXs36rJOSxuCnBy59BCqGUQ/I1Sl6vp1m3Ri8N62wHcEsP0RG+vbSnwWtGhUG9YZbDSU72wlLygutFKLDazZnrIMkNaO60vwj"
    b"t9PG+HEQdMOb56vHBdWs6Uu//xuW+bJ4aI9Uye1SHL8oQxloMFFIYrOZLd+LIEVPaMdcLra3BdasdVlhzz5wOivAe8U+LMm41FH9"
    b"I/ddNxlqYPsEHgeNEe44dEPRrE2iWQSB/bO3HZ+z6O/3kao6OWnmeL+7C2Xzfo+ziF8e8JuLLb8nU8nLbqPGvoXdq7Ww7e/1GpMC"
    b"Ob5CbaJpLLcvcMnvW1N/eGgN28M+zvNouxYAt8e84boh/2ONePWvavbZbHtY8OXXmnh9joOBsQ1Ux8WSXb/HI/tD9wwB5c/Kbi6o"
    b"7aFFfmoS/oe0ldLFz69SzXgQI7UYixQ7oF2Krlo+asypmyQemkrSnz4Ov57I0xPtIGdjoh+2zlp33RxEte2lW0I3Z9xWXOyAn02v"
    b"DYXXN2nNMJUmsW41gv8+z2usD6QkBM14QVsttRq3s9swabhiz4ToJzeClvTenZ3mdPX3Ail01hxCSOvoNLFRd3UZ4d+Kzzjgtjgq"
    b"xwK5ZOWRlLBMKcFGqy0kAV+SMXc6343GhTq/0Jt019iG69pCrAC7Voc12etHJzECHY/W7WBVkaCJ9nNnUfvB9KIJwEnU7s/RJ3Xt"
    b"xYqmqrLOQZVRG1Tbebbja4ewUTeFdGdX/2C8fTnORpvtXe3Dle5wa9yYN3BVhDj4Tmr0PA7VckSHZo2Zpt0+0fg7VH7heGsBM7Vn"
    b"I/jAXM9E1p4M9hiB1rrG3xKrfLec3vhmJe+444pQG41SVMatKpT9bfQFWa0F7rb2PeuT03EAo3ElFNomh0+BjuwZC3udUluk32N+"
    b"GlMLQDts3ZU2U+g6Op9bt8tt5RygJ9h4XlOIgNldjbZG7TCEXsKM8Jd1vxan/QbaHmj3s5xQF5I09xEL6DWjFNxOer+lPwE+5TI/"
    b"O04BZviqFz/W2BqC9+mjbupY0eLv8m1c4xokv9rLjfm7/wdvmUqjro7VVUhWIF3o5zM1cGaMh8ZIuAPX+nc8QrA1mD0f9kk1s++l"
    b"m+HqaxL9Z9wuT0myO+eBHz14CVZ3RxwPtHeN7OtDcZiVWpaloqx/8VF42TVkr1j/oVsNdDwxOS3abfeTwyz3UPi9Jfe68jbCy+/V"
    b"NMAXpIH8HZjCntiK5XYfdwooOnLLtPXrytW2rfkeieSdPUXI5aZba8q1qR1eDqZjHCfc5gHvpADztzMfEqpub6DUNUFib0G2dPG1"
    b"+W4/MbJ608tXLArdfSvp6Pm6/O0bY/VSCiWTho6v3S9o0w0UBZtF7RHWYuO8RRz6VafSa9TJYJE+tu2tbeNlb4+o0EpT+wmri425"
    b"/RRJ6YZe2R4bVa6+0gYDvajMNmamr96t79NdVo6dRL5SVXXlV+76v/gQtcSQcDZMonsDX23hRn3ldoEVDhYdT83aU9XXEq73Sm33"
    b"GPcrx9O9pW/vfw9RxjGlsGHle6io3jlL4fffo64FHOmckNezbYwD57veUESdhX6xPCUm+fNi0jL2L0KuPV5L6elDJ5vLbGBX2622"
    b"s3tcX8lt/LZccodZsCcwGfheNm0AKhRp/BSdZcqXQKU8saGlnQw+wF/dhs1OAvZLjQkGo6+0/ENMU1mLSFAMm02yA7JJd6Bxg/8u"
    b"78DXzG3ZPlrRp986b26O84RbfX7UGEjHpiIPh5FUOkTn7oa6msbmUpO+zxPWT7prPtLwnbd7rDfX4eTurXLz+hsQcgxuuyOapBjl"
    b"lYdXzAyEhLYDs43kDzoddni6IxzqFK71TaShyOjMwKn3omm1bL5c2Vtt0Y9j9DizJ4pHHW58KXpkhdMNZwqfsRdsEQhbA/05v2cL"
    b"dDxt1UbWvTI1zpaTEMtNo40ZIjT1rm/FT4pwnBI+y/GgwTEwumnPtq1wfxT1ZKiL+8eqVQPX1SOFvQ4NrBYiwyP0HqPiSySrZASr"
    b"sA1SP37VyjZcupGNpD19BOS6w/xxMa9AP+rALdVGMEomKCIuTT8HSeONF+SpsgIceQKNvHLb1Dpu68w32CPFPirz/TDl8Ft9kHdV"
    b"HNTeFK9Xm3B57v4IKuX22eKu3S3ItLFF131UchWry8JyW7m5Nnt090T6GJAla36v0s/3iyk1XXBn6lX8fOtYg6sIf8lHwuWPSoNM"
    b"T01wuI4vyeoLVvoTo8k4XKp+ftsCeeXy2p5f0BT3SsO7MNi3+n1hcp9TRjouHw7T4AL7J/5xOrP3sqqS6Ty6T9YPxccW1nHpHOrJ"
    b"gMwP8/plHdTTner0nA5sLfL9/QHTueOiJfX+61/pvVtwDJNxect0P5IwsjazWCawveZ567fS71w+q+uln4st3Kks+ofP4HhB6Ikn"
    b"ONljdMPrOFMykqBlr8wInS3v7ik8tPaa1OqDd+j8+IrtB/L5OVQVJSAKIXeqyfBKHkBKfjV1P9spH88c6VznnK4M6UAyPFE3vf2U"
    b"tvnKqj/U3Pp4JleN4GqejclqlAHP72r4ai+yqXoVNztO8ba7I43dqSkUFL8hSbNBn9QjqXxw7S/h4ViPXrw6Crqka9zs5D4fAHuo"
    b"BtikV/tgn1djdhfYcQ7NVJibrq29v7nLxgiSvF15BQ5aqxPBLUbvAGicLQAGC8MDcVnXfwX/chf+qu/fOv0hhLq34XjkNbfwtrGa"
    b"kHjKpVfCy8/zC+iua0up36t8S/qqEMnm35JLqNCVRTCgb+lxSnPPTlZDHr51fzXJ5omK5V5lfszn2kn8NQAf79tdGniQUVVeLsHx"
    b"yXRYsdConiK9sWWuquw7IEaGlhAw9Hwr7GENdDvfTyMMp2KYHEA4+SuDTUREvVbOcNQ9xOdiLbOhfaAIpfDMK8Rz8Yt6jer8fI6f"
    b"pwsWO62hP7pkjDedlXP6PuFq/J7O69VglyOjwZ6KdVISXT5zalyKEN0CEYOI90rhqXw1409H9CpawQ3ziaW0i9d7eNbpMlVS3Hb8"
    b"w+zji/r42J2wOy2iE7LQeivf6CNiU7IkrKojALWCgU1p/TjZBObmwQYiRDDnNkn0R61cOK02l+FE85Tb4RLzaE/RO0Gj27XraQl7"
    b"fclW7fIR+F986LIuoncynNS/7FVvRZPgIRNPjeqH5OecXqtfZeo2lqfnZ1ZYCxcft72POszjPZLuxv2A+uAgh6wHz+esD79PhrQw"
    b"TWnH+c8PPdi5JZweZIU0+YGzW9FNwdq8u0ZPf0ckn2hJdWG75fXGGcWoKy8GWR3RhV3hcKvPavxJpfmrXUGhcBK0fIYsb4VkATg5"
    b"FSXGXC03xpHCViYJvNQrUNdbMRfyFhx+g0375TOD3onsHTZvvv8Qssu0pjLOINFYeHg9B+eYv8ZT7VFx3Wo/aZ3Ux8rorF5ZY1xb"
    b"lcoOgR8BJNuheSuTKXp6BA7FzhSmK427R8nRi+7WK/m5SBRtLYK9V7V3o7o193g8uyUzjySQAGXqdMFkrin44GHG7T+rwR/Umgct"
    b"jJg99qQ8laG+PcPs8mJXvtDNz7yhgsW8M+A+IvFHtN6cFKDPZi7H3c6/ew/q53VVQvXnY5gQbNcI0t5wjE0G6EaAwZ5TiaZdLtbf"
    b"s8zoe4/j6g+2+1Aazt/GtjxzEjUczEpZ+9jG683xchcjlnoyfaLa6cbzlbD21eV58qNyr+XzPCQXc/pygOAByg+0tXrUn7MduV8E"
    b"t4lvO3w2c2bH5qT1qbCfyvg8/Hs8lBsnbsRmhpa1+rQjEajFNoMUH/ZnIK20r1pWGc7qp3jR7Kvyz+IrFyUWQPGhyMZy8VR7venq"
    b"lq/5y40kIIdZxARUOeTlhF0SYVVYrsf0h3w+24SA7j8uPDhsu5XZQx842YnDd58LG6p95UXBRurlypSz2vv7StP+haKCHbhUzvPM"
    b"mnJP5bYzSkfTuyiIAFPQdPeondsbq0x8la1kTJpW/JwNTq3Vqj4pbpAWF8HefbS3o0cFHECd1d0R1BGzBXmMrk/dai+XBvty+Rfi"
    b"rZ070Lx+3F43Y75z8o3pW6a4cxOgM7MBmpcE34oyMkb13uI02C6PsV3SlPO+K8dP1Rq0y+YYVbtbVF9edqPjKgnXO2DlVvdd9quX"
    b"lyWmZ3on8AdjesDJu/79LE69sMIsNluh/WlHh+drFMed1zCnj5fSnpyyLN1bXf6b2FPpVPuz5Ybrnqg2Lyj8SH3d1mkNwVWjdu5a"
    b"U2P+8Xf4yiTHlZew0e+e82MiDYb6PPunTb83JObQpyTjwcpOtqV4OFOEbwehhGisxWgSGXMiPXWbyhV87K9SqCxZaADtKbKnHuTm"
    b"YNdkYQ1sv/dRm0VNQOowzxo/rC1J4FxjftIjafbpZ0W+EmO/UWtS6ZU5cci2zECkPuzSI8ybKGU9z0pInJQX1S6GiEa+cClb0p83"
    b"LrWEoWzt4XPG2aft4iCS+XVtetrhjX/DV//SHjzOg1/7RZ/u3VhwK6AwUJqbhn9WDDcgneMRY4FJKZ83TEXSmXIHIGDhuA48wRVL"
    b"da/sGAEh1pFzMVzCBPlFzDM3vxotrzZmRz5mkLVwkrpN+uzOYfg3IOSv0r2S0/QR0+Qc6clM0LlBj88cfqyq25xkLCRcdGbf0okc"
    b"kRHd7+LtZOHIzkD4IoPVYFVfrMDhqpddbtdyRbkS61gwR4tx3Npt5Nl02LgT/uTy026ho9+ppBa1hlhGleZXXHP7j8LNYTcyjqe5"
    b"xc7NQ6UxySoHeCQJ+tN6XiNG1QiSnb+CqRdWpa4MePGUVoEK0MWxDG68mvYEmxvI5cXTysG0fx7p8pZdApD5lri0uoJH4/6h+F4P"
    b"t3q9hHT4/nlcGfmuZoEN/ThmEx5sRDCm3dBSuaNEsVOF+/jq6EgVl+8Ixzf/7FSm5RLTkcI6SClOsvgu6r3Lj3bzDRdg8bIGL9TZ"
    b"mxlQ0LcLeE/wO+9vDHbLK0Ou+sCX+DFMm9SC8TJ601LvZrcWQBk7aBFDDqRt6lJulN77P0i4lfO8VqNuJisvrHqFnmbTQ/brHoSN"
    b"dYROY4NXfdBdKuTK9pPYKFB99ng74K6rnXOsxlA0OKfW9OIOx3wxMjJlUK8XFbBYdK+cU+2xz7aADZIp1Acmot8GcOemecsH2JBi"
    b"ctv/qZxJ6wipFzRJRsAGPG5mPcaprE8ciHQcjkxTdQXUwHzQ/sBO6Ay4upoQNy/fPq4T5E63iMVpjZgpKZ1IDKiemy2kSgylTRd6"
    b"w3PbZHQXEdD2/gc5t98EOFXbyRPQ0ndhvB5d6rnrodvT0aL+CtMXyxTtdeCu1O4WzWb4rjt4OncRweTZ9jDhJ5iY+ouLDkPBtkEM"
    b"NzN2A09m1JZ9dhuqVS1wvYH8S79g3Q5brselyAw149nnh6tiBs9l1Zh+hwJ2dl5yOC+PJZ6tLAJYrsvmiSxiZT8FxSku1LZyO+m5"
    b"BMN40++X8QCrxvUY4XQlZ2WqMragz7PSbf480pa0ko0BMqEgUZ465cn4eH8XHWC/a282ssBwh7tzSW85nMMi+scWWdUfCOLBRqC6"
    b"rq2awfRACn5unDBrphkfsdUvXTzw+wAitsS1LI+t0avdz8fkPRVnboGvvLO30+bupRCvd+1LE9K2d5k0TfZ4TpdynSLaVNNCw0/P"
    b"vaBipt3XfwdLWtqX4G9RJ2HQr53HcP8RKLWl8X0BxaVps4dFwU4Ojfr7x688Xeu17gs8DhE0G/UuldZmIbMC0S9/Nmxp8p2+k6LT"
    b"vkxMcuCW83tSslDnSVP4knKvm7BzzJwyi/ee52oUJWp7KA4iMRLvFC3lIV1S6+wwKv3WyvqA5Lk2a/Ya3YNTGGlj7Ms50jJgSojl"
    b"sncjWjqYTDt8sefaxOrUBy5VP+A2+2oZQ0zxLHvHGRluxdLArIir2vzBMl8cibH98pnjc4GtJ7Xpr391LNUV6OpfFrja9FFsv7jN"
    b"W/raiwdbxpjR6OIIHzX9MwlWUP5XaaMojGBlA4wK6JxnzcFdx+YOdQ6c8vNbvfbq7nLeTZudlM+OZlBCJgYiYf8wewGN0aJn9YLZ"
    b"pl5nDtO9t/3sef/v394L2jGH/lZ4Tu6/9O3A8V462fVjbiMt0jZAXpHnEEEx7gN2YH/1eACYk/lj1/pDZsp5DQmRIRLTx9H//nBg"
    b"xegwbZfsVZ9DCtrcN7kV3W7Lu9iSOGECl4d4DdiPZ9Mo6LqjZSgUU/DBDZpS41R5vOvwF2OcKeNpTNLN173P+JRjVsBsi9N7B9En"
    b"YMHGoCH+rPOjL8plTa3X7Av3DE1BsDUOc75dPue3ywh2uj3whHHIftLc4vxoAb73huFAVq9x/QiRPKtujN6oJY7vxKlbpz5Gcgu9"
    b"a8U47IzaSTB14NSO8M9vPIM4oq5OgAwOdqQ9EX5mjLjFy96Lk2dmef3GJ1qT5Xw87KeWkx4F89h5XlwfO9eyU4O2y8/S+07m9/pR"
    b"OkFplRgRa/rTq5ZGd6dJ9Adb8ba8pN9fhLK2gvzcH3lSeQmiBLn23v/j6UqWVVWC4LcYAoEQRDgwaCgCDoCMoijKAidQQUARFMXh"
    b"2995C+/ybA5Cd1dmVmVVtyRnfJ0OtbvZMrZf6YN4EVMFaWvNwyxynj4psgQQU5rK5NV5LjDO7PJch2YJ2ewbSrTSSjVG5Qcx2DGk"
    b"4pWW5u/Sj91uhPUd0+QnGrcDZL7d71Pns29stK6K7iuy+t1HI6CGXOfWUa4xW3KHtU9yaW6eS+nspmImAKP5Pe1J+NrvyWx56a0U"
    b"Iqomp1ysULNX64oE+84Pr3wu/ZoodvmjxQzPl6ICG5/mdZxRdhOdnj6vLoatL6vXcvjNyXYU3b/v8rgfFQ2xBe/7uZSyr3CS9xDF"
    b"P1jEn9gaefoEIykT0W50tTrBg4ue//DKzgCsvG7A6yTRvx8rSb9CyUjJApmVm1VZQLZbWmPzu7XK9n5BWHWzOcBcJSgGQXptwVuu"
    b"vH3Ak867WdXbJU9cgMP+/I5o46TM6nOtoSPSevw7V10vD179FQ69ijBnDmi9Msl0olh8hd6IgqRgut9Jk6cgYGLDGQEYXPPt8kho"
    b"qS+e6qiu2us2e43FgEtPcqJ00VYjOfa5WenSbQnxlkgW4y/z/RUqwpWNxxPw9qnCNWVpClsR6JJZyvipUyPcPy5roBodVg9hkxhr"
    b"hJJf2kLJOs2z1qF57txkDeKKXh+ORzu4Tbe3iaxN+uX3STaOoYU1XbxUIsmfvrKlt5tyUOCxupBAO7iEKHvTps4nDI7TS7Wy+LaP"
    b"XosrA4PjFkBkXSFx4wuZrD5h5uR83Wn5vTecObXKcMIE67s53XS+toNX7gHqmOHpf0P7r9WrXZ72g1ec31qml0VSx4OaPqFrT6bw"
    b"qTFb3MNJs1h4n6fVvs8qtqVCNSeewI+WYBNt5r2vTQblOrAGE5epL/qrCtWl7ouQeEt/QSUG+NqhWT79zLDMmPFqpXO2jaHFAYok"
    b"8zUPuitXhVmfffwxE0F7P+t7sHEaWx6TWlTB1svVxyTbSJ1+OntVvdMkaorZJry9pm6FD/WhW920tcZrz6hjDsPPTfvXh4+8FI/j"
    b"sVeZejc/xBumznkZ+gTVobVrb6GhjdvdYLl4Nsvz7MvmncPnrqYE1qyL+8E+i3b36Wl52r/XODCsTR2Sj3WeFURQWGWtBgCUD8Xm"
    b"ZG7+pYnL+AJe59Xmbfz0G4gxZnrYS4JPTTj50+I1y4V2+KfVpGub9C6+RfQw/9a3rLOdl8BrLDGPE20HpgAdnDsDJc2zmd8MqQof"
    b"H3D0VUx7AT+ln7XDGhY9yzEQuNuRdVR+eFoqhmE2pLV4kaLwZLcUy1uQaoLR7aiOL0t3HjaMzGsP2lR/9WGW88NieJ5XZkL2qta/"
    b"+ztAv+0EynpPxz6Ntpo9L4e/c9XIbkPxHq9fXQVjZuhUiOlXcD4/zMbZNRDnj/x99KknsxnIzN+89MIh0b0/LQvis9JBhLvfCKTR"
    b"IbeajEfPvVfB8GYkrOnSctEdrVA0owzh+0uoehTnVioMDX7l6eVCGN1lPhVPZ0sYaJURdushA8vPyUtNVFOkP8uRQanBpFP2OrEK"
    b"oVhe2tVoJipo60umzxGOJqzKiuqHyL55Mh1Wdj1x+Dr+MtIA3gXK68lHKS56AHXQOcQZUm9xAky2ib6W/l4tBYP+gFrUw+Gfdh8s"
    b"O4+dkm93zOBRd+78t41NmrgB4BviW1hYfbk57OZ4MaXGonnMICPFDeVnXO5CnbhqTZjRxS6vpuNWJPnlR9NiEMPVsClINMqzbNcP"
    b"SvPyqfHZYjNlROiiLvb2ejS4iRF2evyRzXvbMqqYYSwQqIe1OnbMuXf8Tp5GN2x6AX8oDH38JuntqU3bK7avTu/18BlMpCcd/go8"
    b"rEdmenarKkgLhRNhMNCwuu04lRmLWJ/9VYFWk/u4R1TkjQkEtywaW5UHsjhfkPEAWZvRa9KNEm30o5zNcHX5irgJiSTMEKMdJ5tp"
    b"NoB0mLFI/LhuHjvt4HvfAeFwscaSdZ2h88umYo0WL386bNzx5mAxuayTUnZZFCbYnwyWV4woZR2tuqWcZHpcxMwv3K6N99bl6aPN"
    b"emV7cTAvB/HqHIahY4GbyfLJvSRpxkh4/4VuD3flQTWfsOz3Y2UFmsvWeL8lzGw7LbZBOo83YfzphZ1jsK7Rh1eKFdy2finvn5Vf"
    b"YDqMluD5807NrSBt0ddwo8vCR+YjTTrovC3WsO91WLrtxrX2uvdHQ0rv8JuplJepeO8lZJ8/tKw8dkQLzabomgbZ5Ml2xMfFnbhs"
    b"SVzjKyrY/mKg1upfdl20pDYrf6EmNQOsCDwilDtEUXZXQQeC+IUA5xK2V1nbN5Pb+Tkg1pzS2ODlhWU3sh4pbH10uD/dQgs8tGVD"
    b"ODce1PHrDxtm7dE5dau/tjwxo8VpUmu0MvFyH8ORYBaqssd6MUg2vtkzr6J1tvFetJfOrQWbzrLWZZzPHGXcESs0uWNmdxIF7T2E"
    b"+d6QebrXJZmC9KuX1czkVfk2Pq/N42+t9sy+K1dYF12vttv8uV6qoVnG/U0ymwxULUoesXOacb0XUcMqvfLrA+WpZ79XS65HSGZu"
    b"c7sQyvEmCYtQn7u6q8kp2jXfpdZp9bFuub4hDW79U43p/rraC/VKY8i3bm6vq6HbNxY4JU/7i0FMJLtVwjXvm86m9umo7U22b1b8"
    b"CT/1L0MbqZ/Q8g3edkfxccesF037ljG77Ws89lvos1MOmWS0pgnpZ+2Ydy71oBHzZcKeULPq9rkcTCaNTmXUTxoLDTaA+vNI04G3"
    b"1alNjpqgLa0+I/J7uzVcsIUugM3xmxBMtyGi416nLi8Xqd6LmHZvVX20u+yhbr/mPyXi1CQcaGwIC7H/xE4mQeX+iSintiKr3fSI"
    b"i4nLD5CYhchn/n1wB8PU6EQpqFxfXtTq4Ol/gD+Z8FjY36PM27Wxd7c/f7t8dLfozjIZGfcvdflFdodBT8juSzJzhfxox5mbFZ6L"
    b"uFV6xIanmGAw8tHarNLEkRWpFk/i0SYGJM4Xq0l/y2F79IkHUFSPM23zeIt2nbF3+PsZg1SZ9eyK3wJfQvn3qJvJZwfum88fcqdB"
    b"tC5rSHIIR9cblI5hqjnygBpIzDDRamhLSqlZdscgUmzeP1aJRml74zTdj41pow30ycFjMKp1J03ziMKK0ts8jh83OAH071ypL3ys"
    b"+O1PJq54vPPtbbjy/jSB8Z14F+TJUQg58ywfNtAUtxcNcnJt7gken/ft6xShicEI2WcPi4gtbgZ2q/6stFJ2OQbNy3KQroeReQll"
    b"Bfg1RWX6R/JuNJ2faPd+9MluVbvU1VxA6NUJvNSnQCWvg9Y3L/qThpllFwxkbaZ6sXl5qXF3GKo8iNFXPDuZjbKEONHuvc71jh0a"
    b"e3vcGBXsQrG/PxNE6b7D5KIMjQbL3QIWEyLTHOZF7Ht/SzruX9PBvFHGMkwtcGWkLDZz6Nn0aGvTdbLBlWLude/I77oryVnOnGai"
    b"I3Wyj7FjHDCLZnlXat5RDmn/SmXIXBi1X8P1ouW3lBV1HSKAR+8O7K4yMyobUtW+6z7UBPPiiO+ztLmwDrL8ekg5kl9uC/++S9WF"
    b"L9YBvQveve4jAJPh3i0tz0P9wVbMdrI4jm8/u0CETJfB7N1eZMJolVXVg9LvXhEPYBREztf9zxdrZm9tcl3yqYUF2arfl2Q5Rbl1"
    b"XFvgJQtCl7eTJTM4iHivdR0+nLkFyApDZXBeE6Z+OYtA59ccn8/zjT9/DFfShLj5fbDqeNVh0HR8s+IctWqv7nfRpkyUmqyRXcjh"
    b"Wg3MK1f8fTrcfkPX3sYRfIlG97O6UIpK7wIa7MelW/UBaK92qsPBVd7a/5IJPLcf2xWS8Jnj/Jh3D/cS9RZfeBEtShC+eylTGZ91"
    b"4U+5vpmrjzaq5uWtFeCFTw4Nnr/yNXyP32ryHF+g+3acvisK+0nHa1u9knOc6ktWd/krVPxFDl/Z3phpNWwQx9PsRs7Nq0A89qY1"
    b"6dWGautd8UrT+DuqTe8I6h8iqcnoc4joPqn9aPHVhikYW9dEOqlzGjBunH35o53WfQtjTr+sdNqmqPzYbRORW4n5dOl3L4IOMl6Q"
    b"ZwODaSUcI6X9zSAPAI2SwUKFvfEtjJqDebmldzonh+8AHz4L6Lse2HigInT4pYFZp3745J/8eCkNNGXWCkaZMnz9PuATE3MCXc3N"
    b"8m2pY+YlRuliccYKMh5xS7XJAfw925SJp9cKS8ezRBhs3Ubw8p7MezV43zrgav3Z1sQNYA9Ox+/7Vng3fdpNDp2VbI4jW755yD/b"
    b"KLcNvvm0qKTFsfs4Pd2/0xOLYeO2GvVPb61uUlpTltibmBk7oc9fouy2VnW48SpX2LCJNBaCwyZRQR07udAalrKGGBLfTTk8H4/c"
    b"fTaurWjiRzkL5LSrHa+Cn809Pombp3k1u8q7NBKmEu8yAjkwQc53cGPXDEJuCeVAaS/CyKmNuba4WCQHZ9zYvyoBDv+xCosXHtsL"
    b"duRLp11le0SvO02u2PffDnTP9cdGrzHDUbZp2Hy95TOjB/1tTDy7FopXS5zdZeVtDXS01Lv1G5nymP/h1z0+vM8taIn0NPnotvnv"
    b"007WKI4NehrBNo/3LJl1tOZY25OV7N+Fl2MFOWInKPgLeFIajnWT3p6nfHs2ZS32PrvC+hK/bNEKOibGM6a/Kpa9c3E/uqCLBOid"
    b"U2b7JQud4chXS3Onfdz7Y/IdpZeeKjWTTQ2ZiPfFTx48FlvT47NVWL7VquoVfdrN02w0ac2Eeb/cL+cPgmLP2ptwJsXI3SG7lG3m"
    b"7257Ac5H69lbieKngOn7NYd1Ksys+gJlkOw9qoA3lYzv105xSw9/owrrVbmhh8Ru7CfELOm3Vgk8fybmpia2yoO8UtowGVVjQJI5"
    b"qif7Bu+otkbSZwPQxE4KXw/d+upr1wML3RmwqD8X8LK+Tu3p+vE1/Hq8fe1Q5P5r3iikG6/fxmOdGm07X+yZXMs129irfaY0fhZK"
    b"Yxlz9d3m23k8g3qfSZiMQK75eEJu+iFdedJNFl8bla0LNmLVuMPEWQ6x10eTpKGqMo1y3KUj5neEqdI1x5P8hE5nLGAJXfXVm2B6"
    b"B1ytDx+JTRky3tR2MFkotWXudtaDjVQa9m5m/cPWlDa2X0vjdcEWrKDjflymS8V9fGLsq7n13XGA1becuVZ/1QP+zAfBbBRAlzPY"
    b"TtodOSytkeVrxZJ7C1zd9psb8foQEOr2bfukD0VsfB1I9lHgGkAQnfBeEW1fAckrus4Hu17VuzzMBQmPF8zR73KfcTCvEL8a/ip8"
    b"Az3abY85ac7vhV6ZWu9fGLheyXVIo0AKuqGGXyTnvhqOB6dzPLofPtdeN412O3vr3l+jxM3I63Xe/qhhIKmdy/C4zxEu+Vaeb65W"
    b"tE0I/rV6oT24ryk1+7o/OMJ5iNXSxmC9iaVgaAobnPPASxVdtYqlmerT97NifxwzrNyG+rwkKHD89warJtEn5oNna1SUj8Niq67r"
    b"KABf97zFwAHRgfTqry6Md7+UPjz9nePxKYQY5A2CeAe80I91q7L0fO3T6eGuvIQsb2X0QFf4TlUwkJ3b/QYYw4XTnWdWcx7am0CN"
    b"HE6nq6SzUdIR+H966QMs+Xl5mPxApKwduE+jxwSr+/+3/rwHr2LXz93sS0k3c1RH9f2irGI9ZnS4U0vnisCVmpFH7UX+HcRMi8cx"
    b"/MvfnFXWzLTlK5s8oJncn+gbyqz17kyzwYPn9e+tOCrfC31xGv2duVMeTFKmvutXpEZzBr2hXjrsK2/O2nVbxzxDDvwi5F55Mxne"
    b"USgbPxPtOLJ27Pe0w68dz4CADdNYetXEygCI0mpUYarH01v/8UAHPwXiPpqW9Yjh4017Vm6tDdi6UC1D7/XXLTLc7O7nMi5NdkJP"
    b"oF6wcTOGMMeDV5456yYBSlj6QVR3axB5UK8J/aM4v760+DJHh9ZwA80b3V+tsU/xaGBvTfDoNCgVO2ZQ9ynx3o6/BCzcTVPPFILz"
    b"V19xUF6sN3N61GSMkqQ13/gI/wvdcB8o1a49gH1WT2fT13YDnauPJ/EfXVxroibodajyu5xUPbyGfqlJre7oFUjP3fJhnN5EqwNy"
    b"mqmwurh6cRuYQVllutgm5PFARts6NF+0uVrt+yoqdzu7lblvsKQ+JtayMnGo0yfxquLqNBIKlgeWw+Q3O+u8sia8ftC9j9W7/WkL"
    b"/GUod/4+QGpULaf8rVXA4G73lacO10LH1VBQ5/VTuCmo+DYD7t97dVCrHzabb1/j59/6leh2DxKMTPh9AV9osl/uHYrfuWoB/o2a"
    b"jMvKswvsoEiuF0dM6gwNWuMbORgIBYpw9LGe8v0pybqATCsLzAvSg9DfrzvZQaR8oaWW1gvyPrb3CEA0KsVkMw/mzyl13ZjDauj9"
    b"M0HM9Idyh64gOBzAzh97Wy6rfnQjgclosVrDzst9ruSlfvfNMVWSBsHCoGW/1ws36dAZ1L+jUnu4HKanxK9Q38F1GQ4dZ05Q/Pw6"
    b"Cy7EBT5n5cr6Xzqr0xeKl3qnpGBZdNyJWmnQQagrzKLW9m8eRyLfDVVXWOjtZs7ysZhiDRLtlgcvf3nHd+NDr9XoHOszbYUVG0lE"
    b"39g5F5Hn8tywF/dvCbwtVudfY+jecbIeZn2DUUBOFCttRpJPgAsPG/BblUAy9Oqx1pOVH3K7XWqBjRC9sAO992T0zf24nj0I/6C8"
    b"r6+w2O8EJFld4uBrji+D4VgA6+XPnjb3m1+KZISMvSX5vGv57DmmWLT8pKRx9qzfk2xxU6f4ZIUaxeA7Ax/+Xa97Tb0dZsC+H+I2"
    b"YLl9hJ1pTvUem8WI1h/d2blAD7bQClfJVrOovXScIaH28wfyZUNKMjd75R1nzO679T+1Vuf1Dy0inm9m1Jqel56J4T0kYSFub/re"
    b"Byui/dxIzNHrH1+Tk1fvXUqEOIPHsAx2IcDNWU3dreJKfi8MtqoSxe9ctSC0sNXT3U0uQ2CtY65yWoA7/W7EqOJ1iuHDX3ea7Hrm"
    b"Ay17vPhy1dazlfTuE54u/VHe6l5r9aLQN1BG2S+MssNr78u8r1Nb7/LSnHPNt/4o6M82mtP2SJy0EHeDNr7IeRoxV2lnDrFKkyOC"
    b"iB44VBu/Tq1oed2+Z3bnYM8J1femRgsVzD6qdeB7Ip8BbtKrbgNPIaivDeJX6CyWFdcLa5vVJPipRsjEBR6bLRZ8BPSBa9OuJmfh"
    b"jCNTcbLVVqNguekMfcFo+PRuQBnvXki+LkoKueX9SjUKp2xV4J0kWvN+69BM94th/rLq89RjEW4S1Wpu2emPfg7VLga9WtdT76Jg"
    b"x/q3NAK0otDIUNGjXC51DfHvr5BundnV53pMtymbTXarAwByV2ipPNm0iQAiu8w2UbEqy/BwWjfPeSM+hfxwS4xrHWXz3oK/zd74"
    b"FgLmV9899FFwk28DWi40ig9KQFqv7NCjdaPX1/mz3VmRVI5Ecvnra+q6z8EPiv0T9DlyN8R85a+UbhtAueVj38YQM72WuXVbH9fh"
    b"QrWO498NAaMnMxs23SWi3f+2xbNOXCYl/t17N0oDk/AoMjsOlVvjivV81/N3xd6Wuu0z4mFWQPuLaVFulhGOYp7f2oHWOm9c6r8I"
    b"zBwitSfsm8fw73eQ9Z9Ln5t8JiMbKnNRf7AiVOjT7Vcj6Y20rPTlZcRr/YWuajB+Hw4ATrWNyQdctq0O11Eu0STf79Aq2OT4Il0t"
    b"+9R1W918JHW04FKu95kisKgOy4NP8vMxES5hkbJLBt/xYTjb8PQawDu3PX/p9uIOQYnfATY6GflzT6RHeyM9g9f2BDl/6nNMHjJ5"
    b"clheq9H7tczMAvJMePK9foz7q9/ZEPpED69+nYSk969+FdUuR198TliPWwbu3+81eJosI96qHFfEhELDWM4mA/Xmd0VUaquVPINn"
    b"0VWGhYM9UpsQFEyjEd66nGVg1UVU+7I2hydS7QOOId2MUU0PlJ+PKYvUhaZhJmYR51rvZE7GKqJzs0d91H0bqKqVdZxo9wdLHm3H"
    b"V7acDcdPsc3DOEjBs3V2OF2jS76JNl1HR5CDEFVLX4/ujXYX1SY+23jG8Pj6V5WLGaDkLiq0oJ7pvjOUoLbyPLql4yT87KSgWj2C"
    b"zxcmWirEvbv3p3hD3og3rP7RzCbhQocu1bs8ZgFMn8zyu/Ysha2DT3+yyVWwnwJTeRSG3DF/bQ5696Cqxx5g1P9O+bSRkp94jFe2"
    b"HiXpGicH+0YE9uLLAWptKTbjTpVrm8UG9GhquleppOpnGelVh0OO6tAXwHoUsEtW+mYnZK4CWsF3JDRtmT8tbFvfGN1G16V8vDpR"
    b"M35uriWmqOpyz8Ta4LzLaceqTTLCsnYfFyKru+/es3xu/MUOX+m4+6479SHTz6Kr+26QvQml1K/W2FzzAAvUaNSUeh7zyzEBVYTQ"
    b"u4PFrbU3UsuYKX8KBz80ryVo9UjziQk3wdckbZaAenSuZJ1sjzZvf0q92UjHm0k4eEPZe6Al5VdlPLl2WwahjwhmAzYqLWagbqU1"
    b"nR6OPxsOmiVjuIotN+L04e0Gl8UoVTQlG/fobY+bV6/O4Dj7RGJbDaCj3Hn2psvt42Y9tmqzxVAWtDyH1CsebLB5aO3LZV67waat"
    b"2cWOP5a2HH6qEF3p1y+8eXDiphhgVanRtgaWAflbvV2mFpaFga/rXNgjT5Kou0Qjk/9+obyfqq4NgXjzOjDKYlNt5L0If+lr2X+d"
    b"l2g7OVIHcbVL2GlW3RbECZf93eT3KPezh5PqlKO2kcFeldGl8qfiIKU2IuSlcCh2Rab0qwC6WlXv5awfdSVwSPK8/hboOXVg2Ax5"
    b"iTGnMVA3pdPjaKskh1WYzE44ZWub8h/Vpa7Qzy6QvhAiqtwBVDQZD27O/sgQO7trt8OUJMZmt4R7mhgKkn41j7drX51IfRt29tbm"
    b"vX9QE5K/N0v+4ig1ztoCcGWvjkRu/rcmmP7UiIEdYL39+fKTcpXOANzeBHGe3mR4ftIe3D2gp1d4wDelKZMPj+Gx1C5ycIxd/cHp"
    b"uLgPiAYZWcW4RC+ca+M2y+8TAkXZ5jLoqZku+jxC3Xa1AFxhJvUQ+sj0XwegHbIX+KV96ndz+gLTx2e1SuaNQ0L042Q4qf0BcLsj"
    b"6QNAW2zRbKDOGLx1vwPTJfGuaFwFM/lRLZwA/gj1WFBpyAY5aTqfnOzBVFodVmtP7oj/LqVy+vVO5XrE3H7wlptC5VhjXJt/m5S1"
    b"UC5mywjqBmUzy0+iglXH0gh990enFgOPKy7WWVhtbeq2XF2vu/nIbyzs4QCNK7peiRLa0Kec/Dj//ZPfWm3MwXRt3QilBPdms3sF"
    b"z0VKrpUxu5bg9279OnYo6BIki/UikI3bXRs93OLzUZqGqzWvd+HjtRae322ekNOVHAJKmjXkaiURN+rziNxO9da2NflNx66qOiZW"
    b"qamT9YFdegren6aIfujDUBXjjtad24OsEnYuQsna0s44jZLRJWe7NlIvI48mt4YX0jPy5KSfBIF52rszWveXwu5+z5fJQxuJwvrY"
    b"+W32Ub/7qZptSimdVZBeb/sY+X0U2F1D8fDETPdKyOzMkn37Y8qJHp74m5HIwey7IuuN5FHLX8/8+YFRZ3mpzrgdWf0Qjefh8Zxq"
    b"UCBst43dX5QGfvIA3wgBf2Fm8ri6S4xbG+g4e8mh0Olyal6q7X49VQQBiJvb2LqFWLmJPVXr/slLi02Ul+YxxFUCBfl4ntpr5qPy"
    b"YeSV172FP2BtxW6fYiZ/0+mvLrycc/T6EFuNGSLWMLSqzc9CTH8FoDyqTCMlg17VbiUf56C7/BbQyTi1mp8zpIKmN3D2mkA+CMav"
    b"JmiNuBpXT8vL3bVfQ5WzQi5RqYXu0lrH+7Hb57ejFGJalTdX5YApAds9ya8qOV0j/N/esJGEILVhy/GxCwqu6HpC8u7wkLaWO22h"
    b"u5g1+tOJ1c8bj5RJcVhUjadUYwG+MqFjnjlw8pXGaeQH+PwE7V23unMYl/7CKQTlT7fc96I30cs/f8TTKw3v0R3UE7yRTI1w0A5f"
    b"DjCJKSVtoLdAaNAyf+zVL/I7jt1wRupEZdMukHhfRhlp965U/Hsa/3agQdMPr9lS1ud7+oVQrU1ptPuYM9Fse96tZ26G0AXWWHTr"
    b"fyL57sAXcl7lu5vDMLw03Maz7snXuLB2AxEZTA3sFk1ZJD+Hud3JFDkFJLmkV/q/CurQCI82toJnxLHEXa8rpfwaUaPRGujzJx96"
    b"IhvjFDdnm9I0GEyHcWkMfF4rzMAzZL+i0VpaGzW6vfcmGhWP/jm/Gsek2e7dk/W8hp0UrrG7vmudX4qkJUVz0F2UGoBQ8fJ5/lgM"
    b"uOC8GC+FZuHS7EQfAjSD9haCyUEDvfq+LAKxtAoK2JBnm0qRbvXqa/K2L+a1y3aFeiN86S313OiOW0eOjkfC5Y8o/IpK0UaAzmmO"
    b"IQ2nBIe0n+BvNaDT0Z5JKyv+PakLs9FBUfhrNB+70+MW8T8zd3vF35Pg/4EhHgi2GpV8V3SxstsmCxvFLjskqub32KUjbcOn/V/3"
    b"ywlZLJLpcjeMunNg+ET112qb68RpzNpXzeFeKjV0rWrJejf7a86XodnEkHuZumgW9r3S6W8+XQmpArv1MvrWcHsRhS1Tmm0cVJ9B"
    b"HQPtYRmR/LKcYJxC7a0y1B+HR9ECVvpAm5xOwxfSD4wDWqm56Gc28kvw8tLoImIplORN79bY16bz9WMKCuCzhnuO9ggPLRJOJsdg"
    b"ibRHXTCuHo87vDbcpsx69OtUmnUP63NT9QSWD5l2PkWiFbDu3TbvOQ0QILgN6eQIx2G1wXtZIzRun0ufldA23eoOzJqDR+dbBGl1"
    b"8GS0NtFggO6tVyndycXRRxetANg3W2vvV786PfkFw03X2PI86FfQRmZ/GOHMRRQPToAHOPp0Vktbi4PFZQPqhN0MsceUPPsM2tgZ"
    b"k3krHXYG3ZsachegWtkM2zAO10/lgRG4ZD9ekZFxTTu/yUVp8Ug5Uor6H3ix1HYZtVp/+x6fusvlamCE27WoNIygXD02RKLiihjS"
    b"vrLcuCGlyrBN+nX3HcMRC1XGw0JI3AItN8cBC7xGq+OtN24Nxlz/+2+s5IJPjbWi3va9SLNqUjRbwifLmJLJHhrGIIrupSHBNipo"
    b"TkOjE9mJq4AlusU9ug7SqzZERzUvg7xq2ghVXHA0blRE0pdh86MTl9VadZN/994vWvRSHnBO8nBZuvsTrzZnKktbvRh40tp2Rkz5"
    b"emI+3f3Wd8OzM3KtzRbT3rW2HbhLjU9ZuHeqR/ZBlf7kuWQKHayvDM7Eo/xqgdUA2v3R2fa6uvul9L1F9orj7LN7zVYfwsRvUK0X"
    b"XuJ0YbUktAhvjhPM5zHhDxQMfJ74geUrZ7oWCCcc8ZNTKTBJbYH0K/f+ftEpAU/nioYE29c23+UxPnzHg/7hdfh31dba7xF/iLt5"
    b"NQZgB9IqAaZS1FJ80ZLBXkaBBtzDCiR1Eo3hb49Bvb4Mmh9kScAb9fT3scG1fyCHDgiX+gH80QsZSAm9VXJLULDAE6/aAxs/aKTR"
    b"+YSkwtb9GUfCikzdFow2TSTVmD74Qix3PxpHV2/OhnvA2DBv7gBb92X6BZ90l/aosyFWK/jB20K3xZ/WBDWByiTVMfcvDA2sQT4M"
    b"lUL/ZaSvR7Y1GJCaxVvA5J6X7gcvYhiBnJUm1jiWr/U1kp6mNGPVhqF4C3TajlrubZnqnYeJdaQO62d/KwYiSP/41NNjN/w6pjHs"
    b"F40TeHCr1WKld37Wji0Qb9IbiUsC3lrT5nLAzeN5aChzf5BF8Bil11zjyJy/Ec2C63dfNi4ywceTQZmBa7PN6+C7u/OnxXwKQqPZ"
    b"i06ftoYlO0QHqCqrIXGVoGXA/avhD+Hqta8gcpYnj3Va7/Ru/iI6LXAEblyu48k6b0LiRu+PsddlrSmtfHXbDJBYK4wOVaK2Q/9P"
    b"2nWGHbcoqE25RQY1nkNnynipqc1qhk3g7eZnXC57xDipnK73A5K+G41bXnNnOj6dgyQ/sUt75Po0kYHKJ03uLhXD53VYGN6wRRG0"
    b"RVWbacezztKf5BCTnZ31UP1uviBYjPpPvFtpmF3k0nQGxa+NfHsbndr4vAhrvU50WLXmt4xgW+ur4Z4H+8erM7hYr/NI0e45n19s"
    b"T845LKsMwDqhLE+VwOvOmkEXEKNx95u315UG+Ngf8umuv1K7G9TK+D081n9D/eZSr/Q1cUzak+FXj3dKgi7YAqaez1U+92saBMaY"
    b"MJlI+l7pe/MRvuL2NXThMPNNVYzdR1LZovgMvbVm04Y8P8NN7k9Xwzsy8tbMCshrhxGk/Wyjz3EtiTv5d7nENavfIJZ+rT2JL6a+"
    b"Ce8f9Dg3MF+8n57eKoduHWBfGq2e95qrPjeRtWrH4XcQl0pR8Drw8aVZLlaXcly6uU4rvDWOb4T/e7mP87sel2cXh9mCAGdiGb2q"
    b"wP62L15r+HHqD9nntBdSjf41u80WeWopRL/2qlnDRa36J/R0jkzE6mjYkOS1d7mIEKqIcnszPD6oNDpVF1TG3sMtvW7P4R+RhqWP"
    b"/Y0P5ti5vpXrlC9nMzo7TJaruIefz533o8WeHylNE4OxrBXv6aouIkqrHmEylMQCPeFjaXj4GDxa27AMddm97kO69cgfsfdiqvvd"
    b"qppaPz97O3o6JHaNLeysE0vYWGInV2xEA/8ykL/vbXomtpIS++lJU5bBuG613kDFQKRrDxtcV4+vWZjqRN7hrEchp+BQHG/GtTM3"
    b"FjOBPU5KLzWGg/3vUZ2405pVGYzUrlHlnBiDHGZhcO/uvT9+2kKBZWt1uUCIMWHFFz4vw2EnNqjFQ6vT8G3lo5QvDGdC+QrgNFUK"
    b"y2RMgJt6kWTibF2aURaw6zjRv+ubvjOno5bKrr5siOAVnzWPEXy4mhWx0nsRuNm7B2E89PHJ9KKKia4cTlF/O7dIBq/j4++01ZJx"
    b"dBqUpfMTnNdBIxLhdyS/2p384YQ9Vz1/SONnsGzl/+dP8Xg/kONLL08pfqa96o6/zTvXVOo1q0+6V51NfZBj6FHry3fk9Tvamtuq"
    b"+NY2Co+hjXg3e/LA0tf6qxtQniPq7AbPhh8CL16qMh5Pvj8U7kfEC25e3aOtkcfRFlavr13pBmIVPKbz63KzGYWNkKTL1bNDhGBG"
    b"uWll+m0NNe2srv0Fyvo54ENTF5f/uGsVK5JWVdi/S8/cVrq9Qv52kBT+PWofIvWxEG17CNCH0Hh3tnjcnoVXaXsIurtQ954RMK3A"
    b"SOx9sKCT4nFjWdOoeJKmFX5KbGVCd5oPIPPMXI11gPIl1lQGBfYh4wVxgi9iad7/AX42ylxrhKw+sDZ3gA8rzLnR6hPPUJETX2y0"
    b"pTCALo2najMC2oozZy5RaV9awIM5rNRmzJW5mYRgGRfqWshn66g+4JL/ybNBm945zNGsv+b26kc5Q/0CB/GQWkD6/bTKj3NmBgL3"
    b"1bLRj1QuscaOA+VyIzhM8rldv9WxzQzdJjuS2sUYMxVEA8TgZyny6i87qIFIU89dwG3Cj5B+ecTxoU52Nf9XE+nNNvrsj4m4VHlg"
    b"VfmSvKyVlFozq7aeXv5RAeSR4vkk9Y+5zSXpha0R7QmjSsrEs1fld5MfTCsOUjkL0jRv1pSLDI7bh3qzTF5fsN83qUp4OF5+yYQd"
    b"T9efkZkQt0+lfYWQ2zNDqLaTPdWSdGCd21/YTNL0vKXO+/Zf/A0+iEHR60TqX/TI4u055IXX2VL7ygMA/vRmTytIXGj0je0aO6h0"
    b"Z5FG/j7gdQIeSnXLv0FyEyljrMlnCnr63IH9pyKXIh/FyrXzlFrP5XFq3I5/PL1Wv/ZLIQakU+tkJWWZ5VlNUaANl6vl5zojlN6M"
    b"5Y11NkohouDOtv9rSZGeO9epNrZ8ZUNwpc36yyyHrFJUqDwNUEkXbly5+5ZQUmmIpFbVcfaizoQvH76zWGQctAPOIaNaLVV7wLTV"
    b"dT23tcP8IZYvRsUIKX91+1nr/9JZQS8Qg353661UrtIZ1FLWFEvK6W6S56UtjFy7XCrFhJsX732m3R2tjqjXLxKdJBha1HSRBXfb"
    b"UpfDHaQ7JbW3egBx2Fvsyg1k34G6Rvyq09HvrR6+gO03X9W+EATpzJ4BGnXV2uicpeihUZ7V+KPzKFlju/oZVk73FSZrqkrjdk8x"
    b"aqBMNKS+dOCRhdxiW6vKPlJitzhl1MUBTuaVTRUUXwSD36PMw/zwnZ4xbxVspIPtfFapCy0Np2j4Pe4vHGV/agPH5mp9PRuvIoeJ"
    b"BVE2PnP+sxo+b8Aqzf3cwDfQMj4rtd3Sia+dUjPgxNDIHzP/+RkZiviridj81fPY5e4jzL5Jutg9AeDeavTyrsCWqmRh3u4GIWQL"
    b"G2gQMVm1k5It0WD0RUGNvakG2J7MS1c44f+2Ukbd442rctitPP4jX6xDE9PkdSSR36Q9mSRbUvVkX+7GXmCj8ZBeTjGQjUIFWq0W"
    b"yBMKT3U+zZnti2vl2Gm6R+uqeq8+9RkmojvwPjBg/QvgZABdL6r2AGCq1mrpLreT8VXSOVWr9fsvsiPX3fvGdKRbf1cfk6LXaN8n"
    b"m0vjTHl7TV5SBDBmq+/5edbyCuvc2NW2ldYLzj12XDJd//oaclX7WTzoFzpyydF8N5WLQwIoz3HpDAvdhuxua9JPyulVyntgm6zi"
    b"J+UVfp4rAIkSvHY3DeZlDqzX58nvp4PPYF0T3+dVQDIwX43J3ZA8XRfHxm2SpN9DjiAn1DJteiaO2Aj1XLFSXfCvd92SuzPY+uXZ"
    b"xeUffjF++0wXNQ5Q/+CIlzqhg59QKtnNJTfMQYJwzdqLy7TjegAP0Qaw/YrCRjd7lqBKYHB5tFSp5MIj0oRl5dW+Wu+HxJfPjrke"
    b"PlEgvf8K6/wuPKaZC7SvIV0yv8KlNBB1YyFMbd+TneQZi83GgviSy6gy3ExPNcsWwV3doc/8VpF8LJOW5aYEbT1HRvvQCKaYClCJ"
    b"AOW939OO/2BYBeV/gG9Y193leaUoAD5P0lX/BUrXv2OJVmThqktG0upyo7f36fRGO4kE0dMM1UrJudjNSNrc2sPbJ/gKhBWMDE0V"
    b"lsJhSoWgMXosqLr5qKM98RYu/l1hNxPq9Inr1lbGvvQZ3VbYYcqavdGESU0lM890t5mB1rLyRln0Lyg1xO6Aq+Rit3mzwsh736Py"
    b"s0pUmXIB1u5zkXwsJiHyenPoxrncxXo0jZ80/atftV9Ntmif4s+Zfq0/VD7ePzlLHwO3RvHdJ8QfiLoraTCkG/PWsziS6ccUXkXm"
    b"zmTEBrxeH3m0qNt+s6uXUnaqGVNxHgt1atCqbaDSjrJX6iznfk66cZASA0HR8S4mmKMeoAzKuxYiMeYq9qjZDRIHzXGyTp+6Q9zx"
    b"iNFW+UF9Qll7SZ26VEd/TNjBYl8bUtF6P9WZcmQZLdICzwPS4qpEl38Se+EnUJ0NtNONw0yurIKU/Va3Eh56025fXSWYu4fiezR6"
    b"VpLDsxIcNk2RdJNGaXAb3Jz2/440QBkf79UHmHl5/qd9763S4vj4djTMRPYrKav04nojlH5S7vLZTSgK95beacC99WDP1Xovubdc"
    b"kLfvLA73ZHqgnzdko9345dHrgL0OmkmNY8b0FuT24NBz9oVDZXB00MOKIKud2bgRUCtdy4xaLEHh+jvGfzX8B46HkV77/MmNE02S"
    b"WYbvcOnJyIbrrb9WmPvXEQYlTr1WBtPNaW5cArhZo5no1V7/8XEsaJrNmrix5zhaPosl1y2RmBsOMtLkoKGt15357v6T3SefAHp9"
    b"Z0+3+rW7Wz0Dq7kYcVL6rpzHhIkk/GrTfg+o0qQe7uJ1bZpAjf2Ug+aPWdcVOqU3V380S/XDlBk8N3T38O05f1H6Bk14cZBN09PE"
    b"pa+/hCrpPfLKTrnDpQ10jLbbAUmlRhuaVJnjAg7roD27+0Cq2Butnrf09N0h/E5psBAVl5tSHNqygNeYrs4b6zonRsXk+CfdRCz4"
    b"YE1iFmEbYZCi4E/0nB5Z2r8TvU9v84ek55UnbRFutt+fearlOOtk8IyPvmTeOy3J1Q+f3rieO+9IgY5jYfXqzo6DTVIbGsN5XR83"
    b"vzfjj9cd4fzYt4vVsSSiedptj39TO0qs69EJlq+ArG53umDvdlboW319sol3Dzu+VpK2vRFzdk8EA69qgBvOqJ0/i3rikWZWlMNe"
    b"xVzyyHZRd9vAHRgPwRPYnqO8AjeNie4TnYW2/Xmk7Wn/EwgmqKwoozFe3i4A+jVbkNlptQQdb44ydmlrSE287LpTS75dtVn5Cd2G"
    b"i2tRbJ7fxiHYmr6t2rsaPeuc06rJlnf2CVL6Vn4wnIbLbxuVn+PHiWpleynY0oPLjHlp7I13ShRd+hQKT7WtgNVDIt4Bjy6mxWV9"
    b"XW9/I+Ub1MNlAsvhLuN6U3CBlBmG4+Q/+S/ulT8AOhbOvX5+59Z6ObhwBfHbgTmQ1Wx23q9PzovH5D2aP6ZKL1A5er2tXxaLHrQb"
    b"PuPtaWOvN2g2wR3/boT9QaU+b8yfBEG7p7Kdcl3zQ78MwQkksDydqHJnP6lO6pFd8Rbyt/nbFn2nfr8cK+CioG6PV7WvMtWubZOY"
    b"PDRXKzV4H+nQVzxItw6k2R6Vs6IBmOmk02uFvtlZIi8fWt3k3NJcgJjzLAXSh3uVY/ZMua9+C36++dZnv2k4nexbXu70JeWdquh2"
    b"X95OGrZtBPd+Ra0go1KX+oOd56Owd+jn8yAVpy7wCSR2wUccTexvIlfGw+ClIAhZ9HbpVtjE1sXn+hy2lqnNbJ0s38btl0yALmYJ"
    b"JyQXMfsr7pv2lKezhg7x6LBCjUHKiNBX573Zdz7HF8+zu2W8MEEK8ZwmacPmMCGlKPHlNA57uN17QLNvHweLlVZNGQkTm7xNCyNW"
    b"+Dl+Ulwju49j61Fn4n6qaUsVHosCmCGb4Lg5BKdXB60h9fLMKQXGd+ax7S5/4E5dbGtVNsZwjW9ae70FzKsjx1lVMHwBvJuj3nB5"
    b"Yv3d3b76UnW8+s2R7nWQXTuuDkKBPiOkccbK/PnwHU81B/6/UbP6oZo1tOIP2kd1xmVc+zCsaX+ov2zOWz7e18AX0KLd/d9HTZR6"
    b"ENzr264otnCVHwWL28kZ6VZ//1ONdJ6zRrT9g9TAoethfczSSXXHHYL1Ek/pV5q1KkvhuGQpf3UGukt/bgM0eEgZdjKMK60M/Wz0"
    b"8qIYjjudri5l0VAoEeiLu48ODF0fNvvodEj9RA9W7h4OLdu+Ksf+WlxJ3VlTP8+6tf40HO2nYqMEUyN/f1G6tMtA20/psC0zk2d1"
    b"QP3plPWgGVd4/N66ghODmAwrYHDo6/G2VGsg5Uf0nVSlfjTv/jJny9mmrEncE9nGJ0OVH6XNnCxYR45Nu5qwpy5HDJ1KRMW3Llee"
    b"gJXqxXGahzNNEoyYX5ldNmdn3MhfsBo4dsXtqWwG6wantNhOqGrUeN6xssmPB0olOjqsYLH9aN9qCIptNa1fELM94gxw/8teNRd+"
    b"sR67XlaLITn0p3+hHLq/N4tVeTCZXvvEY8owf9jijO1+2BOphjY0wfqqPZ5UGjRJM8noufspEVBRFRmpHZKxy30qXfZDGqZ9rImg"
    b"/C5f5p2Z3X34p1nA3t/PDAqnld3pucOxC7imXvkNIZNAm4aH+ZyuVA17nMeshbHlMX2BadYzh3OUfE4fv3xg2yaIe9Y8Z2VWsT6J"
    b"7NYKJfhTUpj/PNEYIp7UUswKR9z7YzUUfT/M5WBZ7qwOHe+1bf2FYQU6Zyra1u6QOlGPZmqJgyclQajoLbhTH4qG/Av/TUWUZ22z"
    b"MSalcrCoYYmz04HmwNy8SBeciNE4OIDP+ISYs9jpL3erQ5iWB67vpTZar/NNve6eGKWLUl2d7+CLJJEsNnQQqJeyzrf8pkr20gqC"
    b"31C/YW1KutkzAYfCa15djZZmKyq5+Wbi1XW0i8LYKu+8XzlxmaNar9OqkU5gz16zZC6l60pS4SvJ53Iu4UeHqVTq0SLFXpx5nQKb"
    b"5xPoEqsukb2Jxz/A/4LBctW6tBqCIjQ3R+OzD4JaabnGLQLcjP3xeVvUakT+Gh9b1tbWCWsQ9t7cZyXO3dFpM5U87a6qGfH52tJ5"
    b"CEsg8iyLHfHlz97+Guh3nst/a1Vd4tyWPjU3sjyGtTQr96np3pGEm9yJrh1ue9teqIE2J/Uq/elJeDJYO8OOlFxoyY0R6DIsMuFS"
    b"X+dJ6LkBsQqxXU8PG5rUhnDyy7XlDi7/bk3uZqvyYlgTKqTKUe2Z+N7M/aE4dd3BIBugkC2uu6rJf9b/Z7FijJMbo2KqvHN5lM+4"
    b"qMJp+CHZX3pcnV5Qk2x0aFBFbMzu0lQkkUnQwMpMLfmNZ6DUnFezrXH8HhsKQu9GMy2cxftNsHTS4M6hIVmyqm4fOZ8yDb6AeqIu"
    b"vz6B8MI9Ex/njvyq912bU+nZfAoZj6rrC2KbAuYbZW57SRbKxR360RgeLcm7fu/stFbJqZktgHz26OqCSp7Hs0gJR9W2V/FwraBf"
    b"23VYBFtsJcRmdwth/WUMwk6z1R22r/hWO5MPdEcLwBmTZpi3HJDb8yuafcdEY/5LkdguPhzIVt5/0Lf52r3rwvJRpy51QbSNByyW"
    b"8FHntqPoyfhK3PbhbrQsNf8j6sp2leWW4LMY0aCGRBwQAzgjKoMgIMOFIoOAIiIKAg7PfvZ/4XceYMfNoldXVXdXQ3KtCmrT4Wf1"
    b"eAz99Lj8ujX2ipGLeAihY6jFdYOcH5YMSdzZ8wz4N0VSWmEy6yEwslLHq/FcWTjH0lHevNf1p31Luolz5Xnz2nkT+XPWo4DzqFlq"
    b"JZ8OjZfKAJaywHoa1OeQ8MCpsmrd8ctEgSO/BMTHKsZfl8B9A2Y/dsuvJ22ujjz3/XKFDaScfoFUoICd+Z8iaJ/5jTxWxOQM3Llr"
    b"JfZmBPFqmscUBBaqTcVXQ1eDRTJZaF5aHXyBgBsAehYs2ZZOTNUtqjQEqLc5/rbh/DHNvGkPSzXmspQa03LCHPqQC0w/90Z8ZmW6"
    b"XxJVUdBRRuhWzY1AbBS2uEI3dVRzs7l8vvs+mgKDqYGovR432uLH0SIc2GXSP1Y+32YUCp/xz62Jo4eY5Tb7jo8yJFBCue2d3+Tn"
    b"+X+zDMqFHRVirr4wsso9qOn11nsuh8eWZ7YGrTdId69osy7a+lXHT0+qsRV0/EPVHnbQP3d35LB6rZO6A01/pUdwMXiWo71qNh2+"
    b"wyrZEqvGC3QyHYxvFbhJ04s5O0le5XomGtcqscySuoX06dblEJLBstvImYPqjpujB8OJtZbtjW+dk4CXdx9O3SetEL59Kosfu02y"
    b"+ipnN09b6W5KZgoPqQ+lBq1vVNC1019MPjxblp9WchxusjF7+eznOucCmdBZDT5wLNsdG/bOGr7udq/9+xL1xi09KD2uTz9qQDnW"
    b"U25h+pPdUnU4928m+TjD8unWxHcHfDhPtQ8BJtH6M6p1/OrttlbsenYMb9ECetKjk0KF1sN3Zm2lMxLGqO1pXnv3Ge1BW0DA5WO/"
    b"7QargTFIFbqG8Ij7u1eDq+1uds/hX9b7KP6Aa41rRf0s1+N1bW1LLSY5io8ZA72I4OmOQm2E5m2tfmpefXTEb7uO21QGznrJFqPg"
    b"SFwfoq2ZpjWznKIV7W/F1ry4ib//oXDHLJNGcHmZ4H21X9YSAk0UQ4wPwuGMy3tKyMyGbF/cgVha4SVAwGdHWGks0mWwjo1Fm9al"
    b"OOncu2GyT3vubfGCVkV9+iJv3NfdEkuCFODNL92i8W19A/7YbSx+FwPgCnri3FKSSSfXzHIluu8Gd0QPyhPpRcTw61wvjIfxNL+N"
    b"ZjCSU5NYUiNw9a0tF4UETMcy15357DtKX4vq3AFUluxLGv+bpCObQqh5uQvQBNYR66XKiQG5hdBfdnanYV/wl8EBVCh5zbTueL6f"
    b"DUjEUNV+N2Xm8KMAJj1rIdl7O6GhNua7sH2Jh0Gl2TYuC98Czf54ip6Wv7lbO7krQQcBuktHOVTC+nhgWt1AmEnGtx0V+tgVSGIN"
    b"351ewtfVoS/E7b6xMz+C5aqyr65SabbvltTV5j2/vKdYbYaIWjyePSNwWFrVCqKr27tfYiqKO9Pd4H6XrxI9pCwOj9VnHZKbLcW6"
    b"VrKBqZiA4CL82GiEpWHl0TjRfDwL9zxToHq+qccdL+gfV+uOGt3Utf+EMZ/kuSH3eWrZcOv0jhc5/LcVMcnGGFE9AA3kIX+Y2ruw"
    b"jY72arM1shUJrXTYZU6GyV43E+4zec/wYOGIxdg+9TtUv7qlBhVAmFWv0B4kZWcaZOroCTZql8NzWr3vC7wLUNvN69cqYyhuPvca"
    b"s/lAdhVoHuJe6dWG6/T5PB9GYmts3hgbVMelLWolBVhz16+SafSmpc8giQPC+GOqXSnve/6kvhvl3YexEocX8TaSZofvGrvl3m76"
    b"27BytrIT5K8WRXx9mROucbo0Q2kclBPwxU3WhxhEWPS69mCXXmUrqsjGqAflyxQVd61vaHkq1nL3VXpgVSfJXVr21kdv4zbGmDqs"
    b"+wIqG4OErfxqt43TuuMNHh5X5potF6iFJYs41d/g11hddsPqFHNooLfZ5ofzhG6MzQzu8iBQ769BKWl4E5TvHc5Gj/7DsAI/G3b5"
    b"FTfTISZpMZJh6n5UM1Em/vHAWuswn/DR7BELooGPAow8BXfzdh1P/duGmI7Qp3eJb7d7iaazfZ07vbaznpBKw3YP1KHmTE5LXX5w"
    b"6cNz1hzhgGVWKRtikaK90eIP1ZIvrrH8cXbqElJSRRd9emMTwaVIay9+cCfa0XUbJPtxJleOvXMIAiuIv06R7ZPoY4KwuYyqdYM1"
    b"5TNoAF+Ta1+VQkmZsxTH1xX47tNfjbkZPdj4jla38U+gwtxtU1uwSWw/wFl0NzKhAa1NODtOxmVeUTZlW1TA+G6QZj1aps2RE3m7"
    b"dbAhxqrdOU3ceF7J4ANf4Sddb+2KY0p4pqXlVADTMy325sKiQOjqb97ijNSe52zY1qHxd7m5hGGX2voi5Afq9xvF2VG9lXDUP1F5"
    b"9TR/Nb6cfxOb4ySwya7Yez9fCr+yzxUFk+o9IoBefus1tJdpf6/OzUqy58vfb/GbpGvdwgHBnu1uiwUOwJxv11r126511urMcJNm"
    b"jlaNq1X12dv1PkdgmxJD+rq8/jGu2jZaKNN++zSQkzyXhW1ho8KtNyknqpMx61Edfh37114VyZQfDxT1amtHTqMadRKWdWi+ESs9"
    b"tjE4ohc86UZdB4u6swHUA9yIQemRI29O++57rrQu527jspb9uAXC3lwxlQZQsmpdo77fM9wuSrHgPHhjlxe0Wf9EjwvajZa+HrII"
    b"l9+gVQTZgtDqTE2aNIefxOaPw2gD4peoeqMeTzfQLWcCCWu1sT7uffFFqkxZ4gc8nIWd3hz5cKciLoV2MexnCen6nRcwv8x+RPpP"
    b"6lS6fb+Ywue/fIFUPwvePi0n5Ou+QML3BoIWVDGu0rInf8c7T43cIfwwemjlVr1dX7M2vbufhxbVuLEcg3o3cTDsQjw4mG+kB/Ut"
    b"zh+qvWZ+H895aaYlmW83tpoi7BjPz+X74Dv1v8yUprPavUIF8+i8p4MKqxTEfUyB+nq1Z3lmzbhcrzHOiFVrc2u0jgBhvooGfj5v"
    b"a932SB9XudCmlNaNvtg/C6UITC/YVvtyC1PrzIUCRyutGdtx+3rxpEaEuKq17vvydpimVYjgF+IFRBdJnb4LN2tOPrs3kYXQgG1W"
    b"wBRJN+bBGtQvb5Hd9naouhpoXMuUK7+1kvpOEeSxfKdIRDoulSp5/V4ZviKiev1iPO7D2pufI8PTbHf18qkDqXZ0v4jKBDdvCrI4"
    b"NZaA227OzCq+6PI1ffW2KvV2lWPgtFdh0yySxK9X/iWmgN4uD7Plyx+zWOPDDMcnGPAm6YsGM/0p/zEnbTToovwhZ9/Qp1NFj/eV"
    b"hN19aZJim0Xp+ngW3df2XpmOkZaDHYgj+YXtR/uy35aBFVCvXv6b3f/ZyD9TAoXNqeMtUC9pC7MTIBKD2kmYvpx4eCTETCY+LANm"
    b"RM4X9c7+uzvBa98a8apHJat4KCu11tFpfIeNoknvoG2h6SZZ2Q3twxSyX3tgiHI/xpTeqHO4QGBZJbWTs4HefuW4WzIt6VKZEE7z"
    b"+N8Cy+YrBubZOOIGNFdP/IkeMmRFXW78sDZyZocN8ff++GUbzrF8p2C9FTCv1gbrdVzsm88Md38HiKpysXIvixGSjYiqhA0e9215"
    b"0JY2bmlVJ7F1owKvuChtLGzWM5CLVrleMbkzp4VmvllR+kFD2q9Fqd3RYhAa9UNfrC3/VKQsbfYc1VOGXm3Z/uXAVde05bq5B911"
    b"RVnBNH/TwkvRx9zTfuyeTu5lNBQ94Hp9pfBXVRrdjjjThlukfWoZLbZTPZSmjTtqrf6gio3JOtOzuqCmqtvCdGBzd0YGp5z7bYZd"
    b"3M4PkoYGW6u53+rvI8BuejU6cQwdrUWxm8S4Vsms5Zj0av212l/gRxKjJ07dKN8OuvHyGmDS4hNmqt2/xKd7hcrjRu1R3n9pNUwc"
    b"sOu1yeD3WbQzkJIw2ep5K2whFRf91kEI3pm0pn0VaS83yfr+gpG3ju9b03HNnkm5sztXbrfKoI/r+x0+jyHBapQCJe11XK0uPDvy"
    b"+6nXdE1qAsxklVtlSvlBo7GwLPNAcqsl52hUpbH/Q1QIbsywyWktn1Xr9mqOtz56M5AEKWvXpkbcHaCRJLrywnC6Ecx8Q8U7z05Q"
    b"EgpAOSr6plgi8JUMT9nZU1rn1qf8Y0wNzrgMO2L8F1jQ2HzBz+d5h03y8y6enjIVrfArbo97ysfH/HrWGd+xsotVKiuvPxvtNSiL"
    b"27PxvNZTaWS73TBZQcjlxXkjTBAVhoDLZf+e3MPfjDSv9kzy1XAmZyMqY616m4TYRTNd+tJC+IbbU+0gByZidrN9y+1g+nxTabJF"
    b"VEb8FXVX1i85GSD105ppKI3vhTckTxyekfLgjQqL0sXPOkl9gfwAf9I5lverA3Kzg8/Ah3h+AvgRULXS2wsUvzxckCu9wUYAPztH"
    b"3fWg3hiU1hkA5bg3n0Zm5RkbrQraMrIhPWbEv8SMyN5HokoPZHm46uZezD698r+PvSXXtexN9vW1f1OajsC637/3J8uKtOk650jd"
    b"wIYVfkClSzaYRxQRHWUVHI7L7MQCql/082dROhKWlqs7pCb0Onhij9XFeOPPsdHoUjpjfvPXgnZPZZ+pzcKTWuEKszG8NVdv42lo"
    b"H43p7x5ml6gdF+Sh0luBN3+5XfsEm76u4DJ1X7e1XlHgAyHnRkdfqf6APnN6xLQXZjAths2WbmLdaNjuML9Jukhdcov1c9xdSeSK"
    b"mGP9Hi8/Wo6KlUR0gJpR4GA1YC1gu0EjvyJwOB0OS+0/StPbAEP8Pi0z1KU6PGxunAhGNN/O4hcgvlKoeXhxvXU5mIS7ym8bzn1g"
    b"l+ZVy6dLYd7oEpIfYl9ne4R6/BsSq0Gr0d5dpCLOivPutDjswRFBjSbHcGXL+nxfcf64NF0e/tH6g7LNDkh5SqEogYv+7dY4QMfK"
    b"g6Lr75/7BcLHWta6NSgzvbDirJ9Gw/qD9O23MRpVrhl5f+bi1maE3fJtf08qj0rIuUJW3GDdsG/wVM229+T+UufsbJUb0/PBPajp"
    b"ZfUZeWX1HJHL5Qwb/dyaljXX4Rc36Ac5CER3d4176NIbLi5pIX2bZL1sUsJhrSbj6rnsTM+7aulMHUOsT9xnn7HVmV7n3oeThz1C"
    b"DG/dr8Fzz4jbHh9bMd/0x/A+1QDzZ3dt+LPi2XqERtvwp+ycNsuj4bRqO5L/EREvsRs2E/BwBTK3de7QxcroRPqc11WDMMbFPGUm"
    b"pw6yXVCT6ogaDyQdh6bWK+/sPY0na7RSvve/2+sPRDrS+ItsolHob6f8i5K7ldqnBLbAgN8/Jo/Rx0yYJ+08Dtsc1ousHx+krulC"
    b"sRiZZKcwAtPYDEOpbqbpSuyvAB4vRjMjBwm7btQz/P2WvtPHD0SM8YWPLD7i5+P3FtOtOw0jnEy6lempVQjxXdguHo4A4d0cqqeD"
    b"izirOS43ZAbqwZc1PIxXz5X1R4ywsylEWXTa8Gq2nNTrCSQPp0TvOQRH/q+H/3gt1+S7+/FZzutlfsls9y89CUD5Onc0WsjRaqP8"
    b"q1//ANNJfQR/0of5SI4vPl7SUNXAEPY6AvEHWdvWj6NgidcqD7+yz9cl/PqZXjE6aVPW5tfpGWNb3kptcFLbI/d6Zm7edqXJjwKC"
    b"L49PdbxZe9f3FJzMQmpRF0SaF9U+SWlSlPfodQ9kke0JhHARmvcy4hqk8Q1po04vHM63KTV+JwNhPhZ+hR+1VnVIF1IKvMrvP/j6"
    b"5XdH3oVIZ5e7scEWpFWBlwrn16p/DLnQj+MBs0fEc5OVNUpvZt9+JVhNO2A6VfpQc7XoQ5fjhm6zoP1A/Xf7RuimOPxli3gP0PZs"
    b"OGz3GWVYtyVh4EohoIurZtuaEfw12AKLA26UNPfWcPpxTbIlL/SndT0tSgcOgVNC6KbV5jo+rHs7CZIo/nOAx+IjBESterSO4vT1"
    b"C4tIwEuh644mc9iT3Pv9+JCkq9pYtI/DAPvecKdeUo9Ed1Q7xAtbW9bZ5E7fBtxZQoVg6m6t7t3004z0qh6ZccsRedfW0+mGOlYO"
    b"A/SdfZrlwP/JA0YS3mW1xM96Prqz+yrZqohYeNf7yem2Lj27oMHPxTvuDciXP8rPgJkMIwp+Vucpx4WP90e/vYR5c/vqyggzKJNQ"
    b"YfqbLfDs7040fAawxZJCfzSmMpEr12M+qo+0cYUGOzNeNNhxTjqdtvDE9NLzAIeN53ibeOyLZL50jr0GutqKXmLHkOheVmrH0Vnq"
    b"hY5hFM3h4LSeIOg2mZ4QxUiN8R1cOcOfLW91GM3b60u9uplzr82JVvroMA9w8K2Khy/QmC1AAo6l9aCxMcuVK/FUUFcWqpQEHsuW"
    b"vW5e55DRq8wLG+A/70V+a3DpvJO/VosWMK+DER4XNP3PRr7f3K1apbpE6Nu6Tj8+EipuofHjG1ZPztqcb5W6Wix779YTEs/FM4K1"
    b"R0k74HD8mi9JuTlowQHFN4qszuFiZVf+rLzB2Sm0phne6eR9WfdZ7Dfxo+zoS9hhoNYobkqz5x+OF8bqqQZ302w2PW+li7dq0r7q"
    b"Wf8JtKX3uIKvgH4xDgBm1wOkhwAkcojOz/6yfHGG+iI14A2/ITcJ3UPABzfvjcbCz5bX3owe/c5+t9hPJb9i36w+9ZzP4tqSqj2K"
    b"kGiz8Q2kKl7pBdsmla2hq/DoxpZCjDwtGuzWF+oe63E2H27mUUJj70C5vLBKJvX2G6tqVquV0rIl/tsIxly57Fg1Pty7P6md+HPv"
    b"fFj+B3ZlVZUnhrGpUrVNWeBiUNqywd0FX5Mm2+swZgNo4JLOco38dWbzymB9D8Yfl5kWu3a1I5+Rjrf6w+1d/vkp/Bbi2BHbEdre"
    b"pm+j4vVbaJBUOc9QZuTNLq39JN1lTXfZZsg/jHuFAbNkc6I+P02WL8m8fW4HCe1qMr7Iih16gIW0dfhW7Vb+tmB8+nksjjXq8AsL"
    b"rTcttPNoAqhToe/kHrSSYKb9/IxOwRGfVo9ubzzTJ3lHTkDqZd+ZaWJSyVEPQq67Z785sUnL00VLP2IbFwil6klfltPpoVylaKCS"
    b"F+4B0De/YOcE5xWzMGl9VvQgfiKJIZ+pAZmpteU85Y0VB+tSZbnw6EftaZNM26R6WxZvc4dXM3LB2VoZOR3QAOr2LklpmjUq+tg6"
    b"MTFybUy4Z1W0axn+83aPGx55mrz9JJaxuNU8a6gaKYx1zJ800b5OsqmoedIfhhc9hVF9bks1t94Njsr2GOg2LL3ocA1xDyQvJCiC"
    b"EFv2a88ttt59W2xZevr1py+d9r8dqiHWYyxkArSqAaqKA/U9Hct2Xx9RNHr8dCCb4lGA+ZaNYyPKk8Z6Rc78cZc7a5PaZyl8a1Pr"
    b"MKTI+mgDddbl78e0R/e0LwDAuiQIoFT21la38VsQEjSGq2HXu42GychBTPGod0dS8ea2Vd3uu/kZ6xrGBxssujl6n/pM+6Cuz8XS"
    b"3m3yBTDaCy/kUuux67zpWMTC1YhUPhIq+tDWnMTCY1OnN3f2N7BywqFCS5wBXNedeYvHzfm6i+7JMKx2UWBhu33OXX7pzthf1ptZ"
    b"VAP/BNQFoI8yEG9rE3NX87Nkzq8vvuCILy9DWGLB9IlRjUgmq0djdOxU+9BvodXU2C/ySWV83/Uu5JGcLSqklwb5hItPnBneclp7"
    b"5Ce0pT51iHSW4sn1Lny6biRP015pLaecDcVq+32+mY2VEAKr4Ibuzcu89y0TM853e/QUeP4A38L+GNlYKA1nq0s2Sov88KUb+/ge"
    b"9OgX+mKfFX0ZuW0Fb3+Aw3PVuelI2EB24aXT3Nwu5/O3OJXe+6k3eVSm9aqkhEtCnl+nPP/sTsm3I/TugNz8OZUQ4ygi29UN9qJ4"
    b"+hWLud970y04UxxXseXNXLGVJuY0PezR1E1le/jI7hx0o0+vWbnEZnUCzFAWsMATN0ML5YjatpN5w65dbuOTQHmKb7b3a78Eb2hj"
    b"wGsHEW6WPdoCcUkJu9HjpuD3Isez+LFQnsOnVNUKs2oV+Gknt3XzgC0WYCNZCtfnH6DPI8JNhy5T72el+WK7sKBpK/QSMlhYjtlf"
    b"jH919oSoHC3ymFz11YZsXZelwfhjOcCNo0cQVBEg4WF7QJfo9MfiEjttpuv6uJ+fFgkeTnreo3dHn0LtgA1KGbUdVIHi0cRYc6pV"
    b"13IWBqeCeV5W1d9kQvdYBWp74WaQzEADGV5qgziAcGunNOm0yxwBFGb5edyrxhG5TJNkVg3CHcTrvf1Fmm/PGxPZk03IrNyU0xdK"
    b"ptDb65obSJpVAqdYzU5zUgSrv2JCZwMftk7t3urLOlyR4kqlXPb7k/GflF+V3nbpdbwnB7skVQW6tCbZZq4zYwcyE+4iNgLgOUgM"
    b"v3VVm5wzuElaQHLPdszJy3clu2w/3iHmvSlv/jaZQ2uyzSF5RI8ajO0Qw3Peqs5O3csjOgF7dAfE5nGIv8uWyBrqzYdk/j5LOh3a"
    b"njON9YYdwkn5qMj/2XNbYmj5LZxOhqy23HwZ6hiPB4uzXvqhcMOahYcGeqm+cU6/m7HMbkRcLOdHd9CkTJyufcpXh7DvxTrKOpaS"
    b"w4hfCBs4er/XtC248YCHaoDVeTfrAb51OsjkdJ1RfJg0sHw0uqWnfj/4kTOFVw7l11nNHgZ3mLjd6RPcjSbMRil9o89zoE7J3M/f"
    b"PJQia6qhYGAfdLNIygdq9l51uBeuP67P1noYf8gHGHfBCc+L0I70iHTfbNPpKO+MoJ8hgIzISFiR9wloDtczr3vk+2V/IRa73nFf"
    b"LrcSa8ZvDdW5j8pxzyfAYCC+ICdenD22V8U70uL7OLN21d0Ms/PV2n3jZxKfTmlwkyK0O2pupWsT+/FAsb6mF7f7toQlLyWsM0ft"
    b"bvPLki+Q82nMGdVmYhN69OJfDQPVaqWlV/bRGqVP1PHttG1Hi51Q69Mo4vc34viuJrn+8oNu3Nb64W63UChvu27+pFz+BNhKpJxx"
    b"jF3srx1mnXXvK5tVDsTl857VgufyfQTPBxmZgMQ5A5kPh3RZTeDGEAQ5nL4N4Oc3xy2lInGlS0lu1dOklZGQ2IabotS7uWNR/in8"
    b"SxxK+3WfA5YVCTcsrqEHwuboMQOggRKtOwWU+o1Mtun9zetZyD6SPM8AtQLY7jl3PN7Vtn9U4dDVlhEWUHWlWhyLXp8oCrveDRSb"
    b"xzf1S//Xa1RPs/pWFSFkw9xbl++8S10M0Xc4PlB6rs5mC0PVD/lbND4+SqG2KFqY44BDYPJHG4K4a/6hvxXPnzuouwPfGx1HyCxG"
    b"5SgYhPoQ5+Wi5mS/KX2+cl/09uyO72bN3CnahDhNW1q+Gd4ZKP5jdJPWWWK1g7k/0fzb1olZNzD47wp4e+12fUA/uem5HurRc1DQ"
    b"ZX0wjB6ht5ERSjmmY3FWdvt8Pvtt8W3E1qJfn5Lul8CTAWKNE/kyb0fANjI/yDATSnbgUVXj/WgNF7wzE+v88bjd3nIQgAmVg4js"
    b"cdIHx4EpDB6dXWkYrgrrLxKC5/fQfnxxs9hR/d8VluYVVWre7m0ufy6zA1bzV+GFVfthn1xEVKKuO8MGhXXFsJub09I7TV54etq3"
    b"mjGITphLRp0W9c3zWn6UJ4G7ckovaacPrgy2PuT2y3w3VfIN/XIgjAVrhU0hL+ztX5d+JU4/+MB291lDGF+RUqfT6Jw2vZra6WrP"
    b"mxpNb+NsQJTZ/r0AVzenItaOx4mPho1ubuy3amUDLNPPYVH39VIqtjrlmytsf8GOqzukMYe40/e2UQBL3zdOL3hK9B4XY2cc+S6y"
    b"5Xg9kbYz6XsIGnGF7e2omaPI33XpTqgBse2yNHoT5feOnR0LVqS/1lyTB/K4nUYHje/GJeRnuJbps63FPo636IPy4DulaxxUdFW1"
    b"OJOLonjA8ne1pu3piT4BsXT8Qt9jP67G+uz9Xna4nlg+fVqpeA4O46VcPlrR1C7cxmbVA18P62b+RekL+vwb7ejdJpo6/bRK3uQr"
    b"evtuW9uLEqisUGpTx7/n4UcGdri9HPENdDBq8a3cU+h02meIg1unlQexs88Phx0/59tolUPDc5N4zZBG0VjN9BiYmE70S7cz9Y7M"
    b"jp/rq3nJwrmaRNbDJvEOvp4L7704OnzjERW95uZdvW6jC0pa5ilYmVT7AvyBBwVjyl8qP243t4bhBsp2UCaCaqe7eBW3jDq0dt7w"
    b"Xfi/d2Vq8Ghv0ZCLvGp99jLnV+S0yoHWcFGrazsKkUGUTZevaEyA3scpv4ZDq8RcH0MN/R4u5x0dkNvZAA7Wz7fEOsiKQN6OMlZW"
    b"QqfezZ3PwgLw7a8iPe40zxtvlJbLkODl/plavGCRbE+3D92dttXF7U2adRm7TprgYFmIm97yaAjHetB38HsVpubtMKJV3jSPIPF6"
    b"2h571HeW/zKO2SyUjJHlKrvar0xs3aIRuhgzNGeBAE7B+HkXTgaHg4S80N1p2tkFd/GPHJ0YdJQsCQwSjndnR63TVQzSzfGj7aqm"
    b"UPKZPqJvBnAtuR+xhvD0EitknjZaKmulo/fziQA3Mt6MYmJ9MzYn+cPjtl+LLjSXwApN7rB090eT55bEa2nF7p4b0xYKAPlohnZS"
    b"PjwtGWjkDvP6DHpWufRFWUEd8eJ3l0gFrkC4TvpVK+7lZ8u7n92Z2ulV4wuT7VbMhni7/kQcVdVeeTcT5a0hnKvu+Duer9jxUqTR"
    b"fnva6zc/j4aV/t1D1OKiRsUlYP68WmTr5VqgjQ+eQtD0gxOjphJg2qP2o5ylIxl95OPWbXqzuwFCh3vt7P2p/SsequqCS053WgBS"
    b"hBxCXajf1snVscPdLYQCodkbGDpt4xGw4VzTI2UCNAm/nZN1W2F06w29yRTTRX13+W3xNe9xbqUdB2gdY2umLB+0STLGvdl6Tevv"
    b"y9Cm759eL8nupT9udLmH3Xp0buofBBapYCrJfOVJezejq5z5CKuSRbOY7S/2545vrxdICFlqSj17v+Vjkadx3vUMysqx9xjziHrY"
    b"mc8vp0hXZNygJ6kcalZ9fNgxEstc7TGNC+kB6Y7SRfmUD8r5WMt8zLan9UrQ4zbj8RGU5jyHUvVvP51pyBVmtv8cgLgZga6foM82"
    b"1+fSjt9Ns2WXGNW/phEdvQqZI5OB9oxysFxG5S10NPtm76VdIhR0z9SkiOBqQsH0oOVNiqxbN/wisUlp2d3veBb+bt/9xubxG51v"
    b"hWNiDk40cK8s9Ipe2WaEUDqzH395rj5n1PQ2eAhAq1OB6gP8gZTJcwL1olpfKZr6eAnUPDy+0HWRDyeLFbILnlMxhmdnQsEgaJtE"
    b"2wH65Lgft0CJUe+EV0DYVJsvshgS67QpaeE0SrvR2vMah/jzuJ7JXWakbQvqWyPzNcHiJkvhQFk+zRpPf6JNrLjY891NioIUksNa"
    b"VJ6XSu5h9Qqi0bA6+0Gj7vDBJNXp20FcoVD1MXf7Gyh4lZWjk/Vnl+J2Hkb7VDqUhu3Am2JBtMuwrs/sm3CpBMjXtXqCQG1SsP0q"
    b"tr4ukagmCbOZVKpwkwkF/mHaCGr/xgXafmvRu7/nbw1URMsER3SsRPAkfcWl2SggpTIPcrM1fUhKkUjArTlZmry2Z3MwTNvTuGpq"
    b"i51UNcXKQCkQK4Fbm9aZH2U9bN9eLo2v3iC2vPdrlfHpBIWpyXh91mtqKPlJ8jld/FMFSVqGsB14Y3UKddNppWzdXiFxe99eL5AB"
    b"htO201nJen3VmoQXQNHL89rVxHbNNQk/rpsUX28ZbDEt29WBVvkFu6CWnbTylCrVbaNXGZ7qADSTJxt1pZ+HA7CpyMOsU7PlcggL"
    b"5eHm6s+c883o3O/yt7VqTD77I3YHl27I5KBfCRkwV7wdj5fOjapwcRbTuzdclX9Gm92DsY3HSUNXPeE2abroAPe3xLZnL98TC7e3"
    b"zLNaL3rNgTutk3lV+cRJ9djruaeLITfqh8u3F83HwSQ7Ps7PV9WgZyxj1TSXVWenVf/cFa/M+v7bnXVZCVppQdL4s2Tc9q26pHo7"
    b"qNbVb0NiLpYbOi7JJz2VusqicmTWpd3xjr82Lbxknx7t01U8o71xDGMI6jfIOnkZi2EO9zP3qHbFZkkHe/sGE/zuVcTsMpKZFn1M"
    b"/k4JOc2vOnw+9kvVOTLut1+s+lXRTfG5+xkM7c8P8MgthfMmc4flZftx7+arOF1exLGDZOse5a1O0u0JeSJxwR/nRYsGLGrZ/Mnu"
    b"EKw0PXIxYz4Xg7SQHhum18mamNx8kIzEBachF5Wd9w8lbc2x3PM1seafIUEPeZJLcq89XdrxPajYsxTdVUrGvDkYnV3vbL0Pc5+8"
    b"i25yquK/KX3ytYPY0/AJxQz35FNJCnnf4aPDAhDjlGGsDxsMXKPcmLNZZ/7omVXh3CBnR689eTOSyB3MofCWUsXoyHK30shA7/mN"
    b"mc34fmj3UK94vRLu+XtXteeoPsAOmWEvyEMympeA2goj+b6kZRV0PJvSosFOQP/ZIdBuMkiLyqPjfPta03oObE5Voas5CY+T3Ywm"
    b"WbQEY1wdfLWvoPVFXr3ehwFgc73/ReBxbLlXdRYor/V39IC90kl86TX3XRlSwQhZZ+B7f+iImPVqtjDM4juaq93fS8GxO8GeKmca"
    b"lZYhHz7BgToIdk50iWjje51sjWlo7Sz46O2Dwe8A40a5K4iKSH+SA4aRPZd2sZG+xfJzE5NlOUBeo63aflRe1qFdEepHAGimX5jc"
    b"lrSZhm+IE96fS0NTocf1h4aNDtZBkGi4Exkn8vQMAgK1J4PfQitgeBt7LDwftvsH+T5xTRN7DfDWZz2r+Ng+WS+dqGG9/55ZYBd/"
    b"iRxEVzuwa5htmmuA6TwfGnGP4f8e0tOHb2TQhqSldwE2qS4uKz22TCWHMvwrfnfK47C6uK+vjpkfpgP/w0SSLGrjqMWW6wegy8AP"
    b"ndnIp+so3syjKeDuB+UmqUn0+yY8Vbf0GLuWXaywe7ulUMJ1ubuXq2wCF2eeSl600OzwlV/pMbyVX28aTTZP7rB/aK+L/2rh563y"
    b"aTbCbypmqjp8rlqK6Fp0/Nlbn0bDlrC3RCAA4cespPc45Fw/YvrrPEC9SSl7T47gOxoc0gGIGwTTJdtL4ed+QUR0Bz753t14y76o"
    b"VjGmIJpsnaIYoTi7HXlis8s1LYvb6Nu0/mQdVw/QbRA0/KMCLuVvUGwG+Dbf+C8v/XzbuQlfuFC1ZS5pRvyNPWFg/XeFJWqor1qI"
    b"AeYPbjMR8KOFMciGOlILNmDzyXie0pZUyGjFc2xmR8ffZ/7AP5WS2XdI6JUJcKzdi/72T6nni0P6x6QuRAR5lvwEsNcl01oPLfmx"
    b"26UIH970qfasme0F2MQvQKIGjyrJ6O/UfhDwQAcyq0YNM62ok2utAcVyiXrNb5q5n92+xDwxoWv74Brvk9eonhN54DIyFM6l3Bzf"
    b"rL/E9dqNf+WsVSXf3G9dQw7Dr1U0jE0UvbF1C/TWjNAeT0+4cvYrrGYWZXP3WDbzrR9DM2WttQRK1uj5pCy/QGdVYqdjnEVmdF72"
    b"XzjNKcNmVNSq5ylf41anX7CjcFhHS8N6z11VO4vYVWoUf/1LYwMOoVvPtZzG+8YicI4NLa/RLx1KM8dva8ADAua3btpdPuGFUYKJ"
    b"m97qW/6OCkvO9kUPSxco5y3An7yy64/dnnWtLNtpfx49Kx11M14F5cwRQrLZqU/U0kjm1Oly5dk7DBzuvm3Zkd/xfQCsgbSgJGlN"
    b"ONnUWVHccL4bTuHgMVlNu24D6zUVR0pTrqWP5kz0k91I/4mTr0IV9DPYIrKpVaoeE0WZDriLFvfuMfTdrf1HKVXmUHwaocycofuT"
    b"3UvOTpPNfTz3G1oTzaEu8Wp1WLl0LpwLIg1vaVDPcsLYpsxoT/zWMwDxXRDMb7uVQ9ixi90ut/SDdNLlvRXO3ZnsJPOG99lWmBp8"
    b"baRja2BPuK4jqGy+NXtVOKgdmhM0nt26DjLLah5X9pSmuhX6S6jHHGuOGFqk6P6rB3Y1sYVK6mNdAZj53qyVvm69zRp4vHA+VYY+"
    b"gvE0Bi2D3QEI0Z+Hb3HX3jVNgdudaFRiZX0ARrR46pVrG324zuZoImSoTEJl4vlod6efKPpt7bDCU4m3/qhzo9RtVoj9eMGG+rx0"
    b"nHUQTWuRpdM+QZWcgKgqqPU5oyLeNeBGVzBzz1WqMkpxKw2xGkxlNMp31c0759Vkm4PtzenYyrw2Ab6J7y/d+umokmeJ1n2Fgz7q"
    b"+06PaI5kWNo9wSlZ7K/TZkCzXG8tHNTaAzy/HbjUx8vru17dzjuonfWbk+ZOcrIdYEXrYP/mX/40N1lh09k5U4ctSXT2s6TQ+D5f"
    b"/N1yXwuPHwzWEXG/xIULU3IZbbR8yjDnZFG1idi5UljQpp4z8adcm7KtI25CvWpNXmw16ZqW2642z8VcNA7mgUiMZVi9XJhqMfNW"
    b"+M9oo+Z2lzk6+HWWyM8OJUwwCltJh+dTh9sqLSvTBs+yyzC83neJDqMe0wJgMjw4DUVtS0z8+s7cAAurfPcBq6nr+EQUEGVtZI9l"
    b"c99fPf0+tfzJA4w9k7BQfTycpxNeNhVT6T06+4SHBW/0sM/v4R4UBVVwhWoxhbNKx3RO3Np4IxG3ElrWlrPmQnM0u2bV2ld7qvdW"
    b"vBAYsiGUs8mDvFoH9dTs/ZpKtwb4PBUV3u9wfrv6IW5fvnS9RmfJOUmbnf5kvBol11bfUrYNtPuQrW9P9xdWZB5SrlqdaQkzzHV/"
    b"lD0r7zIEMdztmWOLjI3CZZwAnUXnrDbcX7CfSEoovydSBzOl3Z5GdpPZ4jyKICOf3AkFtKX9bdnK+kDp0R2L2ytxvst6UPZZxC2z"
    b"Z+O9e/iyW3CtxqRyJ1z5lgH1w9Yz99sTMka2i3Nu6p3fZzzLSFlYZUPvur1qPvECLt/FU7Pel1lnkWO1PTUHd7y+aU/6wCDixqYz"
    b"v8aA+3b631ujJthDd2Nvy1szFOdCZgeHck73KfNPuJr9qLdonZ94dbf/ZQteD86D2oechyt4pV8bWycu3HDGdR/Z5V3QSq4u8WGv"
    b"/Vzp/PZy/YtuzZxDs/vsU832uJQpD64IG7dKB6Lfy9euYf7B96leU7LQtd96iZ1Y+/JvxLf3aczrSU11MOF99K1qjvbPG2pwH6A+"
    b"12DLIcTUpXIpK26OChzID62Ts7Jxd0bX7mcRZSf5WlUu7Xp3lY3javX7vuZ7jmZLxyaKOge2vMr2X+fHLWpES0X7OD0TSBfxhBim"
    b"PbZKyH21/YXhiqwNW0cMOdb6vqDeCgY6rNvW9Vxbu2swgR87uXN/evzX2DrX1psmgj7cu4g9p8DrGLanG4/DUzKSH4hUzPyjEK2i"
    b"fKlOh9t1jFgTH23X7IbvefozrTql77sTT+rS5JI3x1clvjT1zkwoQLNZIwsnXdiXW3hrMZgasq1ncECXwfeaPOHtcGoQdfYOcvA/"
    b"YyhHjkh/syPEdS7QC3CU+TI10c0COvrRNxQpYSZD38s0nTR6K927DNQNPCw9QcVcS82zDxx1o5jV5wP28GEoj/dG1NQjoNzL6jSe"
    b"dYaKfC1+HdS76QJ731rWD+fbMYGqoQGk6SxaNi3ts3w8vrV+/Mok5o84piN8KMjDjt/H8AazEJwSAu+b2nABMXMDtEFbpZe6k8l2"
    b"K1sFlPC1wiV00r3OP8u/UjRSp2Yq3IByxlQTDi4JVtpv37L27c91HHpSakjHL/1K3V7vOmPWOtxuELarKI3Kw+V5A6Gku8Oy5GMe"
    b"6dX3TK+kPUnfLek1eSP4auhGV/TXVOLCoVSOXrvgAx66TxSRWT3E4GYSAbKa6eIuQLxwDO6OyNo+imCoN3thIWbPDfIcX0o7cYDt"
    b"XvPo0JTQFnNyYAEjTvdzH5gteqtg/KhonNdr/LP8C1p55AIyQXfrBy0YDfhuaXbZSDX7W2qmUKeMrfjGgmBv9c5Z8y4kM7YZ/Euv"
    b"WQrylp5OoPqpF9WaiVo1B8k0kTft/TpXXuR8yFc12imSfPmPW8iNRKt1ety9WhTJQQC04WG3+xiIOh8NHw+kvF2y8HknKXc9o4jr"
    b"QajjX+z+mU4pqwWAxcw/fVUe1uf6bg+BbP+0yOdp+SWuLp4FA7kCNwbpr/htFRip0E3A9rf4MWzv1jfue8LRtTqdlou94S/d6jh5"
    b"ps9ZEfzphEYtlo/bvyvouHnXec0Ga0t4PHvknA3WYryiKSwNZmV0cYD/+G4VF8uTVaP8G28b9UQ+ey4ENKsp7PgVyr7iVuxRQV1a"
    b"07gAnxb6WX6YOOILRDYxJsfvoZfTXK+zP4i3F6+lOjs74CAKfU55sdycE545S8CsT0iDV4Yd7JIz+9Vun487fBLwir3DJVKfauux"
    b"BFr9RWVaDcJXz20o3Ue7NJiBo6ag3UePHjIeADRWu/Zzu99L5yOQ7FewcBKz8Cuv4Rxz7bzn2t+xJVWxZl3xUW1H/gC/q73XiTn6"
    b"1FYM3cROzmy+4Yk/gXD/e0GHzno7O8ZTbfz0g/MuXjwvi7XLlhJ/Gd3Opzh5kievT7LI/e8wyZSVYqFkf3f9eW88XrQalxdtFAPt"
    b"8zNcY0H3e4Ta1wZrLnEpdvIPoo5unUtxB5Jtwcir3lKzRbskPs3Xt/u1q8JfUlVkdbxsbwr9sOoemmqneRWb7w57oWMUjFlKeN4m"
    b"u9qrxBVfhjcek3/bcHozun/JKvkMqGRTkmyvodZVZTAKbfjWqj+uAgiy7U//yPS4W7nkXXGaTILTqJsvNtrO2fluh9b6jmieA2w7"
    b"3bXNyxfr+xA5eh2t0ky/OXb4k9271Qlh2cM3PnW78xw1KbfNAnCj/X0QQbypzw23hG6ERrV1Lx+2xQxrKjeMOn6nYbCDTDAaHR7b"
    b"WoS/0tSxrWW5N7ZKE44of/rjkSRh5dbojMI/T8+obESTeynpsR18R54G3CrsaNUjZuZIMV3vOrPRoHA2s80f9V/r/eb8Adcvaoo4"
    b"V/jeYnfJB0gRT1E9iJ/uUNUj5re0wqwm+zRXhKzjnA2VYn8dVPGSQY4und3+mQ9HmxPhNKURVgEobdjW11OYqbU4NdzrQR+rX47D"
    b"pnBdFdZc9jznkGFkc8GTXfJtA2CpcGueZsb0sMKfDdwUIOjFIw0dPY1/g2BBs2Z+47D/bc3rzLTDByuBkwDpzi0kx2qOkM5Fybaj"
    b"0xCJ2mi5Tl1QkxXzb+ngen1vlOJ6ZtqlNdl64Ey0XV4rqxL5tcqS7x6CdfV4lPAGW/v9VKPhnoCttF16rcN4v9JGio+ZSOnQbT1e"
    b"JoPE8AjFA5JY1e3XRX7UD229WnT3aa3Z2pQrcVoVSQIGTGOJf/p16J1Ng1A9j/v8UqCLtXEo0UQ9/+2RdjkJJSQbVrSKYhFT5Mag"
    b"IRi8xil+3Ui6W7sqwwq0+PvPOfkEu+tJWVEQ10Vb4vDUGH5ksZR+IvgifkFfgPbc2d/Nj8/zBOJ7vSdwhL52VMi/VtnNZrrr6bDV"
    b"L5xvb7zrf45XH8K3MvD3aDPB12q3J2uenXupR103Vuy6Yqlnwbo7Nnsfdz4lkR54vSk9r5SULvEjKJf3lc6dOjaeqjd9ls9TphDZ"
    b"n9GmTVd8NJxP/8JIqwxr7vizhD4HKTIGuGGp7SNToHNmWAMXwXb08Jbx5WnhV3DZQqIl1Dx3djTVbEZNxbztriOy99TGXm7XgiYB"
    b"h+v0VmoOHuKPSB/0JaocZTMlHkIRjp4tqLDo2pvuzm0RpsbVQRR2/Hd+n/egWrqFtoiQQJ/v1m4SWtop5VIG5Nn4SkV9EruedGuz"
    b"3l0Kv4QHC1/Wd0cDWcvKb2jvtl92v3Fp31fzWqg0hVXY2Lb6ISNjR8iQ/5jcRrdbs/VNz3cersHTWm4MtSZwa01upRa4ntxGV72y"
    b"Jm7uSqIQS3wvyUX51Cjd6LwNf/0D/hfJv7X9KNU06jT8NU55PytHYPJZy1HHdlpYlwB2xjD58oWCJPttEOR93hq/7il1fK7ZNXHA"
    b"qdrcenc0qoZ4QUt1vMnj/cGSNyUkvcuUPFeTxDClTusnUEl5rNTeiAjIV0I7LQdWhnwuzrhQhquRsds2T5Nw0vMvcNe53jYGhqJG"
    b"RK13NTzklkljPoHvE4sJDe7v7GZ5Kgen4/eOFvfDRv8DT+TmRF8b/HUPtA1eagAuTcePQ6YelaozzCvxssI6xWht2pHgu80VaMa6"
    b"FgnDRUQNWlAg3a2/PznJqIgOqGVCuhAXvq7jRcIttFEpnRyNM4u36+QGTwx6rv42gpHO7vjMlXW9lYeVIWXgbSYA4nA4e8Flkpw6"
    b"/fMFthvIDWj3n/K+zn/r1ybVmtuwtfsjYN1OZMtqWWpWQuTjNpPbEHtByKIngo01kInqga+Dk59ARQdsBdq934OoQs02q1mDkSAG"
    b"GR1C9ebCyLDX7fblxXupnkurI1l3lE1ZaXOwR2CNnloXNta4eSj72zMfNYkqP5sDJQEow833dWML+bKN3mv889eC7qBR89hNjm4G"
    b"xYjJ7A/7TJ69eOcaQ1PdgHzp7XYurUCB+tBMf6pBtxLrhspPTlxxpcITw3mKNqnGH8crC4iNqqeRciCdmQY2vE60CsJ13f9/tuCF"
    b"OXcEFD2hn85DFNqNU6D9j7g37W4lOQ5Ev99fAa4NEORV7QtJkMRCcN93sgmwVgDESiwkuFweyRpb8hvJ0jnPuzwejxf5PZ+RpXfO"
    b"eKzRaVs/Zvrebn3SX3gZmVmFrALAy+7W82uJF4WqyMiIyNgyMyqxs7rTztk5Ixs/KY5L6/zUaV1cWt91FtzH0ylHLW3MZFaLuYet"
    b"6N5RrHSdHMkU4iOnx+tO64BbKOXK0tIhrzSjcnnh5Hrs1tsXLi2qc/r55Lvbh1byFs277vi9BfH4Ol+W4tlcMbuxo6VnVrp3k0s3"
    b"3LZlTmwkFo0N+/bZPF05X1182ldya+eru4K9Vp9qWod69lB6TnJm/fhmYzs9vlmxrq/rkvcjivGTq4mN+HXOzSuF25SYHy8XJ2NP"
    b"E7eadBc1+ajmtCca3Fa8ri3dHGZOdXVCvs7OSclGvMq1rKXFtfbNO+6qZeztjuxtanx90ro/nV+8Lz1ubZ3fbI4/TVasDS8PrKmy"
    b"4Qr1pdjK+d3aROl6fZ27rnfMh0QiKe6325t5bX9hfuH68Uw/VVQpselEeam2KHRKsflrKy2kc1tLc9mn7JO9Vjl/Sgh5p/Ioaqk7"
    b"xWrMPN4lb7j48rJXZK5t33ZHFtafGlbGLu4v5NTb6q2UKSnrTjWv5yay8cX7h9raqSuf7SenDsdPpuZOpZNV8+A5U9fOa4/O/cFK"
    b"q7qgr665tzt2Mr2bWkqNiMraO6sUbWlrp3qCG/PeQY0tl7X9Qmv/dmxk62nzphFXTuLzCaRDV+VOJre0cJrJmeu70n02s98eGUtc"
    b"5VrnV6l3jePc4kGBW5h6ypVlXZyr8SO52N75xMRCS2zfHZ4tbje0G0Wa0m6Siyfeb0HfqDOH51xLOtyZsGVxe6WOMrziwdXNacs8"
    b"vT0TswcPqcXUOL82lsqeX49cFbcfeKs4szRhd5+67XXrLp2tbXcTuwI3MsIfzyw/HWfvxw+u23dzG4tV5/p+Yy9x4uWBueur1Uw1"
    b"fvbcbFxtzxUPTnI3dpuvrMnZ57isNLalu+dcXUqvbSaTh0333X7OLkg1Y/Ep26gWV9pcYS8zkj+4nSkeVs+sqVY8lT08Ozrrpjpj"
    b"O3wmK2pmvZnx4lV3MzO3XdjP3Mw/rLybe6pc7R5NZN7x73aqMxPOwXh9dbs6NmZW53fWrh7skdhpq9hZ1DYfZ+a2Ho6SK0/zJ7WH"
    b"s5Odw4X03cRcmou1Ne5sNTm3kxypZuctfnuCz8reusX+WCEfd07b51FpzTpYyBRXp5zcgTKzt9tBk5QpdcKKF1qF604zXyrcGPxN"
    b"PW8uiqnY5OKNpVu1Zet+KrXSzswY8dPlfPv22DwvqifG+r3bWh/ZWD6TEpX1Ra+OKRvbX7w71jt18aEoxlasWuLxdOa4ll95sMru"
    b"3tzJ1UnTHdHGCw9K6Z226Nw27ftc/HFs7USJz61225y6cH3vpjMoGXhqNEuN5ebZohY3t7snCzfm0dhK9ijDe3ZVr4+I6cKxPLfE"
    b"rTrPsmUsF1avJ9Tx+/UVK32QuR+v3KwuJ3Lx4vjOTSdW37S2oiPlJHfQVEp2d22liHLcjWuxfDSZ3rjvTs2l5MbGmJ04OdHuT84q"
    b"j86Sbj57m0rZ5OPtw4lx3mpszRv19uL2Vr0R39If3TErU3S5BS5/5ojXa9vchHD/cCcV9pzDWpNbmEuvHI9vCpxe3anPlbOb9rzW"
    b"Pli4vY2enooNPRd/ruSjmcWl8Wb+SPB2u9PbWuN8Yr+b3trNP3Xvxrt2cXXGbOcy40qtuzVxtCzvS9VtbmlHVgVenWs83XCJjsLL"
    b"Zil5394orWeszWRjbu7dlHvUOXV2ROcwc5x1pNXH8e2xbWN7vBGteDORlbmN3KrbWTGeam7GWpkqrKafTidnWs0p+3llu5jbntjv"
    b"qLF5oVFLbLRnJhM3yQo/tWGeppqF5uRDLRbPP1eXc27sPumY5fh8/XZN5vInK/fa7v6D+/T4tHy/7Z0bc3RTepIW5+LCyDz/aOxV"
    b"7hbM9n5Ziy2NFadWW/ZmdafDLRrNx/Xrxfr22trGu43m3vhBM6tpO2cbxaWRZD6e6k5taieScTd5PleZSnHGBFc/zXXTN01rcylb"
    b"3/VOF7hfWFIW6pvXe2Mpadt0i9ntbeQRKllLPdO29sutsVz8YG9h++hK2DmZqE+az/OT9tzG+PzptVawnl1Z2TzK3o5Hn3d3kGGY"
    b"rY3a1db2ZOVu+WShYGon7Z1c0pnwUs7jq+ij+Lybqy7ePC0ethcmd3YeO4vp1ezaszMeEzI3Cf1sZ97KTO7vHpe4ueJzg99bXFgo"
    b"CPMJbjG/UK3lqys3bqFzIJ7c8fuZ+FU5q6T15P3D1dMJZ82oI/5vaxri+Mj+keTcJo5yTUU5uq43HgU1fa6IrV3uJj6fzmZSB832"
    b"iXNmLB493BnF+uH17tjTbmHdOiot72g7zcnN+1VurNA+3lpLXI/H2pmOuyqWyrm88C622FrIR73conHgvls3onCUu3DfTd+nzpfM"
    b"tau1ndR+IlNq5tzd1YOd/OP6qXZ9WCwjO+s+XKGA9LyVG9/J7S5cpc4OpOWJjaW7ysjjXDO3MDG2+7SgWPf3yrvEhnBQ5XazWb/E"
    b"V9+MPwmWXWrsRhfdXOsuPrJ8sBeTTtPlu4kpM50w52L1mebzyEo9dTV3wl3NtVfXjbLd4g7XnV0pUThrcGPL2k3VTXWithVdq2zv"
    b"p1cqiXcPsZv9vc3m9VbaW5GOxqP83URVVk5Pa7f6cuLk+Wl+/GbppNNI3efu1PPVQmLjZmo8Y9bvkmI1ndXa5mJze2xhJZOMRqXu"
    b"TDq6fuKclrq1Q/68Ji6u5juHu8KEvrzeaK7L0WrsZN70lL2xWpgb311VHvXWcnnjzOKOrcr20VLifKp7PXmqXK3F1u9PBb171MyP"
    b"Wbv8zmRHrJrp27HkSHa32DbE0+b9g76pSutbyXMx2zDcKcO57Z7vnO9r8/kza7VQGPNqztZPTjkFJRPX5bGxR3VrP7tR4fb1yevJ"
    b"zvHMWFx8SuYmzRP9Lnos7x1UtI6wZnevpVNt9d1K7O7usXhklM61p7l1jjuYO24JiehtPMctrayPJdC8pDlxXh/hVS9jutncLdc2"
    b"lhrd6innzC1lOw+PqxU0sRgp7RaXt2/O4ne52KOdyPPLcXWLH3lImPMK/+7k1m5Odsuc2rnLuI68U9qsFM8OuhuVuYXFxcqCWmg/"
    b"qHcTEl/M3bx78NTi9PFmqZA73jCMndzeWX1/fJ4fs07bOzf7WVnaa2RKreODx/H1xHzmOBqv84ldO8pv51PnrdS2YW0qijvRTSjF"
    b"zvXU9tziXSOVfVrb2ajMT+YP1k/2W3pyVx2peCtnse5G5kmd3M/FnFrRsXZN7f70Qd57uto/HSk/bS9qW/Hx6lxs6XBLcqW1xbns"
    b"8+Yix88dOHbRlVfOG7yc6UbPx6fE+tHY3f5MdXXZXJ6c3DhYGZ+66ypGbnyt4G1UbGbT2VRcqbw7sOKL7aMrQ5m80fVbfVeSStn5"
    b"wszUpN1cX5uaW4ieLzy0N3nj/OFYSXQmz5rFpc3NpdiJuJl8Wj6rCK1iezK9V1k87DaWpuT19eJ1pzS5M7nUuvV+GnKxdh3f4NbT"
    b"z3sTa6e7T6uPY/eZ62U7k9853Luf2D25OjhZ4PfMaG4mMbb9cLO8NdaJPXOL8TTKdabkYzT92e1URxr81VIluRJXxx6fy6dzD52G"
    b"rV0pB0fVvXU0AfPKBW5XChXj3FpYnr+tN+asJcN55p3G/O5R3uRvue7+0eH1dt0Vb/REUiknCrVuPm/GnXLMScbFUwON2P5ia26y"
    b"M1/YKVnVs2RlMpl1a1ra7T6stUROKbYmvPnVwvLxwtbO3U0qndg1lsek++eNlSxXUWa69+dnws195UlaFcdPx8c2uUWtuLZxUOdO"
    b"t+KTq7nt2+RqevVJ4a93nWZb2bwyD6zG9oxa3Z8/a52NCKUsSqH3tPrOhFfxk6wWDrbXxMqic7YweSIYkyuZ46n5vezp1thNdK9u"
    b"rWwcP+4ePyfmKnf80emScTi3tVFYUVYy4+Ji6z5rrLlX6mFze/MxqmcnTtpX7b29+tKiNKVs8k01Vz4zd8Y9z75bXU27fHl5JFVp"
    b"yUutzbGt2lS0nlUPbk+3U4VNXbi+cp9v0lGjVUuZ5mHt8WYr+W5x4jGeQ1ZSkvfTqRMpkdDlp3cjXHPlcOW8eXC0Uuru1LeyUWEy"
    b"c3M6tuvVcnaLlbvVu7HnyXLiOjcjyNfy+tXu4/XZaez0oDOfHt/rJCrHtdRI7J67cxdzT7msMS/rZbNYqeyNWdz51unCQnp3735n"
    b"Na4sLm4uyVrNXCjHSvrZ+r18t7H2NFbx30Htbp/Pr99sVevC2e7NWDkpPI2NyA83Uv5drlAfW9ybFGfWmlPy2uZW9z51uKedPmjz"
    b"d1XuXK6OnMj3la3o+cTDytZeLi/vzHfHj0+2loXu+cEGirOpLSu+MXnHexqYP86etcfrJzv2mdEZmSi5N9v51bKrX+lP58/71wfX"
    b"5+v8CpqB6ucxJ3Nw/3Qma7bduutc13bvSpUZtWOfTKrWemN/UnDcw6I2F3tyWqtr2cnq/arb1B+v57NFf4Zv3Fa79s7NYSP71BBq"
    b"B+Vq23p6x22XJeWoKAuVeKu6rFrFw4Oj2w1rSxrZyS2e5KfQdKO8stE8KB3q5evjZr2+WjjQ6wm7dq4untlb6XfPe/XnibXmzVFL"
    b"937oqKmnNoWb7Eh8y9qeOtncaG6N1fmzzPWRNRfP7m4Wd7OrDecpc3WwmX3cit5Jm+qWbBWbZ4nGmZy83Ul17RXhpnu3f7N6fS+b"
    b"nfm6ItrL9/enm/fna9VFpK3Sirf9MjGf3jrYntNv16d272c0Jb0qLZ3NWMbczW1xMSvXxPXs0n337ug2frd5tHO4NaFwt+3no7WD"
    b"XNpZVm7ny4srru4kdrZiOw+H3MxxZSRX3t0pjndvJ2vPJcl41zzzzo05qc4rc/Jxtbqd25X0u/jylHB8blXW1/ZXRxJrY4I8ubC0"
    b"WijK3bNmN3VU3XQ3knPKeHZMLt0ezGe218rRjZsTdewmn1kau1vaTi1vbuvSjbti23OrV+vmSr0y4ZVMra8eCOmbNetme6JlJozx"
    b"+doeV0vup8ZnRL2d2O8uRrfOb7ubWjnXLpTmirsLtxya6F/Jm89VNXqiuLvbI6fW0nwrKT7q0lKtOpI95t6dPKcaMXFPaLtaob7u"
    b"HbxzfLywNNO6nhdvxmb0+1UlWRK7KWXz7OlgfXJ3+VrLTLjzperyVKx7EOMXSofPBb0d5ybbexsP4kbZEkuN6ONIfK72zsrs7+wf"
    b"7O8mcie3iluIxycOitJaVV5f9BxT9O46OS/d3U3u3Vbu67nu3NLzgWRYz+uNlbuFcvrufNydOLzT5scSayupMbEwk76uaesxx3x3"
    b"uFpZW1ydUR+EjbUtvfxuT13KF58nY+PNKbNwljra2+zE0ov5+pI3E1lcKm7uFBYXSyfW0Up8uVa+M8ot6TFbPdDkmUT0XbZ0u7Fz"
    b"eNPOnx8d7iy/231WpzSpszYTa55JJ+9yibGrcccwNrSnlUTjxp0orGsn9lRn6tauS8XTWs5VTu68xYSKUN9CufNItJQudtZG3I3V"
    b"uNmcWncWUALQzu3ks3t3D7mkPH9d2p/hTxbdxFlnZqN2XVQnqrfnheLe1ql8Fh2Lrxea15o9cTSTNg8NZ2yhsnGavB07WNZX92ve"
    b"DH8rZ5WbJxVt6nymuBNr70rt5OT17sSVxu9m7lrjJ6dlo35Uu57YvJtLbz5WFq8SE7L1IBQ2T9db2cfa+Y10pDpuOWs92fU9dfts"
    b"/jQuxPSKvi6kc9eLpzfvVuqeu30sGKnn+auzaOJsYvNge+ws27Z5oVTePTy6r61vnj/bI4/lx/TJzl0qu3l/8/A4Lj/WTncfF85X"
    b"z+41GaXP9p1xv/wkNp6tfZPrLrc7Zme71Smf5c2JXeVp2x7zlJ1T1u6WyyV9dXcptRhNPhxKD5NHmevWZP2RF8bjSTc1rph77Ydi"
    b"ej47kykIz5vjJ9q8K0XTW8r42kpue5NfnXBL2cPd0/1qRU+t7hVFZ+Go3Z5fTdfWtd3Y3DsvCs8oQmn9PNNdXS9359dt3s0fNlZ2"
    b"ufvF5lN6IbViTu52Ug9iW87Wb6cmxle79vlIo3MVX5jY2IqnRlpzV8LKfkrbse2rOC+sb2/sHvJ3rdrqejI1sdDJLOyVV/e8tdvq"
    b"xF15zjCPiuliet94WlicWi8V8/dqzUyunnauzLODO7NjH5zY+Wijua/uuO+Sp7Hi/Mh+atm5z7vavbl4lHiINeqFjfNMYv25tutk"
    b"zMphvL19Ytwdb5VzFcdLpPOVbW6uW9zKRTkum67wdje9d3w0d71xmzrbq3Ct1prAcbaV+eRN7M0bq2K0WpGDLXEWN7YdN5LPl2ql"
    b"dj4fbTkVdzpiG20jYY6OxggE/FdyI6VWqdZqGzXLiQLAdKTVbjIQGBe6H0ngj7dOzarbTnS003ZntNGYDwddvM1TSPO+7RjNpnGP"
    b"USLiPIpQtma0HYYepqcehrdOt+3U7HBju1RwWm3cmGk2FkkXjZtOvXH/rWy9VtgqRb74o5+//9vvfvirf3r/699//8ufRqzmfaNd"
    b"LzSNRvH+t5/95PNf/5cv/uQvvvjVzyO79+1ivQYyi7z/yV//5tvf/t/f/j1WNEWjVXRaSEKRWr0d2a7XnIhRs+G20W43o+TxdGQU"
    b"IRgNiwzTikRBgN6uog/a4C0Cj8ZiA8DfUvGA+FrRnjxCwE2n3WnWvDZuqWZUSg9OtAfEjEIAjQ9gIq2oODUEg/4lYo5MRbQggjjC"
    b"MPppV+NGB97nuFHUJhqVlcgMg2Yiokj03/5mpNu37Xqe0KYh4ZmlAqNGpVtE1AXXVUWN4xUlOx3hupLOSykhpcM1rwqSJGRUuM4k"
    b"tSSncNx0QDoR9CSpK1mRS6VxC0XkRS2ZhOtlUcssL0sZuE5x2RS3LC1f9shEOtasV0QhejsdqYUGlAo9Gr2NzM+jp5GnCLpcWIhE"
    b"RQEJoBaLxSKTCG2W/uc3duvNSN1FdlaLNI1awYly0z1xTYOcgh2ZlbpVptZ2gRrOQuM4grsMgN2BnEo1NP7NepWKEze9KM2WELx0"
    b"6ckWU1AK9K9I0xEpFkQIUNc9KF5BYFqINvivizq+u7hGPPPKZSRHr3W4JMIjN0TUPy/H+prfvTUaDTDuaNdv0cWg7FdBjIXw8YBQ"
    b"jfkdKpdBeQd7uuNBPAjSoxAEEmZRCYsAOT9zOmIhzzQdcaYjyEUVpiNFhKl0+5Ko+oYQ/mtfo3ZIj/V0WpJ5HdzJdWQeySziVFoO"
    b"PElqqp7Rkn0tWy0gnvAeJR+IMF6IISYc9Eduta+nEcKJiCiEFA+kNACngHACZk+qBGUfINK1RMRAUCb6s8JURw3UlYl1H64sfGXi"
    b"qz5MhQLC5CAsLvor9GFyUCsXt48+O8BBoR9Fuw2SiGL9t9EfcBFHY4uGdYix9VoCv1FEQxwNYBxzHgdF+FhDG48/0gJwoOiKCAt9"
    b"15GtIpkhkvraFLGeIG1xUJuC1wZ956ERUqQokOMJHl0DtuB3Xo29QBhxithg7oNgWBWRvdyDNj6glL2EXFd0sB7HGG2n3gwlA2+v"
    b"66VatNvzyVLAb3QBcekWReFuu1QFBitG1bSNiDGLRg5pAXKGPDCDHG3Koy0Go401hEPhI+brDoZ984b62WitU0XZRrHktqn94OvI"
    b"RAIp9RsS2nedJqKiGmkXHeQ00cNmvW20S/Xam4BPRpgAOcEFOgU3fN9MbocFTMioaNHuLOKxPR0p489YZGYBPglFECJJWGyhqzLC"
    b"EK2BM4oF++/i3nHPXdwvALW8Ll3X47kJscWodNCgWPVOzeMbXzN8V+rg3TEgICZckAb4OXmysJAgN5l7TwlozNyYTISVihKNH/t0"
    b"vUiVIg2kSpF+N1R9hLqC086XUeYMyVMUXUyD17UpjUhr4X4g5URRi312MSsKlzB4zn3gtijMigo8AHQB9YeLetN2molPKqV2u+J8"
    b"EkQoKrMeQpKbYi8FaGDseYWMOof/Q2OPQbA7QoBgAjxWFA9eoIkSAskRGHQTR0Ob77V9Rv8SXSL/vWGlBQklJS72lmbJyPPYQtCq"
    b"CTOj1AJbDfQ9j1OGVrTqtFpGASkA/p5voXwyARlA07nplJpOvmHYdqlWSBw2Ow4VPZptOM02TmVoa0j7eu0jCTTIEeRCIHcO4WGJ"
    b"v6Ctad4CSUV/wsL2whKJXBpmBqHNN5HW2aAqUZSTlymVIVRspA5F8XAQb12ULnH+gEaaXA7oKm/Va7g7MJ3a77xPhBN9pR3jgRSq"
    b"RrtZ6kbbaIpEG4+OjkbS9dotGo0WClu8MgOQEWwM4Mnq6KbUlSKk5VvcIDAAlRLSF0Dop46xIUOAeyWpIyapW29S/YKQw9Czj1ED"
    b"OTXnLsLQc1dqF7E3dypO1akhihGOTxz7bZiqnj2XkClcE4KmifAg0OEOqSoTzgRCCfkyWDY9MXiCCUirXzY9KlqdKkU9Hbm49Hsu"
    b"dZEe1goVB2lCpVOtAV0lzzlBKnXBXaKRRCwYF7x/JfhXIlxh6E4PmtiX1zKBEOUiOPxG+9DFKCw/CDbUoQcrDIINkeTBioNg6c1I"
    b"h5ECYR9NNz9uBP1Ca4HQCK5S7Tb/CnwcaCGzjkFbfRTt0MEC8RP++iVNpEejXB8cH5JcLDx8nfAY3YYHohOW9i3x70MofvOmlTfr"
    b"MBEzP/mEJHAXGN785NNuNvlpV82g+bn2aVdJfdrV0592Zf3Tbkr8tCuh75yEvmc/7YroXoZDnwhOQm10Hv3pn0z7iDj0UFE/7SaV"
    b"T7sCutZRo6yMgBFyTUCdIIQCera8jBChZzx0iL5r6L4oMog01JhDN3nUYxZRkIFP1CgJf6jnJFCHYGSENI0QcAgmi+BVdF+QGUQS"
    b"aqCiXlKIBREBJoE1RA2PkAiIUh0919DzDEKQQvdF9FxBiJbRp8SyxiM20ohfEfXKI9IzCCCFGsoIaQYhV9D3NEKQRog5RIWEkKTR"
    b"cxG1S7KsLQPfqNcsaqRDY8RCFjXmgFKQEQwAeqahvwzqcBkhlBASGX0qAitsBCwCJSAndK0BdaiRAPJClKgI4TIMBKIii54nYSDQ"
    b"dx7BczyDSEQNBNQ4ix4qgATJRQBBAisI0TKMHqIwiTpLoT8dfZeBfWgnMYhUGAkEoKKelkFnUE8aQrQMeoKo0FDDFFwDKwhGRbKU"
    b"ELyMYKU0g0hGwEmEXUEsKAhAg55AoAiQQ9TxCAkHFCBEafQ8iRAlQWagVxorI9SLCMONHqaQDDKg6eg6jZBlEKJl9JeCRohyFWSJ"
    b"riXUOY++i8usQiJEOvSCepbRdQo1VNGfhJAKoISITQ01khGMgJDw6FkW3VNA71hhC4hsHbQVIVKAMlA00B/U6zIoHmqURNc6utYR"
    b"kjSCFVEHMlCbYvUIBAhIwBxA8VDPaVBCaISeZdE9BZQVfSaBSvQpgW0CIlaPZECCepVBAUGg6JMDpUP3U4glHSHTwJBBVsAmIAAv"
    b"AOqhsCaCbmroZgp6B9MARYRrdD8FbIOmg3qgawF9ptH3ZRA2gpM4lrU0uQmjBUYJwwz6o3vDLhAtB7chUa0HtwOegksyiDIaUcoU"
    b"VX1QB3BsoOWgTyodVWAJtB0GAEYQjD2gkOA2QHPBvyyniB+CAQDZgFA5OoLAKqgB6BzIFRSXyzKIwD2AloJ5gDDBP4FxYgMWiJzA"
    b"E2C5qcRbgAEL4H5YRCBccGSgL6ACoJTgEcDWRJFoNegQaDi4YFARMFxxGfw4q5ASUbhlgQQC0FxQNnD0KvUAEBjA8YGZgNNLisSY"
    b"sxnW1lRi2WCk4ODAeME0wARAk8HRgTKC3wY3Ak4NnD/4MIUVNjgv8MfgnyEQJKnFg8uFyALaDY4fdAy0HpQUXC34JI7VIwg3YALg"
    b"UsFFQDQB7wcRBAwWfDNYO8Q48KLgQsCHQ9gKxDUILaDdYKgSRxwWuFfwkuDHOYUEBbAz8FvgJUDDIZpkWRMBFwquRBFIOAK3C35H"
    b"pgERgiaEJoi8ELLAf2OTAfVgXS0YJLhQiKYQLSA6gD/C0UIkMQ88AYRp8ArgdsAJQnhPsxSBAarUV0MYglgGPgm8gMgTH40jsUaC"
    b"AIQsiP/gk7SAjHjiEiBRyFDvB2EaXAt4S4iqEFnAt4PlQ9QBNww+LM06NgjJ4Co4nrgTiO04gdCI54SwA1EDvCcEB/BFODeQQyEb"
    b"nDmEZ3DmEJIhjkFqA2EcvCFkIRA0IfWBBAP8EkRc8N+SELI1oAAaggJiu0sSdQA3C5oMhszTocdRmfdiH6uQGaIXoICg4VhXMsQn"
    b"gaMHFwOCBzMCqwclxexBeGI1GzIxGFos6CwxTrByMB1wIWDAIGAwGxx1BcIuh82FHX6FKBzWnzQZNZBbmpoCyAJsEISO/VWaCBpM"
    b"JKCQ4CIgE4MRgaAI+RB4Q4FGWfCEoB44t+SJrwafjS0gkLHxRPHA6sFbgkmARoN/Bj0C14FHK0k8pxdtNKzlrGMTaYTIUnPhiBcA"
    b"X81TZQSTWBaJroFbASUFnySziMA8QE/AQEF7ISSBs4fIAY4eHBsYLIQh8AbgZsD1gokIAYVUQENJ9AC3iv2ORj3nMoky4DlBObHW"
    b"c8TdgvWnkqFEC/wR2A723RLV9AxxaFkansDOIDxB4IRgiuMcO/wQEcBxaTTzB3cKkRaiB4QcMBvw3RBRsNOXiTnhXIENR+CbweGD"
    b"Z4SQBLELrB/8MrgYbOk0qmg0fEOYh5AVyGrB4rH1L5NYBdECckoI3eCGwc2ADwIHB34IR1uF+CcxHYprkBtCKpOiDg48IcR+8JzY"
    b"2avEe0K0hZgPPh3cyjLLGp5TCCRaQJhWaAiHEASOHyIvRBhIMCDWQQIBeQEEVI6lCPwPTtZV4lIhWoBD02lSAW43S/NscMM4fOkk"
    b"KsssRSBcgeoKmAMWMk/kA4YJ6qFR9QB1AHcDbIKrUVijBSMEJ4UNlyOjJFJtlqhmL9O4B64FfDvoG/ZTKoMIzEGgJgBOC2e2Aolt"
    b"KZWyJxO9ArUA76jSLDfJOjaO5okwOuDcQHvBQEEtQJshHIHXhLgn0akEDBB4i0DmD5at0cwVtBr8Ep6rccRVgGcEhwYODsI0jBZY"
    b"A1aZ5VAUgdECpy8pRCnBM+JJsEiUE8wDPCj4JZ5ObsABCkJomgXDC74aogjYHEQR8EOgCqCk4KuxbvHEU2KPwYHvZkdNpx6P+htw"
    b"J2CkYHd4+klnjArN5MDhQdQBZxhwbKD24PXA2ePkUyFWrtP5GngGiDJJGvfBCYKRQ6ji2ZANbgICQJLO6XFarJN4hz1ChuaWCvHt"
    b"EAhwco/n/yxrMgkvYOXgxMDJgW8GO8PzNjo9z3jTCJoaQ4BMszKCgCfRmSN4QgiK4P1wNpIibgNCD7heCIrgQiBMgduVWYWE0KxT"
    b"4wRHBpkbBAGeTiNwCMqQOAdeEeYq4IYhsAZySAiKEC3A8Qt0lgReE5ILnEdydI6WJr4KXAq4GvACEsuaSGfYEPclL+OQaeIuk2gB"
    b"+QEETnA34EGzGTKV4ITQNAt8skrnI3jhIEXiGqQ64HJ1OikEfwQOT0kRz8qLn1zG3ryBNTJ/Yclf+OQ52KGg5UXJ5YP8sRila2ZN"
    b"WP6GrckLfjrCTUeEabztD99EcgO+oU9yQ6DPPMjLHhJhABYBf0Pt+FdhwTs2LYwHPdIRuIT+ECB8iBhYnY5oGI0CBQewAT4dgQ8O"
    b"99i3r8vikYfhEQNoeP5lPCqLBogbhkf+CD2v5+vyzbB6MMNp5fGGWrnYrNfqrXAt1h0SKd3K8UAikxER9mW9rzORaO/JjBQqB6Md"
    b"wMI2uXoTfO4pG/68CPU5Px/RZi+DDVgN9a+HNAy2rBqtttOk1JCSKKfbMOiGUbiMDXZ28GK/5bS8Qipv5yWELtSUGAS+xIodIu6y"
    b"D1oIgAt98MEGWMl7LYjOD26DB5zhMVQ2hzUBb7O2SMWVZXCCbNsW1EZpgmhbsqTAtaVLAidrIr4WdE0QZPdyABo8JD7OoXxXywHv"
    b"0msyeK8yFmyI/pmKSG+CN3u7UNXydEDzAq3jbL+iEOthwdt5LbzVH9ipY/cvcLlMcLeuZIMeSlAFV+oVBXj/lZH1lZFNlpExlkVM"
    b"+wVqgbwXuYC9TvaLwH4RmYH36jSx7cGman+xUZnjYH+ZGQwoQqBsTcIWM+wn92zuosxf9iPhPcWiMMIAGCEEIw6AEUMw3AAYoBeo"
    b"pvURgUo7QjYaLiEoBF86Et5+5xBL9BYSfohYH1bGsHwAlh8Ci8sBykIAlhsCq2JYkYXV++prqmXCwVILqlasqtMu1m3fOludKq7L"
    b"jIYKYYmTCurqELUU+YE6WQpUc+JCFqwguKYQlBD0Q4I6BSEIBSqAQJ8iHiTWUgRHa0B8QNADBP3Uw4lVGBc0AN5glVQNVAK1CYKL"
    b"l+CrRQCf4YUQvRK0EEMtJNwBDy1C9MgALoXA5V4HvBKEVwBeDsErGF4GeDEkGBXglRC82pNjkHo0grCRhySOGhIVZ9wNPBV5eMyH"
    b"FcaPkYM1ht0YJcXa4ORmBxX+9pVfv0Z7ymVS1+LtQX9Mq8YijWap1o6Wp4MKMx0QE1agGUXGZS9lrEzh8uceMHfJKiq5gVqLIqkV"
    b"RBSiIZK8wio8UkNx8WFcQUooKcNaC+HWAm4t+4RMETqGYxDDGESMgVd9FEh9qHoORSKFkUgYie7jiKNhwyo4FIUcRiETmfaRMVyU"
    b"ShiFglEILApsOPxQFGoYhQooeEEdNrLgFNgoTcveEYJehuPUcHU/80bBNJQr9tS6UTGQhjrdth+UAl73TaDsGqdCPdVvNJ3bUr3T"
    b"ClYAgxH5WEkBFZhUoJ7Kfx4ysG4gXQlhmfY7jA2sCMfkU4ZJi2h3AGTLq7DG34IADEf46Ztw0PHqCQimGPOWRS8qtXDNedHpRj8x"
    b"BMESRJOTTVMyNJG3Rd40bdPmRUG1ZFeTdJ03LUN0VFuzXUFyZMGVNVM1LIV3BYf7hO2B+JLRVqlQg+RtFHu3t9BPrO/dBpKFD3SH"
    b"A3zqxQw/ewlFxIN0h4qSaNCggfMpMzmOG2VgwrThB3nw3E541tDD2xN5fyUZg2B6wFTkgpuFsn5/6hAbSCKPSAxURDFYYx7Jw0IC"
    b"zLHDRWnEasx8P7aBwQBoEF9DQ38nUKiLRHL3yl6kr9oLTqNRCs33p9AhAoYMR1DqbEGTp4cBwoNvF3zl4YaAK80GR3yw9nwUFULT"
    b"70qHyo5558ph/atVahSdJqgxeNm+N7iYklDkg7GglTdfwcMGlLLX1xAf2wMIv3tlBb0s7YPKhXJErT7cSyysbRhZQFC2VX3J69rW"
    b"UJcb7uwreN//j3xj0CEGRRMe8sEDzTynA+4BkSeD3SHT6s1QPxuQOoutz7aDtsCCDjeGXq+9kRrqQgf2PsyHkoXLmXBy3W//HyV0"
    b"kAMIqmdQ0zz6BUR/6Sux8BHvGK7KDCB7lS8dwCtUTL/pjwJ4Ya8XCYZ3NYx76bXcD+7aj3SDex7Wq/yVZf41FKIvAXjRpQcZ6K07"
    b"BEeG2Dlyj1aoUL00vFB9LGJ5jsaiL+MEatg5oBIueO9C8C7wpAhfWQjMu2shyN61wFwHVrAZvaBkM4SZrbCrbsVey9BHCvPZ4nzk"
    b"yujyJl5+JUaKkstrltCQEvcT663kMhstylBq0aMgPaRnlohLIKz05v8XYbwgh5419Yvgd0kFs95Ib7JL51QfiTISTaRq6JuSp4u9"
    b"G3z4hhC+IfaN+H8kt8wGiMfxV2A4zG+Y3TC3hFlgFN7DS5eaVqdiNA9AxWH5xyy1PWbhMpIgHxPeQhpeWEJfo0Jkaspfs+mglAmM"
    b"IIrn/hhHH0zTaXUqMHsnwHgJyX+1L4rbxIKv45EWtPAf5zKZ0m3JdqJ0lm0VO7WyR62PnmaldL8LUhuSEEa+9S3aYsh7CAF0PZRe"
    b"Pjj4HW1kK9DTbBS/8xSjXy/Zl89CeyADuctGT6cjZ9ORc58b+kbiaWQyckZfrz2FNZVz75WVlZeanOMmZ/Ce4/N5zGuyOqTJaSQX"
    b"OUN/5xRubQgcwCDgJ4o09CIb5iMbeGl1C8ejdniITCSrfu2LGuh2Nkobw1vSW+gP3lNqxd4MF93KyjfscmVIl0N7XF39hj2uftUe"
    b"19a+YY9rX7VHWF2r2jK7pWEVHXhbr1PFL8QLnCBwksANMqbADhvORiciwoAtr7ZTbYDX6GEmC5i5Xl8BeJYCsv4I7+swzZHzYV6a"
    b"h9eVX9Gh/NU6fAp1yIdWSnsPc4m+Fz37AICiAU8m+5v2Hj4l6K5JqCuevKrKDmqPrTcHxwLZIDZUw3EdgYONYJWXdJe38QaxpDqS"
    b"ZXD4SA5HN2XNVfC1Lpq6INkO3jhWeMnmXBmuRc1wHc5x4doUTNOwVdEvdkAoBAn9Z+H9Zt0WDcfSTbi2XdUUUVf4WjN5xZYwKa5m"
    b"WCJvapgsxdQNncPwIm9roujg7nVZdC1HkZhuRFmUddnA6CSF0y1eJM0UXZA5DqPTLMXm0Fe4lm1XtngVc8ZbrunKAobXDMk1VBeT"
    b"wvNIEKLsMN1ovC66uoa7UZEENVUUCXWKYUo2EYglcJZr4fNNDMXWJEkmMAavIVLwjryqa44lqQbmBiFSTEFjulEUS3JdHY+HzKu8"
    b"IkkYhW0LrkUYM2VFV2wDM2CajikaFmHMkkUbmSQGFwWF0ywsM1VQdVN3LKYXV+I1RAYeOVe1VV20icxEwbIknccMmKpiODxGraNu"
    b"HIQHy0YzOF4kgpBNR0fDhu/Lrs4ZqhwYGt1UFNHiyHAoqmiR6gPV0gVX5iWiGaqtSzZROsHRbN0wCDrV0R1DJ/I2bUmWMVmIeYeT"
    b"bYPpRuIMQVZEAXeDRtfQDUy1aSA9szXcvSRLgqaQogjRlW3JUTUCr5qqbGNw3nUkw8WUGLJhCooh0kwJOULwh7ditNoq0Jfr87eo"
    b"Q1K34d9BFNYSXOC1+4QP7R8hgLMTcjzOJcoX6I5syIUGziJp3ZJdSHLwADJk9LXXKQ2OaHbYxPkPUw4B4KBzDucKrukdCzDdB2Fp"
    b"pizIKjccwjEtwdUseziEavGcZOviNHuWAM2rPVlEfWHEI0qMLRpAGdZA2nmke5KmKC9Qpsm6ppjSCxAICTII5wXaeZtHiiiFaId/"
    b"k5Btg2hhtNB8uSdO/DjlP+bpY0+W+HHafyzQx54g8eOM/1j0kFMpErnBKiA5WMZEVykiS3SVJrMVdJV5w+4sIfW8mPVOGNryNoeC"
    b"WTNMT9/4c08oFKDVR7O8ctl7IPQe8AocvdB7JPYeicKspDGPpN4jyav6Govs40oQn6NwkkjmnTyZySD7Q+rO0YU9m4Db070zfXxw"
    b"PNGBEjkEz1/GiPxMxUTO3jZ9UaHWpBuCwG+Np0U86U3wWrsaZ/LIO/giz/r5KEbgtxahtUD6Fr2XrF9gTeqxJr2CNZlhTabwLzGj"
    b"MMwoFP4l8lWGfPUV5Gs98rVXkK8z5OuvIJ/nGPp57hUM8DzDAfrycRZ4occDun6FeomsfomvYUNi2ZBew4bMsiF7WzvAR3haQ5rQ"
    b"5Q2ZNFAYNhD8ADbo6odO4FWGCQQ/gAm6OAKxGRpoDA8rK4N4EKgpcKSBzozEMA6kHgcC9woO5B4HAv8KDhSGA0F4BQcqw4EgvoID"
    b"jeFAegUHOsOB/AoOqD1QFpRXsEDtgfKgvoIHYg+UCe01iiQyXOiv4UJiuBC513AhM1yIPGsO4Tk3aSISc6BdsFaN4AdwIdKgwZMG"
    b"rFGjBgO4EKk9KKQBa9Orq4OYEKk9iKSBzIzEMBYkhgXlFSzILAvqK1hQWBa0V7Cgsizor2BB67Egca9gQWdYkPhXsEAtgvAgCa/g"
    b"gVoEYUISX8EEsQjKhfQaXRJZNuTXsCGxbCivYUNm2VBZkwgvCpEmEjEJ2gVr2Ah+ABsSNQlidBJr2KjBAC4kahLEdcisXa+tDWJC"
    b"oiZB5CSzwXoYC1KPBVl4BQsyw4IsvoIFhWVBegULKsuC/AoWNIYF5RUs6CwL6itYoCZBedBewQM1CcqE/gomiEkQLhTuNbokMmwo"
    b"/GvYkBg2FOE1bMgMG4romQRM1KJJNLE0AnsPkRzMLS9o+TdM16IpBGQOAqL15DBpi6YRkDUIiM6EYOoWzUAt2iAgr+6/tzbrbw/6"
    b"k8/k4DclEMrU0CfpoU8yw967YOmIJ/yFXbraO+RkOWYJkQDSTZhuvRk1keRNb4XXFAPM4e0Wnu50hJY0vGfMRq9I1jVMnqzkmoJX"
    b"sOwd2yX2zg4s3UZDpUoD8JNTlkOLz5MRfsDiMz6ME6Gkpd85uJHDN+bnYXEi5634vrCejHE8RykWtYelt1hM8PFCLHQ2MvonsH3C"
    b"cA0VVMA1nAOYd3kxetNxmvf5VhVFAbNu38P4kUGbjrRb3lXw5S/cBxUbXqwXOV3QpiM+qlgfGEg3iH4wjNclVa3Sbf4Wv5QQxSzB"
    b"AcBTaBLEx0AkOlESNEBWkYqbgMxgeGg5RUqWSW09HTOvQWDQPJ3Az/Icae7zzbA2XEqkA6cS6IIf1gX/O+tCGNaFgCX6dfCzqtg0"
    b"Si0nsty1nAacqRodrdVpB7ORUTg1t42sFn/3dgK/kRDpqXhtjqdvnEmGqslkodUULc61Rbxua8maJSsaffvMMESTLBW7sqEatosX"
    b"bHVFtATHpp4XqAGkgPsCk8YuIJJnUQIU999djJMXSfylRH+NsR82NuDsTdQX3RhxTFORXMMla86GbVmYRMsVeU018W2H43lRc/G1"
    b"YnOma5Fr2RA5xB9ecDcl3rAVkawvS7zGOWRTwxVE0TEVN/hCKCw8G7ImWXht2rIskbMtlezH2LxtkmVvW5YVWSR7MCpnaIhMshyu"
    b"Sqpo8QJZyVdcTtBwX4LFqarL4aV020AYDZsL9+uapqa4Cu7XtS3Jcjk8hIqmGZzA4UVxR1EVSzEUsouCuBI1vFPAG6Kl2RzZE7Ic"
    b"zeQUfF9B/Tg22bgxOFkQVF4N94vY4w26FSAImmybKuXRlGyb9KWKiqspMqFHVjiRI3QqvGo5AoFxJAGJV8U0GBLn8GSrRJYkR+JE"
    b"IdytptmuawoG2fZSLN5wyNaAJSmqQcQmm4JomhiNwyM28MIz7CQYom2RUTQcUVQlm7xGicSBBo/sGamc4Kqy2SdlR7ENUSEawJlI"
    b"yhK+lhzOhREgWzRI23gicUGxZBF1RzTGtBAYoUGSZVXWsKQkQ5BV17bJqCDtFIw+dg2TM0WTGJ9oy7Zrkg0XyeU5URHpNpFqygLZ"
    b"fJGQ2FyXJ5I1kTKLNu5LsQzQEixlQZOoCWuiplquEe5Udk0REalc+qYlfmSfgwudnA9N2M0OsM7gbscAEyYvxTF7C/jVNZU8bBh2"
    b"IEWhr/m0HMf2f1sBGb9rkH0iomVYOl4W/kLFD47kocIQghHwY8LpxWVsOhI8hthrj3OHGterpTZsIoHbwJYR49bCW0p9L/AO2AMy"
    b"TENyLa23exWb9h8qyB6Qsanswz4MCjIq1+C4gRhEiXNlXnBfwKBrkshJOviqPgQix8mcpPb2eQYhEDRV4gVZ8LeYWAwCLwsSLwqK"
    b"xDxkt6BoTbUf32AOEAhwUBTR8i9Ba+Lht2QiHNf3fz5ieG+/2CVf2XvJKJQdSbEX81UCwrz9VyLjH1IsklPiSmKvRK/34xCUyRJY"
    b"AmpPpzvhuoxAYYZdQmqO/pFIkxJ948+7ZH6noplHYOS3DKK4FS/Rc+/JVwGXUMA1KeAINBR6DfFJB0xLyfu9CPwFvxLKMVXwlBkO"
    b"JlmEKB1e/iHUkE+BgfYL90tcwEf0Y+TfeIkmTV4TEZmx6Tz85APJkLg8zHh6tjVNUhSQ0jT2VTDZJSdYkDMuyPkSCt5pEPBZDjKT"
    b"EfrdSV+7O1wbgPshnYi4E8HrWRrUm/j1e9NxDwruQSKnUeD+Ody5Mqg34Rvxpnq9kZMxOI8xcYgk+W8qSdKnTM4kISM2XJLcN1AT"
    b"gln1TgkRPFFS/no1bgNfGg+ZshaoU2z3+QU8IUMkgieJM8EBDjYOWkdgBeAT5Ew+CVICnEEPsD08jfviFe+9C1IZ1VtSaPsrB3Sp"
    b"4TXLC3RtoXVnNJCUo60myvTQPyBSEB6SU9swK07epfUWSGrt+0YCfsaJCgFluL7nJS82F/EdiuVi9vJjIkQYiM9FTbzNOSjFzvk4"
    b"SjSOABJc7M+4VY4djGYeum5yXBQRget34ZOnnwL9FOmnRD9l+qnQT/US6wblPMai5xn0XwetR9YQ9AKD/uug9cgagl5k0H8dtB5Z"
    b"Q9BLDPqvg9Yjawh6mUH/ddB6ZA1BrzDovw5aj6wh6FUG/ddB65H1Enr4yIHZXhArgaSiV/uIZqERmFfYyKphDgUlN1A8BxWItoqr"
    b"LAlJNiXJpiTZlCSbkmRTkmxKko1ZehMwaHwEAfD7cq/T2GYHsERo8HC80B7wg2H2cJByEpszJE03Rdk0FFVztABmwcf8AlboFWwy"
    b"jFk0HdlUXd1ybUlSZCmAWfQxv4AVegVzHMK35ON4oT3gB5sbgkP2cbzQHvCDYQ3Bofg4XmgP+MF6huBQfRwvtAf8oLwMDh/JN3Pk"
    b"xCp8FSHDSURPhEfYJwwACX52isIc/GghRDqmGLBpEc2mKt4LUd6XC+asG/jKe9AqC8170HwQWvCgFRZa8KCFILToQcsstOhBi0Fo"
    b"yYOWWGjvy4UUhJY9aJGF9jpCFwFoxYMWWGiPiQslCK160DwL7QkIXEn/MmtA8hgUDVBYfHxAfAAgDJGv7AGIQ0QqeQDSECmKHoA8"
    b"RHCCB6AMkRXvAYQ575MT50FygR0aBBNYUea/0YoyXVDWOM3QLVUna2aqrnFklc80bFfVSbkzLDnbIll91QRbk0TNCi8ih9aQB68f"
    b"B9eOCQz8kpbPgNWrsfXPJgwtDHzyCSdHOBVWAzghwkl4ZUCJcCK+kL2bPL6DwMjL1bSN/8xvQP4l9xUPr0zaSLgZAVIwEI8huIH/"
    b"R5QNqfb0Nl+0Wf8KyUS7fBOQ4bDFdkUMjZhqOI4h21BybdlkLVh1XUkzHcuUXFniNFKwzqmCZHGKyimmaZPCa9518PIkL4mOKGh2"
    b"YFERlpoFUeRtjjNcyeXJroFluK7KwxklvKPypkGK10VNdnhOElRZEHiy4OpyvGMrsi0ZksS7Zgi1YaP2lqYJmqVxDm6hCJIq27zg"
    b"Sg6nuA4h2uZMQdRsQ0I3BH9tU/DnHDw/ZGmT5wNLm4K/shnFynlJ54l0iNBcCc4FCEz/Xrte5a9japw3Px/6/0tvVxgZb3DFilKA"
    b"V6S0oYtWQaigfxy0cEXh8RxVw3NUomrB6Sb1wUCQhefOr/3XGxAStulepeeO8vQ2cUt01opmmjDVe/WEM8auILLTTLwkh12k5J2Q"
    b"wbABHeC8AF+I3oXgXfDeBeddqN6F4l3I9G3QEM30F55fniUD8EdWFUDZBr7CpcLBB6HDDxoeBWiUg7/9G5jYe0sSNXzo17R/zTPX"
    b"AnON412DiKNB5NRo4DyqEQhcNVhTkN68+dh71Xg5BP/6ElkYwb9Fx0jBW8z4na9gQIrZhDwPsjzI8SDDg/wOsjvI7SC5bDMDdeu/"
    b"LALnSXmaqoE1Njn8aprivTRKfpoQr69K+HwugZO4XqLYjiywa1P4eCo8DXsT+Ep7aIJHRwi8U7lwsX8U/Qurt6qPfWBT2F6RON17"
    b"iQC/DBBF/8KBgfrLTcGHKbwkeU0l3BSv+wr8y01hUUvjde+ghKaMm8p4yVh8uakMCsAJEue1VXBbBdpquKksD2wJ44DAUGtB0HxR"
    b"4Umu+rFmKl5BF0Ul+OZq980bb+M/PzyXIIHexWGdpBJ6hNNwxDdw0DdxDmBHOAdHfwunAS6+qeGvpInAZByO19DADUliQRIJ1Wti"
    b"4PsaRsVjYNvD4zcXcCsJo9UwGEk/DIzBxqhQE4fwYHt9u15jwoaFsei4MedRYzD9KV4TnyaS4pCGIm7oeJ0RSZEmIr4veEzKHicG"
    b"09wgJGK0JMmSMAbR45ywSvQJrlyPCAE3Vj0B2xiUkCJi1BaGJ8zIXhPLGwQXQ5KGeOsI0OoYXmMGkEjEwKhEDMx7ePzmFm4lebIX"
    b"Peo5b1hI0knHgfdGx8XtCWoHtxc86ZJ80vJkpmEwy2si+1LBkJKnFaonac3r3vL4tDEG3ktTVQ+P35xwa3vjo+D/c56+qN7wklQT"
    b"IDTcknRjeqiJMAh2MvoyM1DEVFwvoXY83kRGijpGa3tDpHlNiIAJcb6yETx+c8GzUt6TKdErhREc5/FAsnFmtvQ1yn9mmR1vWk0V"
    b"mYENb5STKMGCrBqOIeg5ra5CPone04KHmbY5r5RHQ3MtVyAv6jqmLKFZGHm/F+XvgkLeErUlzjJlh1QKaK4s645EczB87ixg8yZe"
    b"4dqd2msLd2ofqdrp2/KXX9jy1wZv+ZOXWMnLtuSFYN0mDOJpCZ5mklIWV7v86C7Mf2ApwO9iL9vgPLfAeRk4PR0Wqw/UQDI5U+8N"
    b"WJJ59l6BDcUzOBJ0lp4sKvW/pBpOmdjtM4LZNFoOu2+GV5GnI12UU3VRd110q4vGp4tGp4tGrovGrYtS0K4OMF46ZXvv689eDswX"
    b"MVL2EB/XbZEMGfUO+2VvAuct26ULCoHPOWWWmbHCR6P2RRevxaBPCe+voQt4JRHfYc8Ar/m74QAwHREUfzuc3uBDN5jzDHwqfWLo"
    b"NNw/mhlXz5CnbKcS9QbxCDarGthLDbQG9SFfDjIv/yxmSgnk6yLHkAY3eD18g9m9xyczkwdEHsolOcaE3HrybuFnKnOOGzmiGbK2"
    b"GnPoYB2G4aLLHM1tk30CsktA9gjIDgHZHyC7A2RvgK5i4enVa5sx/SC98s6ARkRJsf7CXQqnYbD6MCjvrD4/CaSzU9QIlnh7pc5D"
    b"Jq9EXwuVumlUIkGYYOGsj7hv8bivY68vBEWdVoyZTvsb3F6LC9878BLdVQWiPTq7sb5C1/BaAMbSne16KwABP0jbUHREIPlbA5/N"
    b"hrevZwFfLDKzQNzZLPNb9Nj7Eii/jpj+yH1g29774foo/hF3RYJaZH5YsT7BdFcsIVnQA/khWGSHHRIUpegxEOg7LMjEQp0vLCRQ"
    b"pOpvzNDO/Gx1K3gwC/yOMCsMcmRTTy7oc5a+dv3hZ3/3/rMfRRrNertudtzIF5/96Rd/850v//E/vf/+X/z2s79Ejz/8yS8+/+UP"
    b"3//+9z98/58+/OnP3n//Fx/+6g+/+O8/ff+jf/3yB999/5P/8dvPfkKRffnrv3j/8/8V2XLsTst4i3/0/ouf/eH7H/38y+/+2/u/"
    b"/8fPf/VHEWFqSuQjX/zlf4oAjaIQef+zP/vwz//y/t+//5vv/fDLn37nf3/7914aL+8cGjpo85Ad+GO4AD9CD8vxwee5SPSZ8ySD"
    b"Gc27JadiR/G/VEBUWMka/ERKqYZut9rNsBL5PaEgEQWjQbP9USRc+AcWzd6if7IGIqBfxU36W+MIBaCHOpFRIoHRPlhPmwmB9Fh7"
    b"pCaQnHnPyBD3pDMNL5bEBnahSL+rLvyz3Nku3ErdaL+6BzlGas07Vvttw7DK0dF5F0kPI6H99HeBh4DtwrjzczRGOXAZTo/1Nuq/"
    b"0NcK6txJGzheu2470dFO253RRgfhqDqtllFwXtN1f639MTxebsJKrjvaqZVr9btaz9CIWIiqPcLHu+CK0RD5CewIwUIrIigG99An"
    b"q+KkGbL5SqnVvmh3GuCXQdGxhiMhoAwzpN09TSUH0/bbCjUTYiExnDD13wfjIJ17NkfknG86KBlttaND+qV098pS4XxqHt6c9AyF"
    b"qfaEc1fhDbJBj6AWTZdEOJho0GOUFMqaossCD4VrIYjLEM22c1uynCj5mI1sIS+MlOoCyQ9Lsk+GhPFAdS2wQdq/RXE7OmrzqDOm"
    b"X8wLC2DVKxXHauOjPIOgAR7ZJkbJJpBE5wGpFIDIZ9Yy+Y3lswBQQCYsupZjUc7z7XrZqYVxK6HeG438LcrrS/UQZK8DNdjCNNpt"
    b"NC8JC0IbCCUME4I+EDxfdIxKuxjGDdoyCNoqQrZvD+uDD41ezWnf1ZvlsET40Bi2H4ZJgg8NXcXoEy8vhRSi0RlKXmjkUBpQr3Ta"
    b"fSOBIEOD1rIto0nYJh48gFYdBJzvtJxgCwQZGrOqU63TgR2AVh8ELIRQCqGRgknaEIQC3w86iEohNDz11scUVggNk9ksFYrtGooH"
    b"fdYbGq1bODbZGTZgQmjA2j18KE5jfEoYQgiCMMjUMKjYh00Lg0hDsYVGp9Myw7yKoaEp3n1MjiIfliPKCsO6KYaGx6x7qjkIY2hk"
    b"UNiwUTaRrxme1BnE0mBYcm9oD/LgVlWj1nENC0Urp9nXU2jUioiDO6M5vI/QuND8QNTCIpe4gYASN0DDLgfE04Gh2KndRtHf1w9o"
    b"qLHnvjow9WuXwiqPw5oPRqkWXohnYVgxjE/uh5GH4VMY2IEaikOSD9IoDQ8AiI1QNuA389QoghKhx3eAwEsYwx6/L7nxBNlD1nQa"
    b"9WbbR0bNlZVr0F69NOgjGPCB4EOYwyikj6IA3l/CIL+KjdZLKJSPoqAjrgzBcjlU+hIzzq/IVPgBasbLfdmEMgBKGapD2gDoPkuH"
    b"6NgHpQ8NJNwA8+L6bJAfAMV/E9dRxZN7MvdpvcKBvJTdEyQ0FzAKJQsTRmZ71IOwIIGRG+hDWOheoGGcaajPVh40ojQ01sgB+IFJ"
    b"NNZdFmkFuYRay3kBqxpsMFQpcULMQrbssgeJZgfNYfj1oa0GJcUsaLeQh/2HvD8E/mAEHSLbZpDr50NjQXYh8P5Du5WHMwuGIZcG"
    b"NWxVxZBmgJX2zSuHeYDQAH1sdsOr/QwKL5l2YPRRjtAq97NIzHuITPAhDmEmg6bOtmy0ysMURghZlWVUKvn2fWN4PipOB7ICtjH6"
    b"/rHYJoTGy3MxUh9hoUGoo3y6VDMqA3TYn4Nft5Cee5tWeOuHLtDhNB+4wqt0kSe8gE1XyLH/QXf9FbtavY0b9K1Q9VbkSkgwKE7W"
    b"YKZPiqbazVh4zQeeDF8y6kPB7sQGkfQa+XzgxSbkB5DvMGDy9i1gfS6C5qbNltNOHB1mUW9hXADz1u5UG96P/iC3g1LTvNGySqUE"
    b"XoeE7cSG0TTa9WYrER2dHkXCnh2NDVv6Cq5hQR+dZoWC4rdQB7aj4gQlrpTMt7hGyrjDP4FilwrYMt/i8/yj3sAirFTnvEXqwWHE"
    b"H0baRY8auoKHMoWKgUQ+GgfOJiD+9e5NCEm4OzXqdQvbJiAN5Pbpz8EhhFH0h9VoOkKeDSDGy8CHxjuyvobv2SWr3Xt6GTp+HZ5G"
    b"ST+9zWL8u9z+wjLt6m2p7VRb0eA5NfDTUSXvuJ3gMTPk3gWCwHvBgI05lIa2RWrmBbEIrM6P2ihKfQQjhgni9J6gySst5YyCk3wL"
    b"/0RjsQBMvtkuWWWnPQgSymI5jouFxvgt/umv6OgiGj4+BrWU8Qj6AgufjObQHY/pwOFDeRTBmpZEnYV36o1zT6/95ATv3MwGNrFg"
    b"oTRKf9TJr6m7Hlb7CCA9cQFY9Bp21MkGGFCMf1o1MoF/XQJ+jusSzoBCzXq1vh4sLeu7uKa16WDbfr8DNpx6hxj1KKvZTpdRIqfW"
    b"qTrI7p3w7w2XcE1Ir6wimw0UBHo09XPW7YO/DxNONoE+//V/+fCD75B9pff/9Vdf/OrXsNuzn5Yi73/055//2//528/+8stf/8Vv"
    b"vveD9z/6py9/+gdf/ORPIweox99+9oPPf/nDz3/19x9++LfoxvWltxMUEtV9aFftArPu66dXZHcRvUdE33tEXw47rQplDxBKnTzs"
    b"kIX3D/19st4+ZdQdfSRQnGa+G72YnZ3BW/JMlox/Vq1QbxbqtShELxq0cLynnoYWrdC9J9BZo+btRAWDW9APesEQNmWD0REumLax"
    b"t5X6HXhcvOGLnpF9MRry+n46mPXdmE7P0aNQ4fnwi1n/vENoHg8XJXqkYECvW0ws7toc/ZQj/xsNIundh9ojRZU5keek2NBDzKjs"
    b"gs/J+QbBH9RuRaNcV0rCzhhH1QDX7MBck4rcr+/0Hkq4xEdJ4/euPSDyOBb6iRrW1TA/uPeyNVKnFd5qxi9ie7/lLuEaCH8HU4r1"
    b"WZ5br6DhRWEIVyr3rID86jFkI963yDz2P7RbMhK0BXc51JKiz9GgXfQ6zBGKYVdV4IKUeXuzaES7mvRpl5NgRKkQe8MlBIczikYn"
    b"NvSpdwId/jk1z2LrTUUK7G7jAqIBZkuOlJ9IeOfK+D9/48uaHOUekHdUkSIz9IHPYPC/kK0XUXytt6JBowam8z0iwZ8Hbdkb+R4g"
    b"pNrwrV7Fe+fgbfCxQV63gQo13GKokZijmqII1NKwAaMmrJUDlp5te5aDS429/T/k6SAHmeWE7rtR3yEQBUf3ca6C28cCcfQiVM0B"
    b"aC9moY7DJ5Bo3l29SVYWBzUozZZo9UePrf53Z2DhWKPo3FKz1YaE16rj3wnA6HEhD7nig72SmwL72j82mh76riCEDRUqs6j+kX6m"
    b"2V/i9kGi9CpOiBqiREOb5QgpH2mGGQiUhQh9pOR8cql0FL4PBv+MzNBe8KgO6yUscvKcCvxto96IerkdnkyARlEjeTfDy5rG6aIg"
    b"aDNYVf25RYwpz+QVZIreLjdKn+gvjgK6uF+kiUAvIZVEn+Qttk670RlUogODTMviWCXy8OOfPegNOPxKUn+5JgKkxXOzFFVIS3tO"
    b"FTaMXkIALXtI8MkZ/Vg+rphsX7R0ijryHLyw5QJyqgQYDFQ29hHdYvgnjRAuigNuYz36CAo6CvEERjT4VSBw8ID9hReFvKIEo+Uo"
    b"0ltTkdgJ4FD3RzqPwe//EpXyJoA1un5JlyN7cz+YWHyt+R9JurzKoUAIGJDJkYkinZewH5cfS/BImjE4wcO5FJvghSp9h6ZqA9I0"
    b"LE7v5yn9AuHE4LQrMFQ4cSRrBqEZHElKYApXwhO8AK29CuVE5GCLHmQaCk2htTIWsheYBhQ4m6O1eg3RF8QGg2nTUiBvts2u77La"
    b"8PIDPDeGIrCY97uE3vIs7EYO6GKUfT7ajy/0eFR9K70V3sKaXaxHu+Xkq4jlyiD87PMB+L11T1gRpHT7p6/aL+Aj27ZD8XmPewjD"
    b"i6yDcPcvxEIGNDoa4PQ1iIaABvGRaibK58fTLGZjsx8en+fFC5yPGZHSypfsgZBwqBOC9dY5cJnk57/6CSl8/PDnPydT5S9+9u/v"
    b"f/zD9//811/80S8+/+XP0Jz5/U9+9f6f//KLP/r5+7/97m++970Pf/Ov77/9GZkmo1Zf/PH/9eH7//rlP//7+79Hj7735c//wJsw"
    b"k+2zPP5hTl4VNBEFWl5RRDnwlPA1cOmGyBA9ffS9OVQtzcKcKFidNAsnVOHqo9kIyTin/QWmWWJnvcXi/vGeHTbITCN2dwR1MlKr"
    b"N5xmdQSUzasimo3MaPi/3j2BudnDFaoQmoUjtvoKgVhsXrUP6biNIjXquIev/QBPkq2S8a0DaF00StMaUAZFPejJQzGf3obvUMEz"
    b"G5FYWZDym1l4RfCtIOm6qOmKpEmiKk9HAvU2iEr5razJus7pnKwqaEgZPLTeBgG9lRRVknRe0wRRkKDixa+vGfSUGVqoryGE8KqM"
    b"YERR5Dj47TOmngZRL+DHEq9KvA6vLTIomHqa2X7zZJ72e5DAQ+w/2AHrVd0gAkD9aHUN4ghN42EBcran7/iGELjDjFVL7IOV2Dvw"
    b"uiu6C1Uvs/i9Zra6ZTbgeAMUguebJQ4UtKlOhjUAHgkWqQxFFipPmR3u3tlKFPJ+jR0Q3MCSlR6VfnVK71avAAXJlieo3tGfXbsN"
    b"+gK25mOWdZQ9NDAKvKSIIi/qOkOXX9vRe6z0WsnoNlRtMvZ+y0lvOeUt/CvOmJ2CW+qyFtjArqfngEFnPeGRCwaY1hXMRh5HKe2M"
    b"M8TbUFAqgQZfwH7OhmsBPD2tX5iFIu9eIQL6+m6oo2IDOStMsgcWlCfZ+p6FpbCuq37adbQ8ujA+7doq/bPm0D/K1KddS2ucoH/h"
    b"Ia+xguj1DD6NKmUv5IEz8De7fV/tNw/77Ai7i43Ae5M1MNKPcUodXHCvmh3LmWplBhHVrJPsid2gno14K4AMruC29Gx4zYidNNDB"
    b"QkDeG5M9NAN2oWe/5gH6fVhh93a2l8tezOLp3ICI1xfqInSDeRDF7G7yLHnPYOC+8Ww4QwaX02KlShJhBnVvZxjsHTQetntnwdr7"
    b"7VUAT/nJ46hVRQPJK6qqCrwyDV8F9nunlkd08pqqowjBSdz06G0DdY4+yzb+cOFTVFRB5jUdxbHRBvo+gxoIsorCkjo9at+jBojP"
    b"UbuOW7RR8G03O867T1gr8opKBtWkxALvyH694fU2k6rdejOPUoCvsp9EaLJ/Zzs2jXqrBHvCeOMGrwRMRfCbY4IWOjIPZmnO/YXX"
    b"4HI68JWcsue3IMc5VLQoLd2XYAJl49f3bD4IBlDRZ1voLZQzx/cSRFEbVrtsf1MJo+m9o0plcjFDGJiJ8GSZuYeTHVYKzQ7CVxkA"
    b"b2E1NHzMGn3FaLXzbsUoeGtWFzP4kCt6TQ/jgkacD0GXy70vmPwenrj/IMAQuclf9hb4yRlZbKeCjEXvgQ5oj08Di/rXcYSr1/MM"
    b"oRO/ZemNJn5xER+iLASX6AesJoFq0iX9mcAJ0/R3sHtIvU0FwUMevI2ZiXrfxNA6ow8mEtFh7PG+ZwO4x1JKhMaGHYZ+wYIU43Aw"
    b"iyeO2cuBWxVkRzu8NvQfvyrk7wlY9ZpbKuTpHhakA/yZeHtb+7Rr6J92NVtCd0QU+s1Pu5z88GlXty9QuiCNso3xT7FAW95Fz/hP"
    b"26gxascL+wgDauzCFw3lEw5q7wAi9B3lE7pCvvN02wCOY2Io0dAj04a8BLXlEKxjoUQEtbXQAwclKbo0hi7QA04giGxtYgm1sT4d"
    b"JR2a5jMixSE5Do9am9AjT74biAIN/RmosSuP9mbs/ScekKWigYt57Ij5w0NEzhyh0FtEo+cAoxDx6nWBbvX1sLiwg+7XQPEJ+o6j"
    b"c9ST7XSvc9KiWupiaOr1qAR8x+U9fiEBQoqPoQLwvUiE75Bd69hLLgHDsb+SRBp6K8sJck7BM2k5GaHHE2JuvBVDn7UX1gzJb8+b"
    b"JbzS3IvRYMzw5nqMvEVMXpLlNfzT9Tx+Q9zThACkFpQSqK0o403I6guEwI94eWQMhSA44wyH/t6R111y+SB/LEZ7NtzLJ97SrUIi"
    b"1umeqQYWDfvWaUfpKX/4/64acbSI7EZcA47Bhf9bEdGM2EpEMCKWFlG5iKxGLDei8BHeK87yUnB82pi/tRcNbUpQKLrrJgV23XI9"
    b"LgYLp39bDgoWpdhHFvB7hAWkOksiHNTXDN0VJsrJrO6PRWa+wX+o+Yd/+dff/Pkff/mPf/DFn/zg/Y9/8OG//ztZj0OB1q7XvmU0"
    b"C51W5Iu/+q9f/POfTUdwnco/RrozpMgj8i10SfaA8WW7PWO3YwipwAnKDM/P8Cpq8n98+OUvP/zx//zif/zj+x//0Yc//OFv/urb"
    b"X/70O7OR97//sy/+4a9/83t/9/4f/gwKZbozpMvuDOn0/Y/+6cOf/xxhIxKM+uedvP/h33z+bz98/53vvf/2Z9MI7E8//Mt33v/o"
    b"7z7/5bff//t/hnlr5Iv/+1fvf/D7c5EPP/zbD9//MaE+grHHMW6E9P0f/PDL//YPqM3nv/wnxLd/7AqhhLjXyPtf/D9ffvffPvzn"
    b"X7///i8icuTDf/u7D7/8/Q9/8Yv3v/pp9P2Pfu/Lb3/3i1/97Ye//quZ9z/+/vv/9T9/85M/+PAnv/jiD78fgxXJbzg0+cxWHgwL"
    b"Ktb6zMMWeUdUeU3QNIPnBNU0DFPWXV5SDE43dAvZgNd+7bi/uWMgl2Jwoqg4tigLrmULkiPZMvIxmuHIEm1+sLa1sz2YANdSNYcz"
    b"dEVWDc5SJc1yZF6GpTrRslxOlHkO3bBFy3UFUbBVXpREBxErCrwli5zXw5Ys8wOQC64Kvx3lfVLgw+Ta5kB4x3BNwXIdTVY0mdd5"
    b"n4Hd/eXs2umQPjQe6iMB7EiEVL4Xwz5mVrAHE/no4CEgInz4gRkRr0STShudl1JCSie/iyRIkpDBtTeZpJbkFC70S1RwEmdSV7Ii"
    b"l0qTIh6RF7VkEq6XRS2zvCxl4DrFZVPcsrSMWCJpnY08f71dEYWoQfOv8oBCkTLsgos8WzJc7qsXNlCgoXIKVpMYEHvKuIrEgKIS"
    b"FJ1RLl0mu6xeix49KGrlLTd6S97NRklNxZ/Y1F23Rx08JUTA5vkFinkV2DmGo2dgCngJvQqkWCj4hCTjEDkV9JSRYz+ccEniJkLS"
    b"94xk455m9J+m2KucuGbvT0cU9sijLq4gvLu4hlkfPu+YXOtwyQwPuSvi3/kMCM6vd/DPz0AoA027195vxIRuCjBNCekRXu4Kd8uL"
    b"+BQdnziFZZ2e74FPvwJ4jwcIlGEJMZJQJCoh9ldT0UTbnY4UUN4HE8tBAgz+0hU2SFVPpyVk0aCa1xEYVrKBip4kNVXPaMne8aot"
    b"IJPhL8paAOxDQfyE44uY+0gHryMT+ACJHjuBU4VaLXANgDwgY4KQLVAm5AWLE1w4b9WAn+5Ef1bgUQFm4FCz6aK/wgs/oolxRMEC"
    b"TWpnk/DLq6D6+KofaxROWHExyDNcFmLMIbv4RCas7JDTAXdxNMBoaAcpHjnFN1qAWX4Rg8MBSXdDoG081GjAocISXTHiQjf1GP6d"
    b"WkRB7+B4rA9IK2DNohBo4OLzk7DWRIGKgPDxea56bMBNXu0zIOqrLqIwDrd0mcIf6aiJ7/Khuxa+K4Tu2vhuwDmEXuZzMIQUaufi"
    b"u3LoLq4ovFBCd4v4rsrevQx6UHZBKPzKGbxbAgXd3qIbydJbhcBEKPDEcy29k3iaTstp3uLKTIxuAp8CFKenADl4AkhruZHaw/d5"
    b"r80ss+xlQwEMrT6EfpxuG/qBotdROMIVIGa8hrFYGC5wUMrC3ug04W0KSnjeeAfC4cL1XqgdeiQzwouPY1bCP07HBqVp6H4axwBF"
    b"ig08FyRI1BoiqksmAXgKeRsLhbpG03FLXeWlAfOWc5mhjcEK+pthKQiiLQLJ78/+7Mtf/xhltb/97PvRYmk6UqmjvPhHP0CuDB7/"
    b"9rM/HNjaJ6+jSBUnag4Ov7hUh9BXgZPFoibERziVzKSBkgRZjbkj0LDL3BL9OB20yGLJx0l+jKnXRO7Dq/TjVYfg9bISKg5mMDC3"
    b"+btmqe1A8oH5m4ZSqdmeWWDOe8eBhWITG9dROz8gR8F34MwHDra9jsW8UCB5xzHBNN17Hr3GK429IjSWyC6a4hg+cSa9Cg+Ix6RB"
    b"Vv1MXOZpkF8qMMGPMRgN234VTjzIGEcc4+iNkvH/svfubW4UV+Lw//MpesVDIoFm3DfdBobfY2wneLmYxYbdfeedVVrdLY/wjDSR"
    b"NOMx4Dx2EoMNvhHABtvcIbAk2CYhYHwJ32Uz0sz8xVd4zzlV1V3VXS3JQPbye5cn8ai763rq1KlzTp0Lc0FpsD95C2cHpR+KTn52"
    b"GhcS8JcpGhSX+Il4cMBpSoPLmmb+V16KZP/KU+l1kuNV5tzWojVdKeTbEW3Df+8V1ArZYH1yZYI6A3dBKerYurIWlTXlsg8qRdlO"
    b"YGsJKN1mB7zAKOKl2wUtS8j2JSsr1TRH11S5Cwzt3UbO004PiDW7rGl2ecyATKWmNbpm9paFhexOsJAS/RRLX+R27GJ52cpi23RS"
    b"/D/1R/YSb+ns3lVzdzk7xevH9tFr0y3vLleqD8u0vLXcadefa7T6+UPZLjL5uB2Y8qECJVZH7zNadE4O4iEgWA4R9AkqVqq/cH3F"
    b"AxJziAlLCbmIaafp/DukT8MKXKxsK9unKw0JssxJa9pgFyaackiP4KloiJLOwshiUtv0bEk53aEJQTJFHfkvowWiHxcjGkAThaJG"
    b"gIl5LRMWOrE6eapOC24je+jIVELVykFnaYhzVeVKP8I6um+L4C8h3joGVMXI/H0iCfDH0qbRUxcBg6HH/G9XllgAABjFVbJS71bT"
    b"nyWb+yaLec/UwN0qDQMeLf5oSau1bkmLJf7CDJqFovJa6ghzx9KCLEjLSH5yCs4TGApTYxUmO/fsn9718C7gVoYX3xu8/4fBiRNZ"
    b"PEqKV/HCXt1v+NHyxHegmCAk+jmCyxrlCy2FJ0Rt2cM7dz2654nd5JZM3XUOdr2VxSM5mbfFvCC7WiuLYTfvLR0ExrS/uNybgerk"
    b"7giMZCcIezMw33xrrRCpwDvdfCHZO3yaWV0JostvFFHhVRMdxFvPCZcAzdhWjrA2g85ymA5BuIu+QZ2Zdng4Twr5+NXj+3bvqe9C"
    b"bRKMLtLPx1IBnvFR8t17FaGWu8+x4MFxoWk5oy/WEPI/3YbUn1zthtCxZVfz0X0O8MYUEnqNkk3MLD27CqQMVSgkIBSEO0OGL0Mr"
    b"5cZAfSf8GBpLHf9Q5BLH5HCsjWoJbOC51gpPGzzbEn4IOC4J49lawzwEnOrUaJ7+LSgsIRdcoFz8ns8S3qXjlkId+cBbOeT3KqNE"
    b"hbbwCknCWomeS76Fwj+kTd4h7fHbM4rNOHjxrcGJj0fvS3/J6/WArC4/CTXY2HK53PDKscH1c6g9T0RUHbz16Xe3LzGb3+33bw5u"
    b"nhuc+TPrhz0CUdi4cdb4x/3G5qmTBjZqbNw4tvXSl0Ah/nbs19D2VBRKt16nZK31fC9caiZYdmZ8vdScqcsRIFF3tZD4DqvXUD5H"
    b"7a9Rw0UM9h2HR43P/ByfdU7fYyQWQHWKi8pDiAJimoXU3sea0sxwUKnek/iQOQCaUpTjOdrLo0fI8jIjOkmNUMTfcaPtpUbaB/yn"
    b"W/+scUrtsJ7YGNDQE+umIiwU4t663uHvA5mMHhl0osZX0lDvrYKoFDV4txNabdD13WozL8+Bv4rwVtrZ2bQuonfYMIYYJXxEx3/0"
    b"dFWxfSqp5+WhUqFlmhtPLJWnSKU/MSoFVXUoBX81Z6d0emO5PURqpVBacckpcAPVpzF2zcPQF8Y2jyiJxRNjTJBaKpE6z3XENW5b"
    b"kvij0Mdid8ekJAqDneHmpYS8BrJsV/XqAVbiXiyAAhH+Sfg/79hB1acSNeWK48k3uy/dwW44J2OqGMe74gVBGORXGhlnDhMzUjLJ"
    b"fKxCUq4JkcwVjcyP1dEcfXZFOORGNGu7hYW7YBgQt1YapA9UuIUOadpR/WfFkSr8vjp/zizl48GsNEh7pgyQv0M3x0JBMmJRJsn1"
    b"UT4TIAhhR5Sx5DKjUJ1wIRpoI/TaSVIW2VytNPjkGO+BZSXKhSVWkemI7mnv12EORWWOL2eZT9VqU1mH1Ta6QetzhLDNvtqWLW6g"
    b"frSFoG6LLsz4KCiySHUh1qCJCtxtny86RX5QZsdyjqw2mZO41xnjZqleH9+vlUSkK/qiEd+3M2utgmymES0PM/QhO628HBcDbcg1"
    b"ZnF4MnK/L+ZkKLl1YWYz+DzT63vdfu8wCCHodqjYMVJl/IOGgKJS7h7yRqQDW1dWuDDeI4LQROsGw+6LqqLUT3JqoB4UtLCcehj4"
    b"nXa/1ZYC8zDKggVFQ3O5QiLgD1k5zjHQJOLzsDBWc1wvj2XR0lGILrjhjIcMS/G2jGNfJTcL2qQpi9Hrrzbqi+E6f+wLA0avJUKV"
    b"xE4C7IWOrnFb91bAm6EwWUtL4gVMH63aKQhCHI8/HS2Bw1QqJ0WqEu807neYLcWtuFWn7FbiPSG8SJN3FKp1hAAA02eLJwbOVE1+"
    b"oyMkEYbhGd0ojqsRp4edMPSeqAckVESXiKjl45czaxQ53axUaq5ZtaoFeGGjLgP+OjKopSpk0gULW4BfUfTbOnsuywut1KkU9bs5"
    b"duHhUXmVWmitSK4g8L/SdGctcgXBAdZg5A4smFt2zcIMsrwYo1DMneaCIblNdbqY2bIH323pNdUVNqO4ELw5tygtjlQeOGCKKijg"
    b"ycHIoWdx6NFfMlTZVanZe3bt2qVODoX3GMURfGgMJ9yQ1yhAX8Wpqv1SEL6o3x72m3sCKe4/5nj3VatWxp+Udapq7jF3V02zoAAB"
    b"I0vbhaQ+OH0QynSYWCXBzywHJbHbdWb1iypXQekONUfZMlAiuvHAG0dqsSAfaot9Fsap0xUdonItFhCWOl6Qz7qHi1Xs0Ay/jGO/"
    b"lNu46JV0HRe9y7qPixX/UVFXab+Ubr+sab8yov2Uol+ys5+nmSPnSD+q4gdxffTLFgYlDdwRVTqnllliWPrBVa+iPXpni4/OglYx"
    b"68h3wes1XOHYa2O9qirLG1VF9Rp9ZjdsLMNW4jO8pQGuV9nlXKug+BcI/mZd1+w6b1TWydZQTa9KhRn3kxzZRKwzJvY9yxwG2GhG"
    b"3FfSqLMvLGMWDf1D1mM/nGhVlOAnPD5iP7XxmBZtURXHel1feVY2gySVBJTdDjMTy+gaP8b4Gr+TEDZ+qcFY+SQXPaitW5rWbV3r"
    b"mv3GvcytxPgtO9GFo+nDcnWdWKXJ5kDBWpSaNV0fprYPK2smo/bUoslJikhpLYiKeFbIinipEhbxdhRpWbTkfhJ9WLo+bG0fo8hj"
    b"vwPHmrLn0e9MIhAB3c1IvmFsUCYG5cO6RAoWrehRvp0hdBbbHhuStj12I7a9XrpNyopYIxIUUx+tCaVIfjxynTdyD9IZOfKuZVFI"
    b"zJoTNhXgSKvKZnnXE/ZKsVJbE/RoMqEf2tVI/bE6KU2diCQVuU6gcJdQy0diQ1JYkOQIZEldGZIR28+vWvK5e4Np+l8OQJRH9/24"
    b"Oca46mPTggx0kGKGUBcs9VSe+FxtBFy659CvvBw8jbWqRLgVCtVRwrQYA16O6KRi8gpaDD3MkalIYiyKpLjhm0Sg0muYBMShDDqA"
    b"p9aEENKyarZVoZx3D1G8Wi6D97LChaBglIguR5K/DB5tGEo+VdUZfn2615vuhr+c5mFjWRAE4u4pVqzsFj7N3RWiQupXWkT4pkPK"
    b"FAIVRSI9JkAeDPv4i6IfVpl5W12yK1DDVHBfDd5VUpxmkjRKKLwjuedoNRWxQfZ15qKndKQwsM0zUOE3iq2LPxR+gxUT+LXYOhR2"
    b"maiWz3RpVDcf3mdJfjHG4sEnF9f/iVoooIfI5uenNm59zULW4OXW2XeH7309fOX28OzHLEzN4Pgl4+mnHuNXYN/dPhmnJzK2XzqN"
    b"12T3YbzYzTfeGnx+cfvtD+K7LkYiu4R18wsZoZJ5HJFUpGSqKHjL3L29uXt7RDfi2ioZy/2Eq1CoYrQl/U43hHVcP9gJfmiUaMUf"
    b"lK3M6FjScRhpzNXG/o1JIg8aTljPWhOZOtpAxPvTPL6T/GkX/3QgGfpJRDnNdmiMiCPunTCoJxwtmTNmRmhtAa8IOJwucz+jDJLC"
    b"PcDrIqSYHPc57riQGVFDpQuaoA2CNKRodHZ02Zhky0E/+L6frB3hwqZtijmTIQ1JxBAWwd0lkEjOrHz5ZK9WqVHmliY3qgYrpbsK"
    b"OZoQOnxhcckdOnPhJ/GwlSkZksQUtRcrwZZxnq8MeiDK5F18FW8WtNRXlGLPrI0IrOIjf6G2EMFJlOIvWBsRWMRX/mIhQadV0xqa"
    b"bpJKj4nqJ4UYrkvHI2FxeCQK+jcrpbHU0EW+7zldPKppVJjb0BgjRboSamjVyxWSKWzr0dmz2gu70x5gSZ8fPlGgonmsuaCbCcKC"
    b"nCOTVXjykXq/X4ePjDilA3aLZooqKfoRvD9ZFLXBS59vXUOPzCufbt78dvjnTwcvngZubXjlj4Mr14enj298c2Jw+gK8GXz0xfCN"
    b"k1svfTb87UnVzXPrL1/Hjpi3Lw3fe3/7s9PSwW4M37w2OP/7wdd/gk6GV84MXn5/8w/XWFez0JRhbF86N7xyc/P1d9Fj89JvB+e+"
    b"xjMh9ubEJwyc/ps7W+fvDE5eH1x9c/POq8AaGZuf/G77g98OXn1589RL+a33P6U4cjf/duw0K7555RVe6m/HznDPTKg8vPCN4EG6"
    b"4cFWrx92jc3XPzX+cf++J4yNO68Nzl3buPXx5uUv4VBnHqDoYHrtGzZmGF5+ePG97SvHjH5/D1uVHcxzFnb+Pcbw1DGovf37C8M/"
    b"vj88eWF48RM2P6gH4OGAPvMBNIkFRJNFY+ObVwbnz26/8e3wyruDj87AgGC2m5ff3Lr5h41bd34Mt9JHfl7fveeZvbv21B/f8/i+"
    b"WUM9b9WUIlNTERN1MIKSSAaWzP8gVY+4KBmjGPg2YV5X34Fegx2tVvAAotTWlx9vffv64PI7VFdig1rLGKTKWF0F/PF6cBbCD8aS"
    b"d49IIhwwO6sBhSAUjhr8PPcXOzjQnGnZjlsqV6o1r+HDdHIptjYS72I2UyHXLFxcq7ey5B0RocxyzPd3cOLM1pffbL77+eDUJ7ko"
    b"JiCTMpIx/Coz1oyDQS1VMSW6M+ChtyqW41AUO6/daoIUUdd+V5tgZK2e0RKG+GuHSzgGXrDsJgeBbi2U8hdDgC3PrCx2wnZrfaYL"
    b"0BCxr5YAWKu8zHOL+JaOjtxOEdJKbVEJjpezyqxC3VtpiTB2StBOKGOXzJLz1AG3sivZlhJvE0o+FQbLrZzUhBrvLfcvLa+DBdRW"
    b"/JXVutfA7uGoXC6702tVjzXS7rX6R+oBDa1ENxdiufk3rLO+voglEo1KqUdxCpWKvW7ZVZOHQ0wADJm95/BOBHAk0Y7n+yzeX+5w"
    b"q0lzE6gN78TP5ISWWnAS8TJ4sNAmmcF/3DwaH+T8zG/JWRzkM2CRG/vPRYiuxHnk31j4ZowTV60mfZZzvdZyPW7Pb0vrBCDtw+Zb"
    b"piXQo0270xepreo9EGRoQXFFWiBcHgEStIzx3Pg7DKHWXPLWOrTq/mKr7aXWp0O97dtvz9CiYPQHCS8fftLeOQOIVzZLM6Zjzex0"
    b"pAaOxhpuZlEg5R5KkAcKZlfvewex0R6LObfUOYg9MoqCMdfoR2J8xHLy2G0ZeWKkAekVOIkwxLzI87Cqv6xn40aUoiaz46OygVWP"
    b"wiKxlcEo571+Xp3JYr+/0pvdsQOmPdNr92BtZoCU7EAfP1j7HfaOxIG7g3LbMMZeaQn5wjnK7KFeazA+aO75lJYn9zSyZTuJLQMm"
    b"/pG9j+55qv70zrQ6KLcTdtlKn9AvkXZKozxShcfZUamq2GqoTRxVHxG0ndX+nFWK3ytGDwhitOfor/aIghv/MIcckNb6gc7nhGE2"
    b"1cdhSfaD7GSso80GMd1KOM1WwNLpoV2J5mNOOhVb2nZiDk/XUPxVaamJg5pp9YLWwRaqyFAIb6Xe4MBh/jkzJwrwRy04AlIkcf4g"
    b"XMc1NvbQH1gqWUHS600loRjzOHzmdOsYqQFjNYXC3iS5582b1wYvnhh8/ibFSWFsm5EHbm/r2tubNz95wNh+6czgPHDBZxlXBI/D"
    b"C9cZb1RIszUYwhYBrvJrMhCpBIIGf4gEomxjYR5oLZiw6I8Cop63xrLDZ2hj0UhVjGUWiGcH708oNVvC1hKYcRAKvvlqcOJjBj4G"
    b"z+TECaiDF+F/bwFcR4yP8X4Kk6qyuIrX1vOaSKBIKlPBrO+7D7Mj0t8qs5CWxGgJz79PdWnVZhmMhHidArsPhXrZswLOOSHSff0n"
    b"hmEgUjF5jkkSG7ffHJw4+YAx/NP7wyun8gkRpTC4/kWCdQcxReLMDy51Gt6SFjkBMZMyRtIMQFeNJob4ntyFolFWoNUjayiSURD1"
    b"6e0o3E/0haEJsEpySPHLFa/V5eNISTxiLFRGGkrcnZjG8zE6YWG6/1PRhF6jWae6/Acw5KfGW1OGTwLF2VVfYmtS+XkxCuiGvZDH"
    b"EL+URsD1F6PApoAshaHo0t8fiaEYlenCdYaheaZMADm3MGswpJQRr2hw2ZikRAwedewYCIoRok6GkunJRIfn/67291ltQYwomBuP"
    b"+5al1dchgchDwbgJVl9NNMyBH+uPNIU17IXw9KP2gRXBB+lgiuDrrfY7KrHhhHVKtt7EXqOmsEoM4fgclocoPYgayhKMO3lEDOoW"
    b"4UxcM4lN0pepySVknZBtKIkxsiTwcUK2XtRXLCFnpZQesgKaqz5nNcsrvilnpSawdLpmOh9GIT2ZiVrKTLAhN7iKGvKdTz4ZCRx4"
    b"cE/dY8zhf5GW1HZQS8rj4QH9Y+rSOx8Mjx3/7valtZLB1IcgEK10Qzz7jOHZjwfnPvzu9snNV/64+YdXkBSewAvG4ZXPhq9/Mzj7"
    b"7vaxW1t/ffW726eoJ0U1aKAtrwFMeYBm6zMrRwxF8Tt9H2Z6A+YE9i1JLvhmConze8A7vEgOu5ZdRabWePJIf7HTNsR158mNWycG"
    b"L783uPYidIzXnX+9HOtAjeHF9zb/+MeNG6eGF74Z3HxtcOLK4OYbqLfcvHpx+Oc3Nm6c3bhxa3jhpY1bXwFvsv3ZaTgE8DpU8hKN"
    b"3P9ODk8dH3zzZ7QVwYAnL/968+WvCFrirrS+Ylluvb5Wqu9/eN+/oLkEgb9WK1q2W7Qs/OsUbdcuWmYFnq2iVasU3WoRfphO0YVv"
    b"JbdogzxmVeCVVS3CYhUtx4S/8GyX4LtZrNaK8NV2uZbDqkA1C4qV4f8VqFoqw2/sDv5fg3dVbNYpWm6l6FSL0EEZx1CBNt1iCetB"
    b"s3YNXmGX2Fa56MIjTz2AjdSKDrRbg3LwBCPATtwizABGbsMg7XLRhhIOzK8Cr4C1hF+OVXRhMvAJp2oWayZ0BaO3iyVs3RWjrxWh"
    b"YxsKwZAsxy7icM1aEebswIBtGDvOC5pEIEFrACgL2ipVihUYQ7lYRSjhbOAvjQBqlqxiucI6gJrwZDlOsYxzhP/DmCvFqlmEwVgw"
    b"FKtcLVahBEAFoeYipACC0D4A0nZhrtCDBcO2YbrQDIDHLiEoHNaBbeHyQDFoGFp3ysUawgdGgAOCd7gcMDWARBmnAJDABQGYlIr4"
    b"DUAPMLBts+i4RUQNgJoFrVT4+toOdg+QhG5su1jDlYWxYBVYPwAEfDaLgATlIvaNo0Acgq4qUBo+4hRw3jauFlSFhcFkCiUu9VsA"
    b"bAuXANYeVw/AZAEsqzh5aAgGZRHy4Sq4RRwLDhpGCysGZbAGvAB4WjWcMMDJRkSC0XAMQpysIkLg/xE97CKiKsIcsBsGiegITbhF"
    b"2AyAqFVELKiDPSOooFoJkQxhDtUJHaBqSYAfHghs+A2QEAYCuGg7iEaAHaWii4DDVUUERFRAPIOmERSABdAzbIQyrhlsQfwD7UNF"
    b"gaAwHNsuSHv7qV37nmBhFE26mce0QvCvTf+SXTiAD0Mj0leb/nVNZi9O7x/Gf50yRibdv9hq9p/qHO4Zm3euAiPKnI8jkhQ5Hkvd"
    b"1/c/svdnB2gARaOEQhwG3SvCRjXQZh/+OEWjitb75FGLYp5NWVTL8K8V2VTE7TGbOIyTS1ebcaRDFs9DyaeqRPRwlQh5MIw+9IJx"
    b"z/oYF/rw/DTGr4U/Dvtjsz9S7HtMkGrca7gaL89Ucyptne8j85p8Z2veOZp35kKiL8rPqCzwfAtt89y4IBoWsJTNFNPjPsOVAiJy"
    b"k7384XkshvbVOH72JCKy42yiNza9saU3Dr1x1PvWw+nVWieFqMhLoIa+tDDKCCKYsI9GCHv0u2pyi2pRkBtQJ9tX4wp0DxVZ2ALe"
    b"XU9ghRRwIB2PUrp5J2e5OaN7SKSyxtJdVJ9F5RGD5SpoZ5RYsMYC1aMoCb0FtSh1EY0huU0WFAt1XzYcU/ENHQ58ZVWliJEYMhIv"
    b"yqGrIv5LSyp+2dEvJ4FWcrRFDOEXKJ9X8bPaG4KKMjymlhubUZ2PG5mFWX9qaew/ozgbmlo8yCyNQQdX1cLjwYIzjSGZcHFFbFCc"
    b"XEchVAKpeJzUham7wJyJsWZCxAamJh6DYo7bSxNbzv8mA8hg7BNuuMr68Hq9sNtPBD4hMklqpsircI4sl8Wr1hp/w8ZySCGbSTqv"
    b"xj0ZY7vs9b9HiJN1wJUjLCBhEX7IIU68/qzXzwhywsc0nibprKaprUzL6LREslZCy5vJ5RF2yQ7VjOHvPh++zqOTw7HN75wNdKiz"
    b"zBnTMR4n26Qdj5AB045HmcEUnOWSDLP5ya3hR2dQHJnaPnaeCRWDa99s3zlvwOeDB1c704fDxvSy12rTrVXY3dHr+jvQHnLHCggo"
    b"0zT4Z1mYcBjT9mt/3fr6GohvUywFwM8sB95OP2QwO6lnSvmdYe8ZZ8czbHugGTuzr3qmhBbtsL7+4jNUARt+csk70vD8Q8+UpqZk"
    b"OWrjr29v/eUC9IJxp9FGhf5+cYsJVyCCgdxkDM69uXHnNYP6w0IpyQ1nTcFU4oVOBb6WPpVdPH0tPL3IJNqwpK+P01eltDZMAY9H"
    b"GcWq5LD+x/3GL14wf2HsMH7x0EMP/UIXCiqxj1cxsLF6BqNinVJFK/NJUYCWVHOdm11qqkkNY5oeNnHHJvvtdX6is//Yub6e6ghd"
    b"NjAgVlvqLDmBB4xDFHXvJyLmttCIK+VgI0dxtdfJGUsE1qaKaL+a7rz7o/XNwtdR35gVfoK++0vV5OrwSbjxJNxCJhNELdSdjDac"
    b"uI1SdhtLIYx+TW1ACdj6IAZsVSe7pplNY1w7D03WDtrNsEHxCBGzeqAjfiaSUlCk01nh2yabz+p7afw4vTBj31QXK6t93sNqk/oo"
    b"GgI88EZpRME6DkjdYndZ/DmBrWv6bfk4D8gp0LbsCB3vIX18zjUVedZiTF4jTKa4kCI6vdJNcoyYPouHDYPDT8x2icdWbmgOvHUK"
    b"wIrSVWOJczpFFhc4zm/maaArbGHVhZNdSuhrnMdZS2bhQEA1YUTy4Uw48MzDnXVUx0WN9ZadCSgtud4LWibkEDlNwDr+ThPP7GVZ"
    b"1+xpmbgpSQMStJwHG5P4xcedvcsrS6wTll9h/gfkV7i75AoLGZHIVI84yWFFiG8sApIIUS3CualxugnFWrDP24Tv9xmxd212CO/M"
    b"MN5xmKIoAjbGQUUTilIiTL1cX2kVQ3izEakZl4hQKOIDEoAkv4p9FtWY21FKhwQpgqJyCoZZNR1DTJwyczFkuEWncjLIkSyzMjNo"
    b"doKSoiHVWJSfIXHiZjS2HuVs0H+0ncLIMEkjx6jJ56C2xrI5JJI5ZGZwSMjliUwOiN6Lo+CfWnwS05+929wOiRwPmsmrkNeVUFNA"
    b"aAr0ny2iQ7yS/UGbBSKz8VS1jLQQE6SHGJMmYnTUtbtOG5GVPoLlj1BIckFNKKEmllBXQZtlQlPTTtVkCScSGSdSNVP5JjQLo088"
    b"EZHnVAYKTRNSKgp1lDwvhQ6V4gQVWV+tZPy9RVWZIgjIkUJKnodBz2fsx4VCMtTlopz8bF3j3BXnL1iUgpFwboOiFWZEPFxM61pG"
    b"J6dQrNsSfA6Gqc1hPl+ulInZndG2aik+V/AHE3FNUaTS4alX0K6MnDXH8Uc8liBzQYpDs8bvRmh22IHcxthUdkUfMhAZXfiYChcI"
    b"lR6aMyrJQIHtMV7p0bCfax18zjuoDFuki00MXTBq0+z7fYZNBmtIzdibBw0uA0cF0jID5d+mWEv5vneQe2jBLjyyUojCWnGvrV7C"
    b"qCYdmBlqUdBjEMNa7YPMHJQPHn0+xlUF3M7nWAZtdKoIez20yJe1aMy0m2cEjCEhTI4VAsXXH6cVCad0sKSKkKhAkeC4hU96Kqkx"
    b"xN5tmWbef6cRNZc6Xl87IEmEbgIEqWBediaeeFSlgsbWaS2NgqMajNpLjjRVMo38BQWboEyOI3Ih6T+O2jloVo/YeRZyVRXZIiob"
    b"2/Vot0OTrMOaZAyGq92kPEM8cl0T49bxZAECR1ROm/hs3r+eqnE9pDG4+tXw4rk0OYuH9cjO/Y/UD+x8+LE9ePhMMXkobDTKbtNr"
    b"0r1qxfMC36ebVr/pWNVKg96HpgVyUpN+lwOzgUn68HfJc0zPaYT4u+FaXlB26GbWca2qGTa4w4u53rQdJ2yUqU7D8kpVFy8qoA/f"
    b"d8zAJ3HNrQRW0CjRXW9QKpVLTkDtVkyvCuOj96WKW3F8i8bXrJSbpl2N+rB9s1Jpmh7V96BVL6Db4GajUS03y9RfM/Bdv8lulcvV"
    b"qmfaZkDzK1fKftkr0x2yD7Nwqg2SDz3HrwZmKPrw/bDaMMv0rQzthwAL/O2ZJduuWDQPmI7l+VWH7qbtailoVPicGm4QsD4qTrlZ"
    b"LZfYOEpl0zFhfLyPslXxQ5uVC10bQFkhOJiea4ZoPYFwcN3QNR2CQ7UaNJsNm+Zdscq+5YXsRtx3yxWvSuthlhq202g4oo/QgoFX"
    b"y9RHw/OcwG9QOS90nIobUB8+AAGWit2oV0y7WSnRXJthOfCcMpVvmg2Ap0u/3dBsIqxFHxUbcMli8LXLfsmBbqiO3fChKOvbLZUq"
    b"pSrBx/XsUqUZBGwNAPdsj+bnNcyGA4MlvApKQbMhTFugTtMynbJDNgGBU2mU7IDhEsCn2bQYDBuAok5AfZR9D3GBwdOuug2vwswJ"
    b"nGrFbxIIS82GA0MqF6cWUsQAff9ba/nEVVKUhV1Vvq1Jt7dFDPqjqIak+uw+cA6LJIJuAZHIY3Idq6C5wNd3m5CMuOM0aWMV9lT6"
    b"+G884zpp/gvqXWVa4NB3+6vsjiujOg5IWSd6tzBrR0GTtzzJeK4uJ/VolNeY5EzbtG3TtU3tFaOdTvuez7O6MFTK9U5PhSTs+eV+"
    b"XLYUl51svcQIeQqCBRHQFsHAvgEEKqNAn9nCC1ILllXQVvoV/ZhKtcV+/BtBY+QtSZbIjU+skRcYkqFhDv2XZkop+3ET78ziDNhR"
    b"uB8RKiB60e8x4SV6IaeXT+X8WKuvWSm8NNdru92dtcouLq37ndV2nxXMsxr3RxE67mdWG3apJBe1NTtbqcddefqqPMfvZ0R/ktil"
    b"O46ZFNemCGpRv/cbJH0zEYDnVp+HBSdtpVsiekZUbXdlQQq0xbjafL6HaNFjSU9pI7ZNPj0aS48FlA/5ZucOZdGqcH4I1wN+ipVA"
    b"W1XGKyWyd8v/WR4m9GCttmjMCxhaUIr9hYY/lGLQsumKmg+hVWe6UHNc3g/UzWHebYl+tuZZdfVKIr4tYeEnWrKbHPV2/xxPdBi0"
    b"EPrQjqk3TlBIR9CyWGFmkiG/d6UPknVTV8VNUgxA6SLlfP837RebSExip8GXAiNVcdO2tmkXLdT0bbtCI5lu3KXWLbMwDrQtKo+W"
    b"GXy2NUwZ18WN0bWzwSyD2priRv8tCjzGNfs7H97p/mwXsRRl4GeAS6Izugz8zs92MtbNcc2flSz7Z2n/zVrVdUy3hhyiY5ol060Q"
    b"l2NXK65ll+wamuxZJdu1HLvMVwe7H7V3bXYPGm9gMd4FfvB0eoS187UyWQE6ZClokjlgSeTcgCnwTRqIKwJsRmvgxVrEPHKzSeM4"
    b"PSGSsLptrjH8owqkWYhxsM3iUAbzvAdnAXXC0aO7QFHWo2cLn6XvIrAqNaXDOakizLuswz21iDW2iHQett0UAHC29+O07scBAZnq"
    b"i3mXHcTGqK3SgqRPbJdGjN3GXh1z1MCoiFUbX0TaRO0yndvSdxnSZYT0C/LSYIEXEgWkChVlPpU0YJBot8uSAQ+FDI/q16SlXPIo"
    b"K06gGI5SpB01nGJANiGEzdNWQs0fzB9aoDYOUYa5eKdTSHfqQnonFthcSJMUmAyM3C2ki1c1pXFacXFgVBQdXEbUUvl+SHPrDa2w"
    b"EJBuMUnukOe6n/Z/nCdtlBEbNCXM2PAXM8dK6+/wI2bFUlU4ZEqQxXQJDjjRAGIRcsCFDFUBGQt9d/vkWsnYeumzwdVLG9+cMvYb"
    b"m5d/Z8QmRdo747hrbtpUf2RP7IDx05Jj18xmWAtLVtOxyk14qLheJTQdkCbLlUrV9RpuzXYqfmBaTskP/LJj+45tNwOnEZrhT1kz"
    b"dtl2PRR4/aBmlSyv0myW3WbZrDimV600a65bCkFODzwbxefAthvlWtl3rWq1abu+GfBmmiAKVkoly2zUnFqz3PBtEFqrVQf+afhV"
    b"v2LbVtVqeGYjaJhVv1atWI2S6dc8q9xwy6EYjFcF7sg2G57bqHoWird+03LL1aDRCJtmyas5IfwTVAK/aZartWoZ5mU1g1qtWQpC"
    b"OHE83k7V9Es1N/A8r2HVGmW7Ums2ggoca6YPAmvYAI6s5LulcujUwkrVqVVLII26od0EVsrxfJM30yi7FdcOqr5nmaHbqNT8Wgk6"
    b"qjbgyPNDNwzcsuuVvYodBiWzatYsv2aHlYYDkwgsEPh5M4Fle00PQG+VrWoTZPJyqVmzyhUAg9104bHslRyAsVWrgRhcajhuOWg0"
    b"a+WK3Wzi8onR+LAoDTvwQsCLkgOHbgDjrVolt1Ju2J7lNH0/aDiwAqWKV/V8rxnCWeSapu1WS3A+82acas22S2UndOB8L4MI78HZ"
    b"bJowO9P2QEI3QZCHxYIefNtzajUYlV8LLCfwXYBqqSGWqlwJSyD3VZxqyQwbgW95NtYD4DTtoBY6fqNm1hpV3y17tldrAqCCoAYc"
    b"QiUEYJRLYlIALq9atTyvBnjhV9ym6QUwH/ivVEW9jFMxLdv3YPHdcq0ZwODKdhgCWoSuXbF93kxYLZu+6YUl4D6btVrDNoNq0yRN"
    b"DgCg3HSalmVCu6UKbIayWwpQWVFtViy3YvmNpsA/+G03S8CnVCt2pdF0YOIhIHXJgV1lNdwABgQtNMoOrA/sMBgIALlmWlWYQs1y"
    b"ymJPocKkUqrhmje8hunAkta8sFHynErFh/bKjdD1q0GzEQK6latuIwBI+82qUy7XKn6VN1NzS26pCZvABvbK80OAol8GlqrpNmH6"
    b"sPcrdiOwg2Y5LFdg38JmCEsN3y8HllcCWAsQW0G1ViubVdgeVjVswCpWqkAOGlazagIK23at5jiO16hV/SAoV5CY+EHJBSwEZAx8"
    b"AWLYP7CLYCNXqjXYw1Wz4vtmE+hCzWkCKoSwv2sNmGvJKaHuymw4VuAEpulU3FrJbkRb3PZd24L1sk3X9GqhD+joobKsXG5UPDMw"
    b"fR+pmVt1GoAVTadWAXCVgCoBbfaCqtgMoelbjlmplN0ydGk7QENKDiA17CzTDGteBaBZAgpmAVmDyTfKQbPiOBYMHyhlLfQiLG4C"
    b"LEt+6DuuBxhbtd1y2ak1arCkDbtaAuID+9sPmr7rBUCybNgTYa3klaqwcRxXTMqtBEFQAgJYNi0ARxl1YTXYL9VGJQiByCDqAC1q"
    b"ukFYKVswk5IduH6l4TlASaxqhTdTAcQslUIgB0AlAUfthlvyPVgjx4etF8As3EYT6F8NKDb8gY3WNEMLiFMVCGJgC7ypwu8G0EXo"
    b"ANazBGy45VStcs1vmDVApWqlBB03ylUf0NSyqibsx9Ay3aZfg6UtVSzeDCBS0w9N5Nyr1XKlVvZgf8O+dquwUW2rAXvadjyzXPbt"
    b"EOZWqwL9hNk2SrAqodsU6BeYNQ9QvgEw8xuwG4DwVGAgsJWb5QDGA1SsaoJoEVZdP6jUcG84puXjKWS5dk0sOOAi7B0fRtN0AIfK"
    b"sC1dt4mEownr4YYIBK9acxtA3ypmqWzBOgHpK1uAtA3Pr4nNAPCzbTxk7AbuJoBJNTTh8IANBPhjuU6pWW24sAk9xwcqCSsHOwaI"
    b"RFhB7W4Q440H5yDgr121gdZX7RKQcQcOv0YzKMH5CCsCOwJ2dsOCQwz2rgloZdfgiAbkcJoCNlU4ZQGKNiAv7CRYSqCdViNohg0f"
    b"QGv7lulZcBQGsJdggYD+lEs1MwDC5/kVpyLQD0DfgB0Mp3YJDkE4UkM41ULfDGGb1WpAuqwK0LNKACSmCbjnAvgqcDyUmnC4w0Ek"
    b"8MZynJIHnIFVqTZB3oNNVDWB0lXxxAiAEDZqjUoTqAfQe+AZ4ECuAAYjyah6SOnFgptwPIa+VapVQrdWhnMAMLpSCpoWcAvlZgPO"
    b"QHgN7Eal7MPxXalVYUgwK+AYGnbFK4U/LaRZH6FkifQfWuZI4wiGjgm9ri+UEUHS/JXp9YL1WLOHDlzBuvGgpPtgRjP6xoGJjfL/"
    b"ifi/0fWraTw4J7WGt8bKlTTreU4kw9Nb3VI36/0My10S6PLoIEW60HWSQKtizNm2vNTqcms93+0cFtdsSXe4RF5lLAnSBUsWRg+W"
    b"/GDLD86C8I4SfkFx7ZhZlxpM+ebwWWd0WlAbsSZoJD3YRCP2BI2kJ5loxJmgEV4GnY7S5pckMDDA79r3hB1fHs4zvQbmCQJRd57p"
    b"PfAdPrGfFn+yWTF8YtDe99TuPU8l7iHxv3kz8rDk/paxi2VVeFg6zN1S+GVaUnRbub4l13ek+tiy1EBFX9+Rq2OVuL41SX11/M74"
    b"+gwy/7z3KQIJUx2xQXAXUwQfX4fHn9y5C/1TEeoVKlYWeiYoX2LF9j6x9wDTqD388MOl3XsqdJm22y071d0lcpCt2TtLP6s49Lta"
    b"+1l1p7Wrlm3wKmfhVvTwicy0hzvdoN5rPYfqKqFZ/4nhxDaqPZEgNCqpNtDoqM4MnKTOH6a0V6XybP5wT2S6gceEAZTfIdUU/Y4x"
    b"FionykHfFPKTHiSEVEpy1SCVQXimPrZYlhBVZifFnuLpuKw6isXG5ryNRMpI5kcWBooyA9oQKTEwub20z1fbFDqmmuXf55Kxoqqw"
    b"8XBeLqrlW2Tsk3CTnIvGMO/1F5LXksw7UinDfHA15fxUOVtbLkiVc7TlxBWbU8jIXNsnHSetHNqac/D8BBO94OEkUGy+sSBf9iSn"
    b"FhXz08lrffl7kP4eyN+99HcEb1+N1cYGef+cYatJdhWAkLsFmo/m5ffTlE1ITo6pr13C2g1NbWuS2uUFct9N1zYnqV0h5WC6di1d"
    b"mQAHu4GcSOej4sI0/FlRI2l57BYWNJe9MjkD5pCTMjz22Jabzdwzif2S6i2NeHSYthbI0HqO0lnSgzoCDKGkjqL39xwE/Y7oIryV"
    b"h9NbbUhD+XsNQ9oL8dvU1mb66fnu/Cxbxi6135Hp7ZhR8cYx4d5SIM25pc4Zw0FkzHrJ60fXp9IEJHxTuk/DoTCxhzVrngVAIB8i"
    b"2ts4gvn4dMKhRwyzOoMEGsl8/A8G5N0uL4J7NJahR7RIIN/sLqcNjOejXT8P38nZe37WXUiPVG6YOSuzVmVJRwyQCAh9+F7Uw02Z"
    b"VovtyzYuexfNzhyx+pjSK+FhLyozgUf3jRA1/ZUieqALenpVpIrRONNW9FlCl2YMIydMMC0U0jDSF5eLqpcf32+nRXggnPxTblno"
    b"8p9hmU58aKsb4h3v8ornR0we8t9FwTwSmx07zS95wO2yrMnpKyZdcjxLx3O1FD8veu37kc3DhNkeRbUXkNXJZyoY6Ox9li70cbbo"
    b"VMGMk0BS5xNPOVpE02S0FHtJkOq4hGNhEUsNTiClMRKxBlqd1V5EWYVdXLaJR9RBMviBbH7G0IvRAB1nzf6VZjPLr98KxWhMCY8M"
    b"NnxhaJ+wTk7MhdmlqcmtI4Ng1pASPWGEN9/3RBsUKRiToWOTJ0CgBsk2HDFSX5e93qEoHkADBRpNLxp6EmmgGPIVsz3bdHgr1cQO"
    b"8/lf4Tii3O8j/OTw9jxPhnkSZkfYjhPIoD/zCMRpsnW4PzuWBb8/XV8GDDN2IOAfwYTXY1xHqHheoUmxGJ0kSmkHUZ4IScGdtvbW"
    b"uS2tL+ELJ88o4VTVxJM4XY1MRwks2TetLBekDT6qKTvE+6ELtUb+V4FNRiTWyJbqTj6wU7IAayFAy47ASkpr0Udo3Ex+5JCbb4OQ"
    b"QQLuQjSWuCA3fMiLwtMURSp6shUBsdnqUmnx2VQgJL1FkvwrbBrBQbXkZkRBNqC8VE/qmcZhl8hELq6ga8ZekCdgo3UCbAOa2LTo"
    b"/N80wJaGIbYWdllQZpxAMQrLlbKezW67Jcv6BWl+LRGwizIWS4ZscgGHQ5KZpd6f+KaDxbS1MPFqivyuvdXlfGJYeiakzWJ46xZb"
    b"u4YWkRPqRu5XoTy8bPqeALYhWcpSzqq6rHhjoYFlvduisgbokScqpY1JWG0cmCgj5ydmX8n6ryyPmW20fD6wuHkx0tq4MNer4Gdh"
    b"FR1wfRLVhE2n+NoUk6OCTakntmslHlUHCC4LogM/WAidMfYpj+/8+d5dqVuanB24Dbfpe26tUjID13GajZIX2r5tlwPfL5Vzibue"
    b"x/bu2vPEflTI5sp4E1up1Nxc4jpo78+fwFC+6c4aNposuBXTs83AMkuB7zSrvus61WbVRiMNtxyU/Wqt2Qx8wIKgZJnVcq0a2OWw"
    b"5lZrAZrQ3mNsfXt589NXNm/yUO0seqGhRCYSIQwvDT99f/D2xcHL723duTO8+BXLrMUiuasBDp98at+uPfv315/Y98QunB1P6bfa"
    b"Xep5zbAep/br9OAlrXTeqkq5/Ga66Kq0ks/NKSAT7e4/sPOpA3t2p1MeiiQj6RAh7aAOZQEbUiF/5LAB0njcQhSXIBVhg5AGfkmp"
    b"LKW8sjyng6rFLhqHFzssN5aaGTQygp5LxPAgtzo12SsbpDBn/uUKZX2EMcw0W5id8/9wzy4pbcs8FQK6A9I6NEVPD0XeBtyrkdlk"
    b"s7FzC22tr2Bsu50kCVILhTjFbWIfKubsTUttRWe4H1vss4yvUQPMK4YFg0YWc7Ezr8aGXoiCgmPWkXazo/TFXO6kayGLrj+Y/x6/"
    b"ULLlZxhJDvNv0YNbZB3GOU0W5Cuakkx/lI2AlTFF1T+0Oythd/kfqDW8qVHTIRWr7AN2+txifdcTcn7Fedvm3UvxsRdozNqO+U6J"
    b"JxO35JjqRCheNzXlIDAe2ffEvqfY7O3Mgq5UkN0yiRNsbTTEEQ5RnLUZ051urB5sttapvyrvTqQYU8CL8JLWVXK/JaDBgDhU1AHx"
    b"QmPRIE3lkQqQpy9HjFICMbQ0RgdvV0aikg6JCCy6A0JupiLNkGAVw3F6eWlaZMDCjzUWz9bcaTqmqRsS3g/yICwFZZ4I5SgDaTxd"
    b"xMkmIaYoKrUF84t27vxseUFfSsFSvgK6/WclwKw8l+RnFLglJIj6ukeOk86DpL/8snToD988O7zwEgmozP/VsC1j8/UvDDiHjeHr"
    b"32zcuGk4lv3d7ctSm5u3Ptm89TmGzMNSmIvngz9E2ScHJz+CSsOL7w3fOMnCCmIamsvvYMqlHebDGH/8yh/htGRZL4fvfTO4/B6L"
    b"PS5BqKIFPSWQa2OaN3pClZ+l0CjbwWSea3pYzNuwOj99Pucvd3OzVrlSqWCMcHy05efVdn0Rnq1ibm2lnZs1i7lDAf0JjsBjLgc/"
    b"OvC9mOsfys32MdPET+NtxmTMTttXd5m0Kxg/iYS+KNyNNDyplv0pspZFViOv3cOUbwnRNSkXc0AUWZ+F0ZWrxE/HH5OFZ7oh7rsw"
    b"r5WPUa6WChdkOSZ+zVRe+cSbfyNgzOd/1aKIeAuKJiRyo8vH5yKTDcsOaR4sl9lkWyyaoEWKCtikSqFqQe95t74sElZnLxg66hOs"
    b"uMpr3lzftVNnSs4b03zhHo9C/SEDKqFwEUXm8wyTZGGhaMQvbZe/XCgkUmorcyHrkrzKV2nxi1m3xyzGjND6SkmsEAxFY5LGrPKs"
    b"Y4uRrXRDONkyEJXAU1JBJk4ewUlBoXHMVBoZWa8yHrI3wlwHW52ne27VXyCZfDvWvTJ9J2s2Xie2Iqn1qUZrhjY0C1zAZitETUa8"
    b"fs7r+a2WhstmEhly2SmvzIh55lLiKPRlAVtS3HWm5NpghzQnVuF6ncZHPk/Y0AzKXnEoDTF4Uvh3umQnkYxFFjVC10TVWfoXeqrK"
    b"gRizbodg05M6OsAkifl56mOe4rDTL0f46TRQ9cbecTOeRjV6wx1m+l6DUIn5Szql+CVTNSjVk1pjWTWzjk3nUwEY0cWfyGjD1Mdd"
    b"5HUB/1pyjsnVUOjE16X4NKxguhN0fJPsSdj4uW5lDmrFGGsmnqtMuoHuVjorS2FTRAPily753L3B9L29aVp/414jTuyu48kK+ngq"
    b"KxSjs00Umw4FvGbAweH/S+SZigQtCpcdu9Qy0jAP4h1Gi43rYtzoyLBxAavyPkT9+dmoMEIAf4igPit0MTC/MCoKNLSQvAfxmGQt"
    b"IzH2I0I+K4g7JVu1aCthDSlWdLrmKFQTLfNlJq1e3lPopUCMYuqYA7xLGx41kgpLrOypSMVAJ7DSU4MVRlsWEF3/pTCSpI4gPfx+"
    b"h3VfGE8jmbKqHgvNQBgn00cQHYW/P1gJkaELgEEk9wdPqKVKhjzixfgXFHfBMWs2APqXhVg1UChmHY3KKpjMsGsNb2xKLMY6j4pj"
    b"6TIowLjxF82F3dT1dMqbFa/b76k77BDIZ4jLrNJMqx8u9/LyMYxVBGb9crXTD/MYtOcQzAOVY3O5+6Zn6r8i7MrNsWS2osxasowy"
    b"w9xPOPZQD5rA9aiSXeEBwRFlEDE5tsgz1ONOu3O4vqwYZNLE2WuiasB8TknRO3uhRGos01ZU+5QjOK5+P68QHwrMydjnMZykq85f"
    b"rs3HSYYXeHwr9pjOW5y9pL9cU4JqZO4oBgxUPxUw0Gky4kan3W+1pXva1e4SV3fi8sW5iBOZ4HvpVPDr0xxteb5P6LCYLME4Iswq"
    b"pmGSdBWYoKtUUHSX8ewEChR0iar59p/VZU6eVxMa44qMTWmsb2d9uteb7vVXG7kFPRnirNcqbJ1uPnXZStPhjXHesAXL8NRqG1XD"
    b"e7roc59D0fzPbzDFtRz9P6dPLdDvd8ODd5tZYHD6W2iRtc5Sp7KMkyD9x0nN5HRnLIXA1kufGWJ3TjO10MyzPUosMDhzbuvqVZYT"
    b"gIcmq7hlxyyxMCj58sNILbje2rHpiadbm9718K58b9ErWXb+4HOtlcL99O8UmRTsIFrMv/I/8Wn06O6f1ffvfOxAwRicOoNh91ly"
    b"A5jGk4/u2l8xBu//YXDiBCr+EzkARMXUlQVL1+kGgevbYblRdayybdbMsGQ3HL/ilSuO0/Bc9Ep0y3ajate8RqnqWbVyw6kFjVLF"
    b"qlRKtsvQJ9d0aw2vWWma1bAalPFaAz1TnYpvebWSZzct9KAtWehvFzbtmlurOHajbHtO1fOCoIT8mpwRas/P9+4/gBm+n3qMWEEp"
    b"8XhpGhG6c3B6qTnT/GW7sxYujUlCnkun/f4/mHkQc5B7P/Fhn8OZxrV4c9XANZtVx6mTusp04H8/6fflEpjk0HadGceaDjqrR1pt"
    b"Tfs/We2FcOh2umwYnXbd73QOtcI5S7lBiee5k6YJ85hZWeyE7db6DMYy2VGxbVjq/GNA1tYfMJ5+wBBZMazyAwapox8w4oyODxip"
    b"oeQeXm0tBTseftLeOQMFy2ZpxnSsmZ1OQcO/1FcO+b3KqBifyEnHHHGcSUU5+ii2TCySEpPc1vsAJdK2pE251MjbidGk0hni/oKe"
    b"aUfAXmX5Zg1qvnOw660sHoENPrj8ztb5O8bKEfYe9ldIORePDc6fjSOsS5lneawcLZw0ib2JVsl9zix6zy17/ZmVbmu51W+twR70"
    b"WyuLePC0llc63b6xix6Lhrd0sNNt9ReXYd6YzrMn35XDEFi5fFxsBiZOyWd4+RkkMK21QqQx6WhoM3wCsh1EYcmYNgBvrbyl1nPh"
    b"2KCsUQLx9LR3UZ8zbJxidjDG5BDgFcWEpVQ9+PD4vt176rswSjuMPlL3SLYx40dzjyHHx7+USHQpcqmcZHHzBx/+OZHJcnjxK34A"
    b"vP4pz1/54glMXf7iia3jr29e+i3LsqIPkTU+DVEa/3uht5RH66Vu2OtREnX10j8L5aVj6/rxrQ+B5l9a9g62/HJ06jg2P3IAoNO0"
    b"GcR5EndXuF/6LSN72AUMRSk4SivAqsZMk/qeH1FRKF5FGIxOLTXgr2xcmWhOGpXcZPw6ZVgR38HLx3AuPoTVgODJZeITJpVjUUyf"
    b"6wyL8Ug10h5S1jpyAHlgnPm1sh+0As7FK+vIOXeemjq5qoxRUtjQXNDqIQMSZdfl7MyJM1tffrP57ueDU59gtFu2j8XZVEe2GgpX"
    b"nBpeE+aWvXarCSDUf4/7ghM1KrLcane6LJ2vM1OjdL5QgNISoyoGHsRN4GzUfdnFQqiTxZsOeJ88yHL6zpLdZEyjFxySazgzlRlz"
    b"uuvPOO5002v/shVOr7e8Tm9xtSP3g7X6XvdgfHRDZbsG7R1s9elygxrzqtWmG7Icx/iCn7BZSY/hnbfSgmenrMmfPDIFc3bm5kTa"
    b"Zf49bt5fWa17Dew153WXy+70WtXLUa7xpRCkG4aK+LWBoRAqTdZ2u9fqH6kHNNoS3VgJnOLfsMYyfpe6gk3WWVrtiznbVZD0KxVa"
    b"nSUQHlf5Aj+3iG+Ql38Ob8Fm0eEx5/k+bFH8fLjVpAm2O31ggEDoAhzsgYhN8zPlmXndbovNetcje5/YaTy+7+G9j+2hQM6+X19u"
    b"+/jJLeOOxgl3lvE5bB+c6XY6/RlUQliWVZ6xyqbjmspEOsvy6v1zya7+436DQ2wajdSxQdyv8Bn/yKjTOhghSKns1coYpcR3a24D"
    b"mFwT2OCg4dmm74WlMsG6sxK2V1lLks1KlctI8nSXWiCc8aIoWK6utoIZ/MfNY26CXGtlrVzHeGHwfV6kk2cz2PUEgfy5iCIodgry"
    b"1KEMk+AR4atVftu8XI/b8ts5/g7Y5pa3VG+vLjdoGajTDux3wMoj9R6Id3CEw/ufeUu9UMGTX9YzZ8HxGnCtjxdLhLdiW0nAWAUO"
    b"GT8+j5hD0dc4s9zr0rI3vaUlFMByDLekEvEcFjuAWo0WDrHsas2Pc0HXOwiNJhKhA3kCxD0qjQcOmDrPvB4GdYnKqdTrUJ0sLUXR"
    b"Om4CKAVnAK5fr947AlLHMlCJFcJ1RoiaS94aI6v+IvBZOPKDtCuWGakzRWJxxtIcofzgcB7k6GgHOnYQ6/aQ+KzUQfqhqdOpAe/Z"
    b"D3hTPxi2pfEc5YEtxdGJSRBA3pwRb+IzHfUCM8Hq8gpqialzvL7uAUFidyVzbPmNXrjidT3gKntz+VwRBzGbS6veY3At42DmeGC0"
    b"6HqI/2g1o189GG6fnZCkBZR2kXC5SKcCSDBQ4sTNOqm5NiIv6dNIkRYrYFHFpdijScfx07BRpncCfPuKAkeS4CQk2ekjm0pon1C+"
    b"yKikqGoSZTt+P+xPw94KveUH+v1pJqzKtVEEZnCfFiiNiysXIR1OgGjIbtGSn2APT3PdHdvHAI2CUmjNn24EAIpW++A0oPG0RFDd"
    b"GRNObl+Z0RJtW8u0EuewXE8ZBjLvSGCSjcPxabmlxIjbANNVOmxy09UXSuZsyZot1WYdc9aF/1VmXfhdS02SdFizSsatSH8lGEyh"
    b"xRKbMJ2FDUbZ7qFlUF78FupZpMYEPVUXLRxXRPEZ4EPyWBZVkaiP5zcucZ6EtpFnyt2cnLsgs52oeqtHlKjth3mehaHR6Sylve7i"
    b"pAnpGqpjf5wVT4Rujkb5UMJYUdsaAiOdvI3Nkjc00+oB8FvI3KPFg9c+kvdRpZszc3FmYd65yMbKHx+cMxx1EPEEU+H8UdEZLR+t"
    b"XSLGMIy8v9rT0QAYKvuI47JNOe+ZRpf5yIEDTxr3BnhTyWppNAOYGIkoLRLYnjSa6GZJuZsZkRYlQ5n6xkmQU5l+c/DamcHN1/P/"
    b"uH/fE4WcuHtPmJZIWP1sfGq3AoGaY8qLAzCqgHPgVsDPEp7miJEvGvxpF3vCwDCwxGaEwUj7cXDwEn+22E9qTdXyTzzvnHJmPC9N"
    b"DbdtgIOn3y36zZlAMeaAcf+5AhICVETP4X9oqjY4d2H4l+ODEx8Pzn343e2TnjF4993B+TOkKQ67Oyg6KxRjWmwKUCpEdaF0PsUa"
    b"EzpANFM5sPPA0/vprPdh3wadw+06ThA5D3MG+Yem11qq01FwCN8dlSrv2rfvsd37/vmJ+v49u/Y9sRubsapQi9QhOOCPvtj68uPB"
    b"+bODF78enPnScIzByRe3f/fu4EXUcA9e/nT7pTPDsx9ILf5s597HYExP7dn5aP2xvY9TUBF7Sirw5GM7/xXOu51P7lU0syAUlaZB"
    b"clz2lqZ7aAvaXmq1Q09W0eY03FluB33ewSG4vLrUb9XXWkHYYcLUjgi0seI0HkSm2hQFR63a1OZq0/o9j3jtnkZhCkN68ucHpnc+"
    b"YZkPGEx5+oxrVfY+hadw59AOZ8ayZywHJI+CbkS79zyzl4zsGevABWd+/DLZV7DvNHEmHKck31zFdRxx/KnG1CQyu3D0MpFZYlPX"
    b"WmudOvZE8viULJhqOXEjl2CJxcRF5YT8a2crHKLx6s5OpoaHzQfMDkid+QSdRS0u27p0VcMuab67fXnj1onBtW8277y6eevK8OUL"
    b"gKx/O3Z8+63zuAN/d9oora8bg+OXmMPD5rufbx87tn38W8DnrWtvSPosdI6qh93urPEwyH0RLVX1MZJBBjogSVelciAV4I5G+DhE"
    b"t5CMzKbEoux0NqoiiemQCpo7ylEMLXGykhlON3E/iLSbuAiSxXszKyA25Uc4d8o3MEyDOce64Z3O8b9FA8HQWe3PWapLc8qNHUcw"
    b"w47GOjso5gzXriGlT316aM4omZpgL4z+P8IyeT+5tHqw1eangHy1Z0hncbLpQgIqCZlCwy9gkANk04sj2uIndT4C71PsR4RuRc2g"
    b"i8pBBmxOz0A8VQYosBc9EbvdJEgFtmZExkEk7S2F4UoeOPVSYWo0BOXdx/cjHR6zxr09hKQYSkE6EneurPDDbuva74e/QVX08OWX"
    b"B1ffhF1rrFn1mZkZY+PWR5unTm/d+ePwzAcbN24Orp4evvHl8I3rg88v4ll0+UV+It5jbNw4y9yemAW3sXiwznK0i4TsO4KwD2eh"
    b"MTh/miVmh33Oh3ru19DkxrdvD08fN4RG8bvbp1mr2r1mwEgGJz4V7lSngXgMTpxhzW2eQtNwoDJscuxx+PXXm69/ilfAMdXfvecA"
    b"npeTHYaNcYehOBLxUACJawfw8YegqR3sPOx7Df6LgQHOxB3KEcQHc/eHYnyXmDmqnHzLOOpOMTWcXTt3PbKHCUvzpBePf+1sH6Eg"
    b"388fTVd7bN+uR9HQbJEDY+apx9D3X9PB3t17njgwm2g2Qd/1leo7kbsBdin9/cABvHgum9qPwLI9tocXsTGqlkMF6QqKHVdvnNi+"
    b"dGV48avBieNbV29s3PkWL5WuHNv69lXAt8FH/47s6snzg5ffZfsmA2r1x3di8ElN0nuGAfGRCmeXD1IoCn5QgZQ16VOW9QX7gVlD"
    b"DE58AaOCvYRDYpv/5h82bt0ZnPh8cP0cXYdd3n79+ODFE4J55XsEvSjOvcpebn94dnjpS+m8PbjUaXhLhh7gRSNzIZjNbqu/aGhR"
    b"YVZJuoNSAk2ZZEN9m/hJTxP5wT2dPRjjQaPMlzUZyYdfcaMxlL66ZMmEq5OQoFK8UDI0fXIW3PCKKowrzPBZmuOUbti8qSRKiSHV"
    b"W20QtFt0PSzezRqPA+cKuzC1wQjL4vyOgAWDc58Nv35z+MX1wZ3XBqfOsEOEYVZMZeGQOPHVxq0Lmze/3fz0lcHJS3A4DD6+g9vi"
    b"wnVWeOvatcHJ934szOJSZjShBGQmxj5/tdtVVjW5XsDOPK/YapGtIK/GBExJzsbiIGjCEZgO7wPVxHCz6iWQMxOFIh53EvxBkpdE"
    b"DvncqbfD/uFOF2MxdVthr84vPDX05vjrSA6ZMPzzPQcMuRXAha1vX0dvrOf7mIK8SFlSZuefh0JF9qYVrB9dOCphQC/irKOuOSBm"
    b"mIOyolGA0rGWKalD0HJApz4BdmTz9oXBua+ZVkG4EkyCGJ6/KLu7JEg5rWBP5uthlLwO0jCVMLEUnOwzW/t+jutMgDTpDistlXo+"
    b"R4DE+y25qRazlybI6QO25PgNFCWukevSe6o6v4DqET2ZS55OhVgjqtpaTigex+VTYifyNLL8HIvI4lY5rpwluoo2sm7LRYm4JXZT"
    b"LAnSvd5ya53e5TIvyFO3xZMJ5fJVcqqJ9JXyyDvrnFNW7rJ8+a42fb1Ld2vpe+fUKKJ7QFrxLGIl1WvparT0ZRnRiDY81iOl3Ro+"
    b"RVCyaBU6q8AT0Irl5Pu08QbIsl0zsxrW8vhpK2Iyu06oBApTWbbF2lskmXO/6zukf5l+NNtQGb7u3z+9/8DTDycvQJBkZt5/8KqP"
    b"TGzfDIUfH2vbzO42UrbNR6ck9UR0Tglhs/Nj6G3GKkMQ/WSDZY1yw0bjvKXOYWDhglY39Ps9diWa0gFkqgBGyvcdnYSfBIo+S6RO"
    b"tfIPTLWCB0vq24N61UoD1cvZY9Odlyj9M5liMo3LSI2Foq1wo4OcYJBOIZ55hsdj2rr29fCLX+t1GJ2u0kESdprLnh86f86TyAql"
    b"u+ti899vKlcbClLHBgPUARIJ1YrzGdxy1Cah4bp/d51v3DgzfPOagZdJ6BuJlp7QRvLOh49CuflR3mnvfzhTyGxs82oj+JadCc8f"
    b"LbBXcfHogwBwdGEUXSRJN5NRtaKQZQp3B4Phlc84wxq39d3tk9jp3L29726fwsVnCz4lxySNfZFW0HkRPZDU1MBxc/IMZU6raMhB"
    b"AoUoE08O29RNS+sUs8Zu9dCmkSpGneYKhWQfa3oWWttuispi6gmGGEo3IF8G4TqbWvwBCrNXK51eWq+KFhJcZxpjckHXHVRXosIK"
    b"167naYazOCOyW2NsMXEg0RgUxpiMsQLk6VAMKURLOtPrdMm2d27JW24EHr6cxX/mqfiCut2hwl1i2Z/eH145NTh3DVUzpB6NrjJ7"
    b"q0t9uiaUR59EHs4npabCGXoc0NGJZZrDi62lkK7e9UJNARX12aordX06SwHz/F5uZbU3InqkBHDyE2ASUn6EsIVW8QrliESowmhR"
    b"mDWx0lnJsyEz1mWE7oUqzANXupB2JEOgS6yhhHtsQef580JRFbooRm/S+4uLdazmSBl9rGzOXCOGF65v/+mK0N1fHp7Fi+2NG18O"
    b"L34VqzAvv7N97BhTXjKd5ebt1wafvxkrc974cvs3n4LwvPnZ8c3ffjU499ng1L9vf/DbwasvA/revfiuEJLUDY1eEyEE62yTiUnw"
    b"/XvJ8T+yLB/pljW3Xz9Qqr8byV6hWQLVFg/WyTx4LayHK60eOpwkEK1oHA4buEa9WdQSEt5hy6g3XEggHz9NkfYNTny6/dI5dimE"
    b"JBpwkTFugH8b3769+cZb7E6J3SUB5gFDsv3mreGFz1FHu2IwhfbdoxoMFo9oIqSJ73Rik+twXkyJA2dBrroWl8M3LQYlUqAKGKG5"
    b"zBqvpeA2v82ay9zDMprBOSaGCrRBOrSFCpGiv3cO40hY/fS6JrGCLJwy2ovP/YUxO4uPbEE++OCdml8AuQ4Go4TKMkCz5OUQrY+5"
    b"kJ+nM1qZPMd8qD3FXX0YPmwfuzS4cQMozuattwanzmzcOAUUJ0KS4elT2+/fHNw8h1eAMZoNTl7cev/Twa2bm394BQ7awV8votr5"
    b"zfcG138rQj9RCARkU4oGeSuwwccsG7yUk8pq5sCrJeaB1nLYLE/JBfNJanBpi/GmBP4AMnk9LDxPlReiQRXGglKuFI2EQxMa0Rhr"
    b"MFt9LvfmAxCE8eqSH7iR/znU8uAMEq/njOqMSZudnmO7jpdfHpx5A+0z+CUximTbb50fnPxqcOXTreu/IV+rb4bHbsF5sXn14uDF"
    b"E/EtEzlssXvewbn3Bi+/h/SBrJekjQ4QFWPUiIn81oMNls992Wu1gU2mIC684nTqzoQEQ1HyQY0Nmo6Lkyc5+PpPW1+d2Pr2JZgb"
    b"EDGYs2qShkwQH1cx7qqQuSBkDMW5vYjW6ldH9jFSznwMk7ZWMgRIL8DSbNz4jF/CUweSUv6nkhHWT2eNB9kGeegouUBjg4OPziCP"
    b"Ki4L5RtEIN9P7tt/gIzNmbnL/XGgtx08tiuDlthxTLbduHWWbE1mLNN052EECzPSMIzhufMwbBC68LOxefsmHBLAm+B4KTQ1VpAC"
    b"uAkckSUeAUGFTV+765sCgpnmpkCovCdQh0tG/rEirdF6Dm1QPPKKUDlJ3sqKdzCUNLxmrDBeCtdI52wlAg8ErR5Ga6nD/A7WUTER"
    b"eXPE3xhYuuESKqvR7CDt8UFttcMwqKPNpziompTSioZyoIu2v6zI8oqLZOtgO6MddI/u9OrMuE8aD7lNk81HPWj3pA+sP0ljjjEs"
    b"JP5YUkYut9ZhBGKh68veCrmYIM6gfwsiiVw8AGLph8ysnI9H1kwqJzY33cpwovh7OlKknCn4eRxJxrN4Km4dO85sVbgbLNuBgKGs"
    b"rsHMZP7LppO4B0pcoisWlHJR4az8vDDa5Rtpnp4XYgPe+AO9WMhwB5IuLeIaUujPo9E9QJFFztaZ4KXit+gsZIWuW0T2yLAdvPsL"
    b"g8j+9Xs7nexps6AZd+k38sOdOY7KkxVLK4O5MDXeYJHWZoRV4pSsVkYF/ngWp5Ch4Z+KrRl/uLqYSdjj1cXcN5o+RhHE+GmFz0JK"
    b"ubt+YxUmV17SOGD4RqRdxvgIZ98dXIbD/hIU33z/6tbVj1C5Od6dgXlJ62SFu9A5s8iwnBuYSOus+haofgeqppnrmJ+VdcuT6I5V"
    b"rbEoQHEpJpgRk00zFkCnPWbhHvrIvyORjFR7dIApfIs0Rl5BpwVW24qaP0LZLegTtb+WYIoSjR/RNU2SnfBeEo0xkpfUF2sdhSKY"
    b"otqE+QVJKnDmTV2QvQPTShExFTVDT/pWS+0/MSPqn95N3H/XO8wBqKszpZ82VEp6R2lV53EHsruQdziZdHHc3c547AS2XOawca8Z"
    b"gqNVt5weNWhG+puHiTvduHET6E8uJe4/r8CUWXgSFI5Gol/i0mT0io1olcQH5YNQgt3lxh6eOrZ97FSkuRdhrOTg11t/+Xrw+jU0"
    b"umRa/jsfDI8d/+72JWC/cKGBKgiT1167B0cpsmaYVHPGnSnNYOAnYuKgfaAaPAYWp5pKHOtL3yO09snBiU8HXxwD4RXesmgo1Prr"
    b"PH4WE22/PbH9/q1tkNA/vji4+ibI79LYrn4wPPk1xt4Wg4SR67x62Fx3rFnQPvQrmPA5/sHYYchSzZzNxLrhxU/QDjx2t2LA4zG9"
    b"8RTbuPMaqgeZzpA0CKrB9pNP7Xls387d3GI7MthOQ3ysX1I0g5ymebLBznUOYfs7XHQZMnNCb4UAwzMZVeSUvIOBFVBh88+3Nm+9"
    b"u33rTThzjad3atr9fu5FU3rbKbeUZTvFVlNUzHT5KY2zm2Ilpn6gzdQPtJf6wbZS39tOKu0MxbFGr84Zb23LVTsj7slIrXxXWiGx"
    b"4/hWGqkWGtz5HRmLX8BdOEpF9F+hemnG2peUJvC/g17G/l+9zPfWyzAc/Z+pmPnvqm5RjpT/0fqW+Ez/+ylcooP9x9a4/P9WHyIO"
    b"nv8KnYja90R6kf80FUh0IP9fpASJ4P19lCHckk4r7NXVGSSlU0pNrbH3i1tU9CFk4PV9lSGikTYyO3nJMIBaFVqRDNYtoR5JqkbG"
    b"CLkF2UZp7JBx8UYpOya1tR25qAlBeEKVyVh1SdqWe6SaZDIVyfgpTqgjmVg/cnc9KgqS8cqRtNLBFRqCF8/gZfy3t7bu/BE1DlyO"
    b"lsRalKnPvIF3s0CSuXYhErf/duw4Hx78ipySMe0WBvD+8we4l2XSyYTx4ecf4f3wuc+GV05Ba3QzrErX6gB2ACnQKjvuly6Ut9//"
    b"avDFr6E5wU8aG7fOoIri/dOoJ3j9r4MrnxoRJT11ZvvtD7jV0bU3UMfNvBIpBAozcEM1wT3G9rEXB+df3bz12tbVm7OG3o37ea/Y"
    b"KPpHAaSnUE6iCDCyLy3zXh9+8V4RQcm+oxaFkpOhv+zZTxi4hmfPDz+/ZfzHsdfhfxjLAl5v3bk6PPMBVcYK197G8LNXr2/cOccs"
    b"8LjOiBrlNnynXlNVHM88Xn8EYIyxYHiM70lisxRHFW1MXtRPFC2kR1b/+b59u0nmzfTShpKZbuyoVBjpxj4itkumI/uY6C4wnv9V"
    b"vfzPVr2sLf+9tC53q3DRET2gxmmaZ6QpXkTv/lfJ8nc1fiGlSaIpjaHIBJoXjaImrYXJ0ryktTP/yVoYUZC7TvyvYcx/gaYmOnz+"
    b"Gyhp7uEh7xifMmtkcSXA+5z4auPOWxt/fRszrNJNzANogDs8/evhqTPAZCFH+vJlfWQHmVFg6hEg8z3FyjiDq4jDZmEN4f2jL1yQ"
    b"mr4f2l4kkW0RRTYNNwV9LqJwrG9rQVZRfK/QYzgO7JrGI1tXt+SLqnt7I1lnFJyxAVUxNLlSTU3PttK6K33ayIxKGXo1YvQSZG4i"
    b"tdqkxkxHk0PLVrH9gMBpE+vffmQ9XDra2g9yQ85w9JVlUR7x8t6ewW+Db/96cOOGcLDNI/IVsYOEl1XKXXAS3eH3HprQJY68J1P/"
    b"i8aeUj6OmYhWLTlWNTl+aumkQvq5xo7BfO+PGa+efmEiDpluKIYz4zSs0USAjI1bJKYmQk+M3/ADg8ni/1naVQWI/xdpWNMwnly/"
    b"Siq0DFuaSNEPhVIcv1B5RnXXEt4urECqHmHYKs86qLVw0+tFWZ0sgyN5RKxkNCaCJspHWoogK2t5RaGuzVbMFpJ+oSMtzHRKy/9R"
    b"mtAfRwMqsBpe3i1S37USVOcdq9EApAV0ZuUwPHl+48YrqDQF5vbyl7Cnhl+dxNw7l37LFd6fvj945xWqGjnFqGZehmpbAVRGNvxi"
    b"fjhorcQUk3+5Prj6G/TCTRg5UcPMognjZ/I8Vqc3brwETXG97pVPN258tPnJGdbR9sUvmY5345t3t35zh6k5t75+FwonfWMm51EV"
    b"fBPbbJxlS+HvYi85GtM1TWTsQikoXtSC9miR+SVNSNZ7ouxil2DxUuZpU3qI6V27fryrkmwo/QjXFBkmnIwYCBBNaaEs70yBNSyj"
    b"inDnvis3t0S4uThMO6wG21nCU+2LjZt/iBzUhm98CTIs9zI+xeVZ2bGQ5a4j7QCgQL2f3gR3oe/K9p6VGlHEwbqcgluN/iE7PEZp"
    b"UygQZl/IZQ/FQJvKjvKDYnSLUjpgbVmxp7e3vsdgNxwMiIziMF5j+zd3olDzAM0h0MszH0SunHIM78G121svfZkIHjreGnqyOJXp"
    b"29WJ1ohCic6htk5rYK1ZtVTywWjZmm3yGU/rnYtZxHISY/CIejTb0e6IVdfxFpmLpMYMe/KxBPiuCPHktupjCDMLVSUzBWMJ9eSL"
    b"pIhAvC3aa3hRKp/lg9MnBuf/wHB8+/KLTEgZ3jgxfOv64ObvmUc5ads33/0crzSJrkRYbriP7rDMqrmjYpuwUX4Lx+72S2ewUOTp"
    b"Chvo3GcsfAZzSD/77uCTV1jnLKoB+4iu7e//ZXDm+OYnv2ORNIYnL8DRwjYbcAfbb53ZvPnJ5q3Xhu9cods/EOcwhebE4Zaj8hgB"
    b"Y79cPo64jAGXU+V//vTOp3brAzNHZVhkZMum4MnqyOKQxvEHzIDBEmAstvo9rtfnZ4FIoYWpdAOW/SLz/Pie5wYLasIWgYEfKBtz"
    b"NMc4FOdPIypQyOPBmTe2P3wHr49fOje4/qri7/270/xq9/e/3jz7Uup2Jo7VMzJmadZNjRwFZfSZGU+bNcySFiT921k0FHVRdbFM"
    b"1cXTinhS4BPsa2zAExlLEsEPVIyYZ+iwgLpZK5Nxk/sRNixSWDDi2AA/lckQzmsnQ0W14ip+xEBIaiMUAanspmkOngWUALazRLEj"
    b"KN5KcgQYegpkzAyiylECGpjBYYVBPqOgCjvWNIYvov5VGVXTh3ZWD8IOnR2pPdPEC9SCmW6UFHrByYU0Raw54/m/XG11w7zQjJZn"
    b"zB9nBygH6mjEvzvk/4GRf7I3wl1thu+xIbTtC4Kb6ILx93PfC/LpQ59zQsqxT+9UAIxfJZE6rRUwUaadXC499koRzdTiLJRZ+qzK"
    b"3gRqPDO1ZnEyxXNWUDMN4k0azUy/xONCmmXUEHv3eU0YM0XlwvjYo+ORmJ/jCRwTMVGwFSYAYSryJWnbEoXguVvzo0RISShIa3li"
    b"qs5NJhYPUj5NOVCTIoaPxkMdfPk5HwXeY3Dm483UQRWRR222DmpsUMawMRpM++UqQADtWdDAag7TMVYxGzbXcsUtzyp3r/+85+H6"
    b"7r1P7dl1oP70Ewf2PjYlNYWg4j/z/K+4DQZpm/zLGf987jPiUC+qkbyk0F1or/bux1GwJWYUOHzz7Ob7V7ePnRq+8u8Yz8sA3po3"
    b"j1fFUgoNxhezMoJpZokEhu9/uHHnzOatt4GHHhx79z+OXWEqmf849vbGN68AmwYcM5QRsmanCywW4Fh9IuYs+qZFGamtJC9HtXQM"
    b"HRSJYDuH9k5mTqU0IvUt7xJDkDG8kXrTkVveeFR9pO8033ei8CSGQbSWzDyIrejw0q/RjIKQgFadLW5OIEi246vQf15iVpmISpEL"
    b"7OnhK98OTl4fXP9i8/KXW9++HgWE2/rLddTKXvgGRCdAne1jt7b++qpYVeWkh9PpcH3E6TXu1JLqZwJRcCVR0THKnkhdQIIgjJ9Q"
    b"efPmtxSQ6drGrY9lPIepA4xY5r445uIf3mS4DoLj5q2TTPqQ9qCAhQbDUizKg+ltL/n2Z2HgGLiNRz0d2jFLE7JO4EYnjCLm2R9h"
    b"Ndb1llXbgnsMyzKGV06iHvziH5k2HL1nW61gzirCx2mrQoh37gwG43obqNNn8B09nFmmp0u/3bzy7uDqO0aczfIBqfWtb9/afon7"
    b"E7NGDYw1d+LzzY/f2bH14Y3Id7doDP/y9fabrw+OvQWUDG13f//i5uULZOnLMlR9LSu6uNVOTs6UCwuxu/7onn+dFdCYF28WMoL2"
    b"S7m0x6QcUKxV5WzWd5twwbXVVAg6C1Y7kXhhsnTgCStVKeaMZK2aavR7pUmQMhYnLErl4eiTJqQtVyXjumxz3ATYKI7maj9KrVg1"
    b"77MrFRVqrPeSbU6SxCLZwfjcDSOyostBfdZim8R0L2gct9RC1r7OTCawlDJeMnhcgdF28NDqhlBjOWyncJ9bVNZ7nTp5eiY/t2A1"
    b"GGbUV4CC9/xuGLblzo7+qHalUzrjOGFj6kxsY3qXTroTmYpO4rA7kdnolMa45EcyIaUPwo5UxC5mt13jnS53PvnkpG6WDxhA97q9"
    b"sD9HhpRF+fv69Eq30+80VpuT5lxXW3z6wM+mq2pUrPXeNN5vTcNZmMJzfUL1LHs5pWK/P82hM933yIatP2c+0J4zf4TAW2UrN2lC"
    b"d2emApQ7SugeB1lhh5GweOkcaoU5RTOjLOw8gJiKLFCETXaOiWrMSpJb1/64JrQRW0UZmplh0cufYkSD0xdmje1j59FXh85mbsB6"
    b"7Y2isXX9+PaxS3B6w488u6VibOYO4GWHZ66ya83t39yh3JWv0H37Z4XExTnIUneVjmTUDZ6MKxPf4fHeknd1Wy99NvztyVlDvukE"
    b"JnMLZvPmtcFLn29dOx45JAH3cuaD4YXr7DVmh772Bl703bmqWoSu9jucH+Q0Ec4xQAtV/oh5uefvu48/FCXuBlvRsTZJezcpvziv"
    b"JL9aiJJ4pz+pmoiYbbzvPva7KPNfmSM7qtzsCftciu9MJI4sdTVxrn7Q6up1q1wpSrcqM+YkHaZbhc1x6yZzKkOh+40vN+68humU"
    b"L35FjmrDP77PmFmQoNFo5KsTLCYvfDz/+8HJt9jO4iHiKc+rYVV76FiIjbxyYfPfv03e5KojRz0Zfyoay9563sbs5vogvAmtVixG"
    b"AjfPTV7OnRy+/g3GJDl7a+Pmi7NGOkTR4MbvjfVpHgNp8/NT7L5m8NGXxUTjqDO48Xv2GcXTv74SOX+fPpGXBYzh8euYpvAydH+m"
    b"gAoMoigsynRy/xmGVeBCQR5kDKAYARwyXvfgas+4n4dmKkTef1ffGf7lFdybJPgaJQOkvOjq8YFU03bBYEJIfnDmPZAG5dajRrk4"
    b"9MrHeMP59l+3vn0TOgBql27OKRiRMKPWBlqw+e0tlmV745t38Yry9U8xZtStDzffO55c8YYHvAZLoBWZrGPCLNo89xvP7N29Zx/X"
    b"mT2588Aj6jZd8lqymfrzeIAeKvA8FyzA+aEid6lWDx1xk3I0oclvB6QK7LF49/P91ZWlMHkripHp2b8LsYPByMv4e/iqbv/6w8HH"
    b"F1FcT0qQFK7Lohzt3LWkyJOQodriva+Hr9yGjYRod/zS5u0LGkCSwXrrELBsEfUiTSt7KowsG7mG6HP7McqnnOoS7RyZQWAiCVVl"
    b"K5NyiuUoEoS2cCxLWjzPvb58trg1qpcsCWpUHVUKyih5NGtZovxz0mNeXrGsilneFBleFY/sfTQRFHZCv4q75qO1XhhZPHVWvZEM"
    b"tVJyBPOb9vPQglDsCQySL3t+6A2CpXXSj4i8PLRfkFjJe0tskHRmw1G1NDtSU1Nz98OT7kVpCVUgUNPr04d4ykBqOZW4UNMcubfw"
    b"3xE9qkNr/AnzKXaPrIBcsZQXR0BRoUlFQTHGoPp8TpzYJEBAH22eSFC/UpkDjDqMcpAVY+AUNUiahm7akCg6UIRjWT7HjoL7+ZiL"
    b"6myK8YEoUkdKqFUYbciUGc1TtkCVgnNmnleI7yCwR2PizzzPpd8BgavXWj/YCfQgjhZU+5VDe0rvGM1WIKMiW5UMiy/lfC9+z8Vh"
    b"LF2uOAIEf4dFSI8kVTufi9gtTJIncz4anMEHnrJUMACFqWxoaJGA3bInrgA1Zt4KMPDSRzBPyCGlGSSSCoFOoQCKRxzqsbTGMEte"
    b"I4wzbBYpyyowchKPpkUE7Vxk37xOuxeO989L+uqNLDDWeU/B8cjpb2QxYdUiBKDMwiNtdUQKSZx0Oo2k7j8RG5Ybp138CkQ3ES71"
    b"fi7hoK/uSXYJO3z548FLN4dvf1wc0yomaPnrRcrR/tHw5HnmErL1yYfDd84zTYOOoZ3M0yRyaMtvXnh14/ZtNvRCLhsyMgKmfSNT"
    b"uwCpnhxCagVZn7yAa9FIOy+MF9Dvmn6oe0wQity9vciVku8YqF3Q2tJGd5N6cV8ohyLYoAZi9KXzRBfQo67/NP1PdhOtCBnJO0nV"
    b"fhHQtmyao3Er4157Mvx7wMjNPNtptfNsaRj7xfWKsqtiYkNcfxV1hheuD059ginwYI81jvTDNd/OPzJjl8uFItdQDN76FPYJyH4b"
    b"N198ANVug49eQpGaFCtbvz+Oovbb76Oi7hOUsNnlsG43RbgMy7PSDZvIa4GMQlcRbKmYWU7aKgcq0PXQstc9xL1e08bvWsOcH/OY"
    b"zBpKIq+y1or7HoNdkcd2J+wufQVNB944sXHrROJm/c6VjRs3h1eODc6fRQ3PF7+Og0OPtcf4+92E3z2q61B7hLmGpLMTgarI8Vab"
    b"FVlnp5QgjqTtjimk6kCXNC0SlURy3zry2XXxNmpT8ZpV6qSTAGe4L919Xl/FXVbS9efi/AtHhGpf9m5Vg+tkuLcqaRGo9vfIifD9"
    b"Ux2MbB55OSnfAvP8SZSaNxcmHgeUHZ114W7DJ0ZBGbtebL+THa5wZFoHzJYes7bMi7mecW7K3Y3xhVa9WIR7z3j33Kh91VOmnqDT"
    b"/5WuuvWEhe6P4aUr/HbEPGUig+hYx2HJR5bGDJKIDPyYnZKs68nTSs6XjUGdjrS95ZZfl7NoK3dv1ENsUzvOSomKz0NRhua8ebzO"
    b"iNpR+9SiCS+RlUMlmotm9FF4J/GUnJO4BGJVJ5iZvDSsUjw/TuLazY46xfi9dn7xZ90UOW2PC6VCI2gglkHSZbM7PQphTeVMkVdK"
    b"icYwyQkyYVeqW1n9n57e+djeA/9a3/fU7j1PURxD2wKeAlbPcl32F61y4W/Fpj+lCoXAK7GPLvuGbIjYLqjMI4IbJ9ZtCeFv2ev7"
    b"i3R4zvRCr+sv5ru5/ze4H682WVA4rFdQBorNUbWZg93O6kq+QKSUNURU0+T9CrvfRN+wMWflkEdyR0DZDoddfimsG1segfECQuIF"
    b"BMMLAIMXAAAvwOxfgKm/APMuwODjeB9iL0oDtpIDZhCdmopsAM59OLx2DlhpwQRikljB5ZG9EzdYBcackq4bsUGOgXasV//yACU/"
    b"OcMsWjcv/Xbr2tvsYg6FaGKkts7fGZy8zjN24ABQ3N64+bvNyzeY/V8+4jlhJMM3r8Hjxp2z0ESB3Pb+6cC/PrmnfmBf/Z/IzN4k"
    b"7TbHFJvupwW60APhTHIvw2u6lWCIZNMDxyOHHjg2uSYzZjNzR/na9sKl0O/HSxzhOGfzDnvtfhhoDMm1F2nkXjjLrTmbFPWY9oqE"
    b"OqgexSbrSRv1XJwpOrvthdmp8axNKnoTpakd13JasUUpgPvhMtJlNgENDcXGZwBLUXSP54vVkjNNiPBqJveEhmdSnpA3Ig0c5f32"
    b"EVX9xc+WNNMoHzxTmru1Vhv1jpqrlhxKHqsr47/WLd13FFLrXhB0dR97Kx5mPNZ94ncM7BAqZug/M0CUV1eDIYCgiwtT6oqqyBB5"
    b"8inYIG6cU8cwh+jzCaYgOsXZ6A12Eh1Nst8MdbJZ7x+ActpgUMlBj+WlBP9x9G7HFlEZ5E3uYmgp4OQ5dPh+L/xYA1G35JSqyOex"
    b"4Tk9i8ARx6cf63EdmRElEFFglU4Rfo9yXM2ZBsapch9lnuLMlMP4BV0O/gIdYchMxzB5pOnBndeGJ8+zJMmDb76KVbVIxmV9knIk"
    b"ztGAGLMkf5D4NPEaZ4KsjXSIUT28y5SrordYbqSOUBmBbDTFDnapsnRESz5JKs5E45cMbNXuOWnnnO1i2Dq42E8XyUtlmIQTxoqI"
    b"wvguZDglv6lYMJWmY4hT83HrC3xhZMGN0G7yBJSkKWOcTmRXFMlpdHnCvF4FUNnhL+wqN258PHzvNvpovf8huuyQH8/GX18ZfHQB"
    b"kBL1lye/ZlcIW78/jkZE7qN/O3Z869hpuV8DWRuDgsFfIDT87vZl3j7xToNzL8veXIO3X0ITmRcxWujw8pfIN4mBs/gHkvYungJP"
    b"uDCb3ti8RJEBN3peSLeBOkBiw4g+M8Yns2HBylOr7GFh6m6XxLi3t2LE60JJUPhohATw/7X37t1NXUne8P/+FKeVTo8UhG0ZQ0CJ"
    b"k0XA6WY1IRmgZ3W/jl8t2ZKNBlsykgymaWbZgLENviXcsQmYe0OwScLF+AJrzUdJfHT5K1/hqcve5+x9LpJsyMw8s550A/Y5+35q"
    b"166qXfUrafPDsIQYHUK+QnmNhiWp3HA8lEajSjJOtV+nF4JSDKUB/7eV67JaFnbsA89ZBJHvhlkCDTnU6ArymnWyey0j1nOF0AnR"
    b"0U9zdohukhYCfkqRnJHAUYxn8zmMLg0GTgQqWY0SSbz1TfgBIXqai/xaOHFS90Gm596atcciifKaQkbzFBgCNCjjE9jJkm0LuoWK"
    b"JLexaIcuIoJs6YiEUxj0ENQy8Lokp9Mx48rEOrY1O1YRO0QkGONjo4mwFOGXtsZ2glYc2LldPmmKNtOzjsDXA40R+KOa9f23J43U"
    b"+Mv+vYZ595mGf96Z6juEYRTCWA1dNBtRezSbgTztn5tDsI0j29pVpq00sM6RLJwtXB7RzGsgMuHeIF8fWrx6FE8OJQfsrRxoTiSa"
    b"O5uS2zq2b4lsa2rc0Zjc2tSxpfPD+LYPt2zpiDfbbi+BSGdHU/O2po7tTTviHVu3xyM7tnVs2ZHo2Pph5MMPtzapRbuad3TEuz7s"
    b"atye3J7Ytj3RtC3+YVNyy4edkfiOrfGmLrXVrsat8a2R7Tua4smuph3NOz7c0tSxrSm+ZXscdICt2wNKPiniQ4hEGs8d6kl11OcO"
    b"Qc2moCSRUH0i1Q0sUVgWckCQ6YS7OLeyyV4eRz3ytpA7NJ7MxTo7OiWRBrnRtih8trDooS2yLbqlCX5Vvp1FiFZjapBnAnEuoHXr"
    b"ZdvmiKakRYyPW6xy8GNkGx00yhMkI6u6Q8ZVJ2B3Ed0sqrerO9R6X5/liGbYCqDE1/NultETYXEN3RLIJqFGZ9IyO9H1Tyyb7NI2"
    b"LV43pgbs2x/14KHQZ2LtCpfjCqHaxRVz5RIKFereY2bAlw60PNymEdU2GJYSIJMxdjfes7u+q7+nh0xFtDXXPYpbK+bKlD4WcQjE"
    b"j4l1kjRasy2bNmzUBnS3jgvFWikblQDxCHihH22SXzs4pL9N2UcRVdYkLSVB3VDuY3pJC5HKz0IhT12v9UkL8WbDB6940hEgsx87"
    b"ushIAQz6LS5fw8vO0bP2tfzkede1/NriMl6Sysv58ulV636ebHR/+mPsL/u+2rvzbzs/29sa2/Xl7tZdiFYFE/l7Mo3RLycCoklc"
    b"zg7896R1lXqoW9yj4nbrJA0nV5kwoEXytbLxqS6+QAQqvsolkbE8Ml4YGwSpsfTgbPn2N2zgxEhmciUv/rDMceASgUpkO6t042Ll"
    b"GCRrmRwCQiNQdI9l1DsW7znslDodSUBqtMzVYF+jztyyGX/1tzOa2fA2Sb6acOWeT1a4m8CXfu3Td7Y3c1JeJNrfH4PXVAu5CiWE"
    b"hXwNGsDeg1TCrqf3psyicnfeXfl300XwyVK94m5qudKW3KG6zYa+tWQIddYTJF2d4wrzjLW7LEm1Ms8NG6pIa4Gu4Br4+DAI30hr"
    b"GyKEKHnqqE4VhfGxwviIOX/dsBfcoGDBwbXlVUufM0evlOYe/royGmk51LRta9jY0sIsI8J5zeVOZZdcdaS2bmpfn9hdtfAtD7qx"
    b"RtWUD+K+pb/Dq7T6JEByEvzKjbDvA0jvemub8ALrDwEcBzqkAgngU5byPw2gm4pnm3V+PppIoewhLjwtT3hFAJ8MW16TkSZn2qBa"
    b"fEmCMq7UfYWpG3HoBNygh4ly7ydv+ZHGPZwI+N7Wx4eAtVp3+2RmRoM0GayJGWqsU9b1AyzXDcrt4gP79e/g07V2XlOfuaT/qlkd"
    b"UctqF/wG27eMcdbNREgT/KhkhQ8jEMOdqY3oq0S5thIpbYleUeU72vIY0oqnoCZjp20GVcE1z08E8HKmAhaBgorMnoCWYBQ1DArf"
    b"LFx8ZbEnUWTqshB0Ig3IcoQrHKbgeWHOny6cHjbPPudgNE4SoHAhzQhBOzknXN98RJmQ8zAWlWCRxE+bDU8xyh+P29GuyhJ9jDh1"
    b"Lt9IL/OV48Np7cQ7lBPfNSft/Kh53HIJWBTfwle5tSD+xllu9jnh9ONMnGRvhYvrmG3cSwL3rAAlY1WIBIq4RB2lGkOH5o2g8uwP"
    b"3gQT8lUL4kInqAF8yeN7SWW3O8kHkzx4tjSGZXh9rkXCcCs+rZWj/jHIOWI3EKroHuY8IOtqiluwTtAa4gOrBAZu3qth4WzetS/8"
    b"90MfHWlprN8RqBpRiPJnw6F8b48eO4hPNg309nAz4Q8aPqCftvuGEiJ45WYMKMxmehiUaDMBWnpF/PlnVfKMsnBoEfWk/Mfgwwno"
    b"mqCzQFJklcIvY/+C921sNfHaN1nKAUSFYvu//MvB1v2x3TsP7gxIlEp+70HFZInY35/GoQsbBLvt42HIoIYG0mfA25FATz1UNYmB"
    b"0zVbYPW7QSVAlosYHxtOSnZPwDdQh/yZcz3JZF+wsX6b8QFsc7tpj4vg6nxL38weC4frZHQl0TWoK57qQeOyy9OZTdNwtNew4ZGK"
    b"CUTOxR8sPAOrjrVE7P3k9Hz6NHoslU5kjn1dH/pUJZCvcx+0wB8MIITONBzBXpdQc8IjA6N4RbcE6PS5mwx8oPTVo5QmzH3Ydltv"
    b"PV6Lh6LtIem7K5Y8aF8hhO38iSGv7oVPGkw1KK16AzDVAUWGPopi+oAqAAtHbl1Y9CjBN+jCe3eAbb0WTqM1mKNCrAcOl0rmKFC2"
    b"TrlhHajlLchtxzJZxzvZsOfLgGqvxjj1KsPKp/I9Se/2RQkKdq8wdN/37heBwuwj85tVDHlURtmZ6aeLetmvhK7sTAsM2QGf5xx5"
    b"0EferoTBoA+8M3M0mdVacL+Qd/cpZOjezdArr2aUFwFH2h9FiM8kGB8ml0qE9ccCRQD/cbyBKcEL+NvxPJvEMBREyAoGQMZ+P4e5"
    b"6ylVFqxgiK0muJbifstRW8TjoTKBI7c0AdoqcCDq20VabsVDeceb6smDssAujuR1RMMXWRj1qieQQqE3KhZQZwvjwfIIxnUigBHz"
    b"aXyEKVxPsilHoGhwq+2cMb7F4z+j+GSmPDhWmnsYLIyPCfDP1Qvm2ARDXpijZ4s/LK+tXij+tBzybAEaLj6+Vjz1ChEXz50TuY3y"
    b"GVj8BhRfcabpREMumQfJsruBk7HOzBSXzzBuhohXWbpprpwOogF37J/lmReFqzfNkVtri4+MnmR3vPM4N2gwwAnsgLXFJ6CJQdeT"
    b"T83Zh+ysgPZRmk1x+Zm5dB8UKPQKfX3GXJkKiF5oNrBMDfC1kt2Z7PGGj8VHRW74ScPH7DAJEgN+NaC7TzipA4NEcpKo0sIyr5Nx"
    b"4MB+AycrK+0lFdu8+0Ph0ihobaiwnR0urs7D6nIwUlhEVVrAKwhwQ2PCItOTPPzy3CsYLqwIGad37TzY+scv9/8thj44SnLyHpKe"
    b"ssl4z+ZENt4rHeoQsI+In3/Q38VTMet1PGW9O1kXO9C6t3XXwS/3xz7fuXfvZzt3/dnuSekCyK3ODnAujv4AWiYqPNlML7J6ZOyw"
    b"r149W1u+g4/7YJtnEvy0PHi2dPsJG6d6k0gY/Hxt5ZZ5b4S8zpLdCBuoOAkEMXND+dIbfAtkdCx/SPQw/8Jcora64r2pnuPW08KV"
    b"KeqhJ57mZ6XpcXP+Bj3rzyc3H04lco4OTn1fvPwNZUzvz/WhtZ8rFk6fK5y6js/zh7Kpnh5kd/R8aLoweJnzkuPZKbp+c6Uw+Ihb"
    b"gUmnQdjMxnv0nsypu6U7w7wAuXx/r+ioOHnGfLXMc0nn4zk5mXsj4vGxTDohe8ckPIsYTx7oz3bQHJUOyje+LVy9hy+Pg8Ail+ry"
    b"rDn2QC57QrRefPCNaD3XmdrclRJPh16Xr78OiLzZuTz1qs7g3MO11Vnz7Lfla//EUvFOlN42xxNHYf/0Z+XKjV5dWxqjkcfFsIvL"
    b"K6WxJbqYigPjz8s5jj0Q9MPUJTprVwnZk/BKZ74pPPuOJgXEmU8drbKWrn5wmLOP1xbpQ8b7Mp3xnuN99OnVXn54VL7ykCYCOyB/"
    b"6Phmjdo8P5D3wipLpqyVNllrN/5vnqnKZziDDGoLWzACMvanL79olWllGuHpNnj2lz0Cph/zTHhnpLGKfNH6hQv7gBPbWEUQj4pz"
    b"N9dJ610/MERUPhHpJIgnq7g3yOd7BBi7kn1sYbl4abx84zYjNQeLSwvA3uEnmDkiD8/eFMk40WSgGNuszE5WZ/SEutPUAC4orrbp"
    b"l7ZIewWTapcjGwVXaWzHRAc4gWqWUtmFazHs8UWVmDf3EojkRjfmijPzRhBOvPKVZ4XRn+CUG1yha9eJ4jyGRJjT93mBPjLWXs8A"
    b"6XxrrgxugvPOnHpqjr4sXH4aYFRsZdUOpcg6pn7fevmRrFWDQq5ZwjOPeB19gn392tf2ve4E+UKZbtSwPjlNrjS9Wpy5SgW1cbZh"
    b"00h9QS2hgri9rxO0vr/18/2tB/60Z98fLUwD3B3Kc49rWvnWf0dIMRN149gh4Plk/w5a0Rc8McbrEz7wmpb5nlG+f9n8YQqjaZ6M"
    b"CVS4xYvG1pxhPh0qz72IGor0Yw5h1iSjqTFHQP4z3/HCnF4tzf8zUHozU1iaDpSvPSreGESsyecvoUnVMVmGDZOWfmDPwVa8aGoI"
    b"2Nr3VkXvjoQUQ183qmVB23CPl0DJ7O64y3+XLSqK1sqORcm0taaqJTcn7LhYi+vjEh5I0kkn4JTa2j0uuknaRt8i932QZx2+E8G5"
    b"k3pw1G0lsbNKpfKiUdaENH3JYdPBShT5a2dNwbl6W1jwDd0FH/VDwoBPIHErUvlqeQ41mhK7D55Jiswmu7LJnKBJOLHSnUHHbpOJ"
    b"KhzbQ8nToVK/5pDgrFPRI8Bj/xGojR3Y1J8Oejg+VBqfp4GMV8S9F52WOCjnkR5I41YBqzrsDigfqqvNmqanL3QmXam2shVWjDmW"
    b"m3/YHOkg/RTMx7NAvS2wpmHY78neTJrzMLLzWNXsmdWG5z80cT+H60bo3158EE4bYHflueeloevm9Cjf4kcN9KAHPZYz9ZHSx2cW"
    b"JolTTq0w8krgj+b0AsrGr24y0wReWcPxr3xRB9oAbmD38V/xuLfEJ8fieG0654FpiQFVSdZJqrWSqMIM9Kg2B2uwlG8eqdDM6YrJ"
    b"K8VPFZ6gVidYX8fpWpFF6GWFx4zdXqgqs3AxA3kDLtZWMzTkHI07/W30i2+f5YcWY+yZYTfF0Ue5/2Ju4Vg80CY741nPBfzvZR21"
    b"jVMVqCp8NZtCbfZieT14CFreso9ll3J/SSkTbX9rmUh2Evu9SzJCWSabOeYQglQDVwUhKEUCB7p0CYhLnH4FAUixrksZJ3coc0wY"
    b"xL3yNOmgh04ByWm8q94Gal44CGS5OSE7AdEH8efftYBURxl/hTGVt5IPDhe+s2AJ2UYLjYSqJofWKUTG7uPTOi2Gu2aaQ0c2adMF"
    b"WZ1MpdpJdvHhRyIeHpMvSRslGyihDp90YSHlwwN0jlYOPeVosxMpanq0DyfSdH/rQOE2XFocP65zgDNxjk2XrZK+vrZrBcnxzVI+"
    b"3kM7w3UCe42TqgYbw1g9BKcit6Qlgcc1mf2+tPQY1s+8e5NSA2GGK9L+Qf0pX102575j7QeW+vyYOfrUykLEC8qqY3H5Gqa6kgKE"
    b"1IxqOQ+12xKeIQzUAo0CJbN13/49u/4k7SxoYhFPXPmDOWqerB18MSccI61UwqKivxXmQOvO/VZfW7Av8aRyX/g5rU5EDf9OxCgO"
    b"tB44sOfLfdI1w/G4qmKcTGdTxMhziDUcVG0b9wunh1EUnLuHmi5o/Rcfli+9Kb35DpG8CVU/iiBwrBMbB/ceMApTc4Wx82GDE58j"
    b"9iLIgFjiNiN/KntFKg/6cBU5xmMeuorjmL8nLKCYluppckDOtAYYWS5a34t3YEEb3j1stxZPxPvyCDT8p4MHv9rJv3iDcfZlMugj"
    b"lE4L5RnPLXrWGx/Ipf6ebNkeeqtc7OqAHRDQbleZ6m4yXp4uAd9itXvSOJOyuqhYzMEV8OEgFCvUjtIZkZxi3XzrDs4ut+bla6Wh"
    b"i4XTP3EycSBvJnVzYq44NsLQaEGm+AaOLGgoz5yF5wRgQq1wfeF3uPCKb9I43gJaR6vY2AOoY+zZbUGt2Nf9YYMPnsLij4WbF4Bn"
    b"YjjxP5eK11a506A583ptaTwk2R/ftWEi9j27kXvyftO25zAcYdwlhg8/uWrOPgw2NzY3bG1sDClGWOj54g+lp6fRZ/LyK3PsYvna"
    b"XdmL3JcYRMNShLWc2rU2m2YxeauvOVXbv/q+FVZMlfPq8TZsxPRILQxPUbf72FAYuZetUypu7BNuyZFMJ59acyKf7SP9GdgddJuc"
    b"i3clW+QkhfeLWBERk56M9aZyOQ1vtWriG7fPWzLXhwvg5Lq2g7iUaoNbwkZzyCtUqK+evbfIcRADt5saG928QcyBylsOWroDl+6h"
    b"7AAcsKbrwjfWYfcqc6n3jNKLYTgHGjjVEJ8LZAe/AgfMPaBZi2CBq1pZeIC+PzLWlidECp/Ra1iFZDa0p6KEUJieLT67La6/qVpd"
    b"pUm4MXIVhy9YwsaNunc1vbU7F7Iu1a8SdwB+O4rD1z3qgMbwVQX68sSeWo8HlkMbq8W5iiCqFAcrB0rVCT1PQY7CFGpQypREdY43"
    b"vIl303uXwsb+P0eTWcnFqjnqaBYSeOvhBMxfyMfh1Pa3YseUiqXYOSrqMTJNx6vcCE8iysOtXJQ9irz6032NfFpRHaSgER+vKQxN"
    b"zVl2ft3KXyltReWN4rEv6BG0q+1up33D89xRRQ1O9I34f64rKexA0yTwgaV39ndjTHUMI7SClL1chFSBcEgeUAayYrf2KRRHRWQI"
    b"MvfCxM54aYShjBd/MF/+CKytuPQG/V6un+EiLI2A3hSKYv5czsqK10mEwsZHPhamK0dLPME0ULa8gS45iqrL0MEgo4iU1cLpL9gi"
    b"JIg9u0NQgXsKG2wHLi1MBCOxgYGBEIjy5sppp9BAyR1iIkCbkhjJ85y/iaLLuGQBVTMiIrIbq1kksPWt6iIBIo43pNKdqDliTtL+"
    b"bGeyQXxbIMJPMUEsyAeYN/YPCHyMGXCbtjRv3fbh9h2N1k/aSRr4A4255f3cH4gaWt5PEJ45Sh9hIWXIVbFFDUE6odDbyRIbjzHb"
    b"5s/yBVKrJjycOOn0xOYoWweMHN6ixYQtypUoj+4U+7stlGDmSGJjqYwjWueTDEBxpIV6lZDDfOM3LF9daKCqt65nGc1f98TJCqY4"
    b"D5/dCteVOEGo6z2Xw8fkkSaHZPnr+jUpwc6O2RnZaR8hxz58LIQ3JZFGf2x6nsbhY964/57SY9WFh+Fgs+IiNuY7W98GZDW6g8h5"
    b"3dQiXUrTYw2HtuZHW+3Q9nZ2NpisVS/ldZ3klX2NqzajnvL+vsa1HvO+XtONVROApbocgFH23UlPD1tG8acYy6akteeUiGf3xYrn"
    b"weHoEYlZO0UQk2dLBbLWj5y+TF8wjbHkKTTd6A3BRkf5w3tjaUXb7FPLLVbw7H2TDfDrjVxJuc4ETTdp9g89qbEP182k99eLCox1"
    b"p+RTmrtXXp1WjS0MzgfyhWbqENYPsr/4GFlchhUMAy2cf4PqIwhC1NpHuqkEL6envimcH2NTCdtJmITJijLBZuigqoQ2cFn8fQox"
    b"3kIsOLGpJAx93sZXI0vWiDlBJD459cpcGSycu1e+eE2TyFQ5CeVVDq9qy/LVksRYs6OpPJiAFvUr2nCjvUErlkKZs8Gv0MaoytEO"
    b"7yZeJaMZpdCoSMppbMffBKgiSa+Y8PT5UJANXSJp5jbp4wQUTtU5warxcSSn+jSJ/oGfd/ZnsyCK1Hf1ox9kTtxqfgXvWweSnf35"
    b"TBbjB2NwpB1G8aVZcUXqz1v5MbN+B2qUukIMgF446FTLYNhwVwp55myi7yFW+KSySoXBZc4NC7OWDl+YXnn0sWWHQ4TkiTn0C1tb"
    b"vre2eE7x/MKFWXwkTBYvb6reXx/VaaYS7gSBl+fGzeFRprugg+ZCmKAWL6BAWSg+PF96+Y05P762PIEjOHut9GaGx+RlMBHkTJdg"
    b"muOZzEnrysah5N4l4Q1zf8DnwHXCr+KNCutpOyG6bIMGkEFC3XpGtpAZclsw4q6xPlJjgtwagn3V/izy96/n2Deu637EvkJa9kWZ"
    b"95w10+Sh/nwicywdPBZP5WWW706UL3tiYje0uPPRrOMCwDpfhTCuXFvrB7ItmVq30hVEUxt304steerrtIqMippyIx1RqDyUqDHS"
    b"GqfRlUr2JMJ2dhGs7k11KmCUFWItx07N+GgJUKaN3re7co3wwkppEgpq5gFxclsX03QuskXLshBY9xA2vBFtRclG1GNubeUq7Hoy"
    b"hJYHBzHVMxXRzAXBwpUHDosBJzljQz9wiZAHEpLTeGGp1p4AnycCPJe9DBWBZTDyI5OP9+xCnTUgEABRcjtpRYjbe6cGxw7uoME2"
    b"w3spyBYaSuNb+3iIjxMUOlOowdMRFve44uVhrYE3yDYWrVODixGeDodE2f9y6w3Ppyp29By7pAhqwmbJyBQ2jvD9MWb5zB+y8OQt"
    b"T5mAm+A4pArox1y8Xx5BY/mvKzPYYktEeCxjBjry9UOo2rvXoYQ5cgtODaAk7MUAaagwcbswOi1oVsaRcctB8/4pJYRMxm6odCi+"
    b"lIiqxlwMcqGkWHpEJnw+Ir5bnfJBEGXTXrgjbezG3C5YGf4Ssg1R8LQ/2yOyRx4Jua+DaEqbjGCQk01yalKGZcbqGgazTtjrt9KA"
    b"hCVXv/Dkjrm4aERyBjrNz3z3kXQXjzTmNhlwsJfncCubbx6XB28SFt9pYAV3fsK9PfLIfPkDpSU/D7IDNMbf0ZklTdtr2n3SNu8d"
    b"RN9mg25S66rjud0UDtXH5bPJzkxvL/Ba1bXKS8fEN27KcG5QV/g/9qRtz3eqcW19VxqXYAV+MaqnnyB43/1Zc+JSUEQfNAAtHm74"
    b"wDcmlUvLxF8ToOsY6l2QzK0ZRIM06lBD3zLyKgbzDI5j0ArQ7PNxrIcIItn05mw//AHSSmY3IyFs7kpjYOiZ64XZ7zEIVDzbHM92"
    b"g0i8+OQjY9fufdL/CtjNnZ9QTbp/qjiJmNdrq5OgXo0NguyMTOr6VGF2ieNhmdBBVwNtD/7GPXcYiQMTLxWe3KaY0P079/3ZMx4U"
    b"nXDzMq7TCIiFG1yG1ZDWEIrntIqq8aNQfvbm2tISKIjWilu1ZNwoV9NiS41AYeWxZ6V4yqphh5sagZ17nKUtOCWcbUyAehHgsI9M"
    b"sbY8yV8YuTx9Kf4S8CnNqcugPUgkMbTzL963V7EBdxGIugSagYr5kyvm8KLKuoVZ33GJDBR1+Skp9WeiBig4yN/4smL8lJO4kKDC"
    b"ggLxnc0t2gI0wYGBAT6P2yUdCtU1JzquB2k8EdSvQ+0DAop9ot3hkj+sXvUEZh3O5DTZlot94rr+9RTk2XUjVvVSlKBpqeVou6c8"
    b"XxV0wsHMXYmKvfI4kT066qnTWpJzFX7tDW+oyudJRlVQMRcZACDkDYKpGMk9sy27JyMalFVRiBePxPEgyDYQqpQjma/uFEICYr3y"
    b"QBKrypisQz0fp0uJbJLIBV1es4GPc53ZVF++7f//pP0DX55Hbz+RuZvsUTlxUNReW4JtXwf+pT0UrP/g09DXEawc70ansvoDLt2r"
    b"1wm26VCTXLRK/Fa7xonhPX2sP53Mdcb7ksFekU+qKeQ+nmqiTdcY9G+IA1CzLqKmgM/oumGLM/8LvmlDrGkPCpZAV1ykzgHIojBI"
    b"ISTTz/bNrCUzO9gliX/o/2odG0RcsjZtCPtdGx0lNnRMdUlWHraosOGZx6cdH3Xlx1fXFi+W7g+JY+3eKgjapdX5sDgZMdgXBMby"
    b"tzdFSOnTHzgjRPHJGPvQSJGPPXeFyziz0fdzMXHzKOfCiyBuGNGH1uWcbDcTloHGXoiNVFndlvTAf1NKBRlL1SpHb1HqH6HsYDG8"
    b"HAm8nxCzwsVWzVMfwIgbG0FCgfqJTG89/oNl4GnY2LFjRyjk0uzc4qK/MlHzraul1JIMFrA1DNYvVGWkcpZxDd/M5aO5PrAw3/9q"
    b"cNk8Wb05n0tk8m7ThBbrEtllDOqrztP1kB6VVvtC/3uEfmAYs9+Dtl0+vcq+oMguCC8Fji0hNgm8FLQpz/8zwA+FYm9OXWXbcGX3"
    b"fnv1LJ9+OPZD0jvCce2Nraj7nR5U3e9Uys+mQWRREUELS9gYWvib9MhMxqVriXiJTw4CVXnHtMB5Sq4JWCHPEK4ciyNq43vLR4lC"
    b"CdtdqE0D0g+NxQDKeORwhcVmFAOxqBz4ZXAa930AhGuRWB0LEmrwL4Pf4CsqKtaJEJjIMWVfpp5R23DmIc7eCwsik4tIZxiYubrw"
    b"Vn35I/b8ny8N7AfLckPiHbWFT6uiS9krwFbfPQkNskoxF3ujUCkNKLfkCmBXyBOjSqnmdwXuQK4SP9WITQU66ua3+A+Tbd69bj65"
    b"g9Gxr15EBdZT4dw5NMucfli8+QRBR86fRVsZFQwWv/9+H7xpwH/h94bSnUV2vQKB1Hz6GhVseYfE15zQB4iNiPZMmWOF0Z2ENkq9"
    b"LoKVhs+YKzdxJGS4A7FAgDIhbMS4eXMJ1pgNx0AHhC71snBrrvxo3NiEOFGcJQ1qz1/HZFOTtwvPz/8yOAETMafHsfg0qIJ3CudX"
    b"QGHj26ooVDOQsHheKFMVFqbgJ071yXC7QXNmCZpEr9/FYaR4zAY6NlG+cRsHNfwQimMAybdPoK+PrAaBv3GDiM+LU3tSmLtTvLhc"
    b"evaQm6UL2auMPfVWnw8xVg+07gTlLba/lUV00N37Uj1JkNHhC32d+yDY1rh5R/uJSHjLyX+0Iaz50vja4pg5M7O2dBFGtrZ42hx+"
    b"vPbqhjkxxKVCUKkNJgAfuR14A3ZxcOeevR4dBD+Ntn2d+8+XX2/+efBi7NeV69H6XwaH2jeFPg1++vHvqN/Qhrr/vej3i5179tXW"
    b"efsHIXzw68posF2ddBNPJ/Trylj7PzxGBe/VDqkv3wWV9atMY2NzhhVXBrILY0cC5ZkXlasHVApYRzSWXYmDunY0NiqI153pYNrW"
    b"NOxMwarcgEFIKJymq4VAWkdpVpZFVZCS5jS686DQ1NvS7UpBo8ldLoBzh+0oy2OepkatUqTRv3WjoQGL48ki2gnqDXEj7yupsBwB"
    b"eTQXe8HS/b3BvEdeZ3nI550Hre3A5hokaQV2SUplh6N0FYw02s2p+ciwcMijtD3N+lQ6kRwIoidpyMr+Ram/2C0V4yJTcrlENmlr"
    b"RLxk8Fo5tdGSFDY60ERV3wcjoZSHYiTeH0EMIc5aj2toHTSuDhpOh89YvNpj6SDvqqF8q1xfTyrPnm4KBpIjKbKdv4WTFtEXR93U"
    b"QzhjYJk+BggHJogm0KiWs54zjbHlDkpqRpFGoNUU/FHSjkU8zQaYqyyaapddh+lBCiX0aLs2Hrt8mMGwrJnzKZzOOOZtpyFHbUc9"
    b"UaS9R5m6JAM3qK3cCL1Wgm8hvOZEszpzrdB2PmdZWnwWHpeJqDYnOmsMkT2mWWdQ1t7MOcakDDstvwLxpB07JMXI/aucf5WG7NPx"
    b"xvrFDAlAhP0doiknzTo6h4KKpU5+RfXwlCPHhjXy63UY5CRb77W/IiHu21Y2cp30xLCuNCNRRN2IHfFsMpbLH3ftw45MpkcDSqVc"
    b"YNXoUsnXhPklvBp2pCWstKkrfQHcpqoLG5YSsG7BZpn7jVaaTrkmNzO2tR/PaREfQKudm/Qc6c+05nrTnl++vyMYAJ5EAxJzRDYV"
    b"/c+XJDkZvwwOKts6jQcOlqUtqJp8SagRDbVtboq2+w5E/Nab1rJoZDqSscPHcsGOeE4is6WFD4D+mRSAja7aGIc9kMPsw499oHgg"
    b"hBnSVUHAgtGLNygcB7xKtDvnFKTGhEgAaxNhskZFexN2pyy9m/aUdVVwdapt75COfeW9lamVqgnl5RMY4CYht+BM8ZjCB/0dltDk"
    b"sSV91xVX7/0cLhcISdYSWovL/WxsJWvpSLOdV21V5Tg5thhtnC90uI9Isb9wZ1bdXh04QihpL2xHk/OMqbk9xWG8o4mPPxaYmhDc"
    b"ROtFDr2jqcJItvic0xsa0BZ1QFv8B7RFzQjbgflgm6uwlQ7li0orQjCX8MiinEPJK2dFEFg2CHdUjJIA0XHB5yiYUgoyqozmSijH"
    b"42lLzEL1NlfJdk1qcwhsVJRdf9EBUcKXsrFaQJjCHD+sVzzKZPBexBsyQNPilHxcuj9bhQBznkhC9Wyrq2ZWr5ZmQfV+05N+rSug"
    b"tk4Ny1U93ypE2Do+sPP7OgNB/TMH5ULrdJBTsUutE5JTeQu3PhGKEDYs0V0cmNYZSnH9OtVT7lDylbVaqXD/4+lQeQwvz2q1+7vj"
    b"5vRQAI8AODrqpOOuXwSSMwJMBFhqigwVRyche4W8fHRlwKVViA8K4k1xr7iv9ww4eNYWB9GiOPuw+Pja2uK58uB1c3ERQYGmHgt7"
    b"JMEEhY3CrZHy7avoZkSmzF8Gx63avwxOuLEMaCJBv5k00rj088p+i89cV08aUK6Hb/R6gvZ8Q9gkH0slKjAsnE5OYVXIl63ckR39"
    b"CRiIzbaa67d6xBcr9lqjLYhfYOol7gB7D4faPzIKY69FsIw0HBeuvBDgIG14GZRLhNpVMCu8iRGHQDQghBTLp1vQlsOWxsBTh2uO"
    b"29WsapVCd+1PY40g3SufJPwD6VkEiVMyRodAI3KsdlPLjqNR01Z0gpfyoVwxtWS3QExz2A568ZCOWB7pTqm3N6TG48COYGP9L4ND"
    b"vE3WXt2Eh/xZMeKDXMenHpVv3BIxHeOzayvXC+fOFS89Mu9eLi6MmK9eINrWjXthY+3NjcL4EBvYK8/BNwSEidAGeIzlYP1Ewg6b"
    b"WB2KqHfEbqJyjloHTAd5aGWDvhG0xMWcm0+0pKGWdDu/cEITv+Rn6/ZsqRu76U7Z8XkdLlpyj1IjQpdPD2m/HSjiuZmp30p0Mw5P"
    b"d/XZKtYlmwirDZFCgfkbH05njqWFVZzOToG4LUSAdKPrUJF7iWq2QQF0hiF/CrFs2ilqHXb6GYpLESYABY/zr3OdrLnT4g41n5Yy"
    b"OoXXmTqkCZBdQfvcnbijPT+ebyBL2rVmnelez/7TFgfReYTXYxpIS0tFjqKOIOLfIXw0oIAmj5NUduJ37q8tT+LhvTROHOocOvBO"
    b"TxZPvWIORMk6WRwIWGd8gEGv8DhavC8Y2/UzqohQ4/B56BLZmwnXVVVQJdJjp6DHGkTO3gHh5EXVSf+hn1jb4aGkkxxzNUA0PWB7"
    b"MkXCWH+T0UT1BrQBtrdFt9inBrbgPCE/ViPgGuu3VpBGKUp6/aGVqDpi17DvMU/egIfjqIi4TA5YAZW6xB32MFKFMc8SkAv9S3JX"
    b"1Ej7qjqUlwmXBUdy0tN1tSvMJfwjDauiNdnco8s74HBrjQGH64N3srt1gG6pcEPi3KlGwBUIeR1ORl2YdoqCaEnWFCv+75kO+s6d"
    b"+DAtc2V1MkIDdSjXXR1xJ8PBQktW9mhs6N0Tam8qHYw0hcnWgT2E1kuxmkWAJgY0GeQpsl9QJ7pUEJVhB3K2bnpMEIBezDuUGeM6"
    b"vWEfCaIVx6aEs5HvKFogfAgvXEGdiB07lEy3eAxh5969sV1ffvHV3taDrbu9o5u7CHfFFbdqmVnFl6fo3FxbV/v6d5rnPmusj7zt"
    b"Vkp4+cErW0nI3apkWsFDnLZCWydHBq97IwmdzdbgCZHkqIZ3k0v2dFmPCJYjpKbFSPigZdn3o0SVtAlpsG7mJ05vEk+C9n60tQxt"
    b"Lap5cMNILH85bah+I5UGcErTGpNQISBaH1XM2GKM2Hi1/mGdxGphaU1idkyOl9YB89ob78H4PmQXyCqwuRBzDS7uBlLkKvLWlPr/"
    b"g2ibhGHFv5uLfoBHcSjkL/BRrN/0OPuBYUDP9TPlkQnz7gRjQdg3A4SwSXfn7sniS4mNc7TKonEhwsGxInoVArXQt9enCQDZhUKq"
    b"jVk0h3JJU9TZCRKNpkbKznOZLFnlWnrivR2JuJGPGqT1k588wzo7jAdtnYfd0Cmyc82bhJ/5xse1oAc9GkPy8Y5fV0ZL300ghNnI"
    b"o/Lwt2tLF4pjo7+ujHlXtHI3YuLGhSlhzxq6XhidLp7/vvj4vLCqQKvmMGKFGw7jNLT868q4cMslvzwWclmlh1fQA+vzbPYqjI/x"
    b"KyiMEA/w89lhNuX8MjiBAXIUF/7L4CkcxU+Xfl25DgOEMgIeblzazkj8/nnwPvxsTgwBAUL10up8aeE2d1qY+M4yuplnr9lC99gD"
    b"4+ez3xrm2L3C5Bg/Bvkdc1+SOM74b1SEZXpzchlBZMlj0Rp9ae4eLBEvl+oNyA575ZGR8sxZc+pR6aUAi4b14/AGI9JkmE+nQEvg"
    b"lVt7dR61hzcYLlt6/hSUAXP2KUzUXIGpj5dnXlg40nWxA3+NHdyz2zZSBeSjA+RMKx6G5esc/siEgT/9e0oUCFG1Pft2t/4V28L0"
    b"8/0Iyhqz7j8SIFL8u90B52RrsjK1wbOvdv6xNXZgz//XShCA9MiFu21hg//VmZutAgb4X2P/+pfW/XtacUqcBy9gfW0KUESVasz+"
    b"xZyZUd4sXVTeDD+hX+xGFk+rbx8r9V7dUN5MDDnqLY0Dedmd279A5/RLXbv4Egf3tv5mXpYSc2GAVNWN30+KM0odcC2uA2QE0uoo"
    b"l35WCfQGgOfZQNvXuV8GB9s34UrhnbrXveAvg0NhIPJ6IO7f/boy9OmvKzeDIdgpsDPa2n8ZnEbXcY0Pdii3gKS8S0dxe20wDiVY"
    b"wSlRZqLJ1WNJ4aue7O3rSrGzP/6cSGWRE1u7pEb/RW0cFAniHYZlD1P9HoRtUEsWcFIsMnDQBbEK5l6F9ZWp61tE3npSGrr04zSh"
    b"BskFu1zuRglnnKUX6F/VVbAD1WCaufjRZJCT19iIWfZF47oXpIbVOFbjatBKJPp7+4InAnn0qtdOYZG5JMqJOE6GUTFPpnOgd8Ti"
    b"uc5UiiFtarrOs1ejN5ntTgbp5MxJSAtCFNFXxW1FZjgSWkDPFbGNMRq2ibuhAc+oQ7dw+i7zutcEDzlQ1cippIoZcMIO+mMUVk7E"
    b"rvznk5PdBx8I0RhtgEnh2UUcufLC9rqYqO2otO5AWLyj9HWptNqhmxgaofEJhghWaVReHanHjNuc77KMutrBGwimdJhjHnZAHBVk"
    b"tpmp1/DiyiOdCSH9dq839reT/BhQZ/EFcRzwA3es9faa+7BRwbrbxIjbXRjZgZw3wGbAM1E9vbGDgPzxMAdqBsoMMKIl/G0/P6kd"
    b"jyCTqRyoUlpQZCv8xaTugwoy15aOFn5quuowwZUlaxC7RTytSuOocKFqlUxQNOxh1tUPs87ImhcoXcJcR5BKIXtruigX20NnVdB1"
    b"4UeHhuc5AiUD5okArgYsLy+KJWZHGacvHYrKIbUJ/zbF5JvJnRRkjy06lcUUaIvBzSjapPJtVsPtwE8341idM3cWwt9pbNKiYifc"
    b"a4tGmhrbFRLozPRgUiFnIkSVKOy7L8zX4J9LBt/W57P9uXwsmT6qZR2gV86sLB4BvvuTXcksQcIq2V/rqoXyUvr6vr6eVCfBeDTg"
    b"Yc6ABA19PeQ6+UHDB4GTSpK+GByviABcydFF5GLRI5zjfSkJ3cVWvkrD64tn470YyRwnPhBATG2UgAlmCeHy0eG+T4QgRypGHfuE"
    b"G2Nko5YO43c+6TDcjp5SBsySbhf0dNC2DSU2EphiAPOVDpVuqrgC2QCr3rLc+k3m20i869Nu4hVIQOJaBErYG+8LxtiobeuZXjHY"
    b"DllNSGm1XqRJ3wjeUKqnA5kwzOGHhfFTmCt7EFExC0/uFcYery3exWjI+auYpoaMKaAYFcbH2IRhDs+iqeGHU/CwNPITJZiaYORV"
    b"7ZI51keYHmjGa6oFoNI90aALhw3apBNb86zzBK3aMJajvL/XzydV4+1PI9PJ9CSkt1s6ecwTg5dmk3ByMSU1IbQh6XmTEYRmXLkJ"
    b"3QdYKl+b2CxkJzUhITFllxRpmxLtxIXMzD1FLXlk+p6pVcYF+wlNxbQ0laUxOmBEskN5unreQjrQb3zheKDrNj6UCWnS83PzwNTP"
    b"LS/gtE+bzhzTPXXUdAt/9Um18FcrbXwgH+/Ql1f6amHDio/WFic3dTtnSdA5S8/Xcn3aoEMy/aUbv0h7L7FjVE6q50XFZslcplTO"
    b"5zQ51n+/Ue3G+kZNuaSxEl3h5KHIJ4aw9SnprjN5MUtLZtAcdDJ5nwS31o6lJ2Es6UiCptkGKn5J8Q3b6Pu5zeVKA56pMwfI/Zcx"
    b"TnRrjMPLuRrGjcQLsjCCwoYNHRRytRSpc66IIGrh3ff3pKBPy5LKg0LEUYPjg5SpucRy5mZUoo2Huhm9uT+glqM8CP6lPVoL23F4"
    b"PP8GYncVHoWiotFitd0tbhGhIuzKkHN8tj0B64m5VMDz1fT16thO5C1C6kGLsSXqQFfpSPYw5MWQgLrwjkDRRH9F1XQlkbBaNF/+"
    b"WFo4a44+Nt5PGKI5ORJPdUTX/GwgC5f26QCpcB9O9ipWyOXgwKyw6+CzClVs4AqaqkcJG7oiYMk8vBTm6NP3c7+uzDDYvMCqX7lu"
    b"3cMweoNAorh+xhx+Yc6jlb/C/Qwtqz6QkyEfcBAhquM/Yf1pp0AFFhwjyBt3E+9s2osNDfSLCuPRk+pNSShhzI+uvKL6aIXEf7Uq"
    b"BEiMkREWoEdnD0hOxoG+FMlnn8FX5J8FZRPji2G+qFiMboM1d9vS/Gvz7og58qS0MGRdOBXGh9ZeDZvjl6MioX3x4k3E85ie5Dy1"
    b"5t0JSnLLyFyFhSnE7iHIysLMs8LEbVvUyCbpXh23QSJ5NNWZjNGjoCr89HTV4zsCz8aXbbHde3bH/tz6t3a9EJ2YPT0xpWTAfhZo"
    b"t7U7IMN95Jeqz1Ya5otLtwvfzQbs8qncv6HR8vNMthfOVKwVRtAqpWq/4C8IoysuUXoyxxD60BWzFqjv7WumePd+xhkSFlHn094t"
    b"/dv1B3CGUS7fFqqgvTvy93TmaLIHdod4bA++N57uj/fQBHYdSoIA5T1r1sXVJdqdRL6RZPnRq0qbsqSI3k7CDa8OW9f1NVLuPWSt"
    b"ntTR5C4BrOrdB94PKJ/hq51/40ym2ElXT7y76kTilE1W1OBfKo8Jd4IonhyAkSVatHjQ9xDruTw4Vjz9ZO3NPFB6eflqaf6uOfxT"
    b"+coTYD3mNObFoPwDj8zZh5yp2Zw6h9ilF19zwkbGtsMEHXcGCzfvqSDFLsULtwawxEw+iXyvK9Utsz0HQxuB6oIdPThUHBtF6NOh"
    b"K8VLmIujeGcINm3pwR1z4axA1ZsYKS49gEnwdXRh8EFhcbgwOfaRwRfQeNH84Gz59je836tOoCfZHe88biGVoQq5odFrcU4W6SVh"
    b"52WOu3mXOXW58HyocOWe+eaK+BpnhynlA4LHjyyVRh4Vz7wovBiFr/KRUZ5bQm9b4FeoX+O0xQLNzJurl37zKVrTOZTp1fYEpcfJ"
    b"J1WhkTg6+RtZ197yvxMB5BB8sjNAGALT4yNxogdUcGSnSUmrjbCOrsoE+MsgThUrM/yvszrj/lbuNRXzrksgwJWqCu8GZz3h0qBU"
    b"bFdoBM4vtKSQKwqcx3jFfu9K8ckM7HB4wsLC2uIjziRS+OGWlTQHiOsjidZM+4d3DsLSUQ4RjhzCTCQLnNLVC6NSACaCdq0k1niX"
    b"/qHNPsYu4RCKTRCQJBJdwJEgBp+ROkSUFvL2QO5kaJRdOw+2/vHL/X9jtNDKSLmi37ZOygSldWklsBeaYGfe21GTIQ65IeH/TKux"
    b"cRdo8RXasGWRfwValJ6ab+ue6Wxdc9WsZgH1IA/mCDHdbGV9EsoCYrEIZ6AkSUdt1r5xgcfnObJD7KYa4zfsesx0PDOcySG35dmz"
    b"tC0mHvJdpHfuNcnDBMPyNoG3BVlENwiellRPxHYNxsIsu9NtoQJnK+ikPdRe2/RomR1EjrpMHr1QAwomuiObY9U5I/4/eQdRHvX1"
    b"oJSKeQfM4YfCwygQQgCqoCAYDjXMh9bZoudVd+xA697WXQe/3B/7fOfevZ/t3PVn0XqYnHKVVSSeIQ4mdSDMYJzpCqxsKkSteBFp"
    b"US3MhxcKHyvrGLZ0HKurtmhzY/tJ7fxkaddbsPRArBWjEA07GF8w1BbdJjuo+cbCaq2tXZFgY3SzI2Xk7rBxpIXy51UYXV+3w9DU"
    b"7YFKXc3KZDUUUe0WRzBVkztNE0MLo/2Mbp3w5jKTzZPmIe6hXKF0rmwsOLWQNW35WhdraPNgSf68UtyuuBhuu9uGl0M1vLlt1DyW"
    b"MHvModmXH9RwS8IFdYRxMbN13nhYLammLDb+BKoM28O+zjVRSeVCVv4Rb4RYxdsiz0F+Sgmp3BJbFU6lnttAt6jW1XZcSHzwKCKD"
    b"g3QWNKcfl24/VrHCx+dAG0H339nHUCAEUpdhmVmMwsUXhUsza4tL5uoFxNacew4S/9UfC09uCyXs2kNoprT6PfvR6uM+7A5JqnmJ"
    b"rQacq8xIvX7LrONCS6z2w1SchXB99RSMBBdEtHdCGJHoK+d773tCs13pNivxSFqjGsO2+anRZsdt7Sfd7EYMz86g4ZnhhlojMskJ"
    b"75w+kSqW3nyFLwIVYMLcOWy9LXGeFjm1cyRL5ddPRLYqumihnzYZEY/mVDsdXf16lNEMdqL9D+wazq6py0rtyVXXQKN1z752vZqa"
    b"rpFz4hQnn4LGggYA0neKy8/Mpfuc/txKYCXkC75khg7tLFYfCzMsMttPGj6WovsnzvtNO/MWIb+vT4rqoixGoPqkJC4T+3yg6TTZ"
    b"QxhNyNdE3IuMEwxK3bUxEFLBmxjYqZakhLgbvVKM4f0nW7da8C/v3MrrydYknTQ8N6c8p2LiBrG27VR1d9S2Szx3i7zqiikXi449"
    b"GqmA3lPLVnFtGb8+uTurpcrdit0C37SmzeLeNOt0UvhNeCvKUuxqo0tSpOwc6U91Hpa5M/u6W0BQ++8SpTiCSyQsdJx69KswINVp"
    b"+82VHlKxnWu7yu1tpJo31XSRZMYrLl/DxMbSn4b4G+eI+0gRGhiXG/i7YQ5PmK+vgJRhTmF0GggJLIYUzl8uDN/mVuoqbjL/jaV9"
    b"fMdZUm1z6BtC2QicclLfDXxaujoQ26DaFsBrI9u8iqHBOsFhVJ5XzlR43sZgx6o/TAI9hVipo1CekGDKWmyfaCSVqM8m+3riUC9w"
    b"qHsz+7BuPhqJsoarfmgLFJ6TBDY1yszCnHU5imkDjbXFu0ACmP967oWVHYKvB61AxIA5MYeZ0yIis4yWnZkAxNaBZYZnWZUEnU2h"
    b"t0YiqwGG7FiyIybCVnPeQapugWBmHuRl3CHXn5VnfzSfflMemTKORmL19fWwtneLY+N4ufrkNQa+cYTbxG3ER9rZ12egoDAyxcj9"
    b"uI4zZ9V1fM/AD7O4yBcgKK/zxUYu03M0KeNj4XOtXF97c6N46ZpIIS36tN3YzNUfzAsTmHF77jnGl/XpnXDHPELJAyZ/HpzlkEFM"
    b"5Dn59OfBG2tL32JOvdc3Ss8vY1Td4sXy6VXE5ZIG2l9XriNI0Nx46fnL0stvMGbx7Es25RZnh4zIfzRpObxjfdnkhnJ4b7G/KyY6"
    b"ppBobEwN0XcuUpiTTMvv62gh59GC5f7F1CkuBwlnG0U2K7JZRkrAQcIX+wqHCAoi6gQ5ryObyqeSOT9fzwE1L4qrTZvsYJsfj3Vl"
    b"M7062Bs95nykylOxJ5S4jlwNARiilp0ERKkoXfyzqe5D+VhezZXif2yKHcUfyxnIH2mq9crHL57c2rS1hI87Q4yVV65x22WZSjyG"
    b"Th/T2VDlaVQYAdOgO6+3Qq5HOrtQSTwh7/PZUQS+DXDKrDhpAnT1z8zf02eETzblnt+zFeW92tRJZe8gaEuM3QzSQAtBcihSz0gK"
    b"RseK1s7z/UoDGCau0lHsSHJgQwwi4tjeaJzDxtTtfSSW6RJAHmHDBtO0pxTmtVZPT8EQR9FrprT6PfBx4oMTpdOrhR/fcGal8uBy"
    b"6fU36DNjp1JB9soqYeHqLfPpGcTLIysL8hbHtRZyLUZUEWNiH1wO6j/pNRhovPTgTuG76aCdOQUEOIWdhzEZCj5buo94A/8RAUEE"
    b"jpYfgVXjoRLZiq5QpftDxvb/iDQpOW9AXqDsL3x/Z2wzQMP9SCRW4TPJfPoD5xQvLdyjvC/2AcSeLHTyFC49K46N8OGnnQACKMYB"
    b"WhlLZ2DxE4ofnOPmuNuSnWLeoW64cERnmBXQyFnpI1x+/jELXQ9/EJqw/AoeztyE5mJBIHQTlSRCLtxdKkcAVxHn0BuxBqGdYRmZ"
    b"/6+iYi3H0wa124Xjj/N8C8qWfaA11qmSObtUYw96cN10ZB6a2gY3K6HxNIaVdQspZ60aWyKO5GC3hWvpQAokQdk9Gd87TAnGR5/R"
    b"a1HpTaKWJa39alPtVDoDqdyKbi1jCrOyZx42uhFII2p00z7pFmAutGonq9ORH8QQ8ZeYA05oB0IJbRwdaJ1av4LNReEVscrgXL5f"
    b"lFY12ZfzRgxq2ug3U5rtDntZo6z90s03llDWuTkqn+tu95gjsEmk5HHEPZfttUpNVkN06EmnXzxZ9JO2itwBsmsWTspYPtNHP8sW"
    b"++EYzx+PgfgJ4wpSZy52aIG9uPJkysRnhfGx0ptpOI/QgjB6FhRQ896V0usL5shSsPRgiLpK5WJ9yeThvmwm5Gxks/EVvPkqm4ka"
    b"jDZSevNdcfmJOfituTSFegidtng2sp6kpAJD08WLtVUCL5k+g2fn3B1ONBZ2dGIY7mxj0BhX+chg51c4c7HUkzv/+ZLbh0KoTs8/"
    b"N1emzKmFwvmzPOMG+fqUay4H/+2zzEADHJ2lB2fXli80fPln/jkqUqOhW9bIErvc8lC5b5jK2AMGRTHPXoNh0M8vf38UhYwJd0+E"
    b"3HuW00IiIsfILWic4VtApUTl/sOthuLWO4TpqUEk+MaIfPFZGCFWsO65c9Jl+BammXPcSdHdEdqBrrzANmcfGl/Fs6AONXyGEChZ"
    b"ozi5UDp3am3xNowV1OCwUZp7COom3kOBRn31dfHuktU9F+GslM7Z5JJHbG96S3WrCBWkh+5oMMDWvuc43Bbnlse1G0Mcpsll+Bv1"
    b"3ulxZBIwSPiJSVD8TPIZCEBrqxdQXZ56xCSztryK0WcvRsvX7jKgE9KECu3knGF/LglMCP9muYN+ovh0QggLa/+4GGsqbARRrErQ"
    b"9WMy3d+bzGK8KKxbGBbEzfZsGauyiFVRwqIvQ2OkJGUZrJjyxLu24HIZJFBO0z9tuMvdRN69Qi+ygXRmnfXfMxjuuAH+AD03wE4w"
    b"Z5eKY6PFJ2OFZ6+LF2+urc6aF4Zw54BMPHyvABtmbMTKl0gQTihxF39CpCaGHYUvDM39ujLmsTS2Yp6oQTF3rNfvWoh29Qwx/QGe"
    b"wj94Cv8ojr0CbaW4MPIPazLw6kHx4nNgKv/gf+jZ9CQUB0Uv58g5UtPCJYVuTqKEPAxpRt0IiegjMIlL1qQby83Zbu0YcpVdd2qx"
    b"EHiNDhtncLWkUGKZxNa5TFiFoNXUtvy+r3fbcmdQM91OhmWVSGeoAOyGkBeV81kFzOjiw58HZ0USUXlk/Tx4wxxfAs7F2q1gT3Pf"
    b"AWmXL71BMpoGnjfj1e7sTXP+Oy6xtjwhTtvZh9b5a06dU09QPGxYO56eKD4Arv/EyfVsg0lMTVdQYbd4egpoQUAYS5QQwT8V+ZIA"
    b"15D6HrFd4TOnjilseH1INLbfgwOyPPcCLeZTj0oLy8L+O7jM8Tdifa9Pie8xOkImhRlzehTWhN1fzbPfomu8tYC0ts5VEnKWCOp1"
    b"i1nyZtlaQx2NWTET0ioqv7sRSzWTotIo5TMa5aEDswv41bTNigH6ClxDBmLJuGQ3bcGSFa5OIsLz8qR54RHHHfFRaQFDAz2htHfn"
    b"pwaGmDN/OFWYmC88uUtSClooeKVRJrl/eW11AnHs3F0B3ZYWhkCAYhjqfUSvM4RXx4ELSLr8HP6JkNV+wotyyZoBGkOspwNFZ/hD"
    b"nrfOsHWXUQItB8Da/X1jK7rleiz2phajn/I3S9rnY0ruABifdYPUT0m5yBKnPBPYbYGQP4Ot3bPXU/3TaDWbjB927CYhi5kvf0Qc"
    b"QcYUnBgB+b7w3RlzeQm/+9REafV7CsBYMraD/PUh/Nn28+D9CG803E1yHxWmvi1fvemWiRnXEWM9Jll3uK7yq2Dzn0PF1XnY0oxv"
    b"aO1KUijgrVF6/jLE7xxaxY05o/nPzv4yWZCBydwnDs6joGSBACt2gZOhQB9Asw3QfXHpgaVvYKAe8V2R25jCynAr3r0M9C80twZL"
    b"cROYiIK5XCs8WYaB6RojWhykjierOdU2ayEnv2X8PpghiT/2anHYi0CvlMthfzxSzkovb1LAz2T5xm19EED/bIzF418YPHDzyDXD"
    b"QxIFet4q6MVbqRTLSvohH2tGMEVrtto7tHsnvUR/wkdlYFhvSTtW5ZioxACEpH5Ul9H5dPHeTuw1IEyRqZAfS1ERYGHwFeDF/UQX"
    b"de5udFiPpbOOTbEUlCQV5uZhhNWUey97z3sUaMTbURIeEBvI13wAFMYGgYrKp+7wqQAkx1vQpkV9T3rxako6wMCn+xgpldsGzi+O"
    b"7SsvMHBT6sOcbkCURhxReTLA4eI8HNy9EXnLYKTq1O2un8kfqqX+73zq10qp1jh9TqtcjNVnLVmIJnWl0uShyGzIs0gilaPrS0vA"
    b"U+U99M/AEXpHxcDbI2HqgyUSGDF16E/g1v2ppM9+Ebq6+f0c/P+XwXP413k8GYMVDzCrU2sJHUKVOisWq7Qn/gfpe4YFE2wJyGg7"
    b"WLxvk+dm+PcLFjwIG3hECDZXXjB3herF2RVzaqH0YMiL/pz3xnI1Au+JiPuKc+8PwGKRKAFD+P37ufdz0fdztGT6Zm/9as+BL3e3"
    b"xr7a3/r5nr+G8VsdrayhVeKAvhVDXvKiuvvxMFe0EHkwzZgTl9DzYWXJaIpsazRw9Sj8Ec7N0sgj89zD0vSqEWnc3ui1hG6hm1Rx"
    b"wf68KVAj1hY8gerWTaS6CbIWclVI1VfwV2Q9TYxnoc+hFfgQ7/qJyZ+QcmlK+LE+CqIk4FyRKEh8i7oaiaZmpiiZb/Qd87N3QR61"
    b"8rDfhn+9SxJ4G16ybj7imI8bQ4S5CtnmjQbDss7Dz9I+H/w8k+7+IhXyVxo2GfYVPSkE3vpnJTM+Wo0XhwvXnppL98s3bllaAPZi"
    b"jt41569jickH5ugLvmhg4QUOkrWVW6XXF9ZWLxQfLHgLQOb0eOHWS1XIWlu5ag6PAkOwNWFLKgICZZlHl3ZY3uepg8BV+H7uf7H8"
    b"8052Imzztkh72Au6xRkwr6SH82IqwjLv+eo327Aee1VYat9mA270hH3HR6f8Nv/Dz031yBSL/99/Dv6/zfFbbA4J3S4X13WhTu5Z"
    b"UUO95OZTAgReRiZCZMuLC4XxITiBUOhlWRdYPN8ml56/rKumZbE65xF+STaTyuukLhGe9/g/WicyPUbY1CgWK/D7gMfRj8ZmdG7n"
    b"W6FQXe0SgPcSu59Uot3qhFuLwF0Db3CSX1K1jLtipk/o8GQaJJnST9gJMparhHzNhY8n4wgfjFkm6Pd4NhlXf0+kshTHppWRD8KC"
    b"FthtWjZp45G5x5BK57MZ5xhsiDPdti3nIz8Ydvn73/9edGo9DqnlYE09iiHy0kklaiiWiKd744f7YyIVugxBz2TzIgH4UeGJ5oA9"
    b"JCIPBMyVV+arS4XxU6XVVdiPd34CWYm+aTIrIkOM4vIFoKnyyDjIZ4bozjCfXCnMPye3LJAzbxcGh0KqCMXNMq4YooM9HyrMTpjn"
    b"5sxrD40GxATrRT/N4sUfwga7fxauLpQWzpTml+Bn4EWJTHpTPNvdnzPYR1TxDV5bnGSIIqEGT91hp39244RBYM7g5SXMWQRT3/yJ"
    b"5RNgCMfWsQnkLeOnlJTPCs+K7f4i1rpv52d7W3dLvFVaTM/41Aq4Lhz2AhOVmfgyXbixa/WIyjlTKNoIhi5mSpI4T6705qo1fTQ+"
    b"/jgH36D0ZkQP9pHi7zXy+R3l5eBPVmWaBHMAAwMypOQaSRf6IO3toy7oQT9A/K5egvsb6O1xYGQEElzDRomjneYolLILKShxjpJK"
    b"jA1HHwQO5fN90YaGSNOH9Y3wv0j0/QRT5aeCy+MnD/NsQ3W6N9LsQ3Y4Lt8+AxTIq4bZqSjyDR7CRkJkwqlpILTCzJu1xfMYjzRz"
    b"tvT0tL6xVL0Kml6ie8PFu/hNePdQxie0CY3cKl57XVh4XHzwLWbAGr8LD6FROANRj5odNOdfFa5eKHz7HYbi0HYqX5uGvQEUgN+o"
    b"JdK4pbExwl9dm81g4cr98qk7GEhFrtKl249BrcKkX8sXYC+y1Q7Ix5xcxmz2Zyc4fxePb20JrcaFi69gG9vx97M3CzdgBJflNkd7"
    b"FdQ7P1YZaAv2SV9/DoMEO+M9iLZHjGtDWGL2HTodhjxYbSPhHt+zL/bV3p1/a91PYAXEbL3hPgTHAzKDQicrN8PHXLV24BQUR54Q"
    b"urh7ar/9ZCWgPI1+FLA8DNzDBev7HH7JOaFHOFWxVMKBKLAKftv7p34enGV5qqH8+Cr88/PgDSATYLFAhUY+cziZNsypcajI3vuW"
    b"Vq8HZ4mCL38ECjb+5VD3ZuG1guF9Hx/5JPoxfMpP/gV6xI6N4sWHSOxXHlAk5iP0ybOuCYFYhmfNJR2VDVuPHSGCoHDSvp5U3nKM"
    b"obdBlVSUC1Jx30FXkkCoZMy4bvXWYE+yjNERc+bifWuGCOI3NkHcE3e76kvyHoqkQOLkm/gUqN8Q+FbS09TQDbN8lUmp6hGqXZ0b"
    b"CWEU+vGnP8Z2t36+8y97D8b+9S879+45+Dct3gAJJkbhwJ2gXqYwjwLUQyFXlI7t3bOvNbZv5xetsYNfxv7VF65bNkRXbSDV0Cdh"
    b"IcYtKVvDUzqtq3wRfoQuiqkaQR/QtyPcKfcMObxfDELEjooaWntHBKiN72y5aqU1pAZwi6IRPWAnCwUm1XwY7wszx5IJ53Jh3wH8"
    b"gm4pwdNBK+XMvVoJxyJLKUS8YCf+fYCixD0qwfb/C4uFHohSgotUyp8R4EwcmKnEmYPjpD+oBPoG35gTbrIXXpOWdl15Hwmh4Li2"
    b"fKc4fTZIDPyrbGbgONkY3wyX55YLl56Rr9B5OBs3MRylOT+O0bzT0+X7l0GWLJ07RWkOz5p3HzQgHAwGZMMOtI4Vgt4zR+/Wqb7O"
    b"RuBzEGqSCSAayv0VgDYwwmn0JfqDrQwKSGAQjmgzC1A/gvMD+cgcXcagKLx3HbwI/8dAIr4w5cBj89wtGC9s2NLCAiLS3HplztzS"
    b"+UBTyGAB19iP6c8NOnOvo1fw+TGjN5M5GvwP9FieGDL+/BksEhyhI0s44cUHKH+9fgWdw9+wIsau1n27LJcHOMmtmSN7vvJC57d4"
    b"BE/eLF68aexsPWCQ2zKaQGE4wNwjX3yG0bIYzEQrDfNh0aG49IBEgJni0oLx1fH8oUya6pt3H8FqY+fLyO/wc6LRlpZJ61cZwZaQ"
    b"iCymUF0DnZ4uj5izT80bIIx8V3h+nqPxMZgr0mhA5ygtfXPOCkUzz35rDg8jEVx6xvKrPkP4D6pT+DEHHhPzp2yZ49Tj2qubMFZu"
    b"gIvRghUezpnfgeQ7s7Y8jI7c+IaNyyzg/DI4pPeCBuyxfxZmH7H8zPHHHBzGRAP0xA95Bnw8Ia0OvTGHaSogBFKEtDnxDL0VZ8/D"
    b"94YZqxOyuM8WJ/MBrdnJQvwQylmBFY5xGKrY29eM+qCuVojuuLBn0FR/T96VsMrFlxq9zVi+vKkG/qTwKB6dTxE/HvVF6+49O2Mu"
    b"TuVG8xB+njPPgFkhndwfYhkwaqh6KIoei0u6NooIubMPg6XVZfie5Ss/FlfnQ7UH9qDSQAJKPp7Nw99wLpL2d1SDi3Z/DZkXidQY"
    b"l0LPqshRLRZmfe5snm5s4mjiEThUHOBA586BkNOAZ1/Dh02wg5+MoYA4J3wTS6sL5Wso/ChMQN/AICGhX8DFBWTA1ybQF2xmntwj"
    b"F6RMhOtNKnx5cAxaNkdWcavfPQOniAbUgGeJrgu7vgBm8Yjn1Ljg7mSeDiEkRw/BRjbKa64UDvq66FbRQOxRKikgMAuUOzmcn458"
    b"BJ4e+e204Lo6LVhR0KcEQnVMh0m5sQZEpZqJvoZwO69epS3ZZYRRqFiDXRXbnw54gut+iqx7eQkE8NLCjbBhHa2IGoGZfOmeUxzg"
    b"mI7purm4CMoMHNfF5UcS7J5lggALBXyY6O7DGBfflcx3HhKLEKT4bFBblDB4pog2+qrttWKC6jHwsgn85u0nQ3U1MvdKjP0tBU4f"
    b"awqi4evmFNtoxJPwQnbaiIRaKSh5w+x1A8GhOkvVdxvxB5/NJikci9RO4rkkQtgE/hDA+oFPKT0AcyGOc/o04LQTShmdMeD4ZPQQ"
    b"zeGYJOMV+7zC9im9/CaMtS3bjoWF7YbJdgdFW9uCBuflOYnFsv3pDcE700e1dY4gGrgFeYWNQ90tgU4gOT+P8Nq9wT2PUN+B2bnP"
    b"Oa48CLwRzpgWmGTYSMSTvZl0Czoj4iEDXDP4zg5212LXuYIGMNjlzk9ooFi8Twb9TEvfcXJMf1R6swrsbW3xOgpIU6fgNF5bnLQM"
    b"Inzy/w/gN0zkm2gDbFKYit+nr8hkvEVQT7nTQ+ysxJFcG449VyxLe9B9NaKLpCyMht7lEfw/hyl29Kd6MCcoOYZrokhYZ5aExaLf"
    b"YOIVa+t+zA+2c2/swMH9rTu/YHyMON7z5GJd8Zy6p4RhKag1G3YIQDoyJY0OGaocZtSb7ul10J2Zk95Ha5S5/ZDmPA1Ennunwr6p"
    b"YhSq7bhVUeOYschkMLDZQtp9IkOKIod5ehpUZ7FZS4Oo96Psb7Nqx/WbWAUnP+culMQy9ivfMWDEN6Uz4t3HYURRw7IGMaqMOX5Z"
    b"kQX5sgXUeXGwUaIjvuLhFBHonEanJF+HOkZPo0D8NvpXx2s7akUpO+4soKgVIOqIoCV0VOt9lde9yUQqvsejjDJAtz5zRAxKaegI"
    b"32erT9igXRFJGmUXoZms3zTK/Ie+qtifqd6+HvnZZWHOCSjbg9KHhXS9kUbtu3NXiVpJ6teV62xyKy0ss9zz68pM4cot3SrHJiLK"
    b"M3IOBaenP6ClD7Vfg8Uuc2GlNPKMLXzSPqXfSfcSb89n453Jjnjn4f+b6W3DlEKeXnT1QelHSM6lwfhDryQH8mIJuEqVqFu/iGts"
    b"h8Hu6EeW1nJIjLCGkZiNzMkFP2mBj+sjxPJHwXJ11YMJN3TJ0NbcSCizVvLrj4zOQ3iI5Fv6812btwfCRkegN5XLgVyKwwkouD4u"
    b"sUIAuLldWjVEN4UmEhJzwWmq8BK/XKBuKu1pDTnNGaFKElc/HGCxd8PWeF0p2TmFPsqbvSD3QUKJ6I61LbpWcsh/fPuIpjDpojyD"
    b"Py9OsGRHtgbb8oXQI1OXZSQHhoEtX+abS4y/JhOa00kZB0Xhf9ZQ292iiDUJefnl5TJeOn+PLjVpYGurZ4srl4u3hhr4HsFcOWUu"
    b"LqLt/tVNc3ioNL9oPr1RWrgkDHkzxeUbMMTi8gOEs3kN3O48DNfLoZrGa/kp0sWaA0brPeCbt5jTMl8lPBnMVMYxa3w4k9VQaKub"
    b"OB9TkJVQR/6ykBMfZ23p/Nryi9KbGU4YpiYSQ0+kbws37xVnz9POE+JhTwaE8f5eIA7njGL5Ro9ExLYXQi4fS2azzqRAYpaXnhVu"
    b"zPFlGjpw3L0OSvba4t3S6jzeUFOwKvxcmLhduPxUTdWIF1swaHHNMV56cAZPGbJNle9MFibF7dm5y+a5h07HfUz6+E/7So1NX9/P"
    b"CT8TOJ1GHhXOjKJldnaoMDlGaLojoA+ex4twuikL4D3Y2HlomzPdOZeEU633pxMxRM5hAGK0qwWbPNgioaNbZTeg+8f78xk9xyRI"
    b"1km/pE6V2Jo3i8P27ZyUlc11Ok+jmlqOSv/aJ/9LTRO9cIygc0xM5KbEX1mWgrUJG4LNtVhsw+fegmG7RSPo9UL+i6I5+ru6TQMT"
    b"mFFR3Cbeo1U2UUAZMNNNy/sJA961CBujQkthu93QusF5/FNqOEeEoM/HDRoXxcZbw8LxKMNZ3xB8P12sqkuhU6bJSeBIC1YNH4Uc"
    b"fhAO5xWCGQ+LAiERn+J3cqiu7Udiff3cQ9iQzP0t7FqeHv/H4mk8y4Cv0FmyAaYR41zhjEvvMW/uwZ+FsAdhjGRgun3F1vyL5/pA"
    b"v2avJfghRuJolSqCBqHtyugUKilKuQ5Hd0TsCJ5JxSYqRtJXXUr8D+RyWEeWkeTPNfACx3xlzWjVKxGx/IlkZ/Z4X16sKn4GchmU"
    b"7bxTAJAKMdAg1CnOHgZnfWXZyXIRUC3swuuF0Mqtgxglnp8ugTQDtSqFQYNAeeM7ioYgqVCA2yKSCPmWXXxFnggkNnq56a3708JO"
    b"gf+DdtyRjNH0EOiRjMvk2YKe6DUvMyWrpJZ8eb0nWWO3VM/oYk8fJG6V6zORh+3GQ29H8FL1wp7JDz/e0ZMM2osQqn3wwP+TnZkE"
    b"NmCggbqTBy8GXpXS5cw6rOAEgRzIY+PjkNrNqeMLVV6AGpenAhEyJbPRgrwpF8jeUZxcMG+fLsw8K958YtE+Xho9XkA0xCdjeJdE"
    b"JOvbdqInJrBDMenI1kY6wzSbLitbOxorDm/CXLxv7E92JbPJbNRggySlGCudO4Uirf0WsxIYzY1bCL6Tzfx/at25u3X/AaPwE4i4"
    b"5/xXi/k/W08506q3r8rGt19HJnGcTpr+nnwqZqXhroVDVr9ZFgNv0aZRvZqEdrW/VPU6VsZav8+5JbxBivViMome9XEYua7V+Eui"
    b"590xF/yytY+QpUyiho2c7BW2ity6a4sXOeIaPf3vPkC/t6uTxbl53q6OzVy+9AYNF1eeobnzwoS5dLHSIYN3N8RPte/ONjVblguy"
    b"eCnFRvi3GbPqYSG0ruHcMbK2eavxgRFpbGoW/9S+hrnDqT54kO1OAvslazIyGUy1dTRJS5BL/T3p/ORW12/LM5NpElZISOoIwG9H"
    b"6bKePileNuGjuPWo0lraLUkfQhKA1kFMVgNyEVhAfZcyIxkfoTMpo6GbIl7F0mLCTgLd5WhSxtah0BikMYRC+gyJN1RbEPxG1F/I"
    b"+NjY1kzRsx2BrvzxvoBEyqfXbdFtze20aB0kVDjfNjfu2Na+jrO9AzgGzMuId+WTWTnTd7qKliACq2fLITTVtxFBfrsBv2cIa9ro"
    b"tHnuZtQozT9lI5s0r6HnL1nl3kIk1exybLeQ2zXWF4k0x2L/tjX2b1/E/vTlgYOxP3755e51JV4OKsY8YzMa+ELEahob19WMQpQN"
    b"ULt5+9YPtyFSPbl8/FdAE8obgSa6ESBJsQHoCPON4rDa62o9TRF2ruJxqhIbcFZJT0FRsbo67c09e3PdFKbXrdz3ihM6KgRo2XN1"
    b"9wgvohG2e7T+b8bzBv96i6/fiJ9XZOjDywc5uHfmPtG2terlDqxZvfCECfCzCtl+8OPCs+h6Vv3rtPi4UDFs30nWd2WyvXGY7kBn"
    b"MBR6l4Ov+z8IRyAC"
)

_EMBED['xy'] = ('新云帧享.py',
    b"eNrNfW131MaS8Pf5FVrlwo7CMJ6xjeN4r3OPA07CDQEecHh278SZI8/Itux5y0hj7BCfY0gAGzCYhJeAnQDhLSG8XggYG8M5u/9k"
    b"Y2nGn/IXtqq6JbU0GnvIzd3n4YCm1equ7q6uqq6qrm7ekLa+uVXKFLN6YahLqpiDWzsxJ/KG1P1H/gF49oWHq0tnrcXbq0s///Zi"
    b"esSIm+WhwWw8U/jtxcx/PpP6DrxbHJdapD0fWiuParePRd8rFoY+0hVp74Q5XCxI1Z8v2UtzkTcAVPXco1+nTogAs+W2+Ijx69RJ"
    b"6/QV++qz2qvD1dvLtalT9nc3f3txyj590zpz/depw9aZI/b5h5g4cdV6cAwStfsvrRvH1755aR39ce3LH1cXp+Cv9eC5tXTutxeX"
    b"oS1JWrt1Ye3aL5B4v7dPkloyamZYa8kMq4WClmthH6HtYoEKW9PHqo+WA4U/H1aLJV0ttBxa++Hs2uFvJlsOQSHr+5OQsBYeWqeW"
    b"MPH8yeryCiTs019bS2cgAYCrVw9PesD5H+vhWeurVwyUdePy6uIN+/4v0NtmoLNhOj/rtGXPLVSf/OAOZCzTopb0FkNTy5lhAHf0"
    b"8dq5+7UHs4GqThftb0/bF44D6q3Z84i8ZKdkf3eNANce3LK/PBrA0Jie1YpGyyE929KSTCQSk5hkIP8yppUNvVjo3jygFvNApt2b"
    b"OfK7B7XCOKB1iHX463v2uZfBDhPgllJOnaiUc38x9Gz35hEd/+0sZLXx7s1m9+aJ7s26MaLjJ7WQLRf17M5st4hv/LM5X8xqud1q"
    b"XuveXNAO7tDG9Iy2HfKgW92bG3dRhDOsqVmtLI1VRqVuKZ/dFoXuSFukf+38V3ge+PjD9Ie9/6EQgTPyhCm1vpkFSlxd+cb+9oHU"
    b"07t/a+u2jq3vb/9Igs+E4Ol3VUPraJf++9jXkjUzKyVbJevexdqJI9LOA0De9sLPUrLDyTLVIZgSt0uri/fWLj4ByA6wmV+njiDw"
    b"6uWvgE3s2ftAV9bDR07b2/v2QZdq96/BR+u7izCInQe++CIxnmB/WqXaL8/Wpubw05ak2JB15k7t9nVoZXVx1r56be3OKewKNLa6"
    b"OANkAR/Wvr4JNSFde3AeikJlrHB8CdgL+l69ewv7cEiypy9IKcmafWydXYHeAwSvjeuP146fqp28af/9mr0wI5UmMuWJklnMFvPA"
    b"rZQcKqul4QmEffyOdeJHa/772tyKNf3QOna0unK/uvTAETUc0QQeGnBlBIweR/D4R+vYKfvkK0hD7er8E/jkdCUZl/bu2d/n0l+W"
    b"CKVFN4BoJJqlrGqq8QEQdBWY/RbJR0wwn9aro2vXlgkITAjBbA3AHNJMNUvctkVSs1k1CzzwXxfb4M0EkTmiD1WAJ4bU4n9dbIU5"
    b"sp6/ss6eAHSunTvMRNT97+1fTrJRICrPPLDOXGCjQIal4tI2oI47tQfP7EdHYPashR9B/FaPPK8uXLFPfo2sdvGpPTNbu3az9uws"
    b"SMzayn2GgT921dDzpWLZlAaIxp23YdUYzukDzitJLJ4uGk6qrDkpw8g5SXO4DCwI/Olm6Hm3HMgHgBrXyuViOZBXUstGsFxZ+6yi"
    b"GWYkYpYnuiJIgYPlYp66GjdKOjI6r7CfvamGhLzK3iLaeEYrmVIv/YDoYCAyOdUQi0WLAyNaxlTYV/xTggLBNrcTdce366Vhr1Wg"
    b"YWwyzT7CW4MmvQJAK7uLBS0IXeSd+LD6eV4146WyntdNfUwz4hlq1XCa5Z2glgfZS8OG+Xe33Q+QyLsledg0S0ZXS4ugIsiRd/f1"
    b"7N6BX8VlX47s/fB9zMwU8/EBVZ+oFEjgx9VSSY4c6N2H39ri7fGEHNn+Qc/u3b27MMdZN+TIR3t2sKx9WjavQz9MDUQoVGXSGL9U"
    b"9JFKh6nmRou50tuduVzurQMfvDVR2TGuD79VGRlmZT/auWPHrl4s3ilHIjt6+nqwOqI0RYOV/7q3b9vgSMnMJj7Tk31/+9t4ZVtb"
    b"puetf9/Z2jf2fwC0HGPlPhsrJCtvvbd9sNJZUYtvF/XOhN5ZOfDBgf2d1KJTrnOjbsUi/ZHIxz3YpeIoYrSlPZ5sRUS827O/N/1B"
    b"b8+O3n3YwUPyx4ZW3tozpBVMuUv6uCcmyT0ZnCp4kwGROT2j4rS1IKfFJFMbN3FB1SH9Zsub8mTkr/v37BYBsh4GobLc14HMq2wv"
    b"FkyAsrVvoqSFVfw3CRZbYFCzm9RXqDYZ2bur5z/WG+MkAH5DWn1137oxi8vs6WX79Iy0TxvUyloZJBmTdtaN22vHz1RnjoPiiYod"
    b"JGa+rd6/BuJQehcVUmv+pbV0Iqon4sNZIzcQBzJU2MJHn+1TLkypemnFmptFdejbv1fnL3Jhu3hrdfGEU6ZLCqH8FmkV19yf7Jkp"
    b"WNZYL2qvzsHiJbUn2mhFsS9etR+fZ/oPk8L+8UjW3GkYZL6t0tnC1toWBsf67rjUmkhAR3DFS7Z2SmyZtl5exGVxbhrASn37JfuX"
    b"wwg30rfzo949HyOPvh3Z2/N+b3r/zr8h0bcmkXk/6k339SEzvZ2I7Nq5v4+/JVsTkR29fT07d/GMtkQC5sf5ug3eoMewhlSXbjPt"
    b"GVbBtWtP7atnpA5chaB7a9eWQE2FxYrNC9NzWSYuktt39ezfTwIsFZWtmdtr88dkoGKeUmJSVK6e+wXMCszlKZa7/KI2s0S5LKXE"
    b"IoLSB8BO/Gi/+JmAsRRVYwo45bIUA7Z0x1o5D2gleO6LAnz43s5dfb370vt6/q/HH7x3Xfyd8jI5Aymcaeex6vQj0JRj1pkbtetH"
    b"Y/b0t6tLMzHrwgLUjFn3n1pL92LVEw+qK3di9r1bqy+vxqxjX69d+ikGXV1dWYjZh+fsqQsx+8jd6oWzMevmcev5cgzqEszTx6wz"
    b"f49Zc6fsqdux6pV70NOYdfTp6vIF2UOBXNaGgMuELiFHXDoWW7t1yV58AD17aD9/GbMv3rQX7sbWrvxkza/Eqi9P44/9+CH+1MOc"
    b"ABNCgNiaaO3AxzZ8tOOjDR+t+EjiIwGP5Nv46MTHW/jAGsltW+GBRZIJSCUSMXv+iX3xJ97WJJcefLrXQbODUYa16u2ziCcH9wzN"
    b"oTjk+OVTANWr55Zj9pcn7COX3cli+OXzUj38cu3yy9+NZgexPmxbsw+tpVsOtmsnHzHcn//fxv3bCbIwr8c6nUT4bDA2W4/oF66s"
    b"Li1Vb0/BCB+vPp+L1b56BMY7ZPxBhPnPxAo+sEYSaySxBiApFBFcnGzM/Q5rMyLl1OkQIhcCX96rXZsKcL/D6IwCOQFz6qy9moNS"
    b"jhBwaJUIuBkkc7T+/4VPJojXJayTnEerp3+Cv9bRZ4Cdu1DLvncKv1aXv8Vh2U9/rF65WXtwLGbduwUMVXtwLwZvYIbaJ18ATQLy"
    b"V1afX7W/BDKbX4EyMevwZXvmpPXsJp8C+/xZ+8yTWPXcFfvJMiDLWlyM2XPfV++eJSTPwBwdvbu6+P8I10mHQRM8EWRRd+VaB5lg"
    b"QVe/eordWrt+JVa98RKUlBjwrX3huLu2HJtfXTqJFGufmIrVnvxQXT4Ts0//QJJw5Y59bTpW/fl7/GZfPGovLjaFjV+eWTf+wfEH"
    b"yWcyEtm/Z18f1x7shSkwMHAF5yla2iENTMZzMUW5tQdfgcKCuTyFS30kqw1K6SIZOkYUVVpuvZU1s1IuSKlDMg5sHGqN4e+kNFgs"
    b"S+OSXpAMs0wVJMiQZQXMyJxuRuWYrEj6oDTuAh/UcyaYXFEOuFgxUauYZCYb1DX1bExKI0SuGHnmY1k9CGU9dSQ+pJlRKK9gmxwE"
    b"h5mC7H7XgHH+HJJHtQlEONIDjKGg5kkpZx5HzBlTcxXMcnEAbVIzVEVRJmPhAPmcCzCZ83J9mLxWY7BEICJQcoSuD5TqNAZpgKEr"
    b"gmROVBEkn2SVT/IAm2R4HcBZIXLrF6D3iwQCqIeJTrM5Avx70x2JbOBgkep9WOhROrpgLZ0HPXnduoy0jIHieBqsJIe2SkgAiX7p"
    b"TQlgUU6uLmcc1XiX+HQcYRmMay3aum2b6LlI6UhO425GLjWOGbqbMS592i1Fx6U//1lKKtKnUjQxnky+S7QvbZYS450JScsZmpRQ"
    b"hCqbu+HLe+9RDnS+rnd1feoQ+qQXxqBCKYVdlbZCj/R+RdoEdbf1Y7M6by/iVkAklYtmdCwmFQQ4wvRFo2M4gIIifSFB8p13pGgn"
    b"gC4oikKDgK661aC/DClR7MinBBlSMTZ8963V99bme2vHt8R4R5sLXegLwEdS2v/unn9HQvIm15EkQ/lKLopk6cgoKJag1MFhPadJ"
    b"AwKqBoF4N0vJwKBxylQ3S8WxRFXfDNIEqoEJ9PWWUAGYcsiI977s9FIbL6mFbBq4Lwr/eFcLozAF2N9OQFc767M7+dFkBz7h+xbo"
    b"iBJGCG2twvwdZNMA0DEhIjIDrIRQxxPJGGQnWunZTs9OfCYT+GylZzs9O+mZfBefbR347NiOzx1Uvofy23f0h3UKB9Uu9tzrIsr4"
    b"1MFUVAdiAty+CeW2SCP9BGHEg9Cu9ItTpgM1F0aB8aWEf+IIHFFGykwl+/uRpmCsKV1qacEa0Eg/LCK8QGu/8NImviT6+70GtZyv"
    b"yfZ1mkyIQJL967Tlga8bqh8+TKKHlm6J46owKiDrU8lMjfik7UGXyArk6EwP5IqZ0ehB4AlM8CYMgJfTDTPKMsOmLinKFQPJ6NNu"
    b"oiu3cLmQFYoD1YrS0fCQM94vqAT9PgKgPhiK0A7OkpHaRs+36Zlsw9GblGdSnol59NMv1Gyl0h2sToL9tLOq9GriK/600rNDrNtG"
    b"xd9ilVgXktt4XdYua/AtBifpo0nEw78ArwfIA8ecaTy7JF6As1TAnApcqLZBc0Yqg5PbleFT3N5fV4cXwc5xcZfgEpW/JrlIVVvx"
    b"0dYIAPIjAlETvqoipFYH0npAWl0gatJXVYTUhpDWAdLmHw5rNekMwgPS6gHBjQmohMh/U0p2+JiqERn7SZkgbJF0H/8YDv+UKmUt"
    b"nQENFoRoTNLHwFqjrS4ODmVzQJCnutpa+xVBhR2YMEHxKqsT0RwsUlSZfQaw6GV0Oak4OOj1GMbvFgemEvufGfBBxU6lupLQKAwD"
    b"s41oCmU1+9uvCPVSSZqnKLYMS3hre92ChWXaxDLQcliZdrFMZ2gR4hwsEfxGw6a6uBjwz+yPx4xmWVPzhN2gBMsMeEPCVSyvF2B+"
    b"BXSBeARUKo1oIajhoFGAqEcaAHAIwnv/lPck5acPhmao6ekcmTxo3NAFIIE01IlJJXUiV1SzvDVZlnEP2t2AZi5p1GPP3AFLW6Jd"
    b"6FO+nWTQbSnrtPTX/VJ1Zho3oWnHG3cmjz/5deoIACXgOul7rD0iBa43ZieE/GRrF8vHESIFwedU19ZkBymFiD3MUSScc6bQ4DvV"
    b"gDExPQJHFocZKWa1qMz2JRQi+AiXgsK+m25IhaJJm2CCpcbw5xWLF7SDjLmEPNy/SgNGQBcqFjJatw4qoV7QTV3NpckY6W5V4pww"
    b"2Jx77Tvbb6HN/46tPzU3VCzr5nDeiEkYLWF4hOzs87mNRr3CcRgH6XW8VhyGA6yKLCp/Mp5ICP9aZcUjVhgVsg2Bc4ZYLEeVIAbh"
    b"U7xSgrFrnOi3UNagXlBz+ucar+CgOyjGuBBziHegoz3NSFqw7HHtLmtxozIQLcupT3u2/k3d+nli69tbWvrRKIR/Acte4dW2dEty"
    b"t4z6XrQdzQ+gLAPtj3b2oFLuZqzIVLQfHofOZDWiMK4ShG+0ihWBDdhIoCIJC+wVGr4xJFqjG4nA40MWxSPh/p7kBFbhztNvL+ZZ"
    b"yIh9aoZtKNmProrxGwLH0bC7CQPofMD1H388mmMcRP4Os6yXoi6FYgGsXTcKh5cH6TNq/CCyZLC560rid5GTg/PnwPEk4p+l9kSj"
    b"BlE8IoNDa0geBs6mu9UrqurilJHpi3uatGILso9TVpxPIRcSQC/6UKFY1mT/+o+xQyiiEFI8xzEFEsyv8MBQqCD2UE4hsENyiB7F"
    b"h0XAPH5qSDzEwsWCqRcqWsSPFs4WIxQhIfKEMO0+l1aTU0wBAY3IHzd94yipxVls3H0KmWASA1GYV8epWrwMIiAblfvRmSdmTDoM"
    b"Ch3EKu+ItlPd3Ib3KdWFNVFlVJpEsNtLEQMbO3xWzlaXF6xHR2B9tC9eXX35Xe2XC7AWVuef1F59v6HPJ71//y5YPtA7YBi5eAYW"
    b"cFNLw5SqlZyZxjlH8aC45eKZYS0zmh4uGiY6v9CVqAL3et/HtLI+OJFGQc5hbu/d15fevWd3byS9Z2/vbnJp+UNo4gMVPZclvoCF"
    b"gXAQKLC3XByf+ABUxxwUODTJN2kDhT7o69u73ynEu97tdAyquDIcN9mjUDnGA/KY1IvRIs6TGBcEOks33/D2JCLfeY9WTzy1pw5X"
    b"rx6OSSgGF+4qIPLsC/dgPlpqT4/aF5+ignJi3npxxFpcxAlxKlSXL0kJQT4KOkZQXyAD3tALhqnC2k5KR0yKkviKeWqtoqA0pXmQ"
    b"YPRMmfFrJYCieqzvY78ME9iLbnzAIqyZw8Vst4whZzJ2gXrIhPT7vX1cLg1ncT3P6hkzKsaTuIyDlTwCh9LOGiwGi7il+USEVjiE"
    b"MgQMcZIlYwqTwjFpDIUcrxfXTS1vRJVJzzJ3SwAg/lWUI5/F1Ww2zapHsWzoYmug+5OTbZzkNtT0qIP/KhsKB4SEnmWaXZA29I6h"
    b"aNFmxD9pKrk6yAAikysajgLDpYsYxUYs0YspjMeCrI3FGBSKY39ilGq6i+uLtjrYnPQ3VFcSMWGNAeaIGtqQfzdFDNCLf1YpAr0g"
    b"mWA50LrUQa0bVh0OIaOa6ZJqDkfNiZKWBvMoZ+BU4P5BTEKXP9QAPRbtkSFHCQJAqN1FU43r8K0nWUx5cMhkoMroEXO2KX3oIdZK"
    b"NdOpfp+uKgejy2VYcOQWOT5SBEOP4Yuxi0GuJBgKKr8yRVU7aB0u5jWGFT9i5UCcO8ImkDKLeJfrQbHYcAZs9KAPjS5Qfxi5C3T0"
    b"IIFr2ZRlEEH9xdqurmqqeo4BHtOz4R3lEeSbsi2bDH/c+CbDDcuGpBOYvcnAVqLCVoBJwNH/iRHoIBNoGw27d6B3n8KTez98H5I8"
    b"lrCJHRk3driJzRcMCa/fMOThrnEKGOfqlBJcKpT4sDae1YdQoGOvdvQeoLA3tAW1rNzF1gcg0UoBvQO+rAHcw0LyreiYjUyXzTh5"
    b"haw25qQxdC4RT0wi9PSuPds/RIefE1Ib37cL3Q4Kfdy5+71dO9//ACPFUrii9rsziZHOaWazaFoWuZMN9g2JhXaBRfHr1CmGtV+n"
    b"Zq0zZ+1zL62js7Unz9d++M5auoXRevNL1v3L9qnj1aXnYOHbF2/VfviZVa/df2hPz9Wccx0YvH74a7Zo82aSibZEBzbx4Nnq4sna"
    b"yop973p1ZtqevlC7fQRjBCj+GZrGcyMPF2uvFgKR3mj8zF+1792ovbq0dvwUmkD3Z2rXj65dPmMvLOGm//QcxgCy5ljwtNs/MXja"
    b"nv2BjpvcAd2tdvswquMTaRBojjdjdvXFZdDpaieOWNNPrelnDlKORLydXHmT8YXzl+gZsUrKNqkNuRzMG5AsW7Pi+MD1p2jEK2XQ"
    b"FYr5aCdRTlTxW8FIa9AAGhgdwtyl0fAMCAohRIBzGVAJNSmX1MwocPFutk3K8jhTwjswFbxzdoR3zlPC3j6jR6CnFCX7kTDdUHnn"
    b"C5AqfvCF0TvfiHj7BYgDzpcBquQe9wgAc896QD5FCPNgAY4JFM+GCYoDyNaM1k185Lg5dXNYctjDt3mGpg6VJyXN6QS9CHMjbWWf"
    b"TPj0Z6mtI5EIXUr7ytwSE4C7A/DXcLNRXRPYT/AMM+8XWTDZSr5kRA/5IITOY3CuX2NehblNhCIbiNfYk8uCEKYi/opNU4AshIlM"
    b"gj5TMNC1oxoZXe/mos/QQHFQzSKYABhmAUC6HNuPKSrcimUmA4Wnb/EWMfFoh8zNB6ajB80H5uMeGEFQ3FT2+V9IpCuiOYCB/ywk"
    b"Q2EhCZgvi1EafNbpNAmVGJCVOgWKWWfrEKZLh8xU90FT/KWIBbnbl5XBHOpSwl+SsV0dSP8EKdwl4K9qUj2BIfyf+XKGZVwWEFmC"
    b"8Sdb49Kou7qGm3gKBpYQ4XgLhmELJ1xcCc3Otoi+Y4HPBkQ2q0M2lGQocxbb1+LzII/7dPVwUnRPBDl0KDCzJ7cbEXws4CAKJV/H"
    b"sFIzJnMvGcNFJHs5k9NpjJQEeyQb9Dhx+eL1o+4r8HCxMPT5cKVIUwtN+IqEj9k5+RQyZMaFzQ12wwGT8oy7TMnwcR0KW6carSxN"
    b"LVM+eRdYsnKaPs7kbjJECm8gdV2gQWltDOsjOrwZk00g3n/I7J+J/iATdfsXviCjbGhPMg5lQoKvB0yIR1kj3QgqJv2Dy7orpP6R"
    b"hb44GhwtmokhZQLKCD0VsYdQCttmI6SkK8U81AYiNVylvo9SUVMtD+H5GkewosNIy4NthT1Er65aNut3XoqjTdhHt6/b389tbBwN"
    b"6uOoG6O3Sth1wQUGctbxLhvr7B4YrOMGzm6UTp11tbSErKLugTS0V43UW139jSEY4SCM8BphRTm7GWG77JmcphaYzkC7e35nu7sH"
    b"9efUp+/0b3lH2Hyi0tg+T4RsvygiKOYP18AkAeaQNxcGjNK/IThJ9rsgJO5toPIsXlXx5oF1mhSeNDrhoviIYRBdGt0dnvXHJ0tw"
    b"dvKSuu/wY3BzACx0TgRYnGkZ5AfYyRUTL9tRVYJkwt3YAmIDoEgzDQAruHmOAsMHgB2CXEximcY9rzeexorZNK0j6HbwZ/M4U/wJ"
    b"fCnpaKg7vOF1cFArDOVhbTQrwa5n1WH45uTL4oEngljW8mp5FEO9Q1EC6xesMSWQN0HAhlbW1dwOzcgEvzggQ1okpxcfXmh7WCBs"
    b"BuigLMt0qCk4Eh4Z7qcOFtkbPnQVRF1dBSe+uEGVDKxvdXVYbqDHE2phApbMRpCMDHpUg5BYbkiV9ECuUh5ohDVQzcrmu1Qi0IsB"
    b"L9MFOOnjUwoxU8vlMDaFRRrXdY1CIjHqSzP90lZgYAKBwOr5FyOc3XAT6BoqWKronQaEUDhGA7mhBBdgLA+w4Cfl8FE/c3lq621j"
    b"MgevVsC9gKivsiIGwuNhYq1AJZT6QG3EHNvAgu9R5qrkvsPBAXE/fRCDkeDhmXD1sodVD5U+4idP/gwO8MKOmKDcqGytPMITHLCO"
    b"oE+TdRv9S6SHe4Aw6+NybhdMU912U8NyfFq535qthVrJALO3aKo5ThoJb4bB9i7hbGiFSl4r45YOghPIQsNtFizja18rcfnPGhIO"
    b"JxTyfqxppRCx7K1ef+ILl5fzhriUCXRUyPuphRoijqQALF/xfFw3svoQLnghleTq3bubDDzfidGweWGohkNO8ibjT+i3yzquu0Ke"
    b"042O6zbtPvOBgW5Om3zeei1+EQx1NgNbnEBqlHaOGS7MpicERfLxiUaqjgIxpLooEkUAJD99AIBZG9O3T4R72aDB9PmEvvjRvxw4"
    b"jXuriL/7KIYbty9Iad8ovGzZVXZoAWsMyrfC+QYTWBTFhoLLIotEQ/ncuCFBfPuaCch7p5m0X9xHHAmoFSjcktraAtLikwJKigZt"
    b"ZsEqV0g41OW6umPEk9phKg1poCCHfqdeI7Yb1Gx8ffLpNiKuEd4G6gekwxUI2oQL1RTwJ/Alp5I1LvoefYoC/Qa+ZfWyxj/X1RPV"
    b"At+Me4qBOM6G+gJ+5DOPSgNLNVT9HIKnpWRTVuJyjEkX3M+kBJt8+/IR++JVKGGff1jXJG1pYCghAKULPMK+wxTj0N/gpgSISFcx"
    b"EVZbKB6jJYyvM47SooNBChAM9Jh67j5+4ZPEtn5om+ass31zmV2AY924DF3GWxDuzVUvf4VbyaCESHjRUKGSy2HMxsIVvBhs4Ufm"
    b"84QCfm9gnZM2wxybpAkxn5Gw/otnAPub9PXWfSprRiVn+hzBLHYaQEacA0qlijHssw9Fc5kZgCGWkG8XznGCrr64XF2+ZM1eXV2Z"
    b"taZeSK6VLLXwi4UAgVJHRxwvl0BPKt1eZJ+6Zp+eCa6uYJ7mVTMzDAbqp2Qq/wUApdxoSYyVpL3v+M7Qk1UiOCOeKx7UylGlgf1N"
    b"bg55zLtEg/dQJq3w90P/I4A75AHzVhde7egGhhLhK3DZ73EnGvVszg30bVS/KnXaNemCSCIVHjmSC4EElBEGCF0MZOWX5VTsE6N/"
    b"C0walFcaQxeDJrH/qHoRtnCDkKmVohOEqroDxrBghe+k0uxKqy++tY5OI6Vdf8xuPLEu/WgdfWHdf25P3bbnn1g3V357Mc/vb2F3"
    b"tizNMV63ztzBm8EQEG6wvvquev4SOxzpO6Bb8YaLvAXIqWxAbv2wen4iYiAEBs76hnCaCPh78Y1179sNovq292z/oJedCWbp+t16"
    b"vlnPY2syHNkgW82c6PMUqgtuT7TZuvk3d56C7I6lQjcvXSeIE8Tr84piNQzpfQe74q/PGywVS6yvJFw3bIHnEdyke4Y6YzgjJoGI"
    b"4c9aqd7nGzp+lpmC2nS2w7e1zsRuEBcInMQGBhqz6nh8oD3o9SVmITECCp2W5UUpNrs7p+YHsqo03uW0P94PeFJSXSLMlhaptb8+"
    b"4FfEnIg3Z23FTgNm2PVj/Oox7xYyjhDEG0w26t9RQ8sN1q9rtMR765BuHEAb9r1iGeQ+VYlJnv/Wd061mIuiaKGwIJAtn8SjKCO+"
    b"yJfalegnf/niTwr3Y3rOXr5SKF5zebVQUXPU5HYMU23QSb4JIIxoh4ZCV0PZF15FXFzRu8/HApoy1PPcI8yfkBuMsw9o1LIE9dhf"
    b"JD2olw0zrZXSB9VyXiM/JnlTuLTbus4fyTpzwf7lcOMybmeZglV0RubYl9nxmDQCVuZYZVToOmg27CY/a36+uvwVuyv1txfTXJae"
    b"uVO7fwMvoFi8Z1+Zw/ualr9COUw3MVqzj52jAXiJpBMmi4pZTAJtorr8nXX6ijV/NYYKljV3iykP9slb9vQdRVCrmImSHyjSgcgo"
    b"O5uVxOsWWr0k/npJ/Cuces0bQ7AmZdkxKDTFgXS8rVn3joSYhOc76N5PZDjWpp9zPqPQP7nxVaKbDLxMlJ7sOtFN2c0mPibwwS8V"
    b"3ZSVQ/a8ZOGuUQDg3S4KL/77RTF8DR9eOFs4vPAYN8UX5OY62NzQthEdZRQ8/wUxxXR6oA+FU4mIpvqtO4Lgbm86IXIUxOG8CBuc"
    b"vqwBfA8H2Djazu/JaxSg8ZnhRXYfkoHG0aleGZ2MNd5obD4+IyDYoVK9tK1zMvJodSQnv70SBIkfGh7XYMxUT86CKQEwG4SLuIHV"
    b"esE5l+EWBo7hxrSraJq6MayH75iIp8sLpgcl40Z1JBSMdaVAOwLAeJ3UY2y+foCu2XHihL1wl8W5Ve9ftKfnMFDPCeZjMXnMwnAD"
    b"9eyZWTBQHNNu2p4+u7p8143Yk/bv+FDCe14ffon3xNW3K4q6tS9XMOLu2we1V5dWF+9Ul7+xv19gZyns0zdrzx5bx5fIKjyMd+u1"
    b"Sfbda3jz3vlpFkfSaNrQG0pYR1TwKMVbh6GCGG8IXSd8QS9hfn37vk6IPIJAFYISjokpG5VMRjPoKpbiKF1Fc/oZLg/Tc9aJK2Fn"
    b"f2Cy8RAMPKE/CCsS0l+fDBUMS26uhywmQkvsDCQo912+yERfaS/QXyf+9RRQdjOgT4OCMqGKJOTHxIWVXaycdgJlKZqXXazMr+cU"
    b"bln2o0MAQjEuJiiLJbNR4AfeZ8FKhJGyS8GNglKFuabbG50wUPvCQx61eubZ2vHZ6qVlqGgdm609OF/XTIOAhGYC/+Ry0VTN4Pmy"
    b"kIAwWW5cwgkGSzQu4kaBrQdHCOiqF2qNw0Dqy3J57I/qoOiEDVhAZjjn1yHfeFR7QjfG05Wa7r3IcvMyPiYdHJ7wKSBM3/M0sXod"
    b"rLllQLBZsEAKL2mgEdaV5CcasRSdUg4nEBceBvd0qTm804gAJ7vaG4IW1iLqQGByGWoBA4haeIn4eYPT/WX33miQoeyqaSYGHVE9"
    b"vbp4HDVMJySc5YOxX7t2yg2PhvTq4kmmsgITsXmsY1RnHlB0Onxdfx0KzZ4XNlj/zZnZVrRD9Fzu987uujP8erPc/Ez/7tluYsZ9"
    b"s94aNu3QR5m5YUgFgM/1vRwoa+pofaROzOVSxodscWNcKnvrEtlQzKJaf2mi6O1KIbhlV3cayjXT3BUvfPXa+OyT72jnerFV0K0G"
    b"UVVNWYRH8X+4aMIixPM+/EJljip2vZjP6EUfM0U2sj06us+M9kpoN4eul/PtneDPpHf1HO1re7fP9U+Kizlrru4wG7SYkvlNZyTi"
    b"+QVokfqjdFA04hsPM/mFQQmDEfULGQsDTTlXFTerZEQ2tjmEY1TrmBkkM4wmrYzwYAsfKZOz1BerodT7k3BbDiajUXRHyPqIYWIb"
    b"h1KsuxI2E1rRKMTCd3+VcPyVkFfn43aGSTfrsTIh4gW3O4PwGoUXeGGpZk7jtpKz04xZzMjhOfniaEXVKQi3LqJdmCpCdbgutMGN"
    b"jYGJMZm7gjrSWNgLLUKF+g7xM8c+WzGAHfFbWMRHnb+froPpYnekcNTBeHFt/vqeNf+S+xbYGeP6SB5B6GBbIFTwtpmujoRfejiS"
    b"gsoEHJ1shXOYnJUUrwup0ww3ki0ZUJOHiuUJv7ykuSoNOYLTcQP6/o+GIY1fNJCMkZGMJFRiC1nSu9gzLivowaVdIa+Aa27LCWeH"
    b"XQg94UdJ2cUKeraRge4eOuWGYiqDPnX3ii1HMgeWQQ7buZpcON5r+pyZArNkcs7GIkaAetd8MsOfnYd1uydmCsjHcJIgEF/cXVNw"
    b"hGAXF4oQ09IUDHS7B2HQbZ+suHMlbBi6qaprlnsXxjpXwwZu1WINORCDtjOSd5dwtA/+dm3Kkhnd1OHlxua1czH/H7j2vd656nWW"
    b"R7bb2czamDNMN0DQW9KofYHjQdVHbDYMTHRCdSHHM/8rOQxhQ6U6h0Xe6Zbc/+nAx+CZYqXAOjFEgdWsNWLXKOVtkZKk7yBAyvbP"
    b"jCDw8AMIPPyhU5McOM+iNJ78wHuXIM/pWthJCplCI/DUXKBL1KM3vaHEJEfMAiifhIX3MLFKxBOUqQ3kJtvG8UtNqv9ZRc+MOofv"
    b"SkPdKAwFv9FBznrIBA3k2kaiNdXVVidQebYXr1cnVJ1duoOhXOBOUDIwO0lhVvAko4t8D7spYfnKcOZm6OnyWNo9LB/KthlC3duJ"
    b"P5BjQ0/q/9MY83fQ/OuSu1vodck68zp0zQKw/HStZw2BhNmBBPccxic7hCMYUShKd1X59CzIjElR7DTgv1LKaQqLL4F8ZzPGUHzX"
    b"hvmPGzSg2BDy49THBtHFQ4MbLxTef9nSFOF5TUIJvN11sgk6DF7ssA4JsqJNUmF9NLoTl800fi73Xy/cut4JnKFbjrql9kR7w02b"
    b"0KnY6LsQ65Z2gqpDY8y9IQtSOupWV4J+nfWUYJ359wOWFfpU2L1jE/XEy3PXM6SYe0zwz5AjJeFEOFNeoyDnwMc6/vRwByMG9Pn2"
    b"KbRywM2RU4eQXRFvpffgxXfZnXejAoV7N9Sr84y93Ti26CfZLconX3g/byoYbo53J4iIDQTCiM4kXM3iQ+VipRTFDW1c0pz3VgXv"
    b"ROQvgftg6dYm5ndr1lHF3I71lFogxmTzgf3xNoIJF9AhgOQPgF9/dqF1LB5DyEpjxiA+5svlyDhPOCFhzpUklKTBymxPF17p1inx"
    b"f/hS/DSn5gSfj7ANRV7Puq2o+i0nx3WcM7v+iN4DHOY4bXoAv6MRSq7TQIODwLj124V0FLCyQyI1GVmvE6D5Wv0lUM1h5H8FGxwT"
    b"MtvRZZGF9tXjtQfH5MnI/wDF/vlC"
)

_SRC_LOCK = threading.Lock()
_SRC_NS = {}


def _load_src(key):
    """按需解压内嵌源，返回模块命名空间（每个源一份全局变量）。"""
    with _SRC_LOCK:
        if key in _SRC_NS:
            return _SRC_NS[key]
        name, blob = _EMBED[key]
        raw = zlib.decompress(base64.b64decode(blob)).decode('utf-8')
        ns = {'__name__': 'agg_src_' + key, '__file__': '<agg:%s>' % key}
        exec(compile(raw, '<agg:%s>' % key, 'exec'), ns)
        _SRC_NS[key] = ns
        if key == 'hg':
            # 红果源自带“官方取季”，默认预算 9s；这里压到 ~3s，先给壳一个能秒开的结果，
            # 源端会把截断结果只缓存 2 分钟，下次打开自动补全。ext 里可调 hg_season_budget。
            try:
                for fn in ('_hg_seasons', '_hg_official_seasons_merged'):
                    f = ns.get(fn)
                    if f is not None and getattr(f, '__defaults__', None):
                        f.__defaults__ = (4.0,)
            except Exception:
                pass
        # 自愈：注入端点覆盖 + 套上重试/换域名请求层（失败不影响源本身）
        try:
            _apply_endpoints(key, ns)
            _install_transport(key, ns)
        except Exception:
            pass
        return ns


def _new_spider(key, extend=''):
    ns = _load_src(key)
    cls = ns.get('Spider')
    inst = cls()
    try:
        inst.init(extend)
    except Exception:
        pass
    return inst


# =============================================================================
# 二·五、自愈层：健康度熔断 / 传输重试 / 域名池 / 播放地址保活
#   - 每个源一个健康度记分板：连败指数退避冷却，成功后自动解封（半开复测）
#   - 给内嵌源套一层 requests 代理：超时/连接错/5xx/429 自动重试，退避递增
#   - 域名池：主域连不上自动换备用域，并记住上次能用的域名（落盘）
#   - 端点覆盖：服务商换域名/接口时，远程 JSON 一改即生效，不用重编内嵌源
#   - 播放地址保活：缓存里的直链先探活再用，失效就作废重解析，避免"解析成功播不了"
# =============================================================================
_HEAL_LOCK = threading.RLock()
_HEAL = {
    'enabled': 1,        # 总开关
    'transport': 1,      # 是否给内嵌源套请求层
    'retry': 1,          # 重试次数（不含首次）
    'base': 0.35,        # 退避基数
    'dead_base': 25.0,   # 首次熔断秒数
    'dead_max': 600.0,   # 熔断上限
    'timeout': 12.0,     # 调用方没给 timeout 时的默认值
    'url_ttl': 4.0,      # 保活结果缓存
    'remote': '',        # 远程配置地址
    'endpoints': {},     # {源key: {常量名: 新值}}
    'host_map': {},      # {主机: [备用主机, ...]}
}
_HEALTH = {}             # key -> {ok,fail,streak,open,last_ok,err,ms}
_HOSTS = {}              # host -> {fail,last_ok,bad}
_HOST_LAST = {}          # host -> 上次可用的备用主机
_URL_ALIVE = {}          # url -> (过期秒, bool)
_HEAL_FILE = os.path.join(tempfile.gettempdir(), 'tvbox_agg_heal.json')
_HEAL_LAST_SAVE = [0.0]
_HEAL_REMOTE_TS = [0.0]
_HAS_TRANSPORT = '_AGG_TRANSPORT'
_HOST_RE = re.compile(r'^(https?://)([^/?#]+)')


def _num(v, d):
    try:
        return float(v)
    except Exception:
        return float(d)


def _heal_bool(v, d='1'):
    return str(v if v is not None else d).strip().lower() not in ('0', 'off', 'no', 'false', '')


def _heal_state(key):
    st = _HEALTH.get(key)
    if st is None:
        st = {'ok': 0, 'fail': 0, 'streak': 0, 'open': 0.0, 'last_ok': 0.0, 'err': '', 'ms': 0}
        _HEALTH[key] = st
    return st


def _heal_ok(key, ms=0):
    with _HEAL_LOCK:
        st = _heal_state(key)
        st['ok'] += 1
        st['streak'] = 0
        st['open'] = 0.0
        st['last_ok'] = time.time()
        if ms:
            st['ms'] = int(ms)


def _heal_fail(key, err=''):
    if not _HEAL['enabled']:
        return
    with _HEAL_LOCK:
        st = _heal_state(key)
        st['fail'] += 1
        st['streak'] += 1
        st['err'] = str(err)[:200]
        cool = _HEAL['dead_base'] * (2 ** min(5, max(0, st['streak'] - 1)))
        st['open'] = time.time() + min(_HEAL['dead_max'], cool)
    _heal_save()


def _heal_recover(key, ms=0):
    """成功调用只恢复状态，不增加 ok 计数（计数由调用方 ok() 负责）。"""
    with _HEAL_LOCK:
        st = _heal_state(key)
        st['streak'] = 0
        st['open'] = 0.0
        st['last_ok'] = time.time()
        if ms:
            st['ms'] = int(ms)


def _heal_open_for(key):
    if not _HEAL['enabled']:
        return 0.0
    with _HEAL_LOCK:
        st = _heal_state(key)
        return max(0.0, st['open'] - time.time())


def _heal_alive(key):
    return _heal_open_for(key) <= 0.0


def _heal_report():
    """健康度报表：源名、状态、成败次数、最近错误，以及出问题的域名。"""
    out = []
    for key in SRC_ORDER:
        st = _HEALTH.get(key)
        if not st:
            continue
        wait = max(0.0, st['open'] - time.time())
        out.append(u'%s  %s  ok=%d fail=%d  %s' % (
            SRC_NAME.get(key, key),
            (u'熔断中(%ds)' % int(wait)) if wait > 0 else u'可用',
            st['ok'], st['fail'], st['err'][:60]))
    for h, s in sorted(_HOSTS.items()):
        if s.get('fail'):
            out.append(u'host %s  fail=%d  上次可用备用=%s' % (
                h, s['fail'], _HOST_LAST.get(h, '-')))
    return u'\n'.join(out) if out else u'（暂无健康数据）'


def _heal_save(force=False):
    now = time.time()
    if not force and now - _HEAL_LAST_SAVE[0] < 5:
        return
    _HEAL_LAST_SAVE[0] = now
    try:
        data = {'host_last': _HOST_LAST,
                'hosts': {h: s for h, s in _HOSTS.items() if s.get('fail')},
                'url_alive': {u: v for u, v in _URL_ALIVE.items() if v[0] > now}}
        with open(_HEAL_FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False)
    except Exception:
        pass


def _heal_load():
    try:
        if not os.path.exists(_HEAL_FILE):
            return
        with open(_HEAL_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return
        if isinstance(data.get('host_last'), dict):
            _HOST_LAST.update({str(k): str(v) for k, v in data['host_last'].items()})
        if isinstance(data.get('hosts'), dict):
            for h, s in data['hosts'].items():
                if isinstance(s, dict):
                    _HOSTS[str(h)] = {'fail': int(s.get('fail') or 0),
                                      'last_ok': float(s.get('last_ok') or 0),
                                      'bad': float(s.get('bad') or 0)}
    except Exception:
        pass


# ---- 域名池 ----
def _host_of(url):
    m = _HOST_RE.match(str(url or ''))
    if not m:
        return ''
    return m.group(2).split('@')[-1].split(':')[0].lower()


def _host_state(host):
    s = _HOSTS.get(host)
    if s is None:
        s = {'fail': 0, 'last_ok': 0.0, 'bad': 0.0}
        _HOSTS[host] = s
    return s


def _host_ok(host):
    if not host:
        return
    s = _host_state(host)
    s['fail'] = 0
    s['bad'] = 0.0
    s['last_ok'] = time.time()


def _host_fail(host, err='', hard=False):
    if not host or not _HEAL['enabled']:
        return
    s = _host_state(host)
    s['fail'] = int(s.get('fail') or 0) + 1
    alts = _HEAL['host_map'].get(host)
    # 有备用域时才判"这个域名坏了"；连接层错误（hard）一次就切，5xx 需连错两次
    if alts and (hard or s['fail'] >= 2):
        s['bad'] = time.time() + 300
    _heal_save()


def _replace_host(url, new_host):
    m = _HOST_RE.match(str(url or ''))
    if not m:
        return url
    return m.group(1) + new_host + str(url)[m.end():]


def _preferred_host(host):
    """主域被判定坏了且有上次可用的备用域 → 返回备用域。"""
    alts = _HEAL['host_map'].get(host)
    if not alts:
        return ''
    if _host_state(host)['bad'] <= time.time():
        return ''
    last = _HOST_LAST.get(host)
    if last in alts and _host_state(last)['bad'] <= time.time():
        return last
    for alt in alts:
        if _host_state(alt)['bad'] <= time.time():
            _HOST_LAST[host] = alt
            _heal_save()
            return alt
    _HOST_LAST.pop(host, None)
    return ''


def _is_retry_err(e):
    name = type(e).__name__
    if name in ('ConnectionError', 'ConnectTimeout', 'ReadTimeout', 'Timeout',
                'SSLError', 'ChunkedEncodingError', 'ProxyError', 'NewConnectionError'):
        return True
    msg = str(e).lower()
    return ('timed out' in msg or 'connection' in msg or 'reset by peer' in msg
            or 'remote end closed' in msg or 'max retries' in msg)


def _backoff(i):
    base = max(0.05, _num(_HEAL['base'], 0.35))
    return min(3.0, base * (2 ** max(0, i)))


def _retry_http(sender, method, url, **kw):
    """给 requests 模块/Session 用的重试壳：退避 + 域名池 + 默认超时。"""
    method = str(method or 'GET').upper()
    if kw.get('timeout') is None:
        kw['timeout'] = _num(_HEAL['timeout'], 12)
    attempts = 1 + max(0, int(_num(_HEAL['retry'], 1)))
    host = _host_of(url)
    last_err = None
    for i in range(attempts):
        target = url
        pref = _preferred_host(host) if host else ''
        if pref:
            target = _replace_host(url, pref)
        try:
            rsp = sender.request(method, target, **kw)
        except Exception as e:
            last_err = e
            # 连接层失败：有备用域就立刻判坏，让下一次重试直接换域
            _host_fail(_host_of(target) or host, e, hard=bool(_is_retry_err(e)))
            if i + 1 < attempts and _is_retry_err(e):
                time.sleep(_backoff(i))
                continue
            raise
        code = int(getattr(rsp, 'status_code', 200) or 200)
        if code == 429 or code >= 500:
            _host_fail(_host_of(target) or host, 'HTTP %d' % code)
            # POST 等非幂等请求不重放，避免副作用重复
            if i + 1 < attempts and method in ('GET', 'HEAD', 'OPTIONS', 'PUT', 'DELETE'):
                try:
                    rsp.close()
                except Exception:
                    pass
                time.sleep(_backoff(i))
                continue
        else:
            _host_ok(_host_of(target) or host)
        return rsp
    if last_err:
        raise last_err


class _ShimSession(object):
    """包装真实 Session，请求走重试壳；其余属性原样透传。"""

    def __init__(self, real, key=''):
        object.__setattr__(self, '_real', real)
        object.__setattr__(self, '_key', key)

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, '_real'), name)

    def __setattr__(self, name, value):
        if name in ('_real', '_key'):
            object.__setattr__(self, name, value)
        else:
            setattr(object.__getattribute__(self, '_real'), name, value)

    def request(self, method, url, **kw):
        return _retry_http(object.__getattribute__(self, '_real'), method, url, **kw)

    def get(self, url, params=None, **kw):
        if params is not None:
            kw['params'] = params
        return self.request('GET', url, **kw)

    def head(self, url, **kw):
        return self.request('HEAD', url, **kw)

    def options(self, url, **kw):
        return self.request('OPTIONS', url, **kw)

    def post(self, url, data=None, json=None, **kw):
        if data is not None:
            kw['data'] = data
        if json is not None:
            kw['json'] = json
        return self.request('POST', url, **kw)

    def put(self, url, data=None, **kw):
        if data is not None:
            kw['data'] = data
        return self.request('PUT', url, **kw)

    def delete(self, url, **kw):
        return self.request('DELETE', url, **kw)

    def close(self):
        try:
            return object.__getattribute__(self, '_real').close()
        except Exception:
            return None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


class _ShimModule(object):
    """包装 requests 模块：函数级重试 + Session() 产出带重试的会话。"""

    def __init__(self, real, key=''):
        object.__setattr__(self, '_real', real)
        object.__setattr__(self, '_key', key)

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, '_real'), name)

    def __setattr__(self, name, value):
        if name in ('_real', '_key'):
            object.__setattr__(self, name, value)
        else:
            setattr(object.__getattribute__(self, '_real'), name, value)

    def request(self, method, url, **kw):
        return _retry_http(object.__getattribute__(self, '_real'), method, url, **kw)

    def get(self, url, params=None, **kw):
        if params is not None:
            kw['params'] = params
        return self.request('GET', url, **kw)

    def head(self, url, **kw):
        return self.request('HEAD', url, **kw)

    def options(self, url, **kw):
        return self.request('OPTIONS', url, **kw)

    def post(self, url, data=None, json=None, **kw):
        if data is not None:
            kw['data'] = data
        if json is not None:
            kw['json'] = json
        return self.request('POST', url, **kw)

    def put(self, url, data=None, **kw):
        if data is not None:
            kw['data'] = data
        return self.request('PUT', url, **kw)

    def delete(self, url, **kw):
        return self.request('DELETE', url, **kw)

    def Session(self, *a, **kw):
        real = object.__getattribute__(self, '_real')
        return _ShimSession(real.Session(*a, **kw), object.__getattribute__(self, '_key'))

    session = Session


_ENDPOINT_ALLOW = {
    'yt': ('HOST', 'PARSE_API'),
    'sj': ('SITE',),
    'xg': ('BASE', 'IMG_BASE', 'UC_API', 'QK_API'),
    'wp': (),
    'hg': ('SITE', 'V5_PLAYER_URL', 'VIDEO_URL'),
    'xy': ('HOST',),
}


def _apply_endpoints(key, ns):
    """把 ext/远程配置里的端点覆盖注入内嵌源命名空间（只覆盖同名字符串常量）。"""
    cfg = _HEAL['endpoints'].get(key)
    if not isinstance(cfg, dict):
        return
    allow = _ENDPOINT_ALLOW.get(key, ())
    for name, val in cfg.items():
        if allow and name not in allow:
            continue
        if not isinstance(val, str) or not val.strip():
            continue
        old = ns.get(name)
        if isinstance(old, str):
            ns[name] = val.strip()


def _install_transport(key, ns):
    """给内嵌源的 requests 换成带重试/换域的壳（每源只装一次）。"""
    if not _HEAL['enabled'] or not _HEAL['transport']:
        return
    if ns.get(_HAS_TRANSPORT):
        return
    try:
        real = ns.get('requests') or requests
        if isinstance(real, (_ShimModule, _ShimSession)):
            return
        shim = _ShimModule(real, key)
        ns['requests'] = shim
        # 模块级已经建好的 Session 也顺手包一层
        for name, obj in list(ns.items()):
            if name.startswith('__'):
                continue
            if isinstance(obj, requests.Session):
                ns[name] = _ShimSession(obj, key)
        ns[_HAS_TRANSPORT] = True
    except Exception:
        pass


def _heal_configure(opt):
    if not isinstance(opt, dict):
        return
    _HEAL['enabled'] = 1 if _heal_bool(opt.get('heal'), '1') else 0
    _HEAL['transport'] = 1 if _heal_bool(opt.get('heal_transport'), '1') else 0
    _HEAL['retry'] = int(max(0, min(4, _num(opt.get('heal_retry'), 1))))
    _HEAL['base'] = _num(opt.get('heal_backoff'), 0.35)
    _HEAL['dead_base'] = _num(opt.get('heal_dead_base'), 25.0)
    _HEAL['dead_max'] = _num(opt.get('heal_dead_max'), 600.0)
    _HEAL['url_ttl'] = _num(opt.get('url_ttl'), 4.0)
    _HEAL['remote'] = str(opt.get('remote_cfg') or '').strip()
    raw = opt.get('endpoints') or {}
    if isinstance(raw, str) and raw.strip():
        try:
            raw = json.loads(raw)
        except Exception:
            raw = {}
    if isinstance(raw, dict):
        inner = raw.get('endpoints')
        if isinstance(inner, dict):
            _HEAL['endpoints'] = inner
        elif raw and all(isinstance(v, dict) for v in raw.values()):
            _HEAL['endpoints'] = raw
        hm = raw.get('host_map')
        if isinstance(hm, dict):
            _HEAL['host_map'] = _map_hosts(hm)
    hm = opt.get('host_map')
    if isinstance(hm, dict):
        _HEAL['host_map'] = _map_hosts(hm)
    _heal_load()
    if _HEAL['remote']:
        threading.Thread(target=_heal_remote, daemon=True).start()


def _map_hosts(hm):
    out = {}
    for k, v in (hm or {}).items():
        out[str(k)] = [str(x) for x in v] if isinstance(v, (list, tuple)) else [str(v)]
    return out


def _heal_remote():
    url = _HEAL['remote']
    if not url:
        return False
    if time.time() - _HEAL_REMOTE_TS[0] < 600:
        return False
    _HEAL_REMOTE_TS[0] = time.time()
    try:
        data = requests.get(url, timeout=8).json()
    except Exception:
        return False
    if not isinstance(data, dict):
        return False
    for k, caster in (('retry', int), ('enabled', int), ('transport', int),
                      ('base', float), ('dead_base', float), ('dead_max', float)):
        if k in data:
            try:
                _HEAL[k] = caster(data[k])
            except Exception:
                pass
    if isinstance(data.get('endpoints'), dict):
        _HEAL['endpoints'] = data['endpoints']
    if isinstance(data.get('host_map'), dict):
        _HEAL['host_map'] = _map_hosts(data['host_map'])
    print(u'自愈：远程配置已刷新（%s）' % url)
    return True


# ---- 播放地址保活 ----
def _url_alive(url, header=None, ttl=None):
    """轻量探活：只判"明确死亡"，无法判断时一律放行。

    死链特征：404/410/451；或 200 但返回 HTML（云盘/解析商常见的"地址已失效"页）。
    其余情况（401/403/405/429/5xx/超时/DNS 错误/CDN 禁 Range）都视为"未知=可用"，
    因为 TVBox 播放器可能用不同 UA/Referer 就能正常播，误杀会直接表现为"全线路不可用"。
    """
    url = str(url or '')
    if not url.startswith(('http://', 'https://')):
        return True
    now = time.time()
    hit = _URL_ALIVE.get(url)
    if hit and now < hit[0]:
        return hit[1]
    ok = True
    try:
        hdr = dict(header or {})
        hdr['Range'] = 'bytes=0-1'
        rsp = requests.get(url, headers=hdr, timeout=_num(_HEAL.get('probe_timeout'), 1.5),
                           allow_redirects=True, stream=True)
        code = int(getattr(rsp, 'status_code', 200) or 200)
        ctype = str(rsp.headers.get('Content-Type') or '').lower()
        if code in (404, 410, 451):
            ok = False
        elif code < 400 and 'html' in ctype:
            # 很多站点连 JSON/m3u8 都标成 text/html，只有"失效/错误页"才判死
            try:
                body = rsp.raw.read(2048).decode('utf-8', errors='ignore').lower()
            except Exception:
                body = ''
            hints = ('已失效', '失效', '404', 'not found', '页面不存在', '播放失败', '地址错误')
            ok = not body or not any(h in body for h in hints)
        try:
            rsp.close()
        except Exception:
            pass
    except Exception:
        ok = True
    if len(_URL_ALIVE) > 800:
        _URL_ALIVE.clear()
    _URL_ALIVE[url] = (now + _num(ttl or _HEAL['url_ttl'], 4.0), ok)
    return ok


def _fresh_enough(ts, sec=15.0):
    """刚拿到的地址不用立刻探活（省掉一次 RTT）。"""
    try:
        return (time.time() - float(ts or 0)) < sec
    except Exception:
        return False



# =============================================================================
# 二、通用文本 / 季号 / 线路名处理
# =============================================================================
_CN_NUM = {'一': 1, '二': 2, '两': 2, '三': 3, '四': 4, '五': 5, '六': 6,
           '七': 7, '八': 8, '九': 9, '十': 10}


def _year_int(v):
    """片名/年份字段 → 4 位年份整数；2026、2026年、2026-01-01 都能取到。"""
    try:
        m = re.search(r'(19|20)\d{2}', str(v or ''))
        return int(m.group(0)) if m else 0
    except Exception:
        return 0


def _score_val(v):
    try:
        return float(str(v or '').strip() or 0)
    except Exception:
        return 0.0


def _cn_int(s):
    s = str(s or '').strip()
    if s.isdigit():
        return int(s)
    if len(s) == 1:
        return _CN_NUM.get(s, 0)
    if len(s) == 2 and s[0] == '十':
        return 10 + _CN_NUM.get(s[1], 0)
    if len(s) == 2 and s[1] == '十':
        return _CN_NUM.get(s[0], 0) * 10
    if len(s) == 3 and s[1] == '十':
        return _CN_NUM.get(s[0], 0) * 10 + _CN_NUM.get(s[2], 0)
    return 0


def cn_season(n):
    n = int(n or 0)
    if n <= 0:
        return ''
    digits = '零一二三四五六七八九'
    if n <= 10:
        return '第' + ('十' if n == 10 else digits[n]) + '季'
    if n < 20:
        return '第十' + digits[n - 10] + '季'
    if n < 100:
        a, b = divmod(n, 10)
        return '第' + digits[a] + '十' + (digits[b] if b else '') + '季'
    return '第%d季' % n


_SEASON_RES = [
    re.compile(r'第\s*([0-9]{1,3}|[一二三四五六七八九十]{1,3})\s*季'),
    re.compile(r'第\s*([0-9]{1,3}|[一二三四五六七八九十]{1,3})\s*部'),
    re.compile(r'(?i)\bseason\s*([0-9]{1,2})\b'),
    re.compile(r'(?i)\bS([0-9]{1,2})\s*E[0-9]{1,3}\b'),
    re.compile(r'([0-9]{1,2})\s*季'),
]
_TAIL_SEASON = re.compile(r'(?<![0-9])([0-9]{1,2})\s*$')
_NOISE = [
    re.compile(r'[（(\[【]\s*(4K|8K|HDR10?|HDR10\+|杜比视界|DV|蓝光|原盘|国粤双语|双字|中字|内嵌|无删减)[^)）】\]]*[)）】\]》]?', re.I),
    re.compile(r'\b4K\b|\b8K\b|\bHDR10?\+?\b|\bUHD\b|\bREMUX\b', re.I),
    re.compile(r'全\s*[0-9]{1,3}\s*集|更新\s*[0-9]{1,3}\s*集|连载中|全剧集|已完结'),
    re.compile(r'豆瓣\s*[0-9.]+\s*分?'),
    re.compile(u'完结季|最新季'),
    re.compile(r'[（(]\s*[0-9]{4}\s*[)）]'),
]


def base_title(name):
    """去掉季号、画质、集数等尾巴，得到用于跨源匹配的基础片名。"""
    s = re.sub(r'<[^>]*>', ' ', str(name or '')).strip()
    s = s.replace('$', ' ').replace('#', ' ')
    for rx in _NOISE:
        s = rx.sub(' ', s)
    s = s.strip(' -_·:：|')
    for rx in _SEASON_RES:
        m = rx.search(s)
        if m:
            s = (s[:m.start()] + ' ' + s[m.end():]).strip()
    s = re.sub(r'^[《【]|[》】]$', '', s.strip())
    s = re.sub(r'\s+', ' ', s).strip(' -_·:：|')
    s = re.sub(u'(?<=[\u4e00-\u9fa5])(?:[2-9]|[12][0-9]|30)$', '', s).strip()
    return s or str(name or '').strip()


def split_season(name):
    """返回 (基础片名, 季号, 是否识别到季号)。"""
    raw = str(name or '').strip()
    for rx in _SEASON_RES:
        m = rx.search(raw)
        if m:
            no = _cn_int(m.group(1))
            if 1 <= no <= 300:
                cleaned = (raw[:m.start()] + ' ' + raw[m.end():]).strip()
                cleaned = re.sub(u'^[《【]|[》】]$', '', cleaned).strip(' -_·:：|')
                base = base_title(raw)
                return (base or cleaned or raw, no, True)
    m = _TAIL_SEASON.search(raw)
    if m:
        no = int(m.group(1))
        # 只把 2~30 的尾巴当季号，避免 1980/2024 这类年份误判
        if 2 <= no <= 30 and len(raw) >= 3:
            return (base_title(raw), no, True)
    return (base_title(raw), 1, False)



# ---------------------------------------------------------------------------
# 系列篇顺序表：长篇动漫常按“篇名”分季（风起天南 / 魔道争锋 …），没有“第N季”字样。
# 内置表 + ext 的 series_order（JSON）可扩充，例：
#   "series_order": {"斗破苍穹": ["三年之约","决战云岚","迦南学院"]}
# ---------------------------------------------------------------------------
SERIES_PARTS = {
    # ---- 动漫：按篇名分季 ----
    u'凡人修仙传': {'type': 'anime', 'parts': [u'风起天南', u'燕家堡之战', u'魔道争锋', u'再别天南',
                                            u'初入星海', u'星海飞驰序章', u'星海飞驰', u'外海风云',
                                            u'重返天南', u'慕兰之战'],
                   'bounds': [17, 4, 25, 18, 20, 3, 27, 30, 32, 25]},
    # ---- 电视剧：同一 IP 按篇名/单元拍 ----
    u'鬼吹灯': {'type': 'tv', 'parts': [u'精绝古城', u'黄皮子坟', u'怒晴湘西', u'龙岭迷窟',
                                       u'云南虫谷', u'昆仑神宫', u'南海归墟', u'巫峡棺山']},
    # ---- 电影：系列片按副标题 ----
    u'哈利波特': {'type': 'movie', 'parts': [u'魔法石', u'密室', u'阿兹卡班的囚徒', u'火焰杯',
                                           u'凤凰社', u'混血王子', u'死亡圣器上', u'死亡圣器下']},
}


def _series_order_table(opt=None):
    """返回 {基础名: {'type': 类型, 'parts': [篇名…]}}；ext series_order 可覆盖/扩充。"""
    t = {}
    for k, v in SERIES_PARTS.items():
        if isinstance(v, dict):
            try:
                bd = [int(x) for x in (v.get('bounds') or [])]
            except Exception:
                bd = []
            t[k] = {'type': str(v.get('type') or 'any'),
                    'parts': [str(x) for x in (v.get('parts') or [])],
                    'bounds': bd}
        else:
            t[k] = {'type': 'anime', 'parts': [str(x) for x in v]}
    raw = (opt or {}).get('series_order') or ''
    if raw:
        try:
            d = json.loads(raw) if isinstance(raw, str) else dict(raw)
            for k, v in (d or {}).items():
                if isinstance(v, dict):
                    parts = [str(x) for x in (v.get('parts') or v.get('list') or [])]
                    ty = str(v.get('type') or 'any')
                    bd = v.get('bounds') or []
                elif isinstance(v, (list, tuple)):
                    parts, ty, bd = [str(x) for x in v], 'any', []
                else:
                    continue
                if parts:
                    try:
                        bd = [int(x) for x in bd]
                    except Exception:
                        bd = []
                    t[str(k)] = {'type': ty, 'parts': parts, 'bounds': bd}
        except Exception:
            pass
    return t


def _series_parts_bounds(table, name):
    """返回 (篇名列表, 每篇集数列表)。集数可写在表项 bounds 或 ext series_bounds 里。"""
    info = series_part(name, table)
    if not info:
        return [], []
    base = info[0]
    meta = table.get(base) or {}
    parts = list(meta.get('parts') or []) if isinstance(meta, dict) else list(meta or [])
    bounds = []
    if isinstance(meta, dict):
        raw = meta.get('bounds') or []
        try:
            bounds = [int(x) for x in raw]
        except Exception:
            bounds = []
    return parts, bounds


_BOUNDS_CACHE = {}
_BOUNDS_FILE = os.path.join(tempfile.gettempdir(), 'tvbox_agg_series_bounds.json')


_SCACHE = {}
_SCACHE_FILE = os.path.join(tempfile.gettempdir(), 'tvbox_agg_series_cache.json')


def _scache_load():
    if _SCACHE:
        return _SCACHE
    try:
        if os.path.exists(_SCACHE_FILE):
            with open(_SCACHE_FILE, 'r', encoding='utf-8') as f:
                for k, v in (json.load(f) or {}).items():
                    if isinstance(v, list):
                        _SCACHE[k] = v
    except Exception:
        pass
    return _SCACHE


def _scache_save():
    try:
        if len(_SCACHE) > 200:
            for k in list(_SCACHE.keys())[:len(_SCACHE) - 200]:
                _SCACHE.pop(k, None)
        with open(_SCACHE_FILE, 'w', encoding='utf-8') as f:
            json.dump(_SCACHE, f, ensure_ascii=False)
    except Exception:
        pass


def _bounds_load():
    if _BOUNDS_CACHE:
        return _BOUNDS_CACHE
    try:
        if os.path.exists(_BOUNDS_FILE):
            with open(_BOUNDS_FILE, 'r', encoding='utf-8') as f:
                for k, v in (json.load(f) or {}).items():
                    if isinstance(v, list) and v:
                        _BOUNDS_CACHE[k] = [int(x) for x in v]
    except Exception:
        pass
    return _BOUNDS_CACHE


def _bounds_save():
    try:
        if len(_BOUNDS_CACHE) > 200:
            for k in list(_BOUNDS_CACHE.keys())[:len(_BOUNDS_CACHE) - 200]:
                _BOUNDS_CACHE.pop(k, None)
        with open(_BOUNDS_FILE, 'w', encoding='utf-8') as f:
            json.dump(_BOUNDS_CACHE, f, ensure_ascii=False)
    except Exception:
        pass


def _series_kind(det):
    """按片子的类型名归一：anime / movie / tv / short。"""
    t = str((det or {}).get('type_name') or '')
    if any(k in t for k in (u'动漫', u'动画', u'国漫', u'日漫')):
        return 'anime'
    if u'短剧' in t:
        return 'short'
    if u'电影' in t or u'影片' in t:
        return 'movie'
    return 'tv'


def series_part(name, table=None, kind=None):
    """“鬼吹灯之龙岭迷窟” -> (基础名, 篇名, 顺序号)；不在表内返回 None。
    kind 给了就只匹配同类型的系列，避免动漫表和真人剧/电影串片。
    """
    table = table or _series_order_table()
    raw = re.sub(r'[《》【】]', ' ', str(name or '')).strip()
    flat = _norm_title(raw)
    best = None
    for base, meta in table.items():
        parts = meta.get('parts') if isinstance(meta, dict) else meta
        if not parts:
            continue
        ty = meta.get('type') if isinstance(meta, dict) else 'any'
        if kind and ty not in ('any', kind):
            continue
        nb = _norm_title(base)
        if not nb or nb not in flat:
            continue
        if best is None or len(nb) > len(best[0]):
            best = (nb, base, parts, ty)
    if not best:
        return None
    nb, base, parts, ty = best
    pos = flat.find(nb)
    tail = flat[pos + len(nb):]
    part, idx = u'', 0
    for i, pn in enumerate(parts):
        npn = _norm_title(pn)
        if npn and npn in tail and len(npn) > len(_norm_title(part)):
            part, idx = pn, i + 1
    if part:
        return (base, part, idx)
    if not tail or flat.endswith(nb):
        return (base, u'正传', 0)
    return (base, tail, len(parts) + 1)


def _norm_title(s):
    s = str(s or '').lower()
    s = re.sub(r'[\s《》【】\[\]()（）·,，.。:：!！?？\-_/\\|"\']', '', s)
    s = re.sub(u'第[0-9一二三四五六七八九十]{1,3}[季部]', '', s)
    s = re.sub(r'\b(4k|8k|hdr|uhd)\b', '', s)
    return s


def _raw_norm(s):
    """只归一空格/标点，不动“第N季”，用来区分同片不同季的搜索结果。"""
    s = str(s or '').lower()
    return re.sub(r'[\s《》【】\[\]()（）·,，.。:：!！?？\-_/\\|"\']', '', s)


def title_match(a, b):
    na, nb = _norm_title(a), _norm_title(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    if len(na) >= 5 and len(nb) >= 5 and (na.startswith(nb) or nb.startswith(na) or na in nb or nb in na):
        return True
    return False


_PROVIDER_LEAD = re.compile(r'^\s*(?:AI\s*)?(?:4K|8K|2160P?|1080P?|720P?|蓝光|超清|高清|原画|HDR|杜比视界)\s*[-_·| ]+', re.I)
_PROVIDER_TAIL = re.compile(r'\s*[-_·| ]*(?:资源|线路|影视|专线|云播|网|专享\s*[A-Za-z]?)$', re.I)
_EP_CLEAN = re.compile(r'[$#]')


_EP_SNUM = re.compile(r'(?i)S(\d{1,2})\s*[-_]?\s*E?\d{1,4}')
_EP_CNUM = re.compile(r'第\s*([0-9]{1,3}|[一二三四五六七八九十]{1,3})\s*季')


def ep_season(title):
    s = str(title or '')
    m = _EP_SNUM.search(s)
    if m:
        n = int(m.group(1))
        if 1 <= n <= 300:
            return n
    m = _EP_CNUM.search(s)
    if m:
        n = _cn_int(m.group(1))
        if 1 <= n <= 300:
            return n
    return 0


def slim_provider(flag):
    s = _EP_CLEAN.sub(' ', str(flag or '')).strip()
    s = re.sub(u'酒亓[·•]?', '', s)
    s = re.sub(r'^第[0-9一二三四五六七八九十]{1,3}[季部]\s*', '', s)
    s = re.sub(r'·\s*(普通话|國語|国语|粤语|粵語|英语|原声|中字)\s*', '', s)
    s = re.sub(r'^\s*(\d{1,3})\s*[-_]\s*', '', s)
    for _ in range(2):
        s = _PROVIDER_LEAD.sub('', s)
        s = _PROVIDER_TAIL.sub('', s)
    s = re.sub(r'专享\s*[A-Za-z]?$', '', s).strip()
    s = re.sub(r'\s+', ' ', s).strip(' -_·|')
    if re.search(u'UC', s, re.I):
        return 'UC免登'
    if u'夸克' in s:
        return '夸克免登'
    if '123' in s:
        return '123云盘'
    if u'全季连播' in s:
        return u'全季连播'
    s = re.sub(r'^\s*(?:1080|2160|720|480)\s*', '', s, flags=re.I)
    s = re.sub(r'\s*#?\s*\d+\s*$', '', s).strip()
    s = re.sub(r'\s*资源$', '', s).strip()
    return s or '默认'


def _fmt_remark(s):
    return re.sub(r'\s+', ' ', str(s or '')).strip(' ·|')


# =============================================================================
# 三、播放地址画质探测（真实取样：HLS 清单 / TS 首段 / MP4 moov / MKV Tracks）
# =============================================================================
PROBE_UA = 'okhttp/4.12.0'
PROBE_TIMEOUT = (6, 15)


def _pget(url, headers=None, rng=None):
    h = {'User-Agent': PROBE_UA}
    if headers:
        try:
            h.update({k: v for k, v in headers.items() if v})
        except Exception:
            pass
    if rng:
        h['Range'] = 'bytes=%d-%d' % rng
    return requests.get(url, headers=h, timeout=PROBE_TIMEOUT, stream=True)


def _pread(r, limit):
    buf = bytearray()
    try:
        for c in r.iter_content(65536):
            buf.extend(c)
            if len(buf) >= limit:
                break
    except Exception:
        pass
    try:
        r.close()
    except Exception:
        pass
    return bytes(buf)


def _plen(url, headers=None):
    try:
        r = _pget(url, headers, (0, 1))
        total = 0
        m = re.search(r'/(\d+)', r.headers.get('content-range') or '')
        if m:
            total = int(m.group(1))
        elif r.status_code == 200:
            total = int(r.headers.get('content-length') or 0)
        ctype = (r.headers.get('content-type') or '').split(';')[0].strip().lower()
        try:
            r.close()
        except Exception:
            pass
        return total, ctype
    except Exception:
        return 0, ''


_STREAM_INF = re.compile(r'#EXT-X-STREAM-INF:([^\n\r]+)')
_HLS_MEDIA = re.compile(r'#EXT-X-MEDIA:([^\n\r]+)')


def _hls_attrs(s):
    out = {}
    for k, v in re.findall(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)', s):
        out[k] = v.strip('"')
    return out


def _probe_hls(url, headers=None):
    try:
        body = _pread(_pget(url, headers), 200000).decode('utf-8', 'replace')
    except Exception:
        return None
    if '#EXTM3U' not in body:
        return None
    info = {'source': 'hls', 'url': url}
    if '#EXT-X-STREAM-INF' in body:
        lines = [x.strip() for x in body.splitlines()]
        best = None
        for i, line in enumerate(lines):
            m = _STREAM_INF.match(line)
            if not m:
                continue
            a = _hls_attrs(m.group(1))
            nxt = ''
            for j in range(i + 1, min(i + 4, len(lines))):
                if lines[j] and not lines[j].startswith('#'):
                    nxt = lines[j]
                    break
            try:
                w, h = [int(x) for x in (a.get('RESOLUTION', '0x0').lower().split('x'))[:2]]
            except Exception:
                w = h = 0
            score = (h, int(a.get('BANDWIDTH') or 0))
            if best is None or score > best[0]:
                best = (score, w, h, nxt, a)
        if best:
            _, w, h, nxt, a = best
            info['width'], info['height'] = w, h
            info['bandwidth'] = int(a.get('BANDWIDTH') or 0)
            info['video_range'] = a.get('VIDEO-RANGE', '')
            codecs = (a.get('CODECS') or '').lower()
            if 'ec-3' in codecs:
                info['acodec'] = 'eac3'
            elif 'ac-3' in codecs:
                info['acodec'] = 'ac3'
            for mm in _HLS_MEDIA.finditer(body):
                am = _hls_attrs(mm.group(1))
                if am.get('TYPE', '').upper() == 'AUDIO':
                    try:
                        ch = int(am.get('CHANNELS') or 0)
                        if 0 < ch <= 8:
                            info['channels'] = max(info.get('channels') or 0, ch)
                    except Exception:
                        pass
                    c2 = (am.get('CODECS') or '').lower()
                    if 'ec-3' in c2:
                        info['acodec'] = 'eac3'
                    elif 'ac-3' in c2:
                        info['acodec'] = 'ac3'
            if nxt:
                seg = _probe_hls_media(urllib_join(url, nxt), headers)
                if seg:
                    for k in ('vcodec', 'acodec', 'channels', 'transfer', 'primaries', 'hdr'):
                        if seg.get(k) and not info.get(k):
                            info[k] = seg[k]
                    if (seg.get('height') or 0) > (info.get('height') or 0):
                        info['height'] = seg['height']
                        info['width'] = seg.get('width') or info.get('width')
            return _grade(info)
    seg = _probe_hls_media(url, headers, body)
    if seg:
        seg['source'] = 'hls'
        return _grade(seg)
    return None


def urllib_join(base, path):
    try:
        from urllib.parse import urljoin
        return urljoin(base, path)
    except Exception:
        return path


def _probe_hls_media(url, headers=None, body=None):
    if body is None:
        try:
            body = _pread(_pget(url, headers), 200000).decode('utf-8', 'replace')
        except Exception:
            return None
    if '#EXT-X-STREAM-INF' in body:
        return None
    segs = [x.strip() for x in body.splitlines() if x.strip() and not x.startswith('#')]
    if not segs:
        return None
    for i in range(min(2, len(segs))):
        try:
            data = _pread(_pget(urllib_join(url, segs[i]), headers, (0, 2 * 1024 * 1024 - 1)),
                          2 * 1024 * 1024)
        except Exception:
            continue
        if not data:
            continue
        if data[:1] == b'\x47' or b'\x47' in data[:376]:
            info = _parse_ts(data)
            if info:
                return info
        if data[:4] == b'\x1aE\xdf\xa3':
            info = _parse_mkv(data)
            if info:
                return info
        if b'ftyp' in data[:32]:
            info = _parse_mp4(data)
            if info:
                return info
    return None


def _ts_packets(data):
    start = data.find(b'\x47')
    if start < 0:
        return []
    return [data[i:i + 188] for i in range(start, len(data) - 187, 188)]


def _ts_section(pkts, pid, table_id):
    sec = b''
    for p in pkts:
        if not p or len(p) != 188:
            continue
        if ((p[1] & 0x1F) << 8 | p[2]) != pid:
            continue
        pusi = bool(p[1] & 0x40)
        afc = (p[3] >> 4) & 0x3
        off = 4
        if afc in (2, 3):
            off += 1 + p[4]
        if off >= 188:
            continue
        if pusi:
            off += 1 + p[off]
            sec = b''
        sec += p[off:]
        if len(sec) >= 3:
            if sec[0] != table_id:
                sec = b''
                continue
            length = ((sec[1] & 0x0F) << 8 | sec[2]) + 3
            if len(sec) >= length:
                return sec[:length]
    return b''


def _parse_pat(pkts):
    sec = _ts_section(pkts, 0, 0x00)
    if sec and len(sec) >= 12:
        return ((sec[10] & 0x1F) << 8) | sec[11]
    return 0


def _parse_pmt(pkts, pid):
    sec = _ts_section(pkts, pid, 0x02)
    if not sec or len(sec) < 16:
        return []
    info_len = ((sec[10] & 0x0F) << 8) | sec[11]
    pos = 12 + info_len
    end = len(sec) - 4
    streams = []
    while pos + 5 <= end:
        st = sec[pos]
        epid = ((sec[pos + 1] & 0x1F) << 8) | sec[pos + 2]
        es_len = ((sec[pos + 3] & 0x0F) << 8) | sec[pos + 4]
        streams.append((epid, st))
        pos += 5 + es_len
    return streams


def _es_from_pes(pkts, pid, limit=400000):
    out = bytearray()
    started = False
    for p in pkts:
        if len(p) != 188:
            continue
        if ((p[1] & 0x1F) << 8 | p[2]) != pid:
            continue
        afc = (p[3] >> 4) & 0x3
        off = 4
        if afc in (2, 3):
            off += 1 + p[4]
        if off >= 188:
            continue
        if p[1] & 0x40:
            if off + 9 > 188:
                continue
            off += 9 + p[off + 8]
            started = True
        if started and off < 188:
            out.extend(p[off:])
            if len(out) > limit:
                break
    return bytes(out)


class _BR(object):
    __slots__ = ('d', 'i', 'n')

    def __init__(self, data):
        self.d = data
        self.i = 0
        self.n = len(data) * 8

    def u(self, n):
        v = 0
        if n <= 0:
            return 0
        if self.i + n > self.n:
            self.i = self.n
            return 0
        for _ in range(n):
            byte = self.d[self.i >> 3]
            v = (v << 1) | ((byte >> (7 - (self.i & 7))) & 1)
            self.i += 1
        return v

    def ue(self):
        zeros = 0
        while self.i < self.n and self.u(1) == 0:
            zeros += 1
            if zeros > 31:
                return 0
        if zeros == 0:
            return 0
        return (1 << zeros) - 1 + self.u(zeros)

    def se(self):
        v = self.ue()
        return (v + 1) // 2 if v & 1 else -(v // 2)


def _h264_sps(es):
    for marker in (b'\x00\x00\x00\x01', b'\x00\x00\x01'):
        pos = es.find(marker)
        while pos >= 0:
            st = pos + len(marker)
            if st + 3 < len(es) and (es[st] & 0x1F) == 7:
                raw = es[st:].replace(b'\x00\x00\x03', b'\x00\x00')
                try:
                    out = _h264_sps_parse(raw[1:])
                    if out.get('width'):
                        return out
                except Exception:
                    pass
            pos = es.find(marker, pos + 1)
    return {}


def _h264_sps_parse(b):
    br = _BR(b)
    profile = br.u(8)
    br.u(8)
    br.u(8)
    br.ue()
    chroma = 1
    if profile in (100, 110, 122, 244, 44, 83, 86, 118, 128, 138, 139, 134, 135):
        chroma = br.ue() or 1
        if chroma == 3:
            br.u(1)
        br.ue()
        br.ue()
        br.u(1)
        if br.u(1):
            for i in range(8 if chroma != 3 else 12):
                if br.u(1):
                    _skip_scaling(br, 16 if i < 6 else 64)
    br.ue()
    poc = br.ue()
    if poc == 0:
        br.ue()
    elif poc == 1:
        br.u(1)
        br.se()
        br.se()
        for _ in range(min(br.ue(), 256)):
            br.se()
    br.ue()
    br.u(1)
    w_mbs = br.ue() + 1
    h_map = br.ue() + 1
    frame_only = br.u(1)
    if not frame_only:
        br.u(1)
    br.u(1)
    crop = [0, 0, 0, 0]
    if br.u(1):
        crop = [br.ue(), br.ue(), br.ue(), br.ue()]
    sub_w = 2 if chroma in (1, 2) else 1
    sub_h = 2 if chroma == 1 else 1
    out = {'vcodec': 'h264', 'width': w_mbs * 16 - (crop[0] + crop[1]) * sub_w,
           'height': h_map * 16 * (2 - frame_only) - (crop[2] + crop[3]) * sub_h * (2 - frame_only)}
    if br.u(1):
        out.update(_vui(br))
    return out


def _skip_scaling(br, size):
    last = 8
    nxt = 8
    for _ in range(size):
        if nxt != 0:
            nxt = (last + br.se() + 256) % 256
        last = nxt if nxt != 0 else last


def _vui(br):
    out = {}
    if br.u(1):
        ar = br.u(8)
        if ar == 255:
            br.u(16)
            br.u(16)
    if br.u(1):
        br.u(1)
    if br.u(1):
        br.u(3)
        br.u(1)
        if br.u(1):
            out['primaries'] = br.u(8)
            out['transfer'] = br.u(8)
            out['matrix'] = br.u(8)
    return out


def _hevc_sps(es):
    for marker in (b'\x00\x00\x00\x01', b'\x00\x00\x01'):
        pos = es.find(marker)
        while pos >= 0:
            st = pos + len(marker)
            if st + 2 < len(es) and ((es[st] >> 1) & 0x3F) == 33:
                raw = es[st:].replace(b'\x00\x00\x03', b'\x00\x00')
                try:
                    out = _hevc_sps_parse(raw[2:])
                    if out.get('width'):
                        return out
                except Exception:
                    pass
            pos = es.find(marker, pos + 1)
    return {}


def _hevc_sps_parse(b):
    br = _BR(b)
    br.u(4)
    max_sub = br.u(3)
    br.u(1)
    br.u(2)
    br.u(1)
    br.u(5)
    br.u(32)
    br.u(48)
    br.u(8)
    pflags, lflags = [], []
    for _ in range(max_sub):
        pflags.append(br.u(1))
        lflags.append(br.u(1))
    if max_sub > 0:
        for _ in range(max_sub, 8):
            br.u(2)
    for i in range(max_sub):
        if pflags[i]:
            br.u(88)
        if lflags[i]:
            br.u(8)
    br.ue()
    chroma = br.ue() or 1
    if chroma == 3:
        br.u(1)
    w = br.ue()
    h = br.ue()
    crop = [0, 0, 0, 0]
    if br.u(1):
        crop = [br.ue(), br.ue(), br.ue(), br.ue()]
    sub_w, sub_h = ((2, 2) if chroma == 1 else (2, 1) if chroma == 2 else (1, 1))
    w -= (crop[0] + crop[1]) * sub_w
    h -= (crop[2] + crop[3]) * sub_h
    for _ in range(3):
        br.ue()
    br.u(1)
    sub_flag = br.u(1)
    for _ in range(max_sub if sub_flag else 1):
        br.ue()
        br.ue()
        br.ue()
    for _ in range(6):
        br.ue()
    if br.u(1):
        if br.u(1):
            _skip_scaling_list_data(br)
    br.u(1)
    br.u(1)
    if br.u(1):
        br.u(4)
        br.u(4)
        br.ue()
        br.ue()
        br.u(1)
    num_delta = []
    for i in range(min(br.ue(), 64)):
        num_delta.append(_skip_st_ref_pic_set(br, i, num_delta))
    if br.u(1):
        for _ in range(min(br.ue(), 64)):
            br.u(8)
            br.u(1)
    br.u(1)
    br.u(1)
    out = {'vcodec': 'hevc', 'width': w, 'height': h}
    if br.u(1):
        out.update(_vui(br))
    return out


def _skip_st_ref_pic_set(br, idx, num_delta):
    if idx != 0 and br.u(1):
        if idx == 0:
            br.ue()
        else:
            br.u(1)
            br.ue()
        n = num_delta[-1] if num_delta else 0
        for _ in range(n + 1):
            if not br.u(1):
                br.u(1)
        return n + 1
    neg = min(br.ue(), 64)
    pos = min(br.ue(), 64)
    for _ in range(neg):
        br.ue()
        br.u(1)
    for _ in range(pos):
        br.ue()
        br.u(1)
    return neg + pos


def _skip_scaling_list_data(br):
    for size_id in range(4):
        for _ in range(6 if size_id != 3 else 2):
            if br.u(1):
                coef = min(64, 1 << (4 + (size_id << 1)))
                if size_id > 1:
                    br.se()
                for _ in range(coef):
                    br.se()
            else:
                br.ue()


def _aac_channels(es):
    for i in range(0, min(len(es) - 7, 600)):
        if es[i] == 0xFF and (es[i + 1] & 0xF0) == 0xF0:
            cfg = (es[i + 2] >> 2) & 0x0F
            return {0: 0, 1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 6, 7: 8}.get(cfg, 0)
    return 0


def _ac3_channels(es, eac3=False):
    for i in range(0, min(len(es) - 8, 600)):
        if es[i] == 0x0B and es[i + 1] == 0x77:
            if eac3:
                acmod = (es[i + 4] >> 5) & 0x7
                lfe = (es[i + 5] >> 7) & 0x1
            else:
                acmod = (es[i + 4] >> 3) & 0x7
                pos_bit = (i + 4) * 8 + 6
                lfe = (es[pos_bit >> 3] >> (7 - (pos_bit & 7))) & 1
            return {0: 2, 1: 2, 2: 3, 3: 3, 4: 3, 5: 4, 6: 4, 7: 5}.get(acmod, 2) + (1 if lfe else 0)
    return 0


def _parse_ts(data):
    pkts = _ts_packets(data)
    if not pkts:
        return None
    pmt_pid = _parse_pat(pkts)
    if not pmt_pid:
        return None
    streams = _parse_pmt(pkts, pmt_pid)
    if not streams:
        return None
    info = {'source': 'ts'}
    vid_pids = [pid for pid, st in streams if st in (0x02, 0x1B, 0x24, 0x42)]
    for pid in vid_pids[:2]:
        es = _es_from_pes(pkts, pid)
        sp = _h264_sps(es) or _hevc_sps(es)
        if sp.get('width'):
            info.update(sp)
            break
    for pid, st in streams:
        if st not in (0x0F, 0x11, 0x81, 0x87, 0x06, 0x24):
            continue
        es = _es_from_pes(pkts, pid)
        if st == 0x81:
            ch = _ac3_channels(es, False)
            info.setdefault('acodec', 'ac3')
        elif st == 0x87:
            ch = _ac3_channels(es, True)
            info.setdefault('acodec', 'eac3')
        elif st == 0x06:
            ch = _ac3_channels(es, False)
            if ch:
                info.setdefault('acodec', 'ac3')
            else:
                ch = _aac_channels(es)
                if ch:
                    info.setdefault('acodec', 'aac')
        else:
            ch = _aac_channels(es)
            if ch:
                info.setdefault('acodec', 'aac')
        if ch and 0 < ch <= 8:
            info['channels'] = max(info.get('channels') or 0, ch)
    if not info.get('width') and not info.get('channels'):
        return None
    return info


def _walk_boxes(data, start=0, end=None):
    if end is None:
        end = len(data)
    pos = start
    out = []
    while pos + 8 <= end:
        size = int.from_bytes(data[pos:pos + 4], 'big')
        typ = data[pos + 4:pos + 8]
        hdr = 8
        if size == 1:
            if pos + 16 > end:
                break
            size = int.from_bytes(data[pos + 8:pos + 16], 'big')
            hdr = 16
        elif size == 0:
            size = end - pos
        if size < hdr or pos + size > end:
            break
        out.append((typ, pos + hdr, pos + size))
        pos += size
    return out


def _find_box(data, typ, start=0, end=None):
    for t, s, e in _walk_boxes(data, start, end):
        if t == typ:
            return s, e
    return None


_MP4_BOXES = set([b'moov', b'trak', b'mdia', b'minf', b'stbl', b'edts', b'udta', b'dinf'])


def _find_deep(data, typ, start, end, depth=5):
    for t, s, e in _walk_boxes(data, start, end):
        if t == typ:
            return s, e
        if t in _MP4_BOXES and depth > 0:
            r = _find_deep(data, typ, s, e, depth - 1)
            if r:
                return r
    return None


def _parse_mp4(data):
    info = {'source': 'mp4'}
    moov = _find_box(data, b'moov')
    if not moov:
        return None
    for trak in _walk_boxes(data, moov[0], moov[1]):
        if trak[0] != b'trak':
            continue
        hdlr = _find_deep(data, b'hdlr', trak[1], trak[2])
        kind = data[hdlr[0] + 8:hdlr[0] + 12] if hdlr and hdlr[1] - hdlr[0] >= 12 else b''
        stsd = _find_deep(data, b'stsd', trak[1], trak[2])
        if not stsd:
            continue
        for et, es, ee in _walk_boxes(data, stsd[0] + 8, stsd[1]):
            if kind == b'vide':
                info.setdefault('vcodec', {b'avc1': 'h264', b'avc3': 'h264', b'hvc1': 'hevc',
                                           b'hev1': 'hevc', b'dvh1': 'hevc', b'dvhe': 'hevc',
                                           b'av01': 'av1', b'vp09': 'vp9'}.get(et, et.decode('latin-1')))
                raw = data[es:ee]
                if len(raw) >= 28:
                    w = int.from_bytes(raw[24:26], 'big')
                    h = int.from_bytes(raw[26:28], 'big')
                    if w and h:
                        info['width'], info['height'] = w, h
                if et in (b'dvh1', b'dvhe'):
                    info['hdr'] = 'DV'
                for bt, bs, be in _walk_boxes(data, es + 78, ee):
                    if bt == b'colr' and be - bs >= 10:
                        info['primaries'] = int.from_bytes(data[bs + 4:bs + 6], 'big')
                        info['transfer'] = int.from_bytes(data[bs + 6:bs + 8], 'big')
                    elif bt in (b'mdcv', b'clli'):
                        info['hdr'] = info.get('hdr') or 'HDR10'
                    elif bt in (b'dvcC', b'dvvC'):
                        info['hdr'] = 'DV'
            elif kind == b'soun':
                codec = {b'mp4a': 'aac', b'ac-3': 'ac3', b'ec-3': 'eac3', b'dac3': 'eac3',
                         b'dec3': 'eac3', b'mlpa': 'truehd', b'dtsc': 'dts'}.get(et, '')
                if codec:
                    info.setdefault('acodec', codec)
                raw = data[es:ee]
                if len(raw) >= 18:
                    ch = int.from_bytes(raw[16:18], 'big')
                    if 0 < ch <= 8:
                        info['channels'] = max(info.get('channels') or 0, ch)
    if not info.get('width') and not info.get('channels'):
        return None
    return info


def _eid(data, pos):
    b = data[pos]
    for n in range(1, 5):
        if b & (0x80 >> (n - 1)):
            return int.from_bytes(data[pos:pos + n], 'big'), n
    return 0, 1


def _esize(data, pos):
    b = data[pos]
    n = 1
    mask = 0x80
    while n <= 8:
        if b & mask:
            break
        mask >>= 1
        n += 1
    if n > 8 or pos + n > len(data):
        return 0, 1, True
    raw = data[pos:pos + n]
    val = raw[0] & (0xFF >> n)
    unknown = val == (0xFF >> n)
    for i in range(1, n):
        val = (val << 8) | raw[i]
    return val, n, unknown


def _ebml_iter(data, start, end):
    pos = start
    while pos + 2 < end:
        eid, n1 = _eid(data, pos)
        if eid == 0:
            break
        size, n2, unknown = _esize(data, pos + n1)
        body = pos + n1 + n2
        if body >= end:
            break
        if unknown:
            yield eid, body, end, True
            pos = body
            continue
        if size <= 0 or body + size > end:
            pos = body
            continue
        yield eid, body, body + size, False
        pos = body + size


def _parse_mkv(data):
    if data[:4] != b'\x1aE\xdf\xa3':
        return None
    info = {'source': 'mkv'}
    tracks = None
    for eid, s, e, unk in _ebml_iter(data, 0, len(data)):
        if eid == 0x18538067:
            for eid2, s2, e2, unk2 in _ebml_iter(data, s, e):
                if eid2 == 0x1654AE6B:
                    tracks = (s2, e2)
                    break
                if eid2 == 0x1F43B675:
                    break
            break
    if not tracks:
        return None
    for eid, s, e, unk in _ebml_iter(data, tracks[0], tracks[1]):
        if eid != 0xAE:
            continue
        ttype, codec, ch = 0, '', 0
        vinfo = {}
        for eid2, s2, e2, unk2 in _ebml_iter(data, s, e):
            if eid2 == 0x83 and e2 > s2:
                ttype = int.from_bytes(data[s2:e2], 'big')
            elif eid2 == 0x86:
                codec = data[s2:e2].decode('utf-8', 'replace')
            elif eid2 == 0xE0:
                for eid3, s3, e3, unk3 in _ebml_iter(data, s2, e2):
                    if eid3 == 0xB0:
                        vinfo['width'] = int.from_bytes(data[s3:e3], 'big')
                    elif eid3 == 0xBA:
                        vinfo['height'] = int.from_bytes(data[s3:e3], 'big')
                    elif eid3 == 0x55B0:
                        for eid4, s4, e4, unk4 in _ebml_iter(data, s3, e3):
                            if eid4 == 0x55BA:
                                vinfo['transfer'] = int.from_bytes(data[s4:e4], 'big')
                            elif eid4 == 0x55BB:
                                vinfo['primaries'] = int.from_bytes(data[s4:e4], 'big')
                            elif eid4 == 0x55BC:
                                vinfo['matrix'] = int.from_bytes(data[s4:e4], 'big')
                            elif eid4 == 0x55D0:
                                vinfo['hdr'] = 'HDR10'
            elif eid2 == 0xE1:
                for eid3, s3, e3, unk3 in _ebml_iter(data, s2, e2):
                    if eid3 == 0x9F:
                        ch = int.from_bytes(data[s3:e3], 'big')
        if ttype == 1:
            info.update(vinfo)
            info['vcodec'] = {'V_MPEGH/ISO/HEVC': 'hevc', 'V_MPEG4/ISO/AVC': 'h264',
                              'V_AV1': 'av1'}.get(codec, codec)
            if 'dv' in codec.lower():
                info['hdr'] = 'DV'
        elif ttype == 2:
            info.setdefault('acodec', {'A_EAC3': 'eac3', 'A_AC3': 'ac3', 'A_AAC': 'aac',
                                       'A_DTS': 'dts', 'A_TRUEHD': 'truehd',
                                       'A_FLAC': 'flac'}.get(codec, codec.lower().replace('a_', '')))
            if ch:
                info['channels'] = max(info.get('channels') or 0, ch)
    if not info.get('width') and not info.get('channels'):
        return None
    return info


_TAG_RE = re.compile(r'(4k|2160p|1080p|720p|hdr10|hdr|dolby|dts|remux|蓝光|原盘|bluray|uhd)', re.I)


def _grade(info):
    if not info:
        return info
    w = int(info.get('width') or 0)
    h = int(info.get('height') or 0)
    if not h and w:
        h = int(w * 9 / 16.0)
    if w >= 3000 or h >= 1800:
        res = '4K'
    elif w >= 1800 or h >= 1000:
        res = '1080P'
    elif w >= 1200 or h >= 700:
        res = '720P'
    elif w or h:
        res = '%dP' % (h or int(w * 9 / 16.0))
    else:
        res = ''
    info['res'] = res
    tr = int(info.get('transfer') or 0)
    pr = int(info.get('primaries') or 0)
    hdr = info.get('hdr') or ''
    if not hdr:
        if tr == 16:
            hdr = 'HDR10'
        elif tr == 18:
            hdr = 'HLG'
        elif pr == 9 and tr in (16, 18):
            hdr = 'HDR10'
    info['hdr'] = hdr
    ch = int(info.get('channels') or 0)
    ac = (info.get('acodec') or '').lower()
    if ch >= 6 and ac == 'eac3':
        audio = 'DD+%d.1' % (8 if ch >= 8 else 6) if ch >= 8 else 'DD+5.1'
    elif ch >= 6 and ac == 'ac3':
        audio = '杜比5.1'
    elif ch >= 6 and ac == 'truehd':
        audio = 'TrueHD%d.1' % (8 if ch >= 8 else 6)
    elif ch >= 6 and ac == 'dts':
        audio = 'DTS%d.1' % (8 if ch >= 8 else 6)
    elif ch >= 6:
        audio = '%d声道' % ch
    else:
        audio = ''
    info['audio_label'] = audio
    tags = []
    if res:
        tags.append(res)
    if hdr:
        tags.append(hdr)
    if audio:
        tags.append(audio)
    info['tags'] = tags
    info['label'] = '·'.join(tags)
    info['score'] = (3000 if res == '4K' else 1000 if res == '1080P' else 600 if res == '720P' else 0) \
        + (200 if hdr else 0) + (60 if ch >= 6 else 0)
    return info


def probe_url(url, headers=None):
    if not url:
        return None
    low = url.split('?')[0].lower()
    info = None
    if low.endswith('.m3u8') or low.endswith('.m3u'):
        info = _probe_hls(url, headers)
    elif re.search(r'\.(mp4|mkv|ts|mov|m4v|flv|avi|wmv|webm|rmvb)$', low):
        total, ctype = _plen(url, headers)
        info = _probe_binary(url, headers, total, ctype)
    else:
        total, ctype = _plen(url, headers)
        if 'mpegurl' in (ctype or ''):
            info = _probe_hls(url, headers)
        else:
            info = _probe_binary(url, headers, total, ctype)
    return _grade(info) if info else None


def _probe_binary(url, headers, total, ctype):
    try:
        head = _pread(_pget(url, headers, (0, 4 * 1024 * 1024 - 1)), 4 * 1024 * 1024)
    except Exception:
        return None
    if not head:
        return None
    if head[:4] == b'\x1aE\xdf\xa3':
        info = _parse_mkv(head)
        if info is None:
            try:
                info = _parse_mkv(_pread(_pget(url, headers, (0, 8 * 1024 * 1024 - 1)),
                                         8 * 1024 * 1024))
            except Exception:
                info = None
        return info
    if b'ftyp' in head[:64]:
        info = _parse_mp4(head)
        if info is None:
            info = _mp4_from_tail(url, headers, total, head)
        return info
    if head[:1] == b'\x47' or b'\x47' in head[:376]:
        return _parse_ts(head)
    return None


def _mp4_from_tail(url, headers, total, head):
    """moov 在文件尾的大 MP4（常见 2GB 以上、未 faststart）也能读到轨道信息。"""
    if total and total > len(head):
        for mb in (8, 24):
            try:
                start = max(len(head), total - mb * 1024 * 1024)
                tail = _pread(_pget(url, headers, (start, total - 1)), mb * 1024 * 1024)
            except Exception:
                continue
            if not tail:
                continue
            info = _parse_mp4(tail)
            if info:
                return info
            idx = tail.find(b'moov')
            if idx >= 4:
                mstart = start + idx - 4
                msize = int.from_bytes(tail[idx - 4:idx], 'big')
                if msize == 1 and idx + 8 <= len(tail):
                    msize = int.from_bytes(tail[idx + 4:idx + 12], 'big') + 16
                if 0 < msize <= 96 * 1024 * 1024:
                    try:
                        box = _pread(_pget(url, headers, (mstart, mstart + msize - 1)), msize)
                        info = _parse_mp4(box)
                        if info:
                            return info
                    except Exception:
                        pass
    return None

def speed_mbps(url, headers=None):
    """拉 1MB 取样算下载速度（MB/s），用于判断 4K 码率吃不吃得下。"""
    if not url:
        return 0
    try:
        t0 = time.time()
        r = _pget(url, headers, (0, 256 * 1024 - 1))
        data = _pread(r, 256 * 1024)
        dt = max(0.01, time.time() - t0)
        return round(len(data) / 1048576.0 / dt, 2)
    except Exception:
        return 0


def probe_quick(url, name='', headers=None):
    """轻量判级：先看地址里的 q=/HDR 标记（红果就是 q=1080），m3u8 再读 master，
    不拉 MP4/MKV 文件头，所以基本 0.2–0.6s。"""
    if not url:
        return None
    tags, h = [], 0
    m = re.search(r'[?&]q=(\d{3,4})', url)
    if m:
        v = int(m.group(1))
        if v >= 2000:
            tags.append('4K')
            h = 2160
        elif v >= 1000:
            tags.append('1080P')
            h = 1080
        elif v >= 700:
            tags.append('720P')
            h = 720
    nm = str(url) + ' ' + str(name or '')
    if re.search(r'hdr10', nm, re.I):
        tags.append('HDR10')
    elif re.search(r'hdr', nm, re.I):
        tags.append('HDR')
    if re.search(r'dolby\s*vision|杜比视界|dovi', nm, re.I):
        tags.append('DV')
    if tags:
        return {'source': 'quick', 'tags': tags, 'label': '·'.join(tags), 'height': h,
                'score': 3000 if h >= 2160 else (1200 if h >= 1080 else 900)}
    low = str(url).split('?')[0].lower()
    if low.endswith('.m3u8') or low.endswith('.m3u'):
        info = _probe_hls(url, headers)
        return _grade(info) if info else None
    return None


def probe_item(url, name='', headers=None):
    info = probe_url(url, headers)
    if info and (info.get('tags') or info.get('width')):
        return info
    if name:
        tags = []
        if re.search(r'4k|2160p|uhd', name, re.I):
            tags.append('4K')
        if re.search(r'hdr10', name, re.I):
            tags.append('HDR10')
        elif re.search(r'hdr', name, re.I):
            tags.append('HDR')
        if re.search(r'dolby\s*vision|杜比视界', name, re.I):
            tags.append('DV')
        if tags:
            return {'source': 'name', 'tags': tags, 'label': '·'.join(tags),
                    'height': 2160 if '4K' in tags else 0,
                    'score': 3000 if '4K' in tags else 1200}
    return None


# =============================================================================
# 四、五个源的适配器
# =============================================================================
SRC_NAME = {'yt': '影探', 'sj': '搜剧', 'xg': '星光', 'wp': '网盘', 'hg': '红果', 'xy': '新云'}
SRC_ORDER = ['yt', 'sj', 'xy', 'wp', 'xg', 'hg']


class Adapter(object):
    key = ''
    supports = ()
    filters = ()        # 该源支持的二级筛选：cls/area/year/ch

    def __init__(self, agg):
        self.agg = agg
        self.s = None
        self.lock = threading.Lock()
        self.dead_until = 0
        self.dead_hits = 0
        self.last_err = ''
        self.play_fail = 0      # 连续取播放地址失败次数（单集失效不立刻熔断整站）

    # ---- 健康度：全局记分板，多次重载脚本也累计 ----
    def alive(self):
        return _heal_alive(self.key) and time.time() >= self.dead_until

    def cooldown(self):
        return max(_heal_open_for(self.key), self.dead_until - time.time(), 0.0)

    def mark_dead(self, secs=None):
        self.dead_hits += 1
        if secs:
            self.dead_until = time.time() + secs
        _heal_fail(self.key, self.last_err or 'dead')

    def ok(self, latency=0):
        self.dead_hits = 0
        self.play_fail = 0
        _heal_ok(self.key, latency)

    def call(self, fn, *a, **kw):
        """读操作：网关/限流类错误按 heal_retry 退避重试，连败才熔断。"""
        if not self.alive():
            raise RuntimeError('circuit-open')
        attempts = 1 + max(0, int(_num(_HEAL['retry'], 1)))
        for attempt in range(attempts):
            t0 = time.time()
            try:
                res = fn(*a, **kw)
                _heal_recover(self.key, int((time.time() - t0) * 1000))
                return res
            except Exception as e:
                self.last_err = '%s: %s' % (type(e).__name__, e)
                if attempt + 1 < attempts and _is_retry_err(e):
                    time.sleep(_backoff(attempt))
                    continue
                self.mark_dead()
                raise

    def try_call(self, fn, *a, **kw):
        """取播放地址用：单集失效很常见，连续 3 次才判定源故障，避免误熔断。"""
        if not self.alive():
            raise RuntimeError('circuit-open')
        try:
            res = fn(*a, **kw)
            self.ok()
            return res
        except Exception as e:
            self.last_err = '%s: %s' % (type(e).__name__, e)
            self.play_fail += 1
            if self.play_fail >= 3:
                self.mark_dead()
            raise

    def get(self):
        with self.lock:
            if self.s is None:
                self.s = self._spawn()
            return self.s

    def _spawn(self):
        return _new_spider(self.key, self.agg.opt.get(self.key + '_ext', ''))

    def catalog(self, cls, page, ext):
        return []

    def hot(self, page):
        return []

    def search(self, key, page):
        return []

    def detail(self, raw):
        return None

    def play(self, flag, pid):
        return {}


class YingTan(Adapter):
    key = 'yt'
    supports = ('movie', 'tv', 'anime', 'variety', 'short', 'doc', 'kids')
    filters = ('cls', 'area', 'year')
    TID = {'movie': '1', 'tv': '21', 'anime': '23', 'variety': '24', 'short': '22', 'doc': '', 'kids': '29'}

    def _spawn(self):
        return _new_spider('yt', '')

    def ext_in(self, ext):
        out = {}
        m = {'cls': 'class', 'area': 'area', 'year': 'year'}
        for k, v in (ext or {}).items():
            if v and k in m:
                out[m[k]] = AREA_ALIAS.get(v, v) if k == 'area' else v
        return out

    def catalog(self, cls, page, ext):
        tid = self.TID.get(cls)
        if not tid:
            return []
        d = self.call(self.get().categoryContent, tid, str(page), None, ext or {})
        self.ok()
        out = []
        for v in (d.get('list') or []):
            out.append(self._norm(v))
        return out

    @staticmethod
    def _norm(v):
        return {'vod_id': str(v.get('vod_id') or ''),
                'vod_name': _fmt_remark(v.get('vod_name')),
                'vod_pic': v.get('vod_pic') or '',
                'vod_remarks': _fmt_remark(v.get('vod_remarks')),
                'vod_year': str(v.get('vod_year') or ''),
                'type_name': v.get('vod_class') or v.get('type_name') or ''}

    def catalog_by_tid(self, tid, page, ext=None):
        d = self.call(self.get().categoryContent, str(tid), str(page), None, ext or {})
        self.ok()
        return [self._norm(v) for v in (d.get('list') or [])]

    def hot(self, page):
        if page > 1:
            return self.catalog('movie', page, {})
        d = self.call(self.get().homeVideoContent)
        self.ok()
        return [self._norm(v) for v in (d.get('list') or [])]

    def search(self, key, page):
        d = self.call(self.get().searchContent, key, False, str(page))
        self.ok()
        return [self._norm(v) for v in (d.get('list') or [])]

    def detail(self, raw):
        d = self.call(self.get().detailContent, [raw])
        self.ok()
        lst = d.get('list') or []
        return lst[0] if lst else None

    def play(self, flag, pid):
        return self.try_call(self.get().playerContent, flag, pid, {}) or {}


class Souju(Adapter):
    key = 'sj'
    supports = ('movie', 'tv', 'anime', 'variety', 'doc', 'short')
    KIND = {'movie': 'movie', 'tv': 'series', 'anime': 'anime', 'variety': 'variety',
            'doc': 'documentary', 'short': 'short_drama'}

    def _spawn(self):
        return _new_spider('sj', json.dumps({'direct_m3u8': True}))

    def _norm(self, v):
        return {'vod_id': str(v.get('vod_id') or ''),
                'vod_name': _fmt_remark(v.get('vod_name')),
                'vod_pic': v.get('vod_pic') or '',
                'vod_remarks': _fmt_remark(v.get('vod_remarks')),
                'vod_year': str(v.get('vod_year') or ''),
                'type_name': v.get('type_name') or ''}

    def catalog(self, cls, page, ext):
        kind = self.KIND.get(cls)
        if not kind:
            return []
        d = self.call(self.get().categoryContent, 'kind:' + kind, page, None, ext or {})
        self.ok()
        return [self._norm(v) for v in (d.get('list') or [])]

    def hot(self, page):
        if page > 1:
            return self.catalog('movie', page, {})
        d = self.call(self.get().homeContent, None)
        self.ok()
        return [self._norm(v) for v in (d.get('list') or [])]

    def search(self, key, page):
        d = self.call(self.get().searchContent, key, False, str(page))
        self.ok()
        return [self._norm(v) for v in (d.get('list') or [])]

    def seasons(self, vid):
        s = self.get()
        data = self.call(s._get_json, '/v1/catalog/' + _quote(vid))
        self.ok()
        out = []
        for it in (data.get('seasons') or []):
            if not isinstance(it, dict):
                continue
            no = int(it.get('season_number') or 0)
            sid = it.get('variant_id') or it.get('id') or ''
            if sid:
                out.append((no or 1, str(sid), it.get('title') or ''))
        return out

    def detail(self, raw):
        s = self.get()
        data = self.call(s._get_json, '/v1/catalog/' + _quote(raw))
        if not data or not data.get('title'):
            self.ok()
            return None
        eps = s._episodes(raw, data)
        labels = s._line_labels(eps[0]['token']) if eps else ['默认线路']
        bodies = []
        for _ in labels:
            cells = []
            for i, e in enumerate(eps):
                title = s._clean(e.get('title')) or ('第%d集' % (i + 1))
                cells.append('%s$%s' % (re.sub(r'[$#]', ' ', title), e['token']))
            bodies.append('#'.join(cells))
        self.ok()
        return {'vod_id': raw, 'vod_name': s._clean(data.get('title')),
                'vod_pic': data.get('poster_url') or '',
                'vod_year': str(data.get('year') or ''),
                'vod_area': s._clean(data.get('area') or ''),
                'vod_content': s._clean(data.get('description') or ''),
                'vod_remarks': s._clean(data.get('remarks') or ''),
                'vod_actor': ','.join((data.get('actors') or [])[:12]),
                'vod_director': ','.join((data.get('directors') or [])[:6]),
                'type_name': ','.join((data.get('genres') or [])[:4]),
                'vod_play_from': '$$$'.join(labels),
                'vod_play_url': '$$$'.join(bodies)}

    def play(self, flag, pid):
        return self.try_call(self.get().playerContent, flag, pid, {}) or {}


def _quote(s):
    try:
        from urllib.parse import quote
        return quote(str(s), safe='')
    except Exception:
        return str(s)


class XingGuang(Adapter):
    key = 'xg'
    supports = ('movie', 'tv', 'anime', 'variety', 'doc')
    filters = ('cls', 'area', 'year')
    TID = {'movie': 'movie', 'tv': 'tv', 'anime': 'anime', 'variety': 'show', 'doc': 'doc'}

    def _spawn(self):
        return _new_spider('xg', '')

    def _norm(self, v):
        return {'vod_id': str(v.get('vod_id') or ''),
                'vod_name': _fmt_remark(v.get('vod_name')),
                'vod_pic': v.get('vod_pic') or '',
                'vod_remarks': _fmt_remark(v.get('vod_remarks')),
                'vod_year': str(v.get('vod_year') or ''),
                'type_name': ''}

    def catalog(self, cls, page, ext):
        tid = self.TID.get(cls)
        if not tid:
            return []
        d = self.call(self.get().categoryContent, tid, page, None, ext or {})
        self.ok()
        return [self._norm(v) for v in (d.get('list') or [])]

    def catalog_by_tid(self, tid, page, ext=None):
        d = self.call(self.get().categoryContent, str(tid), str(page), None, ext or {})
        self.ok()
        return [self._norm(v) for v in (d.get('list') or [])]

    def hot(self, page):
        if page > 1:
            return self.catalog('movie', page, {})
        d = self.call(self.get().homeVideoContent)
        self.ok()
        return [self._norm(v) for v in (d.get('list') or [])]

    def search(self, key, page):
        d = self.call(self.get().searchContent, key, False, str(page))
        self.ok()
        return [self._norm(v) for v in (d.get('list') or [])]

    def detail(self, raw):
        d = self.call(self.get().detailContent, [raw])
        self.ok()
        lst = d.get('list') or []
        return lst[0] if lst else None

    def play(self, flag, pid):
        return self.try_call(self.get().playerContent, flag, pid, {}) or {}


class Pan(Adapter):
    key = 'wp'
    supports = ('movie', 'tv', 'variety', 'anime', 'doc', 'short')
    CATE = {'movie': '1', 'tv': '2', 'variety': '3', 'anime': '4', 'doc': '5', 'short': '26'}

    def _spawn(self):
        return _new_spider('wp', json.dumps({}))

    def _norm(self, v):
        return {'vod_id': str(v.get('vod_id') or ''),
                'vod_name': _fmt_remark(v.get('vod_name')),
                'vod_pic': v.get('vod_pic') or '',
                'vod_remarks': _fmt_remark(v.get('vod_remarks')),
                'vod_year': str(v.get('vod_year') or ''),
                'type_name': ''}

    def catalog(self, cls, page, ext):
        cate = self.CATE.get(cls)
        if not cate:
            return []
        ck = (cls, int(page or 1))
        cache = self.__dict__.setdefault('_cat_cache', {})
        hit = cache.get(ck)
        if hit and time.time() < hit[0]:
            return hit[1]
        t0 = time.time()
        sites = list(self.agg.opt['pan_sites'])
        tasks = []
        for sid in sites:
            tasks.append(((lambda s: lambda: self.call(self.get().categoryContent, s, page, None, {'cateId': cate}))(sid), (), sid))
        done = self.agg._parallel(tasks, float(self.agg.opt['wp_timeout']))
        got = dict(done)
        out = []
        for sid in sites:
            res = got.get(sid)
            if res:
                self.ok()
                out.extend([self._norm(v) for v in (res.get('list') or [])])
        if out:
            if len(cache) > 40:
                now2 = time.time()
                for k2 in [k2 for k2, v2 in cache.items() if v2[0] < now2]:
                    cache.pop(k2, None)
                if len(cache) > 40:
                    cache.clear()
            # 顶到 wp_timeout 拿到的是残缺结果，只垫 30 秒，别把半页数据锁 3 分钟
            ttl = 180 if time.time() - t0 < float(self.agg.opt['wp_timeout']) * 0.85 else 30
            cache[ck] = (time.time() + ttl, out)
        return out

    def hot(self, page):
        if page > 1:
            return []
        return self.catalog('movie', 1, {})

    def search(self, key, page):
        ns = _load_src('wp')
        fn = ns.get('_site_search')
        out = []
        for sid in self.agg.opt['pan_sites']:
            site = self.get().sites.get(sid)
            if not site or not fn:
                continue
            try:
                vods = fn(site, key, str(page)) or []
            except Exception:
                vods = []
            for v in vods[:12]:
                v = dict(v)
                v['vod_id'] = '%s@%s' % (sid, v.get('vod_id'))
                out.append(self._norm(v))
            self.ok()
        return out

    def detail(self, raw):
        d = self.call(self.get().detailContent, [raw])
        self.ok()
        lst = d.get('list') or []
        return lst[0] if lst else None

    def play(self, flag, pid):
        return self.try_call(self.get().playerContent, flag, pid, None) or {}


class HongGuo(Adapter):
    key = 'hg'
    supports = ('short',)
    filters = ('cls', 'ch')

    def _spawn(self):
        return _new_spider('hg', '')

    def _norm(self, v):
        return {'vod_id': str(v.get('vod_id') or ''),
                'vod_name': _fmt_remark(v.get('vod_name')),
                'vod_pic': v.get('vod_pic') or '',
                'vod_remarks': _fmt_remark(v.get('vod_remarks')),
                'vod_year': str(v.get('vod_year') or ''),
                'type_name': '短剧'}

    TID = {'real-drama': 'all', 'comic-drama': 'comic', 'ai-drama': 'ai_comic',
           'rank': 'rank', 'season': 'season', 'all': 'all', 'comic': 'comic', 'ai_comic': 'ai_comic'}

    @classmethod
    def routes(cls, ext):
        ch = str((ext or {}).get('ch') or '').strip()
        if ch in cls.TID:
            return [cls.TID[ch]]
        return ['all', 'comic', 'ai_comic']

    def ext_in(self, ext):
        cat = HG_CAT.get(str((ext or {}).get('cls') or '').strip())
        return {'cat': cat} if cat else {}

    def catalog_route(self, route, page, ext):
        route = self.TID.get(str(route or '').strip(), route)
        d = self.call(self.get().categoryContent, route, page, None, self.ext_in(ext))
        self.ok()
        return [self._norm(v) for v in (d.get('list') or [])]

    def catalog(self, cls, page, ext):
        return self.catalog_route(self.routes(ext)[0], page, ext)

    def catalog(self, cls, page, ext):
        d = self.call(self.get().categoryContent, 'real-drama', page, None, ext or {})
        self.ok()
        return [self._norm(v) for v in (d.get('list') or [])]

    def hot(self, page):
        # 新版红果源没有 rank 频道，用真人剧频道当热榜
        for tid, ext in (('rank', {}), ('all', {}), ('season', {})):
            try:
                d = self.call(self.get().categoryContent, tid, page, None, ext)
                lst = d.get('list') or []
                if lst:
                    self.ok()
                    return [self._norm(v) for v in lst]
            except Exception:
                continue
        return []

    def search(self, key, page):
        d = self.call(self.get().searchContent, key, False, str(page))
        self.ok()
        return [self._norm(v) for v in (d.get('list') or [])]

    def detail(self, raw):
        d = self.call(self.get().detailContent, [raw])
        self.ok()
        lst = d.get('list') or []
        return lst[0] if lst else None

    def play(self, flag, pid):
        return self.try_call(self.get().playerContent, flag, pid, None) or {}


class XinYun(Adapter):
    key = 'xy'
    supports = ('movie', 'tv', 'variety', 'anime', 'kids', 'doc')
    filters = ('cls', 'area', 'year')
    CN = {'movie': u'电影', 'tv': u'剧集', 'variety': u'综艺',
          'anime': u'动漫', 'kids': u'少儿', 'doc': u'纪录片'}

    def _norm(self, v):
        return {'vod_id': str(v.get('vod_id') or ''),
                'vod_name': _fmt_remark(v.get('vod_name')),
                'vod_pic': v.get('vod_pic') or '',
                'vod_remarks': _fmt_remark(v.get('vod_remarks')),
                'vod_year': str(v.get('vod_year') or ''),
                'type_name': v.get('type_name') or ''}

    def catalog(self, cls, page, ext):
        cn = self.CN.get(cls) or cls
        e = dict((k, v) for k, v in (ext or {}).items() if k in ('cls', 'region', 'year', 'sort'))
        d = self.call(self.get().categoryContent, cn, str(page), None, e)
        self.ok()
        return [self._norm(v) for v in (d.get('list') or [])]

    def catalog_by_tid(self, tid, page, ext=None):
        e = dict((k, v) for k, v in (ext or {}).items() if k in ('cls', 'region', 'year', 'sort'))
        d = self.call(self.get().categoryContent, tid, str(page), None, e)
        self.ok()
        return [self._norm(v) for v in (d.get('list') or [])]

    def hot(self, page):
        if page > 1:
            return self.catalog('movie', page, {})
        d = self.call(self.get().homeVideoContent)
        self.ok()
        return [self._norm(v) for v in (d.get('list') or [])]

    def search(self, key, page):
        d = self.call(self.get().searchContent, key, False, str(page))
        self.ok()
        return [self._norm(v) for v in (d.get('list') or [])]

    def detail(self, raw):
        d = self.call(self.get().detailContent, [raw])
        self.ok()
        lst = d.get('list') or []
        return lst[0] if lst else None

    def play(self, flag, pid):
        return self.try_call(self.get().playerContent, flag, pid, None) or {}


# =============================================================================
# 五、聚合 Spider
# =============================================================================
CLASSES = [
    ('hot', u'🔥 今日热榜'),
    ('movie', u'🎬 电影'),
    ('tv', u'📺 剧集'),
    ('anime', u'🌸 动漫'),
    ('variety', u'🎤 综艺'),
    ('doc', u'🌍 纪录片'),
    ('short', u'⚡ 短剧'),
]

DEFAULTS = {
    'hide_sd': '1',
    'prewarm': '1',
    'fast_detail': '1',
    'probe': '2',
    'probe_max': '9',
    'probe_budget': '6',
    'season_merge': '1',
    'sources': 'yt,sj,xg,wp,hg,xy',
    'pan_sites': '多多,木偶',
    'max_groups': '18',
    'hidden_groups': '8',
    'native_cats': '1',
    'unified_exclude': '',
    'list_timeout': '6',
    'wp_timeout': '8',
    'light_budget': '1.5',
    'solo_check_max': '3',
    'auto_quality': '1',
    'min_4k_mbps': '2.2',
    'detail_timeout': '18',
    # ---- 自愈（见文件头说明；全部可关）----
    'heal': '1',
    'heal_transport': '1',
    'heal_retry': '1',
    'heal_backoff': '0.35',
    'heal_dead_base': '25',
    'heal_dead_max': '600',
    'url_ttl': '4',
    'play_check': '1',
    'play_warm': '1',          # 播放后后台预取下一集（1 开 / 0 关）
    'warm_eps': '3',           # 详情返回后预热首条线路的前几集
    'probe_timeout': '1.5',    # 播放前探活超时，越小首屏越快
    'auto_1080': '1',          # 4K 带宽不足自动降 1080P（1 开 / 0 关）
    'auto_1080_mbps': '2.5',   # 带宽判定阈值（MB/s）
    'remote_cfg': '',
    'endpoints': '',
    'host_map': '',
}


def _yt_cls_of(name):
    """影探导航里各种别名（国漫 / 欧美剧 / 恐怖片 / 记录片…）归到统一大类。"""
    n = str(name or '')
    if u'少儿' in n:
        return 'kids'
    if u'综艺' in n or u'国综' in n:
        return 'variety'
    if u'短剧' in n:
        return 'short'
    if u'记录' in n or u'纪录' in n:
        return 'doc'
    if u'漫' in n or u'动画' in n:
        return 'anime'
    if u'剧' in n:
        return 'tv'
    if u'电影' in n or u'片' in n or u'好莱坞' in n or u'武侠' in n:
        return 'movie'
    return None


LEVEL1 = [
    ('hot',     u'🔥 今日热榜'),
    ('movie',   u'🎬 电影'),
    ('tv',      u'📺 剧集'),
    ('anime',   u'🌸 动漫'),
    ('variety', u'🎤 综艺'),
    ('doc',     u'🌍 纪录片'),
    ('short',   u'⚡ 短剧'),
    ('kids',    u'🧸 少儿'),
]

# 一旦选了具体题材，只向这几家要数据，其余源不掺进来凑数。
GENRES = {
    'movie': [u'剧情', u'喜剧', u'爱情', u'动作', u'科幻', u'动画', u'悬疑', u'犯罪',
              u'惊悚', u'恐怖', u'冒险', u'奇幻', u'战争', u'武侠', u'古装', u'历史', u'家庭', u'灾难'],
    'tv': [u'剧情', u'爱情', u'古装', u'悬疑', u'犯罪', u'家庭', u'喜剧', u'战争', u'动作',
           u'奇幻', u'科幻', u'武侠', u'冒险', u'恐怖', u'历史', u'短片'],
    'anime': [u'热血', u'冒险', u'奇幻', u'科幻', u'爱情', u'喜剧', u'武侠', u'悬疑',
              u'惊悚', u'运动', u'历史', u'战争', u'动画', u'家庭', u'剧情'],
    'variety': [u'真人秀', u'音乐', u'脱口秀', u'综艺', u'美食', u'旅行'],
    'doc': [u'自然', u'美食', u'社会', u'人文', u'历史', u'军事', u'科技', u'财经',
            u'探险', u'罪案', u'竞技', u'旅游'],
    'kids': [u'看动画', u'玩玩具', u'听儿歌', u'看绘本', u'涨知识', u'学英语',
             u'识字拼音', u'好习惯', u'国学', u'做手工', u'冒险救援', u'生活日常', u'搞笑', u'动物', u'公主'],
}

AREAS = [u'中国大陆', u'中国香港', u'中国台湾', u'美国', u'日本', u'韩国',
         u'英国', u'泰国', u'其他']
# 各源认的是“大陆/香港/台湾”，这里统一翻译
AREA_ALIAS = {u'中国大陆': u'大陆', u'中国香港': u'香港', u'中国台湾': u'台湾'}
YEARS = [str(y) for y in range(2026, 2015, -1)]
# 排序：综合 / 热度 / 首映 / 高分（首映按年份倒序，高分按评分倒序，热度走各源原生热榜序）
SORTS = [('', u'综合'), ('hot', u'热度'), ('new', u'首映'), ('score', u'高分')]

# 短剧二级：红果官方四套频道 + 官方题材（题材值会翻成官方枚举）
HG_CHANNELS = [('real-drama', u'真人剧'), ('comic-drama', u'漫剧'), ('ai-drama', u'AI剧')]
HG_CAT = {
    u'爱情': 'romance', u'年代': 'period', u'逆袭': 'comeback', u'传奇': 'legend',
    u'成长': 'growth', u'家庭': 'family', u'家族': 'clan', u'萌宝': 'cute-kids',
    u'悬疑': 'suspense', u'惊悚': 'thriller', u'恐怖': 'horror', u'志怪': 'supernatural',
    u'古装': 'costume', u'玄幻': 'fantasy', u'奇幻': 'wonder', u'都市': 'urban',
    u'青春': 'youth', u'喜剧': 'comedy', u'科幻': 'sci-fi', u'灾难': 'disaster',
    u'动作冒险': 'action-adventure', u'战争': 'war', u'综艺': 'variety', u'剧情': 'drama',
    u'脑洞': 'creative', u'末世': 'apocalypse', u'豪门': 'wealthy-family', u'冒险': 'adventure',
}
SHORT_GENRES = [u'爱情', u'逆袭', u'悬疑', u'惊悚', u'恐怖',
                u'古装', u'年代', u'传奇', u'玄幻', u'奇幻', u'都市', u'青春', u'家庭',
                u'家族', u'萌宝', u'成长', u'喜剧', u'科幻', u'脑洞', u'末世', u'豪门',
                u'冒险', u'动作冒险', u'战争', u'剧情']



class Spider(_BaseSpider):
    def __init__(self):
        self.opt = dict(DEFAULTS)
        self.adapters = {}
        self.ready = False
        self._lock = threading.Lock()
        self._groups = {}
        self._group_file = None
        self._yt_map = {}
        self._probe_cache = {}
        self._cat_cache = {}
        self._detail_cache = {}
        self._play_cache = {}
        self._bg_sem = threading.Semaphore(2)
        self._page_seen = {}
        self._nat_cache = None
        # 播放加速：单飞解析锁 / 下一集预取记录 / 最近点播时间
        self._play_lock = threading.Lock()
        self._inflight = {}
        self._prefetch = {}
        self._prefetch_sem = threading.Semaphore(2)
        self._last_play = 0.0

    # ---------------------------------------------------------------- init
    def getName(self):
        return u'全站聚合-全能版'

    def init(self, extend=''):
        ext = {}
        if isinstance(extend, dict):
            ext = dict(extend)
        elif isinstance(extend, str) and extend.strip():
            try:
                ext = json.loads(extend)
            except Exception:
                ext = {}
        merged = dict(DEFAULTS)
        for k, v in (ext or {}).items():
            if v is None:
                continue
            # dict/list 配置（endpoints/host_map）保持原样，别被 str() 拍平
            merged[str(k)] = v if isinstance(v, (dict, list)) else str(v)
        for k, v in ext.items():
            if str(k).endswith('_ext'):
                merged[str(k)] = v
        self.opt = merged
        try:
            _heal_configure(self.opt)
        except Exception:
            pass
        keys = [x.strip() for x in str(self.opt.get('sources') or '').split(',') if x.strip()]
        sites = [x.strip() for x in str(self.opt.get('pan_sites') or '').split(',') if x.strip()]
        self.opt['pan_sites'] = sites or ['多多']
        makers = {'yt': YingTan, 'sj': Souju, 'xg': XingGuang, 'wp': Pan, 'hg': HongGuo, 'xy': XinYun}
        self.adapters = {}
        for k in SRC_ORDER:
            if k in keys and k in makers:
                self.adapters[k] = makers[k](self)
        self._load_groups()
        if str(self.opt.get('prewarm') or '1') == '1':
            def _warm():
                for k in ('hg', 'yt'):
                    a2 = self.adapters.get(k)
                    if not a2:
                        continue
                    try:
                        if k == 'hg':
                            a2.get().homeContent(True)       # 顺带把设备身份注册好，首次取流不再空体
                        else:
                            a2.get().homeContent(False)
                        a2.ok()
                    except Exception:
                        pass
            threading.Thread(target=_warm, daemon=True).start()

    def _load_groups(self):
        try:
            path = os.path.join(tempfile.gettempdir(), 'tvbox_agg_groups.json')
            if os.path.exists(path):
                with open(path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                now = time.time()
                for k, v in data.items():
                    if not (isinstance(v, dict) and now - float(v.get('ts') or 0) < 6 * 3600):
                        continue
                    gs = v.get('groups') or []
                    # 旧格式（没有 base/season 字段）直接丢弃，避免跨季预取定位不到链
                    if not gs or any('base' not in (g or {}) for g in gs):
                        continue
                    self._groups[k] = v
            self._group_file = path
        except Exception:
            self._group_file = None

    def _save_groups(self):
        if not self._group_file:
            return
        try:
            now = time.time()
            slim = {}
            for k, v in list(self._groups.items()):
                if now - float(v.get('ts') or 0) < 6 * 3600:
                    slim[k] = v
            with open(self._group_file, 'w', encoding='utf-8') as f:
                json.dump(slim, f, ensure_ascii=False)
        except Exception:
            pass

    # ------------------------------------------------------------ helpers
    def _listed(self):
        return [a for a in self.adapters.values() if a.alive()]

    def _parallel(self, tasks, timeout):
        """tasks: [(fn, args, tag)]；超时返回已完成的部分，顺序按 tag。"""
        if not tasks:
            return []
        pool = ThreadPoolExecutor(max_workers=max(1, len(tasks)))
        futs = {}
        for fn, args, tag in tasks:
            futs[pool.submit(fn, *args)] = tag
        done = []
        try:
            dw, _ = wait(list(futs.keys()), timeout=timeout)
            for f in dw:
                try:
                    done.append((futs[f], f.result()))
                except Exception:
                    done.append((futs[f], None))
        finally:
            pool.shutdown(wait=False)
        return done

    @staticmethod
    def _key(name, year=''):
        # 用原始片名（含季数）做键：第一季/第二季算不同片，别在搜索里互相挤掉
        return _raw_norm(name) + '|' + str(year or '')

    def _source_tag(self, key, item):
        return {'vod_id': '%s@%s' % (key, item['vod_id']),
                'vod_name': item['vod_name'],
                'vod_pic': item.get('vod_pic') or '',
                'vod_remarks': item.get('vod_remarks') or '',
                'vod_year': item.get('vod_year') or '',
                'type_name': item.get('type_name') or ''}

    def _dedupe(self, items):
        """同片名（同一年）只留一条，优先 4K/HDR，其次源优先级。"""
        out, seen = [], {}
        for it in items:
            key = self._key(it['vod_name'], it.get('vod_year'))
            if key not in seen:
                seen[key] = len(out)
                out.append(it)
                continue
            idx = seen[key]
            old = out[idx]
            def rank(x):
                # 同名同片优先影探（除红果外，影探线路最全、最快）；同源内再比画质，最后按源顺序
                k = x['vod_id'].split('@')[0]
                r = str(x.get('vod_remarks') or '').upper()
                q = 2 if '4K' in r else 1 if 'HDR' in r else 0
                pri = 0 if k == 'yt' else (1 if k == 'hg' else (2 if k in ('sj', 'xy') else 3))
                idx2 = SRC_ORDER.index(k) if k in SRC_ORDER else 99
                return (-pri, q, -idx2)
            if rank(it) > rank(old):
                out[idx] = it
        return out

    def _interleave(self, buckets):
        out = []
        buckets = [list(b) for b in buckets if b]
        while buckets:
            rest = []
            for b in buckets:
                out.append(b.pop(0))
                if b:
                    rest.append(b)
            buckets = rest
        return out

    # ---------------------------------------------------------------- home
    def homeContent(self, filter):
        classes, filters, _yt = self._class_spec()
        return {'class': classes, 'filters': filters}

    def _class_spec(self):
        """多级分类规格。
        一级：内容形态（LEVEL1，8 个）；
        二级：filters（分类=题材 / 频道 / 地区 / 年份 / 来源 / 排序），同一套键名全站通用；
        三级：影片列表。
        """
        if getattr(self, '_nat_cache', None):
            return self._nat_cache
        keys = [a.key for a in self.adapters.values() if a.alive()]
        classes = [{'type_id': k, 'type_name': n} for k, n in LEVEL1]
        yt_groups, yt_map = [], {}

        yt = self.adapters.get('yt')
        if yt and 'yt' in keys:
            try:
                ycls = yt.get().homeContent(False)
                exact = {u'电影': 'movie', u'电视剧': 'tv', u'动漫': 'anime', u'综艺': 'variety',
                         u'短剧': 'short', u'记录片': 'doc', u'纪录片': 'doc', u'少儿动画': 'kids'}
                drop = set(['45', '54'])   # 明星专辑 / 无损音乐，不是影视分类
                cands = {}
                cur = None
                for c in (ycls.get('class') or []):
                    tid = str(c.get('type_id') or '').strip()
                    nm = str(c.get('type_name') or '').strip().replace(u'记录片', u'纪录片')
                    if tid in drop or not tid or not nm:
                        continue
                    if re.match(u'^[①②③④⑤⑥⑦⑧⑨⑩]$', nm) and cur is not None:
                        cur['tids'].append(tid)
                        continue
                    base = re.sub(u'[①②③④⑤⑥⑦⑧⑨⑩]$', '', nm).strip() or nm
                    cur = {'cid': tid, 'name': base, 'tids': [tid]}
                    yt_groups.append(cur)
                    cls = exact.get(base) or _yt_cls_of(base)
                    if cls:
                        # 精确名（电影/电视剧/动漫…）优先，其余同义词只做候选
                        cands.setdefault(cls, []).append((0 if base in exact else 1, tid))
                for cls, arr in cands.items():
                    arr.sort()
                    yt_map[cls] = [arr[0][1]]
            except Exception:
                yt_groups, yt_map = [], {}
        # 一级分类对齐影探首页那几栏：电影=最新电影(1)、剧集=热播国剧(21)、动漫=国漫(23)
        # 一级分类按频道顺序接力：一个频道约 30 页翻完后自动接下一个同源频道，
        # 这样电影/剧集/动漫/综艺一直往下滑都有影探的片，而不是几十页后见底。
        yt_map['movie'] = ['1', '20', '30', '3', '47']
        yt_map['tv'] = ['21', '48']
        yt_map['anime'] = ['23', '49']
        for cls, tid in (('variety', '24'), ('short', '22'), ('doc', '55'), ('kids', '29')):
            yt_map.setdefault(cls, [tid])
        self._yt_map = yt_map

        filters = {}
        for k, _n in LEVEL1:
            if k == 'hot':
                continue
            groups = []
            # 第一排：综合 / 热度 / 首映 / 高分
            groups.append({'key': 'sort', 'name': u'排序', 'init': '',
                           'value': [{'n': n, 'v': v} for v, n in SORTS]})
            if k == 'short':
                groups.append({'key': 'cls', 'name': u'类型', 'init': '',
                               'value': [{'n': u'全部类型', 'v': ''}] +
                                        [{'n': g, 'v': g} for g in SHORT_GENRES]})
                groups.append({'key': 'ch', 'name': u'频道', 'init': '',
                               'value': [{'n': u'全部频道', 'v': ''}] +
                                        [{'n': n, 'v': v} for v, n in HG_CHANNELS]})
            else:
                groups.append({'key': 'cls', 'name': u'类型', 'init': '',
                               'value': [{'n': u'全部类型', 'v': ''}] +
                                        [{'n': g, 'v': g} for g in GENRES.get(k, [])]})
                groups.append({'key': 'area', 'name': u'地区', 'init': '',
                               'value': [{'n': u'全部地区', 'v': ''}] + [{'n': a, 'v': a} for a in AREAS]})
                groups.append({'key': 'year', 'name': u'年代', 'init': '',
                               'value': [{'n': u'全部年代', 'v': ''}] + [{'n': y, 'v': y} for y in YEARS]})
            srcs = [a for a in self.adapters.values() if a.key in keys and k in a.supports]
            if len(srcs) > 1:
                groups.append({'key': 'src', 'name': u'来源', 'init': '',
                               'value': [{'n': u'全部来源', 'v': ''}] +
                                        [{'n': SRC_NAME.get(a.key, a.key), 'v': a.key} for a in srcs]})
            filters[k] = groups

        self._nat_cache = (classes, filters, yt_groups)
        return self._nat_cache

    def homeVideoContent(self):
        # 壳子（影视仓/OK影视）会把这里的首页推荐单独渲染成「最新」标签页。
        # 这里返回空，壳子就不再显示「最新」这一栏；片库顶部的分类只留我们自己给的 8 类。
        return {'list': []}

    # ------------------------------------------------------------ category
    def categoryContent(self, tid, pg, filter, extend):
        tid = str(tid or '').strip()
        cache_key = None
        try:
            page = max(1, int(pg))
        except Exception:
            page = 1
        ext = extend if isinstance(extend, dict) else {}
        if isinstance(extend, str) and extend:
            try:
                ext = json.loads(extend)
            except Exception:
                ext = {}
        try:
            cache_key = (tid, page, json.dumps(ext or {}, sort_keys=True))
            hit = (self._cat_cache or {}).get(cache_key)
            if hit and time.time() < hit[0]:
                return hit[1]
        except Exception:
            cache_key = None
        if tid.startswith('hg~'):
            res = self._native_category(tid, page, ext)
            return self._cat_remember(cache_key, res)
        if tid.startswith('yt~'):
            return self._cat_remember(cache_key, self._yt_category(tid, page, ext))
        if tid.startswith('sj~'):
            return self._cat_remember(cache_key, self._sj_category(tid, page, ext))
        if tid.startswith('xy~'):
            return self._cat_remember(cache_key, self._native_category(tid, page, ext))
        if tid.startswith('wp~'):
            return self._cat_remember(cache_key, self._wp_category(tid, page, ext))
        want = str(ext.get('src') or '').strip()
        ex = [x.strip() for x in str(self.opt.get('unified_exclude') or '').split(',') if x.strip()]
        ad = [a for a in self.adapters.values()
              if a.alive() and a.key not in ex and (not want or a.key == want)]
        if tid in ('movie', 'tv', 'anime', 'variety', 'doc', 'kids') and not want:
            # 这几个一级分类只做影探：对应它的最新电影/热播国剧/国漫/国综/纪录片/少儿频道，
            # 不再拿别家凑数，翻多少页都是影探的片。
            ad = [a for a in ad if a.key == 'yt']
            try:
                return self._cat_remember(cache_key, self._cat_chain(tid, page, ext))
            except Exception:
                pass
        if tid == 'short' and not want:
            # 短剧＝红果独家：按红果原生频道顺序排（热播榜单 → 真人短剧 → 漫剧 → AI剧）
            ad = [a for a in ad if a.key == 'hg']
        if tid == 'hot':
            # 热榜缓存压到 25 秒：影探一恢复就立刻回到影探优先，不被旧兜底结果占住
            return self._cat_remember(cache_key, self._hot(page, ad), 25)
        if tid != 'hot' and not (getattr(self, '_yt_map', None) or {}):
            try:
                self.homeContent(True)      # 壳子没先拉首页时，补建影探频道映射
            except Exception:
                pass
        tasks = []
        for a in self._filter_adapters(ad, tid, ext):
            if a.key == 'yt':
                for tt in ((getattr(self, '_yt_map', {}) or {}).get(tid) or []):
                    tasks.append(((lambda ad_, t: lambda: ad_.catalog_by_tid(t, page, ext))(a, tt),
                                  (), 'yt'))
            elif a.key == 'hg':
                rts = HongGuo.routes(ext)
                if tid == 'short' and not str(ext.get('ch') or '').strip() \
                        and not str(ext.get('cls') or '').strip():
                    rts = ['rank', 'all', 'comic', 'ai_comic']
                for rt in rts:
                    tasks.append(((lambda ad_, r: lambda: ad_.catalog_route(r, page, ext))(a, rt),
                                  (), 'hg'))
            else:
                tasks.append((a.catalog, (tid, page, ext), a.key))
        done = self._parallel(tasks, float(self.opt['list_timeout']))
        buckets = []
        for key, res in done:
            if res:
                buckets.append((key, [self._source_tag(key, v) for v in res]))
        if tid == 'short':
            # 红果四个频道按序拼，不交叉轮询
            flat = []
            for _k, b in buckets:
                flat.extend(b)
            items = self._dedupe(flat)[:90]
        else:
            items = self._dedupe(self._interleave([b for _k, b in buckets]))[:90]

        # 一级分类的默认排序：短剧红果优先；电影/剧集按年份（新→旧），同一年影探优先
        prio = {'short': ['hg', 'sj'], 'movie': ['yt'], 'tv': ['yt'], 'anime': ['yt']}.get(tid)
        if prio and str(ext.get('sort') or '') == '':
            src_of = lambda it: str(it.get('vod_id') or '').split('@')[0]
            items.sort(key=lambda it: prio.index(src_of(it)) if src_of(it) in prio else len(prio))

        st = str(ext.get('sort') or '')
        if st == 'new':
            items.sort(key=lambda it: _year_int(it.get('vod_year')), reverse=True)
        elif st == 'score':
            items.sort(key=lambda it: _score_val(it.get('vod_score')), reverse=True)
        items = self._cross_page_filter('c:' + tid, page, items)
        for it in items:
            it['vod_remarks'] = self._remark_with_src(it)
        total = len(items)
        pagecount = 999 if items else page
        return self._cat_remember(cache_key, {'list': items, 'page': page, 'pagecount': pagecount,
                                              'limit': 90, 'total': max(total, 999999)})

    def _warm_xg(self):
        """星光首页索引首次要 1 分钟，进片库时后台先把它焐热，轮到它时直接出片。"""
        a = self.adapters.get('xg')
        if not a:
            return
        for cls in ('movie', 'tv', 'anime', 'variety'):
            try:
                a.catalog(cls, 1, {})
            except Exception:
                pass

    def _cat_chain(self, tid, page, ext):
        """影探优先，但每屏只发 1 个请求（20 条），宁少发也别把影探打到 503。
        影探翻完（页面开始重复）后，按 搜剧→星光→网盘→新云 每源 30 页依次接上。"""
        if not (getattr(self, '_yt_map', None) or {}):
            try:
                self.homeContent(True)
            except Exception:
                pass
        if not hasattr(self, '_yt_end'):
            self._yt_end, self._yt_seen, self._yt_down, self._cat_dead = {}, {}, {}, set()
        pg = max(1, int(page or 1))
        yta = self.adapters.get('yt')
        if (not yta) or (not yta.alive()):
            # 影探被限流/封 IP：直接走备用片源，不再每页去撞墙
            self._yt_down[tid] = max(self._yt_down.get(tid, 0), time.time() + 600)
        endpg = self._yt_end.get(tid)
        if endpg:
            items = self._b_one(tid, pg - endpg + 1, ext)
        elif self._yt_down.get(tid, 0) > time.time():
            items = self._b_one(tid, pg, ext)
        else:
            items = self._yt_one(tid, pg, ext)
            if not items:
                if pg <= 1:
                    self._yt_down[tid] = time.time() + 600
                    items = self._b_one(tid, 1, ext)
                else:
                    # 影探这一页没货：判定见底，从这一屏起接跨源
                    self._yt_end[tid] = pg
                    items = self._b_one(tid, 1, ext)
        items = self._dedupe(items)[:40]
        for it in items:
            it['vod_remarks'] = self._remark_with_src(it)
        return {'list': items, 'page': page,
                'pagecount': 999 if items else max(1, page - 1),
                'limit': 40, 'total': max(len(items), 999999)}

    def _yt_one(self, tid, pg, ext):
        """影探一页：按频道顺序，一个频道 30 页，1 次请求 20 条，跨页去重。"""
        a = self.adapters.get('yt')
        if not a:
            return []
        tids = ((getattr(self, '_yt_map', {}) or {}).get(tid) or
                [YingTan.TID.get(tid) or '1'])
        ch = tids[((pg - 1) // 30) % len(tids)]
        cur = (pg - 1) % 30 + 1
        try:
            res = a.catalog_by_tid(ch, cur, dict(ext or {})) or []
        except Exception:
            res = []
        out = [self._source_tag('yt', v) for v in res]
        out = self._dedupe(out)
        seen = self._yt_seen.setdefault(tid, set())
        new = [it for it in out if it.get('vod_id') not in seen]
        for it in new:
            seen.add(it.get('vod_id'))
        new.sort(key=lambda it: 0 if ('4K' in str(it.get('vod_remarks') or '').upper()) else 1)
        return new

    def _b_one(self, tid, slot, ext):
        """跨源第 slot 页：搜剧 30 页 → 星光 30 页 → 网盘 30 页 → 新云 30 页，每次 1 请求。"""
        if slot <= 0:
            return []
        blocks = []
        for src in ('sj', 'xg', 'wp', 'xy'):
            cid = self._cont_class(src, tid)
            if cid and (src, tid) not in (getattr(self, '_cat_dead', None) or set()):
                blocks.append((src, cid))
        if not blocks:
            return []
        span = 30
        k = slot - 1
        idx = min(len(blocks) - 1, k // span)
        src, cid = blocks[idx]
        cur = k % span + 1
        a = self.adapters.get(src)
        if not a:
            return []
        try:
            if src in ('xg', 'wp'):
                res = a.catalog(cid, str(cur), dict(ext or {})) or []
            else:
                d = a.call(a.get().categoryContent, cid, str(cur), None, dict(ext or {})) or {}
                res = d.get('list') or []
        except Exception:
            res = []
        out = self._dedupe([self._source_tag(src, v) for v in (res or [])])
        if not out and cur == 1 and idx + 1 < len(blocks):
            if getattr(self, '_cat_dead', None) is None:
                self._cat_dead = set()
            self._cat_dead.add((src, tid))
            return self._b_one(tid, (idx + 1) * span + 1, ext)
        return out

    def _fetch_block(self, src, cid, pages, ext):
        a = self.adapters.get(src)
        if not a:
            return []
        if cid == '~home':
            try:
                d = a.get().homeContent(False) or {}
                return [self._source_tag(src, v) for v in (d.get('list') or [])][:90]
            except Exception:
                return []
        tasks = []
        for i, pg in enumerate(pages):
            if src == 'yt':
                f = (lambda ad_=a, t=cid, p=pg: ad_.catalog_by_tid(t, p, dict(ext or {})))
            elif src in ('xg', 'wp'):
                f = (lambda ad_=a, c=cid, p=pg: ad_.catalog(c, str(p), dict(ext or {})))
            else:
                f = (lambda ad_=a, c=cid, p=pg: (ad_.call(ad_.get().categoryContent, c, str(p), None, dict(ext or {})) or {}).get('list') or [])
            tasks.append((f, (), '%s|%03d' % (src, i)))
        tmo = float(self.opt['list_timeout'])
        if src == 'xg':
            tmo = max(tmo, 15.0)   # 星光首次要 60s 建索引，给宽一点，失败就跳过
        got = self._parallel(tasks, tmo)
        seq = {}
        for tag, res in got:
            if res:
                seq.setdefault(str(tag), []).extend([self._source_tag(src, v) for v in res])
        raw = []
        for k2 in sorted(seq):
            raw.extend(seq[k2])
        items = self._dedupe(raw)
        bucket = 'ch:%s:%s:%s' % (src, cid, ','.join(map(str, pages)))
        return self._cross_page_filter(bucket, 2, items)

    def _cont_class(self, src, tid):
        """取 搜剧/星光/网盘/新云 里跟影探同名的分类 id（电影→电影、剧集→电视剧…）。"""
        cache = getattr(self, '_cont_cls', None)
        if cache is None:
            cache = self._cont_cls = {}
        key2 = (src, tid)
        if key2 in cache:
            return cache[key2]
        cid = None
        if src in ('xg', 'wp'):
            cache[key2] = tid
            return tid
        a = self.adapters.get(src)
        names = {'movie': ('电影',), 'tv': ('电视剧', '连续剧', '剧集', '电视'),
                 'anime': ('动漫', '动画'), 'variety': ('综艺',),
                 'doc': ('纪录片', '记录片'), 'kids': ('少儿', '儿童', '亲子')}
        want = names.get(tid, ())
        try:
            d = a.get().homeContent(False) if a else {}
            best = None
            for c in (d.get('class') or []):
                nm = re.sub(u'[^\u4e00-\u9fa5A-Za-z]', '', str(c.get('type_name') or ''))
                tid2 = str(c.get('type_id') or '')
                hit = next((w for w in want if nm == w), None)
                if hit and not str(tid2).startswith('feed:'):
                    cid = tid2
                    break
                if not best and any(w in nm for w in want) and not str(tid2).startswith('feed:'):
                    best = tid2
            cid = cid or best
        except Exception:
            cid = None
        cache[key2] = cid
        return cid

    def _filter_adapters(self, ad, tid, ext):
        """二级筛选落到哪几家：选了某维度就只问支持该维度的源，不掺无用数据。"""
        need = [k for k in ('cls', 'area', 'year', 'ch') if str((ext or {}).get(k) or '').strip()]
        out = []
        for a in ad:
            if tid not in a.supports:
                continue
            if any(k not in a.filters for k in need):
                continue
            out.append(a)
        return out

    def _cat_remember(self, key, res, ttl=180):
        try:
            nm = getattr(self, '_vid_names', None)
            if nm is None:
                nm = self._vid_names = {}
            for it in (res.get('list') or []) if isinstance(res, dict) else []:
                v = str(it.get('vod_id') or '')
                if v and it.get('vod_name'):
                    nm[v] = str(it['vod_name'])
        except Exception:
            pass
        if key and isinstance(res, dict) and res.get('list'):
            try:
                if len(self._cat_cache) > 160:
                    self._cat_cache.clear()
                self._cat_cache[key] = (time.time() + (ttl or 180), res)
            except Exception:
                pass
        return res

    def _native_category(self, tid, page, ext):
        key, cid = tid[:2], tid[3:]
        ad = self.adapters.get(key)
        if not ad:
            return {'list': [], 'page': page, 'pagecount': page, 'limit': 90, 'total': 0}
        try:
            d = ad.call(ad.get().categoryContent, cid, str(page), None, ext) or {}
            ad.ok()
        except Exception:
            return {'list': [], 'page': page, 'pagecount': page, 'limit': 90, 'total': 0}
        items = [self._source_tag(key, v) for v in (d.get('list') or [])]
        return self._native_result('n:%s:%s' % (key, cid), page, items)

    def _native_result(self, bucket, page, items):
        if page <= 1:
            self._page_seen[bucket] = set()
        seen = self._page_seen.setdefault(bucket, set())
        out = []
        for it in items:
            vid = it['vod_id']
            if vid in seen:
                continue
            seen.add(vid)
            out.append(it)
        return {'list': out, 'page': page, 'pagecount': 999 if out else page,
                'limit': 90, 'total': max(len(out), 999999)}

    def _yt_category(self, tid, page, ext):
        ad = self.adapters.get('yt')
        groups = (self._class_spec()[1] or [])
        g = None
        for x in groups:
            if 'yt~' + x['cid'] == tid:
                g = x
                break
        if not ad or not g:
            return {'list': [], 'page': page, 'pagecount': page, 'limit': 90, 'total': 0}
        e2 = dict((k, v) for k, v in (ext or {}).items() if k not in ('cat', 'src'))
        tasks = []
        for t in g['tids']:
            tasks.append(((lambda tt: lambda: ad.catalog_by_tid(tt, page, e2))(t), (), t))
        done = self._parallel(tasks, float(self.opt['list_timeout']))
        buckets = []
        for _t, res in done:
            if res:
                buckets.append([self._source_tag('yt', v) for v in res])
        items = self._dedupe(self._interleave(buckets))[:90]
        for it in items:
            it['vod_remarks'] = self._remark_with_src(it)
        return self._native_result('n:yt:%s' % g['cid'], page, items)

    def _sj_category(self, tid, page, ext):
        ad = self.adapters.get('sj')
        kind = tid[3:]
        if not ad:
            return {'list': [], 'page': page, 'pagecount': page, 'limit': 90, 'total': 0}
        try:
            d = ad.call(ad.get().categoryContent, 'kind:' + kind, str(page), None, ext or {}) or {}
            ad.ok()
        except Exception:
            return {'list': [], 'page': page, 'pagecount': page, 'limit': 90, 'total': 0}
        items = [self._source_tag('sj', v) for v in (d.get('list') or [])]
        return self._native_result('n:sj:' + kind, page, items)

    def _wp_category(self, tid, page, ext):
        cls = tid[3:]
        tasks = []
        if 'wp' in self.adapters:
            tasks.append((self.adapters['wp'].catalog, (cls, page, ext), 'wp'))
        if 'xg' in self.adapters and self.adapters['xg'].alive():
            tasks.append((self.adapters['xg'].catalog, (cls, page, ext), 'xg'))
        done = self._parallel(tasks, min(4.0, float(self.opt['wp_timeout'])))
        buckets = []
        for k, res in done:
            if res:
                buckets.append([self._source_tag(k, v) for v in res])
        items = self._dedupe(self._interleave(buckets))[:90]
        for it in items:
            it['vod_remarks'] = self._remark_with_src(it)
        return self._native_result('n:wp:' + cls, page, items)

    def _hot(self, page, ad):
        """今日热榜：每 4 排（12 条）换一栏，照影探首页几栏轮询：
        热播国剧 → 最新电影 → 国漫 → 日漫 → 红果短剧，一轮一轮往下接。"""
        BLOCKS = [('tv',       'yt', '21', {}),                 # 影探·热播国剧
                  ('movie',    'yt', '1',  {}),                 # 影探·最新电影
                  ('anime',    'yt', '23', {}),                 # 影探·国漫
                  ('short',    'hg', None, {})]                 # 红果短剧热榜
        avail = [a.key for a in ad]
        tasks = []
        for cls, src, tid, ext in BLOCKS:
            a = self.adapters.get(src)
            if not a or not a.alive() or src not in avail:
                continue
            if src == 'yt' and self._yt_down.get(cls, 0) > time.time():
                continue
            if tid:
                def _mk(ad_=a, t=tid, x=ext):
                    return ad_.catalog_by_tid(t, page, dict(x))
                tasks.append((_mk, (), '%s|%s' % (src, cls)))
            elif src == 'hg':
                tasks.append((a.hot, (page,), 'hg|' + cls))
            else:
                ct = {'anime_jp': 'anime'}.get(cls, cls)
                tasks.append((a.catalog, (ct, page, dict(ext)), '%s|%s' % (src, cls)))
        done = self._parallel(tasks, float(self.opt['wp_timeout']))
        pools = dict((c, []) for c, _s, _t, _e in BLOCKS)
        for tag, res in done:
            if not res:
                continue
            src, cls = str(tag).split('|', 1)
            if cls not in pools:
                continue
            for v in res:
                pools[cls].append(self._source_tag(src, v))
        # 影探这一栏没货（站点抽风）时，用搜剧同类分类顶上，避免整榜只剩红果
        for cls in ('tv', 'movie', 'anime'):
            if pools.get(cls):
                continue
            cid = self._cont_class('sj', cls)
            a = self.adapters.get('sj')
            if not cid or not a:
                continue
            try:
                d = a.call(a.get().categoryContent, cid, str(page), None, {}) or {}
                a.ok()
                pools[cls] = [self._source_tag('sj', v) for v in (d.get('list') or [])]
            except Exception:
                pass
        if not pools.get('movie'):
            yta = self.adapters.get('yt')
            if yta and 'yt' in avail:
                try:
                    for v in (yta.catalog_by_tid('1', page, {}) or []):
                        pools['movie'].append(self._source_tag('yt', v))
                except Exception:
                    pass

        block = 12                       # 3 列 × 4 排
        items, seen = [], set()
        while len(items) < 90:
            moved = False
            for cls, _s, _t, _e in BLOCKS:
                pool = pools.get(cls) or []
                take = 0
                while take < block and pool:
                    it = pool.pop(0)
                    k = self._key(it['vod_name'], it.get('vod_year'))
                    if k in seen:
                        continue
                    seen.add(k)
                    items.append(it)
                    take += 1
                    moved = True
                if len(items) >= 90:
                    break
            if not moved:
                break
        items = self._cross_page_filter('hot', page, items)[:90]
        for it in items:
            it['vod_remarks'] = self._remark_with_src(it)
        return {'list': items, 'page': page, 'pagecount': 999 if items else page,
                'limit': 90, 'total': max(len(items), 999999)}

    def _cross_page_filter(self, bucket, page, items):
        if page <= 1:
            self._page_seen[bucket] = set()
        seen = self._page_seen.setdefault(bucket, set())
        out = []
        for it in items:
            k = self._key(it['vod_name'], it.get('vod_year'))
            if k in seen:
                continue
            seen.add(k)
            out.append(it)
        if len(seen) > 5000:
            seen.clear()
        return out

    @staticmethod
    def _remark_with_src(it):
        src = SRC_NAME.get(str(it['vod_id']).split('@')[0], '')
        r = str(it.get('vod_remarks') or '')
        if src and src not in r:
            r = (r + ' · ' + src).strip(' ·') if r else src
        return r

    # -------------------------------------------------------------- search
    def searchContent(self, key, quick, pg='1'):
        word = str(key or '').strip()
        try:
            page = max(1, int(pg))
        except Exception:
            page = 1
        if not word:
            return {'list': [], 'page': page, 'pagecount': 1}
        tasks = [(a.search, (word, page), a.key) for a in self.adapters.values() if a.alive()]
        # 搜索是“谁先回谁上屏”，不让最慢的源拖住整页：quick 3.5s，普通 5s 封顶
        done = self._parallel(tasks, 3.5 if quick else
                              min(5.0, float(self.opt['wp_timeout'])))
        buckets = []
        for k, res in done:
            if res:
                buckets.append([self._source_tag(k, v) for v in res])
        items = self._dedupe(self._interleave(buckets))
        w = _norm_title(word)

        def _rank(it):
            n = _norm_title(it['vod_name'])
            if n == w:
                lv = 0
            elif n.startswith(w) or w.startswith(n):
                lv = 1
            elif w in n:
                lv = 2
            else:
                lv = 3
            # 同名同片优先影探（红果只出本源，不参与并列）；其次搜剧/新云，最后网盘
            k = it['vod_id'].split('@')[0]
            pri = 0 if k == 'yt' else (1 if k in ('sj', 'xy') else 2 if k == 'hg' else 3)
            return (lv, pri, 0)
        items.sort(key=_rank)
        # 同名只留排最前的一条（跨源重复卡片太乱）；不同名的模糊结果自然排后面
        keep, seen_nm = [], set()
        for it in items:
            n = _raw_norm(it['vod_name'])
            if n in seen_nm:
                continue
            seen_nm.add(n)
            keep.append(it)
        items = keep[:80]
        # 关键词相关性：任意一个词元出现在片名里才留（否则红果无结果时会把热榜整页塞进来）
        toks = [_norm_title(t) for t in re.split(r'[\s·]+', word) if _norm_title(t)]
        if toks:
            items = [it for it in items if any(t in _norm_title(it['vod_name']) for t in toks)]
        # 跨页去重：源站忽略 pg 时第 2 页会和第 1 页完全一样，这里直接滤掉
        items = self._cross_page_filter('search:%s' % word, page, items)
        try:
            nm = getattr(self, '_vid_names', None) or getattr(self, '_vid_names', None)
            if nm is None:
                nm = self._vid_names = {}
            for it in items:
                nm[it['vod_id']] = it['vod_name']
        except Exception:
            pass
        for it in items:
            it['vod_remarks'] = self._remark_with_src(it)
        return {'list': items, 'page': page,
                'pagecount': 999 if items else max(1, page - 1),
                'limit': 80, 'total': max(len(items), 80 * (page if not items else page))}

    # -------------------------------------------------------------- detail
    def detailContent(self, ids):
        if not ids:
            return {'list': []}
        vid = str(ids[0] if isinstance(ids, (list, tuple)) else ids)
        cache = self._detail_cache.get(vid)
        if cache and time.time() < cache[0]:
            return cache[1]
        fast = (str(self.opt.get('probe')) == '1' and str(self.opt.get('fast_detail') or '1') == '1'
                and getattr(self, '_bg_vid', None) != vid)
        res = self._detail_build([vid], fast=fast)
        if res.get('list'):
            if len(self._detail_cache) > 150:
                now2 = time.time()
                for k2 in [k2 for k2, v2 in self._detail_cache.items() if v2[0] < now2][:80]:
                    self._detail_cache.pop(k2, None)
                if len(self._detail_cache) > 150:
                    self._detail_cache.clear()
            self._detail_cache[vid] = (time.time() + 3600, res)
            # 首屏先给快照；缺画质标签的，后台深探升级（不阻塞、不清用户正看的缓存）
            if str(self.opt.get('probe')) == '1':
                try:
                    vidkey = hashlib.md5(vid.encode('utf-8')).hexdigest()[:12]
                    payload = self._groups.get(vidkey) or {}
                    _gs = payload.get('groups') or []
                    if _gs and (len(_gs) < 2 or any(not g.get('q') for g in _gs)):
                        self._bg_pending = getattr(self, '_bg_pending', set())
                        if vid not in self._bg_pending:
                            self._bg_pending.add(vid)

                            def _run(v):
                                try:
                                    self._bg_sem.acquire(timeout=20)
                                    time.sleep(1.0)      # 让用户先把首屏看完，别和紧接着的下一次打开抢站点
                                except Exception:
                                    return
                                try:
                                    self._bg_refresh_hg(v)
                                finally:
                                    try:
                                        self._bg_sem.release()
                                    except Exception:
                                        pass
                                    self._bg_pending.discard(v)
                            threading.Thread(target=_run, args=(vid,), daemon=True).start()
                except Exception:
                    pass
        return res

    @staticmethod
    def _valid_vid(key, raw):
        """校验各源的 id 形态，避免"随便一个串"被当成片名搜出无关内容。"""
        raw = str(raw or '').strip()
        if not raw:
            return False
        if key == 'sj':
            return raw.startswith('av_') and len(raw) > 6
        if key in ('yt', 'xy', 'hg', 'xg'):
            return bool(re.match(r'^\d{3,20}$', raw))
        if key == 'wp':
            return 'http' in raw
        return False

    def _detail_build(self, ids, fast=False):
        vid = str(ids[0] if isinstance(ids, (list, tuple)) else ids)

        if '@' not in vid:
            return {'list': []}       # 聚合内部 id 必须带源前缀，裸串不猜
        key, raw = vid.split('@', 1)
        ad = self.adapters.get(key)
        if not ad or not self._valid_vid(key, raw):
            return {'list': []}

        groups = []
        _dto = max(4.0, min(8.0, float(self.opt['detail_timeout']) * 0.45))
        if key == 'hg':
            _dto = max(14.0, min(16.0, float(self.opt['detail_timeout'])))   # 红果要并发拉各季，慢
        base = self._safe_detail(ad, raw, timeout=_dto)

        def _fallback(title, exclude_key):
            """本源详情抓空时，拿片名去别家搜同名、取详情，有线路就并进来（常见：搜剧列表有片但没源，影探同片能放）。"""
            w = _norm_title(title)
            if not w:
                return False
            tasks = []
            for k2, a2 in self.adapters.items():
                if k2 == exclude_key or not a2.alive():
                    continue
                tasks.append(((lambda a=a2, q=w: a.search(q, 1)), (), k2))
            done = self._parallel(tasks, min(5.0, float(self.opt['wp_timeout'])))
            cand = []
            for k2, res in done:
                a2 = self.adapters.get(k2)
                if not a2:
                    continue
                for v2 in (res or [])[:4]:
                    if _norm_title(v2.get('vod_name')) == w:
                        cand.append((k2, a2, str(v2.get('vod_id') or '')))
            if not cand:
                return False
            tasks2 = [(self._safe_detail, (a3, r3), (k3, r3)) for (k3, a3, r3) in cand[:4]]
            got = self._parallel(tasks2, min(6.0, float(self.opt['wp_timeout'])))
            ok = False
            for (k2, _r2), d2 in got:
                if not d2 or not str(d2.get('vod_play_from') or '').strip():
                    continue
                bn2, sn2, _x = split_season(d2.get('vod_name') or w)
                if title_match(bn2, w):
                    self._append_groups(groups, k2, d2, bn2, sn2)
                    ok = True
            return ok

        if not base:
            want = (self._vid_names.get(vid) or '') if hasattr(self, '_vid_names') else ''
            if not (want and _fallback(want, key)):
                return {'list': [{'vod_id': vid, 'vod_name': want or raw, 'vod_pic': '',
                                  'vod_content': '详情抓取失败，返回换一个结果',
                                  'vod_play_from': '提示', 'vod_play_url': '换源重试$none'}]}
            base = {'vod_name': want, 'vod_pic': '', 'vod_play_from': '', 'vod_play_url': ''}
            name = want
            bname, s_no, s_ok = want, 1, True
        else:
            name = base.get('vod_name') or ''
            bname, s_no, s_ok = split_season(name)
            self._append_groups(groups, key, base, bname, s_no)

        merge = str(self.opt['season_merge']) == '1'   # 全季连播只受 season_merge 控制，不受 probe/fast 影响
        cand = []
        if merge and base and base.get('vod_play_from'):
            seasons_in_base = len(set(re.findall(u'第\\s*([0-9]{1,3}|[一二三四五六七八九十]{1,3})\\s*季',
                                              str(base.get('vod_play_from') or ''))))
            if not (key in ('hg', 'xy') and seasons_in_base >= 2 and not getattr(self, '_bg_full_mode', False)):
                cand = self._season_candidates(key, raw, bname, name, base, ad)
        if cand:
            tasks = [(self._safe_detail, (c[2], c[1]), (c[0], c[1])) for c in cand]
            done = self._parallel(tasks, min(5.0, max(3.0, float(self.opt['detail_timeout']) / 3)))
            forces = dict(((c[0], c[1]), c[3]) for c in cand)
            for (k2, r2), d2 in done:
                if not d2:
                    continue
                n2 = d2.get('vod_name') or ''
                bn2, sn2, _ = split_season(n2)
                if title_match(bn2, bname):
                    self._append_groups(groups, k2, d2, bname, sn2, forces.get((k2, r2)))
        try:
            self._hg_gap_seasons(groups, bname)
        except Exception:
            pass
        groups = self._dedupe_groups(groups)
        try:
            self._fill_full_src(groups, bname, key)
        except Exception:
            pass
        try:
            self._series_add(groups, bname, key, ad, None)
        except Exception:
            pass
        groups = self._dedupe_groups(groups)
        try:
            self._hg_gap_seasons(groups, bname, 1)   # 前置补季后再校验一次，防止被后续合并吃掉
        except Exception:
            pass
        groups = self._dedupe_groups(groups)
        self._probe_groups(groups)
        try:
            _bn0, _sn0, _ok0 = split_season(name)
            entry_sn = _sn0 if _ok0 else 0
        except Exception:
            entry_sn = 0
        # 入口季兜底：源站详情会把多季剧改名成「XX（合集）」，季号丢了。
        # 依次从 源备注（红果写「第N季入口」）→ 搜索时的条目名 → 原始 id 里找。
        if not entry_sn:
            _cands = []
            try:
                _cands.append(str((base or {}).get('vod_remarks') or ''))
            except Exception:
                pass
            try:
                _cands.append(str((getattr(self, '_vid_names', {}) or {}).get(vid) or ''))
            except Exception:
                pass
            _cands.append(str(raw or ''))
            for _c in _cands:
                _m = re.search(u'第\\s*([0-9]{1,3}|[一二三四五六七八九十]{1,3})\\s*季',
                              _c)
                if not _m:
                    continue
                try:
                    _sn = int(_cn_int(_m.group(1)) or 0)
                except Exception:
                    _sn = 0
                if _sn > 0:
                    entry_sn = _sn
                    break
        visible, hidden, chain = self._arrange(groups, bname, entry_sn)

        vidkey = hashlib.md5(vid.encode('utf-8')).hexdigest()[:12]
        payload = {'ts': time.time(), 'vid': vid, 'name': name, 'base': bname, 'entry': entry_sn,
                   'groups': self._pack_groups(visible, hidden, chain, bname),
                   'pool': self._pack_pool(hidden), 'vidkey': vidkey}
        self._groups[vidkey] = payload
        self._save_groups()

        froms, urls = [], []
        for label, eps in self._emit(payload['groups'], vidkey):
            froms.append(label)
            urls.append('#'.join('%s$%s' % (_clean_cell(t), tok) for t, tok in eps))

        # 后台预热（不阻塞详情返回）：前两条线路首集 + 首条线路的前几集，
        # 用户点播放时多半已解析好，直接命中缓存。用 _play_group 而不是 playerContent，
        # 避免预热自己触发的探活/预取，也避免被误记成"用户正在播放"。
        if str(self.opt.get('prewarm') or '1') == '1':
            try:
                _wg = payload.get('groups') or []

                def _warm_ep(g0, ei):
                    try:
                        _play_group(self, g0, ei)
                    except Exception:
                        pass
                _ex = ThreadPoolExecutor(max_workers=3)
                for _i in range(min(2, len(_wg))):
                    _ex.submit(_warm_ep, _wg[_i], 0)
                try:
                    _warm_n = int(self.opt.get('warm_eps') or 3)
                except Exception:
                    _warm_n = 3
                if _wg and _warm_n > 1:
                    _g0 = _wg[0]
                    for _ei in range(1, min(_warm_n, len(_g0.get('eps') or []))):
                        _ex.submit(_warm_ep, _g0, _ei)
                _ex.shutdown(wait=False)
            except Exception:
                pass

        # 从“剧名 第N季”卡片进入时，保留季后缀：壳子(TVBox/影视仓)的 TMDB 刮削按片名匹配季，
        # 名字里带“第N季”才会出对应季的资料/海报；否则切到第三季线路 TMDB 仍是第一季。
        _multi = len(set(g['season'] for g in groups)) > 1
        if _multi and entry_sn:
            show_name = '%s 第%s季' % (bname, _cn_num(entry_sn)) if entry_sn > 1 else '%s 第一季' % bname
        else:
            show_name = bname if _multi else name
        vod = {'vod_id': vid, 'vod_name': show_name,
               'vod_pic': base.get('vod_pic') or '',
               'vod_year': base.get('vod_year') or '',
               'vod_area': base.get('vod_area') or '',
               'vod_actor': base.get('vod_actor') or '',
               'vod_director': base.get('vod_director') or '',
               'type_name': base.get('type_name') or '',
               'vod_content': base.get('vod_content') or '',
               'vod_remarks': self._detail_remark(
                   visible, show_name, len((chain or {}).get('eps') or []),
                   (chain or {}).get('eps') or []),
               'vod_play_from': '$$$'.join(froms),
               'vod_play_url': '$$$'.join(urls)}
        return {'list': [vod]}

    def _bg_refresh_hg(self, vid):
        self._bg_running = True
        self._bg_vid = vid
        self._bg_full_mode = True
        try:
            ns = _SRC_NS.get('hg') or {}
            if ns.get('_hg_seasons') is not None and getattr(ns['_hg_seasons'], '__defaults__', None):
                ns['_hg_seasons'].__defaults__ = (9.0,)
            old_probe = self.opt.get('probe')
            self.opt['probe'] = '2'          # 后台深探，标签升级成真实画质
            try:
                res = self._detail_build([vid], fast=False)
                if res.get('list'):
                    self._detail_cache[vid] = (time.time() + 3600, res)
            finally:
                self.opt['probe'] = old_probe
        except Exception:
            pass
        finally:
            self._bg_running = False
            self._bg_vid = None
            self._bg_full_mode = False
            try:
                f = (_SRC_NS.get('hg') or {}).get('_hg_seasons')
                if f is not None and getattr(f, '__defaults__', None):
                    f.__defaults__ = (2.5,)
            except Exception:
                pass

    def _safe_detail(self, ad, raw, timeout=None):
        try:
            if not timeout:
                return ad.detail(raw)
        except Exception:
            return None
        pool = ThreadPoolExecutor(max_workers=1)
        fut = pool.submit(ad.detail, raw)
        try:
            return fut.result(timeout=timeout)
        except Exception:
            return None
        finally:
            pool.shutdown(wait=False)

    def _detail_remark(self, groups, name, chain_len=0, chain_eps=None):
        """开发者视角的线路概览：几季、每季几条、总集数、实测画质。
        例：全5季 · 每季精选 5 条 · 全100集 · 4K
        季数取「线路季数」和「全季连播里出现的最大季号」的较大值，
        避免连播按篇名排到第七季、备注却写全6季。
        """
        seasons = set(g['season'] for g in groups)
        n_seasons = len(seasons)
        if chain_eps and n_seasons > 1:
            _mx = 0
            for _e in chain_eps:
                _m = re.match(u'^第\\s*([0-9]{1,3}|[一二三四五六七八九十]{1,3})\\s*季\\s*[-·]',
                              str((_e or [u''])[0] or u''))
                if _m:
                    try:
                        _mx = max(_mx, int(_cn_int(_m.group(1)) or 0))
                    except Exception:
                        pass
            n_seasons = max(n_seasons, _mx)
        best = max([g.get('q') or {} for g in groups],
                   key=lambda q: q.get('score') or 0, default={})
        bits = []
        if n_seasons > 1:
            bits.append('全%d季' % n_seasons)
        bits.append(u'每季精选 %d 条' % len(groups))
        total = max(chain_len, max([len(g.get('eps') or []) for g in groups] or [0]))
        if total >= 60:
            bits.append(u'全%d集' % total)
        tag = str(best.get('label') or '')
        if not tag:
            flags = ' '.join(str(g.get('flag') or '') + str(g.get('provider') or '') for g in groups)
            up = flags.upper()
            if u'原画' in flags:
                tag = u'原画'
            elif '4K' in up or '2160' in up:
                tag = '4K'
            elif u'蓝光' in flags:
                tag = u'蓝光'
            elif '1080' in up:
                tag = '1080P'
            elif u'超清' in flags:
                tag = u'超清'
        if tag:
            bits.append(tag)
        return ' · '.join(bits)

    def _fill_full_src(self, groups, bname, key):
        """影探常出现“卡片写 202 集、点进去只有 30 集（优酷线）”的抽风。
        这里在系列表命中的片子上补一次同名更全的源（搜剧/新云），避免看到假集数。
        """
        if key != 'yt' or not groups:
            return
        if len(set(g['season'] for g in groups)) > 1:
            return
        ytotal = sum(len(g.get('eps') or []) for g in groups if g.get('src') == 'yt')
        if ytotal >= 60:
            return
        table = _series_order_table(getattr(self, 'opt', {}) or {})
        if not series_part(bname, table):
            return
        best = None
        for k in ('sj', 'xy'):
            a = self.adapters.get(k)
            if not a or not a.alive():
                continue
            try:
                res = a.search(bname, '1') or []
            except Exception:
                continue
            for v in (res or [])[:4]:
                if _norm_title(v.get('vod_name')) != _norm_title(bname):
                    continue
                d = self._safe_detail(a, v.get('vod_id'))
                if not d:
                    continue
                total = max([len(x.split('#')) for x in str(d.get('vod_play_url') or '').split('$$$')] or [0])
                if total > max(ytotal * 1.5, 59):
                    best = (k, d)
                    break
            if best:
                break
        if not best:
            return
        k, d = best
        self._append_groups(groups, k, d, bname, 1, force=1, part=u'正传')
        # 同源同名往往有几十条镜像线路，只留集数最全的 2 条，避免线路爆炸和逐条探测拖慢
        mine = [g for g in groups if g.get('src') == k]
        if len(mine) > 2:
            mine.sort(key=lambda g: (-len(g.get('eps') or []), g.get('provider') or ''))
            for g in mine[2:]:
                groups.remove(g)

    def _hg_mirror(self, groups):
        """红果取流常被站点空体/401 拒绝：按片名去搜剧补一条同名镜像线，保证能播。"""
        hs = [g for g in groups if g.get('src') == 'hg']
        if not hs:
            return
        ad = self.adapters.get('sj')
        if not ad or not ad.alive():
            return
        names = []
        for g in hs:
            t2 = str(g.get('title') or '')
            if t2 and t2 not in names:
                names.append(t2)
        done_names = 0
        for nm in names[:3]:
            try:
                res = ad.search(nm, '1') or []
            except Exception:
                continue
            hit = None
            for v in res[:3]:
                if _norm_title(v.get('vod_name')) == _norm_title(nm):
                    hit = v
                    break
            if not hit:
                continue
            d = self._safe_detail(ad, str(hit.get('vod_id')))
            if not d:
                continue
            self._append_groups(groups, 'sj', d, nm, 1)
            done_names += 1
        try:
            groups_ok = len(groups)
        except Exception:
            groups_ok = 0

    def _series_add(self, groups, bname, key, ad, kind=None):
        """长篇动漫按“篇名”分季时的补全：把同系列各篇按顺序表抓进来，供全季连播拼一条。

        - 只在顺序表（内置 SERIES_PARTS / ext series_order）命中的系列上生效；
        - 多源一起搜（影探/搜剧/新云/星光），按 SRC_ORDER 优先取每个篇的最佳源；
        - 强排除真人版/剧版/短剧版/电影版，避免和真人剧、短剧、电影串片；
        - 默认只收表里有的篇名，未知篇名不掺（ext series_extra=1 才放开）。
        """
        table = _series_order_table(getattr(self, 'opt', {}) or {})
        info = series_part(bname, table, kind)
        if not info:
            return
        base, part, idx = info
        # 打开的是真人版/剧版/短剧版/电影版时，不并入动漫篇，避免串片
        if any(w in str(bname) for w in (u'真人', u'剧版', u'电视剧', u'短剧', u'电影')):
            return
        plen0 = len((table.get(base) or {}).get('parts') or [])
        if idx > plen0:
            return      # 番外/外传/衍生篇：不往正传系列里拼
        for g in groups:
            if g.get('src') == key:
                if not g.get('part'):
                    g['part'] = part
                if idx > 0:
                    g['season'] = idx      # 本条就是表中第 N 篇：季号对齐，避免和第1季抢位
        # 源已把整部按顺序合成一条大合集（如影探凡人修仙传 202 集）：不再四处搜篇，直接走合集
        if any(len(g.get('eps') or []) >= 60 for g in groups):
            return
        have = set(g.get('part') for g in groups if g.get('part'))
        partlen = {}
        meta0 = table.get(base) or {}
        if isinstance(meta0, dict):
            partlen = dict((pn, i + 1) for i, pn in enumerate(meta0.get('parts') or []))
        try:
            for it in (_scache_load().get(base) or []):
                pn = it.get('part')
                eps = it.get('eps') or []
                if not pn or pn in have or len(eps) < 1:
                    continue
                if isinstance(meta0, dict) and meta0.get('type') in ('tv', 'anime') and len(eps) < 3:
                    continue
                groups.append({'src': it.get('src') or 'sj', 'flag': it.get('flag') or 's',
                               'provider': it.get('provider') or '', 'season': partlen.get(pn, 1),
                               'part': pn, 'q': {}, 'eps': [(str(a), str(b)) for a, b in eps]})
                have.add(pn)
        except Exception:
            pass
        allow_extra = str(self.opt.get('series_extra') or '0') == '1'
        bad = (u'真人', u'剧版', u'电视剧', u'短剧', u'电影', u'动画电影', u'舞台剧', u'广播剧')

        def pick(nm):
            inf = series_part(nm, table, kind)
            if not inf or inf[0] != base:
                return None
            tail = inf[1]
            if any(w in str(nm) for w in bad) and not any(_norm_title(p) in _norm_title(nm) for p in table[base]):
                return None
            meta = table.get(base) or {}
            plen = len(meta.get('parts') or []) if isinstance(meta, dict) else len(meta or [])
            if inf[2] > plen and not allow_extra:
                return None
            return inf

        tasks, want = [], {}
        for a in [self.adapters.get(k) for k in SRC_ORDER]:
            if not a or not a.alive():
                continue
            tasks.append((a.search, (base, 1), a.key))
        done = self._parallel(tasks, min(8.0, float(self.opt.get('wp_timeout') or 8)))
        for k, res in done:
            for v in (res or [])[:20]:
                nm = v.get('vod_name') or ''
                inf = pick(nm)
                if not inf:
                    continue
                pn = inf[1]
                sid = str(v.get('vod_id') or '')
                if not sid or pn in have:
                    continue
                lst = want.setdefault(pn, [])
                if len(lst) >= 3 or any(x[1] == sid for x in lst):
                    continue
                lst.append((inf[2], sid, k))
        if not want:
            return
        a_map = self.adapters

        def one(a3, sid):
            return self._safe_detail(a3, sid) if a3 else None

        items = [(pn, idx2, sid, kk) for pn, lst in want.items() for (idx2, sid, kk) in lst]
        tasks2 = [(one, (a_map.get(kk), sid), (pn, idx2, kk, sid)) for (pn, idx2, sid, kk) in items[:16]]
        done2 = self._parallel(tasks2, min(14.0, float(self.opt.get('detail_timeout') or 18) / 1.2))
        ty0 = (table.get(base) or {}).get('type') if isinstance(table.get(base), dict) else None
        best = {}
        for key2, det in done2:
            if not key2 or not det or not isinstance(det, dict):
                continue
            pn, idx2, kk = key2[0], key2[1], key2[2]
            total = max([len(x.split('#')) for x in str(det.get('vod_play_url') or '').split('$$$')] or [0])
            if ty0 == 'movie':
                if pn not in best:
                    best[pn] = (total, idx2, kk, det)
                continue
            # 剧集/动漫：同名常有“电影版 1 集”和“剧版 20 集”，取集数最多的那条
            if total < 3:
                continue
            if pn not in best or total > best[pn][0]:
                best[pn] = (total, idx2, kk, det)
        for pn, (total, idx2, kk, det) in best.items():
            self._append_groups(groups, kk, det, base, idx2, force=idx2, part=pn)
        try:
            sc = _scache_load()
            pack = {}
            for g in groups:
                pn = g.get('part')
                if not pn or not pn.startswith(u'') or len(g.get('eps') or []) < 1:
                    continue
                if pn in pack:
                    continue
                pack[pn] = {'src': g.get('src'), 'flag': g.get('flag'), 'provider': g.get('provider'),
                            'part': pn, 'eps': [[a, b] for a, b in (g.get('eps') or [])]}
            if len(pack) >= 2:
                sc[base] = list(pack.values())
                _scache_save()
        except Exception:
            pass

    def _season_candidates(self, key, raw, bname, name, base, ad):
        """同源兄弟季 + 影探/搜剧跨源同名条目（其它源优先占位，避免同源刷屏）。"""
        cap = 8
        out, seen = [], set([(key, raw)])
        if key == 'sj':
            try:
                for no, sid, _t in list(ad.seasons(raw))[:6]:
                    if (key, sid) not in seen:
                        seen.add((key, sid))
                        out.append((key, sid, ad, no))
            except Exception:
                pass
        if key == 'hg':
            # 红果是自有短剧/剧集体系，只在红果内部补季，不跨源借线
            look = [key]
        elif key == 'xy':
            # 新云常被镜像站分季收录，本源季数不全时借影探/搜剧补季
            look = [key] + [k for k in ('sj', 'yt') if k != key]
        elif key == 'yt':
            # 影探：本源优先；另借一条“搜剧严格同名”的线路（影探 4K 云链常死）
            look = [key]
        else:
            others = [k for k in ('yt', 'sj') if k != key]
            look = others + [key]
        tasks = []
        for k in look:
            a = self.adapters.get(k)
            if a and a.alive():
                tasks.append((a.search, (bname, 1), k))
        done = self._parallel(tasks, 4.0)
        resmap = dict(done)
        if key == 'yt' and not str((base or {}).get('vod_play_from') or '').strip():
            # 只有影探这次完全没抓到线路时才去借搜剧，避免每次详情都多打一轮搜索+详情（拖慢 2~3s）
            a2 = self.adapters.get('sj')
            if a2 and a2.alive():
                try:
                    sres = a2.search(bname, '1') or []
                except Exception:
                    sres = []
                for v in sres:
                    if _norm_title(v.get('vod_name')) != _norm_title(bname):
                        continue
                    sid = str(v.get('vod_id') or '')
                    if not sid:
                        break
                    if ('sj', sid) not in seen:
                        seen.add(('sj', sid))
                        out.append(('sj', sid, a2, None))
                    try:
                        for no, sid2, _t in list(a2.seasons(sid))[:2]:
                            if ('sj', sid2) not in seen and len(out) < cap:
                                seen.add(('sj', sid2))
                                out.append(('sj', sid2, a2, no))
                    except Exception:
                        pass
                    break
        for k in look:
            res = resmap.get(k)
            a = self.adapters.get(k)
            if not a or not res:
                continue
            quota = len(out) + (4 if k != key else cap)
            for v in (res or [])[:12]:
                nm = v.get('vod_name') or ''
                bn2, sn2, _ = split_season(nm)
                if not title_match(bn2, bname):
                    continue
                if (k, v['vod_id']) in seen:
                    continue
                seen.add((k, v['vod_id']))
                out.append((k, str(v['vod_id']), a, None))
                if k == 'sj':
                    try:
                        for no, sid, _t in list(a.seasons(str(v['vod_id']))) [:3]:
                            if (k, sid) not in seen and len(out) < cap:
                                seen.add((k, sid))
                                out.append((k, sid, a, no))
                    except Exception:
                        pass
                if len(out) >= min(quota, cap):
                    break
            if len(out) >= cap:
                break
        return out

    def _hg_gap_seasons(self, groups, bname, maxn=2):
        """红果偶尔漏一季（如只有第1、3、4季），用基名挂牌搜索把缺的季补回来。"""
        a = self.adapters.get('hg')
        if not a or not bname:
            return
        hs = [g for g in groups if g.get('src') == 'hg']
        nos = set(int(g.get('season') or 1) for g in hs)
        if not nos:
            return
        mx = max(nos)
        miss = [n for n in range(1, mx + 1) if n not in nos][:max(1, maxn)]
        if not miss:
            return
        qb = re.sub(u'（合集）|\\(合集\\)|合集', '', bname).strip() or bname
        try:
            res = a.search(qb, 1) or []
        except Exception:
            res = []
        def _same(b2):
            c1 = re.sub(u'[：:\\s·]', '', b2 or '')
            c2 = re.sub(u'[：:\\s·]', '', qb or '')
            return c1 == c2 or title_match(b2, qb) or title_match(b2, bname)

        picks = {}
        for v in res:
            b2, s2, ok2 = split_season(v.get('vod_name') or '')
            if ok2 and s2 in miss and _same(b2):
                picks.setdefault(s2, str(v.get('vod_id') or ''))
        # 还差的季：直接按「基名 第N季」再搜一次（红果有些季的标题只在这种搜索里露出）
        short = re.split(u'[：:（(]', qb)[0].strip()
        for n in [x for x in miss if x not in picks]:
            got = False
            for q2 in ('%s 第%s季' % (qb, cn_season(n)),
                       '%s 第%s季' % (short, cn_season(n)) if len(short) >= 2 else ''):
                if not q2 or got:
                    continue
                try:
                    res2 = a.search(q2, 1) or []
                except Exception:
                    res2 = []
                for v in res2:
                    b2, s2, ok2 = split_season(v.get('vod_name') or '')
                    if ok2 and s2 == n and (_same(b2) or short in re.sub(u'[：:\\s]', '', b2 or '')):
                        picks[n] = str(v.get('vod_id') or '')
                        got = True
                        break
        if not picks:
            return
        tasks = [(self._safe_detail, (a, r2), (n, r2)) for n, r2 in picks.items()]
        done = self._parallel(tasks, max(14.0, float(self.opt['wp_timeout'])))
        for (n, _r), d2 in done:
            if not d2 or not str(d2.get('vod_play_from') or '').strip():
                continue
            self._append_groups(groups, 'hg', d2, bname, n, force=n)
            for g in groups:
                if g.get('src') == 'hg' and int(g.get('season') or 0) == int(n):
                    t0 = re.sub(u'第[0-9一二三四五六七八九十]{1,3}季$', '',
                                str(g.get('title') or '')).strip()
                    t0 = re.sub(u'（合集）|\\(合集\\)', '', t0).strip()
                    g['title'] = t0 or re.sub(u'（合集）|\\(合集\\)', '', bname).strip()

    def _append_groups(self, groups, key, det, bname, dflt_season, force=None, part=None):
        froms = str(det.get('vod_play_from') or '').split('$$$')
        urls = str(det.get('vod_play_url') or '').split('$$$')
        name = det.get('vod_name') or ''
        if force:
            dflt_season = int(force)
        for i, flag in enumerate(froms):
            if i >= len(urls) or not str(flag).strip():
                continue
            body = urls[i]
            if not body:
                continue
            sn = dflt_season
            m = re.search(r'第\s*([0-9]{1,3}|[一二三四五六七八九十]{1,3})\s*季', str(flag))
            if m:
                sn = _cn_int(m.group(1)) or dflt_season
            if u'全季连播' in str(flag):
                continue
            eps = []
            for cell in str(body).split('#'):
                if '$' in cell:
                    t, pid = cell.split('$', 1)
                else:
                    t, pid = '', cell
                if str(pid).strip() and str(pid).strip() != 'none':
                    eps.append((str(t).strip() or ('第%d集' % (len(eps) + 1)), str(pid).strip()))
            if not eps:
                continue

            def add(season_no, cells, prov):
                same = [g for g in groups if g['src'] == key and g['provider'] == prov
                        and g['season'] == int(season_no)]
                prov2 = '%s%d' % (prov if prov != '默认' else '线路', len(same) + 1) if same else prov
                groups.append({'src': key, 'flag': str(flag).strip(), 'provider': prov2,
                               'season': int(season_no or 1), 'eps': cells, 'title': name,
                               'part': part, 'q': None, 'reason': ''})

            prov = slim_provider(flag)
            if key == 'hg':
                # 红果线路名已是「红果-画质-第N季《剧名》」，只取画质，避免外面再套一层
                m2 = re.search(u'红果-([^-《]+)[-《]', str(flag))
                if m2:
                    prov = m2.group(1).strip()
            if prov == u'新云帧享':
                prov = u'帧享'
            # 一条线路里塞了多季（如影探 43 集跨 S01-S05）：按集标题的 SxxE / 第N季 切开
            epmap = {}
            matched = 0
            for t, p2 in eps:
                no = ep_season(t)
                if no:
                    matched += 1
                    epmap.setdefault(no, []).append((t, p2))
            if len(epmap) >= 2 and matched >= max(2, int(len(eps) * 0.8)):
                for no in sorted(epmap):
                    add(no, epmap[no], prov)
                continue
            add(sn or 1, eps, prov)

    @staticmethod
    def _dedupe_groups(groups):
        out, seen = [], {}
        for g in groups:
            k = (g['src'], g['provider'], g['season'], len(g['eps']), g['eps'][0][1][:24])
            if k in seen:
                if len(g['eps']) > len(out[seen[k]]['eps']):
                    out[seen[k]] = g
                continue
            seen[k] = len(out)
            out.append(g)
        return out

    def _probe_groups(self, groups):
        mode = str(self.opt['probe'])
        if mode == '0' or not groups:
            return
        # 详情先返回，探测放后台：用户点播放时若已探完就命中缓存，没探完也不额外等待
        if str(self.opt.get('probe_async') or '1') == '1' and not getattr(self, '_probe_in_bg', False):
            def _bg():
                self._probe_in_bg = True
                try:
                    self._probe_groups(groups)
                except Exception:
                    pass
                finally:
                    self._probe_in_bg = False
            try:
                threading.Thread(target=_bg, daemon=True).start()
                return
            except Exception:
                pass
        try:
            budget = float(self.opt['probe_budget'])
        except Exception:
            budget = 5.0
        buckets = {}
        for g in groups:
            buckets.setdefault(g['season'], []).append(g)

        if mode != '2':
            # 快速模式（默认）：不解析文件头，每季只按名字提示排序，实测确认首选线路能出地址。
            # 季数很多（如 13 季）时跳过校验，直接返回，靠播放时的回落兜底——这是秒开的关键。
            try:
                max_solo = int(self.opt.get('solo_check_max') or 4)
            except Exception:
                max_solo = 4
            if len(buckets) > max_solo:
                return
            picks = []
            for sn in sorted(buckets):
                sg = sorted(buckets[sn], key=lambda g: (0 if g.get('src') == 'yt' else 1,
                                                        -self._hint_score(g), -len(g['eps'])))
                if not sg:
                    continue
                if sg[0].get('src') in ('xy', 'hg'):
                    continue      # 这两个源直链稳定、播放自带回落，首屏不再花 1–2s 校验
                picks.append((sg, 0))

            def light(pick):
                sg, i = pick
                g = sg[i]
                ad = self.adapters.get(g['src'])
                if not ad:
                    return g, 'no-adapter'
                try:
                    res = ad.play(g['flag'], g['eps'][0][1]) or {}
                    url = str(res.get('url') or '')
                    if url:
                        g['url0'] = url
                        g['url0_ts'] = time.time()
                        g['header0'] = res.get('header') or {}
                        try:
                            info = probe_quick(url, g['flag'] + ' ' + g['eps'][0][0], res.get('header'))
                            if info:
                                g['q'] = info
                        except Exception:
                            pass
                        return g, ''
                except Exception as e:
                    return g, type(e).__name__
                return g, 'play-empty'

            done = self._parallel([(light, (p,), p[0][0]['season']) for p in picks],
                                  min(budget, float(self.opt.get('light_budget') or 1.5)))
            bad = []
            for _tag, res in done:
                if not res:
                    continue
                g, why = res
                if why:
                    g['reason'] = why
                    bad.append(g['season'])
            # 首选失败：同季换下一条各试一次（最多 2 条）
            retry = [(buckets[sn], 1) for sn in bad
                     if len(buckets[sn]) > 1]
            if retry:
                done2 = self._parallel([(light, (p,), p[0][1]['season']) for p in retry], 1.5)
                for _tag, res in done2:
                    if res and not res[1]:
                        res[0].pop('reason', None)
            return

        # 深度模式：解析文件头拿真实 4K/HDR/声道
        #   probe=2 每季只探“名字提示最好”的那一条（够出标签，又比全排快）
        #   probe=3 每季最多三条全排（最准，最慢）
        try:
            pmax = int(self.opt['probe_max'])
        except Exception:
            pmax = 9
        solo, per = [], []
        for sn in sorted(buckets):
            sg = sorted(buckets[sn], key=lambda g: (self._hint_score(g), len(g['eps'])), reverse=True)
            yts = [g2 for g2 in sg if g2.get('src') == 'yt']
            ots = [g2 for g2 in sg if g2.get('src') != 'yt']
            # 影探线路优先探测（按标签分排序，最多 3 条），非影探只留标签最高一条做对照
            picks2 = yts[:3] + ([ots[0]] if ots else [])
            if len(sg) == 1 or mode == '2':
                for g2 in picks2:
                    solo.append(g2)
                continue
            per.append((yts[:3] + ots[:2])[:5])
        cands = []
        if mode != '2':
            while len(cands) < pmax and any(per):
                for b in per:
                    if b and len(cands) < pmax:
                        cands.append(b.pop(0))

        def one(g):
            ad = self.adapters.get(g['src'])
            if not ad:
                return g, None, 'no-adapter'
            if _play_busy(self):
                return g, None, ''
            why = ''
            for attempt in (0, 1):
                try:
                    res = ad.play(g['flag'], g['eps'][0][1]) or {}
                    url = str(res.get('url') or '')
                    if not url:
                        why = 'play-empty'
                        continue
                    # 先落 url0 再去取样：4MB 文件头/速度探测很慢，不能挡住用户直接点播
                    g['url0'] = url
                    g['url0_ts'] = time.time()
                    g['header0'] = res.get('header') or {}
                    if _play_busy(self):
                        return g, None, ''
                    info = self._fast_url_label(url) or self._probe_url_cached(url, res.get('header'), g)
                    if (info and _q_is_4k(info.get('label'))) or _q_is_4k(g.get('flag')):
                        try:
                            g['mbps'] = speed_mbps(url, res.get('header'))
                        except Exception:
                            g['mbps'] = 0
                    if info:
                        return g, info, ''
                    why = 'probe-empty'
                except Exception as e:
                    why = type(e).__name__
            return g, None, why

        def light(g):
            ad = self.adapters.get(g['src'])
            if not ad:
                return g, None, 'no-adapter'
            try:
                res = ad.play(g['flag'], g['eps'][0][1]) or {}
                url = str(res.get('url') or '')
                if url:
                    g['url0'] = url
                    g['url0_ts'] = time.time()
                    g['header0'] = res.get('header') or {}
                    return g, None, ''
            except Exception as e:
                return g, None, type(e).__name__
            return g, None, 'play-empty'

        # 候选线与单季线一次并发探完（原来是两批串行，详情会白等一个 budget）
        done = self._parallel([(one, (g,), id(g)) for g in cands + solo], budget)
        for _tag, res in done:
            if not res:
                continue
            g, info, why = res
            if info:
                g['q'] = info
            else:
                g['reason'] = why
                g['q'] = {'score': 0, 'tags': [], 'label': ''}
        # 后台探测的结果不会回写 _groups 快照，另存一份给播放时的降档判断用
        for g in groups:
            if g.get('q'):
                self._memo_q(g)

    def _hint_score(self, g):
        f = (g['flag'] + ' ' + g['provider']).upper()
        s = 0
        if '4K' in f or '2160' in f:
            s += 40
        if 'HDR' in f or '杜比' in f or 'DV' in f:
            s += 20
        if '1080' in f:
            s += 10
        if '蓝光' in f or '原画' in f or 'REMUX' in f:
            # 红果的「蓝光」就是 2160：按 4K 权重排，别让它掉到 1080 后面
            s += 40 if str(g.get('src') or '') == 'hg' else 15
        if 'DTS' in f or 'ATMOS' in f or '全景声' in f or 'TRUEHD' in f:
            s += 10
        if '字幕' in f or '中字' in f or 'SUBTITLE' in f or '简繁' in f:
            s += 5
        return s

    @staticmethod
    def _fast_url_label(url):
        """红果自带代理地址里直接写了清晰度（q=1080/720…），不用再拉文件头。"""
        try:
            u = str(url or '')
            if 'hg.mp4' in u or '127.0.0.1:10010' in u:
                m = re.search(r'[?&]q=([0-9]{3,4})', u)
                if m:
                    h = int(m.group(1))
                    if h >= 2160:
                        return {'score': 3400, 'tags': ['4K'], 'label': '4K'}
                    if h >= 1080:
                        return {'score': 1200, 'tags': ['1080P'], 'label': '1080P'}
                    if h >= 720:
                        return {'score': 800, 'tags': ['720P'], 'label': '720P'}
                    return {'score': 600, 'tags': ['%dP' % h], 'label': '%dP' % h}
        except Exception:
            pass
        return None

    def _probe_url_cached(self, url, header, g):
        now = time.time()
        hit = self._probe_cache.get(url)
        if hit and now < hit[0]:
            return hit[1]
        info = probe_item(url, g['flag'] + ' ' + g['eps'][0][0], header)
        if len(self._probe_cache) > 3000:
            self._probe_cache.clear()
        self._probe_cache[url] = (now + 6 * 3600, info)
        return info

    def _arrange(self, groups, bname, entry=0):
        by_season = {}
        for g in groups:
            by_season.setdefault(g['season'], []).append(g)
        visible, pool = [], []
        for sn in sorted(by_season):
            sg = by_season[sn]
            best = self._choose_one(sg)
            if best:
                visible.append(best)
            pool += [g for g in sg if g is not best]
        try:
            hcap = int(self.opt.get('hidden_groups') or 8)
        except Exception:
            hcap = 8
        chain = self._build_chain(visible, bname)
        if chain and entry and int(entry) > 1:
            eps = chain.get('eps') or []
            idx = 0
            for i2, e2 in enumerate(eps):
                lb = str(e2[0] or '')
                if lb.startswith(u'第%d季-' % int(entry)) or lb.startswith(u'第%s季-' % _cn_num(int(entry))):
                    idx = i2
                    break
                try:
                    if len(e2) > 4 and int(e2[4] or 0) >= int(entry):
                        idx = i2
                        break
                except Exception:
                    pass
            mode = str(self.opt.get('chain_mode') or 'all')
            if 0 < idx < len(eps):
                if mode == 'all':
                    # 全量正序：始终从第一季第1集排到最后一季，不做任何旋转/截断
                    chain['note'] = ''
                else:
                    # 只保留“从入口季到最终季”的正序，不再回卷到前面的季
                    chain['eps'] = eps[idx:]
                    chain['note'] = u'从第%d季起' % int(entry)
        return visible, pool[:hcap], chain

    def _choose_one(self, sg):
        """每季只留一条：先实测确认能播，再按画质、集数完整度排序。"""
        def score(g):
            return int((g.get('q') or {}).get('score', 0) or 0)
        def tier(g):
            sc = score(g)
            if sc >= 2900:
                return 0
            if sc >= 1000:
                return 1
            if sc > 0:
                return 2
            if not g.get('reason'):
                return 3
            return 4
        try:
            min4k = float(self.opt.get('min_4k_mbps') or 2.2)
        except Exception:
            min4k = 2.2
        maxlen = max([len(g.get('eps') or []) for g in sg] or [0])

        def big(g):
            n = len(g.get('eps') or [])
            return maxlen >= 60 and n >= max(60, int(maxlen * 0.8))

        # 短剧红果优先：同季有红果线路且集数像短剧（≥40 集），直接选集数最多的红果
        hgk = [g for g in sg if g.get('src') == 'hg' and len(g.get('eps') or []) >= 40]
        if hgk:
            return max(hgk, key=lambda g: len(g.get('eps') or []))

        # 影探 4K 置顶：有 4K 标志的影探线路不再和别家比速度（字幕/音轨标签已在线路名里）
        if str(self.opt.get('yt4k_first') or '1') == '1':
            # 只认已经实测能播的 4K 线（url0 有值或探测通过），避免一上来就提示线路失效
            ytk = [g for g in sg if g.get('src') == 'yt'
                   and (score(g) >= 2900 or '4K' in str(g.get('flag') or '').upper()
                        or '2160' in str(g.get('flag') or '')
                        or '原画' in str(g.get('flag') or ''))
                   and (g.get('url0') or (g.get('q') or {}).get('ok')
                        or str(self.opt.get('probe_async') or '1') == '1')]
            if ytk:
                return max(ytk, key=lambda g: (int(g.get('q2_score') or 0)
                                               if False else 0, float(g.get('mbps') or 0)))
        auto = str(self.opt.get('auto_quality') or '1') == '1'
        if auto:
            best4k = None
            alt = None
            for g in sg:
                mb = float(g.get('mbps') or 0)
                is4k = score(g) >= 2900
                if is4k:
                    if best4k is None or mb > float(best4k.get('mbps') or 0):
                        best4k = g
                elif mb >= 1.0:
                    if alt is None or mb > float(alt.get('mbps') or 0):
                        alt = g
            if best4k and alt is not None and float(best4k.get('mbps') or 0) < min4k:
                return alt
        return sorted(sg, key=lambda g: (0 if big(g) else 1, tier(g), -score(g),
                                         -float(g.get('mbps') or 0), len(g['eps']),
                                         self._hint_score(g)))[0]

    @staticmethod
    def _pick_diverse(items, n):
        buckets = {}
        for g in items:
            buckets.setdefault(g['src'], []).append(g)
        out = []
        while len(out) < n and any(buckets.values()):
            for k in list(buckets):
                if buckets[k] and len(out) < n:
                    out.append(buckets[k].pop(0))
        return out

    def _auto_bounds(self, table, bname, total):
        """没有手工 bounds 时，去各源按“基础名+篇名”抓每篇集数，按比例对齐到总集数。
        抓不到足够篇数就不猜（返回空，保持顺序编号），结果写缓存避免每次重算。
        """
        info = series_part(bname, table)
        if not info:
            return []
        base = info[0]
        parts = (table.get(base) or {}).get('parts') or []
        if len(parts) < 2 or total < 60:
            return []
        cache = _bounds_load()
        old = cache.get(base)
        if old and abs(sum(old) - total) <= max(6, int(total * 0.12)):
            return old

        cands = {}
        for k in ('sj', 'yt', 'xy'):
            a = self.adapters.get(k)
            if not a or not a.alive():
                continue
            try:
                res = a.search(base, '1') or []
            except Exception:
                continue
            for v in (res or [])[:24]:
                inf = series_part(v.get('vod_name') or '', table)
                if not inf or inf[0] != base or inf[1] not in parts:
                    continue
                sid = str(v.get('vod_id') or '')
                if sid and inf[1] not in cands:
                    cands[inf[1]] = (k, sid)

        def grab(k, sid):
            a = self.adapters.get(k)
            d = self._safe_detail(a, sid) if a else None
            if not d:
                return 0
            return max([len(x.split('#')) for x in str(d.get('vod_play_url') or '').split('$$$')] or [0])

        tasks = [(grab, (kk, sid), p) for p, (kk, sid) in cands.items()]
        done = self._parallel(tasks, min(10.0, float(self.opt.get('detail_timeout') or 18) / 2))
        found = {}
        for p, n in done:
            if n:
                found[p] = max(found.get(p, 0), int(n))
        if len(found) < max(3, int(len(parts) * 0.8)):
            return []
        src_sum = sum(found.values())
        if not src_sum:
            return []
        ratio = float(total) / src_sum
        if ratio < 0.75 or ratio > 1.35:
            return []
        bounds = [max(1, int(round(found.get(p, 0) * ratio))) for p in parts]
        diff = total - sum(bounds)
        if diff:
            bounds[-1] = max(1, bounds[-1] + diff)
        if sum(bounds) != total:
            return []
        cache[base] = bounds
        _bounds_save()
        return bounds

    def _build_chain(self, groups, bname):
        seasons = sorted(set(g['season'] for g in groups))
        if len(seasons) < 2:
            # 系列表命中的“整部合集”（如凡人修仙传 202 集）：源顺序即正序，直接给一张全季连播
            if series_part(bname, _series_order_table(getattr(self, 'opt', {}) or {})):
                big = sorted([g for g in groups if len(g.get('eps') or []) >= 60],
                             key=lambda g: -len(g['eps']))
                if big:
                    g = big[0]
                    table = _series_order_table(getattr(self, 'opt', {}) or {})
                    parts, bounds = _series_parts_bounds(table, bname)
                    if not bounds and str(self.opt.get('series_auto') or '1') == '1':
                        try:
                            bounds = self._auto_bounds(table, bname, len(g['eps']))
                        except Exception:
                            bounds = []
                    # 源站常把同一部集重复列两遍（403=201+202），按集号去重
                    seen_no, seen_tok, uniq = set(), set(), []
                    for (t, pid) in g['eps']:
                        m = re.search(r'(\d{1,4})', str(t) or '')
                        no = int(m.group(1)) if m else None
                        if no is not None and no in seen_no:
                            continue
                        if str(pid) in seen_tok:
                            continue
                        if no is not None:
                            seen_no.add(no)
                        seen_tok.add(str(pid))
                        uniq.append((t, pid))
                    g = dict(g, eps=uniq)
                    eps = []
                    acc, pi = 0, 0
                    for i, (t, pid) in enumerate(g['eps']):
                        local, pname = i + 1, None
                        while bounds and pi < len(bounds) and i >= acc + int(bounds[pi]):
                            acc += int(bounds[pi])
                            pi += 1
                        if bounds and pi < len(bounds) and pi < len(parts):
                            pname, local = parts[pi], i - acc + 1
                            pname = u'第%s季-%s' % (_cn_num(pi + 1), parts[pi])
                        elif bounds and parts and pi >= len(bounds):
                            pname, local = parts[-1], i - (sum(int(x) for x in bounds) - int(bounds[-1])) + 1
                            pname = u'第%s季-%s' % (_cn_num(len(parts)), parts[-1])
                        eps.append([_chain_ep_label(t, 1, local, pname, num=local,
                                                     prefix=('' if not pname else None)),
                                    g['src'], g['flag'], pid, 1, i])
                    return {'src': 'chain', 'flag': '全季连播', 'provider': '全季连播',
                            'season': 0, 'eps': eps, 'title': bname}
            return None
        chosen = []
        for sn in seasons:
            cand = [g for g in groups if g['season'] == sn]
            if not cand:
                continue
            chosen.append(sorted(cand, key=lambda g: -(int((g.get('q') or {}).get('score', 0) or 0)))[0])
        if len(chosen) < 2:
            return None
        try:
            _ty = (_series_order_table(getattr(self, 'opt', {}) or {}).get(bname) or {}).get('type')
        except Exception:
            _ty = None
        eps = []
        for g in chosen:
            pn = g.get('part')
            if pn:
                pn = u'第%s季-%s' % (_cn_num(g['season']), pn)
            gl = (g['eps'] or [])[:1] if _ty == 'movie' else g['eps']
            for i, (t, pid) in enumerate(gl):
                eps.append([_chain_ep_label(t, g['season'], i + 1, pn, num=i + 1),
                            g['src'], g['flag'], pid, g['season'], i])
        return {'src': 'chain', 'flag': '全季连播', 'provider': '全季连播',
                'season': 0, 'eps': eps, 'title': bname}

    def _pack_groups(self, visible, pool, chain, bname=''):
        out = []
        if chain:
            out.append({'src': 'chain', 'flag': '全季连播', 'provider': '全季连播',
                        'season': 0, 'chain': True, 'note': chain.get('note') or '',
                        'base': bname, 'vkey': chain.get('vkey') or '',
                        'eps': [[e[0], e[1], e[2], e[3]] + list(e[4:]) for e in chain['eps']],
                        'n': len(chain['eps'])})
        for g in visible:
            out.append({'src': g['src'], 'flag': g['flag'], 'provider': g['provider'],
                        'season': g['season'], 'part': g.get('part'), 'base': bname,
                        'title': g.get('title') or '',
                        'eps': [[t, p] for t, p in g['eps']],
                        'q': (g.get('q') or {}).get('label', ''),
                        'mbps': g.get('mbps') or 0,
                        'url0': g.get('url0') or '', 'url0_ts': g.get('url0_ts') or 0,
                        'header0': g.get('header0') or {}})
        return out

    @staticmethod
    def _pack_pool(pool):
        out = []
        for g in pool:
            out.append({'src': g['src'], 'flag': g['flag'], 'provider': g['provider'],
                        'season': g['season'], 'eps': [[t, p] for t, p in g['eps']],
                        'q': (g.get('q') or {}).get('label', ''),
                        'mbps': g.get('mbps') or 0})
        return out

    def _emit(self, packed, vidkey):
        out = []
        base = (self._groups.get(vidkey) or {}).get('base') or ''
        try:
            _tbl = _series_order_table(getattr(self, 'opt', {}) or {})
        except Exception:
            _tbl = {}
        try:
            _ent = int(((self._groups.get(vidkey) or {}).get('entry')) or 0)
        except Exception:
            _ent = 0
        order = list(range(len(packed)))
        if _ent > 1:
            def _rank(i):
                g0 = packed[i]
                if not g0.get('chain') and int(g0.get('season') or 0) == _ent:
                    return 0
                if g0.get('chain'):
                    return 1
                return 2 + int(g0.get('season') or 0)
            order = sorted(order, key=_rank)
        for gi in order:
            g = packed[gi]
            season = cn_season(g.get('season') or 1)
            if g.get('chain'):
                label = u'全季连播 %d集' % (g.get('n') or len(g.get('eps') or []))
                if g.get('note'):
                    label += u'（%s）' % g['note']
                eps = [(e[0], 'agg|%s|%d|%d' % (vidkey, gi, ei))
                       for ei, e in enumerate(g.get('eps') or [])]
                out.append((label, eps))
                continue
            tbase = base
            try:
                inf = series_part(base, _tbl)
                if inf:
                    tbase = inf[0]
            except Exception:
                pass
            p0 = g.get('part')
            if p0 and p0 != u'正传':
                disp = u'%s·%s' % (tbase, p0)
                season_txt = season
            else:
                disp = tbase
                season_txt = season
            if g.get('src') == 'hg' and g.get('title'):
                # 红果多季详情标题带「（合集）」，线路名里换成本季真实剧名
                disp = str(g.get('title')).replace(u'（合集）', '').strip() or disp
            label = u'%s-%s-%s《%s》' % (SRC_NAME.get(g['src'], g['src']),
                                        g.get('provider') or u'默认', season_txt, disp)
            if g.get('q'):
                tag = str(g['q'])
                # 红果走源内本地代理，1MB 取样偏差大（常测出 0.3~0.5），不标速度免误判
                if g.get('mbps') and g.get('src') != 'hg' and 'MB/s' not in tag:
                    tag += u'·%.1fMB/s' % float(g['mbps'])
                label += u'[' + tag + u']'
            # 集名统一：季号用中文数字，集名统一「第N季-第M集」，和全季连播一致
            sn_no = int(g.get('season') or 1)
            sn_cn = u'第%s季' % _cn_num(sn_no)
            eps = []
            for ei, e in enumerate(g.get('eps') or []):
                eps.append((u'%s-%s' % (sn_cn, _ep_name_cn(e[0], ei + 1)),
                            'agg|%s|%d|%d' % (vidkey, gi, ei)))
            out.append((label, eps))
        return out


_CN_DIG = u'零一二三四五六七八九'


def _ep_name_cn(title, idx):
    """季线集名统一成「第M集」：剥掉源站前缀（第N季-/第N部-）、SxxExx、4K 尾巴。
    只影响显示层，播放标识不变。"""
    t = str(title or u'')
    t = re.sub(u'^第\\s*[0-9一二三四五六七八九十]{1,3}\\s*[季部]\\s*[-·—:：.、]\\s*', u'', t)
    m = re.match(u'^第\\s*([0-9]{1,3})\\s*集', t)
    if m:
        try:
            n = int(m.group(1))
            if n >= 1:
                return u'第%d集' % n
        except Exception:
            pass
    return u'第%d集' % (idx if idx else 1)


def _cn_num(n):
    """1->一, 10->十, 12->十二, 25->二十五"""
    try:
        n = int(n)
    except Exception:
        return str(n)
    if n <= 10:
        return u'十' if n == 10 else _CN_DIG[n]
    if n < 20:
        return u'十' + _CN_DIG[n - 10]
    if n < 100:
        t, d = divmod(n, 10)
        return _CN_DIG[t] + u'十' + (_CN_DIG[d] if d else u'')
    return str(n)


def _chain_ep_label(title, season, idx, part=None, num=None, prefix=None):
    """全季连播集名：统一以“第N集”收尾，壳子按末尾数字识别集号。
    - part 给了就用篇名做前缀（风起天南-第3集）
    - prefix 优先（如“第2季”）
    - 都没有就直接“第3集”
    """
    n = num
    if n is None:
        raw = str(title or '').strip()
        m = re.match(r'^第?\s*([0-9]{1,4})\s*集?$', raw)
        if m:
            n = int(m.group(1))
        else:
            m2 = re.search(r'S\d+E(\d+)', raw, re.I)
            if m2:
                n = int(m2.group(1))
            m3 = re.search(r'第\s*([0-9]{1,4})\s*集', raw)
            if m3:
                n = int(m3.group(1))
            if n is None:
                m4 = re.search(r'(\d{1,4})', raw)
                n = int(m4.group(1)) if m4 else (idx or 1)
    body = u'第%d集' % int(n)
    if prefix == '' and num is not None:
        return body
    pre = prefix or (part if part and part != u'正传' else None) or (u'第%s季' % _cn_num(int(season or 1)))
    return u'%s-%s' % (pre, body) if pre else body


def _chain_title(vidkey, store):
    try:
        return (store.get(vidkey) or {}).get('base') or u''
    except Exception:
        return u''


def _clean_cell(t):
    return re.sub(r'[$#]', ' ', str(t or '')).strip()


# =============================================================================
# 六、播放与回退
# =============================================================================
def _player(self, flag, pid, vipFlags=None):
    token = str(pid or '').strip()
    if token.startswith('agg|'):
        parts = token.split('|')
        if len(parts) < 3:
            return {'parse': 0, 'url': '', 'msg': 'bad token'}
        vidkey = parts[1]
        try:
            gi = int(parts[2] or 0)
            ei = int(parts[3] or 0) if len(parts) > 3 else 0
        except Exception:
            gi, ei = 0, 0
        payload = self._groups.get(vidkey)
        if not payload:
            return {'parse': 0, 'url': '', 'msg': '线路缓存已过期，请重新打开详情再播'}
        groups = payload.get('groups') or []
        if gi >= len(groups):
            return {'parse': 0, 'url': '', 'msg': '线路不存在'}
        g = groups[gi]
        pool = payload.get('pool') or []
        try:
            self._last_play = time.time()
        except Exception:
            pass

        def _ok(row, g2=None, ei2=0):
            # 交回结果的同时：记点播时间（让后台探测让路）+ 后台预取下一集
            try:
                if g2 is not None:
                    _prefetch_next(self, g2, ei2)
            except Exception:
                pass
            return row

        row = _play_group(self, g, ei)
        if row:
            try:
                _dn = _auto_1080(self, g, ei, groups, pool, row)
                if _dn:
                    return _ok(_dn[0], _dn[1], _dn[2])
            except Exception:
                pass
            if not _row_dead(self, row):
                return _ok(row, g, ei)
            print(u'自愈：首选线路地址已失效，自动换线路（%s）' % g.get('src'))
        # 4K 线路失效：同季隐藏线路按同一集号顶上
        if g.get('chain'):
            eps = g.get('eps') or []
            if eps:
                e = eps[min(ei, len(eps) - 1)]
                if len(e) >= 6:
                    for alt in groups:
                        if alt.get('chain') or alt.get('season') != e[4]:
                            continue
                        row = _play_group(self, alt, int(e[5]))
                        if row and not _row_dead(self, row):
                            return _ok(row, alt, int(e[5]))
        # 只在同一季内换线，避免“第3季失效却跳到第1/2季第1集”
        _sn = g.get('season')
        alts = [a for a in list(groups) + list(pool) if a is not g and not a.get('chain')
                and a.get('season') == _sn]
        # 换线路：每 4 条并发试，谁先出地址就用谁，避免一条一条串行等
        first_row = None
        if not alts:
            # 同季没有备用线，才退到“同名集数”的其它线路（按集名末位数字对齐）
            _t0 = ''
            try:
                _eps0 = g.get('eps') or []
                _t0 = str(_eps0[min(ei, len(_eps0) - 1)][0] or '') if _eps0 else ''
            except Exception:
                _t0 = ''
            alts = [a for a in list(groups) + list(pool) if a is not g and not a.get('chain')
                    and any(str(e[0] or '') == _t0 for e in (a.get('eps') or []))]
        for i in range(0, len(alts), 4):
            chunk = alts[i:i + 4]
            tasks = [((lambda x: lambda: _play_group(self, x, ei))(a), (), j)
                     for j, a in enumerate(chunk)]
            for _t, row in self._parallel(tasks, 4.0):
                if not row:
                    continue
                if first_row is None:
                    first_row = row
                if not _row_dead(self, row):
                    _g2 = chunk[_t] if isinstance(_t, int) and _t < len(chunk) else None
                    return _ok(row, _g2, ei)
        # 全部探活失败时不要直接报"无法播放"：退回最先解出的地址让播放器自己试，
        # 宁可偶发黑屏，也不要因为探活误判把整集挡掉。
        if first_row:
            return _ok(first_row)
        return {'parse': 0, 'url': '', 'msg': '该集所有线路都无法播放'}
    if token.startswith('http'):
        try:
            self._last_play = time.time()
        except Exception:
            pass
        return {'parse': 0, 'url': token, 'header': {}}
    return {'parse': 0, 'url': '', 'msg': '未知播放标识'}


def _q_is_4k(label):
    """线路画质标签是否 2160 档：红果写「原画」，部分源写 蓝光/4K/UHD。"""
    s = str(label or '').upper().replace(' ', '')
    raw = str(label or '')
    return (('4K' in s) or ('2160' in s) or ('UHD' in s)
            or ('蓝光' in raw) or ('原画' in raw))


def _quick_mbps(url, header, budget=0.6, cap=1024 * 1024):
    """播放前极短取样估带宽：最多花 ~0.6s、最多读 1MB，返回 MB/s（失败返回 0）。"""
    try:
        import requests as _rq
        t0 = time.time()
        r = _rq.get(url, headers=(header or {}), stream=True, timeout=max(1.0, budget + 1.0))
        got, t_first = 0, None
        for chunk in r.iter_content(65536):
            if not chunk:
                continue
            if t_first is None:
                t_first = time.time()      # 首字节之后才开始计速，TTFB 不计入带宽
            got += len(chunk)
            if got >= cap or time.time() - t0 >= budget:
                break
        try:
            r.close()
        except Exception:
            pass
        if not got or t_first is None:
            return 0.0
        dt = max(0.08, time.time() - t_first)
        return got / dt / 1048576.0
    except Exception:
        return 0.0


def _memo_q(self, g):
    """把某条线路的（画质标签, 实测速度）记进程内缓存：详情里的探测是后台跑的，
    _groups 里的快照可能来不及更新，播放时靠这份缓存判断要不要降档。"""
    try:
        c = getattr(self, '_q_cache', None)
        if c is None:
            c = {}
            self._q_cache = c
        if len(c) > 800:
            c.clear()
        q = g.get('q')
        lb = (q or {}).get('label') if isinstance(q, dict) else str(q or '')
        c[(g.get('src'), str(g.get('flag')))] = (str(lb or ''), float(g.get('mbps') or 0), time.time())
    except Exception:
        pass


def _auto_1080(self, g, ei, groups, pool, row4k=None):
    """带宽不足自动降 1080P。

    只有“本线是 4K + 同季确实存在 1080P 备用线”才启用；先找备选、再决定要不要测速，
    没有可降的线就完全不花时间。速度优先用详情探测的实测值，没有才临时取样 0.6s，
    结果按线路缓存，同一线路只测一次。
    返回 (row, 目标线路, 集序号) 或 None。
    """
    try:
        if str(self.opt.get('auto_1080') or '1').strip().lower() in ('0', 'off', 'no', 'false', ''):
            return None
    except Exception:
        pass
    if g.get('chain'):
        eps = g.get('eps') or []
        if not eps:
            return None
        try:
            e = eps[max(0, min(len(eps) - 1, int(ei)))]
            season = int(e[4]) if len(e) > 4 else 1
            ep_i = int(e[5]) if len(e) > 5 else int(ei)
        except Exception:
            return None
        base = None
        for a in (groups or []):
            if a.get('chain') or a.get('season') != season:
                continue
            if a.get('src') == e[1] and str(a.get('flag')) == str(e[2]):
                base = a
                break
        base = base or {}
        src, flag = e[1], e[2]
        is4k = _q_is_4k(base.get('q')) or _q_is_4k(flag)
        mbps = float(base.get('mbps') or 0)
    else:
        try:
            season = int(g.get('season') or 1)
            ep_i = int(ei)
        except Exception:
            return None
        src, flag = g.get('src'), g.get('flag')
        is4k = _q_is_4k(g.get('q')) or _q_is_4k(flag)
        mbps = float(g.get('mbps') or 0)
    if not is4k:
        return None
    # 先找同季 1080P 备选线；一条都没有就别花时间测速了
    cands = []
    for a in list(groups or []) + list(pool or []):
        if a is g or a.get('chain'):
            continue
        try:
            if int(a.get('season') or 0) != season:
                continue
        except Exception:
            continue
        if _q_is_4k(a.get('q')) or _q_is_4k(a.get('flag')):
            continue
        if len(a.get('eps') or []) <= ep_i:
            continue
        lb = str(a.get('q') or '')
        same = 0 if (a.get('src') == src and str(a.get('flag')) == str(flag)) else 1
        tier = 0 if ('1080' in lb or u'超清' in lb) else (1 if not lb else 2)
        cands.append((same, tier, -len(a.get('eps') or []), a))
    if not cands:
        return None
    cands.sort(key=lambda t: (t[0], t[1], t[2]))
    hit = (getattr(self, '_q_cache', None) or {}).get((src, str(flag)))
    if hit and mbps <= 0:
        mbps = float(hit[1] or 0)
    if mbps <= 0:
        # 没测过速：临时取样一次（只对“有 1080P 可降”的 4K 线，只测一次）
        try:
            row4k = row4k if row4k is not None else _play_group(self, g, ei)
        except Exception:
            row4k = None
        u = str((row4k or {}).get('url') or '')
        if u.startswith('http'):
            mbps = _quick_mbps(u, (row4k or {}).get('header'))
            try:
                c = getattr(self, '_q_cache', None)
                if c is None:
                    c = {}
                    self._q_cache = c
                if len(c) > 800:
                    c.clear()
                c[(src, str(flag))] = (u'4K', mbps, time.time())
            except Exception:
                pass
    if mbps <= 0:
        return None
    try:
        thr = float(self.opt.get('auto_1080_mbps') or 2.5)
    except Exception:
        thr = 2.5
    if mbps >= thr:
        return None
    tried = 0
    for _s, _t, _n, a in cands:
        if tried >= 2:
            break
        tried += 1
        try:
            row = _play_group(self, a, ep_i)
        except Exception:
            row = None
        if row and not _row_dead(self, row):
            try:
                _pk = (src, str(flag))
                _seen = getattr(self, '_auto1080_log', None)
                if _seen is None:
                    _seen = set()
                    self._auto1080_log = _seen
                if _pk not in _seen:
                    _seen.add(_pk)
                    print(u'带宽 %.1fMB/s < %.1fMB/s，自动降档：%s-%s' %
                          (mbps, thr, a.get('src'), a.get('flag')))
            except Exception:
                pass
            return (row, a, ep_i)
    return None


def _play_busy(self):
    """用户最近 45 秒内点过播放：后台探测/预取让路，别和视频抢带宽。"""
    try:
        return (time.time() - float(getattr(self, '_last_play', 0) or 0)) < 45.0
    except Exception:
        return False


def _prefetch_next(self, g, ei):
    """播放成功后，后台把同一线路的下一集也解析好：连看下一集几乎秒开。"""
    if str(self.opt.get('play_warm') or '1') != '1':
        return
    try:
        eps = g.get('eps') or []
        nxt = int(ei) + 1
        if nxt >= len(eps):
            # 本季最后一条：跨季接下一季第1集（连播链里找同 base 的单元），
            # 只预建一集，避免和连播预取重复打上游。
            if g.get('chain'):
                return
            _base = str(g.get('base') or '')
            if not _base:
                for _p0 in (getattr(self, '_groups', {}) or {}).values():
                    if any(_gg is g for _gg in (_p0.get('groups') or [])):
                        _base = str(_p0.get('base') or '')
                        break
            _sn = int(g.get('season') or 0) + 1
            if not _base or _sn < 2:
                return
            _cg, _ci = None, 0
            for _p in (getattr(self, '_groups', {}) or {}).values():
                if str(_p.get('base') or '') != _base:
                    continue
                for _gp in (_p.get('groups') or []):
                    if not _gp.get('chain') or str(_gp.get('src')) != 'chain':
                        continue
                    for _i, _c in enumerate(_gp.get('eps') or []):
                        _lb = str(_c[0] or '')
                        if (_lb.startswith(u'第%d季-第1集' % _sn)
                                or _lb.startswith(u'第%s季-第1集' % _cn_num(_sn))):
                            _cg, _ci = _gp, _i
                            break
                    if _cg is not None:
                        break
                if _cg is not None:
                    break
            if _cg is None:
                return
            g, nxt, eps = _cg, _ci, (_cg.get('eps') or [])
        cell = eps[nxt]
        pid2 = str(cell[3]) if (g.get('chain') and len(cell) > 3) else str(cell[1])
        ck = (g.get('src'), str(g.get('flag')), pid2)
        now0 = time.time()
        seen = getattr(self, '_prefetch', None)
        if seen is None:
            seen = {}
            self._prefetch = seen
        if now0 - float(seen.get(ck) or 0) < 30:
            return
        if len(seen) > 300:
            seen.clear()
        seen[ck] = now0
    except Exception:
        return

    def work():
        try:
            if not self._prefetch_sem.acquire(timeout=3):
                return
            try:
                _play_group(self, g, nxt)
            finally:
                try:
                    self._prefetch_sem.release()
                except Exception:
                    pass
        except Exception:
            pass
    threading.Thread(target=work, daemon=True).start()


def _row_dead(sp, row):
    """播放前复核地址：死链返回 True，让调用方换线路。

    跳过本机代理地址（红果走 127.0.0.1:10010 的本地代理，探活无意义）。
    """
    try:
        if str(sp.opt.get('play_check') or '1').strip().lower() in ('0', 'off', 'no', 'false', ''):
            return False
    except Exception:
        pass
    url = str(row.get('url') or '')
    if not url.startswith(('http://', 'https://')):
        return False
    if '127.0.0.1' in url or 'localhost' in url:
        return False
    # 刚解析出来的地址直接放行：探活本身也是一次 RTT，4K 云盘直链常要 2~4 秒才回包，
    # 卡在播放前就是用户看到的"点了播放要等半天"。
    try:
        if _fresh_enough(row.get('ts'), 30.0):
            return False
    except Exception:
        pass
    return not _url_alive(url, row.get('header'), ttl=8)


def _resolve_row(self, src, flag, pid):
    """统一解析一集：进程内缓存 + 单飞。线路、全季连播、详情预热、下一集预取都走这里，
    同一集永远只解析一次；全季连播也按真实源/线路缓存，翻下一集能直接复用。"""
    ad = self.adapters.get(src)
    if not ad:
        return None
    ck = (str(src), str(flag), str(pid))
    hit = (self._play_cache or {}).get(ck)
    if hit and time.time() < hit[0]:
        # 自愈：缓存里的直链可能是限时地址；刚写入 30 秒内的直接放行，老缓存才探活
        _ts0 = hit[2] if len(hit) > 2 else 0
        if _fresh_enough(_ts0, 30.0) or _url_alive(hit[1].get('url'), hit[1].get('header')):
            return {'parse': int(hit[1].get('parse') or 0), 'url': hit[1].get('url') or '',
                    'header': hit[1].get('header') or {}, 'ts': _ts0 or time.time()}
        self._play_cache.pop(ck, None)
        print(u'自愈：%s 缓存地址已失效，重新解析' % src)
    # 单飞：详情预热、后台探测、用户点播经常同时要同一集。只让第一个真正去解析，
    # 其余等它的结果——以前各自再解析一遍，请求互相挤，反而谁都慢。
    owner = False
    with self._play_lock:
        ev = self._inflight.get(ck)
        if ev is None:
            ev = threading.Event()
            self._inflight[ck] = ev
            owner = True
    if not owner:
        try:
            ev.wait(8.0)
        except Exception:
            pass
        hit = (self._play_cache or {}).get(ck)
        if hit and time.time() < hit[0]:
            _ts1 = hit[2] if len(hit) > 2 else time.time()
            return {'parse': int(hit[1].get('parse') or 0), 'url': hit[1].get('url') or '',
                    'header': hit[1].get('header') or {}, 'ts': _ts1}
        return None
    try:
        try:
            res = ad.play(flag, pid) or {}
        except Exception:
            return None
    finally:
        with self._play_lock:
            self._inflight.pop(ck, None)
        ev.set()
    url = str(res.get('url') or '')
    if not url:
        return None
    now_p = time.time()
    row = {'parse': int(res.get('parse') or 0), 'url': url,
           'header': res.get('header') or {}, 'ts': now_p}
    try:
        if len(self._play_cache) > 300:
            self._play_cache.clear()
        self._play_cache[ck] = (now_p + 600, row, now_p)
    except Exception:
        pass
    return row


def _play_group(self, g, ei):
    eps = g.get('eps') or []
    if not eps:
        return None
    if g.get('chain'):
        if ei >= len(eps):
            ei = max(0, len(eps) - 1)
        cell = eps[ei]
        if len(cell) < 4:
            return None
        # 连播集自带真实源/线路/票号：按它缓存，下一集切换时能直接命中
        return _resolve_row(self, cell[1], cell[2], cell[3])
    ad = self.adapters.get(g.get('src'))
    if not ad:
        return None
    if ei >= len(eps):
        ei = max(0, len(eps) - 1)
    title, pid = eps[ei]
    if str(pid).startswith('agg|'):
        return _player(self, 'chain', pid, None)
    if ei == 0 and g.get('url0') and (time.time() - float(g.get('url0_ts') or 0)) < 600:
        # 自愈：不是刚拿到的地址就先探活，失效立即丢弃并走真实解析
        if _fresh_enough(g.get('url0_ts')) or _url_alive(g['url0'], g.get('header0')):
            row = {'parse': 0, 'url': g['url0'], 'header': g.get('header0') or {},
                   'ts': float(g.get('url0_ts') or time.time())}
            try:
                self._play_cache[(g.get('src'), str(g.get('flag')), str(pid))] = (
                    time.time() + 600, row, time.time())
            except Exception:
                pass
            return row
        g.pop('url0', None)
        g.pop('url0_ts', None)
    return _resolve_row(self, g.get('src'), g.get('flag'), pid)


def _is_video(self, url):
    u = str(url or '').lower()
    return bool(re.search(r'\.(m3u8|mp4|mkv|ts|flv|avi|m4v|mov|webm)(\?|$)', u))


def _destroy(self):
    try:
        _heal_save(True)
    except Exception:
        pass
    for a in list(self.adapters.values()):
        try:
            if a.s is not None and hasattr(a.s, 'destroy'):
                a.s.destroy()
        except Exception:
            pass
    self._groups = {}


def _local_proxy(self, param):
    return None


def _manual_check(self):
    return False


def _self_repair_api(self, force=True):
    ad = self.adapters.get('yt')
    try:
        return ad.get().selfRepair(force) if ad else u'未加载影探源'
    except Exception as e:
        return u'自愈失败：%s' % e


def _diagnose_api(self, deep=True):
    ad = self.adapters.get('yt')
    try:
        return ad.get().diagnose(deep) if ad else u'未加载影探源'
    except Exception as e:
        return u'体检失败：%s' % e


Spider.selfRepair = _self_repair_api
Spider.diagnose = _diagnose_api
Spider.playerContent = _player
Spider.isVideoFormat = _is_video
Spider.manualVideoCheck = _manual_check
Spider.destroy = _destroy
Spider.localProxy = _local_proxy


# =============================================================================
# 七、自检（可选，在 PC 上 python 全站聚合.py 跑）
# =============================================================================
def _selftest_heal():
    """离线自检自愈层：健康度状态机、域名池改写、端点注入、地址保活缓存。"""
    _HEAL['enabled'] = 1
    _HEAL['dead_base'] = 1.0
    _HEAL['dead_max'] = 4.0
    _HEALTH.pop('_t', None)
    _heal_ok('_t')
    assert _heal_alive('_t')
    _heal_fail('_t', 'boom')
    _heal_fail('_t', 'boom2')
    assert not _heal_alive('_t'), '连败两次应熔断'
    assert _heal_open_for('_t') > 0
    _heal_ok('_t')
    assert _heal_alive('_t'), '成功应解封'
    # 域名池
    _HEAL['host_map'] = {'a.example': ['b.example']}
    _HOSTS.pop('a.example', None)
    _HOSTS.pop('b.example', None)
    _HOST_LAST.pop('a.example', None)
    _host_fail('a.example'); _host_fail('a.example')
    assert _host_state('a.example')['bad'] > time.time(), '主域连败应标记坏'
    assert _preferred_host('a.example') == 'b.example', '应切到备用域'
    assert _replace_host('http://a.example/api?x=1', 'b.example') == 'http://b.example/api?x=1'
    _host_ok('b.example')
    # 端点注入
    ns = {'HOST': 'http://old', 'PARSE_API': 'http://old/api'}
    _HEAL['endpoints'] = {'yt': {'HOST': 'http://new', 'BOGUS': 'x'}}
    _apply_endpoints('yt', ns)
    assert ns['HOST'] == 'http://new' and 'BOGUS' not in ns
    # 地址保活缓存（避免真发请求）
    _URL_ALIVE.clear()
    _URL_ALIVE['http://x/y.m3u8'] = (time.time() + 5, False)
    assert _url_alive('http://x/y.m3u8') is False
    print('heal selftest: OK')
    _HEAL['endpoints'] = {}
    _HEAL['host_map'] = {}


def _selftest():
    _selftest_heal()
    sp = Spider()
    sp.init('{}')
    print('name:', sp.getName())
    classes = sp.homeContent(True)
    print('classes:', [c['type_name'] for c in classes['class']])
    hot = sp.homeVideoContent()
    print('hot:', len(hot['list']), hot['list'][0]['vod_name'] if hot['list'] else '-')
    for cls in ('movie', 'tv', 'anime'):
        r = sp.categoryContent(cls, '1', None, {})
        print(cls, 'p1:', len(r['list']), r['list'][0]['vod_name'] if r['list'] else '-')
        r2 = sp.categoryContent(cls, '2', None, {})
        print(cls, 'p2:', len(r2['list']), r2['list'][0]['vod_name'] if r2['list'] else '-')
    s = sp.searchContent('危机边缘', False, '1')
    print('search:', len(s['list']), [x['vod_name'] for x in s['list'][:3]])
    if s['list']:
        d = sp.detailContent([s['list'][0]['vod_id']])
        v = d['list'][0]
        print('detail:', v['vod_name'], '|', v['vod_remarks'])
        print('froms:', v['vod_play_from'][:300])
        print('urls len:', [len(x.split('#')) for x in v['vod_play_url'].split('$$$')][:6])


if __name__ == '__main__':
    _selftest()
