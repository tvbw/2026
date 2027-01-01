    # ============================================================
    # 【修复】完整模拟浏览器 iframe 请求
    # ============================================================
    def _build_iframe_referer(self, m3u8_url):
        """构造完整 iframe URL 作 Referer（跟浏览器一致）"""
        if not m3u8_url:
            return PLAYER_IFRAME_BASE
        return PLAYER_IFRAME_BASE + urllib.parse.quote(m3u8_url, safe="")

    def _play_headers(self, m3u8_url=None):
        """完整模拟 PC 浏览器 iframe 请求头部"""
        ref = self._build_iframe_referer(m3u8_url) if m3u8_url \
            else PLAYER_IFRAME_BASE
        return {
            "User-Agent": UA_PLAYER,
            "Accept": "*/*",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Referer": ref,
            "Origin": PLAYER_ORIGIN,
        }

    def playerContent(self, flag, id, vipFlags):
        if not id:
            return {"parse": 0, "playUrl": "", "url": "",
                    "header": self._play_headers(None)}

        id = urllib.parse.unquote(str(id))
        if "@@@" in id:
            id = id.split("@@@", 1)[0]

        # 直链 m3u8 直接返回
        if id.startswith("http") and ".m3u8" in id.lower():
            return {"parse": 0, "playUrl": "", "url": id,
                    "header": self._play_headers(id)}

        vid = ""
        sid = "1"
        nid = "1"
        vm = re.search(r"/id/(\d+)", id)
        if vm:
            vid = vm.group(1)
        sm = re.search(r"/sid/(\d+)", id)
        if sm:
            sid = sm.group(1)
        nm = re.search(r"/nid/(\d+)", id)
        if nm:
            nid = nm.group(1)
        if not vid:
            vid, _ = extract_vid(id)

        if vid:
            host = self._get_host()
            play_url = host + "/index.php/vod/play/id/%s/sid/%s/nid/%s.html" % (
                vid, sid, nid)
            m3u8 = self._resolve_play(vid, sid, nid)
            if m3u8:
                # 【关键修复】用完整 iframe URL 作 Referer + 同时带 Origin
                header = self._play_headers(m3u8)
                try:
                    print("[s.py] OK m3u8=%s" % m3u8)
                    print("[s.py] Referer=%s" % header["Referer"])
                except Exception:
                    pass
                return {"parse": 0, "playUrl": "", "url": m3u8,
                        "header": header}
            # m3u8 提取失败：parse:1 让 TVBox webview 嗅探
            try:
                print("[s.py] FAIL m3u8 提取失败，回退 play_url=%s" % play_url)
            except Exception:
                pass
            return {"parse": 1, "playUrl": "", "url": play_url,
                    "header": {}}

        return {"parse": 0, "playUrl": "", "url": id,
                "header": self._play_headers(id)}
