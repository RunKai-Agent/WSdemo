import unittest
from backend.tools.text_sources import normalized_runs

class SourceMappingTests(unittest.TestCase):
    def test_adjacent_lines_map_to_both_original_blocks(self):
        blocks=[{'source':'one','text':'Ａ 甲乙','location':{'page':1,'line':4,'method':'text'}},
                {'source':'two','text':'丙丁','location':{'page':1,'line':5,'method':'text'}}]
        runs=normalized_runs(blocks)
        self.assertEqual(runs[0].text,'a甲乙丙丁')
        self.assertEqual([(x['source'],x['start'],x['end']) for x in runs[0].locate(1,5)], [('one',2,4),('two',0,2)])

    def test_unknown_order_cross_page_and_cells_do_not_join(self):
        blocks=[{'source':'a','text':'甲','location':{'page':1,'line':1}},
                {'source':'b','text':'乙','location':{'page':2,'line':2}},
                {'source':'c','text':'丙','location':{'page':2}},
                {'source':'d','text':'丁','location':{'sheet':'S','line':3}}]
        self.assertEqual([r.text for r in normalized_runs(blocks)], list('甲乙丙丁'))

    def test_docx_table_and_ocr_are_boundaries(self):
        blocks=[{'source':'a','text':'甲','location':{'line':1,'method':'docx_table'}}, {'source':'b','text':'乙','location':{'line':2,'method':'docx_table'}}, {'source':'c','text':'丙','location':{'line':3,'method':'ocr'}}]
        self.assertEqual([r.text for r in normalized_runs(blocks)], list('甲乙丙'))

    def test_expansion_points_back_to_original(self):
        run=normalized_runs([{'source':'x','text':'㍿','location':{'line':1}}])[0]
        self.assertEqual(run.text,'株式会社')
        self.assertEqual(run.locate(0,4)[0]['end'],1)
