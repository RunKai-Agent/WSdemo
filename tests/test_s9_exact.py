import random
import unittest
from backend.tools.text_exact import maximal_matches


def oracle(a,b,minimum=30):
    found=set()
    for i in range(len(a)):
        for j in range(len(b)):
            if i and j and a[i-1]==b[j-1]:
                continue
            n=0
            while i+n<len(a) and j+n<len(b) and a[i+n]==b[j+n]:
                n+=1
            if n>=minimum:
                found.add((i,i+n,j,j+n))
    return found


class ExactMatchTests(unittest.TestCase):
    def test_independent_oracle_random_and_embedded(self):
        rng=random.Random(20261112)
        for _ in range(80):
            a=''.join(rng.choice('甲乙丙丁戊己庚辛') for _ in range(85))
            b=''.join(rng.choice('甲乙丙丁戊己庚辛') for _ in range(85))
            offset=rng.randrange(45)
            b=b[:20]+a[offset:offset+30]+b[50:]
            self.assertEqual(set(maximal_matches(a,b)),oracle(a,b))

    def test_repeated_and_nested_matches(self):
        for a,b in [('甲'*60,'甲'*45),('甲'*32+'乙'+'甲'*32,'甲'*35),('a'*29,'a'*80)]:
            self.assertEqual(set(maximal_matches(a,b)),oracle(a,b))

    def test_distinct_runs_can_share_a_diagonal(self):
        a='甲'*35+'乙'+'丙'*35
        b='甲'*35+'丁'+'丙'*35
        self.assertEqual(set(maximal_matches(a,b)),oracle(a,b))
