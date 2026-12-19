"""Read public Fang mobile listing pages. No account or browser state is used."""
from __future__ import annotations

import math
import re
from urllib.parse import urlencode, urljoin, urlsplit

from bs4 import BeautifulSoup

from .net import get_bytes


# City codes from the public Fang city selector. Availability varies by city.
CITIES = {
    "北京": "bj", "上海": "sh", "天津": "tj", "重庆": "cq", "广州": "gz",
    "深圳": "sz", "惠州": "huizhou", "东莞": "dg", "佛山": "fs", "中山": "zs",
    "珠海": "zh", "江门": "jm", "肇庆": "zhaoqing", "清远": "qingyuan", "汕头": "st",
    "汕尾": "shanwei", "潮州": "chaozhou", "湛江": "zj", "茂名": "maoming", "梅州": "meizhou",
    "韶关": "shaoguan", "河源": "heyuan", "阳江": "yangjiang", "揭阳": "jieyang", "云浮": "yunfu",
    "杭州": "hz", "宁波": "nb", "温州": "wz", "嘉兴": "jx", "金华": "jh",
    "湖州": "huzhou", "绍兴": "sx", "台州": "tz", "丽水": "ls", "舟山": "zhoushan",
    "南京": "nanjing", "苏州": "suzhou", "无锡": "wuxi", "常州": "cz",
    "徐州": "xz", "南通": "nt", "盐城": "yancheng", "淮安": "huaian", "昆山": "ks",
    "镇江": "zhenjiang", "宿迁": "sq", "泰州": "taizhou", "武汉": "wuhan", "宜昌": "yc",
    "襄阳": "xiangyang", "长沙": "cs", "株洲": "zhuzhou", "岳阳": "yueyang", "南昌": "nc",
    "赣州": "ganzhou", "福州": "fz", "厦门": "xm", "泉州": "qz", "漳州": "zhangzhou",
    "成都": "cd", "绵阳": "mianyang", "乐山": "leshan", "西安": "xian", "咸阳": "xianyang",
    "兰州": "lz", "西宁": "xn", "银川": "yinchuan", "乌鲁木齐": "xj", "昆明": "km",
    "大理": "dali", "丽江": "lijiang", "贵阳": "gy", "南宁": "nn", "柳州": "liuzhou",
    "桂林": "guilin", "北海": "bh", "三亚": "sanya", "济南": "jn",
    "青岛": "qd", "烟台": "yt", "潍坊": "wf", "临沂": "linyi", "郑州": "zz",
    "洛阳": "ly", "开封": "kaifeng", "合肥": "hf", "芜湖": "wuhu", "石家庄": "sjz",
    "唐山": "ts", "廊坊": "lf", "保定": "bd", "秦皇岛": "qhd", "太原": "taiyuan",
    "呼和浩特": "nm", "包头": "bt", "沈阳": "sy", "大连": "dl", "长春": "changchun",
    "哈尔滨": "hrb", "拉萨": "lasa",
}
_CODES = {v: k for k, v in CITIES.items()}
_ROOT = "https://m.fang.com"
_DETAIL = re.compile(r"https://m\.fang\.com/(esf|zf)/([a-z]+)/[0-9]+_[0-9]+\.html")
_PRICE = {"buy": r"([\d.]+)\s*万", "rent": r"([\d.]+)\s*元/月"}
_AREA = r"(\d+(?:\.\d+)?)\s*(?:㎡|m²|平米)"
_DATE = r"\d{4}-\d{2}-\d{2}"
# Exact district filters prevent matches on similarly named developments.
_DISTRICTS = {
    "sz": {"龙岗": 90, "龙华": 13080, "宝安": 89, "南山": 87, "福田": 85,
           "罗湖": 86, "坪山": 13081, "光明": 13079, "盐田": 88, "大鹏": 13082},
    "dg": {"莞城": 97, "东城": 98, "南城": 99, "万江": 100, "虎门": 101,
           "厚街": 102, "樟木头": 103, "常平": 104, "长安": 105, "凤岗": 108,
           "黄江": 803, "塘厦": 110, "清溪": 805, "大岭山": 121, "沙田": 801,
           "松山湖": 927, "石碣": 106, "寮步": 802, "大朗": 117},
    "zs": {"坦洲": 714, "三乡": 712, "南朗": 711, "小榄": 698, "火炬开发区": 703},
    "huizhou": {"惠城": 638, "仲恺": 1181, "惠阳": 91, "大亚湾": 96, "博罗": 93,
                "惠东": 92, "龙门": 94},
}
_CONTACT = re.compile(
    r"(?:\d[\s-]*){7,}|[a-z0-9._+-]+@|https?://|www\.|微信|加微|电话|联系|咨询|"
    r"经纪人|中介|扫码|致电|热线|来电|本人|我叫|[先生女士]{2}|(?:微|v)信|vx|qq号",
    re.I,
)


def _page(url: str) -> BeautifulSoup:
    data = get_bytes(url)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("gb18030", errors="replace")
    root = BeautifulSoup(text, "html.parser")
    title = _text(root.title)
    if re.search(r"访问验证|安全验证|验证码|登录|访问异常|访问受限", title):
        raise RuntimeError("来源要求验证，已停止读取该页面")
    return root


def _text(tag) -> str:
    return " ".join(tag.get_text(strip=True).split()) if tag else ""


def _safe(text: str, limit: int = 120) -> str:
    parts = re.split(r"[，。！？,;；\n]+", text)
    return "，".join(p.strip() for p in parts if p.strip() and not _CONTACT.search(p))[:limit]


def _number(pattern, text, cast=float):
    match = re.search(pattern, text)
    if not match:
        return None
    try:
        n = cast(match[1])
        return n if 0 < n < 1e10 else None
    except ValueError:
        return None


def _photo(raw: str) -> str:
    link = urljoin(_ROOT, raw)
    p = urlsplit(link)
    if p.scheme != "https" or not re.fullmatch(r"[a-z0-9-]+\.soufunimg\.com", p.netloc):
        return ""
    if not re.search(r"\.(?:jpe?g|png|webp)$", p.path, re.I) or "common_m/" in p.path:
        return ""
    return link


def _card(anchor, city: str, mode: str, district: str) -> dict | None:
    link = urljoin(_ROOT, anchor["href"].split("?")[0])
    parsed = _DETAIL.fullmatch(link)
    channel = "zf" if mode == "rent" else "esf"
    if not parsed or parsed.groups() != (channel, CITIES[city]):
        return None
    title = _safe(_text(anchor.select_one("h3")))
    price = _number(_PRICE[mode], _text(anchor.select_one(".price")))
    if not title or not price:
        return None
    lines = anchor.select(".txt > p")
    first = _text(lines[0]) if lines else ""
    community = ""
    if mode == "rent" and len(lines) > 1:
        # Strip relative publication times, which do not establish an exact date.
        for badge in lines[1].select(".flor"):
            badge.decompose()
        location = _text(lines[1])
        if "-" in location:
            district, community = map(str.strip, location.split("-", 1))
        else:
            community = location
    elif lines:
        spans = lines[0].select("span")
        if len(spans) >= 2:
            community = _text(spans[-1])
    img = anchor.select_one("img[data-original]")
    preview = _photo(img["data-original"]) if img else ""
    desc = [_text(t) for t in anchor.select(".stag span")]
    desc.extend(re.findall(r"整租|合租|独栋|联排|双拼|叠加", first))
    return {
        "url": link, "mode": mode, "city": city, "title": title, "price": price,
        "district": _safe(district), "community": _safe(community),
        "area": _number(_AREA, first), "rooms": _number(r"(\d+)室", first, int),
        "description": _safe("，".join(desc)), "images": [preview] if preview else [],
        "plans": [], "published": "",
    }


def search(city: str, mode: str, keyword: str = "", villa: bool = False,
           maximum: float | None = None, limit: int = 12) -> list[dict]:
    """Retrieve one public results page, omitting recommendations and over-budget rows."""
    city = city.strip().removesuffix("市")
    if city not in CITIES or mode not in _PRICE:
        raise ValueError("暂不支持该城市或交易类型")
    if limit <= 0:
        return []
    code = CITIES[city]
    keyword = keyword.strip()
    district = re.sub(r"(?:新区|区|镇)$", "", keyword)
    district_id = _DISTRICTS.get(code, {}).get(keyword) or _DISTRICTS.get(code, {}).get(district)
    location = f"{code}_{district_id}" if district_id else code
    kind = "zf" if mode == "rent" else ("esf_bs" if villa else "esf")
    url = f"{_ROOT}/{kind}/{location}/"
    if maximum is not None:
        if not math.isfinite(maximum) or maximum <= 0:
            raise ValueError("预算上限应为正数")
        prefix = "p1" if mode == "rent" else "m0"
        url += f"{prefix},{math.ceil(maximum)}/"
    params = {}
    if villa and mode == "rent":
        params["purpose"] = "别墅"
    if keyword and not district_id:
        params["keyword"] = keyword
    root = _page(url + ("?" + urlencode(params) if params else ""))
    count = root.select_one('input[data-id="total"]')
    if count and str(count.get("value", "")).isdigit():
        limit = min(limit, int(count["value"]))
    if not limit:
        return []
    results = root.select_one("ul#content")
    if not results:
        raise RuntimeError("未识别到房源列表，来源可能需要验证或已改版")
    rows = {}
    for a in results.select("li > a[href]"):
        item = _card(a, city, mode, keyword if district_id else "")
        if item and (maximum is None or item["price"] <= maximum):
            rows[item["url"]] = item
        if len(rows) >= limit:
            break
    return list(rows.values())


def _gallery(root):
    images, plans = [], []
    for slide in root.select('li[data-name="图片"], li[data-name="户型"]'):
        tag = slide.find("img")
        if not tag:
            continue
        url = _photo(tag.get("data-original") or tag.get("src") or "")
        if url and url not in images:
            images.append(url)
        if url and slide["data-name"] == "户型" and url not in plans:
            plans.append(url)
    return images, plans


def detail(url: str) -> dict:
    """Read a listing. The date on a rental detail page is its last update."""
    match = _DETAIL.fullmatch(url)
    if not match or match[2] not in _CODES:
        raise ValueError("仅支持房天下移动端已支持城市的房源详情链接")
    kind, code = match.groups()
    mode = "rent" if kind == "zf" else "buy"
    root = _page(url)
    card = root.select_one(".xqCard")
    if not card or not card.h1:
        raise RuntimeError("房源可能已下架或页面格式已变化")
    fields = {}
    for span in root.select(".xqCard .flextable li span"):
        fields[_text(span)] = _text(span.find_next_sibling("p"))
    if mode == "rent":
        price_text = _text(card.select_one(".zf-price .price"))
        info = _text(card.select_one(".hxStyle-left"))
        community = _text(card.select_one(".lp-name span"))
        date = _text(card.select_one(".time"))
    else:
        info = _text(card.select_one(".fy-info-list"))
        price_text = info
        label = root.find("span", string="小区")
        community = _text(label.find_next_sibling("p")) if label else ""
        date = fields.get("发布", "")
    district = ""
    district_link = root.find("a", href=re.compile(rf"/{kind}/{code}_\d+/$"))
    if district_link:
        district = re.sub(r"(?:二手房|租房)$", "", _text(district_link))
    if loc := re.search(r"[(（]([^()（）-]+)-[^()（）]+[)）]$", community):
        district = loc[1]
        community = community[:loc.start()]
    desc = [fields.get("装修", ""), fields.get("楼型", "")]
    desc.extend(_text(t) for t in card.select(".stags span"))
    desc.extend(re.findall("整租|合租", info))
    if mode == "rent":
        # The rental page lists all possible amenities. Greyed-out items
        # carry the dis class and do not establish that an amenity is present.
        active = root.select(".xq-ptList li:not(.dis) > span")
        desc.extend(_text(t) for t in active if _text(t) in {
            "阳台", "独立阳台", "电梯", "独立卫生间", "露台", "可做饭", "空调", "冰箱", "洗衣机",
        })
    for heading in root.select("li > h3"):
        if _text(heading).startswith(("核心卖点", "房源亮点")):
            desc.append(_text(heading.find_next_sibling("p")))
            break
    images, plans = _gallery(root)
    date_match = re.search(_DATE, date)
    title = _safe(_text(card.h1))
    price = _number(_PRICE[mode], price_text)
    if not title or not price:
        raise RuntimeError("无法确认房源标题或对应计价单位")
    return {
        "url": url, "mode": mode, "city": _CODES[code], "title": title,
        "community": _safe(community), "district": _safe(district), "price": price,
        "area": _number(_AREA, info), "rooms": _number(r"(\d+)室", info, int),
        "published": date_match[0] if date_match else "",
        "description": _safe("，".join(dict.fromkeys(desc)), 300),
        "images": images, "plans": plans,
    }
