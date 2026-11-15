import hashlib,os,shutil,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from backend.ingestion.legacy_doc import convert_legacy_doc
from backend.ingestion.structured import parse_structured

class PortableDocTests(unittest.TestCase):
 @unittest.skipUnless(shutil.which('soffice') or shutil.which('libreoffice'),'LibreOffice不可用')
 def test_real_libreoffice_path_preserves_text_table_and_original(self):
  executable=shutil.which('soffice') or shutil.which('libreoffice')
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);source=root/'test.html';source.write_text('<html><meta charset="utf-8"><body><p>合成DOC核验 DEMO-LINUX-DOC</p><table><tr><td>投标人名称</td><td>合成测试建设有限公司</td></tr></table></body></html>')
   r=subprocess.run([executable,'-env:UserInstallation='+(root/'profile').as_uri(),'--headless','--convert-to','doc:MS Word 97','--outdir',tmp,str(source)],capture_output=True,timeout=45)
   self.assertEqual(r.returncode,0);path=root/'test.doc';raw=path.read_bytes();digest=hashlib.sha256(raw).hexdigest()
   with patch('backend.ingestion.legacy_doc.sys.platform','linux'),patch.dict(os.environ,{'BIAOZHENG_SOFFICE':executable}):parsed=parse_structured(raw,'.doc')
   self.assertIn('DEMO-LINUX-DOC','\n'.join(p['text'] for p in parsed['pages']));self.assertTrue(any(c['raw']=='合成测试建设有限公司' for c in parsed['cells']));self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),digest)
 def test_missing_component_and_invalid_file(self):
  with self.assertRaisesRegex(ValueError,'格式损坏'):convert_legacy_doc(b'not-doc')
  with patch('backend.ingestion.legacy_doc.sys.platform','linux'),patch('backend.ingestion.legacy_doc.shutil.which',return_value=None),patch.dict(os.environ,{'BIAOZHENG_SOFFICE':''}):
   with self.assertRaisesRegex(ValueError,'libreoffice-writer'):convert_legacy_doc(bytes.fromhex('D0CF11E0A1B11AE1'))
