import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import ff_github_shadow as host
from ff_daily_autonomous import json_write


class HostedShadow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.env = {"GITHUB_ACTIONS":"true","GITHUB_REPOSITORY":host.PUBLIC_REPO,
                    "GITHUB_REPOSITORY_OWNER":"FreddieITA91","GITHUB_REF":"refs/heads/main",
                    "GITHUB_EVENT_NAME":"schedule","FF_STATE_REPOSITORY":"FreddieITA91/private-test",
                    "FF_STATE_REPOSITORY_ID":"77","FF_STATE_TOKEN":"github_pat_" + "Z"*44}

    def own(self, repo):
        host.git(repo,"config","user.name","Test")
        host.git(repo,"config","user.email","test@example.invalid")

    def initialize(self):
        remote = self.base/"bare.git"
        host.git(self.base,"init","--bare","--initial-branch=main",str(remote))
        repo = self.base/"setup"
        host.git(self.base,"clone",str(remote),str(repo))
        self.own(repo)
        (repo/"config").mkdir()
        json_write(repo/"config","source-policy.json",{"mode":"shadow_only","github_private_archive":True,"sources":[
            {"provider":"cal","origin_group":"cal","uses":["fixture"],"archive_raw":True,
             "github_private_archive":True,"approved_at":"2020-01-01T00:00:00Z","review_ref":"synthetic"}]})
        json_write(repo/"config","autonomous.json",{"mode":"private_autonomous_shadow","feeds":[
            {"provider":"cal","url":"https://calendar.example/feed"}]})
        (repo/"INITIALIZE_SHADOW").write_text("INITIALIZE PRIVATE SHADOW ONLY\n")
        host.git(repo,"add","--","config","INITIALIZE_SHADOW")
        host.git(repo,"commit","-m","Set up private simulation")
        host.git(repo,"push","--","origin","HEAD:refs/heads/main")
        return remote

    def checkout(self,remote,name):
        repo=self.base/name
        work=self.base/(name+"-work")
        work.mkdir(mode=0o700)
        host.git(self.base,"clone","--branch","main",str(remote),str(repo))
        return repo,work

    def fake_engine(self,work):
        db=work/"shadow.sqlite3"
        db.write_text(db.read_text()+";next" if db.exists() else "first")
        json_write(work,"daily.json",{"generated":True})
        json_write(work,"autonomous-health.json",{"private":True})
        json_write(work,"snapshot.json",{"transient":True})
        (work/".shadow.lock").touch()
        (work/"not-an-eligible-token.txt").write_text("omitted")

    def test_exact_repository_and_job_gate(self):
        self.assertEqual(host.context(self.env)[:2],("FreddieITA91/private-test",77))
        for key,bad in (("GITHUB_REF","refs/pull/5/merge"),("GITHUB_EVENT_NAME","pull_request"),
                        ("FF_STATE_REPOSITORY",host.PUBLIC_REPO),("FF_STATE_REPOSITORY","other/private"),
                        ("FF_STATE_TOKEN","ghp_classic_token")):
            with self.subTest(key=key),self.assertRaises(ValueError):
                host.context({**self.env,key:bad})
        baseline=dict(private=True,visibility="private",id=77,full_name="FreddieITA91/private-test",
                      default_branch="main",fork=False,archived=False,disabled=False)
        host.verify_target(*host.context(self.env),inspect=lambda *args:baseline)
        for key,bad in (("private",False),("id",78),("visibility","public"),("fork",True)):
            with self.subTest(key=key),self.assertRaises(ValueError):
                host.verify_target(*host.context(self.env),inspect=lambda *args:{**baseline,key:bad})

    def test_checkpoint_roundtrip_and_reject_concurrent_writer(self):
        remote=self.initialize()
        repo,work=self.checkout(remote,"one")
        other,other_work=self.checkout(remote,"other")
        self.assertEqual(host.checkpoint(repo,work,self.fake_engine,lambda:None,mode="cycle"),"ready")
        self.assertFalse((repo/"INITIALIZE_SHADOW").exists())
        self.assertEqual(set(p.name for p in (repo/"checkpoint").iterdir()),host.REQUIRED)
        host.git(repo,"push","--","origin","HEAD:refs/heads/main")
        def competing_engine(folder):
            self.fake_engine(folder)
            (folder/"shadow.sqlite3").write_text("competing value")
        self.assertEqual(host.checkpoint(other,other_work,competing_engine,lambda:None,mode="cycle"),"ready")
        with self.assertRaises(ValueError):
            host.git(other,"push","--","origin","HEAD:refs/heads/main")
        repo2,work2=self.checkout(remote,"two")
        self.assertEqual(host.checkpoint(repo2,work2,self.fake_engine,lambda:None,mode="cycle"),"ready")
        self.assertEqual((repo2/"checkpoint"/"shadow.sqlite3").read_text(),"first;next")
        self.assertNotEqual(host.git(repo,"rev-parse","HEAD"),host.git(repo2,"rev-parse","HEAD"))

    def test_preflight_never_calls_engine_or_writes_checkpoint(self):
        remote=self.initialize()
        repo,work=self.checkout(remote,"preflight")
        self.assertEqual(host.checkpoint(repo,work,lambda *a:self.fail("engine executed"),
                                         lambda:None,mode="preflight"),"preflight")
        self.assertTrue((repo/"INITIALIZE_SHADOW").exists())
        self.assertFalse((repo/"checkpoint").exists())
        self.assertFalse(host.git(repo,"status","--short").strip())

    def test_no_permission_no_live_and_no_reboot_from_missing_state(self):
        remote=self.initialize()
        repo,work=self.checkout(remote,"blocked")
        json_write(repo/"config","source-policy.json",{"mode":"shadow_only","github_private_archive":False,"sources":[]})
        with self.assertRaises(ValueError):
            host.checkpoint(repo,work,self.fake_engine,lambda:None,mode="cycle")
        json_write(repo/"config","source-policy.json",{"mode":"shadow_only","github_private_archive":True,"sources":[]})
        (repo/"INITIALIZE_SHADOW").unlink()
        with self.assertRaises(ValueError):
            host.checkpoint(repo,work,self.fake_engine,lambda:None,mode="cycle")

    def test_compromised_private_archive_symlink_is_rejected(self):
        remote=self.initialize()
        repo,work=self.checkout(remote,"symlink")
        (repo/"INITIALIZE_SHADOW").unlink()
        (repo/"checkpoint").mkdir()
        (repo/"checkpoint"/"shadow.sqlite3").symlink_to("/etc/passwd")
        with self.assertRaises(ValueError):
            host.checkpoint(repo,work,self.fake_engine,lambda:None,mode="cycle")

    def test_public_failure_has_no_secret_or_data(self):
        from contextlib import redirect_stdout
        from io import StringIO
        log=StringIO()
        with patch.object(host,"hosted",side_effect=RuntimeError("secret fixture detail")), redirect_stdout(log):
            self.assertEqual(host.main([]),1)
        self.assertNotIn("secret fixture detail",log.getvalue())


class TimetableMode(unittest.TestCase):
    def test_schedule_and_timetable_dispatch_follow_the_timetable(self):
        self.assertEqual(host.schedule_mode({"GITHUB_EVENT_NAME": "schedule"}), "scheduled")
        self.assertEqual(host.schedule_mode({"GITHUB_EVENT_NAME": "workflow_dispatch", "FF_PRIVATE_MODE": "timetable"}),
                         "scheduled")
        self.assertEqual(host.schedule_mode({"GITHUB_EVENT_NAME": "workflow_dispatch", "FF_PRIVATE_MODE": "cycle"}), "manual")


class RawArchiveNames(unittest.TestCase):
    def test_csv_evidence_only_in_its_own_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            (root/"raw-fdcouk").mkdir()
            (root/"raw-fdcouk"/("a"*64+".csv")).write_text("Div\n")
            self.assertEqual(list(host.archive_files(root)),[Path("raw-fdcouk","a"*64+".csv")])
            (root/"raw-odds").mkdir()
            (root/"raw-odds"/("b"*64+".csv")).write_text("Div\n")
            with self.assertRaises(ValueError):
                list(host.runtime_files(root))
