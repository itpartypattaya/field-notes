"""Тесты install.sh и install.ps1. Всё идёт в подставном домашнем каталоге и с копией репозитория:
настоящие ~/.claude и ~/.codex не трогаются."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"
TMP_PREFIX = "fn-install-"


def make_link(target, link):
    """Ссылка на каталог: junction в Windows (прав не требует), симлинк в остальных ОС."""
    if WINDOWS:
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


def copy_tree(src, dst):
    """Копия репозитория для установщика. Временная папка может лежать внутри него (TMPDIR в репозитории): без
    TMP_PREFIX копия копировала бы саму себя, пока не кончится длина пути."""
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns(".git", "docs", "tests", "__pycache__", TMP_PREFIX + "*"))


class CopyTreeTest(unittest.TestCase):
    def test_a_temp_folder_inside_the_repository_is_not_copied_into_itself(self):
        base = Path(tempfile.mkdtemp(prefix=TMP_PREFIX))
        self.addCleanup(shutil.rmtree, base, ignore_errors=True)
        src = base / "src"
        (src / "scripts").mkdir(parents=True)
        (src / "scripts" / "fn.sh").write_text("echo", encoding="utf-8")
        tmp = src / "t" / (TMP_PREFIX + "one")
        tmp.mkdir(parents=True)  # есть до копирования, как после mkdtemp
        dst = tmp / "my repos" / "field-notes"
        copy_tree(src, dst)
        self.assertTrue((dst / "scripts" / "fn.sh").is_file())
        self.assertEqual(list((dst / "t").iterdir()), [])


class InstallerCases:
    """Общие сценарии; как запустить установщик, задают наследники."""

    force = None

    def command(self, repo):
        raise NotImplementedError

    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix=TMP_PREFIX)))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)  # и когда падает сам setUp
        self.home = self.tmp / "First Last"
        for agent in (".claude", ".codex"):
            (self.home / agent).mkdir(parents=True)
        self.repo = self.copy_repo(self.tmp / "my repos" / "field-notes")

    def copy_repo(self, dst):
        copy_tree(REPO, dst)
        (dst / "local-edit.txt").write_text("моя правка", encoding="utf-8")
        return dst

    def skill(self, agent):
        return self.home / agent / "skills" / "field-notes"

    def install(self, *args, repo=None, path_first=None):
        env = dict(os.environ)
        for name in ("FIELD_NOTES_DIR", "FIELD_NOTES_PYTHON", "FIELD_NOTES_NO_PYTHON"):
            env.pop(name, None)
        drive, tail = os.path.splitdrive(str(self.home))
        # Windows PowerShell 5.1 собирает $HOME из HOMEDRIVE и HOMEPATH — подменяются все четыре
        env.update(HOME=str(self.home), USERPROFILE=str(self.home), HOMEDRIVE=drive, HOMEPATH=tail)
        if path_first:
            env["PATH"] = f"{path_first}{os.pathsep}{env['PATH']}"
        r = subprocess.run([*self.command(repo or self.repo), *args], capture_output=True, encoding="utf-8",
                           errors="replace", env=env, stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout + r.stderr

    def assertLinked(self, agent, repo=None):
        """Именно ссылка: правка в репозитории сразу видна агенту, копия на это не способна."""
        repo = repo or self.repo
        self.assertTrue(self.skill(agent).is_dir(), agent)
        self.assertTrue(os.path.samefile(self.skill(agent), repo), agent)
        (repo / "after-pull.txt").write_text("новое", encoding="utf-8")
        self.assertTrue((self.skill(agent) / "after-pull.txt").is_file(), agent)

    def test_links_both_agents_creates_store_and_repeats_quietly(self):
        code, out = self.install()
        self.assertEqual(code, 0, out)
        self.assertLinked(".claude")
        self.assertLinked(".codex")
        store = self.home / ".claude" / "field-notes"
        self.assertTrue((store / "notes").is_dir())
        self.assertIn("fieldnotes:index", (store / "INDEX.md").read_text(encoding="utf-8"))
        code, out = self.install()                    # повтор — не ошибка и не совет запускать с Force
        self.assertEqual(code, 0, out)
        self.assertNotIn(self.force, out)
        self.assertLinked(".claude")

    def test_missing_agent_is_skipped(self):
        (self.home / ".codex").rmdir()
        code, out = self.install()
        self.assertEqual(code, 0, out)
        self.assertLinked(".claude")
        self.assertFalse((self.home / ".codex").exists())

    def test_real_folder_is_never_deleted(self):
        mine = self.skill(".claude") / "my-notes.txt"
        mine.parent.mkdir(parents=True)
        mine.write_text("не в git", encoding="utf-8")
        for args in ((), (self.force,)):
            with self.subTest(args=args):
                code, out = self.install(*args)
                self.assertTrue(mine.is_file(), out)
                self.assertEqual(mine.read_text(encoding="utf-8"), "не в git")
                self.assertNotEqual(code, 0, out)     # Claude Code не подключён — это не успех
                self.assertLinked(".codex")           # второй агент от этого не страдает

    def test_clone_inside_skills_folder_survives_force(self):
        clone = self.copy_repo(self.skill(".claude"))
        for args in ((), (self.force,), (self.force,)):
            with self.subTest(args=args):
                code, out = self.install(*args, repo=clone)
                self.assertTrue((clone / "local-edit.txt").is_file(), out)
                self.assertTrue((clone / "SKILL.md").is_file(), out)
                self.assertEqual(code, 0, out)
                self.assertLinked(".codex", clone)

    def test_foreign_link_is_replaced_only_with_force(self):
        other = self.copy_repo(self.tmp / "old clone")
        self.skill(".claude").parent.mkdir(parents=True)
        make_link(other, self.skill(".claude"))
        _, out = self.install()
        self.assertTrue(os.path.samefile(self.skill(".claude"), other), out)
        code, out = self.install(self.force)
        self.assertEqual(code, 0, out)
        self.assertLinked(".claude")
        self.assertTrue((other / "local-edit.txt").is_file())   # удалена ссылка, а не то, куда она вела

    def test_dangling_link_is_replaced_with_force(self):
        gone = self.tmp / "gone"
        gone.mkdir()
        self.skill(".claude").parent.mkdir(parents=True)
        make_link(gone, self.skill(".claude"))
        gone.rmdir()
        code, out = self.install(self.force)
        self.assertEqual(code, 0, out)
        self.assertLinked(".claude")

    def test_failed_index_write_is_not_success(self):
        store = self.home / ".claude" / "field-notes"
        (store / "notes").mkdir(parents=True)
        if WINDOWS:
            subprocess.run(["icacls", str(store), "/deny", "*S-1-1-0:(WD,AD)"], check=True, capture_output=True)
            self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
            self.addCleanup(subprocess.run, ["icacls", str(store), "/remove:d", "*S-1-1-0"], capture_output=True)
        else:
            if os.geteuid() == 0:
                self.skipTest("root пишет и в каталог без прав записи")
            store.chmod(0o555)
            self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
            self.addCleanup(store.chmod, 0o755)
        code, out = self.install()
        self.assertFalse((store / "INDEX.md").exists())
        self.assertNotEqual(code, 0, out)


@unittest.skipUnless(shutil.which("sh"), "нужен sh (Git Bash, Linux, macOS)")
class InstallShTest(InstallerCases, unittest.TestCase):
    force = "--force"

    def command(self, repo):
        return ["sh", (repo / "install.sh").as_posix()]

    def test_link_that_did_not_appear_is_not_success(self):
        """Команда, создающая ссылку, вернула 0, но ссылки нет — установщик верит файлам, а не коду."""
        fake = self.tmp / "bin"
        fake.mkdir()
        tool = fake / ("cmd" if WINDOWS else "ln")
        tool.write_bytes(b"#!/bin/sh\nexit 0\n")
        tool.chmod(0o755)
        code, out = self.install(path_first=fake)
        self.assertFalse(self.skill(".claude").exists())
        self.assertNotEqual(code, 0, out)
        self.assertNotIn("+ .claude", out)


@unittest.skipUnless(WINDOWS and shutil.which("powershell"), "Windows PowerShell 5.1")
class InstallWindowsPowerShellTest(InstallerCases, unittest.TestCase):
    force = "-Force"

    def command(self, repo):
        return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(repo / "install.ps1")]


@unittest.skipUnless(WINDOWS and shutil.which("pwsh"), "PowerShell 7")
class InstallPwshTest(InstallerCases, unittest.TestCase):
    force = "-Force"

    def command(self, repo):
        return ["pwsh", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(repo / "install.ps1")]


if __name__ == "__main__":
    unittest.main()
