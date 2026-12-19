"""Parse a Chinese housing request and compare it to evidence in one listing.

Pass all user turns in chronological order separated by newlines. Prices are
expressed in 万元 for sales and 元/月 for rentals. Missing evidence stays pending.
"""
from __future__ import annotations

import re
import unicodedata

_CITY_NAMES = """
北京 上海 天津 重庆 广州 深圳 惠州 东莞 佛山 中山 珠海 江门 肇庆 清远 汕头 汕尾
潮州 湛江 茂名 梅州 韶关 河源 阳江 揭阳 云浮 杭州 宁波 温州 嘉兴 金华 湖州 绍兴
台州 丽水 舟山 南京 苏州 无锡 常州 扬州 徐州 南通 盐城 淮安 昆山 镇江 宿迁 泰州
武汉 宜昌 襄阳 长沙 株洲 岳阳 南昌 赣州 福州 厦门 泉州 漳州 成都 绵阳 乐山
西安 咸阳 兰州 西宁 银川 乌鲁木齐 昆明 大理 丽江 贵阳 南宁 柳州 桂林 北海 海口 三亚
济南 青岛 烟台 潍坊 临沂 郑州 洛阳 开封 合肥 芜湖 石家庄 唐山 廊坊 保定 秦皇岛
太原 呼和浩特 包头 沈阳 大连 长春 哈尔滨 拉萨 香港 澳门 台北
""".split()
_DISTRICTS = {
    "深圳": "福田 南山 罗湖 龙岗 龙华 盐田 宝安 坪山 光明 大鹏 前海 蛇口 海上世界 后海 西丽 粤海 科技园 西乡 新安 松岗 沙井 福永 宝中 南油 桂湾 妈湾 香蜜湖 车公庙 华强北 布吉 坂田 民治 观澜 横岗 坑梓",
    "东莞": "塘厦 凤岗 清溪 樟木头 黄江 松山湖 长安 虎门 大岭山 大朗 常平 厚街 寮步 沙田 南城 东城 万江 石碣 莞城 滨海湾",
    "中山": "翠亨 马鞍岛 南朗 坦洲 三乡 小榄 火炬开发区 东区街道 西区街道",
    "惠州": "惠阳 大亚湾 惠城 惠东 博罗 淡水 仲恺 新圩 惠阳区 大亚湾西区",
    "广州": "天河 番禺 越秀 海珠 荔湾 黄埔 从化 增城 南沙 白云 花都",
    "北京": "海淀 朝阳 东城区 西城区 丰台 昌平 通州 大兴 顺义 望京 中关村 国贸",
    "上海": "浦东新区 浦东 徐汇 闵行 静安 普陀 黄浦 长宁 嘉定 杨浦 虹口 松江 青浦 宝山 奉贤 浦西 陆家嘴 张江",
    "杭州": "余杭 滨江 西湖 上城 萧山 拱墅 临平 钱塘",
    "成都": "武侯 天府新区 锦江 青羊 金牛 成华 双流 龙泉驿 温江",
}
_NUM = r"\d+(?:\.\d+)?"
_MONEY = r"(?:万元?|[wW]|[kK]|千元?|亿元?|块钱?|元)"
_PRICE = re.compile(
    rf"(?P<lo>{_NUM})\s*(?P<u1>{_MONEY})?"
    rf"(?:\s*(?:[-~—–至到]|与)\s*(?P<hi>{_NUM})\s*(?P<u2>{_MONEY})?)?"
)
_AREA = re.compile(rf"({_NUM})\s*(?:平米?|m2|平方(?:米)?)?\s*(?:[-~—–至到]\s*({_NUM})\s*)?(?:平方米|平米|平方|平|m2)", re.I)
_LOW = r"最低|下限|起步|至少|起码|不少于|不低于|大于|超过"
_HIGH = r"最高|上限|最多|至多|不高于|不超(?:过)?|不多于|低于|小于|控制在|不能超过|封顶"
_FEATURES = {
    "独立车库": r"(?:私家|自家|专属|私人|独立|独享|独用)(?:的)?(?:地下|室内|封闭式?)?车库|车库(?:是|为)?(?:独立|私用|独用|私家)",
    "可关门": r"卷帘门|车库门|电动库门|独立库门|封闭式?车库|车库.{0,8}(?:封闭|关门|有门)|(?:能|可以?)关门",
    "内门入户": r"内门.{0,8}(?:通|进|入|到)|(?:车库|库内|库里).{0,8}(?:室内门|内部楼梯).{0,5}(?:入户|进家|直通|通往|到家)",
    "车库入户": r"入户车库|(?:车库|库内|库里).{0,8}(?:入户|进屋|进家|直达室内|直通室内|通往客厅|直通客厅|进客厅)",
    "车库": r"车库|车房",
    "阳台": r"阳台",
    "电梯": r"电梯|梯户|\d梯\d户",
    "采光": r"采光(?:佳|充足|好|优|通透|明亮|棒|极佳|很[好棒]|十分好)|光线(?:好|充足)|日照充足|全明户型|阳光充足",
    "可养宠物": r"(?:可(?:以)?|允许|接受|支持|能)(?:养|带)?(?:宠物|宠|猫|狗)|宠物友好|宠物可养",
    "近地铁": r"近地铁|地铁(?:口|旁|上盖|房|站旁|站口)|临地铁|紧邻地铁|地铁.{0,4}步行.{0,3}分钟|步行.{0,4}分钟.{0,4}地铁",
    "朝南": r"朝南|南向|坐北朝南|正南|面南",
    "独卫": r"独卫|独立卫(?:生间|浴)?|独立洗手间",
    "整租": r"整租|整套出租",
    "精装": r"精装|豪装|豪华装修",
    "花园": r"带.{0,5}花园|私家花园|前后花园|小院|院子",
    "地下室": r"地下室|负一层",
    "停车位": r"车位|带车库|独立车库|私家车库",
}
_REQUEST = {
    **_FEATURES, "采光": r"采光|光线好|日照充足|阳光好",
    "近地铁": r"地铁|轨道交通", "可养宠物": r"宠物|养猫|养狗|带猫|带狗|可养宠|可宠|猫友好|狗友好",
    "朝南": r"朝南|南向|正南|面南", "花园": r"花园|小院|院子",
    "停车位": r"车位|方便停车|能停车", "内门入户": r"内门|室内门|内部楼梯.{0,6}(?:入户|进家)",
}
_CONFLICT = {
    "车库": r"无车库|没有车库|仅有车位|只有车位|车位代替车库",
    "独立车库": r"无(?:独立)?车库|没有(?:独立)?车库|只有车位|仅有车位|仅(?:有)?公共车库|车库共用",
    "可关门": r"无法关门|不能关门|无车库门|开放式车库|不可封闭",
    "内门入户": r"无内门|无入户门|不能直通|无法直通|需(?:要)?绕行|只能走室外|不能直接入户",
    "车库入户": r"车库.{0,6}(?:不可|不能|无法)(?:直接)?入户|只能走室外",
    "电梯": r"无电梯|没有电梯|纯楼梯|步梯房",
    "阳台": r"无阳台|没有阳台", "可养宠物": r"禁(?:止)?养|不(?:可|能|允许|接受|让|支持)(?:以)?(?:养|带)?(?:宠|猫|狗)|谢绝宠物|禁宠",
    "整租": r"仅合租|只合租|合租单间|合租房|^合租",
    "朝南": r"纯北向|仅朝北|正北向", "独卫": r"共用卫生间|公卫合用",
    "精装": r"毛坯", "采光": r"采光(?:差|不好|不佳)", "近地铁": r"远离地铁|附近没有地铁",
}


def _number(match):
    digits = "零一二三四五六七八九"
    word = match[0].replace("两", "二").replace("〇", "零")
    if not re.search("[十百千]", word):
        return "".join(str(digits.index(c)) for c in word)
    total = n = 0
    for c in word:
        if c in digits:
            n = digits.index(c)
        else:
            total += (n or 1) * {"十": 10, "百": 100, "千": 1000}[c]
            n = 0
    return str(total + n)


def _normalize(text):
    s = unicodedata.normalize("NFKC", text).replace("，", ",")
    s = re.sub(r"(?<=\d),(?=\d{3}(?:,|元|万|块|/|$))", "", s)
    s = re.sub(r"(\d+)万([1-9])(?![0-9室房厅卫居])", r"\1.\2万", s)
    return re.sub(r"[零〇一二两三四五六七八九十百千]+(?=万|亿|[室房居平元块]|每月|/月|起租|[,。\n]|$)", _number, s)


def _bounds(left, right, default):
    if re.match(r"\s*(?:以内|以下|封顶|之内|为上限|左右)", right) or re.search(rf"(?:{_HIGH})\s*$", left):
        return "high"
    if re.match(r"\s*(?:起|以上|为下限|及以上)", right) or re.search(rf"(?:{_LOW})\s*$", left):
        return "low"
    return default


def _cost(n, unit, mode):
    value = float(n)
    if not unit:
        return value
    factor = {"万": 10000, "w": 10000, "k": 1000, "千": 1000, "亿": 100000000}.get(unit[0].lower(), 1)
    return value * factor / (10000 if mode == "buy" else 1)


def _budget(s, mode):
    low = high = None
    unclear = False
    for m in _PRICE.finditer(s):
        a, u, b, v = m.groups()
        left, right = s[:m.start()].rstrip(), s[m.end():].lstrip()
        if re.match(r"(?:[室居套房厅层卫梯楼个年天站辆台期栋分公里米平号岁成%]|km|m2|/平|每平)", right, re.I):
            continue
        if re.search(r"首付|单价|税费|每平|月供|装修费", left[-6:]):
            continue
        unit = u or v
        if not unit:
            standalone = (not left or left[-1] in ",。\n;:") and (not right or right[0] in ",。\n;:")
            hint = re.search(rf"(?:预算|总价|价格|租金|月租|每月|买房?|租房?|改成|改为|调整到|加到|降到|{_HIGH}|{_LOW})[是为在约:]*$", left)
            pair = b and min(float(a), float(b)) >= 100
            adjacent = mode and float(a) >= 100 and (
                re.match(r"租|买|一个月|1个月", right)
                or re.search(r"\d+(?:室|居|房|厅)$", left)
                or (left.endswith(tuple(_CITY_NAMES)) and (not right or right[0] in ",。\n;:0123456789"))
            )
            if not (standalone or hint or pair or adjacent or re.match(r"/月|每月|以内|以下|起步|左右|以上|封顶", right)):
                continue
            if (mode == "buy" and float(a) >= 10000) or (mode == "rent" and float(a) < 100):
                unclear = True
                continue
        if not mode:
            continue
        unclear = False
        first = _cost(a, unit, mode)
        if b:
            low, high = first, _cost(b, v or u, mode)
        elif _bounds(left, right, "high") == "low":
            low = first
        else:
            high = first
    return low, high, unclear


def _location(s):
    cities, areas = [], []
    around = bool(re.search(r"深圳市?(?:的)?(?:附近|周边|周围|周遭|周边城市)|环深|临深|深莞惠", s))
    west = bool(re.search(r"南山|宝安|前海|蛇口", s))
    for part in re.split(r"[,。;\n]", s):
        commute = re.search(r"通勤|上班|工作地|公司在|每天去|开车去|出发去", part)
        if commute:
            continue
        restrict = re.search(r"改成|改到|改为|换到|改看|只看|只考虑|仅限|限于|只要|仅看", part)
        if restrict and (any(x in part for x in _CITY_NAMES) or any(x in part for names in _DISTRICTS.values() for x in names.split())):
            cities, areas, around = [], [], False
        found = [m[0] for m in re.finditer("|".join(_CITY_NAMES), part) if not re.search(r"不看|排除|不要|不考虑", part[:m.start()][-3:])]
        for c in found:
            if c not in cities:
                cities.append(c)
        for city, names in _DISTRICTS.items():
            if (found and city not in found) or (cities and city not in cities and not around):
                continue
            for m in re.finditer("|".join(sorted(names.split(), key=len, reverse=True)), part):
                if re.search(r"不看|排除|不要|不考虑", part[:m.start()][-3:]):
                    continue
                if not cities:
                    cities.append(city)
                if not around and m[0] not in areas:
                    areas.append(m[0].removesuffix("区") if m[0] == "惠阳区" else m[0])
    if around:
        cities = ["深圳", "东莞", "中山", "惠州"] if west else ["深圳", "东莞", "惠州", "中山"]
    elif not cities:
        cities = [c for c in _CITY_NAMES if c in s]
        if not cities and west:
            cities = ["深圳"]
    cities = [c for c in cities if not re.search(
        rf"(?:排除|不看|不要|不考虑|不去){c}|{c}(?:排除|不看|不要|不考虑|不去)", s
    )]
    explicit = re.search(r"(?:小区(?:名)?|地段|片区|区域|位置)\s*[:为是]\s*([\u4e00-\u9fffA-Za-z0-9]{2,18})", s)
    district = explicit[1] if explicit else "、".join(areas)
    if not district:
        for c in cities:
            m = re.search(c + r"市?([\u4e00-\u9fff]{1,6}(?:区|县|镇|街道|小区))(?=[,。;\n]|买|租|找|预算|$)", s)
            if m and not re.search(r"附近|周边|只看|买|租|找|通勤|附近", m[1]):
                district = m[1]
                break
    return cities, district


def parse(text: str) -> dict:
    """Extract hard limits and requests. The last explicit mode wins across turns."""
    s = _normalize(text)
    if re.search(r"\d{15,}", s):
        s = re.sub(r"\d{15,}", " ", s)
    mode = None
    for part in re.split(r"[,。;\n]", s):
        part = re.sub("不(?:想|要|考虑)?(?:买|租)", "", part)
        buy = re.search(r"买|购房|购置|出售|二手房|总价|新房|房款", part)
        rent = re.search(r"租|每月|/月|月付|月预算|[0-9](?:一|1)个月", part)
        if buy or rent:
            mode = "buy" if buy and not rent else "rent" if rent and not buy else None
    if re.search(r"买(?:房)?(?:还是|或者|或|和|、|跟|/|也行)?租|租(?:房)?(?:还是|或者|或|和|、|跟|/|也行)?买|可租可售|租售均可", s):
        mode = None
    if not mode and not re.search("买|租", s):
        if any(float(m[1]) >= 30 for m in re.finditer(rf"({_NUM})\s*(?:万元?|[wW])", s)) or "亿" in s:
            mode = "buy"
    cities, district = _location(s)
    revisions = re.split(r"改(?:为|成)?(?=买|租)|换成(?=租|买)", s)
    low, high, unclear = _budget(revisions[-1], mode)
    min_area = max_area = min_rooms = None
    for m in _AREA.finditer(s):
        if m[2]:
            min_area, max_area = float(m[1]), float(m[2])
        elif _bounds(s[:m.start()], s[m.end():], "low") == "high":
            max_area = float(m[1])
        else:
            min_area = float(m[1])
    for m in re.finditer(r"(\d+)\s*(?:室|居|房(?!价|源))", s):
        min_rooms = int(m[1])
    wish = re.sub(r"(?:不需要|不用|无需|不要|不要求|不考虑|不强求|不在乎)(?:有|带)?(?:车位|车库|花园|阳台|电梯|宠物|地铁|独卫|朝南|别墅|精装|整租)", "", s)
    features = [k for k, pattern in _REQUEST.items() if re.search(pattern, wish)]
    if "车库" in wish and re.search("独立(?!卫|阳台|厨|卧)|私家(?!花园)|封闭|能关门|可关门|能锁", wish) and "独立车库" not in features:
        features.insert(0, "独立车库")
    if "车库" in features and ("独立车库" in features or "车库入户" in features):
        features.remove("车库")
    if "内门入户" in features and "车库入户" in features:
        features.remove("车库入户")
        if "独立车库" not in features:
            features.insert(0, "车库")
    villa = bool(re.search(r"别墅|联排|双拼|叠墅|独栋|排屋|叠拼|合院", wish))
    keyword = next((word for word in ("车库", "阳台", "地铁", "电梯", "宠物", "独卫", "花园", "地下室", "朝南", "精装", "采光") if any(word in f for f in features)), "")
    questions = []
    if not mode:
        questions.append("你想买房还是租房？")
    if not cities:
        questions.append("想在哪座城市找房？")
    if high is not None and high <= 0:
        questions.append("请确认预算金额，最高预算需要大于零。")
    if (high is None and low is None and not (not mode and re.search(r"\d{3,}", s))) or unclear:
        questions.append({"buy": "购房总价预算是多少万元？", "rent": "每月租金预算是多少元？"}.get(mode, "预算是多少？请注明单位。"))
    if low is not None and high is not None and low > high:
        questions.append("预算下限高于上限，请确认预算范围。")
    if min_area is not None and max_area is not None and min_area > max_area:
        questions.append("请确认面积上下限。")
    return dict(mode=mode, cities=cities, district=district, maximum=high, minimum=low,
                min_area=min_area, max_area=max_area, min_rooms=min_rooms, villa=villa,
                features=features, questions=questions, keyword=keyword)


def rank(query: dict, item: dict) -> dict | None:
    """Reject known contradictions. Score explicit evidence, never implied amenities."""
    matched, pending = [], []
    if query.get("mode") and item.get("mode") and item["mode"] != query["mode"]:
        return None
    if query.get("mode") and not item.get("mode"):
        pending.append("租售类型")
    cities = query.get("cities") or []
    city = (item.get("city") or "").removesuffix("市")
    if cities and city and city not in cities:
        return None
    if cities and not city:
        pending.append("城市")
    body = "。".join(item.get(k) or "" for k in ("title", "description"))
    location = "。".join(item.get(k) or "" for k in ("community", "district", "title"))
    if query.get("district"):
        wanted = re.split(r"[、,，/]", query["district"])
        if any(x and x in location for x in wanted):
            matched.append("地段")
        elif item.get("district") and all(any(x == n for n in _DISTRICTS.get(city, "").split()) for x in wanted):
            known = [n for n in _DISTRICTS.get(city, "").split() if n in item["district"]]
            if known:
                return None
            pending.append("地段")
        else:
            pending.append("地段")
    for key, lower, upper, label in (
        ("price", "minimum", "maximum", "预算"),
        ("area", "min_area", "max_area", "面积"),
        ("rooms", "min_rooms", None, "房间数"),
    ):
        lo, hi = query.get(lower), query.get(upper)
        if lo is None and hi is None:
            continue
        value = item.get(key)
        if not isinstance(value, (float, int)) or value <= 0:
            pending.append(label)
        elif (lo is not None and value < lo) or (hi is not None and value > hi):
            return None
        else:
            matched.append(label)
    if query.get("villa"):
        if re.search(r"非别墅|不是别墅|别墅区.{0,5}(?:公寓|平层|高层住宅)", body):
            return None
        if re.search("别墅|联排|双拼|独栋|合院|排屋|叠墅|叠拼", body + "。" + (item.get("community") or "")):
            matched.append("别墅")
        elif re.search("普通住宅|公寓|高层住宅|平层|非别墅", body):
            return None
        else:
            pending.append("别墅")
    if any("车库" in f for f in query.get("features", [])) and re.search(_CONFLICT["车库"], body):
        return None
    for feature in query.get("features", []):
        if feature in _CONFLICT and re.search(_CONFLICT[feature], body):
            return None
        proof = _FEATURES.get(feature, re.escape(feature))
        explicit = bool(re.search(proof, body))
        if feature in {"内门入户", "可关门"}:
            explicit = any(
                re.search("车库|库内|库门", clause) and re.search(proof, clause)
                for clause in re.split(r"[。！!？?\n]", body)
            )
        if feature in {"车库", "独立车库", "车库入户"}:
            evidence = re.sub(r"车库[/、]车位|公共车库|小区车库|另购车库|车库另售|地下车库入口|车库车位|车库内车位", "", body)
            explicit = bool(re.search(proof, evidence))
        (matched if explicit else pending).append(feature)
    score = round(100 * len(matched) / max(1, len(matched) + len(pending)))
    if city in cities and len(cities) > 1:
        score = max(0, score - 2 * cities.index(city))
    return {"score": score, "matched": matched, "pending": pending}
