"""Independent labelled boundary examples and exhaustive equality for selection."""
import importlib.util,itertools,json,unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location('selection','scripts/benchmark_s9.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class SelectionTest(unittest.TestCase):
 def test_labelled_boundaries_all_routes(self):
  cases=json.loads(Path('fixtures/holdout/s9/labelled.json').read_text())
  for case in cases:
   for route in ['winnowing','full30','suffix']:
    with self.subTest(case=case['name'],route=route):
     index,k=m.build(case['texts'],route);pairs,loc,_=m.retrieve(case['texts'],index,k)
     self.assertEqual(sorted(map(list,pairs)),case['expected_pairs'])
     for key,(i,e,j,f) in loc.items():
      a,b=map(int,key.split(':'));self.assertEqual(case['texts'][a][i:e],case['texts'][b][j:f]);self.assertGreaterEqual(e-i,30)
 def test_random_against_independent_exhaustive_oracle(self):
  import random
  rng=random.Random(911)
  for n in range(25):
   docs=[''.join(rng.choice('甲乙丙丁戊') for _ in range(80)) for _ in range(4)]
   if n%2:docs[1]=docs[1][:10]+docs[0][20:50]+docs[1][40:]
   expected=m.oracle(docs)
   for route in ['winnowing','full30','suffix']:
    index,k=m.build(docs,route);self.assertEqual(m.retrieve(docs,index,k)[0],expected)
 def test_hash_collision_is_not_evidence(self):
  docs=['甲'*50,'乙'*50]
  self.assertEqual(m.retrieve(docs,{0:[(0,0),(1,0)]},10)[0],set())
