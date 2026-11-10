"""Build one frozen synthetic sample report in an isolated temporary database."""
import sys
from pathlib import Path
from unittest.mock import patch
root=Path(__file__).resolve().parent.parent
sys.path[:0]=[str(root),str(root/'tests')]
from test_p3_api import P3ApiTests
from backend.agent.store import initialize_agent
import backend.agent.graph as graph
case=P3ApiTests('test_frozen_synthetic_demo_end_to_end');case.setUp();initialize_agent()
try:
 with patch.object(graph,'DATA_DIR',case.root/'data'):
  source=root/'fixtures/demo/p6/AB_综合'
  for name,role,bidder in [('招标模板.txt','tender_template',''),('甲投标文件.txt','bid','甲'),('乙投标文件.txt','bid','乙'),('甲报价.csv','quote','甲'),('乙报价.csv','quote','乙'),('history.csv','history','')]:case.add(name,(source/name).read_text(),role,bidder)
  case.client.post(f'/api/cases/{case.cid}/screen').raise_for_status()
  response=case.client.post(f'/api/cases/{case.cid}/reports',json={'synthetic':True});response.raise_for_status();rid=response.json()['id']
  out=root/'fixtures/demo/p6/示例报告';out.mkdir(exist_ok=True)
  for fmt in ('pdf','html'):(out/f'合成案例报告.{fmt}').write_bytes(case.client.get(f'/api/reports/{rid}/{fmt}').content)
  print('已生成隔离合成样例报告，材料版本',response.json()['material_revision'])
finally:case.tearDown()
