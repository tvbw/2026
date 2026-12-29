# 暗网天堂 FongMi 爬虫 v1.0.0（Butterfly，2026-12-26）
#‍​​‌‌​‌‌‌​​‌‌​‌‌‌​​‌‌​‌​​​​‌‌​​‌​​​‌‌​​​‌​​‌‌​​​​​​‌‌‌​​​​​‌‌​‌‌‌​​‌‌​​‌‌​​‌‌​​​​‍
import base64
import hashlib
import json
import re
import time
import urllib.parse
import uuid

PAGE_SIZE = 20
RESPONSE_KEY = ("vEuk"+"A&w15z4VAD3kAY#fkL#rBnU!WDhN")
IMG_XOR_KEY = ('fl'+'ekawkfjewaofiowfjfwafhkewa')
FALLBACK_VID_CDN = ('https://'+'ydcdn22az.vsqjlgbf.cn')
FALLBACK_IMG_CDN = ("https:/"+"/cdn18az.zwmhsmbo.cn")
API_HOSTS = [
    ('h'+'ttps://pmfwiual.nfekbhny.cn'),
    ('ht'+'tps://gzqskuug.shyaowfj.cn'),
    ("https"+"://sowgap-apiaw.hxgd688.com"),
    ("https:"+"//aqkpcs.ynuodpaw.top"),
    ('https://'+'hnjybawy.awapi-kmcsgw.net'),
]
IMG_HOSTS = [
    ('https://'+'cdn18az.zwmhsmbo.cn'),
    ('http'+'s://ydcdn22az.vsqjlgbf.cn'),
    ('https'+'://jwaysw.lwlbukres.top'),
]
CATEGORIES = [
    (
        ('67d7'+'167d8d6a5c89f96d00a8'),
        '国产',
        [
            (("683"+"98c679c02c870a5445209"), '原创自拍'),
            (("67d7"+"167e8d6a5c89f96d00b1"), '女子SPA'),
            (("68398"+"cb69c02c870a5445212"), '饥渴孕妇'),
            (('683'+'98b1e9c02c870a54451ec'), '反差母狗'),
            (('6'+'7d7167e8d6a5c89f96d00ad'), '勾引搭讪'),
            (("6839"+"8d0d9c02c870a544521c"), '直播大秀'),
            (('67'+'d7167a8d6a5c89f96d0094'), '网红主播'),
            (('67eff3e7'+'79a2550b8ca64f3d'), '偷窥偷拍'),
            (("67d7167"+"e8d6a5c89f96d00b0"), '探花大神'),
            (('6'+'7d7167f8d6a5c89f96d00b8'), '明星淫梦'),
            (('67'+'d7167a8d6a5c89f96d0091'), '绿帽淫妻'),
            (("67d71"+"67e8d6a5c89f96d00af"), '美乳巨臀'),
            (("68398b"+"eb9c02c870a5445200"), '人妖男同'),
            (('68398c9b'+'9c02c870a544520f'), '偷情良家'),
            (('67d7167f'+'8d6a5c89f96d00ba'), '成人综艺'),
            (('67d7'+'167f8d6a5c89f96d00bb'), '经典三级'),
        ],
    ),
    (
        ('67d71'+'6838d6a5c89f96d00d5'),
        '传媒',
        [
            (('67d7'+'16838d6a5c89f96d00d6'), '麻豆传媒'),
            (("67d"+"716848d6a5c89f96d00da"), '蜜桃传媒'),
            (("67d7"+"16848d6a5c89f96d00d7"), '91制片厂'),
            (("67d71"+"6848d6a5c89f96d00d9"), '糖心Vlog'),
            (('67d'+'716848d6a5c89f96d00dc'), '精东影业'),
            (('6'+'7d716848d6a5c89f96d00dd'), '性视界'),
            (("67d7"+"16858d6a5c89f96d00e1"), 'JVID'),
            (('67'+'d716848d6a5c89f96d00de'), '兔子先生'),
            (('67d71684'+'8d6a5c89f96d00db'), '天美传媒'),
            (("67f09d4"+"bef55fec5dc607224"), '爱豆传媒'),
            (('6'+'7d716858d6a5c89f96d00e2'), 'SA国际'),
            (('67'+'d716848d6a5c89f96d00d8'), '星空无限'),
            (("67d71"+"6858d6a5c89f96d00e3"), 'SWAG'),
            (("67d716"+"848d6a5c89f96d00df"), '扣扣传媒'),
            (('67d71685'+'8d6a5c89f96d00e0'), '果冻传媒'),
            (('67d71685'+'8d6a5c89f96d00e4'), '皇家华人'),
        ],
    ),
    (
        ('67d7'+'16818d6a5c89f96d00c8'),
        'AV',
        [
            (('67d71'+'6828d6a5c89f96d00c9'), '中文字幕'),
            (('67d7'+'16828d6a5c89f96d00ca'), '步兵无码'),
            (("67d"+"716828d6a5c89f96d00cd"), '无码FC2'),
            (("67d7"+"16828d6a5c89f96d00cb"), '人妻NTR'),
            (("67d71"+"6828d6a5c89f96d00cc"), '家庭乱伦'),
            (('67d'+'716828d6a5c89f96d00ce'), '黑鬼巨根'),
            (('6'+'7d716828d6a5c89f96d00d0'), '群交轮奸'),
            (("67d7"+"16828d6a5c89f96d00cf"), '职场侵犯'),
            (('67'+'d716838d6a5c89f96d00d4'), '素人搭讪'),
            (('67d71683'+'8d6a5c89f96d00d3'), '日韩三级'),
            (("67d7168"+"38d6a5c89f96d00d2"), '水果派'),
            (('6'+'7d716838d6a5c89f96d00d1'), '电车痴汉'),
        ],
    ),
    (
        ('67'+'f0a541ef55fec5dc607298'),
        '欧美',
        [
            (("67f0a"+"55bef55fec5dc60729b"), '欧美精选'),
            (("67f0a5"+"6fef55fec5dc60729e"), '欧美剧情'),
            (('67f0a587'+'ef55fec5dc6072a1'), '多P群交'),
            (('67f0a599'+'ef55fec5dc6072a4'), '黑鬼大屌'),
            (('67f0'+'a5a9ef55fec5dc6072a7'), '街头搭讪'),
            (('67f0a'+'5bfef55fec5dc6072aa'), '欧美女同'),
            (('67f0'+'a5cfef55fec5dc6072ad'), '欧美人兽'),
            (("67f"+"0a5ddef55fec5dc6072b0"), '欧美人妖'),
        ],
    ),
    (
        ("67d7"+"16868d6a5c89f96d00e6"),
        '网黄',
        [
            (("67d71"+"6868d6a5c89f96d00e8"), '玩偶姐姐'),
            (('67d'+'716878d6a5c89f96d00ed'), '柚子猫'),
            (('6'+'7d716868d6a5c89f96d00e9'), '刘玥'),
            (("67d7"+"16888d6a5c89f96d00f6"), 'Cola酱'),
            (('67'+'d716878d6a5c89f96d00eb'), '辛尤里'),
#‍​​‌‌​‌‌‌​​‌‌​‌‌‌​​‌‌​‌​​​​‌‌​​‌​​​‌‌​​​‌​​‌‌​​​​​​‌‌‌​​​​​‌‌​‌‌‌​​‌‌​​‌‌​​‌‌​​​​‍
            (('67d71688'+'8d6a5c89f96d00f5'), 'NicoLove'),
            (("67d7168"+"68d6a5c89f96d00ea"), '台北娜娜'),
            (('6'+'7d716868d6a5c89f96d00e7'), '唐伯虎'),
            (('67'+'d716878d6a5c89f96d00ec'), '粉色情人'),
            (("67d71"+"6888d6a5c89f96d00f4"), ("Daisyb"+"aby")),
            (('67d71687'+'8d6a5c89f96d00ef'), '台湾粉红兔'),
            (('67d71687'+'8d6a5c89f96d00f0'), '棒棒糖'),
        ],
    ),
    (
        ('67d7'+'168c8d6a5c89f96d010c'),
        '制服',
        [
            (('67d71'+'68c8d6a5c89f96d010f'), '空姐'),
            (('67d7'+'168c8d6a5c89f96d0111'), '丝袜'),
            (("67d"+"7168d8d6a5c89f96d0113"), '女仆'),
            (("67d7"+"168d8d6a5c89f96d0114"), '护士'),
            (("67d71"+"68d8d6a5c89f96d0117"), '兔女郎'),
            (('67d'+'7168d8d6a5c89f96d0118'), '二次元'),
            (('6'+'7d7168c8d6a5c89f96d0110'), 'OL职场'),
            (("67d7"+"168d8d6a5c89f96d0115"), '淫荡新娘'),
            (('67'+'d7168c8d6a5c89f96d0112'), '古装旗袍'),
        ],
    ),
    (
        ('67d7167b'+'8d6a5c89f96d009b'),
        '伦理',
        [
            (("67d7167"+"b8d6a5c89f96d009c"), '母子'),
            (('6'+'7d7167b8d6a5c89f96d009d'), '父女'),
            (('67'+'d7167c8d6a5c89f96d009e'), '兄妹'),
            (("67d71"+"67c8d6a5c89f96d009f"), '姐弟'),
            (("67d716"+"7c8d6a5c89f96d00a0"), '嫂子'),
            (('67d7167d'+'8d6a5c89f96d00a6'), '舅侄'),
            (('67d7167c'+'8d6a5c89f96d00a2'), '公媳'),
            (('67d7'+'167c8d6a5c89f96d00a5'), '祖孙'),
            (('67d71'+'67c8d6a5c89f96d00a3'), '师生'),
            (('67d7'+'167c8d6a5c89f96d00a4'), '小姨子'),
            (("67d"+"7167d8d6a5c89f96d00a7"), '丈母娘'),
            (("67d7"+"167c8d6a5c89f96d00a1"), '全家乱P'),
        ],
    ),
    (
        ("67d71"+"6808d6a5c89f96d00bd"),
        '禁漫',
        [
            (('67d'+'716808d6a5c89f96d00bf'), 'H动漫'),
            (('6'+'7d716808d6a5c89f96d00be'), '3D动画'),
            (("67d7"+"16808d6a5c89f96d00c0"), '原神'),
            (('67'+'d716808d6a5c89f96d00c1'), '崩坏'),
            (('67d71680'+'8d6a5c89f96d00c2'), '斗罗大陆'),
            (("67d7168"+"18d6a5c89f96d00c3"), '连载动漫'),
            (('6'+'7d716818d6a5c89f96d00c5'), '守望先锋'),
            (('67'+'d716818d6a5c89f96d00c4'), '王者荣耀'),
            (("67d71"+"6818d6a5c89f96d00c7"), 'MMD'),
            (("67d716"+"818d6a5c89f96d00c6"), 'VAM'),
            (('67eff5b9'+'79a2550b8ca64f56'), '绝区零'),
            (('67eff5ce'+'79a2550b8ca64f59'), 'AI短剧'),
        ],
    ),
    (
        ('6839'+'8a219c02c870a54451dc'),
        'COS酱',
        [
            (('6839b'+'6c09e93d1dff0d2a6fa'), '桃沢樱呀'),
            (('6839'+'b6e09e93d1dff0d2a6fd'), 'lovely呆玄'),
            (("683"+"9be239e93d1dff0d2a73c"), 'usejan'),
            (("6839"+"be759e93d1dff0d2a748"), '安食Ajiki'),
            (("6839b"+"ea49e93d1dff0d2a74b"), '流年不停'),
            (('683'+'9beba9e93d1dff0d2a74e'), 'Yuka'),
            (('6'+'839bed79e93d1dff0d2a751'), '是本末末'),
            (("6839"+"beed9e93d1dff0d2a754"), 'vams子'),
            (('68'+'39bf069e93d1dff0d2a757'), '迷失人形'),
            (('6839bf27'+'9e93d1dff0d2a75a'), '嶋葵'),
            (("6839bf6"+"29e93d1dff0d2a75d"), '桜满三时'),
            (('6'+'839bf7c9e93d1dff0d2a760'), '51酱_'),
            (('68'+'39bf959e93d1dff0d2a763'), 'Newbom'),
            (("6839b"+"fac9e93d1dff0d2a766"), '凛子酱'),
            (("6839bf"+"cc9e93d1dff0d2a769"), '樱晚GIGI'),
            (('6839c022'+'9e93d1dff0d2a770'), 'Bomi보미'),
            (('6839c03b'+'9e93d1dff0d2a775'), '封疆疆v'),
            (('6839'+'c0749e93d1dff0d2a77a'), '一小央泽'),
            (('6839c'+'0ab9e93d1dff0d2a77d'), 'miko酱'),
            (('6839'+'c0f09e93d1dff0d2a782'), '果咩酱w'),
            (("683"+"9c1199e93d1dff0d2a787"), '萌芽儿o0'),
            (("6839"+"c1379e93d1dff0d2a78b"), '许岚LAN'),
            (("6839c"+"13e9e93d1dff0d2a78f"), '七月喵子'),
            (('683'+'9c1809e93d1dff0d2a793'), '晓美嫣'),
            (('6'+'839c1a29e93d1dff0d2a797'), '前羽_rr'),
            ('6839c1d79e93d1dff0d2a79e', '猫九酱'),
            ('6839c1eb9e93d1dff0d2a7a3', '一北亦北'),
            ('6839c25e9e93d1dff0d2a7a6', '雪琪sama'),
            ('6839c2a59e93d1dff0d2a7a9', 'Pia'),
            ('6839c2b99e93d1dff0d2a7ac', '末夜787'),
            ('6839c2d99e93d1dff0d2a7af', '羽生三未'),
            ('6839c3069e93d1dff0d2a7b2', '晕崽Zz'),
            ('6839c32d9e93d1dff0d2a7b7', '弥美Mime'),
            ('6839c3b59e93d1dff0d2a7ba', 'Sameki'),
            ('6839c3bd9e93d1dff0d2a7bd', '羊大真人'),
            ('6839c3f79e93d1dff0d2a7c0', '水淼aqua'),
            ('6839c4099e93d1dff0d2a7c3', '日奈娇'),
            ('6839c4229e93d1dff0d2a7c6', '二佐Nisa'),
            ('6839c4469e93d1dff0d2a7c9', '面饼仙儿'),
            ('6839c4619e93d1dff0d2a7cc', '桜井宁宁'),
            ('6839c4879e93d1dff0d2a7cf', '九曲jean'),
            ('6839c4bb9e93d1dff0d2a7d2', '云溪'),
            ('6839c4d69e93d1dff0d2a7d5', '姜仁卿'),
            ('6839c4ff9e93d1dff0d2a7d8', 'ElyEE子'),
            ('6839c5149e93d1dff0d2a7db', '花铃'),
            ('6839c5229e93d1dff0d2a7de', '清水由乃'),
            ('6839c52e9e93d1dff0d2a7e1', '瓜希酱'),
        ],
    ),
    (
        '68537a49afbcbae61b431860',
        '发现',
        [
            ('6853b9deafbcbae61b431904', '最新'),
            ('6aa124fe1672ccef5318782e', 'AI短剧'),
            ('68537a7cafbcbae61b431865', '巨乳'),
            ('68537a89afbcbae61b431868', '美臀'),
            ('68537aa7afbcbae61b431870', '女儿'),
            ('68538020afbcbae61b43189f', '乱伦'),
            ('68538037afbcbae61b4318a2', '白虎'),
            ('68538046afbcbae61b4318a5', '内射'),
            ('68538055afbcbae61b4318a8', '颜值'),
            ('68538062afbcbae61b4318ab', '少妇'),
            ('68538070afbcbae61b4318ae', '群P'),
            ('69674598daf84e612068173e', '裸贷'),
        ],
    ),
    (
        '67d717b4b1072484bd5cdc7c',
        '热门推荐',
        [
            ('67d717b5b1072484bd5cdc7e', '真实乱伦'),
            ('67d717b5b1072484bd5cdc7f', '黑料吃瓜'),
            ('67d717b5b1072484bd5cdc80', '反差母狗'),
            ('67d717b5b1072484bd5cdc81', '淫妻分享'),
            ('67f3d9147b2ce40b1ddd07fa', '原创自拍'),
        ],
    ),
    (
        '67d717b5b1072484bd5cdc82',
        '分享交友',
        [
            ('67f3da4d7b2ce40b1ddd0808', '自拍分享'),
            ('67d717b6b1072484bd5cdc84', '绿友换妻'),
            ('67d717b6b1072484bd5cdc85', '单男交友'),
            ('67d717b6b1072484bd5cdc87', '单女撩汉'),
            ('67d717b6b1072484bd5cdc88', '同性交友'),
            ('67d717b6b1072484bd5cdc86', '同城交友'),
        ],
    ),
    (
        '6839a5129c02c870a54452d2',
        '黑料吃瓜',
        [
            ('6839a5819c02c870a54452d5', '热门事件'),
            ('6839a5aa9c02c870a54452da', '明星黑料'),
            ('6839a5bc9c02c870a54452dd', '主播网红'),
            ('6839a6029c02c870a54452e3', '裸贷事件'),
        ],
    ),
    (
        '67d717b8b1072484bd5cdc90',
        '发现精彩',
        [
            ('67d717b8b1072484bd5cdc91', '唯美写真'),
            ('67d717b8b1072484bd5cdc92', '直播裸聊'),
            ('67d717b7b1072484bd5cdc8e', '街射抄底'),
            ('67d717b9b1072484bd5cdc96', '品茶约炮'),
            ('67d717b7b1072484bd5cdc8b', '孕妇母乳'),
            ('67d717b7b1072484bd5cdc8f', '捉奸霸凌'),
            ('6854de9689fc6399ce8c2f23', '备用'),
        ],
    ),
    (
        '67d7168a8d6a5c89f96d0101',
        '深网',
        [
            ('67d7168a8d6a5c89f96d0103', '重口调教'),
            ('67d7168b8d6a5c89f96d0105', '重口猎奇'),
            ('67d7168b8d6a5c89f96d0108', '百科杂谈'),
            ('67d7168b8d6a5c89f96d0104', '人兽杂交'),
            ('67d7168b8d6a5c89f96d0107', '情色恐怖'),
            ('67d7168b8d6a5c89f96d010a', '真实奸尸'),
            ('67d7168b8d6a5c89f96d0109', '世界禁片'),
            ('67d7168b8d6a5c89f96d010b', '足拳脚'),
        ],
    ),
    (
        '67d716798d6a5c89f96d008a',
        '🔥推荐',
        [
            ('67d7167a8d6a5c89f96d0090', '猎奇吃瓜'),
            ('68398c7f9c02c870a544520c', '强奸迷奸'),
            ('67d716798d6a5c89f96d008c', '乱伦精选'),
            ('67d7167a8d6a5c89f96d0095', '缅北禁区'),
            ('67d7167a8d6a5c89f96d0093', '人兽大战'),
            ('68398d629c02c870a5445223', '群P激战'),
            ('67efeb98c7a2abe10988c3e4', '颜值美女'),
            ('67d7167f8d6a5c89f96d00b5', 'SM调教'),
            ('67d7167a8d6a5c89f96d008f', '骚女媚黑'),
            ('67d716798d6a5c89f96d008e', '会所按摩'),
            ('67d7167a8d6a5c89f96d0096', '街射抄底'),
            ('68398bc79c02c870a54451fd', '车震野战'),
            ('68398c069c02c870a5445203', '百合女同'),
            ('68398c449c02c870a5445206', '熟女少妇'),
        ],
    ),
    (
        '67d716888d6a5c89f96d00f8',
        '暗网',
        [
            ('67d716898d6a5c89f96d00f9', '人间鬼父'),
            ('67d716898d6a5c89f96d00fa', 'N号房'),
            ('67d716898d6a5c89f96d00fb', '血腥恐怖'),
            ('67d716898d6a5c89f96d00fc', '暴力奸杀'),
            ('67d716898d6a5c89f96d00fd', '战火纷飞'),
            ('67d716898d6a5c89f96d00fe', '事故现场'),
            ('67d7168a8d6a5c89f96d0100', '灵异玄幻'),
            ('67d716898d6a5c89f96d00ff', '残暴虐杀'),
        ],
    ),
    (
        '67d717b6b1072484bd5cdc89',
        '恐怖百科',
        [
            ('67d717b7b1072484bd5cdc8a', '重口猎奇'),
            ('684823160d8ec004bc9a3df9', '血腥暴力'),
            ('67d717b8b1072484bd5cdc95', '恐怖实录'),
            ('67d717b7b1072484bd5cdc8c', '新闻事件'),
            ('67d717b8b1072484bd5cdc94', '奇趣百科'),
            ('67d717b7b1072484bd5cdc8d', '春药迷奸'),
        ],
    ),
]


_AES_SBOX = (
    0x63,0x7c,0x77,0x7b,0xf2,0x6b,0x6f,0xc5,0x30,0x01,0x67,0x2b,0xfe,0xd7,0xab,0x76,
    0xca,0x82,0xc9,0x7d,0xfa,0x59,0x47,0xf0,0xad,0xd4,0xa2,0xaf,0x9c,0xa4,0x72,0xc0,
    0xb7,0xfd,0x93,0x26,0x36,0x3f,0xf7,0xcc,0x34,0xa5,0xe5,0xf1,0x71,0xd8,0x31,0x15,
    0x04,0xc7,0x23,0xc3,0x18,0x96,0x05,0x9a,0x07,0x12,0x80,0xe2,0xeb,0x27,0xb2,0x75,
    0x09,0x83,0x2c,0x1a,0x1b,0x6e,0x5a,0xa0,0x52,0x3b,0xd6,0xb3,0x29,0xe3,0x2f,0x84,
    0x53,0xd1,0x00,0xed,0x20,0xfc,0xb1,0x5b,0x6a,0xcb,0xbe,0x39,0x4a,0x4c,0x58,0xcf,
    0xd0,0xef,0xaa,0xfb,0x43,0x4d,0x33,0x85,0x45,0xf9,0x02,0x7f,0x50,0x3c,0x9f,0xa8,
    0x51,0xa3,0x40,0x8f,0x92,0x9d,0x38,0xf5,0xbc,0xb6,0xda,0x21,0x10,0xff,0xf3,0xd2,
    0xcd,0x0c,0x13,0xec,0x5f,0x97,0x44,0x17,0xc4,0xa7,0x7e,0x3d,0x64,0x5d,0x19,0x73,
    0x60,0x81,0x4f,0xdc,0x22,0x2a,0x90,0x88,0x46,0xee,0xb8,0x14,0xde,0x5e,0x0b,0xdb,
    0xe0,0x32,0x3a,0x0a,0x49,0x06,0x24,0x5c,0xc2,0xd3,0xac,0x62,0x91,0x95,0xe4,0x79,
    0xe7,0xc8,0x37,0x6d,0x8d,0xd5,0x4e,0xa9,0x6c,0x56,0xf4,0xea,0x65,0x7a,0xae,0x08,
    0xba,0x78,0x25,0x2e,0x1c,0xa6,0xb4,0xc6,0xe8,0xdd,0x74,0x1f,0x4b,0xbd,0x8b,0x8a,
    0x70,0x3e,0xb5,0x66,0x48,0x03,0xf6,0x0e,0x61,0x35,0x57,0xb9,0x86,0xc1,0x1d,0x9e,
    0xe1,0xf8,0x98,0x11,0x69,0xd9,0x8e,0x94,0x9b,0x1e,0x87,0xe9,0xce,0x55,0x28,0xdf,
    0x8c,0xa1,0x89,0x0d,0xbf,0xe6,0x42,0x68,0x41,0x99,0x2d,0x0f,0xb0,0x54,0xbb,0x16
)
_AES_INV_SBOX = [0] * 256
for _i, _v in enumerate(_AES_SBOX):
    _AES_INV_SBOX[_v] = _i
_AES_INV_SBOX = tuple(_AES_INV_SBOX)
_AES_RCON = (0x01,0x02,0x04,0x08,0x10,0x20,0x40,0x80,0x1b,0x36)

def _aes_xtime(a):
    return (((a << 1) ^ 0x1b) & 0xff) if (a & 0x80) else ((a << 1) & 0xff)

def _aes_gmul(a, b):
    p = 0
    while b:
        if b & 1:
            p ^= a
        a = _aes_xtime(a)
        b >>= 1
    return p

_AES_M09 = tuple(_aes_gmul(i, 0x09) for i in range(256))
_AES_M0B = tuple(_aes_gmul(i, 0x0b) for i in range(256))
_AES_M0D = tuple(_aes_gmul(i, 0x0d) for i in range(256))
#‍​​‌‌​‌‌‌​​‌‌​‌‌‌​​‌‌​‌​​​​‌‌​​‌​​​‌‌​​​‌​​‌‌​​​​​​‌‌‌​​​​​‌‌​‌‌‌​​‌‌​​‌‌​​‌‌​​​​‍
_AES_M0E = tuple(_aes_gmul(i, 0x0e) for i in range(256))

def _aes_expand_key(key):
    ek = list(key)
    for i in range(10):
        t = ek[-4:]
        t = t[1:] + t[:1]
        t = [_AES_SBOX[b] for b in t]
        t[0] ^= _AES_RCON[i]
        for _j in range(4):
            t = [t[k] ^ ek[-16+k] for k in range(4)]
            ek += t
    return [ek[i:i+16] for i in range(0, 176, 16)]

def _aes_decrypt_block(blk, rk):
    s = [a ^ b for a, b in zip(blk, rk[10])]
    for r in range(9, 0, -1):
        s = [s[0],s[13],s[10],s[7],s[4],s[1],s[14],s[11],s[8],s[5],s[2],s[15],s[12],s[9],s[6],s[3]]
        s = [_AES_INV_SBOX[b] for b in s]
        s = [a ^ b for a, b in zip(s, rk[r])]
        o = [0] * 16
        for c in range(4):
            a0, a1, a2, a3 = s[c*4], s[c*4+1], s[c*4+2], s[c*4+3]
            o[c*4]   = _AES_M0E[a0] ^ _AES_M0B[a1] ^ _AES_M0D[a2] ^ _AES_M09[a3]
            o[c*4+1] = _AES_M09[a0] ^ _AES_M0E[a1] ^ _AES_M0B[a2] ^ _AES_M0D[a3]
            o[c*4+2] = _AES_M0D[a0] ^ _AES_M09[a1] ^ _AES_M0E[a2] ^ _AES_M0B[a3]
            o[c*4+3] = _AES_M0B[a0] ^ _AES_M0D[a1] ^ _AES_M09[a2] ^ _AES_M0E[a3]
        s = o
    s = [s[0],s[13],s[10],s[7],s[4],s[1],s[14],s[11],s[8],s[5],s[2],s[15],s[12],s[9],s[6],s[3]]
    s = [_AES_INV_SBOX[b] for b in s]
    return bytes(a ^ b for a, b in zip(s, rk[0]))

def _aes_expand_key(key):
    words = []
    for i in range(0, len(key), 4):
        words.append(list(key[i:i + 4]))
    nk = len(words)
    total = 4 * (nk + 7)
    for i in range(nk, total):
        temp = list(words[i - 1])
        if i % nk == 0:
            temp = temp[1:] + temp[:1]
            temp = [_AES_SBOX[b] for b in temp]
            temp[0] ^= _AES_RCON[i // nk - 1]
        elif nk > 6 and i % nk == 4:
            temp = [_AES_SBOX[b] for b in temp]
        words.append([
            temp[0] ^ words[i - nk][0],
            temp[1] ^ words[i - nk][1],
            temp[2] ^ words[i - nk][2],
            temp[3] ^ words[i - nk][3],
        ])
    round_keys = []
    for i in range(0, total, 4):
        flat = []
        for word in words[i:i + 4]:
            flat.extend(word)
        round_keys.append(flat)
    return round_keys


def _aes_decrypt_block(blk, rk):
    rounds = len(rk) - 1
    state = [a ^ b for a, b in zip(blk, rk[rounds])]
    for r in range(rounds - 1, 0, -1):
        state = [
            state[0], state[13], state[10], state[7],
            state[4], state[1], state[14], state[11],
            state[8], state[5], state[2], state[15],
            state[12], state[9], state[6], state[3],
        ]
        state = [_AES_INV_SBOX[b] for b in state]
        state = [a ^ b for a, b in zip(state, rk[r])]
        out = [0] * 16
        for c in range(4):
            a0 = state[c * 4]
            a1 = state[c * 4 + 1]
            a2 = state[c * 4 + 2]
            a3 = state[c * 4 + 3]
            out[c * 4] = (
                _AES_M0E[a0] ^ _AES_M0B[a1]
                ^ _AES_M0D[a2] ^ _AES_M09[a3]
            )
            out[c * 4 + 1] = (
                _AES_M09[a0] ^ _AES_M0E[a1]
                ^ _AES_M0B[a2] ^ _AES_M0D[a3]
            )
            out[c * 4 + 2] = (
                _AES_M0D[a0] ^ _AES_M09[a1]
                ^ _AES_M0E[a2] ^ _AES_M0B[a3]
            )
            out[c * 4 + 3] = (
                _AES_M0B[a0] ^ _AES_M0D[a1]
                ^ _AES_M09[a2] ^ _AES_M0E[a3]
            )
        state = out
    state = [
        state[0], state[13], state[10], state[7],
        state[4], state[1], state[14], state[11],
        state[8], state[5], state[2], state[15],
        state[12], state[9], state[6], state[3],
    ]
    state = [_AES_INV_SBOX[b] for b in state]
    return bytes(a ^ b for a, b in zip(state, rk[0]))


def _aes_cbc_decrypt(key, iv, data):
    rk = _aes_expand_key(key)
    out = bytearray()
    prev = bytes(iv)
    for i in range(0, len(data) - 15, 16):
        blk = _aes_decrypt_block(data[i:i + 16], rk)
        out += bytes(a ^ b for a, b in zip(blk, prev))
        prev = data[i:i + 16]
    if not out:
        return b""
    pad = out[-1]
    if 1 <= pad <= 16 and bytes(out[-pad:]) == bytes([pad]) * pad:
        del out[-pad:]
    return bytes(out)


def _format_remarks(meta):
    clean = str(meta or "").strip()
    clean = re.sub(r"[\r\n\t]+", " ", clean).strip()
    if clean:
        return "蝴蝶影视 | " + clean
    return "蝴蝶影视"


try:
    from base.spider import Spider as BaseSpider
except Exception:
    class BaseSpider(object):
        pass


class Spider(BaseSpider):
    def __init__(self):
        super(Spider, self).__init__()
        self.siteUrl = "https://pmfwiual.nfekbhny.cn"
        self.customHost = ""
        self._ua = (
            "Mozilla/5.0 (Linux; Android 14; Pixel 8) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Mobile Safari/537.36"
        )
        self._session = None
        self._sessionAt = 0

    def init(self, extend=""):
        options = {}
        if isinstance(extend, dict):
            options = extend
        elif extend:
            try:
                parsed = json.loads(extend)
            except Exception:
                parsed = {}
            if isinstance(parsed, dict):
                options = parsed
        host = str(options.get("host") or "").strip()
        if host.startswith("http"):
            self.customHost = host.rstrip("/")
            self.siteUrl = self.customHost
        return None

    def destroy(self):
        self._session = None
        self._sessionAt = 0
        return None

    def manualVideoCheck(self):
        return False

    def isVideoFormat(self, url):
        low = str(url or "").lower()
        if "sample" in low or "preview" in low:
            return False
        return (
            ".m3u8" in low
            or ".mp4" in low
            or ".flv" in low
            or ".mkv" in low
        )

    def liveContent(self, url=""):
        return ""

    def action(self, action):
        return {"msg": "ok"}

    def _host_pool(self, extra):
        pool = []
        seen = {}

        def add(host):
            value = str(host or "").strip().rstrip("/")
            if value.startswith("http") and value not in seen:
                seen[value] = True
                pool.append(value)

        if self.customHost:
            add(self.customHost)
        for host in extra or []:
            add(host)
        for host in API_HOSTS:
            add(host)
        return pool

    def _dev_id(self):
        try:
            saved = self.local.get("awtt_devid_v1", "")
        except Exception:
            saved = ""
        if saved:
            return str(saved)
        fresh = uuid.uuid4().hex
        try:
            self.local.set("awtt_devid_v1", fresh)
        except Exception:
            pass
        return fresh

    def _decrypt_data(self, data_b64):
        clean = re.sub(r"\s+", "", str(data_b64 or ""))
        blob = base64.b64decode(clean)
        if len(blob) < 28:
            raise RuntimeError("响应数据过短")
        nonce = blob[:12]
        material = RESPONSE_KEY.encode("utf-8") + nonce
        half = len(material) // 2
        seg = hashlib.sha256(material).digest()[8:24]
        hash_b = hashlib.sha256(material[half:] + seg).digest()
        hash_c = hashlib.sha256(seg + material[:half]).digest()
        key = hash_c[0:8] + hash_b[8:24] + hash_c[24:32]
        iv = hash_b[0:4] + hash_c[12:20] + hash_b[28:32]
        plain = _aes_cbc_decrypt(key, iv, blob[12:])
        return json.loads(plain.decode("utf-8"))

    def _raw_envelope(self, host, method, path, body, token):
        headers = {
            "Accept": "application/json",
            "User-Agent": self._ua,
        }
        if token:
            headers["Authorization"] = token
        options = {
            "headers": headers,
            "timeout": 8000,
        }
        if method == "POST":
            headers["Content-Type"] = "application/json"
            options["method"] = "POST"
            options["body"] = json.dumps(
                body or {},
                ensure_ascii=False,
            )
        resp = self.net.req(host + "/api/app" + path, options)
        if resp.get("error"):
            raise RuntimeError(str(resp.get("error")))
        code = resp.get("code", 0)
        if not 200 <= code < 300:
            raise RuntimeError("HTTP %s" % code)
        content = resp.get("content", "")
        if isinstance(content, bytes):
            content = content.decode("utf-8")
        env = json.loads(content)
        if not isinstance(env, dict):
            raise RuntimeError("响应格式异常")
        return env

    def _envelope_data(self, env):
        data = env.get("data")
        if data is None:
            return None
        if isinstance(data, str):
            if not data:
                return None
            return self._decrypt_data(data)
        return data

    def _login_on_host(self, host, dev_id):
        env = self._raw_envelope(
            host,
            "POST",
            "/mine/login",
            {"devId": dev_id},
            "",
        )
        if env.get("code") != 200:
            raise RuntimeError("登录失败 code=%s" % env.get("code"))
        data = self._envelope_data(env)
        if not isinstance(data, dict) or not data.get("token"):
            raise RuntimeError("登录未返回 token")
        return str(data.get("token"))

    def _domain_info(self, host):
        info = {
            "vidCdn": FALLBACK_VID_CDN,
            "vidHosts": [FALLBACK_VID_CDN],
            "imgCdn": FALLBACK_IMG_CDN,
            "apiHosts": [],
            "imgHosts": [FALLBACK_IMG_CDN],
        }
        try:
            env = self._raw_envelope(
                host,
                "GET",
#‍​​‌‌​‌‌‌​​‌‌​‌‌‌​​‌‌​‌​​​​‌‌​​‌​​​‌‌​​​‌​​‌‌​​​​​​‌‌‌​​​​​‌‌​‌‌‌​​‌‌​​‌‌​​‌‌​​​​‍
                "/ping/domain",
                None,
                "",
            )
            if env.get("code") != 200:
                return info
            data = self._envelope_data(env)
            if not isinstance(data, dict):
                return info
            vid_candidates = []
            img_candidates = []
            for row in data.get("source") or []:
                if not isinstance(row, dict):
                    continue
                domain = str(row.get("domain") or "").rstrip("/")
                if not domain.startswith("http"):
                    continue
                if row.get("isActive") is False:
                    continue
                if row.get("type") == "VID":
                    vid_candidates.append(domain)
                if row.get("type") == "IMAGE":
                    img_candidates.append(domain)
                    if domain not in info["imgHosts"]:
                        info["imgHosts"].append(domain)
            ordered_vid = []
            if FALLBACK_VID_CDN in vid_candidates:
                ordered_vid.append(FALLBACK_VID_CDN)
            for domain in vid_candidates:
                if domain not in ordered_vid and "cloudfront" not in domain:
                    ordered_vid.append(domain)
            for domain in vid_candidates:
                if domain not in ordered_vid:
                    ordered_vid.append(domain)
            if FALLBACK_VID_CDN not in ordered_vid:
                ordered_vid.append(FALLBACK_VID_CDN)
            info["vidHosts"] = ordered_vid
            info["vidCdn"] = ordered_vid[0]
            if img_candidates:
                if FALLBACK_IMG_CDN in img_candidates:
                    info["imgCdn"] = FALLBACK_IMG_CDN
                else:
                    info["imgCdn"] = img_candidates[0]
            for domain in data.get("domain") or []:
                value = str(domain or "").rstrip("/")
                if value.startswith("http"):
                    info["apiHosts"].append(value)
        except Exception:
            return info
        return info

    def _fresh_session(self, preferred):
        dev_id = self._dev_id()
        pool = self._host_pool(
            [preferred] if preferred else []
        )
        last_error = None
        for host in pool:
            try:
                token = self._login_on_host(host, dev_id)
                info = self._domain_info(host)
                return {
                    "token": token,
                    "apiHost": host,
                    "vidCdn": info["vidCdn"],
                    "vidHosts": info["vidHosts"],
                    "imgCdn": info["imgCdn"],
                    "apiHosts": info["apiHosts"],
                    "imgHosts": info["imgHosts"],
                }
            except Exception as error:
                last_error = error
        raise RuntimeError(
            "接口连接失败：%s" % (
                str(last_error) if last_error else "无可用节点"
            )
        )

    def _ensure_session(self, force, preferred):
        now = time.time()
        if (
            not force
            and self._session
            and now - self._sessionAt < 1800
        ):
            return self._session
        cache_key = "awtt_session_v1_" + (
            self.customHost or "default"
        )
        if force:
            try:
                self.net.clearCache(cache_key)
            except Exception:
                pass
            session = self._fresh_session(preferred)
        else:
            try:
                session = self.net.cached(
                    cache_key,
                    {
                        "ttl": 1800000,
                        "stale": False,
                    },
                    lambda: self._fresh_session(preferred),
                )
            except Exception:
                session = self._fresh_session(preferred)
        if not isinstance(session, dict) or not session.get("token"):
            session = self._fresh_session(preferred)
        self._session = session
        self._sessionAt = now
        return session

    def _api_call(self, method, path, body, need_token):
        session = self._ensure_session(False, "")
        pool = self._host_pool(
            [session.get("apiHost")]
            + list(session.get("apiHosts") or [])
        )
        last_error = None
        relogin_tried = False
        index = 0
        while index < len(pool):
            host = pool[index]
            index += 1
            try:
                env = self._raw_envelope(
                    host,
                    method,
                    path,
                    body,
                    session.get("token") if need_token else "",
                )
                if env.get("code") == 200:
                    return {
                        "data": self._envelope_data(env),
                        "session": session,
                        "host": host,
                    }
                if (
                    env.get("code") in (5005, 5009)
                    and need_token
                    and not relogin_tried
                ):
                    relogin_tried = True
                    session = self._ensure_session(True, host)
                    pool = self._host_pool(
                        [session.get("apiHost")]
                        + list(session.get("apiHosts") or [])
                    )
                    index = 0
                    continue
                raise RuntimeError(
                    "接口 code=%s %s" % (
                        env.get("code"),
                        str(env.get("msg") or ""),
                    )
                )
            except RuntimeError as error:
                if str(error).startswith("接口 code="):
                    raise
                last_error = error
            except Exception as error:
                last_error = error
        raise RuntimeError(
            "接口请求失败：%s" % (
                str(last_error) if last_error else "无可用节点"
            )
        )

    def _blocked_text(self, text):
        value = str(text or "")
        if not value:
            return False
        words = [
            "萝莉",
            "萝",
            "幼女",
            "幼童",
            "幼儿",
            "幼",
            "童",
            "未成年",
            "未满十八",
            "未满18",
            "十八岁以下",
            "18岁以下",
            "少女",
            "学生",
            "初中",
            "高中",
            "小学",
            "校园",
            "校服",
            "洛丽塔",
            "嫩妹",
            "女童",
            "男童",
            "儿童",
            "孩童",
            "小女孩",
            "小男孩",
            "loli",
            "lolita",
            "child",
            "minor",
            "underage",
            "schoolgirl",
        ]
        lower = value.lower()
        for word in words:
            if word in lower:
                return True
        if re.search(r"(^|[^a-z])jk([^a-z]|$)", lower):
            return True
        age_match = re.search(
            r"(^|[^0-9])([0-9]{1,2})\s*岁",
            value,
        )
        if age_match and int(age_match.group(2)) < 18:
            return True
        return False

    def _tag_names(self, video):
        names = []
        tags = video.get("tags") if isinstance(video, dict) else None
        if isinstance(tags, list):
            for tag in tags:
                if isinstance(tag, dict) and tag.get("name"):
                    names.append(str(tag.get("name")))
        return names

    def _module_names(self, video):
        names = []
        info = None
        if isinstance(video, dict):
            info = video.get("module") or video.get("moduleInfo")
        if isinstance(info, dict):
            if info.get("moduleName"):
                names.append(str(info.get("moduleName")))
            if info.get("subModuleName"):
                names.append(str(info.get("subModuleName")))
        return names

    def _blocked_video(self, video):
        if not isinstance(video, dict):
            return True
        if self._blocked_text(video.get("title")):
            return True
        if self._blocked_text(video.get("actor")):
            return True
        for name in self._tag_names(video) + self._module_names(video):
            if self._blocked_text(name):
                return True
        publisher = video.get("publisher")
        if isinstance(publisher, dict):
            try:
                age = int(publisher.get("age") or 0)
            except Exception:
                age = 0
            if 0 < age < 18:
                return True
        return False

    def _duration(self, seconds):
        try:
            total = int(float(seconds or 0))
        except Exception:
            total = 0
        if total <= 0:
            return ""
        hours = total // 3600
        minutes = (total % 3600) // 60
        secs = total % 60
        if hours > 0:
            return "%d:%02d:%02d" % (hours, minutes, secs)
        return "%d:%02d" % (minutes, secs)

    def _coins(self, video):
        try:
            return int(float(video.get("coins") or 0))
        except Exception:
            return 0

    def _cover_url(self, video, img_cdn):
        cover = str(
            (video or {}).get("cover") or ""
        ).strip()
        if not cover:
            return ""
        if cover.startswith("http"):
            return cover
        base = str(img_cdn or FALLBACK_IMG_CDN).rstrip("/")
        return base + "/" + cover.lstrip("/")

    def _card(self, video, img_cdn):
        if self._blocked_video(video):
            return None
        vid = str(video.get("id") or "")
        title = str(video.get("title") or "").strip()
        if not vid or not title:
            return None
        title = title.replace("$", " ").replace("#", " ")
        coins = self._coins(video)
        parts = []
        if coins > 0:
            parts.append("需金币 %d" % coins)
        duration = self._duration(video.get("playTime"))
        if duration:
            parts.append(duration)
        cover = self._cover_url(video, img_cdn)
        pic = ""
        if cover:
            pic = self.proxyUrl({
                "type": "img",
                "url": cover,
#‍​​‌‌​‌‌‌​​‌‌​‌‌‌​​‌‌​‌​​​​‌‌​​‌​​​‌‌​​​‌​​‌‌​​​​​​‌‌‌​​​​​‌‌​‌‌‌​​‌‌​​‌‌​​‌‌​​​​‍
            })
        return {
            "vod_id": vid,
            "vod_name": title,
            "vod_pic": pic,
            "vod_remarks": _format_remarks(" · ".join(parts)),
            "style": {
                "type": "rect",
                "ratio": 1.78,
            },
        }

    def _cards(self, videos, img_cdn, seen):
        cards = []
        for video in videos or []:
            card = self._card(video, img_cdn)
            if not card:
                continue
            if card["vod_id"] in seen:
                continue
            seen[card["vod_id"]] = True
            cards.append(card)
        return cards

    def _page_result(self, cards, page, has_next):
        if not cards:
            return {
                "list": [],
                "page": page,
                "pagecount": 1,
                "limit": PAGE_SIZE,
                "total": 0,
            }
        return {
            "list": cards,
            "page": page,
            "pagecount": page + 1 if has_next else page,
            "limit": PAGE_SIZE,
            "total": len(cards),
        }

    def _parse_page(self, pg):
        try:
            page = int(pg)
        except Exception:
            page = 1
        if page < 1:
            page = 1
        return page

    def homeContent(self, filter):
        classes = []
        filters = {}
        for module_id, module_name, subs in CATEGORIES:
            classes.append({
                "type_id": module_id,
                "type_name": module_name,
            })
            options = [{
                "n": "全部",
                "v": "",
            }]
            for sub_id, sub_name in subs:
                options.append({
                    "n": sub_name,
                    "v": sub_id,
                })
            filters[module_id] = [{
                "key": "sub",
                "name": "子分类",
                "init": "",
                "value": options,
            }]
        result = {"class": classes}
        if filter:
            result["filters"] = filters
        return result

    def homeVideoContent(self):
        first = CATEGORIES[0]
        result = self.categoryContent(first[0], "1", False, {})
        return {"list": result.get("list") or []}

    def categoryContent(self, tid, pg, filter, extend):
        page = self._parse_page(pg)
        module_id = str(tid or "")
        found = None
        for item in CATEGORIES:
            if item[0] == module_id:
                found = item
                break
        if not found:
            return self._page_result([], page, False)
        sub_id = ""
        if isinstance(extend, dict):
            sub_id = str(extend.get("sub") or "")
        if sub_id:
            sub_ok = False
            for item in found[2]:
                if item[0] == sub_id:
                    sub_ok = True
                    break
            if not sub_ok:
                return self._page_result([], page, False)
        cards = []
        seen = {}
        upstream = page
        has_next = False
        for _round in range(4):
            path = (
                "/vid/moduleVideo?moduleID="
                + urllib.parse.quote(module_id, safe="")
                + "&pageNumber=" + str(upstream)
                + "&pageSize=" + str(PAGE_SIZE)
                + "&newsType=SP&sortType=0&subModuleID="
                + urllib.parse.quote(sub_id, safe="")
            )
            result = self._api_call("GET", path, None, True)
            data = result.get("data") or {}
            videos = data.get("videos") or []
            has_next = data.get("hasNext") is True
            cards.extend(self._cards(
                videos,
                result["session"].get("imgCdn"),
                seen,
            ))
            if len(cards) >= PAGE_SIZE:
                break
            if not has_next or not videos:
                break
            upstream += 1
        return self._page_result(
            cards[:PAGE_SIZE],
            page,
            has_next,
        )

    def searchContent(self, key, quick, pg="1"):
        page = self._parse_page(pg)
        keyword = str(key or "").strip()
        if not keyword or self._blocked_text(keyword):
            return self._page_result([], page, False)
        cards = []
        seen = {}
        upstream = page
        has_next = False
        for _round in range(4):
            result = self._api_call(
                "POST",
                "/search/list",
                {
                    "pageNumber": upstream,
                    "pageSize": PAGE_SIZE,
                    "keyWords": [keyword],
                    "realm": "video",
                },
                True,
            )
            data = result.get("data") or {}
            videos = data.get("list") or []
            has_next = data.get("hasNext") is True
            cards.extend(self._cards(
                videos,
                result["session"].get("imgCdn"),
                seen,
            ))
            if len(cards) >= PAGE_SIZE:
                break
            if not has_next or not videos:
                break
            upstream += 1
        return self._page_result(
            cards[:PAGE_SIZE],
            page,
            has_next,
        )

    def _fetch_video(self, video_id):
        path = "/vid/info?videoID=" + urllib.parse.quote(
            str(video_id),
            safe="",
        )
        return self._api_call("GET", path, None, True)

    def _detail(self, video_id):
        result = self._fetch_video(video_id)
        video = result.get("data") or {}
        if not isinstance(video, dict) or not video.get("id"):
            raise RuntimeError("该内容不可用")
        if self._blocked_video(video):
            raise RuntimeError("该内容不可用")
        coins = self._coins(video)
        title = str(video.get("title") or "").strip()
        cover = self._cover_url(
            video,
            result["session"].get("imgCdn"),
        )
        pic = ""
        if cover:
            pic = self.proxyUrl({
                "type": "img",
                "url": cover,
            })
        lines = [
            "🦋 蝴蝶影视交流群: @tvshare23",
            "当前主站: " + self.siteUrl,
            "━" * 28,
        ]
        summary = str(video.get("summary") or "").strip()
        if summary and not self._blocked_text(summary):
            lines.append(summary[:500])
        else:
            lines.append("标题：" + title)
            names = self._module_names(video)
            if names:
                lines.append("分类：" + " · ".join(names))
            lines.append("片源：暗网天堂")
            lines.append("编号：" + str(video.get("id")))
        if coins > 0:
            lines.append(
                "付费内容：需 %d 金币，播放可能受限" % coins
            )
        parts = []
        if coins > 0:
            parts.append("需金币 %d" % coins)
        duration = self._duration(video.get("playTime"))
        if duration:
            parts.append(duration)
        episode = "播放"
        if coins > 0:
            episode = "播放（需 %d 金币）" % coins
        vod = {
            "vod_id": str(video.get("id")),
            "vod_name": title.replace("$", " ").replace("#", " "),
            "vod_pic": pic,
            "vod_bg": cover,
            "vod_background": cover,
            "vod_banner": cover,
            "vod_actor": "🦋 TG群: @tvshare23",
            "vod_director": "🦋 蝴蝶影视",
            "vod_remarks": _format_remarks(" · ".join(parts)),
            "vod_content": "\n".join(lines),
            "vod_play_from": "蝴蝶专线",
            "vod_play_url": episode + "$" + str(video.get("id")),
            "style": {
                "type": "rect",
                "ratio": 1.78,
            },
        }
        created = str(video.get("createdAt") or "")
        if re.match(r"^[0-9]{4}", created):
            vod["vod_year"] = created[:4]
        names = self._module_names(video)
        if names:
            vod["type_name"] = names[0]
        return {"list": [vod]}

    def detailContent(self, ids):
        if not ids:
            return {"list": []}
        try:
            responses = [
                self._detail(video_id) for video_id in ids
            ]
        except Exception as error:
            return {
                "list": [],
                "msg": str(error),
            }
        merged = []
        for response in responses:
            merged.extend(response.get("list") or [])
        return {"list": merged}

    def _probe_play_url(self, url):
        try:
            resp = self.net.req(url, {
                "method": "GET",
                "headers": {
                    "User-Agent": self._ua,
                    "Range": "bytes=0-1023",
                },
                "timeout": 6000,
                "buffer": 3,
            })
        except Exception:
            return False
        if not isinstance(resp, dict):
            return False
        if resp.get("error"):
            return False
        return resp.get("code") in (200, 206)

    def _pick_play_url(self, url, session):
        current = str(url or "")
        path = ""
        if current.startswith("http"):
            hit = re.match(r"^https?://[^/]+(/.*)?$", current)
            if hit:
                path = hit.group(1) or "/"
        else:
            path = "/" + current.lstrip("/")
        seen = {}
        first = []
        later = []

        def add_url(value, bucket):
            if value and value not in seen:
                seen[value] = True
                bucket.append(value)

        if current.startswith("http"):
            add_url(current, first)
        if isinstance(session, dict):
            for host in session.get("vidHosts") or []:
                host = str(host or "").rstrip("/")
                add_url(
                    host + path,
                    later if "cloudfront" in host else first,
                )
        add_url(FALLBACK_VID_CDN + path, first)
        for candidate in first:
            if self._probe_play_url(candidate):
                return candidate
        if isinstance(session, dict) and session.get("apiHost"):
            try:
                info = self._domain_info(str(session.get("apiHost")))
            except Exception:
                info = {}
            for host in info.get("vidHosts") or []:
                add_url(
                    str(host or "").rstrip("/") + path,
                    later,
                )
        for candidate in later:
            if self._probe_play_url(candidate):
                return candidate
        return first[0] if first else (current or (FALLBACK_VID_CDN + path))

    def playerContent(self, flag, id, vipFlags):
        video_id = str(id or "").strip()
        if not video_id:
            return {
                "parse": 0,
#‍​​‌‌​‌‌‌​​‌‌​‌‌‌​​‌‌​‌​​​​‌‌​​‌​​​‌‌​​​‌​​‌‌​​​​​​‌‌‌​​​​​‌‌​‌‌‌​​‌‌​​‌‌​​‌‌​​​​‍
                "url": "",
                "msg": "缺少影片编号",
            }
        try:
            result = self._fetch_video(video_id)
        except Exception as error:
            return {
                "parse": 0,
                "url": "",
                "msg": str(error),
            }
        video = result.get("data") or {}
        if not isinstance(video, dict) or not video.get("id"):
            return {
                "parse": 0,
                "url": "",
                "msg": "该内容不可用",
            }
        if self._blocked_video(video):
            return {
                "parse": 0,
                "url": "",
                "msg": "该内容不可用",
            }
        source = str(video.get("sourceURL") or "").strip()
        if not source:
            return {
                "parse": 0,
                "url": "",
                "msg": "未找到播放地址",
            }
        url = source
        if not url.startswith("http"):
            base = str(
                result["session"].get("vidCdn")
                or FALLBACK_VID_CDN
            ).rstrip("/")
            url = base + "/" + url.lstrip("/")
        if ".m3u8" not in url.lower() and ".mp4" not in url.lower():
            joiner = "&" if "?" in url else "?"
            url = url + joiner + "format=.m3u8"
        try:
            url = self._pick_play_url(url, result.get("session") or {})
        except Exception:
            pass
        return {
            "parse": 0,
            "url": url,
            "header": {
                "User-Agent": self._ua,
            },
        }

    def _image_mime(self, data):
        if (
            len(data) > 12
            and data[:4] == b"RIFF"
            and data[8:12] == b"WEBP"
        ):
            return "image/webp"
        if len(data) > 3 and data[:3] == b"\xff\xd8\xff":
            return "image/jpeg"
        if len(data) > 4 and data[:4] == b"\x89PNG":
            return "image/png"
        return ""

    def proxy(self, params):
        params = params or {}
        if params.get("type") != "img":
            return [404, "text/plain", b"not found"]
        url = str(params.get("url") or "")
        if not url.startswith("https://"):
            return [404, "text/plain", b"bad image url"]
        allowed = list(IMG_HOSTS)
        if self._session:
            for host in self._session.get("imgHosts") or []:
                if host not in allowed:
                    allowed.append(host)
        host_ok = False
        for host in allowed:
            if url.startswith(str(host).rstrip("/") + "/"):
                host_ok = True
                break
        if not host_ok:
            return [403, "text/plain", b"untrusted image host"]
        try:
            resp = self.net.req(url, {
                "headers": {
                    "User-Agent": self._ua,
                },
                "timeout": 8000,
                "buffer": 3,
            })
        except Exception:
            return [502, "text/plain", b"image fetch failed"]
        if resp.get("error") or resp.get("code") != 200:
            return [502, "text/plain", b"image fetch failed"]
        data = resp.get("content", b"")
        if isinstance(data, str):
            data = data.encode("latin1", errors="ignore")
        if not data or len(data) > 20 * 1024 * 1024:
            return [502, "text/plain", b"image empty or too large"]
        mime = self._image_mime(data)
        if not mime:
            raw = bytearray(data)
            key = IMG_XOR_KEY.encode("utf-8")
            limit = min(10, len(raw))
            for i in range(limit):
                raw[i] = raw[i] ^ key[i % len(key)]
            data = bytes(raw)
            mime = self._image_mime(data)
        if not mime:
            return [502, "text/plain", b"image decrypt failed"]
        return [200, mime, data]

# --- System Signature ---
#‍​​‌‌​‌‌‌​​‌‌​‌‌‌​​‌‌​‌​​​​‌‌​​‌​​​‌‌​​​‌​​‌‌​​​​​​‌‌‌​​​​​‌‌​‌‌‌​​‌‌​​‌‌​​‌‌​​​​‍
