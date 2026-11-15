import os,unittest
from pathlib import Path
from unittest.mock import patch
from scripts.install_demo_dependencies import install_environment,commands,DEFAULT_INDEX

class DependencySourceTests(unittest.TestCase):
 def test_incomplete_mirror_overrides_are_not_inherited(self):
  with patch.dict(os.environ,{'PIP_INDEX_URL':'https://old.example/simple','PIP_EXTRA_INDEX_URL':'https://other.example/simple','PIP_NO_INDEX':'1','PIP_FIND_LINKS':'/old/wheels','PIP_CONFIG_FILE':'/etc/pip.conf','HTTPS_PROXY':'http://127.0.0.1:3128'}):
   index,env=install_environment(DEFAULT_INDEX)
  self.assertEqual(index,DEFAULT_INDEX);self.assertEqual(env['PIP_CONFIG_FILE'],os.devnull);self.assertEqual(env['HTTPS_PROXY'],'http://127.0.0.1:3128')
  for name in ('PIP_INDEX_URL','PIP_EXTRA_INDEX_URL','PIP_NO_INDEX','PIP_FIND_LINKS'):self.assertNotIn(name,env)
  self.assertEqual(env['PIP_REQUIRE_VIRTUALENV'],'1')
 def test_explicit_https_source_is_supported(self):
  index,_=install_environment('https://mirror.example/simple/');self.assertEqual(index,'https://mirror.example/simple')
 def test_unsafe_or_credentialled_source_is_rejected(self):
  for value in ('http://example.com/simple','https://user:secret@example.com/simple','https://example.com/simple?token=secret','file:///tmp/wheels'):
   with self.assertRaises(ValueError):install_environment(value)
 def test_only_the_selected_venv_and_explicit_index_are_used(self):
  values=commands('/venv/bin/python',Path('/release/requirements-lock.txt'),DEFAULT_INDEX)
  self.assertEqual(len(values),2)
  for command in values:self.assertEqual(command[:3],['/venv/bin/python','-m','pip']);self.assertIn('--index-url',command);self.assertIn(DEFAULT_INDEX,command)
  for command in values:
   self.assertNotIn('--no-cache-dir',command);self.assertIn('/var/cache/biaozheng/pip',command)
  self.assertEqual(values[-1][-2:],['-r','/release/requirements-lock.txt'])
