import importlib.util,json,os,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('dependency_cache',ROOT/'deploy/dependency-cache.py');cache=importlib.util.module_from_spec(spec);spec.loader.exec_module(cache)

class DeploymentCacheTests(unittest.TestCase):
 def setUp(self):self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
 def tearDown(self):self.temp.cleanup()
 def release(self,name='release'):
  p=self.root/name;(p/'scripts').mkdir(parents=True);(p/'requirements-lock.txt').write_text('# no third party dependencies for offline runtime check\n');(p/'scripts/install_demo_dependencies.py').write_text("from pathlib import Path\nPath(__file__).with_name('install-count').write_text('one')\n")
  return p
 def test_real_venv_is_reused_without_install_and_survives_release_removal(self):
  a=self.release('a');b=self.release('b');base=self.root/'envs'
  first=cache.environment(a,base,sys.executable);(a/'.venv').symlink_to(first);self.assertTrue((a/'scripts/install-count').exists())
  second=cache.environment(b,base,sys.executable);self.assertEqual(first,second);self.assertFalse((b/'scripts/install-count').exists());(b/'.venv').symlink_to(second)
  shutil.rmtree(a);actual=subprocess.check_output([str(b/'.venv/bin/python'),'-c','import sys;print(sys.prefix)'],text=True).strip();self.assertEqual(Path(actual).resolve(),first.resolve())
  # pycache is runtime output, not a corruption of immutable dependencies.
  (first/'__pycache__').mkdir(exist_ok=True);(first/'__pycache__/temporary.pyc').write_bytes(b'x');self.assertTrue(cache.ready(first,json.loads((first/cache.MARKER).read_text())['key']))
 def test_lock_or_content_change_creates_new_env_without_mutating_old(self):
  a=self.release();base=self.root/'envs';first=cache.environment(a,base,sys.executable);old=(first/'pyvenv.cfg').read_bytes()
  (a/'requirements-lock.txt').write_text('# changed lock\n');second=cache.environment(a,base,sys.executable);self.assertNotEqual(first,second);self.assertEqual((first/'pyvenv.cfg').read_bytes(),old)
  (second/'corrupt').write_text('unexpected');third=cache.environment(a,base,sys.executable);self.assertNotEqual(second,third);self.assertTrue(second.exists())
 def test_failed_installer_leaves_no_partial_environment(self):
  a=self.release();(a/'scripts/install_demo_dependencies.py').write_text('raise SystemExit(7)\n');base=self.root/'envs'
  with self.assertRaises(subprocess.CalledProcessError):cache.environment(a,base,sys.executable)
  self.assertEqual([p for p in base.iterdir() if p.is_dir()],[])
 def test_cleanup_keeps_every_referenced_env_and_ignores_unknown_paths(self):
  base=self.root/'envs';base.mkdir();rels=self.root/'releases';rels.mkdir();data=self.root/'data';data.mkdir();(data/'keep').write_text('original')
  targets=[]
  for n in range(3):
   p=base/(str(n)*64+'-'+'a'*12);p.mkdir();(p/cache.MARKER).write_text('{}');targets.append(p)
  for n in range(2):
   r=rels/str(n);r.mkdir();(r/'.venv').symlink_to(targets[n]);(r/'data').symlink_to(data)
  (base/('f'*64+'-'+'b'*12)).symlink_to(data);(base/'unknown').mkdir();cache.prune_environments(base,rels,rels/'1')
  self.assertTrue(targets[0].exists());self.assertTrue(targets[1].exists());self.assertFalse(targets[2].exists());self.assertTrue((base/'unknown').exists());self.assertEqual((data/'keep').read_text(),'original')
 def test_frontend_hit_skip_install_and_corruption_rebuild(self):
  source=self.root/'src';source.mkdir();(source/'package.json').write_text('{"name":"fixture"}');(source/'package-lock.json').write_text('{}');base=self.root/'front';calls=[]
  def run(args,**kwargs):
   calls.append(args)
   if args[1]=='ci':p=Path(kwargs['cwd'])/'node_modules/fixture';p.mkdir(parents=True);(p/'module.js').write_text('valid')
   return subprocess.CompletedProcess(args,0)
  with patch.object(cache.subprocess,'check_output',return_value=b'v24.1.0\n'),patch.object(cache.subprocess,'run',side_effect=run):
   first=cache.frontend(source,base);self.assertEqual(sum(c[1]=='ci' for c in calls),1);self.assertEqual(cache.frontend(source,base),first);self.assertEqual(sum(c[1]=='ci' for c in calls),1)
   (first/'fixture/module.js').write_text('damaged');cache.frontend(source,base);self.assertEqual(sum(c[1]=='ci' for c in calls),2)
   (source/'package-lock.json').write_text('{"new":1}');other=cache.frontend(source,base);self.assertNotEqual(first,other);self.assertTrue(first.exists())
 def test_system_packages_skip_apt_when_installed_and_only_install_missing(self):
  binpath=self.root/'bin';binpath.mkdir();log=self.root/'apt-log'
  query=binpath/'dpkg-query';query.write_text('#!/bin/sh\ncase "$*" in *missing*) exit 1;; *) printf "install ok installed";; esac\n');query.chmod(0o755)
  apt=binpath/'apt-get';apt.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$APT_TEST_LOG"\n');apt.chmod(0o755);env=dict(os.environ,PATH=str(binpath)+os.pathsep+os.environ['PATH'],APT_TEST_LOG=str(log))
  subprocess.run(['bash',str(ROOT/'deploy/ensure-system-deps.sh'),'present'],env=env,check=True);self.assertFalse(log.exists())
  subprocess.run(['bash',str(ROOT/'deploy/ensure-system-deps.sh'),'present','missing'],env=env,check=True);self.assertEqual(log.read_text().splitlines(),['update','install -y --no-install-recommends missing'])
 def test_cache_root_symlink_is_rejected_without_touching_shared_data(self):
  data=self.root/'data';data.mkdir();(data/'original').write_text('keep');link=self.root/'link';link.symlink_to(data)
  with self.assertRaisesRegex(RuntimeError,'符号链接'):cache.safe_cache(link)
  self.assertEqual((data/'original').read_text(),'keep')
 def test_build_lock_serializes_actual_child_processes(self):
  log=self.root/'order';lock=self.root/'build.lock';code='import sys,time;f=open(sys.argv[1],"a");f.write("start\\n");f.flush();time.sleep(.15);f.write("end\\n");f.close()'
  command=[sys.executable,str(ROOT/'deploy/dependency-cache.py'),'lock',str(lock),sys.executable,'-c',code,str(log)]
  a=subprocess.Popen(command);b=subprocess.Popen(command)
  self.assertEqual(a.wait(timeout=10),0);self.assertEqual(b.wait(timeout=10),0);self.assertEqual(log.read_text().splitlines(),['start','end','start','end'])
