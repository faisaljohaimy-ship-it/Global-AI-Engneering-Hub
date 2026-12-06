import json
import copy
import hashlib
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from engineering_os import capability_index as index, control


def reviewed_native_receipt():
    """Actual reviewed CI receipt; negative tests mutate private copies only."""
    policy=control.read(control.ROOT/'catalog/capabilities/playwright.json')
    record=copy.deepcopy(policy)
    receipt=copy.deepcopy(control.read(control.ROOT/record['runtime_receipt']))
    return record,receipt


class ControlTests(unittest.TestCase):
    def test_twelve_layers_are_targets_not_fabricated_installations(self):
        report=control.architecture()
        self.assertEqual([r['id'] for r in report['layers']],[f'L{i:02}' for i in range(1,13)])
        self.assertFalse(report['runtime_dependency_on_hub'])
        self.assertTrue(all(r['target'] for r in report['layers']))

    def test_unreviewed_catalog_never_becomes_operational(self):
        tools=[r for r in control.capabilities() if r['kind']=='external-tool']
        self.assertGreaterEqual(len(tools),114)
        self.assertTrue(all(not r['operational'] and not r['installed'] for r in tools if r['state']=='DISCOVERED'))
        self.assertTrue(control.capabilities('spec-kit','DISCOVERED'))
        with self.assertRaises(ValueError):control.capabilities(state='RUNNING')

    def test_listing_values_are_labelled_recorded_not_host_detected(self):
        rows=control.capabilities()
        self.assertTrue(all(r['host_detected'] is False and r['values']=='recorded-catalogue' for r in rows))
        playwright=next(r for r in rows if r['id']=='microsoft/playwright')
        if playwright['installed']:
            self.assertIn('not detected on this host',playwright['installed_meaning'])
        self.assertTrue(all('installed_meaning' not in r for r in rows if not r.get('installed')))
        # The labels are added after the query, so they never make a query match every row.
        for query in ('recorded-catalogue','host_detected'):
            self.assertEqual(control.capabilities(query),[])
        motions=control.motions()
        self.assertEqual((motions['host_detected'],motions['values']),(False,'recorded-catalogue'))
        root=pathlib.Path(__file__).resolve().parents[1]
        for command,phrase in (('capabilities','not detected on this host'),('motions','not re-run on this host')):
            done=subprocess.run([sys.executable,'hub.py',command,'--help'],capture_output=True,text=True,cwd=root,timeout=60)
            self.assertEqual(done.returncode,0,done.stderr)
            self.assertIn(phrase,' '.join(done.stdout.split()))

    def test_runtime_claim_withdraws_when_receipt_inputs_change(self):
        from unittest import mock
        import datetime
        policy=control.read(control.ROOT/'catalog/capabilities/playwright.json')
        record,receipt=reviewed_native_receipt()
        recorded=datetime.datetime.fromisoformat(receipt['recorded_at_utc'].replace('Z','+00:00'))
        self.assertEqual(control.runtime_review(policy,recorded), policy)
        # Source hashes and expiry remain mandatory for this actual dated proof.
        with mock.patch.object(control,'read',return_value=receipt):
            self.assertEqual(control.runtime_review(record,recorded)['revision'],record['revision'])
            self.assertIsNone(control.runtime_review(record,recorded+datetime.timedelta(days=2)))
            unsafe=copy.deepcopy(record);unsafe['module_root']='../outside'
            self.assertIsNone(control.runtime_review(unsafe,recorded))
            with mock.patch.object(control.hashlib,'sha256') as digest:
                digest.return_value.hexdigest.return_value='0'*64
                self.assertIsNone(control.runtime_review(record,recorded))

    def test_provider_probe_is_historical_not_live_authentication(self):
        report=control.integrations()
        self.assertFalse(report['live_recheck_performed'])
        self.assertEqual(len(report['programs']),22)
        self.assertIn('not implemented',report['protocols']['a2a'])

    def test_native_runtime_requires_reviewed_bytes_and_cannot_refresh_expired_proof(self):
        """Temporary copies exercise integrity; published evidence is never rewritten."""
        import datetime
        import shutil
        from unittest import mock
        record,receipt=reviewed_native_receipt()
        actual_root=control.ROOT
        recorded=datetime.datetime.fromisoformat(receipt['recorded_at_utc'].replace('Z','+00:00'))
        original=(actual_root/record['runtime_receipt']).read_bytes()
        with tempfile.TemporaryDirectory() as directory:
            root=pathlib.Path(directory)
            target=root/record['runtime_receipt'];target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(original)
            for name in receipt['inputs']:
                relative=pathlib.Path(record['module_root'])/name
                destination=root/relative;destination.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(actual_root/relative,destination)
            with mock.patch.object(control,'ROOT',root):
                self.assertEqual(control.runtime_review(record,recorded),record)
                for expected in (None,'','0'*64,'A'*64,True,123):
                    amended=copy.deepcopy(record)
                    if expected is None:amended.pop('runtime_receipt_sha256')
                    else:amended['runtime_receipt_sha256']=expected
                    with self.subTest(expected=expected):
                        self.assertIsNone(control.runtime_review(amended,recorded))
                expired=recorded+datetime.timedelta(seconds=86401)
                self.assertIsNone(control.runtime_review(record,expired))
                relabeled=copy.deepcopy(receipt)
                relabeled['recorded_at_utc']=(expired-datetime.timedelta(seconds=10)).isoformat()
                target.write_text(json.dumps(relabeled))
                self.assertNotEqual(hashlib.sha256(target.read_bytes()).hexdigest(),record['runtime_receipt_sha256'])
                self.assertIsNone(control.runtime_review(record,expired))
                target.write_bytes(original+b'\n')
                self.assertIsNone(control.runtime_review(record,recorded))
                target.write_bytes(original)
                self.assertEqual(control.runtime_review(record,recorded),record)

    def test_partial_or_failed_browser_evidence_never_advances_lifecycle(self):
        import copy
        import datetime
        from unittest import mock
        record,receipt=reviewed_native_receipt()
        recorded=datetime.datetime.fromisoformat(receipt['recorded_at_utc'].replace('Z','+00:00'))
        broken=[]
        item=copy.deepcopy(receipt);item['inputs'].pop('native-probes.mjs');broken.append(item)
        item=copy.deepcopy(receipt);item['cases'][0]['checks']['webgl_shader_pixels']=False;broken.append(item)
        item=copy.deepcopy(receipt);item['cases']=item['cases'][:1];broken.append(item)
        item=copy.deepcopy(receipt);item['cases'][0]['benchmark']['p95_interval_ms']=float('inf');broken.append(item)
        item=copy.deepcopy(receipt);item['network']['external_requests']=1;broken.append(item)
        item=copy.deepcopy(receipt);item['cases'][0]['direction']='rtl';broken.append(item)
        item=copy.deepcopy(receipt);item['cases'][2]['rendered']['waapi']=True;broken.append(item)
        item=copy.deepcopy(receipt);item['cases'][0]['benchmark']['intervals']=[];broken.append(item)
        item=copy.deepcopy(receipt);item['cases'][0]['benchmark']['frame_budget_ms']=100;broken.append(item)
        item=copy.deepcopy(receipt);item['recorded_at_utc']=(recorded+datetime.timedelta(days=1)).isoformat();broken.append(item)
        policy=control.read(control.ROOT/'catalog/capabilities/playwright.json')
        broken.append(control.read(control.ROOT/policy['runtime_raw_receipt']['path']))
        for item in broken:
            with self.subTest(item=item.keys()),mock.patch.object(control,'read',return_value=item):
                self.assertIsNone(control.runtime_review(record,recorded))

    def test_native_hash_and_parser_share_one_buffer_under_receipt_replacement(self):
        import datetime
        import shutil
        from unittest import mock
        record,receipt=reviewed_native_receipt()
        actual_root=control.ROOT
        recorded=datetime.datetime.fromisoformat(receipt['recorded_at_utc'].replace('Z','+00:00'))
        expired=recorded+datetime.timedelta(seconds=86401)
        original=(actual_root/record['runtime_receipt']).read_bytes()
        relabeled={**receipt,'recorded_at_utc':(expired-datetime.timedelta(seconds=10)).isoformat()}
        real_read_bytes=pathlib.Path.read_bytes
        with tempfile.TemporaryDirectory() as directory:
            root=pathlib.Path(directory)
            target=root/record['runtime_receipt'];target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(original)
            for name in receipt['inputs']:
                relative=pathlib.Path(record['module_root'])/name
                destination=root/relative;destination.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(actual_root/relative,destination)
            reads=[]
            def replace_after_read(path):
                data=real_read_bytes(path)
                if path==target:
                    reads.append(path)
                    path.write_text(json.dumps(relabeled))
                return data
            with mock.patch.object(control,'ROOT',root),mock.patch.object(pathlib.Path,'read_bytes',new=replace_after_read):
                self.assertIsNone(control.runtime_review(record,expired))
            self.assertEqual(reads,[target])
            self.assertEqual(json.loads(target.read_text()),relabeled)

    def test_evidence_json_rejects_duplicate_and_overflowed_numbers(self):
        with tempfile.TemporaryDirectory() as folder:
            target=pathlib.Path(folder)/'receipt.json'
            for text in ('{"a":1,"a":2}','{"a":1e9999}','{"a":NaN}'):
                target.write_text(text)
                with self.assertRaises(ValueError):control.read(target)
                digest=hashlib.sha256(target.read_bytes()).hexdigest()
                with self.assertRaises(ValueError):control.read(target,expected_sha256=digest)

    def test_motion_proof_withdraws_for_partial_sources_duplicate_profiles_or_failed_budgets(self):
        import copy
        from unittest import mock
        real_read=control.read
        policy_path=control.ROOT/'catalog/capabilities/playwright.json'
        policy=real_read(policy_path)
        path=control.ROOT/policy['motion_runtime_receipt']
        receipt=real_read(path)
        expansion=control.motions()['expansion']
        self.assertEqual((expansion['implemented'],expansion['tested']), (400,400))
        self.assertEqual(expansion['runtime_verified'],400)
        self.assertEqual(expansion['historical_tested_toolchain']['playwright'],'1.63.0')
        self.assertEqual(expansion['current_runtime']['state'],'recorded-source-bound')
        broken=[]
        item=copy.deepcopy(receipt);item['source_sha256'].pop('packages/motion-sdk/index.mjs');broken.append(item)
        item=copy.deepcopy(receipt);item['profiles'][1]=item['profiles'][0];broken.append(item)
        item=copy.deepcopy(receipt);item['profiles'][0]['definitions'][0]['distinct_sampled_frames']=1;broken.append(item)
        item=copy.deepcopy(receipt);item['profiles'][0]['definitions'][0]['cpu_p95_ms']=20;broken.append(item)
        item=copy.deepcopy(receipt);item['profiles'][0]['definitions'][0]['benchmark_frames']=1;broken.append(item)
        item=copy.deepcopy(receipt);item['profiles'][0]['definitions'][0].update(cpu_p95_ms=0,cpu_budget_ms=0);broken.append(item)
        item=copy.deepcopy(receipt);item['profiles'][0]['definitions'][0].update(cpu_p95_ms=.5,cpu_budget_ms=True);broken.append(item)
        item=copy.deepcopy(receipt);item['profiles'][0]['definitions'][0]['distinct_sampled_frames']=99;broken.append(item)
        item=copy.deepcopy(receipt);item['profiles'][0]['viewport']['height']=0;broken.append(item)
        item=copy.deepcopy(receipt);item['recorded_at_utc']='not-a-timestamp';broken.append(item)
        item=copy.deepcopy(receipt);item['playwright_version']='0.0.1';broken.append(item)
        for item in broken:
            for history_available in (True,False):
                amended_policy=copy.deepcopy(policy)
                if not history_available:amended_policy['historical_reviews']=[]
                def amended(target):
                    if pathlib.Path(target)==path:return item
                    if pathlib.Path(target)==policy_path:return amended_policy
                    return real_read(target)
                with self.subTest(history_available=history_available),mock.patch.object(control,'read',side_effect=amended):
                    result=control.motions()['expansion']
                    count=400 if history_available else 0
                    self.assertEqual((result['implemented'],result['tested'],result['runtime_verified']), (count,count,0))

    def test_reviewed_history_is_required_and_cannot_relabel_the_old_driver(self):
        from unittest import mock
        real_read=control.read
        policy_path=control.ROOT/'catalog/capabilities/playwright.json'
        policy=real_read(policy_path)
        # Isolate historical proof: valid current proof must not hide a broken
        # historical review, or disappear because an unrelated old proof fails.
        history_only=copy.deepcopy(policy)
        history_only['motion_runtime_receipt']=None
        history_only['motion_runtime_receipt_sha256']=None
        for changed in ('missing-review','unapproved-review','arbitrary-pin'):
            amended=copy.deepcopy(history_only)
            if changed=='missing-review':amended['historical_reviews']=[]
            elif changed=='unapproved-review':amended['historical_reviews'][0]['review_status']='pending'
            else:amended['historical_reviews'][0]['hub_revision']='main'
            with mock.patch.object(control,'read',side_effect=lambda path: amended if pathlib.Path(path)==policy_path else real_read(path)):
                self.assertEqual(control.motions()['expansion']['implemented'],0)
        path=control.ROOT/policy['historical_reviews'][0]['motion_receipt']['path']
        relabeled=copy.deepcopy(real_read(path));relabeled['playwright_version']=policy['version']
        def historical_amended(target):
            if pathlib.Path(target)==path:return relabeled
            if pathlib.Path(target)==policy_path:return history_only
            return real_read(target)
        with mock.patch.object(control,'read',side_effect=historical_amended):
            result=control.motions()['expansion']
            self.assertEqual((result['implemented'],result['tested'],result['runtime_verified']), (0,0,0))

    def test_unit_only_current_receipt_requires_reviewed_bytes_and_stays_isolated(self):
        """Synthetic temporary fixture, never a published current-driver proof."""
        import datetime
        import shutil
        from unittest import mock
        actual_root=control.ROOT
        policy=control.read(actual_root/'catalog/capabilities/playwright.json')
        historical=policy['historical_reviews'][0]['motion_receipt']['path']
        receipt=copy.deepcopy(control.read(actual_root/policy['motion_runtime_receipt']))
        receipt.update(playwright_version=policy['version'],scope='UNIT ONLY synthetic current-receipt validator fixture',
                       recorded_at_utc=datetime.datetime.now(datetime.timezone.utc).isoformat())
        sources=list(receipt['source_sha256'])+['catalog/registry.json','motion-library/MOTION_CATALOG.json',historical]
        sources.extend(f'motion-library/{scope}/package.json' for scope in ('verify','chromium-stack','quality'))
        sources.extend(f'motion-library/{scope}/package-lock.json' for scope in ('verify','chromium-stack','quality'))
        with tempfile.TemporaryDirectory() as directory:
            root=pathlib.Path(directory)
            for name in sources:
                target=root/name;target.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(actual_root/name,target)
            policy=copy.deepcopy(policy)
            policy['motion_runtime_receipt']='docs/evidence/unit-only-current.json'
            current=root/policy['motion_runtime_receipt']
            current.write_text(json.dumps(receipt))
            policy['motion_runtime_receipt_sha256']=hashlib.sha256(current.read_bytes()).hexdigest()
            path=root/'catalog/capabilities/playwright.json';path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text(json.dumps(policy))
            with mock.patch.object(control,'ROOT',root):
                result=control.motions()['expansion']
                self.assertEqual((result['implemented'],result['tested'],result['runtime_verified']), (400,400,400))
                self.assertEqual(result['receipt'],policy['motion_runtime_receipt'])
                self.assertEqual(result['recorded_at_utc'],receipt['recorded_at_utc'])
                self.assertEqual(result['historical_tested_toolchain']['playwright'],'1.63.0')
                lock=root/'motion-library/verify/package-lock.json';original=lock.read_bytes()
                changed=json.loads(original);changed['packages']['node_modules/playwright-core']['integrity']='unreviewed'
                lock.write_text(json.dumps(changed))
                self.assertEqual(control.motions()['expansion']['runtime_verified'],0)
                lock.write_bytes(original)
                # Approved bytes are mandatory; a modified file cannot inherit green status.
                current.write_text(json.dumps({**receipt,'playwright_version':'9.9.9'}))
                self.assertEqual(control.motions()['expansion']['runtime_verified'],0)
                self.assertEqual(control.motions()['expansion']['implemented'],400)
        self.assertEqual(control.motions()['expansion']['runtime_verified'],400)

    def test_unknown_project_health_cannot_approve_release(self):
        with tempfile.TemporaryDirectory() as directory:
            report=control.health(directory)
            self.assertFalse(report['release_eligible'])
            self.assertEqual(sum(x['status']=='missing' for x in report['findings']),3)
            root=pathlib.Path(directory);(root/'.engineering').mkdir()
            (root/'.engineering/capabilities.json').symlink_to('/etc/passwd')
            with self.assertRaises(ValueError):control.health(directory)

    def test_health_executes_real_offline_integrity_not_manifest_presence(self):
        import hashlib
        with tempfile.TemporaryDirectory() as folder:
            root=pathlib.Path(folder);(root/'.engineering').mkdir()
            (root/'capability.py').write_bytes(b'print("example")')
            manifest={'schema_version':1,'hub_revision':'a'*40,'budget_additional_sar':0,
                      'production_runtime_dependency':False,
                      'capabilities':[{'id':'pack:example','files':[{'path':'capability.py','sha256':hashlib.sha256((root/'capability.py').read_bytes()).hexdigest()}]}]}
            (root/'.engineering/capabilities.json').write_text(json.dumps(manifest))
            self.assertEqual(control.health(root)['findings'][0]['status'],'passed')
            (root/'capability.py').write_text('tampered')
            self.assertEqual(control.health(root)['findings'][0]['status'],'failed')

    def test_new_cli_commands_preserve_old_cli(self):
        root=pathlib.Path(__file__).resolve().parents[1]
        for args in [('architecture',),('capabilities','--query','spec-kit'),('health',),('motions',),('integrations',),('audit',),('search','motion')]:
            result=subprocess.run(['python3',str(root/'hub.py'),*args],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            json.loads(result.stdout)


class CapabilityIndexTests(unittest.TestCase):
    def test_index_covers_catalogue_and_canonical_skills_without_changing_the_listing(self):
        result = index.build()
        project = pathlib.Path(__file__).resolve().parents[1]
        tools = {row["id"] for row in json.loads((project / "catalog/registry.json").read_text())}
        skills = {f"skill:{path.parent.name}" for path in (project / "skills").glob("*/SKILL.md")}
        self.assertEqual({row["id"] for row in result["entries"]}, tools | skills)
        self.assertEqual(result["totals"]["indexed"], len(tools) + len(skills))
        self.assertEqual(result["totals"]["installed"], 0)
        self.assertEqual(result["totals"]["tested"], 0)
        self.assertEqual(index.build(), result)

    def test_filters_share_the_same_totals(self):
        result = index.build("AXE-CORE", "DISCOVERED", "quality", "not-verified")
        self.assertEqual([row["id"] for row in result["entries"]], ["dequelabs/axe-core"])
        self.assertEqual(result["matched"], 1)
        self.assertEqual(result["totals"], index.build()["totals"])

    def test_duplicate_identifier_refused_even_if_case_differs(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            index.by_id([{"id": "org/tool"}, {"id": "ORG/tool"}])

    def test_source_changes_rebuild_the_index_and_withdraw_stale_evidence(self):
        name = "grafana/k6"
        catalog, skills, activation, views = index.sources()
        unchanged = index.build(query=name)
        row = unchanged["entries"][0]
        receipt = {
            "schema_version": 1, "environment": {"identity_sha256": index.environment_identity()},
            "proofs": {"synthetic-test.json": {"status": "passed"}},
            "observations": [{
                "id": name, "source_sha256": row["source_sha256"],
                "installed": True, "status": "passed", "evidence": "synthetic-test.json",
            }],
        }
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "receipt.json"
            path.write_text(json.dumps(receipt))
            tested = index.build(query=name, evidence_path=path)["entries"][0]
            self.assertTrue(tested["installed"])
            self.assertTrue(tested["tested"])
            self.assertFalse(tested["approved"])
            catalog[name] = dict(catalog[name], revision="f" * 40)
            views[name] = dict(views[name], revision="f" * 40)
            with mock.patch.object(index, "sources", return_value=(catalog, skills, activation, views)):
                updated = index.build(query=name, evidence_path=path)
            self.assertNotEqual(updated["source_sha256"], unchanged["source_sha256"])
            self.assertFalse(updated["entries"][0]["tested"])
            self.assertIsNone(updated["entries"][0]["installed"])

    def test_another_host_cannot_report_a_local_install(self):
        row = index.build(query="grafana/k6")["entries"][0]
        index.apply_observation(row, {"source_sha256": row["source_sha256"], "installed": True}, False)
        self.assertIsNone(row["installed"])
        self.assertEqual(row["test"]["status"], "not-verified")
        self.assertEqual(row["observation_binding"], "foreign-environment")

    def test_promoted_wave8_observations_match_the_tracked_proof_inputs(self):
        path = control.ROOT / "docs/evidence/f1-codex-qualification-wave8.json"
        evidence = control.read(path)
        with mock.patch.object(index, "environment_identity", return_value=evidence["environment"]["identity_sha256"]):
            rows = index.by_id(index.build(evidence_path=path)["entries"])
        self.assertEqual(len(evidence["observations"]), 12)
        for observation in evidence["observations"]:
            with self.subTest(capability=observation["id"]):
                row = rows[observation["id"]]
                self.assertEqual(row["observation_binding"], "matched")
                self.assertTrue(row["registered"] and row["tested"])
                self.assertEqual(row["test"]["status"], "passed")

    def test_dashboard_distinguishes_registration_observation_and_activity(self):
        name = "grafana/k6"
        row, = index.build(query=name)["entries"]
        self.assertTrue(row["registered"])
        self.assertFalse(index.build(query="github/spec-kit")["entries"][0]["registered"])
        self.assertTrue(index.build(query="skill:gaie-audit")["entries"][0]["registered"])
        self.assertTrue(index.build(query="promptfoo/promptfoo")["entries"][0]["registered"])
        source = "scripts/probe_f1_candidates.py"
        digest = hashlib.sha256((control.ROOT / source).read_bytes()).hexdigest()
        proof = {"status": "passed", "sources": {source: digest}, "tracked_sources": {source: digest}}
        evidence = {
            "schema_version": 1,
            "environment": {"identity_sha256": index.environment_identity()},
            "proofs": {"private-evidence.json": proof},
            "observations": [{
                "id": name, "source_sha256": row["source_sha256"],
                "status": "passed", "installed": True, "evidence": "private-evidence.json",
            }],
        }
        with tempfile.TemporaryDirectory() as folder:
            state = pathlib.Path(folder) / "state"
            path = pathlib.Path(folder) / "qualification.json"
            command = [sys.executable, "-B", str(control.ROOT / "hub.py"), "dashboard",
                       "--state", str(state), "--evidence", str(path), "--json"]
            path.write_text(json.dumps(evidence))
            result = subprocess.run(command, capture_output=True, text=True, check=True, timeout=15)
            report = json.loads(result.stdout)
            tools = report["resources"]["tools"]
            self.assertEqual((tools["installed"], tools["tested"], tools["passed"]), (1, 1, 1))
            self.assertIsNone(tools["active"])
            self.assertIsNone(report["activity"]["agents"])
            self.assertIsNone(report["activity"]["mcp"])
            self.assertEqual(report["layers"]["verified"], 0)
            self.assertEqual(report["layers"]["total"], 20)
            self.assertNotIn("private-evidence.json", result.stdout)
            self.assertFalse(state.exists())

            proof["tracked_sources"][source] = "0" * 64
            path.write_text(json.dumps(evidence))
            result = subprocess.run(command, capture_output=True, text=True, check=True, timeout=15)
            tools = json.loads(result.stdout)["resources"]["tools"]
            self.assertEqual((tools["installed"], tools["tested"], tools["source_mismatch"]), (0, 0, 1))
            self.assertFalse(state.exists())

            state.mkdir(mode=0o700)
            layer = state / "L01.json"
            layer.write_text(json.dumps({"at": "private-receipt-value"}))
            layer.chmod(0o600)
            result = subprocess.run(command, capture_output=True, text=True, check=True, timeout=15)
            self.assertNotIn("private-receipt-value", result.stdout)
            self.assertEqual(json.loads(result.stdout)["layers"]["unverified"], 20)

    def test_dashboard_keeps_receipts_available_when_cleanliness_is_unknown(self):
        from engineering_os import readiness

        with tempfile.TemporaryDirectory() as folder:
            state = pathlib.Path(folder) / "state"
            with mock.patch.object(readiness, "checkout_guard", side_effect=ValueError("partial checkout")):
                report = readiness.snapshot(layer_state=state)
        self.assertIsNone(report["checkout"]["dirty"])
        self.assertEqual(report["layers"]["total"], 20)
        self.assertEqual(report["layers"]["evidence_scope"], "source-bound-receipts")

    def test_declared_probe_changes_invalidate_observation_inputs(self):
        name = "openai/tiktoken"
        catalog, skills, activation, views = index.sources()
        baseline = index.row_from_source(name, views[name], catalog, skills, activation)
        with tempfile.TemporaryDirectory() as folder:
            probe = pathlib.Path(folder) / "probe.py"
            probe.write_text("# changed probe\n")
            with mock.patch.object(control, "safe_path", return_value=probe):
                updated = index.row_from_source(name, views[name], catalog, skills, activation)
        self.assertNotEqual(updated["source_sha256"], baseline["source_sha256"])
        index.apply_observation(updated, {"source_sha256": baseline["source_sha256"],
                                          "installed": True, "status": "passed"}, True)
        self.assertFalse(updated["tested"])
        self.assertIsNone(updated["installed"])

    def test_qualification_observations_bind_their_sources_and_bilingual_routes(self):
        path = control.ROOT / "docs/evidence/f1-codex-qualification.json"
        evidence = control.read(path)
        with mock.patch.object(index, "environment_identity", return_value=evidence["environment"]["identity_sha256"]):
            rows = index.by_id(index.build(evidence_path=path)["entries"])
        for observation in evidence["observations"]:
            with self.subTest(capability=observation["id"]):
                self.assertTrue(rows[observation["id"]]["tested"])
                self.assertEqual(rows[observation["id"]]["source_sha256"], observation["source_sha256"])
                self.assertTrue(control.source_matches(evidence["proofs"][observation["evidence"]]["sources"]))
        _, skills, _, _ = index.sources()
        language_counts = {}
        for route in evidence["local_routes"]:
            with self.subTest(prompt=route["prompt"]):
                self.assertEqual(skills[route["skill"]]["local_tool"], route["tool"])
                language_counts.setdefault(route["skill"], set()).add(route["prompt"].isascii())
        self.assertEqual(set(language_counts), {row["id"].split(":", 1)[1] for row in evidence["observations"]
                                                if row["id"].startswith("skill:")})
        self.assertTrue(all(languages == {True, False} for languages in language_counts.values()))
