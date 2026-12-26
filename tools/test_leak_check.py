"""Tests the leak check in throwaway repositories, with made-up secrets."""
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
# Joined here so that this file itself stays clean.
FAKE = "ghp_" + "R8wZ3nK5yT1qB7vM2xC9" + "jL4sD6fG0hPaEuWo"
ALLOWED = "tools/allowed_files.txt"


class LeakCheck(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.repo = pathlib.Path(temp.name, "repo")
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        for key, value in {"user.name": "Test", "user.email": "test@example.com",
                           "commit.gpgsign": "false", "tag.gpgsign": "false",
                           "core.autocrlf": "false"}.items():
            self.git("config", key, value)
        self.write(ALLOWED, f"{ALLOWED}\nREADME.md\nold.txt\nimage.png\n")
        self.write("README.md", "Hello\n")
        self.commit("Start")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, check=True,
                              capture_output=True, text=True).stdout.strip()

    def write(self, path, content):
        file = self.repo / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(content if isinstance(content, bytes) else content.encode())

    def commit(self, message):
        self.git("add", "-A", "-f")
        self.git("commit", "-q", "--allow-empty", "-m", message)

    def check(self, *args, env=None, code):
        done = subprocess.run(
            [sys.executable, "-I", "-B", str(ROOT / "tools/leak_check.py"), *args],
            cwd=self.repo, env={**os.environ, **(env or {})}, capture_output=True, text=True)
        output = done.stdout + done.stderr
        self.assertEqual(done.returncode, code, output)
        self.assertNotIn(FAKE, output)
        self.assertNotIn(FAKE[4:16], output)
        return output

    def test_clean_files_pass(self):
        self.assertIn("passed", self.check(code=0))

    def test_planted_secret_fails(self):
        self.write("README.md", f"one\ntoken = {FAKE}\n")
        self.commit("Add")
        output = self.check(code=1)
        self.assertIn("github-pat", output)
        self.assertIn("'README.md'", output)
        self.assertIn("line 2", output)

    def test_deleted_secret_still_fails(self):
        self.write("old.txt", FAKE)
        self.commit("Add")
        (self.repo / "old.txt").unlink()
        self.commit("Remove")
        self.assertIn("'old.txt'", self.check(code=1))

    def test_secret_in_commit_message_fails(self):
        self.commit(f"Use {FAKE}")
        self.assertIn("message of commit", self.check(code=1))

    def test_secret_in_tag_message_fails(self):
        self.git("tag", "-a", "v1", "-m", f"Use {FAKE}")
        self.assertIn("message of tag", self.check("refs/tags/v1", code=1))

    def test_secret_in_merge_commit_fails(self):
        self.git("checkout", "-q", "-b", "side")
        self.commit("Side")
        self.git("checkout", "-q", "main")
        self.commit("Main")
        self.git("merge", "-q", "--no-commit", "--no-ff", "side")
        self.write("README.md", FAKE)
        self.commit("Merge")
        self.check(code=1)

    def test_secret_in_binary_and_utf16_fails(self):
        for content in (b"\x89PNG\r\n\x1a\n\0\0" + FAKE.encode() + b"\0\xff",
                        f"token {FAKE}".encode("utf-16")):
            with self.subTest(content=content[:4]):
                self.write("image.png", content)
                self.commit("Image")
                self.assertIn("'image.png'", self.check(code=1))
                self.git("reset", "-q", "--hard", "HEAD~1")

    def test_unlisted_file_fails(self):
        self.write("notes/private chat.txt", "nothing secret")
        self.commit("Add")
        self.assertIn("'notes/private chat.txt'", self.check(code=1))

    def test_unlisted_file_that_was_deleted_fails(self):
        self.write("chat.txt", "nothing secret")
        self.commit("Add")
        (self.repo / "chat.txt").unlink()
        self.commit("Remove")
        self.assertIn("'chat.txt'", self.check(code=1))

    def test_uncommitted_list_does_not_count(self):
        self.write("new.txt", "x")
        self.commit("Add")
        self.write(ALLOWED, f"{ALLOWED}\nREADME.md\nnew.txt\n")
        self.check(code=1)

    def test_exception_covers_one_finding_in_one_version(self):
        self.write("README.md", FAKE)
        self.commit("Add")
        blob = self.git("rev-parse", "HEAD:README.md")
        self.write(ALLOWED, f"{ALLOWED}\nREADME.md\nfinding:github-pat:{blob}\n")
        self.commit("Allow")
        self.check(code=0)
        self.write("README.md", f"changed {FAKE}")
        self.commit("Change")
        self.check(code=1)

    def test_local_settings_cannot_weaken_the_check(self):
        self.write("README.md", f"{FAKE} # gitleaks:allow")
        self.write(ALLOWED, f"{ALLOWED}\nREADME.md\n.gitleaks.toml\n")
        self.write(".gitleaks.toml", 'title = "no rules"\n')
        self.commit("Add")
        self.check(env={"GITLEAKS_CONFIG": str(self.repo / ".gitleaks.toml")}, code=1)

    def test_cannot_run_is_not_a_pass(self):
        shallow = self.repo.parent / "shallow"
        self.commit("Second")
        self.git("clone", "-q", "--depth=1", self.repo.as_uri(), str(shallow))
        self.repo = shallow
        self.assertIn("full history", self.check(code=2))

    def test_missing_gitleaks_is_not_a_pass(self):
        home = str(self.repo.parent)
        only_git = str(pathlib.Path(shutil.which("git")).parent)
        if shutil.which("gitleaks", path=only_git):
            self.skipTest("git and gitleaks are in the same folder")
        output = self.check(env={"PATH": only_git, "HOME": home, "USERPROFILE": home}, code=2)
        self.assertIn("not installed", output)

    def test_hook_stops_a_push(self):
        remote = self.repo.parent / "remote.git"
        self.git("init", "-q", "--bare", str(remote))
        for name in (".githooks/pre-push", "tools/leak_check.py"):
            self.write(name, (ROOT / name).read_bytes().replace(b"\r\n", b"\n"))
        os.chmod(self.repo / ".githooks/pre-push", 0o755)
        self.write(ALLOWED, f"{ALLOWED}\nREADME.md\n.githooks/pre-push\ntools/leak_check.py\n")
        self.commit("Add the hook")
        self.git("config", "core.hooksPath", ".githooks")
        self.git("push", "-q", str(remote), "main")
        clean = self.git("rev-parse", "HEAD")
        self.write("README.md", FAKE)
        self.commit("Add")
        with self.assertRaises(subprocess.CalledProcessError) as stopped:
            self.git("push", "-q", str(remote), "main")
        self.assertIn("LEAK CHECK FAILED", stopped.exception.stderr)
        self.assertEqual(self.git("ls-remote", str(remote), "refs/heads/main").split()[0], clean)


if __name__ == "__main__":
    unittest.main()
