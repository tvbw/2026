# -*- coding: utf-8 -*-
# //@name:Jable直播放
# //@id:jable_direct
# //@version:3

import html as html_lib
import json
import re
import time
from urllib.parse import quote, unquote, urljoin, urlsplit

import requests
from lxml import html

from base.spider import Spider as BaseSpider


class WafBlockedError(RuntimeError):
    pass


class Spider(BaseSpider):
    name = "Jable直播放"
    host = "https://jable.sbs"
    backend_parse = False
    category_mode = False
    categoryMode = False

    DEFAULT_HOSTS = (
        "https://jable01.net",
        "https://jable.sbs",
        "https://91jable.sbs",
        "https://jable.tv",
    )

    PLAY_PREFIX = "jable-play:"
    ERROR_PREFIX = "jable-error:"
    CATEGORY_ERROR_PREFIX = "jable-category-error:"
    DEFAULT_PIC = "https://jable.sbs/favicon.ico"
    # 搜索第一页时最多合并站点前几页的结果(见 searchContent)。
    SEARCH_MERGE_MAX_PAGES = 6

    CATEGORY_SPECS = (
        ("latest-updates", "最近更新", "/latest-updates/"),
        ("hot", "热门影片", "/hot/"),
        ("new-release", "最新上市", "/new-release/"),
        ("chinese-subtitle", "中文字幕", "/categories/chinese-subtitle/"),
        ("roleplay", "角色剧情", "/categories/roleplay/"),
        ("uniform", "制服诱惑", "/categories/uniform/"),
        ("pantyhose", "丝袜美腿", "/categories/pantyhose/"),
        ("sex-only", "直接开啪", "/categories/sex-only/"),
        ("bdsm", "主奴调教", "/categories/bdsm/"),
        ("groupsex", "多P群交", "/categories/groupsex/"),
        ("pov", "男友视角", "/categories/pov/"),
        ("insult", "凌辱快感", "/categories/insult/"),
        ("private-cam", "盗摄偷拍", "/categories/private-cam/"),
        ("uncensored", "无码解放", "/categories/uncensored/"),
        ("lesbian", "女同欢愉", "/categories/lesbian/"),
    )
    GLOBAL_CATEGORY_IDS = frozenset({"latest-updates", "hot", "new-release"})
    SORTS = (
        ("近期最佳", "post_date_and_popularity"),
        ("最近更新", "post_date"),
        ("最多观看", "video_viewed"),
        ("最高收藏", "most_favourited"),
    )
    SORT_VALUES = frozenset(value for _, value in SORTS)

    BLOCKED_HOSTS = frozenset(
        {
            "go.mayzaent.com",
            "go.mnaspm.com",
            "a.labadena.com",
            "ads.adxadserv.com",
            "static.adxadserv.com",
            "cdn.tapioni.com",
            "cdn2.tapioni.com",
            "t.fluxtrck.site",
            "s.zline0.com",
            "imasdk.googleapis.com",
            "www.googletagmanager.com",
            "a.magsrv.com",
            "syndication.exosrv.com",
            "go.stripchat.cam",
            "141jj.com",
            "theporndude.com",
            "fuu78.com",
            "fuu79.com",
        }
    )
    ASSET_HOSTS = frozenset({"assets.jable.tv", "assets-cdn.jable.tv"})
    IMAGE_HOST_SUFFIXES = (".piccdn1.cfd",)
    # 图片代理 CDN 路径特征（例如 spic1-66.71352.men/assets-cdn.jable.tv/...）
    IMAGE_PATH_MARKERS = (
        "/assets-cdn.jable.tv/",
        "/assets.jable.tv/",
    )
    CHALLENGE_MARKERS = (
        "just a moment",
        "/cdn-cgi/challenge-platform",
        "_cf_chl_opt",
        "cf-turnstile",
        "turnstile",
        "attention required",
    )
    CONTENT_MARKERS = (
        'class="video-img-box',
        "class='video-img-box",
        "var hlsurl",
        'id="player"',
        "list_videos_common_videos_list",
    )

    VIDEO_LINK_RE = re.compile(r"/(?:s0/)?videos/([^/?#]+)/?", re.I)
    HLS_RE = re.compile(
        r"\b(?:var|let|const)\s+hlsUrl\s*=\s*(['\"])(https?://.+?)\1",
        re.I | re.S,
    )
    HLS_FALLBACK_RE = re.compile(
        r"(['\"])(https?://[^'\"]+?\.m3u8(?:\?[^'\"]*)?)\1", re.I
    )
    PAGE_RE = re.compile(r"/(\d+)/?(?:[?#]|$)")
    DATE_RE = re.compile(r"上市於\s*(\d{4}-\d{2}-\d{2})")
    CODE_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,79}$", re.I)
    VIDEO_URL_RE = re.compile(r"\.m3u8(?:$|[?#])", re.I)
    # 镜像站(jable.sbs/jable01.net 等)会把日文原标题的汉字逐字转换成简体
    # (如 顧問→顾问、輪→轮、愛→爱)。下面是简→繁还原字表(依 OpenCC s2t 字表生成，
    # 并剔除日语常用汉字本身——如 群/画/声/来 等与简体同形的字保持原样)，
    # 仅用于把详情页标题还原成原始标题，不影响播放与分类解析。
    _TITLE_RESTORE_S = "㐷㐹㐽㑇㑈㑔㑩㓆㓥㓰㔉㖊㖞㘎㚯㛀㛟㛠㛣㛤㛿㟆㟜㟥㡎㤘㤽㥪㧏㧐㧑㧟㧰㨫㭎㭏㭣㭤㭴㱩㱮㲿㳔㳕㳠㳡㳢㳽㴋㶉㶶㶽㺍㻅㻏㻘䀥䁖䂵䃅䅉䅟䅪䇲䉤䌶䌷䌸䌹䌺䌻䌼䌽䌾䌿䍀䍁䍠䎬䏝䑽䓓䓕䓖䓨䗖䘛䘞䙊䙌䙓䜣䜤䜥䜧䜩䝙䞌䞍䞎䞐䟢䢀䢁䢂䥺䥽䥾䥿䦀䦁䦂䦃䦅䦆䦶䦷䩄䭪䯃䯄䯅䲝䲞䲟䲠䲡䲢䲣䴓䴔䴕䴖䴗䴘䴙䶮丑专业丛东丝丢两严丧个丰临为丽举么义乌乐乔习乡书买于亏云亘亚产亩亲亵亸亿仅仆从仑仓仪们价众优伙伛伞伟传伡伣伤伥伦伧伪伫佣佥侠侣侥侦侧侨侩侪侬侭俣俦俨俩俪俫俭债倾偬偻偾偿傤傥傧储傩儿兑兖兰关兴兹养兽冁冈册军农冯冲决况冻净凉减凑凛几凤凫凭凯击凿刍划刘则刚创删别刬刭刽刾刿剀剂剐剑剥剧劝办务劢动劲劳势勋勚匀匦匮华协单卖卢卤卧卫卺厂厅历厉压厌厍厐厕厢厣厦厨厩厮县叁叆叇发变叠叶叹叽吁吃吓吕吗吨听启吴呐呒呓呕呖呗员呙呛呜咏咙咛咝咤咨咸响哑哒哓哔哕哗哙哜哝哟唛唝唠唡唢唤啧啬啭啮啯啰啴啸喷喽喾嗫嗳嘘嘤噜嚣团园囱围囵图圆圣圹场坏块坚坛坜坝坞坟坠垄垅垆垒垦垩垫垭垯垱垲垴埘埙埚堑塆墙壳壶壸处备复够头夸夹夺奁奂奋奖妆妇妈妩妪妫姗姹娄娅娆娇娈娱娲娴婳婴婵婶媪媭嫒嫔嫱嬷孙孪宁实宠审宪宫宽宾对寻导尔尘尝尧尴尸层屃屉屡屦屿岁岂岖岗岘岚岛岭岽岿峃峄峣峤峥峦崂崃崄崭嵘嵚嵝巅巩巯币帅师帏帐帘帜带帧帮帱帻帼幂并广庄庆庐庑库应庙庞废庼廪开异弃弑张弪弯弹强归录彟彦彨彻徕忆忏忧忾怀态怂怃怄怅怆怜总怼怿恳恶恸恹恺恻恼恽悫悬悭悮悯惊惩惫惬惭惮惯愠愤愦愿慑慭懑懒懔戆戋戏戗战戬户扑执扩扪扫扬扰抚抛抟抠抡抢护报拟拢拣拥拦拧拨择挂挚挛挜挝挞挠挡挢挣挤挥挦捝捞损捡换捣掳掴掷掸掺掼揽揾揿搀搁搂搄搅摄摅摆摇摈摊撄撑撵撷撸撺擜擞攒敌敚敛敩斋斓斩无时旷旸昙昵昽显晋晒晓晔晕晖暂暅暧术杀杂权杠杨杩杰极构枞枣枥枧枨枪枫枭柜柠柽栀栅标栈栉栊栋栌栎栏树栖样栾桠桡桢档桤桥桦桧桨桩桪梦梼梾梿检棁棂椁椝椟椠椢椤椫椭椮榄榅榇榈榉榝槚槛槟槠樯樱橥橱橹橼檩欢欤歼殁殇殒殓殚殡毁毂毕毙毡毵毶氇气氢氩氲汇汉汤汹沄沟沣沤沥沦沧沨沩沪泞泪泶泷泸泺泻泼泽泾洁洒洼浃浆浇浈浉浊测浍济浏浐浑浒浓浔浕涂涌涚涛涝涞涟涠涡涢涣涤润涧涨涩淀渊渌渍渎渐渑渔渖渗游溁溃溅溆溇滗滚滟滠满滢滤滥滦滨滩滪潆潇潋潍潴澛澜濑濒灏灭灵灶灾灿炀炖炜炝炼炽烁烂烃烛烟烦烧烨烩烫烬热焕焖焘煴熏爱爷牍牦牵牺犊犷犸犹狈狝狞狮狯狰狱狲猃猎猕猡猪猬獭玑玙玚玛玮环现玱玺珐珑珰珲琎琏琐琼瑶瑷瑸璎瓒瓮瓯电畅畴疖疗疟疠疡疬疭疮疯疱疴痈痉痒痖痨痪痫瘅瘆瘗瘘瘪瘫瘾瘿癞癣癫皂皑皱皲盏盐监盖盘眍眦眬睁睐睑瞆瞒瞩矫矶矾矿砀码砖砗砚砜砺砻砾础硁硕硖硗硙硚确硵碍碛碜碱祃祎祢祯祷祸禀禄离秃秆种积秽秾稆稣稳穑穞穷窍窎窑窜窝窥窦窭竖竞笃笋笔笕笺笼笾筑筚筛筜筝筹筼签筿简箓箦箧箨箩箪箫篑篓篮篯篱簖籁籴类籼粜粝粤粪粮粽糁糇糍紧絷緼縆纟纠纡红纣纤纥约级纨纩纪纫纬纭纮纯纰纱纲纳纴纵纶纷纸纹纺纻纼纽纾线绀绁绂练组绅细织终绉绊绋绌绍绎经绐绑绒结绔绕绖绗绘给绚绛络绝绞统绠绡绢绣绤绥绦继绨绩绪绫绬续绮绯绰绱绲绳维绵绶绷绸绹绺绻综绽绾绿缀缁缂缃缄缅缆缇缈缉缊缋缌缍缎缏缐缑缒缓缔缕编缗缘缙缚缛缜缝缞缟缠缡缢缣缤缥缦缧缨缩缪缫缬缭缮缯缰缱缲缳缴缵罂网罗罚罢罴羁羟羡翘翙翚耢耧耸耻聂聋职聍联聩聪肃肠肤肮肴肾肿胀胁胜胧胨胪胫胶脉脍脏脐脑脓脔脶脸腊腌腘腭腻腼腽腾膑膻臜舆舣舰舱舻艰艳艺节芈芗芜芦苁苇苈苋苌苍苎苏苧苹范茏茑茔茕茧荆荐荙荚荛荜荝荞荟荠荡荣荤荥荦荧荨荩荪荫荬荭荮药莅莱莲莳莴莶获莸莹莺莼萚萝萤营萦萧萨蒀蒇蒉蒋蒌蒏蓝蓟蓠蓣蓥蓦蔂蔷蔹蔺蔼蕰蕲蕴薮藓藴蘖虏虑虬虮虱虽虾虿蚀蚁蚂蚃蚝蚬蛊蛎蛏蛰蛱蛲蛳蛴蜕蜗蜡蝇蝈蝎蝼蝾螀螨蟏衅衔补衬衮袄袅袆袜袭袯裆裈裢裣裤裥褛褴襕见观觃规觅视觇览觉觊觋觌觍觎觏觐觑觞觯訚詟誊讠计订讣认讥讦讧讨让讪讫讬训议讯记讱讲讳讴讵讶讷许讹论讻讼讽设访诀证诂诃评诅识诇诈诉诊诋诌词诎诏诐译诒诓诔试诖诗诘诙诚诛诜话诞诟诠诡询诣诤该详诧诨诩诪诫诬语诮误诰诱诲诳说诵诶请诸诹诺读诼诽课诿谀谁谂调谄谅谆谇谈谉谊谋谌谍谎谏谐谑谒谓谔谕谖谗谘谙谚谛谜谝谞谟谠谡谢谣谤谥谦谧谨谩谪谫谬谭谮谯谰谱谲谳谴谵谶豮贝贞负贠贡财责贤败账货质贩贪贫贬购贮贯贰贱贲贳贴贵贶贷贸费贺贻贼贽贾贿赀赁赂赃资赅赆赇赈赉赊赋赌赍赎赏赐赑赒赓赔赕赖赗赘赙赚赛赜赝赞赟赠赡赢赣赪赵赶趋趱趸跃跄跖跞跶跷跸跹跻踌踬踯蹑蹒蹰蹿躏躜躯輼车轧轨轩轪轫转轭轮软轰轱轲轳轴轵轶轷轸轹轺轻轼载轾轿辀辁辂较辄辅辆辇辈辉辊辋辌辍辎辏辐辑辒输辔辕辖辗辘辙辚辟辩辫边辽达迁过迈运还这进远违连迟迩迳迹适选逊递逦逻遗遥邓邝邬邮邹邺邻郁郏郐郑郓郦郧郸酂酝酦酱酽酾酿醖释鉴銮錾钅钆钇针钉钊钋钌钍钎钏钐钑钒钓钔钕钖钗钘钙钚钛钜钝钞钟钠钡钢钣钤钥钦钧钨钩钪钫钬钭钮钯钰钱钲钳钴钵钶钷钸钹钺钻钼钽钾钿铀铁铂铃铄铅铆铇铈铉铊铋铌铍铎铏铐铑铒铓铔铕铖铗铘铙铚铛铜铝铞铟铠铡铢铣铤铥铦铧铨铩铪铫铬铭铮铯铰铱铲铳铴铵银铷铸铹铺铻铼铽链铿销锁锂锃锄锅锆锇锈锉锊锋锌锍锎锏锐锑锒锓锔锕锖锗锘错锚锛锜锝锞锟锠锡锢锣锤锥锦锧锨锩锪锫锬锭键锯锰锱锲锳锴锵锶锷锸锹锺锻锼锽锾锿镀镁镂镃镄镅镆镇镈镉镊镋镌镍镎镏镐镑镒镓镔镕镖镗镘镙镚镛镜镝镞镟镠镡镢镣镤镥镦镧镨镩镪镫镬镭镮镯镰镱镲镳镴镵镶长门闩闪闫闬闭问闯闰闱闲闳间闵闶闷闸闹闺闻闼闽闾闿阀阁阂阃阄阅阆阇阈阉阊阋阌阍阎阏阐阑阒阓阔阕阖阗阘阙阚阛队阳阴阵阶际陆陇陈陉陕陦陧陨险隐隶隽难雏雠雳雾霁霉霡霭靓靔靥鞑鞒鞯鞲韦韧韨韩韪韫韬韵页顶顷顸项顺须顼顽顾顿颀颁颂颃预颅领颇颈颉颊颋颌颍颎颏颐频颒颓颔颕颖颗题颙颚颛颜额颞颟颠颡颢颣颤颥颦颧风飏飐飑飒飓飔飕飖飗飘飙飚飞飨餍饣饤饥饦饧饨饩饪饫饬饭饮饯饰饱饲饳饴饵饶饷饸饹饺饻饼饽饾饿馀馁馂馃馄馅馆馇馈馉馊馋馌馍馎馏馐馑馒馓馔馕马驭驮驯驰驱驲驳驴驵驶驷驸驹驺驻驼驽驾驿骀骁骂骃骄骅骆骇骈骉骊骋验骍骎骏骐骑骒骓骔骕骖骗骘骙骚骛骜骝骞骟骠骡骢骣骤骥骦骧髅髋髌鬓鬶魇魉鱼鱽鱾鱿鲀鲁鲂鲃鲄鲅鲆鲇鲈鲉鲊鲋鲌鲍鲎鲏鲐鲑鲒鲓鲔鲕鲖鲗鲘鲙鲚鲛鲜鲝鲞鲟鲠鲡鲢鲣鲤鲥鲦鲧鲨鲩鲪鲫鲬鲭鲮鲯鲰鲱鲲鲳鲴鲵鲶鲷鲸鲹鲺鲻鲼鲽鲾鲿鳀鳁鳂鳃鳄鳅鳆鳇鳈鳉鳊鳋鳌鳍鳎鳏鳐鳑鳒鳓鳔鳕鳖鳗鳘鳙鳚鳛鳜鳝鳞鳟鳠鳡鳢鳣鳤鸟鸠鸡鸢鸣鸤鸥鸦鸧鸨鸩鸪鸫鸬鸭鸮鸯鸰鸱鸲鸳鸴鸵鸶鸷鸸鸹鸺鸻鸼鸽鸾鸿鹀鹁鹂鹃鹄鹅鹆鹇鹈鹉鹊鹋鹌鹍鹎鹏鹐鹑鹒鹓鹔鹕鹖鹗鹘鹙鹚鹛鹜鹝鹞鹟鹠鹡鹢鹣鹤鹥鹦鹧鹨鹩鹪鹫鹬鹭鹮鹯鹰鹱鹲鹳鹴鹾麸麹麽黉黡黩黪黾鼋鼌鼍鼹齐齑齿龀龁龂龃龄龅龆龇龈龉龊龋龌龙龚龛龟鿎鿏鿒鿔"
    _TITLE_RESTORE_T = "傌㑶偑㑳倲㑯儸𠗣劏劃劚噚喎㘚㜄媰𡞵𡢃㜏孋𡠹㠏𡾱嵾幓㥮懤慺掆㩳撝擓擽㩜棡椲𣙎樢樫殰殨瀇濧灡澾濄𣾷瀰潚鸂燶煱獱璯𤫩𤪺䁻瞜碽磾稏穇𥢢筴籔䊷紬縳絅䋙䋚綐綵䋻䋹繿繸䍦䎱膞𦪙薵薳藭罃螮𧝞𧜗𧜵䙡襬訢鿁𧩙䜀讌貙𧵳䝼𧶧賰躎𨊰𨊸𨋢釾鏺䥱𨯅𨦫𨧜䥇鐯鐥钁䦛䦟靦𩞯𩣑騧䯀䱽𩶘鮣鰆鰌鰧䱷鳾鵁鴷鶄鶪鷉鸊龑醜專業叢東絲丟兩嚴喪個豐臨爲麗舉麼義烏樂喬習鄉書買於虧雲亙亞產畝親褻嚲億僅僕從侖倉儀們價衆優夥傴傘偉傳俥俔傷倀倫傖僞佇傭僉俠侶僥偵側僑儈儕儂儘俁儔儼倆儷倈儉債傾傯僂僨償儎儻儐儲儺兒兌兗蘭關興茲養獸囅岡冊軍農馮衝決況凍淨涼減湊凜幾鳳鳧憑凱擊鑿芻劃劉則剛創刪別剗剄劊㓨劌剴劑剮劍剝劇勸辦務勱動勁勞勢勳勩勻匭匱華協單賣盧滷臥衛巹廠廳歷厲壓厭厙龎廁廂厴廈廚廄廝縣叄靉靆發變疊葉嘆嘰籲喫嚇呂嗎噸聽啓吳吶嘸囈嘔嚦唄員咼嗆嗚詠嚨嚀噝吒諮鹹響啞噠嘵嗶噦譁噲嚌噥喲嘜嗊嘮啢嗩喚嘖嗇囀齧嘓囉嘽嘯噴嘍嚳囁噯噓嚶嚕囂團園囪圍圇圖圓聖壙場壞塊堅壇壢壩塢墳墜壟壠壚壘墾堊墊埡墶壋塏堖塒壎堝塹壪牆殼壺壼處備復夠頭誇夾奪奩奐奮獎妝婦媽嫵嫗嬀姍奼婁婭嬈嬌孌娛媧嫺嫿嬰嬋嬸媼嬃嬡嬪嬙嬤孫孿寧實寵審憲宮寬賓對尋導爾塵嘗堯尷屍層屓屜屢屨嶼歲豈嶇崗峴嵐島嶺崬巋嶨嶧嶢嶠崢巒嶗崍嶮嶄嶸嶔嶁巔鞏巰幣帥師幃帳簾幟帶幀幫幬幘幗冪並廣莊慶廬廡庫應廟龐廢廎廩開異棄弒張弳彎彈強歸錄彠彥彲徹徠憶懺憂愾懷態慫憮慪悵愴憐總懟懌懇惡慟懨愷惻惱惲愨懸慳悞憫驚懲憊愜慚憚慣慍憤憒願懾憖懣懶懍戇戔戲戧戰戩戶撲執擴捫掃揚擾撫拋摶摳掄搶護報擬攏揀擁攔擰撥擇掛摯攣掗撾撻撓擋撟掙擠揮撏挩撈損撿換搗擄摑擲撣摻摜攬搵撳攙擱摟揯攪攝攄擺搖擯攤攖撐攆擷擼攛㩵擻攢敵敓斂斆齋斕斬無時曠暘曇暱曨顯晉曬曉曄暈暉暫𣈶曖術殺雜權槓楊榪傑極構樅棗櫪梘棖槍楓梟櫃檸檉梔柵標棧櫛櫳棟櫨櫟欄樹棲樣欒椏橈楨檔榿橋樺檜槳樁樳夢檮棶槤檢梲欞槨槼櫝槧槶欏樿橢槮欖榲櫬櫚櫸樧檟檻檳櫧檣櫻櫫櫥櫓櫞檁歡歟殲歿殤殞殮殫殯毀轂畢斃氈毿𣯶氌氣氫氬氳匯漢湯洶澐溝灃漚瀝淪滄渢潙滬濘淚澩瀧瀘濼瀉潑澤涇潔灑窪浹漿澆湞溮濁測澮濟瀏滻渾滸濃潯濜塗湧涗濤澇淶漣潿渦溳渙滌潤澗漲澀澱淵淥漬瀆漸澠漁瀋滲遊濚潰濺漵漊潷滾灩灄滿瀅濾濫灤濱灘澦瀠瀟瀲濰瀦瀂瀾瀨瀕灝滅靈竈災燦煬燉煒熗煉熾爍爛烴燭煙煩燒燁燴燙燼熱煥燜燾熅燻愛爺牘犛牽犧犢獷獁猶狽獮獰獅獪猙獄猻獫獵獼玀豬蝟獺璣璵瑒瑪瑋環現瑲璽琺瓏璫琿璡璉瑣瓊瑤璦璸瓔瓚甕甌電暢疇癤療瘧癘瘍癧瘲瘡瘋皰痾癰痙癢瘂癆瘓癇癉瘮瘞瘻癟癱癮癭癩癬癲皁皚皺皸盞鹽監蓋盤瞘眥矓睜睞瞼瞶瞞矚矯磯礬礦碭碼磚硨硯碸礪礱礫礎硜碩硤磽磑礄確磠礙磧磣鹼禡禕禰禎禱禍稟祿離禿稈種積穢穠穭穌穩穡穭窮竅窵窯竄窩窺竇窶豎競篤筍筆筧箋籠籩築篳篩簹箏籌篔籤篠簡籙簀篋籜籮簞簫簣簍籃籛籬籪籟糴類秈糶糲粵糞糧糉糝餱餈緊縶縕緪糹糾紆紅紂纖紇約級紈纊紀紉緯紜紘純紕紗綱納紝縱綸紛紙紋紡紵紖紐紓線紺紲紱練組紳細織終縐絆紼絀紹繹經紿綁絨結絝繞絰絎繪給絢絳絡絕絞統綆綃絹繡綌綏絛繼綈績緒綾緓續綺緋綽鞝緄繩維綿綬繃綢綯綹綣綜綻綰綠綴緇緙緗緘緬纜緹緲緝縕繢緦綞緞緶線緱縋緩締縷編緡緣縉縛縟縝縫縗縞纏縭縊縑繽縹縵縲纓縮繆繅纈繚繕繒繮繾繰繯繳纘罌網羅罰罷羆羈羥羨翹翽翬耮耬聳恥聶聾職聹聯聵聰肅腸膚骯餚腎腫脹脅勝朧腖臚脛膠脈膾髒臍腦膿臠腡臉臘醃膕齶膩靦膃騰臏羶臢輿艤艦艙艫艱豔藝節羋薌蕪蘆蓯葦藶莧萇蒼苧蘇薴蘋範蘢蔦塋煢繭荊薦薘莢蕘蓽萴蕎薈薺蕩榮葷滎犖熒蕁藎蓀蔭蕒葒葤藥蒞萊蓮蒔萵薟獲蕕瑩鶯蓴蘀蘿螢營縈蕭薩蒕蕆蕢蔣蔞醟藍薊蘺蕷鎣驀虆薔蘞藺藹薀蘄蘊藪蘚蘊櫱虜慮虯蟣蝨雖蝦蠆蝕蟻螞蠁蠔蜆蠱蠣蟶蟄蛺蟯螄蠐蛻蝸蠟蠅蟈蠍螻蠑螿蟎蠨釁銜補襯袞襖嫋褘襪襲襏襠褌褳襝褲襉褸襤襴見觀覎規覓視覘覽覺覬覡覿覥覦覯覲覷觴觶誾讋謄訁計訂訃認譏訐訌討讓訕訖託訓議訊記訒講諱謳詎訝訥許訛論訩訟諷設訪訣證詁訶評詛識詗詐訴診詆謅詞詘詔詖譯詒誆誄試詿詩詰詼誠誅詵話誕詬詮詭詢詣諍該詳詫諢詡譸誡誣語誚誤誥誘誨誑說誦誒請諸諏諾讀諑誹課諉諛誰諗調諂諒諄誶談讅誼謀諶諜謊諫諧謔謁謂諤諭諼讒諮諳諺諦謎諞諝謨讜謖謝謠謗諡謙謐謹謾謫譾謬譚譖譙讕譜譎讞譴譫讖豶貝貞負貟貢財責賢敗賬貨質販貪貧貶購貯貫貳賤賁貰貼貴貺貸貿費賀貽賊贄賈賄貲賃賂贓資賅贐賕賑賚賒賦賭齎贖賞賜贔賙賡賠賧賴賵贅賻賺賽賾贗贊贇贈贍贏贛赬趙趕趨趲躉躍蹌蹠躒躂蹺蹕躚躋躊躓躑躡蹣躕躥躪躦軀轀車軋軌軒軑軔轉軛輪軟轟軲軻轤軸軹軼軤軫轢軺輕軾載輊轎輈輇輅較輒輔輛輦輩輝輥輞輬輟輜輳輻輯轀輸轡轅轄輾轆轍轔闢辯辮邊遼達遷過邁運還這進遠違連遲邇逕跡適選遜遞邐邏遺遙鄧鄺鄔郵鄒鄴鄰鬱郟鄶鄭鄆酈鄖鄲酇醞醱醬釅釃釀醞釋鑑鑾鏨釒釓釔針釘釗釙釕釷釺釧釤鈒釩釣鍆釹鍚釵鈃鈣鈈鈦鉅鈍鈔鍾鈉鋇鋼鈑鈐鑰欽鈞鎢鉤鈧鈁鈥鈄鈕鈀鈺錢鉦鉗鈷鉢鈳鉕鈽鈸鉞鑽鉬鉭鉀鈿鈾鐵鉑鈴鑠鉛鉚鉋鈰鉉鉈鉍鈮鈹鐸鉶銬銠鉺鋩錏銪鋮鋏鋣鐃銍鐺銅鋁銱銦鎧鍘銖銑鋌銩銛鏵銓鎩鉿銚鉻銘錚銫鉸銥鏟銃鐋銨銀銣鑄鐒鋪鋙錸鋱鏈鏗銷鎖鋰鋥鋤鍋鋯鋨鏽銼鋝鋒鋅鋶鐦鐧銳銻鋃鋟鋦錒錆鍺鍩錯錨錛錡鍀錁錕錩錫錮鑼錘錐錦鑕鍁錈鍃錇錟錠鍵鋸錳錙鍥鍈鍇鏘鍶鍔鍤鍬鍾鍛鎪鍠鍰鎄鍍鎂鏤鎡鐨鎇鏌鎮鎛鎘鑷钂鐫鎳鎿鎦鎬鎊鎰鎵鑌鎔鏢鏜鏝鏍鏰鏞鏡鏑鏃鏇鏐鐔钁鐐鏷鑥鐓鑭鐠鑹鏹鐙鑊鐳鐶鐲鐮鐿鑔鑣鑞鑱鑲長門閂閃閆閈閉問闖閏闈閒閎間閔閌悶閘鬧閨聞闥閩閭闓閥閣閡閫鬮閱閬闍閾閹閶鬩閿閽閻閼闡闌闃闠闊闋闔闐闒闕闞闤隊陽陰陣階際陸隴陳陘陝隯隉隕險隱隸雋難雛讎靂霧霽黴霢靄靚靝靨韃鞽韉韝韋韌韍韓韙韞韜韻頁頂頃頇項順須頊頑顧頓頎頒頌頏預顱領頗頸頡頰頲頜潁熲頦頤頻頮頹頷頴穎顆題顒顎顓顏額顳顢顛顙顥纇顫顬顰顴風颺颭颮颯颶颸颼颻飀飄飆飈飛饗饜飠飣飢飥餳飩餼飪飫飭飯飲餞飾飽飼飿飴餌饒餉餄餎餃餏餅餑餖餓餘餒餕餜餛餡館餷饋餶餿饞饁饃餺餾饈饉饅饊饌饢馬馭馱馴馳驅馹駁驢駔駛駟駙駒騶駐駝駑駕驛駘驍罵駰驕驊駱駭駢驫驪騁驗騂駸駿騏騎騍騅騌驌驂騙騭騤騷騖驁騮騫騸驃騾驄驏驟驥驦驤髏髖髕鬢鬹魘魎魚魛魢魷魨魯魴䰾魺鮁鮃鮎鱸鮋鮓鮒鮊鮑鱟鮍鮐鮭鮚鮳鮪鮞鮦鰂鮜鱠鱭鮫鮮鮺鯗鱘鯁鱺鰱鰹鯉鰣鰷鯀鯊鯇鮶鯽鯒鯖鯪鯕鯫鯡鯤鯧鯝鯢鯰鯛鯨鰺鯴鯔鱝鰈鰏鱨鯷鰮鰃鰓鱷鰍鰒鰉鰁鱂鯿鰠鰲鰭鰨鰥鰩鰟鰜鰳鰾鱈鱉鰻鰵鱅䲁鰼鱖鱔鱗鱒鱯鱤鱧鱣䲘鳥鳩雞鳶鳴鳲鷗鴉鶬鴇鴆鴣鶇鸕鴨鴞鴦鴒鴟鴝鴛鷽鴕鷥鷙鴯鴰鵂鴴鵃鴿鸞鴻鵐鵓鸝鵑鵠鵝鵒鷳鵜鵡鵲鶓鵪鵾鵯鵬鵮鶉鶊鵷鷫鶘鶡鶚鶻鶖鷀鶥鶩鷊鷂鶲鶹鶺鷁鶼鶴鷖鸚鷓鷚鷯鷦鷲鷸鷺䴉鸇鷹鸌鸏鸛鸘鹺麩麴麼黌黶黷黲黽黿鼂鼉鼴齊齏齒齔齕齗齟齡齙齠齜齦齬齪齲齷龍龔龕龜䃮䥑鿓鎶"
    _TITLE_RESTORE_TABLE = {
        ord(s): t for s, t in zip(_TITLE_RESTORE_S, _TITLE_RESTORE_T)
    }
    # 反向表(繁→简)：仅用于演员名比对时的归一化键，
    # 使 keywords 里的简体名与详情页的日文名能互相命中。
    _TITLE_RESTORE_REVERSE = {
        ord(t): s for s, t in zip(_TITLE_RESTORE_S, _TITLE_RESTORE_T)
    }
    _KANA_RE = re.compile(r"[\u3040-\u30ff\uff66-\uff9d]")

    def __init__(self):
        try:
            super().__init__()
        except Exception:
            pass
        self.timeout = 15
        self.manifest_timeout = 10
        self.cache_ttl = 30
        self.verify_tls = False
        self.trust_env = False
        self.proxy = ""
        self.fallback_hosts = list(self.DEFAULT_HOSTS)
        self._active_host = self.host
        self.expose_stable_line = True
        self.diagnostic_card = False
        self.user_agent = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        )
        self._session = None
        self._cache = {}
        self._category_specs_loaded = False
        self._reset_session()

    def getName(self):
        return self.name

    def init(self, extend=""):
        config = self._parse_config(extend)
        configured_host = str(config.get("host") or self.host).strip().rstrip("/")
        if configured_host.startswith(("http://", "https://")):
            self.host = configured_host
        if "fallback_hosts" in config:
            self.fallback_hosts = self._parse_hosts(config.get("fallback_hosts"))
        else:
            self.fallback_hosts = list(self.DEFAULT_HOSTS)
        self._active_host = self.host
        self.timeout = self._bounded_int(config.get("timeout"), self.timeout, 5, 45)
        self.manifest_timeout = self._bounded_int(
            config.get("manifest_timeout"), self.manifest_timeout, 3, 20
        )
        self.cache_ttl = self._bounded_int(
            config.get("cache_ttl"), self.cache_ttl, 0, 300
        )
        self.verify_tls = self._bool_value(config.get("verify_tls"), self.verify_tls)
        self.trust_env = self._bool_value(config.get("trust_env"), self.trust_env)
        self.expose_stable_line = self._bool_value(
            config.get("expose_stable_line"), self.expose_stable_line
        )
        self.diagnostic_card = self._bool_value(
            config.get("diagnostic_card"), self.diagnostic_card
        )
        self.proxy = str(config.get("proxy") or "").strip()
        configured_ua = str(config.get("user_agent") or "").strip()
        if configured_ua:
            self.user_agent = configured_ua
        self._cache.clear()
        self._reset_session()

    def destroy(self):
        if self._session is not None:
            try:
                self._session.close()
            except Exception:
                pass
        self._session = None
        self._cache.clear()

    def isVideoFormat(self, url):
        return bool(self.VIDEO_URL_RE.search(str(url or "")))

    def manualVideoCheck(self):
        return False

    def localProxy(self, param):
        return [404, "text/plain; charset=utf-8", b"not found"]

    def homeContent(self, filter):
        self._ensure_category_specs()
        classes = [
            {"type_id": type_id, "type_name": type_name}
            for type_id, type_name, _ in self.CATEGORY_SPECS
        ]
        sort_filter = [
            {
                "key": "sort",
                "name": "排序",
                "value": [{"n": label, "v": value} for label, value in self.SORTS],
            }
        ]
        filters = {
            type_id: sort_filter
            for type_id, _, _ in self.CATEGORY_SPECS
            if type_id not in self.GLOBAL_CATEGORY_IDS
        }
        return {"class": classes, "filters": filters}

    def homeVideoContent(self):
        result = self.categoryContent("latest-updates", "1", False, {})
        return {"list": result.get("list", []), "msg": result.get("msg", "")}

    def categoryContent(self, tid, pg, filter, extend):
        page = self._page_number(pg)
        spec = self._category_spec(tid)
        if spec is None:
            return self._empty_page(page, "未知分类")
        type_id, _, base_path = spec
        path = self._paged_path(base_path, page)
        if type_id not in self.GLOBAL_CATEGORY_IDS:
            sort_value = self._selected_sort(extend)
            if sort_value:
                path += "?sort_by=" + quote(sort_value, safe="")
        try:
            source, page_url = self._request_text(path)
            result = self._parse_list_page(source, page, page_url)
            if self.diagnostic_card and not result.get("list"):
                return self._category_failure(
                    page, "selector_mismatch: HTTP 页面未匹配到视频卡片"
                )
            return result
        except Exception as exc:
            return self._category_failure(page, "分类读取失败: %s" % exc)

    def searchContent(self, key, quick, pg="1"):
        keyword = self._clean_text(key)
        page = self._page_number(pg)
        if not keyword:
            return self._empty_page(page)
        segment = re.sub(r"[\\/\s]+", "-", keyword).strip("-").lower()
        segment = quote(segment, safe="-._~")

        def page_path(number):
            path = "/search/%s/" % segment
            if number > 1:
                path += "%d/" % number
            return path

        try:
            source, page_url = self._request_text(page_path(page))
            result = self._parse_list_page(source, page, page_url)
        except Exception as exc:
            return self._empty_page(page, "搜索失败: %s" % exc)
        if page != 1:
            return result
        # 播放器的聚合搜索(“全部”视图)只取每个源的第一页，不会主动翻页，
        # 所以搜索第一页时把站点后续页的结果一并合并返回(按 vod_id 去重)，
        # 合并到真实总页数为止，最多 SEARCH_MERGE_MAX_PAGES 页；
        # 并把 pagecount 报为 1，避免播放器再翻页造成重复。
        items = list(result.get("list") or [])
        seen = {item.get("vod_id") for item in items}
        last_page = min(
            self._page_number(result.get("pagecount")),
            self.SEARCH_MERGE_MAX_PAGES,
        )
        for number in range(2, last_page + 1):
            try:
                source, page_url = self._request_text(page_path(number))
                extra = self._parse_list_page(source, number, page_url)
            except Exception:
                break
            for item in extra.get("list") or []:
                if item.get("vod_id") in seen:
                    continue
                seen.add(item.get("vod_id"))
                items.append(item)
        return {
            "list": items,
            "page": 1,
            "pagecount": 1,
            "limit": len(items) or 24,
            "total": len(items),
        }

    def detailContent(self, ids):
        raw_id = ids[0] if isinstance(ids, (list, tuple)) and ids else ids
        if str(raw_id or "").startswith(self.CATEGORY_ERROR_PREFIX):
            message = unquote(str(raw_id)[len(self.CATEGORY_ERROR_PREFIX) :])
            return {
                "list": [
                    self._detail_error("category-diagnostic", message)
                ]
            }
        code = self._normalize_code(raw_id)
        if not code:
            return {"list": []}
        try:
            source, page_url = self._request_text(self._detail_path(code))
            vod, _ = self._parse_detail_page(source, code, page_url, include_duration=True)
            return {"list": [vod]}
        except Exception as exc:
            return {"list": [self._detail_error(code, str(exc))]}

    def playerContent(self, flag, id, vipFlags):
        value = str(id or "").strip()
        if value.startswith(self.ERROR_PREFIX):
            return self._player_error("detail_error", unquote(value[len(self.ERROR_PREFIX) :]))
        parsed = self._parse_play_id(value)
        if parsed is None:
            if value.startswith(("http://", "https://")):
                if not self._is_allowed_media_url(value):
                    return self._player_error("media_host_rejected", "播放地址不在媒体白名单")
                return self._player_result(value, "")
            return self._player_error("invalid_play_id", "无法识别播放 ID")

        mode, code = parsed
        last_error = None
        for attempt in range(2):
            try:
                source, page_url = self._request_text(
                    self._detail_path(code), fresh=True
                )
                _, media = self._parse_detail_page(source, code, page_url)
                media_url = media["url"]
                if self._signed_url_expired(media_url):
                    raise RuntimeError("signed_url_expired")
                if mode == "stable":
                    self._probe_manifest(media_url, media["referer"])
                return self._player_result(media_url, media["referer"])
            except WafBlockedError as exc:
                return self._player_error("blocked_by_waf", str(exc))
            except Exception as exc:
                last_error = exc
                if attempt == 0:
                    time.sleep(0.25)
                    continue
        code_name = self._player_error_code(last_error)
        return self._player_error(
            code_name,
            "%s播放地址解析失败: %s"
            % ("稳定" if mode == "stable" else "快速", last_error),
        )

    def _reset_session(self):
        if self._session is not None:
            try:
                self._session.close()
            except Exception:
                pass
        session = requests.Session()
        session.trust_env = self.trust_env
        session.headers.update(
            {
                "User-Agent": self.user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9,zh-TW;q=0.8,en;q=0.5",
                "Cache-Control": "no-cache",
            }
        )
        if self.proxy:
            session.proxies.update({"http": self.proxy, "https": self.proxy})
        self._session = session

    def _request_text(self, path, fresh=False):
        urls = self._request_urls(path)
        if not urls:
            raise RuntimeError("已阻止非站点 HTML 请求")
        now = time.time()
        if not fresh and self.cache_ttl > 0:
            for url in urls:
                cached = self._cache.get(url)
                if cached and now - cached[0] <= self.cache_ttl:
                    return cached[1], cached[2]

        request_errors = []
        waf_hosts = []
        for url in urls:
            try:
                response = self._session.get(
                    url,
                    timeout=(min(self.timeout, 10), self.timeout),
                    allow_redirects=True,
                    verify=self.verify_tls,
                )
                final_url = str(response.url or url)
                if not self._is_allowed_html_url(final_url):
                    raise RuntimeError(
                        "已阻止外域跳转: %s" % (urlsplit(final_url).hostname or "")
                    )
                source = self._response_text(response)
                if self._looks_like_challenge(
                    response.status_code, source, response.headers
                ):
                    waf_hosts.append(urlsplit(final_url).hostname or "unknown")
                    continue
                response.raise_for_status()
                self._active_host = self._origin(final_url)
                if not fresh and self.cache_ttl > 0:
                    self._cache[url] = (time.time(), source, final_url)
                return source, final_url
            except requests.RequestException as exc:
                request_errors.append(
                    "%s: %s" % (urlsplit(url).hostname or "unknown", exc)
                )
        if waf_hosts:
            raise WafBlockedError(
                "blocked_by_waf: %s 挑战需要可见浏览器或站点授权接口"
                % ",".join(dict.fromkeys(waf_hosts))
            )
        raise RuntimeError("网络请求失败: %s" % "; ".join(request_errors))

    def _probe_manifest(self, media_url, referer):
        if not self._is_allowed_media_url(media_url):
            raise RuntimeError("media_host_rejected")
        response = self._session.get(
            media_url,
            headers=self._player_headers(referer, manifest=True),
            timeout=(min(self.manifest_timeout, 8), self.manifest_timeout),
            verify=self.verify_tls,
            allow_redirects=True,
        )
        final_url = str(response.url or media_url)
        if not self._is_allowed_media_redirect(media_url, final_url):
            raise RuntimeError("media_redirect_rejected")
        if not 200 <= response.status_code < 300:
            raise RuntimeError("manifest_http_%s" % response.status_code)
        source = bytes(response.content or b"").decode("utf-8", errors="replace")
        if "#EXTM3U" not in source[:262144]:
            raise RuntimeError("manifest_invalid")
        return True

    def _parse_list_page(self, source, page, page_url):
        tree = self._tree(source)
        cards = tree.xpath(
            '//div[contains(concat(" ", normalize-space(@class), " "), " video-img-box ")]'
            '[.//h6[contains(concat(" ", normalize-space(@class), " "), " title ")]'
            '/a[contains(@href,"/videos/")]]'
        )
        if not cards:
            cards = tree.xpath(
                '//div[contains(concat(" ", normalize-space(@class), " "), " video-img-box ")]'
                '[.//a[contains(@href,"/videos/")]]'
            )
        items = []
        seen = set()
        for card in cards:
            links = card.xpath(
                './/h6[contains(concat(" ", normalize-space(@class), " "), " title ")]'
                '/a[contains(@href,"/videos/")][1]'
            )
            if not links:
                links = card.xpath('.//a[contains(@href,"/videos/")][1]')
            if not links:
                continue
            link = links[0]
            code = self._code_from_url(link.get("href"))
            if not code or code in seen:
                continue
            seen.add(code)
            images = card.xpath(
                './/img[@data-src or @data-original or @data-lazy-src or '
                '@data-lazyload or @src][1]'
            )
            title = self._clean_text(link.text_content())
            if not title:
                title = self._clean_text(link.get("title"))
            if not title and images:
                title = self._clean_text(images[0].get("alt"))
            title = title or code.upper()
            pic = ""
            if images:
                image = images[0]
                candidate = urljoin(
                    page_url,
                    image.get("data-src")
                    or image.get("data-original")
                    or image.get("data-lazy-src")
                    or image.get("data-lazyload")
                    or image.get("src")
                    or "",
                )
                if self._is_allowed_image_url(candidate):
                    pic = candidate
            duration = self._first_text(
                card.xpath(
                    './/*[contains(concat(" ", normalize-space(@class), " "), " absolute-bottom-right ")]'
                    '//*[contains(concat(" ", normalize-space(@class), " "), " label ")]'
                )
            )
            items.append(
                {
                    "vod_id": code,
                    "vod_name": title,
                    "vod_pic": pic or self.DEFAULT_PIC,
                    "vod_remarks": duration or "HLS",
                }
            )

        pagecount = page
        pagination_links = tree.xpath(
            '//a[@data-container-id="list_videos_common_videos_list_pagination"]/@href'
        )
        for href in pagination_links:
            match = self.PAGE_RE.search(str(href or ""))
            if match:
                pagecount = max(pagecount, self._page_number(match.group(1)))
        # 搜索结果页的分页是普通 pagination 区块，链接没有 data-container-id，
        # 上面的 XPath 命不中时 pagecount 会停在当前页，
        # 播放器便误以为只有一页、永远不请求后面的页。
        # 因此再扫一遍分页区块内的链接：只接受与当前页同一路径、
        # 仅末尾页码数字段不同的链接，页码就取被剥掉的那个数字段，
        # 避免把搜索关键词里的数字(如 8000)误当页码。
        current_path = urlsplit(page_url).path
        if page > 1:
            base_path = re.sub(r"/\d+/?$", "/", current_path)
        else:
            base_path = current_path
            if not base_path.endswith("/"):
                base_path += "/"
        generic_links = tree.xpath(
            '//*[contains(concat(" ", normalize-space(@class), " "), " pagination ")]'
            "//a/@href"
        )
        for href in generic_links:
            link_path = urlsplit(urljoin(page_url, str(href or ""))).path
            segment = re.search(r"/(\d+)/?$", link_path)
            if not segment:
                continue
            if link_path[: segment.start()] + "/" != base_path:
                continue
            pagecount = max(pagecount, self._page_number(segment.group(1)))
        limit = len(items) or 24
        return {
            "list": items,
            "page": page,
            "pagecount": pagecount,
            "limit": limit,
            "total": pagecount * limit,
        }

    def _parse_detail_page(self, source, code, page_url, include_duration=False):
        tree = self._tree(source)
        title = self._meta_content(tree, "property", "og:title")
        if not title:
            title = self._first_text(tree.xpath('//section[contains(@class,"video-info")]//h4[1]'))
        title = title or code.upper()
        title = self._restore_original_title(title)

        pic = self._meta_content(tree, "property", "og:image")
        if not pic:
            posters = tree.xpath('//video[@id="player"]/@poster | //video[1]/@poster')
            pic = posters[0] if posters else ""
        pic = urljoin(page_url, pic) if pic else ""
        if not self._is_allowed_image_url(pic):
            pic = self.DEFAULT_PIC

        description = self._meta_content(tree, "name", "description")
        if not description:
            description = self._meta_content(tree, "property", "og:description")
        # 先读取网页详情区已有的演员标签，再从视频标题末尾补充演员名。
        actors = self._unique_texts(
            tree.xpath(
                '//a[contains(concat(" ", normalize-space(@class), " "), " model ")]'
                '//*[@data-original-title]/@data-original-title | '
                '//a[contains(concat(" ", normalize-space(@class), " "), " model ")]/@title'
            )
        )
        title_actors = self._extract_title_actors(title)
        actors = self._unique_texts(actors + title_actors)
        # 分类与标签取自详情页 <meta name="keywords">。
        # 镜像站详情页并不渲染 jable.tv 上那行可见标签链接(全页的 /tags/
        # 链接都在导航抽屉里)，只有 keywords 带有本片的分类与标签，
        # 格式为“分类…, 标签…, 演员日文名…”，末尾的演员名在解析时剔除。
        tags = self._tags_from_keywords(
            self._meta_content(tree, "name", "keywords"), actors
        )

        body_text = self._clean_text(
            " ".join(tree.xpath('//section[contains(@class,"video-info")]//text()'))
        )
        release_match = self.DATE_RE.search(body_text)
        release_date = release_match.group(1) if release_match else ""

        hls_url = self._extract_hls_url(source)
        # 详情页标题下方的 vod_remarks 显示视频完整时长。
        # 优先从 HLS 媒体清单累计所有 EXTINF 分段时长；仅在详情请求时计算，
        # 避免播放器解析播放地址时额外重复请求清单。
        full_duration = self._get_hls_duration(hls_url, page_url) if include_duration else ""
        referer = (
            str(page_url)
            if self._is_allowed_html_url(page_url)
            else self._canonical_detail_url(code)
        )
        # 将详情页简介/宣传语替换为视频完整标题，供播放器详情页简介区域显示。
        content = title

        fast_id = self.PLAY_PREFIX + "fast:" + code
        play_from = "Jable快速"
        play_url = "快速播放$" + fast_id
        if self.expose_stable_line:
            stable_id = self.PLAY_PREFIX + "stable:" + code
            play_from += "$$$Jable稳定"
            play_url += "$$$稳定校验$" + stable_id
        vod = {
            "vod_id": code,
            "vod_name": title,
            "vod_pic": pic,
            "vod_remarks": ("映畫時長：" + full_duration) if full_duration else "映畫時長：获取失败",
            "vod_content": content,
            "vod_actor": ", ".join(actors),
            # BieCuiLe/TVBox 类 Python 源的兼容输出：
            # vod_class 为常见分类字段；type_name 是部分客户端使用的类型名称字段。
            # 两者均使用字符串，避免把 vod_tag（部分协议中代表文件夹标记）误作标签数组。
            "vod_class": ", ".join(tags),
            "type_name": ", ".join(tags),
            "vod_year": release_date[:4] if release_date else "",
            "vod_play_from": play_from,
            "vod_play_url": play_url,
        }
        return vod, {"url": hls_url, "referer": referer}

    @staticmethod
    def _name_key(name):
        # 演员名归一化键：去掉空白，并把繁体/日文汉字统一成简体，
        # 使简体写法与日文写法比对时能命中；假名和其它字符保持原样。
        value = re.sub(r"\s+", "", str(name or ""))
        return value.translate(Spider._TITLE_RESTORE_REVERSE)

    def _tags_from_keywords(self, keywords, actors):
        """从 <meta name="keywords"> 解析分类与标签。

        keywords 的格式为“分类…, 标签…, 演员日文名…”，
        末尾连续的演员名要剥掉：含假名的必是日文名；
        纯汉字名则与详情页已提取的演员名做归一化比对。
        """
        items = [
            self._clean_text(part)
            for part in str(keywords or "").replace("，", ",").split(",")
        ]
        items = [item for item in items if item]
        if not items:
            return []
        actor_keys = {self._name_key(name) for name in actors if name}
        while items:
            last = items[-1]
            if self._KANA_RE.search(last) or (
                actor_keys and self._name_key(last) in actor_keys
            ):
                items.pop()
            else:
                break
        return self._unique_texts(items)

    def _extract_title_actors(self, title):
        """
        从视频标题末尾提取演员名。
        例如：
        “START-669 ... HARD 新川空” -> “新川空”
        “作品标题 - 演员甲、演员乙” -> “演员甲、演员乙”
        “作品标题【演员甲】” -> “演员甲”
        """
        value = self._clean_text(title)
        if not value:
            return []

        # 优先处理明确标注的演员字段。
        labeled = re.search(
            r"(?:演员|女优|女優|出演)\s*[:：]\s*(.+?)\s*$",
            value,
            re.I,
        )
        if labeled:
            suffix = labeled.group(1)
        else:
            # 去掉标题末尾可能存在的括号说明，再取末尾候选片段。
            value = re.sub(r"\s*[（(]\s*[^（）()]*\s*[）)]\s*$", "", value)
            bracket = re.search(r"【([^】]+)】\s*$", value)
            if bracket:
                suffix = bracket.group(1)
            else:
                # Jable 常见格式：标题主体 + 空格 + 演员名。
                # 例如 “… HARD 新川空”，演员名就是最后一个空格后的片段。
                parts = re.split(r"\s+", value.strip())
                suffix = parts[-1] if len(parts) >= 2 else ""

                # 同时支持“标题 - 演员甲、演员乙”等显式分隔形式。
                explicit = re.search(r"(?:\s+[-–—|｜]\s*|[|｜])([^|｜]+?)\s*$", value)
                if explicit:
                    suffix = explicit.group(1)

        suffix = self._clean_text(suffix).strip(" -–—|｜,，、;；")
        if not suffix or len(suffix) > 40:
            return []

        # 去除常见日文称谓，例如“新川空ちゃん” -> “新川空”。
        suffix = re.sub(r"(?:ちゃん|さん|様|くん|君|氏)$", "", suffix).strip()
        if not suffix:
            return []

        # 仅接受姓名常见字符，避免把标点或描述文字当作演员名。
        if not re.fullmatch(
            r"[\w\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af·・ .-]+",
            suffix,
        ):
            return []

        names = re.split(r"\s*[、,，;；/&＆+]\s*", suffix)
        return self._unique_texts(
            name.strip(" .·・-")
            for name in names
            if name and name.strip(" .·・-")
        )

    @staticmethod
    def _format_duration(seconds):
        try:
            total = int(round(float(seconds)))
        except (TypeError, ValueError, OverflowError):
            return ""
        if total <= 0:
            return ""
        hours, remainder = divmod(total, 3600)
        minutes, secs = divmod(remainder, 60)
        if hours:
            return "%d:%02d:%02d" % (hours, minutes, secs)
        return "%d:%02d" % (minutes, secs)

    def _get_hls_duration(self, media_url, referer):
        """从当前视频的 HLS VOD 清单累计 EXTINF，得到完整播放时长。"""
        if not self._is_allowed_media_url(media_url):
            return ""

        def fetch_playlist(url):
            if not self._is_allowed_media_url(url):
                return "", ""
            response = self._session.get(
                url,
                headers=self._player_headers(referer, manifest=True),
                timeout=(min(self.manifest_timeout, 8), self.manifest_timeout),
                verify=self.verify_tls,
                allow_redirects=True,
            )
            final_url = str(response.url or url)
            if not self._is_allowed_media_redirect(url, final_url):
                return "", ""
            if not 200 <= response.status_code < 300:
                return "", ""
            text = bytes(response.content or b"").decode(
                "utf-8", errors="replace"
            )
            if "#EXTM3U" not in text[:262144]:
                return "", ""
            return text, final_url

        try:
            playlist, final_url = fetch_playlist(media_url)
            if not playlist:
                return ""

            # 如果入口是 master playlist，选择带宽最高的变体清单。
            if "#EXT-X-STREAM-INF" in playlist:
                lines = [line.strip() for line in playlist.splitlines()]
                variants = []
                for index, line in enumerate(lines):
                    if not line.startswith("#EXT-X-STREAM-INF:"):
                        continue
                    bandwidth_match = re.search(
                        r"(?:AVERAGE-BANDWIDTH|BANDWIDTH)=(\d+)", line
                    )
                    bandwidth = int(bandwidth_match.group(1)) if bandwidth_match else 0
                    uri = ""
                    for candidate in lines[index + 1:]:
                        if candidate and not candidate.startswith("#"):
                            uri = candidate
                            break
                    if uri:
                        variants.append((bandwidth, urljoin(final_url, uri)))

                if not variants:
                    return ""
                variants.sort(key=lambda item: item[0], reverse=True)
                playlist, final_url = fetch_playlist(variants[0][1])
                if not playlist:
                    return ""

            # 只累计媒体清单中的每个分段时长，避免使用片段数量估算。
            durations = re.findall(
                r"(?m)^#EXTINF:([0-9]+(?:\.[0-9]+)?)",
                playlist,
            )
            if not durations:
                return ""
            total_seconds = sum(float(value) for value in durations)
            return self._format_duration(total_seconds)
        except Exception:
            # 时长获取失败不应影响演员、分类或播放地址解析。
            return ""

    def _extract_hls_url(self, source):
        match = self.HLS_RE.search(str(source or ""))
        candidates = [match.group(2)] if match else []
        candidates.extend(
            item.group(2) for item in self.HLS_FALLBACK_RE.finditer(str(source or ""))
        )
        for value in candidates:
            url = html_lib.unescape(value.strip())
            if self._is_allowed_media_url(url):
                return url
        if candidates:
            raise RuntimeError("media_host_rejected")
        raise RuntimeError("missing_hls_url")

    def _player_result(self, media_url, referer):
        return {
            "parse": 0,
            "jx": 0,
            "playUrl": "",
            "url": media_url,
            "header": self._player_headers(referer),
            "type": "m3u8",
            "format": "application/x-mpegURL",
        }

    def _player_headers(self, referer, manifest=False):
        referer = referer or self._active_host.rstrip("/") + "/"
        headers = {
            "User-Agent": self.user_agent,
            "Referer": referer,
            "Origin": self._origin(referer),
        }
        if manifest:
            headers["Accept"] = (
                "application/vnd.apple.mpegurl,application/x-mpegURL,*/*"
            )
        return headers

    def _player_error(self, code, message):
        text = self._clean_text(message) or "播放失败"
        return {
            "parse": 0,
            "jx": 0,
            "playUrl": "",
            "url": "",
            "header": {},
            "code": code,
            "msg": text,
            "content": text,
            "error": text,
        }

    def _detail_error(self, code, message):
        text = self._clean_text(message) or "详情读取失败"
        return {
            "vod_id": code or "error",
            "vod_name": "详情读取失败",
            "vod_pic": self.DEFAULT_PIC,
            "vod_content": text,
            "vod_play_from": "错误",
            "vod_play_url": "查看错误$%s%s"
            % (self.ERROR_PREFIX, quote(text, safe="")),
        }

    def _category_spec(self, tid):
        self._ensure_category_specs()
        value = str(tid or "latest-updates").strip()
        for spec in self.CATEGORY_SPECS:
            if spec[0] == value:
                return spec
        return None

    def _ensure_category_specs(self):
        if getattr(self, "_category_specs_loaded", False):
            return
        self._category_specs_loaded = True
        specs = []
        seen = set()
        for path in ("/categories/", "/latest-updates/"):
            try:
                source, _ = self._request_text(path)
            except Exception:
                continue
            page_specs = self._parse_drawer_categories(source)
            for spec in page_specs:
                if spec[0] not in seen:
                    seen.add(spec[0])
                    specs.append(spec)
            if any(spec[0].startswith("categories/") for spec in page_specs):
                break
        if specs:
            self.CATEGORY_SPECS = tuple(specs)

    def _category_spec(self, tid):
        self._ensure_category_specs()
        value = str(tid or "latest-updates").strip()
        for spec in self.CATEGORY_SPECS:
            if spec[0] == value:
                return spec
        return None

    def _parse_drawer_categories(self, source):
        import re
        from urllib.parse import urlsplit

        specs = []
        seen = set()

        def add(tid, name, base_path):
            tid = str(tid or "").strip()
            name = self._clean_text(name)
            base_path = str(base_path or "").strip()
            if not tid or not name or not base_path:
                return
            if tid in seen:
                return
            seen.add(tid)
            specs.append((tid, name, base_path))

        add("latest-updates", "最近更新", "/latest-updates/")
        add("hot", "热门影片", "/hot/")
        add("new-release", "最新上市", "/new-release/")

        pattern = re.compile(r'<a[^>]*href="(https?://[^"]+)"[^>]*>(.*?)</a>', re.S)
        for match in pattern.finditer(str(source or "")):
            href = match.group(1)
            inner = match.group(2)
            path = urlsplit(href).path or ""
            parts = [part for part in path.strip("/").split("/") if part]
            if len(parts) != 2:
                continue
            section, slug = parts
            if section not in ("categories", "tags"):
                continue
            if slug in ("",):
                continue
            tid = "%s/%s" % (section, slug)
            h4_match = re.search(r"<h4[^>]*>(.*?)</h4>", inner, re.S)
            if h4_match:
                name = self._clean_text(re.sub(r"<[^>]+>", "", h4_match.group(1)))
            else:
                name = self._clean_text(re.sub(r"<[^>]+>", "", inner))
            if not name:
                continue
            add(tid, name, "/%s/%s/" % (section, slug))
        return specs

    def _selected_sort(self, extend):
        data = self._parse_config(extend)
        value = str(data.get("sort") or data.get("sort_by") or "").strip()
        return value if value in self.SORT_VALUES else ""

    def _parse_play_id(self, value):
        if not value.startswith(self.PLAY_PREFIX):
            return None
        payload = value[len(self.PLAY_PREFIX) :]
        if ":" not in payload:
            return None
        mode, raw_code = payload.split(":", 1)
        if mode not in ("fast", "stable"):
            return None
        code = self._normalize_code(raw_code)
        return (mode, code) if code else None

    def _normalize_code(self, value):
        text = str(value or "").strip()
        if text.startswith("atvp_detail:"):
            text = text[len("atvp_detail:") :].strip()
        if text.startswith(self.PLAY_PREFIX):
            parsed = self._parse_play_id(text)
            return parsed[1] if parsed else ""
        if text.startswith(("http://", "https://", "/")):
            code = self._code_from_url(text)
            return code
        text = unquote(text).strip().lower()
        return text if self.CODE_RE.fullmatch(text) else ""

    def _code_from_url(self, value):
        match = self.VIDEO_LINK_RE.search(str(value or ""))
        if not match:
            return ""
        code = unquote(match.group(1)).strip().lower()
        return code if self.CODE_RE.fullmatch(code) else ""

    def _signed_url_expired(self, url):
        parts = [part for part in urlsplit(str(url or "")).path.split("/") if part]
        for index, part in enumerate(parts):
            if part.lower() != "hls":
                continue
            for candidate in parts[index + 1 : index + 4]:
                if candidate.isdigit() and len(candidate) >= 9:
                    return int(candidate) <= int(time.time()) + 5
        return False

    def _player_error_code(self, error):
        text = str(error or "").lower()
        if "signed_url_expired" in text:
            return "signed_url_expired"
        if "manifest_http_" in text or "manifest_invalid" in text:
            return "hls_manifest_failed"
        if "media_host" in text or "media_redirect" in text:
            return "media_host_unreachable"
        if "missing_hls_url" in text:
            return "hls_resolve_failed"
        return "hls_resolve_failed"

    def _paged_path(self, base_path, page):
        if page <= 1:
            return base_path
        return base_path.rstrip("/") + "/%d/" % page

    def _detail_path(self, code):
        return "/videos/%s/" % code

    def _canonical_detail_url(self, code):
        return self._absolute_url(self._detail_path(code))

    def _absolute_url(self, path):
        text = str(path or "").strip()
        if text.startswith(("http://", "https://")):
            return text
        return urljoin(self._active_host.rstrip("/") + "/", text.lstrip("/"))

    def _origin(self, url=""):
        parsed = urlsplit(str(url or self._active_host))
        return "%s://%s" % (parsed.scheme, parsed.netloc)

    def _request_urls(self, path):
        text = str(path or "").strip()
        parsed = urlsplit(text)
        if parsed.scheme and parsed.netloc:
            if not self._is_allowed_html_url(text):
                return []
            relative = parsed.path or "/"
            if parsed.query:
                relative += "?" + parsed.query
            origins = [self._origin(text)] + self._host_candidates()
        else:
            relative = "/" + text.lstrip("/")
            origins = self._host_candidates()
        output = []
        for origin in origins:
            url = urljoin(origin.rstrip("/") + "/", relative.lstrip("/"))
            if self._is_allowed_html_url(url) and url not in output:
                output.append(url)
        return output

    def _host_candidates(self):
        output = []
        for value in [self._active_host] + list(self.fallback_hosts) + [self.host]:
            text = str(value or "").strip().rstrip("/")
            parsed = urlsplit(text)
            if (
                parsed.scheme in ("http", "https")
                and parsed.hostname
                and not parsed.username
                and not parsed.password
                and text not in output
            ):
                output.append(text)
        return output

    def _html_hostnames(self):
        return {
            (urlsplit(value).hostname or "").lower()
            for value in self._host_candidates()
            if urlsplit(value).hostname
        }

    def _is_allowed_html_url(self, url):
        parsed = urlsplit(str(url or ""))
        host = (parsed.hostname or "").lower()
        return (
            parsed.scheme in ("http", "https")
            and bool(host)
            and not parsed.username
            and not parsed.password
            and host in self._html_hostnames()
            and host not in self.BLOCKED_HOSTS
        )

    def _is_allowed_image_url(self, url):
        parsed = urlsplit(str(url or ""))
        host = (parsed.hostname or "").lower()
        path = parsed.path or ""
        if (
            parsed.scheme not in ("http", "https")
            or not host
            or parsed.username
            or parsed.password
            or host in self.BLOCKED_HOSTS
        ):
            return False
        if host in self._html_hostnames() or host in self.ASSET_HOSTS:
            return True
        if any(host.endswith(suffix) for suffix in self.IMAGE_HOST_SUFFIXES):
            return True
        # 图片代理 CDN：如 spic1-66.71352.men/assets-cdn.jable.tv/...
        if any(marker in path for marker in self.IMAGE_PATH_MARKERS):
            return True
        return False

    def _is_allowed_media_url(self, url):
        parsed = urlsplit(str(url or ""))
        host = (parsed.hostname or "").lower()
        path = parsed.path or ""
        if (
            parsed.scheme != "https"
            or not host
            or parsed.username
            or parsed.password
            or host in self.BLOCKED_HOSTS
            or not path.lower().endswith(".m3u8")
        ):
            return False
        if host.endswith(".mushroomtrack.com") and path.startswith("/hls/"):
            return True
        # 站点 /pumpres/ 网关有两种清单路径：多数影片是 /hls/，
        # 部分较早的影片(如 JUL-157)是带 bcdn_token 的 /vod/ 路径，
        # 两者都是站点签发的合法播放地址，都要放行。
        return (
            host in self._html_hostnames()
            and path.startswith("/pumpres/")
            and ("/hls/" in path or "/vod/" in path)
        )

    def _is_allowed_media_redirect(self, source_url, final_url):
        if self._is_allowed_media_url(final_url):
            return True
        if not self._is_allowed_media_url(source_url):
            return False
        source = urlsplit(str(source_url or ""))
        final = urlsplit(str(final_url or ""))
        return (
            (source.hostname or "").lower() in self._html_hostnames()
            and source.path.startswith("/pumpres/")
            and final.scheme == "https"
            and bool(final.hostname)
            and not final.username
            and not final.password
            and (final.hostname or "").lower() not in self.BLOCKED_HOSTS
            and final.path.lower().endswith(".m3u8")
        )

    def _looks_like_challenge(self, status_code, source, headers=None):
        sample = str(source or "")[:200000].lower()
        status = int(status_code or 0)
        if 200 <= status < 300 and any(
            marker in sample for marker in self.CONTENT_MARKERS
        ):
            return False
        if any(marker in sample for marker in self.CHALLENGE_MARKERS):
            return True
        server = ""
        if headers is not None:
            try:
                server = str(headers.get("Server") or "").lower()
            except Exception:
                server = ""
        return status in (403, 503) and "cloudflare" in server

    @staticmethod
    def _response_text(response):
        content = bytes(response.content or b"")
        declared = str(response.encoding or "").strip()
        normalized = declared.lower().replace("_", "-")
        if not normalized or normalized in {
            "iso-8859-1",
            "utf-32",
            "utf-32le",
            "utf-32be",
            "usc4 little endian",
            "usc4 big endian",
        }:
            chosen = "utf-8"
        else:
            chosen = declared
        try:
            return content.decode(chosen, errors="replace")
        except (LookupError, UnicodeError):
            return content.decode("utf-8", errors="replace")

    @staticmethod
    def _tree(source):
        payload = (
            source
            if isinstance(source, bytes)
            else str(source or "<html></html>").encode("utf-8", errors="replace")
        )
        parser = html.HTMLParser(encoding="utf-8", recover=True)
        return html.fromstring(payload, parser=parser)

    def _meta_content(self, tree, attr_name, attr_value):
        nodes = tree.xpath(
            '//meta[translate(@%s,"ABCDEFGHIJKLMNOPQRSTUVWXYZ","abcdefghijklmnopqrstuvwxyz")="%s"]/@content'
            % (attr_name, attr_value.lower())
        )
        return self._clean_text(nodes[0]) if nodes else ""

    def _first_text(self, nodes):
        for node in nodes or []:
            try:
                value = node.text_content()
            except Exception:
                value = str(node or "")
            value = self._clean_text(value)
            if value:
                return value
        return ""

    def _unique_texts(self, values):
        output = []
        seen = set()
        for value in values or []:
            text = self._clean_text(value)
            if text and text not in seen:
                seen.add(text)
                output.append(text)
        return output

    @staticmethod
    def _parse_config(extend):
        if isinstance(extend, dict):
            return dict(extend)
        text = str(extend or "").strip()
        if not text:
            return {}
        if text.startswith(("http://", "https://")):
            return {"host": text}
        try:
            value = json.loads(text)
            return value if isinstance(value, dict) else {}
        except Exception:
            return {}

    @staticmethod
    def _parse_hosts(value):
        if isinstance(value, (list, tuple, set)):
            values = value
        else:
            values = re.split(r"[,|\s]+", str(value or ""))
        output = []
        for item in values:
            text = str(item or "").strip().rstrip("/")
            parsed = urlsplit(text)
            if (
                parsed.scheme in ("http", "https")
                and parsed.hostname
                and not parsed.username
                and not parsed.password
                and text not in output
            ):
                output.append(text)
        return output

    @staticmethod
    def _bool_value(value, default=False):
        if isinstance(value, bool):
            return value
        if value is None:
            return bool(default)
        return str(value).strip().lower() in ("1", "true", "yes", "on")

    @staticmethod
    def _bounded_int(value, default, minimum=1, maximum=999999):
        try:
            number = int(value)
        except Exception:
            number = int(default)
        return max(minimum, min(maximum, number))

    def _page_number(self, value):
        return self._bounded_int(value, 1, 1, 999999)

    @staticmethod
    def _clean_text(value):
        text = html_lib.unescape(str(value or ""))
        return re.sub(r"\s+", " ", text).strip()

    @classmethod
    def _restore_original_title(cls, title):
        # 详情页标题/简介使用原始标题：镜像站返回的标题被逐字简体化，
        # 这里按字表还原。仅处理含假名的日文标题，纯中文标题原样返回。
        if not title or not cls._KANA_RE.search(title):
            return title
        return title.translate(cls._TITLE_RESTORE_TABLE)

    @staticmethod
    def _empty_page(page, message=""):
        return {
            "list": [],
            "page": page,
            "pagecount": page,
            "limit": 0,
            "total": 0,
            "msg": message,
        }

    def _category_failure(self, page, message):
        result = self._empty_page(page, message)
        if not self.diagnostic_card:
            return result
        text = self._clean_text(message) or "分类读取失败"
        result["list"] = [
            {
                "vod_id": self.CATEGORY_ERROR_PREFIX + quote(text, safe=""),
                "vod_name": "Jable 分类诊断",
                "vod_pic": self.DEFAULT_PIC,
                "vod_remarks": "诊断",
                "vod_content": text,
            }
        ]
        result["limit"] = 1
        result["total"] = 1
        return result