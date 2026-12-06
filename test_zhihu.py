"""运行 .venv/bin/python -m unittest test_zhihu。测试使用本地 DOM 和内存库。"""
import json
import sqlite3
import unittest
from unittest.mock import patch

from playwright.sync_api import sync_playwright
from collect import DOM, zhihu_for_library, zhihu_identity
from library import init, save


class ZhihuTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = sync_playwright().start()
        cls.browser = cls.p.chromium.launch(channel='chrome')

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.p.stop()

    def capture(self, url, html, expanded=False):
        page = self.browser.new_page()
        try:
            page.route('**/*', lambda r: r.fulfill(body=html, content_type='text/html;charset=utf-8'))
            page.goto(url)
            entry = page.evaluate(DOM)
            if expanded:
                self.assertIsNone(entry)
                entry = page.evaluate(DOM)
            return entry
        finally:
            page.close()

    def test_target_and_expansion(self):
        html = """<h1>问题</h1><div class="AnswerItem" data-answer-id="8">另一条回答</div>
        <div class="AnswerItem" data-answer-id="9"><div class="RichContent is-collapsed">
        <div class="RichContent-inner">经过展开的内容</div>
        <button onclick="this.parentNode.classList.remove('is-collapsed');this.remove()">阅读全文</button></div></div>"""
        url = 'https://www.zhihu.com/question/1/answer/9'
        self.assertEqual(self.capture(url,html,True)['body'],'经过展开的内容')
        self.assertIsNone(self.capture(url,html.replace('data-answer-id="9"','data-answer-id="90"')))
        self.assertIsNone(self.capture(url,html.replace('阅读全文','购买后查看')))

    def test_question(self):
        url='https://www.zhihu.com/question/123?share_code=test'
        html='<main><h1 class="QuestionHeader-title">问题标题</h1><div class="QuestionRichText">补充说明</div><div class="AnswerItem">其他回答</div></main>'
        self.assertEqual(self.capture(url,html)['body'],'补充说明')
        self.assertIsNone(self.capture(url,html.replace('class="QuestionRichText"','class="QuestionRichText QuestionRichText--collapsed"')))
        self.assertEqual(self.capture(url,html.replace('补充说明',''))['kind'],'question')

    def test_upgrade(self):
        db=sqlite3.connect(':memory:')
        init(db)
        u='https://www.zhihu.com/question/123?share_code=test'
        with patch('collect.collect',side_effect=ValueError('HTTP 403')):
            bookmark=zhihu_for_library(u)
        # Pre-change record with an unnormalized URL and user metadata.
        key='url:'+u
        db.execute('INSERT INTO cards(id,url,payload,folder,starred) VALUES(?,?,?,?,1)',
                   (key,u,json.dumps(bookmark),'研究'))
        db.execute('INSERT INTO notes(card,quote,start,comment) VALUES(?,?,?,?)',(key,'',0,'笔记'))
        full=dict(platform='zhihu',id='123',kind='question',url=u.split('?')[0],title='问题',body='说明',author='',images=[])
        self.assertEqual(save(db,full),key)
        self.assertEqual(save(db,bookmark),key)
        row=db.execute('SELECT folder,starred,payload FROM cards WHERE id=?',(key,)).fetchone()
        self.assertEqual((row[0],row[1],json.loads(row[2])['body']),('研究',1,'说明'))
        self.assertEqual(db.execute('SELECT comment FROM notes WHERE card=?',(key,)).fetchone()[0],'笔记')
        article=dict(full,url='https://zhuanlan.zhihu.com/p/123',kind='article')
        self.assertNotEqual(save(db,article),key)
        self.assertNotEqual(zhihu_identity(u),zhihu_identity(article['url']))
        db.close()
