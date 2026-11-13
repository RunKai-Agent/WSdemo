import random
import unittest
from backend.tools.text_fingerprints import fingerprints, inverted_index, candidate_keys


class FingerprintTests(unittest.TestCase):
    def test_embedded_threshold_fragments_survive_context(self):
        rng = random.Random(910)
        for length in (30, 31, 50, 300):
            for _ in range(40):
                core = ''.join(chr(rng.randrange(0x4e00, 0x7fff)) for _ in range(length))
                left = '甲方前文'*rng.randrange(15) + core + '甲方后文'
                right = '乙方前文'*rng.randrange(15) + core + '乙方后文'
                index = inverted_index({'right': right})
                self.assertIn('right', candidate_keys(left, index))

    def test_rightmost_tie_is_stable(self):
        result = fingerprints('甲' * 100)
        self.assertEqual([position for _, position in result], list(range(20,91)))

    def test_short_input_and_unicode(self):
        self.assertEqual(fingerprints('短文'), [])
        self.assertEqual(fingerprints('🙂'*30), fingerprints('🙂'*30))

    def test_no_pair_expansion(self):
        index = inverted_index({str(i): '公共模板'*100 for i in range(100)})
        self.assertEqual(len(candidate_keys('公共模板'*20, index)), 100)
