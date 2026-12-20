import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/wiki/scripts"
TEMPLATE = SCRIPTS.parent / "template"
REPO_RAW = "raw/repos/acme/demo/readme.md"
REMOTE_TEXT = "Default branch text.\n"
PROJECT_PATH = "wiki/projects/project.md"
SOURCE_PATH = "wiki/sources/source.md"
SOURCE_RAW = "raw/home/evidence.txt"
SOURCE_TEXT = "Source text.\n"
PROJECT = (
    "---\n"
    "type: project\n"
    "status: current\n"
    "updated: 2026-12-19\n"
    "summary: Test project.\n"
    "---\n"
    "[[source]]\n"
)
SOURCE = (
    "---\n"
    "type: source\n"
    "status: current\n"
    "updated: 2026-12-19\n"
    "summary: Test source.\n"
    f"raw: {SOURCE_RAW}\n"
    "origin: ~/evidence.txt\n"
    "read: 2026-12-19\n"
    "---\n"
    "[[project]]\n"
)


class WikiTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "home"
        self.notes = self.home / "notes"
        self.repos = self.home / "repos"
        self.notes.mkdir(parents=True)
        self.repos.mkdir()
        self.wiki = self.root / "vault"
        shutil.copytree(TEMPLATE, self.wiki)
        self.env = {
            "PATH": os.environ["PATH"],
            "HOME": str(self.home),
            "WIKI_NOTES_VAULT": str(self.notes),
            "WIKI_REPO_ROOTS": str(self.repos),
            "PYTHONDONTWRITEBYTECODE": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_ALLOW_PROTOCOL": "file",
            "GIT_CEILING_DIRECTORIES": str(self.root),
            "GIT_AUTHOR_NAME": "Wiki Test",
            "GIT_AUTHOR_EMAIL": "wiki@example.invalid",
            "GIT_COMMITTER_NAME": "Wiki Test",
            "GIT_COMMITTER_EMAIL": "wiki@example.invalid",
        }

    def script(self, name, wiki, *args):
        return subprocess.run(
            [sys.executable, SCRIPTS / name, wiki, *args],
            cwd=self.root, env=self.env, capture_output=True, text=True, timeout=20,
        )

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def build_index(self, wiki):
        result = self.script("build_index.py", wiki)
        self.assertEqual(result.returncode, 0, result.stderr)


class CopySourceTests(WikiTestCase):
    def git(self, path, *args):
        result = subprocess.run(
            ["git", "-C", path, *args],
            cwd=self.root, env=self.env, capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def make_clone(self):
        self.origin = self.root / "github.com/acme/demo.git"
        self.origin.parent.mkdir(parents=True)
        self.git(self.root, "init", "--bare", "--initial-branch=main", self.origin)
        clone = self.repos / "first"
        self.git(self.root, "clone", self.origin, clone)
        self.write(clone / "readme.md", REMOTE_TEXT)
        self.git(clone, "add", "readme.md")
        self.git(clone, "commit", "-m", "Add readme.")
        self.git(clone, "push", "origin", "main")
        self.git(clone, "remote", "set-head", "origin", "main")
        return clone

    def assert_copied(self, source, raw, status, content, *args):
        result = self.script("copy_source.py", self.wiki, source, *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        record = json.loads(result.stdout)
        self.assertEqual(record["raw"], raw)
        self.assertEqual(record["status"], status)
        self.assertEqual((self.wiki / raw).read_bytes(), content.encode("utf-8"))

    def test_default_branch_copy_is_shared_by_two_clones(self):
        first = self.make_clone()
        second = self.repos / "second"
        self.git(self.root, "clone", self.origin, second)
        self.git(first, "checkout", "-b", "local-one")
        self.git(second, "checkout", "-b", "local-two")
        self.write(first / "readme.md", "Local text in the first clone.\n")
        self.write(second / "readme.md", "Local text in the second clone.\n")

        self.assert_copied(first / "readme.md", REPO_RAW, "new", REMOTE_TEXT)
        self.assert_copied(second / "readme.md", REPO_RAW, "unchanged", REMOTE_TEXT)

    def test_branch_only_file_uses_branch_name(self):
        clone = self.make_clone()
        self.git(clone, "checkout", "-b", "feat/x")
        source = self.write(clone / "branch.md", "Feature branch text.\n")
        self.git(clone, "add", "branch.md")
        self.git(clone, "commit", "-m", "Add branch file.")
        self.git(clone, "push", "origin", "feat/x")
        self.write(source, "Unpushed branch edit.\n")

        self.assert_copied(
            source, "raw/repos/acme/demo@feat-x/branch.md", "new",
            "Feature branch text.\n", "--branch", "feat/x",
        )

    def test_untracked_file_and_note_use_home_and_notes_names(self):
        clone = self.make_clone()
        untracked = self.write(clone / "draft.md", "Untracked text.\n")
        note = self.write(self.notes / "folder/note.md", "Note text.\n")

        self.assert_copied(untracked, "raw/home/repos/first/draft.md", "new", "Untracked text.\n")
        self.assert_copied(note, "raw/notes/folder/note.md", "new", "Note text.\n")

    def test_failed_fetch_preserves_copy(self):
        clone = self.make_clone()
        existing = self.write(self.wiki / REPO_RAW, "Existing copy.\n")
        self.origin.rename(self.origin.with_name("demo-offline.git"))

        result = self.script("copy_source.py", self.wiki, clone / "readme.md")

        self.assertEqual(existing.read_bytes(), b"Existing copy.\n")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("git fetch failed", result.stderr)

    def test_alternate_case_uses_remote_path_and_content(self):
        clone = self.make_clone()
        source = clone / "ReadMe.md"
        if not source.is_file():
            self.skipTest("The temporary folder is case-sensitive.")
        self.write(clone / "readme.md", "Local text.\n")

        self.assert_copied(source, REPO_RAW, "new", REMOTE_TEXT)

    def test_symlink_outside_clone_uses_remote_path_and_content(self):
        clone = self.make_clone()
        target = self.write(clone / "readme.md", "Local text.\n")
        link = self.home / "linked.md"
        link.symlink_to(target)

        self.assert_copied(link, REPO_RAW, "new", REMOTE_TEXT)

    def test_session_and_wiki_files_are_rejected(self):
        session = self.write(self.home / ".pi/agent/sessions/test.jsonl", "Synthetic session.\n")
        result = self.script("copy_source.py", self.wiki, session)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("session files are not a source", result.stderr)

        alternate = self.home / ".PI/Agent/Sessions/test.jsonl"
        if alternate.is_file():
            result = self.script("copy_source.py", self.wiki, alternate)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn("session files are not a source", result.stderr)

        result = self.script("copy_source.py", self.wiki, self.wiki / "README.md")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("already inside the wiki", result.stderr)

    def test_same_content_reuses_existing_raw_file(self):
        raw = "raw/assets/existing.txt"
        self.write(self.wiki / raw, "Shared text.\n")
        source = self.write(self.home / "other.txt", "Shared text.\n")

        self.assert_copied(source, raw, "reused", "Shared text.\n")
        self.assertFalse((self.wiki / "raw/home/other.txt").exists())


class LintWikiTests(WikiTestCase):
    def setUp(self):
        super().setUp()
        self.write(self.home / "evidence.txt", SOURCE_TEXT)
        self.write(self.wiki / SOURCE_RAW, SOURCE_TEXT)
        self.write(self.wiki / PROJECT_PATH, PROJECT)
        self.write(self.wiki / SOURCE_PATH, SOURCE)
        self.build_index(self.wiki)

    def assert_lint(self, wiki, kinds):
        result = self.script("lint_wiki.py", wiki)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(result.returncode, 1 if kinds else 0, result.stdout + result.stderr)
        lines = result.stdout.splitlines()
        found = [line.split()[1] for line in lines if line.startswith("FINDING ")]
        self.assertEqual(found, kinds, result.stdout)
        self.assertRegex(result.stdout, rf"(?m)^{len(kinds)} findings,")

    def test_clean_wiki_accepts_escaped_table_link(self):
        table = "| Source |\n| --- |\n| [[source\\|Evidence]] |"
        self.write(self.wiki / PROJECT_PATH, PROJECT.replace("[[source]]", table))
        self.assert_lint(self.wiki, [])

    def test_each_planted_fault_has_one_finding(self):
        index = (self.wiki / "index.md").read_text(encoding="utf-8")
        faults = [
            ("broken-link", PROJECT_PATH, PROJECT + "\n[[missing-page]]\n"),
            ("orphan", SOURCE_PATH, SOURCE.replace("[[project]]", "")),
            ("frontmatter", PROJECT_PATH, PROJECT.replace("summary: Test project.\n", "")),
            ("stale-index", "index.md", index + "\nSurplus text.\n"),
            ("missing-raw", SOURCE_RAW, None),
            ("origin-changed", SOURCE_RAW, "Different text.\n"),
            ("raw-duplicate", "raw/assets/duplicate.txt", SOURCE_TEXT),
            ("raw-name", "raw/loose.txt", "Loose file.\n"),
        ]
        for kind, path, content in faults:
            with self.subTest(kind=kind):
                wiki = self.root / kind
                shutil.copytree(self.wiki, wiki)
                if content is None:
                    (wiki / path).unlink()
                else:
                    self.write(wiki / path, content)
                if kind == "frontmatter":
                    self.build_index(wiki)
                self.assert_lint(wiki, [kind])

    def test_blank_type_and_status_are_frontmatter_findings(self):
        page = PROJECT.replace("type: project", "type:").replace("status: current", "status:")
        self.write(self.wiki / PROJECT_PATH, page)
        self.build_index(self.wiki)

        self.assert_lint(self.wiki, ["frontmatter", "frontmatter"])


class BuildIndexTests(WikiTestCase):
    def test_index_is_repeatable_and_check_detects_new_page(self):
        self.write(self.wiki / PROJECT_PATH, PROJECT)
        self.build_index(self.wiki)
        index = self.wiki / "index.md"
        initial = index.read_bytes()
        self.build_index(self.wiki)
        self.assertEqual(index.read_bytes(), initial)

        topic = PROJECT.replace("type: project", "type: topic")
        self.write(self.wiki / "wiki/topics/new-topic.md", topic)
        result = self.script("build_index.py", self.wiki, "--check")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(index.read_bytes(), initial)

        self.build_index(self.wiki)
        self.assertIn(b"[[new-topic]]", index.read_bytes())
        result = self.script("build_index.py", self.wiki, "--check")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
