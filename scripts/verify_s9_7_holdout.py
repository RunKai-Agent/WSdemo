"""Final labelled holdout via production HTTP adapters and immutable sources."""
import hashlib,itertools,json
from pathlib import Path
from tests.test_s9_result_contract import ContractApi
from backend.s9.positions import Directory
from backend.s9.payloads import full_text
path=Path('fixtures/holdout/s9/final-labels.json');sealed=json.loads(Path('artifacts/s9-7/holdout-input-hash.json').read_text());assert hashlib.sha256(path.read_bytes()).hexdigest()==sealed['sha256']
rows=[]
for case in json.loads(path.read_text())['cases']:
 f=ContractApi('test_manifest_groups_positions_and_case_boundary');f.setUp()
 try:
  f.add('template.txt',case['template'],'tender_template');ids=[f.add(f'bid{i}.txt',text,'bid',f'企业{i}') for i,text in enumerate(case['texts'])]
  response=f.client.post(f'/api/cases/{f.cid}/screen');assert response.status_code==200,response.text;r=response.json();actual=[]
  for g in r['results']:
   if g['tool']!='compare_documents':continue
   assert g['status']=='ok' and g['coverage']['complete'] and g['contract']['candidate_count'] is not None
   if g['findings_candidates']:actual.append(sorted([ids.index(g['inputs']['a']),ids.index(g['inputs']['b'])]))
   for eid in g['evidence_ids']:assert f.client.get(f'/api/cases/{f.cid}/evidence/{eid}').status_code==200
  assert sorted(actual)==case['expected'],(case['name'],actual,case['expected'])
  directory=Directory(r)
  for content in r['text_content_groups']:
   text=full_text(content,r['text_objects'],normalized=True);assert len(text)>=30
   spans=directory.content_sources(text);assert spans
   for span in spans:assert 0<=span['start']<span['end']
  rows.append({'name':case['name'],'expected_pairs':case['expected'],'actual_pairs':sorted(actual),'sources_valid':True,'coverage_complete':True,'content_groups':len(r['text_content_groups'])})
 finally:f.tearDown()
result={'status':'passed','input_sha256':sealed['sha256'],'cases':rows,'scope':'Literal >=30 normalized Unicode characters within trusted order; template-explained content excluded, not a legal anomaly classifier'}
Path('artifacts/s9-7/holdout.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps({'status':'passed','cases':len(rows)}))
