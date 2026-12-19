"""Offline tests with synthetic fragments only."""
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from zhunaer import source


def card(channel="esf", city="dg", amount="400万", code=1):
    return f"""
    <li><a href="//m.fang.com/{channel}/{city}/3_{code}.html?tracking=1">
    <div class="txt"><h3>示例<span>花园</span>带阳台</h3>
    <p><span>121.5㎡</span><span>3室2厅</span><span>南</span><span>示例花园</span></p>
    <p><span class="flor">3天前</span> 南山 - 示例花园</p>
    <div class="price"><em>{amount}</em><span>12500元/㎡</span></div></div></a></li>"""


@patch("zhunaer.source.get_bytes")
class SourceTests(unittest.TestCase):
    def test_buy_filters_and_gbk(self, get):
        html = ('<ul id="content">' + card() * 2 + card(amount="501万", code=2)
                + card(city="sz", code=3) + card(amount="面议", code=4) + "</ul>")
        get.return_value = html.encode("gbk")
        rows = source.search("东莞市", "buy", "私家车库", True, 500)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["price"], 400)
        self.assertEqual(rows[0]["community"], "示例花园")
        self.assertEqual(rows[0]["area"], 121.5)
        self.assertEqual(rows[0]["url"], "https://m.fang.com/esf/dg/3_1.html")
        link = urlsplit(get.call_args.args[0])
        self.assertEqual(link.path, "/esf_bs/dg/m0,500/")
        self.assertEqual(parse_qs(link.query), {"keyword": ["私家车库"]})

    def test_rental_district_and_units(self, get):
        get.return_value = ('<ul id="content">' + card("zf", "sz", "4300元/月")
                            + card("zf", "sz", "320万", 3) + "</ul>").encode()
        rows = source.search("深圳", "rent", "南山区", maximum=4500)
        get.assert_called_once_with("https://m.fang.com/zf/sz_87/p1,4500/")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["district"], "南山")
        self.assertEqual(rows[0]["community"], "示例花园")
        self.assertEqual(rows[0]["price"], 4300)

    def test_no_results_ignores_recommendations(self, get):
        get.return_value = ('<input data-id="total" value="0">'
                            '<ul id="content">' + card() + "</ul>").encode()
        self.assertEqual(source.search("东莞", "buy"), [])

    def test_rent_detail_keeps_plans_and_discards_contacts(self, get):
        get.return_value = """
        <section class="xqCard"><h1>示例三房</h1><div class="zf-price">
        <div class="price"><div>4200</div><div>元/月</div></div></div>
        <ul class="hxStyle-left"><li>3室2厅1卫 整租</li><li>82.5㎡ 面积</li></ul>
        <div class="lp-name"><span>示例小区</span></div><p class="time">2026-06-07更新</p>
        </section><a href="/zf/sz_87/">南山租房</a>
        <div class="xq-ptList"><ul>
        <li class="dianti"><span>电梯</span></li>
        <li class="yangtai"><span>阳台</span></li>
        <li class="duliweishengjian dis"><span>独立卫生间</span></li>
        </ul></div>
        <li><h3>房源亮点</h3><p>大阳台，微信：testcontact</p></li>
        <li><h3>服务介绍</h3><p>不应显示</p></li>
        <li data-name="图片"><img src="//img1.soufunimg.com/test.jpg"></li>
        <li data-name="图片"><img src="//img1.soufunimg.com.example.org/test.jpg"></li>
        <li data-name="户型"><img src="//img1.soufunimg.com/plan.png"></li>""".encode()
        item = source.detail("https://m.fang.com/zf/sz/3_1.html")
        self.assertEqual(item["published"], "2026-06-07")
        self.assertEqual((item["rooms"], item["area"], item["price"]), (3, 82.5, 4200))
        self.assertEqual(item["description"], "整租，电梯，阳台，大阳台")
        self.assertEqual(len(item["images"]), 2)
        self.assertEqual(item["plans"], [item["images"][-1]])

    def test_sale_detail(self, get):
        get.return_value = """
        <section class="xqCard"><h1>示例住宅</h1>
        <ul class="fy-info-list"><li>315.5万 总价</li><li>2室1厅 户型</li><li>81㎡ 建筑面积</li></ul>
        <ul class="flextable"><li><span>发布</span><p>2026-01-02</p></li></ul></section>
        <a><span>小区</span><p>示例小区(惠城-示例片区)</p></a>""".encode()
        item = source.detail("https://m.fang.com/esf/huizhou/8_2.html")
        self.assertEqual((item["city"], item["district"]), ("惠州", "惠城"))
        self.assertEqual((item["price"], item["rooms"]), (315.5, 2))
        self.assertEqual(item["published"], "2026-01-02")

    def test_foreign_url_rejected_and_verification_stops(self, get):
        with self.assertRaises(ValueError):
            source.detail("https://other.example/esf/sz/3_9.html")
        get.assert_not_called()
        get.return_value = "<title>安全验证</title>".encode()
        with self.assertRaises(RuntimeError):
            source.search("中山", "rent")
        get.assert_called_once()
