import io
from unittest import TestCase, mock
from PIL import Image
from zhunaer import net, engine, pictures


class Integration(TestCase):
    def test_valid_addresses(self):
        for u in ('https://m.fang.com/zf/sz_87/p1,7000/',
                  'https://m.fang.com/esf_bs/zs/m0,450/?keyword=%E8%BD%A6%E5%BA%93',
                  'https://cdnsfb.soufunimg.com/sfb/home/1.jpeg'):
            self.assertTrue(net.allowed(u))
        for u in ('file:///etc/hosts','https://m.fang.com@fake.com/zf/gz/',
                  'https://127.0.0.1/','https://m.fang.com/esf/sz/?token=a',
                  'https://m.fang.com/zf/sz/?keyword=https://site.com',
                  'https://img.soufunimg.com.fake.com/a.jpg',
                  'https://m.fang.com/zf/sz/../admin'):
            self.assertFalse(net.allowed(u))

    @mock.patch('zhunaer.engine.source.search')
    def test_questions_do_not_search(self,search):
        self.assertTrue(engine.run("找房预算不确定")['query']['questions'])
        with self.assertRaises(ValueError):
            engine.run('租房','https://localhost.invalid/')
        search.assert_not_called()

    @mock.patch('zhunaer.engine.source.search')
    @mock.patch('zhunaer.engine.source.detail')
    def test_recheck(self, detail, search):
        row=dict(title='整租阳台两房',community='测试小区',area=66,price=4800,city='深圳',mode='rent',
                 rooms=2,district='南山',description='',published='2026-01-10',images=[],plans=[],
                 url='https://m.fang.com/zf/sz/1_20.html')
        search.return_value=[row.copy()]
        detail.return_value=dict(row,price=5800)
        r=engine.run('深圳南山租房，5000元以内，两房，要有阳台')
        self.assertEqual(r['items'],[])
        self.assertEqual(search.call_count,2)
        self.assertEqual(detail.call_count,1)

    def test_real_pixels_not_painted_when_empty(self):
        buf=io.BytesIO()
        Image.new('RGB',(900,680),'white').save(buf,'JPEG')
        original=buf.getvalue()
        self.assertEqual(pictures.render(original,[]),original)
        marked=pictures.render(original,[dict(x=.3,y=.4,w=.2,h=.1,label='阳台',source='图中文字')])
        with Image.open(io.BytesIO(marked)) as out:
            self.assertGreater(out.height,680)
            self.assertLess(min(out.getpixel((275,267))),180)

    def test_card_only_does_not_prove_a_private_garage(self):
        data=dict(title='别墅，门口有停车位',price=230,city='东莞',mode='buy',area=160,description='独栋',url='test')
        with mock.patch('zhunaer.engine.source.search',return_value=[data]):
            self.assertFalse(engine.run('东莞买别墅，独立车库，260万以内')['items'])
