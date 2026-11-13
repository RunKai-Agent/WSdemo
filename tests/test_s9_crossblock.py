import unittest
from backend.tools.text_crossblock import compare_crossblock
from backend.tools.text_compare import compare_documents

def line(text, source, n):
    return {'text':text,'source':source,'location':{'line':n,'method':'text'}}

class CrossBlockTests(unittest.TestCase):
    def test_same_passage_split_across_different_lines(self):
        text='甲乙丙丁戊己庚辛壬癸'*5
        left=[line(text[:20],'a1',1),line(text[20:],'a2',2)]
        right=[line(text[:35],'b1',1),line(text[35:],'b2',2)]
        found,complete,_=compare_crossblock(left,right,[line('完全不同的模板','t',1)])
        self.assertTrue(complete)
        self.assertTrue(any(set(x['sources'])=={'a1','a2','b1','b2'} for x in found))
    def test_integrated_screen_keeps_all_evidence_ids(self):
        text='甲乙丙丁戊己庚辛壬癸'*5
        result=compare_documents([line(text[:20],'a1',1),line(text[20:],'a2',2)], [line(text[:25],'b1',1),line(text[25:],'b2',2)], [line('不同模板内容','t',1)])
        candidate=next(x for x in result.findings_candidates if x.get('cross_block'))
        self.assertEqual(set(candidate['sources']),{'a1','a2','b1','b2'})
        self.assertEqual(result.status,'ok')

    def test_template_explains_cross_block(self):
        text='甲乙丙丁戊己庚辛壬癸'*5
        found,complete,_=compare_crossblock([line(text[:20],'a',1),line(text[20:],'a2',2)], [line(text[:20],'b',1),line(text[20:],'b2',2)], [line(text,'t',1)])
        self.assertTrue(complete);self.assertEqual(found,[])
    def test_unordered_blocks_not_joined(self):
        text='甲乙丙丁戊己庚辛壬癸'*5
        a=[line(text[:20],'a',1),line(text[20:],'a2',3)]
        found,complete,_=compare_crossblock(a,[line(text,'b',1)],[line('不相关','t',1)])
        self.assertTrue(complete);self.assertEqual(found,[])

    def test_template_cannot_join_separated_short_novel_runs(self):
        prefix='甲乙丙丁戊己庚辛壬癸'*2
        template='abcdefghijklmnopqrstuvwxzy0123456789'
        suffix='子丑寅卯辰巳午未申酉'*2
        text=prefix+template+suffix
        result=compare_documents([line(text,'a',1)],[line(text,'b',1)],[line(template,'t',1)])
        self.assertEqual(result.findings_candidates,[])
