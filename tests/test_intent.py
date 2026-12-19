import unittest

from zhunaer.intent import parse, rank


class IntentTests(unittest.TestCase):
    def test_followup(self):
        q = parse("深圳周边买别墅，预算420万元\n宝安通勤\n要求独立可关门的车库及内门入户")
        self.assertEqual(q["cities"], ["深圳", "东莞", "中山", "惠州"])
        self.assertEqual(q["district"], "")
        self.assertEqual(q["keyword"], "车库")
        self.assertEqual(q["features"], ["独立车库", "可关门", "内门入户"])
        self.assertFalse(q["questions"])

    def test_price_units(self):
        for text, mode, amount in [
            ("南京买500W", "buy", 500),
            ("南京买5000000元", "buy", 500),
            ("北京买三百万", "buy", 300),
            ("广州租5000", "rent", 5000),
            ("深圳南山整租2房7000阳台", "rent", 7000),
            ("深圳租房每月5000", "rent", 5000),
            ("杭州租五千元", "rent", 5000),
            ("上海租1.2万/月", "rent", 12000),
            ("成都租房，4k以内", "rent", 4000),
            ("深圳租房\n5000\n改成6500", "rent", 6500),
        ]:
            with self.subTest(text=text):
                q = parse(text)
                self.assertEqual((q["mode"], q["maximum"]), (mode, amount))
                self.assertFalse(q["questions"])

    def test_ranges(self):
        q = parse("杭州余杭买房，300-500万，80-120平，三房")
        self.assertEqual((q["minimum"], q["maximum"]), (300, 500))
        self.assertEqual((q["min_area"], q["max_area"], q["min_rooms"]), (80, 120, 3))
        self.assertEqual(q["district"], "余杭")
        self.assertEqual(parse("北京买房，300万以上，最多500万")["minimum"], 300)
        self.assertTrue(parse("北京租房，8000-4000元")["questions"])

    def test_ambiguous(self):
        for text in ["找房", "上海三室100平", "深圳5000", "深圳买房首付100万", "深圳租1.2", "买500W"]:
            with self.subTest(text=text):
                self.assertTrue(parse(text)["questions"])

    def test_later_restrictions(self):
        q = parse("深圳附近买房380万，南山通勤\n仅限东莞长安")
        self.assertEqual((q["cities"], q["district"]), (["东莞"], "长安"))
        q = parse("深圳周边买房380万\n只看宝安")
        self.assertEqual((q["cities"], q["district"]), (["深圳"], "宝安"))
        q = parse("深圳周边买房380万，惠州不考虑")
        self.assertNotIn("惠州", q["cities"])
        self.assertTrue(parse("深圳买380万\n改租")["questions"])

    def test_natural_rental(self):
        q = parse("深圳南山租房2000-3000，两室一厅，独卫、有阳台、近地铁、朝南、采光好、可养狗")
        self.assertEqual((q["minimum"], q["maximum"]), (2000, 3000))
        self.assertEqual(set(q["features"]), {"独卫", "阳台", "近地铁", "朝南", "采光", "可养宠物"})
        self.assertEqual(parse("上海租1万2")["maximum"], 12000)
        self.assertEqual(parse("深圳租房，月租5,000元")["maximum"], 5000)

    def test_garage(self):
        q = parse("杭州买650万别墅，独立可关门车库，内门入户")
        item = dict(city="杭州", mode="buy", price=490, title="联排别墅，带两个车位")
        weak = rank(q, item)
        self.assertIn("独立车库", weak["pending"])
        self.assertIn("内门入户", weak["pending"])
        item["title"] = "联排别墅带独立车库，电动车库门，可从内门直接进家"
        strong = rank(q, item)
        self.assertFalse(strong["pending"])
        self.assertGreater(strong["score"], weak["score"])
        self.assertIsNone(rank(q, {**item, "title": "联排别墅只有车位"}))

    def test_hard_limits(self):
        q = parse("深圳南山租房，4000-6000元，60平以上，两室，整租可养猫，近地铁")
        item = dict(city="深圳", district="南山区", mode="rent", price=5500, rooms=2, area=68, title="整租近地铁，可养猫")
        self.assertFalse(rank(q, item)["pending"])
        for k, v in [("price", 3999), ("price", 6001), ("rooms", 1), ("area", 59),
                     ("city", "东莞"), ("mode", "buy"), ("district", "宝安"), ("title", "禁止养宠物")]:
            with self.subTest(field=k, value=v):
                self.assertIsNone(rank(q, {**item, k: v}))
        self.assertIn("面积", rank(q, {**item, "area": None})["pending"])


if __name__ == "__main__":
    unittest.main()
