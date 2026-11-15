import importlib.util,json,sqlite3,tempfile,unittest
from pathlib import Path

def module(name):
 p=Path(__file__).resolve().parents[1]/'deploy'/name
 spec=importlib.util.spec_from_file_location(name,p);value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value);return value

class GithubDeployTests(unittest.TestCase):
 def test_pruning_keeps_current_and_does_not_follow_data_symlinks(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);releases=root/'releases';releases.mkdir();data=root/'data';data.mkdir();(data/'original').write_text('keep')
   for day in range(1,6):
    p=releases/f'2026110{day}T000000Z';p.mkdir();(p/'release-manifest.json').write_text('{}');(p/'data').symlink_to(data,target_is_directory=True)
   current=releases/'20261101T000000Z';removed=module('prune-releases.py').prune(releases,current)
   self.assertEqual(len(removed),2);self.assertTrue(current.exists());self.assertEqual((data/'original').read_text(),'keep');self.assertEqual(len(list(releases.iterdir())),3)
 def test_pruning_leaves_external_symlink_and_unknown_directories(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);release=root/'releases';release.mkdir();outside=root/'outside';outside.mkdir();(outside/'release-manifest.json').write_text('{}');(release/'20261101T000000Z').symlink_to(outside,target_is_directory=True);(release/'custom').mkdir()
   self.assertEqual(module('prune-releases.py').prune(release,outside),[]);self.assertTrue(outside.exists());self.assertTrue((release/'custom').exists())
 def test_idle_guard_refuses_running_and_queued_without_writing_data(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp)/'cases.db'
   with sqlite3.connect(p) as c:c.executescript('CREATE TABLE agent_runs(status TEXT);CREATE TABLE s9_jobs(status TEXT);CREATE TABLE parse_jobs(status TEXT);')
   check=module('check-idle.py').check_idle
   for table in ('agent_runs','s9_jobs','parse_jobs'):
    for status in ('queued','running'):
     with sqlite3.connect(p) as c:c.execute(f'INSERT INTO {table} VALUES(?)',(status,))
     before=p.read_bytes()
     with self.assertRaisesRegex(RuntimeError,'任务'):check(tmp)
     self.assertEqual(p.read_bytes(),before)
     with sqlite3.connect(p) as c:c.execute(f'DELETE FROM {table}')
   check(tmp)
 def test_waiting_state_is_preserved_and_can_upgrade_while_idle(self):
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp)/'cases.db'
   with sqlite3.connect(p) as c:c.executescript("CREATE TABLE agent_runs(status TEXT);INSERT INTO agent_runs VALUES('waiting_input');")
   before=p.read_bytes();module('check-idle.py').check_idle(tmp);self.assertEqual(p.read_bytes(),before)
 def test_first_install_does_not_create_database_during_guard(self):
  with tempfile.TemporaryDirectory() as tmp:module('check-idle.py').check_idle(tmp);self.assertFalse((Path(tmp)/'cases.db').exists())
