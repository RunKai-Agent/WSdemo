"""Bounded first/last-page resource probe, without expanding occurrence pairs."""
import json,resource,time
from pathlib import Path
from unittest.mock import patch
from tests.test_s9_result_contract import ContractApi
from backend.s9.positions import cursor_encode
from backend.tools.text_catalog import MatchCatalog
fixture=ContractApi('test_manifest_groups_positions_and_case_boundary');fixture.setUp()
try:
 with patch.object(MatchCatalog,'matches',side_effect=AssertionError('Do not expand all position pairs')):
  fixture.seed(2,'甲'*6000);r=fixture.result();base=fixture.path(r)
  start=time.perf_counter();first=fixture.client.get(base+'/groups?limit=20');first_seconds=time.perf_counter()-start;assert first.status_code==200
  cursor=cursor_encode(r['snapshot_key']+':groups',[0,6000-30+1-3])
  start=time.perf_counter();last=fixture.client.get(base+'/groups',params={'cursor':cursor,'limit':20});last_seconds=time.perf_counter()-start;assert last.status_code==200,last.text
  values=last.json();assert [g['length'] for g in values['items']]==[32,31,30] and values['complete']
  group=values['items'][-1];start=time.perf_counter();positions=fixture.client.get(base+f"/groups/{group['id']}/occurrences",params={'reference':group['reference'],'limit':20});position_seconds=time.perf_counter()-start;assert positions.status_code==200 and len(positions.json()['items'])==20 and positions.json()['next_cursor']
  result={'characters':12000,'maximal_content_groups':5971,'first_page_seconds':first_seconds,'last_page_seconds':last_seconds,'positions_page_seconds':position_seconds,'largest_response_bytes':max(len(x.content) for x in (first,last,positions)),'peak_rss_bytes':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,'all_pair_expansion':False}
  assert result['peak_rss_bytes']<1024**3
  Path('artifacts/s9-4/page-resource.json').write_text(json.dumps(result,indent=2));print(json.dumps(result))
finally:fixture.tearDown()
