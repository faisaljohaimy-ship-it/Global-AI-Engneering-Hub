import json
import unittest,tempfile,pathlib
from unittest import mock
import hub
class HubTests(unittest.TestCase):
 def setUp(self):
  patcher=mock.patch('hub.hublink.reviewed_commit',return_value=True)
  patcher.start();self.addCleanup(patcher.stop)
 def test_registry(self): self.assertGreater(len(hub.registry()),40)
 def test_registry_limits_release_sources_to_their_project(self):
  sources = {
   "golang/go": "https://go.dev/dl/#go1.27.4",
   "gnu/glibc": "https://www.gnu.org/software/libc/",
   "pypa/pip": "https://pypi.org/project/pip/26.3/",
  }
  rows = [{"id": identifier, "source": source, "status": "reviewed"}
          for identifier, source in sources.items()]
  with mock.patch("hub.load_json", return_value=rows):
   self.assertEqual(hub.registry(), rows)
  invalid = (
   ("other/go", sources["golang/go"]),
   ("golang/go", "https://go.dev.example/dl/#go1.27.4"),
   ("gnu/glibc", "http://www.gnu.org/software/libc/"),
   ("pypa/pip", "https://pypi.org/project/other/26.3/"),
   ("pypa/pip", 26.3),
  )
  for identifier, source in invalid:
   with self.subTest(identifier=identifier, source=source):
    row = {"id": identifier, "source": source, "status": "reviewed"}
    with mock.patch("hub.load_json", return_value=[row]), self.assertRaisesRegex(ValueError, "Invalid source"):
     hub.registry()
 def test_dry_run(self):
  with tempfile.TemporaryDirectory() as t:
   hub.onboard(t,'a'*40);self.assertFalse((pathlib.Path(t)/'.engineering').exists())
   self.assertFalse((pathlib.Path(t)/'.agents').exists())
   self.assertFalse((pathlib.Path(t)/'.claude').exists())
 def test_preserve(self):
  with tempfile.TemporaryDirectory() as t:
   hub.onboard(t,'a'*40,True);r=hub.onboard(t,'b'*40,True);self.assertEqual(r['capabilities.json'],'preserved');self.assertIn('a'*40,(pathlib.Path(t)/'.engineering/capabilities.json').read_text())
 def register_main(self,*argv):
  import contextlib,io,sys
  out=io.StringIO()
  with mock.patch.object(sys,'argv',['hub.py','register',*argv]),contextlib.redirect_stdout(out),self.assertRaises(SystemExit) as caught:
   hub.main()
  return caught.exception.code,out.getvalue()
 def test_register_malformed_manifest_is_one_json_error_line(self):
  """review-wave2-install F3: a non-string path row raised TypeError (a traceback), not one JSON error line."""
  revision=hub.hublink.head()
  for path in (['x'],{'p':1},None,7):
   row={'path':path,'source':'s','mode':'copy','sha256':'0'*64}
   manifest={'schema_version':1,'hub_revision':revision,'budget_additional_sar':0,'capabilities':[{'id':'skill:x','files':[row,dict(row)]}]}
   self.assertIn('skill:x has an invalid file entry',hub.hublink.validate_manifest(manifest),path)
  for path in (['x'],{'p':1},None):
   with self.subTest(path=path),tempfile.TemporaryDirectory() as t:
    project=pathlib.Path(t);(project/'.engineering').mkdir()
    row={'path':path,'source':'s','mode':'copy','sha256':'0'*64}
    manifest={'schema_version':1,'hub_revision':revision,'budget_additional_sar':0,'capabilities':[{'id':'skill:gaie-master-router','files':[row]}]}
    (project/'.engineering/capabilities.json').write_text(json.dumps(manifest))
    code,out=self.register_main(str(project),'--revision',revision,'--capability','skill:gaie-master-router')
    self.assertEqual(code,1);self.assertEqual(len(out.strip().splitlines()),1)
    result=json.loads(out);self.assertEqual(result['status'],'error');self.assertIn('invalid file entry',result['error'])
    self.assertEqual(sorted(p.name for p in project.rglob('*')),['.engineering','capabilities.json'])
  for error in (TypeError('unhashable'),KeyError('path')):
   with self.subTest(error=type(error).__name__),tempfile.TemporaryDirectory() as t,mock.patch('hub.hublink.register',side_effect=error):
    code,out=self.register_main(t,'--revision',revision)
    self.assertEqual((code,json.loads(out)['status'],len(out.strip().splitlines())),(1,'error',1))
 def test_register_refuses_deep_json_and_non_regular_files_without_blocking(self):
  """scan-hardening F3-rest/N6: a deeply nested manifest raised RecursionError (a traceback); a FIFO at a managed
  destination blocked the write on --apply, and a FIFO or directory manifest read as "no manifest"."""
  import os,subprocess,sys
  revision=hub.hublink.head()
  with tempfile.TemporaryDirectory() as t:
   project=pathlib.Path(t);(project/'.engineering').mkdir()
   (project/'.engineering/capabilities.json').write_text('['*100000+']'*100000)
   code,out=self.register_main(str(project),'--revision',revision,'--capability','skill:gaie-master-router')
   self.assertEqual((code,len(out.strip().splitlines())),(1,1));self.assertIn('nested too deeply',json.loads(out)['error'])
  for make in (os.mkfifo,os.mkdir):
   with self.subTest(manifest=make.__name__),tempfile.TemporaryDirectory() as t:
    project=pathlib.Path(t);(project/'.engineering').mkdir();make(project/'.engineering/capabilities.json')
    code,out=self.register_main(str(project),'--revision',revision,'--capability','skill:gaie-master-router','--apply')
    self.assertEqual(code,1);self.assertIn('not a regular file',json.loads(out)['error'])
    self.assertEqual(sorted(p.name for p in project.rglob('*')),['.engineering','capabilities.json'])
  with tempfile.TemporaryDirectory() as t:
   project=pathlib.Path(t)
   hub.hublink.register(project,revision,capabilities=['skill:gaie-master-router'],apply=True)
   manifest=json.loads((project/'.engineering/capabilities.json').read_text())
   managed=project/manifest['capabilities'][0]['files'][0]['path']
   managed.unlink();os.mkfifo(managed)
   for argv in (['--apply'],[]):
    with self.subTest(argv=argv):
     # A child process: a hang shows up as the timeout, not as a stuck test run.
     run=subprocess.run([sys.executable,'-c','import sys,hub,hublink;hublink.reviewed_commit=lambda r:True;sys.argv=sys.argv[1:];hub.main()',
                         'hub.py','register',str(project),'--revision',revision,*argv],cwd=hub.ROOT,capture_output=True,text=True,timeout=120)
     self.assertEqual(run.returncode,1,run.stdout+run.stderr);self.assertEqual(run.stderr,'')
     self.assertIn('is not a regular file; refused without opening it',json.loads(run.stdout)['error'])
   import stat;self.assertTrue(stat.S_ISFIFO(managed.lstat().st_mode))
   result=hub.hublink.register(project,revision,remove=['skill:gaie-master-router'])
   self.assertEqual(result['files'][manifest['capabilities'][0]['files'][0]['path']],'kept: not a regular file')
 def test_bad_revision(self):
  with tempfile.TemporaryDirectory() as t:
   with self.assertRaises(ValueError):hub.onboard(t,'main',True)
 def test_skills(self):self.assertGreaterEqual(len(list((hub.ROOT/'skills').glob('*/SKILL.md'))),8)
 def test_onboard_has_safe_discovery_contract(self):
  with tempfile.TemporaryDirectory() as t:
   hub.onboard(t,'a'*40,True)
   data=json.loads((pathlib.Path(t)/'.engineering/capabilities.json').read_text())
   self.assertEqual(data['hub_url'],hub.HUB_URL)
   self.assertEqual(data['budget_additional_sar'],0)
   self.assertFalse(data['production_runtime_dependency'])
   self.assertTrue((pathlib.Path(t)/'.agents/skills/hub-capabilities/SKILL.md').is_file())
   self.assertTrue((pathlib.Path(t)/'.claude/skills/hub-capabilities/SKILL.md').is_file())
 def test_update_pin_is_dry_run_and_compare_and_swap(self):
  with tempfile.TemporaryDirectory() as t:
   hub.onboard(t,'a'*40,True)
   result=hub.update_pin(t,'b'*40,'a'*40)
   self.assertEqual(result['status'],'would update')
   manifest=pathlib.Path(t)/'.engineering/capabilities.json'
   self.assertIn('a'*40,manifest.read_text())
   hub.update_pin(t,'b'*40,'a'*40,True)
   self.assertIn('b'*40,manifest.read_text())
   with self.assertRaises(ValueError):hub.update_pin(t,'c'*40,'a'*40,True)
 def test_update_pin_refuses_registered_capabilities(self):
  with tempfile.TemporaryDirectory() as t:
   hub.onboard(t,'a'*40,True)
   manifest=pathlib.Path(t)/'.engineering/capabilities.json'
   data=json.loads(manifest.read_text())
   data['capabilities']=[{'id':'skill:hub-capabilities','files':[]}]
   manifest.write_text(json.dumps(data))
   with self.assertRaisesRegex(ValueError,'re-pinned with hub.py register'):
    hub.update_pin(t,'b'*40,'a'*40,True)
 def test_duplicate_json_keys_are_rejected(self):
  with tempfile.TemporaryDirectory() as t:
   path=pathlib.Path(t)/'duplicate.json'
   path.write_text('{"id": 1, "id": 2}')
   with self.assertRaises(ValueError):hub.load_json(path)
 def test_recommend_discovers_motion_and_skill(self):
  kinds={item['kind'] for item in hub.recommend('motion')}
  self.assertIn('skill',kinds)
  self.assertIn('motion',kinds)
 def test_audit_uses_evidence_manifests(self):
  result=hub.audit()
  self.assertEqual(result['motions_indexed'],156)  # main bf96921 indexed 14 documented specifications
  self.assertEqual(result['motions_implemented'],30)
  self.assertEqual(result['motions_tested'],30)
  self.assertEqual(result['motions_runtime_verified'],29)
  self.assertEqual(result['motions_used'],30)
  self.assertEqual(result['motion_lab_components'],30)
  self.assertEqual(result['integrations_indexed'],22)
  self.assertEqual(result['integrations_probed'],22)
  self.assertEqual(result['integrations_available'],12)
  self.assertEqual(result['registered_public_projects'],3)
  purpose=result['motion_purpose']
  self.assertTrue(purpose['ok'])
  self.assertEqual(purpose['policy'],'governance/policies/motion-purpose.json')
  self.assertEqual(purpose['classes']['purposeful'],107)
  self.assertEqual(purpose['classes']['legacy-unclassified'],37)
  self.assertEqual((purpose['unclassified'],purpose['violations']),(0,0))
 def test_audit_reports_a_broken_motion_policy_without_failing(self):
  from engineering_os import motion_policy
  broken=dict(motion_policy.report(),ok=False,violations=[{'code':'policy-invalid'}])
  with mock.patch.object(motion_policy,'report',return_value=broken):
   purpose=hub.audit()['motion_purpose']
  self.assertEqual((purpose['ok'],purpose['violations']),(False,1))
class HubCliTests(unittest.TestCase):
 """hub.py subcommands run as the owner runs them: a subprocess, no mocks, private temporary state."""
 def run_hub(self,*argv,cwd=None):
  import os,subprocess,sys
  env={k:v for k,v in os.environ.items() if not k.startswith('PYTHON')}
  return subprocess.run([sys.executable,str(hub.ROOT/'hub.py'),*argv],capture_output=True,text=True,cwd=cwd or hub.ROOT,env=env,timeout=120)
 def private(self):
  import os
  directory=tempfile.TemporaryDirectory(prefix='hub-');self.addCleanup(directory.cleanup)
  os.chmod(directory.name,0o700);return pathlib.Path(directory.name)
 def test_register_refusal_is_one_json_error_line(self):
  project=self.private()
  run=self.run_hub('register',str(project),'--revision','0'*40,'--capability','pack:gaie-factory')
  self.assertEqual(run.returncode,1)
  self.assertNotIn('Traceback',run.stderr)
  self.assertEqual(len(run.stdout.strip().splitlines()),1)
  self.assertEqual(json.loads(run.stdout)['status'],'error')
  self.assertEqual(list(project.iterdir()),[])
 def test_audit_anchor_detects_truncation_and_removal(self):
  import os,stat
  from engineering_os import governor
  base=self.private();state=base/'state';state.mkdir(mode=0o700)
  for number in range(3):governor.audit(str(state),{'decision':'allow','reason':f'record {number}'})
  run=self.run_hub('audit-anchor','--state-dir',str(state),'--out',str(state/'anchor.json'))
  self.assertEqual((run.returncode,json.loads(run.stdout)['status']),(1,'error'))
  self.assertFalse((state/'anchor.json').exists())
  anchor=base/'anchor.json'
  run=self.run_hub('audit-anchor','--state-dir',str(state),'--out',str(anchor))
  self.assertEqual(run.returncode,0,run.stdout+run.stderr)
  self.assertEqual(json.loads(run.stdout)['records'],3)
  self.assertEqual(stat.S_IMODE(anchor.stat().st_mode),0o600)
  self.assertEqual(set(json.loads(anchor.read_text())),{'records','record_sha256'})
  run=self.run_hub('audit-anchor','--state-dir',str(state),'--out',str(anchor))
  self.assertEqual(run.returncode,1,'an existing anchor is never overwritten')
  run=self.run_hub('audit-anchor','--state-dir',str(state),'--verify',str(anchor))
  self.assertEqual((run.returncode,json.loads(run.stdout)),(0,{'status':'intact','records':3}))
  log=state/governor.AUDIT_FILE
  lines=log.read_bytes().splitlines(keepends=True);log.write_bytes(b''.join(lines[:-1]))
  run=self.run_hub('audit-anchor','--state-dir',str(state),'--verify',str(anchor))
  self.assertEqual(run.returncode,1);self.assertIn('audit-tampered',run.stdout)
  log.unlink()
  run=self.run_hub('audit-anchor','--state-dir',str(state),'--verify',str(anchor))
  self.assertEqual(run.returncode,1);self.assertIn('audit-tampered',run.stdout)
  fifo=base/'fifo';os.mkfifo(fifo)
  run=self.run_hub('audit-anchor','--state-dir',str(state),'--verify',str(fifo))
  self.assertEqual(run.returncode,1,'a FIFO is refused without blocking')
  link=base/'link.json';link.symlink_to(anchor)
  run=self.run_hub('audit-anchor','--state-dir',str(state),'--verify',str(link))
  self.assertEqual(run.returncode,1,'a symlinked anchor is refused')
 def test_audit_anchor_refuses_a_missing_state_dir_and_an_empty_anchor(self):
  """review-wave2-install F4: a mistyped --state-dir anchored 0 records, and a 0-record anchor verified any log."""
  from engineering_os import governor
  base=self.private();state=base/'state';state.mkdir(mode=0o700);anchor=base/'anchor.json'
  for mode,path in (('--out',anchor),('--verify',anchor)):
   run=self.run_hub('audit-anchor','--state-dir',str(base/'stat'),mode,str(path))
   self.assertEqual((run.returncode,json.loads(run.stdout)['status']),(1,'error'),mode)
   self.assertIn('state directory does not exist',run.stdout);self.assertNotIn('Traceback',run.stderr)
  self.assertFalse(anchor.exists())
  run=self.run_hub('audit-anchor','--state-dir',str(state),'--out',str(anchor))
  self.assertEqual((run.returncode,json.loads(run.stdout)['status']),(1,'error'));self.assertIn('--allow-empty',run.stdout)
  self.assertFalse(anchor.exists(),'no 0-record anchor is written without --allow-empty')
  run=self.run_hub('audit-anchor','--state-dir',str(state),'--out',str(anchor),'--allow-empty')
  self.assertEqual((run.returncode,json.loads(run.stdout)['records']),(0,0),run.stdout+run.stderr)
  for number in range(3):governor.audit(str(state),{'decision':'allow','reason':f'record {number}'})
  log=state/governor.AUDIT_FILE;log.write_bytes(b'')  # the real log truncated to nothing
  run=self.run_hub('audit-anchor','--state-dir',str(state),'--verify',str(anchor))
  self.assertEqual((run.returncode,json.loads(run.stdout)['status']),(1,'error'));self.assertIn('--allow-empty',run.stdout)
  run=self.run_hub('audit-anchor','--state-dir',str(state),'--verify',str(anchor),'--allow-empty')
  self.assertEqual((run.returncode,json.loads(run.stdout)),(0,{'status':'intact','records':0}))
 def test_assurance_delegates_to_the_module_cli(self):
  run=self.run_hub('assurance','assign','--producer','master-build-engine-engineer','--json')
  self.assertEqual(run.returncode,0,run.stderr)
  self.assertEqual(json.loads(run.stdout)['reviewer'],'independent-assurance-engineer')
  run=self.run_hub('assurance','assign','--producer','master-build-engine-engineer','--reviewer','master-build-engine-engineer')
  self.assertEqual(run.returncode,2,'a producer never reviews its own work')
if __name__=='__main__':unittest.main()
