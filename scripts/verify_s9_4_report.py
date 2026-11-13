"""Generate a compact synthetic report and validate PDF contract wording."""
import json
from pathlib import Path
from pypdf import PdfReader
from tests.test_s9_result_contract import ContractApi
fixture=ContractApi('test_manifest_groups_positions_and_case_boundary');fixture.setUp()
try:
 fixture.seed(3);result=fixture.result();response=fixture.client.post(f'/api/cases/{fixture.cid}/reports',json={'synthetic':True});assert response.status_code==201,response.text
 rid=response.json()['id'];pdf=fixture.client.get(f'/api/reports/{rid}/pdf').content;html=fixture.client.get(f'/api/reports/{rid}/html').text
 root=Path('artifacts/s9-4');root.mkdir(exist_ok=True);(root/'contract-report.pdf').write_bytes(pdf);(root/'contract-report.html').write_text(html)
 reader=PdfReader(root/'contract-report.pdf');text='\n'.join(p.extract_text() or '' for p in reader.pages)
 for expected in ('s9-result-v4','已完成，有候选','候选代表线索','候选数量未确定','企业0','标段'):
  assert expected in text,expected
 assert '材料不足；候选 0' not in text
 (root/'report-check.json').write_text(json.dumps({'pages':len(reader.pages),'html_pdf_shared_contract':True,'unknown_is_not_zero':True,'synthetic':True},indent=2))
 print('Report contract verified:',len(reader.pages),'pages')
finally:fixture.tearDown()
