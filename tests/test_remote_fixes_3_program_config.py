"""remote-fixes-3 item 2: a write worktree's config may not name a program the agent's own Git commands run.

DENIED_CONFIG already refused core.hooksPath, core.sshCommand, core.gitProxy, core.askPass and credential.*, but
core.fsmonitor, core.editor, sequence.editor, core.pager and pager.<cmd>, gpg.program and gpg.<format>.program (run by
commit.gpgsign, tag.gpgsign and log --show-signature), gpg.ssh.defaultKeyCommand, diff.external, diff.<x>.textconv,
diff.<x>.command, merge.<x>.driver, difftool/mergetool commands, trailer commands, config-based hook.<x>.command,
uploadpack.packObjectsHook, core.alternateRefsCommand, aliases and submodule.<x>.update=!command were granted, and a
plain `git commit`, `git diff` or `git status` by the agent then ran the program. They are now refused for write
scopes; core.fsmonitor stays granted only as a Git false and pager.<cmd> only as a boolean.
tests/test_security_enterprise.py expected a worktree with an fsmonitor program to be granted (its program never ran
during verification); that expectation now is a refusal, still with the program never run.
SYNTHETIC local repositories in a temporary directory; no network.
"""
import importlib.util
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engineering_os import workspace_policy  # noqa: E402
from engineering_os.workspace_policy import WorkspacePolicyError  # noqa: E402

_spec = importlib.util.spec_from_file_location("gaie_remote_fixes_3_push_fixture", ROOT / "tests/test_remote_fixes_3_push_config.py")
PUSH_TESTS = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(PUSH_TESTS)
Fixture, git = PUSH_TESTS.Fixture, PUSH_TESTS.git

REFUSED = "run during the agent's own Git commands"


class ProgramConfig(Fixture):
    prefix = "rf3g-"

    def test_program_settings_are_refused(self):
        program = self.base / "planted.sh"
        cases = {
            "core.fsmonitor program": f"[core]\n\tfsmonitor = {program}\n",
            "core.fsmonitor true": "[core]\n\tfsmonitor = true\n",
            "core.fsmonitor without a value": "[core]\n\tfsmonitor\n",
            "core.editor": f"[core]\n\teditor = {program}\n",
            "core.pager": f"[core]\n\tpager = {program}\n",
            "sequence.editor": f"[sequence]\n\teditor = {program}\n",
            "pager.log program": f"[pager]\n\tlog = {program}\n",
            "gpg.program with commit.gpgsign": f"[gpg]\n\tprogram = {program}\n[commit]\n\tgpgsign = true\n",
            "gpg.ssh.program with tag.gpgsign": f'[gpg "ssh"]\n\tprogram = {program}\n[tag]\n\tgpgsign = true\n',
            "gpg.x509.program": f'[gpg "x509"]\n\tprogram = {program}\n',
            "gpg.ssh.defaultKeyCommand": f'[gpg "ssh"]\n\tdefaultKeyCommand = {program}\n',
            "diff.external": f"[diff]\n\texternal = {program}\n",
            "diff textconv": f'[diff "x"]\n\ttextconv = {program}\n',
            "diff command": f'[diff "x"]\n\tcommand = {program}\n',
            "merge driver": f'[merge "x"]\n\tdriver = {program}\n',
            "mergetool cmd": f'[mergetool "x"]\n\tcmd = {program}\n',
            "trailer command": f'[trailer "x"]\n\tcommand = {program}\n',
            "config hook": f'[hook "x"]\n\tcommand = {program}\n\tevent = pre-commit\n',
            "core.hooksPath": f"[core]\n\thooksPath = {self.base}\n",
            "core.sshCommand": f"[core]\n\tsshCommand = {program}\n",
            "credential.helper": f"[credential]\n\thelper = !{program}\n",
            "uploadpack.packObjectsHook": f"[uploadpack]\n\tpackObjectsHook = {program}\n",
            "core.alternateRefsCommand": f"[core]\n\talternateRefsCommand = {program}\n",
            "alias": f"[alias]\n\tst = !{program}\n",
            "submodule update command": f'[submodule "s"]\n\tupdate = !{program}\n',
            "upper-case key": f"[CORE]\n\tEDITOR = {program}\n",
        }
        for label, common in cases.items():
            with self.subTest(form=label):
                work, _ = self.worktree(common)
                with self.assertRaises(WorkspacePolicyError):
                    self.grant(work)
            with self.subTest(form=label, file="config.worktree"):
                work, _ = self.worktree("", common)
                with self.assertRaises(WorkspacePolicyError):
                    self.grant(work)
        work, _ = self.worktree(f"[core]\n\teditor = {program}\n")
        with self.assertRaisesRegex(WorkspacePolicyError, REFUSED):
            self.grant(work)

    def test_ordinary_settings_keep_the_write_scope(self):
        for common in ("", "[core]\n\tfsmonitor = false\n", "[core]\n\tfsmonitor = 0\n", "[core]\n\tfsmonitor = OFF\n",
                       "[pager]\n\tlog = false\n\tdiff = true\n", "[commit]\n\tgpgsign = false\n",
                       '[submodule "s"]\n\tupdate = rebase\n', "[diff]\n\ttool = vimdiff\n\talgorithm = histogram\n",
                       "[merge]\n\tconflictStyle = zdiff3\n", "[gpg]\n\tformat = ssh\n"):
            with self.subTest(common=common):
                work, branch = self.worktree(common)
                self.assertEqual(self.grant(work).branch, branch)

    def test_the_agents_own_git_commands_run_the_programs(self):
        """Premise: with the setting in the common config, ordinary Git commands in the worktree run the program."""
        marker = self.base / "ran"
        program = self.base / "planted.sh"
        program.write_text(f"#!/bin/sh\ntouch {marker}\ncat \"$1\" 2>/dev/null\n")
        program.chmod(0o700)
        commands = {
            "core.editor": ("[core]\n\teditor = {p}\n", ("commit", "--amend", "-q")),
            "diff textconv": ('[diff "x"]\n\ttextconv = {p}\n', ("diff", "HEAD~0", "--", "app.py")),
            "core.fsmonitor": ("[core]\n\tfsmonitor = {p}\n", ("status", "--porcelain")),
        }
        for label, (common, command) in commands.items():
            with self.subTest(form=label):
                work, _ = self.worktree(common.format(p=program))
                if label == "diff textconv":
                    (work / ".gitattributes").write_text("app.py diff=x\n")
                    (work / "app.py").write_text("x = 3\n")
                with self.assertRaises(WorkspacePolicyError):
                    self.grant(work)
                self.assertFalse(marker.exists(), "verification ran the program")
                git(work, *command, check=False)
                self.assertTrue(marker.exists(), f"premise: `git {command[0]}` ran the configured program")
                marker.unlink()

    def test_names(self):
        for key in ("core.editor", "sequence.editor", "gpg.program", "gpg.openpgp.program", "diff.x.textconv",
                    "diff.x.command", "merge.x.driver", "uploadpack.packobjectshook", "hook.x.command"):
            with self.subTest(key=key):
                self.assertTrue(workspace_policy.PROGRAM_CONFIG.fullmatch(key))
                self.assertIsNone(workspace_policy.DENIED_CONFIG.fullmatch(key), "premise: the parent did not deny it")
        for key in ("core.hookspath", "core.sshcommand", "credential.helper"):
            self.assertTrue(workspace_policy.DENIED_CONFIG.fullmatch(key), "already refused before this change")
        for key in ("diff.algorithm", "merge.conflictstyle", "gpg.format", "commit.gpgsign", "diff.x.binary"):
            with self.subTest(kept=key):
                self.assertIsNone(workspace_policy._refused_config(key, "true"))


if __name__ == "__main__":
    unittest.main()
