"""Тесты fieldnotes.py: `py -3 -m unittest discover -s tests` из корня репозитория."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import fieldnotes as fn  # noqa: E402

LEGACY_INDEX = """# Field Notes — тест

Ручная шапка, которая должна пережить пересборку.

## Индекс

| Date | Note | Area | Status | Candidate skill | Summary |
|---|---|---|---|---|---|
| 2026-09-11 · обн. 10-04 | [TZ врёт](notes/2026-09-11-tz.md) | git bash | active | — | `TZ=Asia/Bangkok` даёт UTC, промах 7 часов |
| 2026-09-12 | [Кадр врёт](notes/2026-09-12-frame.md) | browser | promoted to skill (`ui-verify`) | `ui-verify` | снимок до композитинга `a | b` с пайпом |
"""

LEGACY_TZ = """# `TZ=Asia/Bangkok` в Git Bash молча даёт UTC
- **Date:** 2026-09-11 · **Area:** windows / git bash · **Status:** active

## Контекст
Git Bash, /c/Users/someone/project.

## Симптом
`02:18` вместо `09:18`.

## Обновление 04.10: сервер не в UTC
Текст.
"""

LEGACY_FRAME = """# Кадр врёт
- **Date:** 2026-09-12 · дополнения 13.09, 17.09 · **Area:** browser pane · **Status:** promoted to skill (`ui-verify`)

## Симптом
Пусто.
"""


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fn-test-"))
        self.store = self.tmp / "store"
        self.env = {"FIELDNOTES_TODAY": "2026-10-08", "FIELD_NOTES_DIR": str(self.store)}
        self.old_env = {k: os.environ.get(k) for k in self.env}
        os.environ.update(self.env)

    def tearDown(self):
        for k, v in self.old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = fn.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def ctx(self):
        class A:
            root = None
            read_only = False
        return fn.Context(A())

    def write_note(self, note_id, **meta):
        base = {"schema_version": 1, "id": note_id, "title": "Заголовок", "date": note_id[:10],
                "area": "git", "status": "active", "summary": "плотная строка"}
        base.update(meta)
        body = meta.pop("body", None) or f"# {base['title']}\n\n## Симптом\nтекст\n"
        base.pop("body", None)
        path = self.store / "notes" / f"{note_id}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(fn.dump_frontmatter(base) + body, encoding="utf-8")
        return path

    def make_legacy(self):
        src = self.tmp / "legacy"
        (src / "notes").mkdir(parents=True)
        (src / "INDEX.md").write_text(LEGACY_INDEX, encoding="utf-8")
        (src / "notes" / "2026-09-11-tz.md").write_text(LEGACY_TZ, encoding="utf-8")
        (src / "notes" / "2026-09-12-frame.md").write_text(LEGACY_FRAME, encoding="utf-8")
        return src


class FrontmatterTest(unittest.TestCase):
    def test_roundtrip_quotes_colons_lists_cyrillic(self):
        meta = {"schema_version": 1, "title": 'Флаг `--x` "ломает": всё', "date": "2026-10-08",
                "tags": ['a"b', "c,d", "кириллица"], "summary": "1:30 # не комментарий", "area": "yes"}
        back, _, body, errors = fn.split_frontmatter(fn.dump_frontmatter(meta) + "тело\n")
        self.assertEqual(errors, [])
        self.assertEqual(back, meta)
        self.assertEqual(body, "тело\n")

    def test_bad_frontmatter_is_reported(self):
        self.assertTrue(fn.split_frontmatter("без шапки")[3])
        self.assertTrue(fn.split_frontmatter("---\ntitle: x\n  nested: y\n---\n")[3])
        self.assertTrue(fn.split_frontmatter("---\ntitle: x\n---oops\n")[3])


class NewAndIndexTest(StoreCase):
    def test_new_uses_today_and_never_overwrites(self):
        code, out, _ = self.run_cli("new", "my-bug", "--title", "Флаг молча ломает сборку", "--area", "npm")
        self.assertEqual(code, 0)
        path = Path(out.strip())
        self.assertEqual(path.name, "2026-10-08-my-bug.md")
        note = fn.Note(path)
        self.assertEqual(note.errors, [])
        self.assertEqual(note.get("title"), "Флаг молча ломает сборку")
        self.assertEqual(note.get("area"), "npm")
        code, _, err = self.run_cli("new", "my-bug", "--title", "другое")
        self.assertEqual(code, fn.EXIT_EXISTS)
        self.assertIn("обновление", err)

    def test_new_warns_about_similar_note(self):
        self.write_note("2026-09-01-ssh-pkill", title="ssh pkill убивает собственную команду")
        code, _, err = self.run_cli("new", "other", "--title", "Снова ssh pkill и собственная команда")
        self.assertEqual(code, fn.EXIT_EXISTS)
        self.assertIn("2026-09-01-ssh-pkill", err)
        code, _, _ = self.run_cli("new", "other", "--title", "Снова ssh pkill и собственная команда", "--force")
        self.assertEqual(code, 0)

    def test_index_keeps_head_and_sorts_newest_first(self):
        self.write_note("2026-09-01-old", summary="старая")
        self.write_note("2026-10-01-new", summary="новая", updated="2026-10-05",
                        upstream="https://github.com/o/r/issues/7", candidate_skill="x-skill")
        (self.store / "INDEX.md").write_text("# Мой индекс\n\nМоя шапка.\n", encoding="utf-8")
        self.assertEqual(self.run_cli("index")[0], 0)
        text = (self.store / "INDEX.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# Мой индекс\n\nМоя шапка.\n"))
        self.assertLess(text.index("2026-10-01-new"), text.index("2026-09-01-old"))
        self.assertIn("2026-10-01 · обн. 10-05", text)
        self.assertIn("[o/r#7](https://github.com/o/r/issues/7)", text)
        self.assertIn("| x-skill |", text)
        (self.store / "INDEX.md").write_text(text.replace("Моя шапка.", "Правка шапки."), encoding="utf-8")
        self.run_cli("index")
        self.assertIn("Правка шапки.", (self.store / "INDEX.md").read_text(encoding="utf-8"))

    def test_pipe_in_summary_is_escaped(self):
        self.write_note("2026-09-01-a", summary="a | b")
        self.run_cli("index")
        self.assertIn("a \\| b", (self.store / "INDEX.md").read_text(encoding="utf-8"))

    def test_touch_sets_updated_status_upstream(self):
        self.write_note("2026-09-01-a")
        self.run_cli("index")
        code, _, _ = self.run_cli("touch", "a", "--status", "fixed-upstream",
                                  "--upstream", "https://github.com/o/r/pull/9")
        self.assertEqual(code, 0)
        note = fn.Note(self.store / "notes" / "2026-09-01-a.md")
        self.assertEqual((note.get("updated"), note.status), ("2026-10-08", "fixed-upstream"))
        self.assertEqual(self.run_cli("lint")[0], 0)

    def test_read_only_writes_nothing(self):
        self.write_note("2026-09-01-a")
        self.run_cli("index")
        before = {p: p.stat().st_mtime_ns for p in self.store.rglob("*")}
        for argv in (["index"], ["new", "x-y", "--title", "t"], ["touch", "a"], ["lint"], ["search", "заголовок"]):
            self.run_cli(*argv, "--read-only")
        after = {p: p.stat().st_mtime_ns for p in self.store.rglob("*")}
        self.assertEqual(before, after)
        self.assertEqual(self.run_cli("index", "--read-only")[0], fn.EXIT_ERR)


class LintTest(StoreCase):
    def problems(self):
        return [(lvl, msg) for lvl, _, msg in fn.lint(self.ctx(), fn.load_notes(self.ctx()))]

    def test_clean_store_has_no_problems(self):
        self.write_note("2026-09-01-a")
        self.run_cli("index")
        self.assertEqual(self.problems(), [])
        self.assertEqual(self.run_cli("lint")[0], 0)

    def test_stale_index_is_an_error(self):
        self.write_note("2026-09-01-a")
        self.run_cli("index")
        self.write_note("2026-09-02-b")
        self.assertIn(("error", "индекс устарел — `fieldnotes.py index`"), self.problems())
        self.assertEqual(self.run_cli("lint")[0], fn.EXIT_ERR)

    def test_rules(self):
        cases = [
            (dict(status="done"), "error", "status 'done'"),
            (dict(id="other"), "error", "не совпадает с именем файла"),
            (dict(summary=""), "error", "нет поля 'summary'"),
            (dict(date="08.10.2026"), "error", "date должно быть"),
            (dict(updated="2026-08-01"), "error", "updated раньше date"),
            (dict(status="fixed-upstream"), "error", "fixed-upstream без ссылки"),
            (dict(summary="ключ sk-" + "a" * 30), "error", "похоже на секрет"),
            (dict(summary="<заглушка>"), "warn", "заглушка шаблона"),
            (dict(title="Другой"), "warn", "H1 не совпадает"),
            (dict(status="needs-verification"), "warn", "needs-verification дольше"),
            (dict(body="# Заголовок\n\n## Симптом\n\n## Caveats\nесть\n"), "warn", "пустой раздел «Симптом»"),
            (dict(body="# Заголовок\n\nсм. [x](нет-такого.md)\n"), "warn", "битая ссылка"),
        ]
        for meta, level, needle in cases:
            with self.subTest(needle=needle):
                shutil.rmtree(self.store, ignore_errors=True)
                body = meta.pop("body", None)
                if "title" in meta:
                    body = "# Заголовок\n"
                path = self.write_note("2026-09-01-a", **meta, **({"body": body} if body else {}))
                if meta.get("id"):
                    self.assertTrue(path.exists())
                found = [m for lvl, m in self.problems() if lvl == level and needle in m]
                self.assertTrue(found, self.problems())

    def test_github_actions_braces_are_not_placeholders(self):
        self.write_note("2026-09-01-a", body="# Заголовок\n\n## Симптом\n`${{ github.sha }}`\n")
        self.run_cli("index")
        self.assertEqual(self.problems(), [])


class SearchTest(StoreCase):
    def test_title_beats_body_and_stems_work(self):
        self.write_note("2026-09-01-body", title="Другое", summary="ничего",
                        body="# Другое\n\nгде-то в тексте таймзона\n")
        self.write_note("2026-09-02-title", title="Таймзоны в Git Bash врут", summary="TZ")
        hits = fn.search(fn.load_notes(self.ctx()), ["таймзона"])
        self.assertEqual([n.id for _, n, _ in hits], ["2026-09-02-title", "2026-09-01-body"])

    def test_all_words_must_match_latin_and_cyrillic(self):
        self.write_note("2026-09-01-a", title="codex exec висит на stdin", summary="x")
        self.write_note("2026-09-02-b", title="codex ревью", summary="y")
        hits = fn.search(fn.load_notes(self.ctx()), ["codex", "висит"])
        self.assertEqual([n.id for _, n, _ in hits], ["2026-09-01-a"])
        self.assertEqual(fn.search(fn.load_notes(self.ctx()), ["CODEX"])[0][1].id[:10], "2026-09-01")

    def test_filters_and_json(self):
        self.write_note("2026-09-01-a", title="codex", status="obsolete")
        self.write_note("2026-09-02-b", title="codex", area="ssh")
        code, out, _ = self.run_cli("search", "codex", "--status", "active", "--json")
        self.assertEqual([h["id"] for h in json.loads(out)], ["2026-09-02-b"])
        self.assertEqual(self.run_cli("search", "нетакого")[0], fn.EXIT_NOTFOUND)


class IssueDraftTest(StoreCase):
    def test_mask_paths_secrets_addresses(self):
        text = ("C:\\Users\\anton\\x /c/Users/anton/y C:/Users/anton/z /home/deb/q /Users/mac/w "
                "~/.claude/projects/C--Users-anton-Documents-app/ "
                "10.1.2.3 me@example.com -1001234567890 ghp_" + "a" * 36 + " 123456789:" + "A" * 35 +
                "\n-----BEGIN RSA PRIVATE KEY-----\nMIIEsecret\n-----END RSA PRIVATE KEY-----")
        masked = fn.mask(text)
        for leak in ("anton", "deb", "/Users/mac", "10.1.2.3", "example.com", "1234567890", "ghp_", "AAAA",
                     "MIIEsecret"):
            self.assertNotIn(leak, masked)

    def test_draft_takes_russian_sections(self):
        self.write_note("2026-09-01-a", title="Баг", tool_version="Git 2.53",
                        body="# Баг\n\n## Симптом\nпадает в /home/anton\n\n## Root cause\nмеханизм\n\n"
                             "## Фикс / workaround\n`cmd`\n")
        code, out, _ = self.run_cli("issue-draft", "a")
        self.assertEqual(code, 0)
        self.assertIn("**Version:** Git 2.53", out)
        self.assertIn("падает в ~", out)
        self.assertIn("### Workaround\n`cmd`", out)
        self.assertIn("ЧЕРНОВИК", out)


class MigrateTest(StoreCase):
    def test_legacy_notes_and_index(self):
        src = self.make_legacy()
        code, out, _ = self.run_cli("migrate", "--from", str(src), "--root", str(src))
        self.assertIn("пробный прогон", out)
        self.assertTrue((src / "notes" / "2026-09-11-tz.md").read_text(encoding="utf-8").startswith("# "))
        code, out, _ = self.run_cli("migrate", "--from", str(src), "--root", str(src), "--apply")
        self.assertEqual(code, 0, out)
        tz = fn.Note(src / "notes" / "2026-09-11-tz.md")
        self.assertEqual(tz.errors, [])
        self.assertEqual((tz.status, tz.get("area"), tz.get("updated")), ("active", "windows / git bash", "2026-10-04"))
        self.assertEqual(tz.get("summary"), "`TZ=Asia/Bangkok` даёт UTC, промах 7 часов")
        self.assertNotIn("**Date:**", tz.body)
        self.assertTrue(tz.body.lstrip("\n").startswith("# `TZ=Asia/Bangkok` в Git Bash молча даёт UTC\n\n## Контекст"))
        frame = fn.Note(src / "notes" / "2026-09-12-frame.md")
        self.assertEqual((frame.status, frame.get("candidate_skill"), frame.get("updated")),
                         ("promoted", "`ui-verify`", "2026-09-17"))
        self.assertEqual(frame.get("summary"), "снимок до композитинга `a | b` с пайпом")
        index = (src / "INDEX.md").read_text(encoding="utf-8")
        self.assertIn("Ручная шапка, которая должна пережить пересборку.", index)
        self.assertNotIn("## Индекс", index)
        self.assertEqual(self.run_cli("lint", "--root", str(src))[0], 0)
        code, out, _ = self.run_cli("migrate", "--from", str(src), "--root", str(src), "--apply")
        self.assertIn("уже в новом формате", out)

    def test_status_mapping(self):
        for raw, want in [("fixed locally", "workaround"), ("promoted to skill (`x`)", "promoted"),
                          ("deferred", "active"), ("fixed upstream in 1.2", "fixed-upstream"), ("", "active")]:
            self.assertEqual(fn._map_status(raw), want)

    def test_damaged_frontmatter_is_skipped(self):
        src = self.tmp / "bad"
        (src / "notes").mkdir(parents=True)
        bad = src / "notes" / "2026-01-01-x.md"
        bad.write_text("---\ntitle: x\n  nested: y\n---\nbody\n", encoding="utf-8")
        code, out, _ = self.run_cli("migrate", "--from", str(src), "--root", str(src), "--apply")
        self.assertEqual(code, fn.EXIT_ERR)
        self.assertIn("ПРОПУЩЕНА", out)
        self.assertEqual(bad.read_text(encoding="utf-8"), "---\ntitle: x\n  nested: y\n---\nbody\n")


class Review201Test(StoreCase):
    """Находки ревью Codex для 2.0.1."""

    # 1. блокировка: живого владельца не ломаем; умер — ОС сняла блокировку
    def test_lock_is_not_broken_while_owner_lives_and_released_after_exit(self):
        lock_path = self.tmp / "store" / ".fieldnotes.lock"
        holder = subprocess.Popen(
            [sys.executable, "-c",
             "import sys, time; sys.path.insert(0, sys.argv[1]); import fieldnotes as fn\n"
             "with fn.Lock(sys.argv[2]):\n    print('held', flush=True); time.sleep(4)",
             str(REPO / "scripts"), str(lock_path)],
            stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "held")
            old = os.path.getmtime(lock_path) - 3600
            os.utime(lock_path, (old, old))           # «старый» замок — по возрасту его больше не ломаем
            with self.assertRaises(fn.FieldNotesError):
                with fn.Lock(lock_path, wait=0.5):
                    pass
        finally:
            holder.kill()
            holder.wait()
            holder.stdout.close()
        with fn.Lock(lock_path, wait=2):              # владелец умер — блокировку сняла ОС
            pass

    # 2. migrate не трогает строку **Date:** внутри блока кода
    def test_migrate_keeps_date_line_inside_code_block(self):
        src = self.tmp / "legacy"
        (src / "notes").mkdir(parents=True)
        text = ("# Note\n- **Date:** 2026-09-01 · **Area:** x · **Status:** active\n\n## Reproduction\n"
                "```markdown\n- **Date:** this is required example content\n```\n")
        path = src / "notes" / "2026-09-01-a.md"
        path.write_text(text, encoding="utf-8")
        self.run_cli("migrate", "--from", str(src), "--root", str(src), "--apply")
        note = fn.Note(path)
        self.assertIn("- **Date:** this is required example content", note.body)
        self.assertEqual(note.get("area"), "x")

    def test_migrate_without_header_line_keeps_body_whole(self):
        src = self.tmp / "legacy"
        (src / "notes").mkdir(parents=True)
        text = "# Note\n\nТекст.\n\n```\n- **Date:** пример\n```\n"
        path = src / "notes" / "2026-09-01-a.md"
        path.write_text(text, encoding="utf-8")
        self.run_cli("migrate", "--from", str(src), "--root", str(src), "--apply")
        self.assertEqual(fn.Note(path).body.lstrip("\n"), text)

    # 3. '--- ' с пробелом — frontmatter, битый не переписывается
    def test_opener_with_trailing_space_is_frontmatter_and_damaged_one_is_skipped(self):
        meta, _, _, errors = fn.split_frontmatter("--- \ntitle: x\n---\nbody\n")
        self.assertEqual((meta, errors), ({"title": "x"}, []))
        src = self.tmp / "bad"
        (src / "notes").mkdir(parents=True)
        bad = src / "notes" / "2026-01-01-x.md"
        bad.write_text("--- \ntitle: \"broken\n---\nbody\n", encoding="utf-8")
        code, out, _ = self.run_cli("migrate", "--from", str(src), "--root", str(src), "--apply")
        self.assertEqual(code, fn.EXIT_ERR)
        self.assertEqual(bad.read_text(encoding="utf-8"), "--- \ntitle: \"broken\n---\nbody\n")

    # 4. кавычки: незакрытая — ошибка; экранированный слеш перед кавычкой и комментарий
    def test_quote_parsing(self):
        self.assertTrue(fn.split_frontmatter('---\ntitle: "unfinished\n---\n')[3])
        self.assertTrue(fn.split_frontmatter("---\ntags: [a, \"b\n---\n")[3])
        self.assertTrue(fn.split_frontmatter("---\ntags: [a, b\n---\n")[3])
        meta, _, _, errors = fn.split_frontmatter('---\ncustom: "C:\\\\" # annotation\n---\n')
        self.assertEqual((meta, errors), ({"custom": "C:\\"}, []))
        path = self.write_note("2026-09-01-a")
        path.write_text(path.read_text(encoding="utf-8").replace('title: "Заголовок"', 'title: "Заголовок'),
                        encoding="utf-8")
        self.assertNotEqual(self.run_cli("touch", "a")[0], 0)   # битую заметку touch не пересохраняет

    # 6. имя пользователя с пробелом
    def test_mask_user_names_with_spaces(self):
        for raw in ("C:\\Users\\Anton Vaskov\\project", "/home/Anton Vaskov/project",
                    "/c/Users/Anton Vaskov/project", "/Users/Anton Vaskov/project",
                    "~/.claude/projects/C--Users-Anton-Vaskov-Documents-x/a.jsonl"):
            with self.subTest(raw=raw):
                masked = fn.mask(raw)
                self.assertNotIn("Anton", masked)
                self.assertNotIn("Vaskov", masked)
        self.assertEqual(fn.mask("C:\\Users\\anton is home"), "~ is home")   # текст после пробела не съеден

    # 7. токены: маска и lint видят одно и то же
    def test_tokens_masked_and_linted(self):
        tokens = ["123456789:" + "A" * 34 + "-", "ghr_" + "a" * 36, "glpat-" + "a" * 20,
                  "bearer " + "a" * 30, "AIza" + "b" * 35, "sk_live_" + "c" * 24,
                  "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijklmnop"]
        for tok in tokens:
            with self.subTest(tok=tok[:12]):
                self.assertNotIn(tok, fn.mask("x " + tok + " y"))
                shutil.rmtree(self.store, ignore_errors=True)
                self.write_note("2026-09-01-a", summary="ключ " + tok)
                found = [m for lvl, _, m in fn.lint(self.ctx(), fn.load_notes(self.ctx()))
                         if lvl == "error" and "секрет" in m]
                self.assertTrue(found)

    def test_ordinary_text_is_not_a_secret(self):
        self.write_note("2026-09-01-a", summary="sk-learn и task-ids, Bearer auth описан в RFC 6750, a:b")
        self.run_cli("index")
        self.assertEqual([m for _, _, m in fn.lint(self.ctx(), fn.load_notes(self.ctx()))], [])

    # 8. даты и версия схемы
    def test_strict_dates_and_schema_version(self):
        for meta, needle in ((dict(date="20260101"), "date должно быть"),
                             (dict(updated="2026-W01-1"), "updated должно быть"),
                             (dict(schema_version=999), "schema_version 999")):
            with self.subTest(needle=needle):
                shutil.rmtree(self.store, ignore_errors=True)
                self.write_note("2026-09-01-a", **meta)
                msgs = [m for lvl, _, m in fn.lint(self.ctx(), fn.load_notes(self.ctx())) if lvl == "error"]
                self.assertTrue(any(needle in m for m in msgs), msgs)

    # 9. короткие технические названия
    def test_search_short_technical_terms(self):
        self.write_note("2026-09-01-cpp", title="C++ compiler падает", summary="x")
        self.write_note("2026-09-02-py", title="Python compiler", summary="y")
        self.write_note("2026-09-03-cs", title="C# и R в одном проекте", summary="z")
        notes = fn.load_notes(self.ctx())
        ids = lambda q: [n.id for _, n, _ in fn.search(notes, q)]  # noqa: E731
        self.assertEqual(ids(["C++", "compiler"]), ["2026-09-01-cpp"])
        self.assertEqual(ids(["C#"]), ["2026-09-03-cs"])
        self.assertEqual(ids(["R"]), ["2026-09-03-cs"])
        self.assertEqual(ids(["c++"]), ["2026-09-01-cpp"])

    # 10. root --json
    def test_root_json(self):
        code, out, _ = self.run_cli("root", "--json", "--root", str(self.store))
        self.assertEqual(json.loads(out)["root"], str(self.store))


class MigrateLossesTest(StoreCase):
    """Миграция ничего не теряет молча: всё, что не легло в поля, остаётся, а недоделанное — не успех."""

    INDEX = ("# Мои грабли\n\n| Date | Note | Area | Status | Candidate skill | Summary |\n|---|---|---|---|---|---|\n"
             "| 2026-09-11 | [Баг](notes/2026-09-11-bug.md) | git | active | — | код 0 при ошибке |\n"
             "| 2026-09-12 | [Битая](notes/2026-09-12-broken.md) | npm | active | — | описание только здесь |\n")

    def legacy(self, notes, index=INDEX):
        src = self.tmp / "legacy"
        (src / "notes").mkdir(parents=True)
        (src / "INDEX.md").write_text(index, encoding="utf-8")
        for name, text in notes.items():
            data = text if isinstance(text, bytes) else text.encode("utf-8")
            (src / "notes" / f"{name}.md").write_bytes(data)
        return src

    def migrate(self, src, *extra, root=None):
        return self.run_cli("migrate", "--from", str(src), "--root", str(root or src), *extra)

    def test_unrecognized_metadata_stays_in_the_note(self):
        lines = {
            "хвост у статуса": "- **Date:** 2026-09-11 · **Area:** git · **Status:** workaround · проверено на двух машинах",
            "дефис вместо точки": "- **Date:** 2026-09-11 - **Area:** Windows - **Status:** workaround",
            "лишнее поле": "- **Date:** 2026-09-11 · **Severity:** high · **Area:** git · **Status:** active",
            "незнакомый статус": "- **Date:** 2026-09-11 · **Area:** git · **Status:** ждём релиза",
            "другая дата": "- **Date:** 2026-08-30 · **Area:** git · **Status:** active",
        }
        for name, line in lines.items():
            with self.subTest(name):
                shutil.rmtree(self.tmp / "legacy", ignore_errors=True)
                src = self.legacy({"2026-09-11-bug": f"# Баг\n{line}\n\n## Симптом\nтекст\n"})
                _, dry, _ = self.migrate(src)
                self.assertIn("оставлена в тексте", dry)            # видно ещё в пробном прогоне
                code, out, _ = self.migrate(src, "--apply")
                self.assertEqual(code, 0, out)
                note = fn.Note(src / "notes" / "2026-09-11-bug.md")
                self.assertEqual(note.errors, [])
                self.assertIn(line, note.body)
                self.assertIn("## Симптом\nтекст", note.body)

    def test_recognized_line_is_still_removed(self):
        src = self.make_legacy()
        _, out, _ = self.migrate(src, "--apply")
        self.assertNotIn("оставлена в тексте", out)
        for path in (src / "notes").glob("*.md"):
            self.assertNotIn("**Date:**", path.read_text(encoding="utf-8"))

    def test_old_index_is_kept_when_a_note_is_skipped(self):
        src = self.legacy({"2026-09-11-bug": "# Баг\n- **Date:** 2026-09-11 · **Area:** git · **Status:** active\n",
                           "2026-09-12-broken": '---\ntitle: "не закрыта\n---\nтело\n'})
        code, _, _ = self.migrate(src, "--apply")
        self.assertEqual(code, fn.EXIT_ERR)
        self.assertNotIn("описание только здесь", (src / "INDEX.md").read_text(encoding="utf-8"))
        self.assertEqual((src / "INDEX.old.md").read_text(encoding="utf-8"), self.INDEX)
        self.migrate(src, "--apply")                                 # повтор копию не портит и не плодит
        self.assertEqual((src / "INDEX.old.md").read_text(encoding="utf-8"), self.INDEX)
        self.assertEqual(sorted(p.name for p in src.glob("INDEX*")), ["INDEX.md", "INDEX.old.md"])

    def test_plain_index_command_does_not_drop_handmade_table(self):
        src = self.legacy({"2026-09-11-bug": "# Баг\n- **Date:** 2026-09-11 · **Area:** git · **Status:** active\n"})
        (src / "INDEX.old.md").write_text("чужой файл", encoding="utf-8")
        self.run_cli("index", "--root", str(src))
        self.assertEqual((src / "INDEX.old.md").read_text(encoding="utf-8"), "чужой файл")
        self.assertEqual((src / "INDEX.old-2.md").read_text(encoding="utf-8"), self.INDEX)

    def test_no_copy_of_index_when_nothing_is_lost(self):
        self.write_note("2026-09-01-a")
        self.run_cli("index")                                        # индекса ещё не было
        (self.store / "INDEX.md").write_text("# Моя шапка\n", encoding="utf-8")
        self.run_cli("index")                                        # шапка без таблицы сохраняется целиком
        self.run_cli("index")
        self.assertEqual([p.name for p in self.store.glob("INDEX*")], ["INDEX.md"])

    def test_unfilled_required_fields_are_not_success(self):
        head = "# Баг\n- **Date:** 2026-09-20 · **Area:** git · **Status:** "
        for name, text, needle in (("2026-09-20-nosummary", head + "active\n", "summary"),
                                   ("2026-09-11-bug", head.replace("09-20", "09-11") + "fixed upstream\n", "upstream")):
            with self.subTest(needle):
                shutil.rmtree(self.tmp / "legacy", ignore_errors=True)
                src = self.legacy({name: text})
                for args in ((), ("--apply",), ("--apply",)):        # и повтор не объявляет готовым то, что не готово
                    code, out, _ = self.migrate(src, *args)
                    self.assertEqual(code, fn.EXIT_ERR, out)
                    self.assertIn(needle, out)
                self.assertEqual(self.run_cli("lint", "--root", str(src))[0], fn.EXIT_ERR)

    def test_other_directory_gets_notes_already_in_new_format(self):
        ready = ('---\nschema_version: 1\nid: 2026-09-12-ready\ntitle: "Готовая"\ndate: 2026-09-12\narea: git\n'
                 'status: active\nsummary: "готовая заметка"\nmy_key: "своё"  # пометка\n---\n# Готовая\n')
        src = self.legacy({"2026-09-11-bug": "# Баг\n- **Date:** 2026-09-11 · **Area:** git · **Status:** active\n",
                           "2026-09-12-ready": ready})
        code, out, _ = self.migrate(src, "--apply", root=self.store)
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(p.name for p in (self.store / "notes").glob("*.md")),
                         ["2026-09-11-bug.md", "2026-09-12-ready.md"])
        self.assertEqual((self.store / "notes" / "2026-09-12-ready.md").read_text(encoding="utf-8"), ready)
        self.assertEqual((self.store / "INDEX.old.md").read_text(encoding="utf-8"), self.INDEX)
        self.assertEqual(self.run_cli("lint")[0], 0)
        code, out, _ = self.migrate(src, "--apply", root=self.store)   # повтор после обрыва — не конфликт имён
        self.assertEqual(code, 0, out)
        changed = self.store / "notes" / "2026-09-12-ready.md"
        changed.write_text(ready + "дописано позже\n", encoding="utf-8")
        code, out, _ = self.migrate(src, "--apply", root=self.store)
        self.assertEqual(code, fn.EXIT_ERR, out)
        self.assertIn("дописано позже", changed.read_text(encoding="utf-8"))

    def test_note_not_in_utf8_is_skipped_with_reason(self):
        cp1251 = "# Старая заметка\nтекст\n".encode("cp1251")
        ok = "# Баг\n- **Date:** 2026-09-11 · **Area:** git · **Status:** active\n"
        src = self.legacy({"2026-09-10-old": cp1251, "2026-09-11-bug": ok})
        code, out, _ = self.migrate(src, "--apply")
        self.assertEqual(code, fn.EXIT_ERR)
        self.assertRegex(out, r"2026-09-10-old\.md: ПРОПУЩЕНА.*UTF-8")
        self.assertEqual((src / "notes" / "2026-09-10-old.md").read_bytes(), cp1251)
        self.assertEqual(fn.Note(src / "notes" / "2026-09-11-bug.md").get("summary"), "код 0 при ошибке")
        self.assertIn("2026-09-11-bug", (src / "INDEX.md").read_text(encoding="utf-8"))

    def test_index_not_in_utf8_stops_before_any_write(self):
        ok = "# Баг\n- **Date:** 2026-09-11 · **Area:** git · **Status:** active\n"
        src = self.legacy({"2026-09-11-bug": ok})
        (src / "INDEX.md").write_bytes(self.INDEX.encode("cp1251", "replace"))
        code, _, err = self.migrate(src, "--apply")
        self.assertEqual(code, fn.EXIT_ERR)
        self.assertIn("UTF-8", err)
        self.assertEqual((src / "notes" / "2026-09-11-bug.md").read_text(encoding="utf-8"), ok)


class MaskAndLintGapsTest(StoreCase):
    def lint_messages(self):
        return [m for _, _, m in fn.lint(self.ctx(), fn.load_notes(self.ctx()))]

    def test_common_secrets_are_masked_and_linted(self):
        bot = "123456789:" + "AAb-" * 8 + "xyz"
        cases = {
            f"POST https://api.telegram.org/bot{bot}/sendMessage 200": bot,
            f"https://api.telegram.org/file/bot{bot.replace(':', '%3A')}/a.jpg": bot[10:],
            "curl -H 'Authorization: Basic dXNlcjpodW50ZXIy' https://x": "dXNlcjpodW50ZXIy",
            "//registry.npmjs.org/:_authToken=npm_" + "a1B2" * 9: "a1B2a1B2",
            "mysql --password=hunter2 -u root": "hunter2",
            "PGPASSWORD='two words' psql": "two words",
            "postgres://h/db?user=u&password=hunter2&ssl=1": "hunter2",
            "mysql --password=Tr0ub(4dor -u root": "4dor",
            "connect(password=SecretStr('hunter2'))": "hunter2",
            'password="get(pass)"': "get(pass)",
            # пароль, похожий на вызов функции
            "password=Tr0ub(4dor)": "Tr0ub",
            "mysql '--password=Tr0ub(4dor)' -u root": "Tr0ub",
            "password=horse(battery)": "horse",
            "password=getpass()hunter2": "hunter2",
            "password=Tr0ub(4)dor": "dor",
        }
        for text, secret in cases.items():
            with self.subTest(text[:40]):
                masked = fn.mask(text)
                self.assertNotIn(secret, masked)
                self.assertIn("<redacted>", masked)
                shutil.rmtree(self.store, ignore_errors=True)
                self.write_note("2026-09-01-a", body=f"# Заголовок\n\n```\n{text}\n```\n")
                self.assertTrue([m for m in self.lint_messages() if "секрет" in m])
        self.assertEqual(fn.mask("db?password=hunter2&ssl=1"), "db?password=<redacted>&ssl=1")

    def test_placeholders_are_not_secrets(self):
        text = ("password=$DB_PASS password=\"${PASS}\" password=<пароль> password=*** `password=` password=None "
                "if password == other: password=os.environ['P'] схема Basic auth, npm_config_cache, npm_lifecycle_event "
                "Authorization: Basic <base64> bot123:abc")
        self.write_note("2026-09-01-a", body=f"# Заголовок\n\n{text}\n")
        self.run_cli("index")
        self.assertEqual(self.lint_messages(), [])
        self.assertEqual(fn.mask(text), text)

    def test_a_call_is_code_not_a_password(self):
        for text in ("sign_in(password=getpass())", "sign_in(password=get_password(user))", "password = vault.read(path, key)",
                     "password=getpass.getpass('Пароль: ')", 'password=input("Password: ")', "login({password=getPassword()})",
                     "password=getpass().strip()", "сработал password=getpass(). Дальше"):
            with self.subTest(text):
                shutil.rmtree(self.store, ignore_errors=True)
                self.write_note("2026-09-01-a", body=f"# Заголовок\n\n`{text}`\n")
                self.assertEqual([m for m in self.lint_messages() if "секрет" in m], [])
                self.assertEqual(fn.mask(text), text)

    def test_user_name_mask_does_not_eat_the_sentence(self):
        for text, want in (
                ("лежит в /home/bob а конфиг в etc/nginx", "лежит в ~ а конфиг в etc/nginx"),
                ("из /home/bob скопировал в etc/nginx", "из ~ скопировал в etc/nginx"),
                ("/c/Users/bob и etc/nginx", "~ и etc/nginx"),
                ("C:\\Users\\bob и D:\\data\\x", "~ и D:\\data\\x"),
                ("C:\\Users\\bob потом src/app", "~ потом src/app"),
                ("PATH=/home/bob:/usr/bin", "PATH=~:/usr/bin"),
                ("C:\\\\Users\\\\Anton Vaskov\\\\x", "~\\\\x"),
                ("/Users/Jan van Dam/x", "~/x")):
            with self.subTest(text):
                self.assertEqual(fn.mask(text), want)

    def test_unc_link_is_not_checked_on_the_network(self):
        self.write_note("2026-09-01-a", body="# Заголовок\n\n[лог](\\\\fileserver\\share\\log.txt) "
                                             "[тоже](//fileserver/share/log.txt) [нет](нет-такого.md)\n")
        touched = []

        def exists(path, **_):           # граница с файловой системой: сеть в тесте не трогаем
            touched.append(str(path))
            return False
        with mock.patch.object(Path, "exists", exists):
            messages = [m for m in self.lint_messages() if "битая ссылка" in m]
        self.assertEqual([p for p in touched if "fileserver" in p], [])
        self.assertEqual(messages, ["битая ссылка: нет-такого.md"])

    def test_touch_does_not_create_what_lint_rejects(self):
        path = self.write_note("2026-09-01-a")
        self.run_cli("index")
        before = path.read_bytes(), (self.store / "INDEX.md").read_bytes()
        code, _, err = self.run_cli("touch", "a", "--status", "fixed-upstream")
        self.assertEqual(code, fn.EXIT_ERR)
        self.assertIn("--upstream", err)
        self.assertEqual((path.read_bytes(), (self.store / "INDEX.md").read_bytes()), before)
        self.assertEqual(self.run_cli("lint")[0], 0)
        self.assertEqual(self.run_cli("touch", "a", "--upstream", "https://github.com/o/r/issues/1")[0], 0)
        self.assertEqual(self.run_cli("touch", "a", "--status", "fixed-upstream")[0], 0)   # ссылка уже в заметке
        self.assertEqual(self.run_cli("lint")[0], 0)

    def test_touch_refuses_note_dated_in_the_future(self):
        path = self.write_note("2026-10-20-a")      # сегодня в тестах — 2026-10-08
        self.run_cli("index")
        before = path.read_bytes()
        code, _, err = self.run_cli("touch", "a")
        self.assertEqual(code, fn.EXIT_ERR)
        self.assertIn("date", err)
        self.assertEqual(path.read_bytes(), before)


class SearchArgumentsTest(StoreCase):
    def test_flag_names_are_searchable(self):
        self.write_note("2026-09-01-a", title="git push --force-with-lease молча перезаписал ветку")
        self.write_note("2026-09-02-b", title="другая")
        for argv in (["--force-with-lease"], ["push", "--force-with-lease", "ветку"], ["--", "--force-with-lease"],
                     ["--force-with-lease", "--limit", "5"], ["--status", "active", "--", "--force-with-lease"]):
            with self.subTest(argv):
                code, out, err = self.run_cli("search", *argv, "--json") if "--" not in argv \
                    else self.run_cli("search", "--json", *argv)
                self.assertEqual(code, 0, err)
                self.assertEqual([h["id"] for h in json.loads(out)], ["2026-09-01-a"])
        code, out, _ = self.run_cli("search", "--dry-run", "push")      # слово-флаг не выбрасывается молча
        self.assertEqual(code, fn.EXIT_NOTFOUND, out)

    def test_typo_in_flag_of_other_commands_is_still_an_error(self):
        self.write_note("2026-09-01-a")
        for argv in (["touch", "a", "--statsu", "active"], ["search"], ["lint", "x"]):
            with self.subTest(argv), self.assertRaises(SystemExit):
                self.run_cli(*argv)

    def test_missing_store_is_not_reported_as_no_matches(self):
        for extra in ([], ["--json"]):
            code, out, err = self.run_cli("search", "codex", *extra)
            self.assertEqual(code, fn.EXIT_NOTFOUND)
            self.assertIn("хранилища нет", err)
            self.assertEqual(out, "")


@unittest.skipUnless(shutil.which("sh"), "нужен sh (Git Bash, Linux, macOS)")
class ShellWrapperTest(unittest.TestCase):
    """fn.sh: флаги, режим без Python, буквальный grep."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fn-sh-"))
        self.root = self.tmp / "store"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def sh(self, *argv, no_python=False, **extra_env):
        env = {**os.environ, "PYTHONUTF8": "1"}
        env.pop("FIELD_NOTES_DIR", None)
        env.update(extra_env)
        if no_python:
            env["FIELD_NOTES_NO_PYTHON"] = "1"
        r = subprocess.run(["sh", str(REPO / "scripts" / "fn.sh"), *argv], capture_output=True,
                           encoding="utf-8", errors="replace", env=env)
        return r.returncode, r.stdout, r.stderr

    def root_arg(self):
        return ["--root", self.root.as_posix()]

    def test_root_honours_root_and_json(self):
        code, out, _ = self.sh("root", *self.root_arg(), "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {"root": self.root.as_posix(), "exists": False})

    def test_fallback_respects_read_only_and_never_overwrites(self):
        code, _, err = self.sh("init", *self.root_arg(), "--read-only", no_python=True)
        self.assertEqual(code, 1)
        self.assertFalse(self.root.exists())
        code, out, _ = self.sh("new", "demo", *self.root_arg(), no_python=True)
        self.assertEqual(code, 0, out)
        path = Path(next((self.root / "notes").glob("*-demo.md")))
        path.write_text("мой текст", encoding="utf-8")
        code, _, _ = self.sh("new", "demo", *self.root_arg(), no_python=True)
        self.assertEqual(code, 3)
        self.assertEqual(path.read_text(encoding="utf-8"), "мой текст")
        self.assertEqual(self.sh("new", "Bad/slug", *self.root_arg(), no_python=True)[0], 2)

    def test_grep_is_literal_and_reports_no_match(self):
        (self.root / "notes").mkdir(parents=True)
        (self.root / "INDEX.md").write_text("# i\n", encoding="utf-8")
        (self.root / "notes" / "2026-01-01-a.md").write_text("plain x\nbracket [x]\nкириллица\n",
                                                               encoding="utf-8")
        code, out, _ = self.sh("grep", "[x]", *self.root_arg())
        self.assertEqual(code, 0)
        self.assertIn("bracket [x]", out)
        self.assertNotIn("plain x", out)
        self.assertEqual(self.sh("grep", "[", *self.root_arg())[0], 0)
        self.assertEqual(self.sh("grep", "a.b", *self.root_arg())[0], 1)
        self.assertEqual(self.sh("grep", "нет-такого", *self.root_arg())[0], 1)

    def test_grep_finds_strings_starting_with_dash(self):
        (self.root / "notes").mkdir(parents=True)
        (self.root / "INDEX.md").write_text("# i\n", encoding="utf-8")
        (self.root / "notes" / "2026-01-01-a.md").write_text("tool --dry-run стирает\nформат --json\n",
                                                               encoding="utf-8")
        for argv in (["--dry-run", *self.root_arg()], [*self.root_arg(), "--dry-run"],
                     [*self.root_arg(), "--", "--dry-run"]):
            with self.subTest(argv):
                code, out, err = self.sh("grep", *argv)
                self.assertEqual(code, 0, err)
                self.assertIn("tool --dry-run", out)
                self.assertNotIn("--json", out)
        code, out, _ = self.sh("grep", *self.root_arg(), "--", "--json")     # имя собственного флага
        self.assertEqual(code, 0)
        self.assertIn("формат --json", out)
        self.assertEqual(self.sh("grep", "--no-such", *self.root_arg())[0], 1)
        self.assertEqual(self.sh("grep", *self.root_arg())[0], 2)

    def test_grep_without_index(self):
        (self.root / "notes").mkdir(parents=True)
        (self.root / "notes" / "2026-01-01-a.md").write_text("нашлось\n", encoding="utf-8")
        code, out, err = self.sh("grep", "нашлось", *self.root_arg())
        self.assertEqual((code, err), (0, ""))
        self.assertIn("2026-01-01-a.md", out)
        self.assertEqual(self.sh("grep", "другое", *self.root_arg())[0], 1)
        shutil.rmtree(self.root)
        code, _, err = self.sh("grep", "нашлось", *self.root_arg())
        self.assertEqual(code, 4)
        self.assertIn("хранилища нет", err)

    def test_same_store_when_home_and_userprofile_differ(self):
        """Что записал new (Python), то находит grep (sh); fieldnotes.py напрямую — то же хранилище."""
        homes = {name: self.tmp / name for name in ("HOME", "USERPROFILE")}
        for path in homes.values():
            path.mkdir()
        env = {name: str(path) for name, path in homes.items()}
        code, _, err = self.sh("new", "two-homes", "--title", "Заметка-маяк", **env)
        self.assertEqual(code, 0, err)
        code, out, err = self.sh("grep", "Заметка-маяк", **env)
        self.assertEqual(code, 0, err)
        self.assertIn("two-homes.md", out)
        direct = subprocess.run([sys.executable, str(REPO / "scripts" / "fieldnotes.py"), "root", "--json"],
                                capture_output=True, encoding="utf-8",
                                env={k: v for k, v in {**os.environ, **env}.items() if k != "FIELD_NOTES_DIR"})
        self.assertTrue(json.loads(direct.stdout)["exists"])
        code, out, _ = self.sh("root", "--json", **env)
        self.assertTrue(json.loads(out)["exists"], out)
        # `~` в FIELD_NOTES_DIR раскрывают обе половины
        self.assertEqual(self.sh("new", "tilde", FIELD_NOTES_DIR="~/my-notes", **env)[0], 0)
        self.assertEqual(self.sh("grep", "tilde", FIELD_NOTES_DIR="~/my-notes", **env)[0], 0)

    def test_python_path_with_spaces(self):
        """Интерпретатор в «Program Files»: обёртка запускает его, а не первый попавшийся."""
        folder = self.tmp / "Program Files"
        folder.mkdir()
        launcher = folder / "python"
        mark = self.tmp / "used"
        launcher.write_bytes(f'#!/bin/sh\necho used >> "{mark.as_posix()}"\n'
                             f'exec "{Path(sys.executable).as_posix()}" "$@"\n'.encode())
        launcher.chmod(0o755)
        code, _, err = self.sh("init", *self.root_arg(), FIELD_NOTES_PYTHON=launcher.as_posix())
        self.assertEqual(code, 0, err)
        self.assertEqual(mark.read_text(encoding="utf-8").split(), ["used", "used"])   # проба и сама команда

    def test_python_command_with_arguments_still_works(self):
        command = "py -3" if os.name == "nt" else "env python3"
        code, _, err = self.sh("init", *self.root_arg(), FIELD_NOTES_PYTHON=command)
        self.assertEqual(code, 0, err)
        self.assertIn("fieldnotes:index", (self.root / "INDEX.md").read_text(encoding="utf-8"))

    def test_fallback_init_reports_failed_index_write(self):
        (self.root / "INDEX.md").mkdir(parents=True)      # записать файл нельзя
        code, _, err = self.sh("init", *self.root_arg(), no_python=True)
        self.assertNotEqual(code, 0)
        self.assertIn("INDEX.md", err)


class RootTest(unittest.TestCase):
    def test_git_bash_path_is_converted_on_windows(self):
        if os.name == "nt":
            self.assertEqual(fn._native("/c/Users/x"), "C:/Users/x")
        self.assertEqual(fn._native("relative/path"), "relative/path")


class EvalsFileTest(unittest.TestCase):
    def test_evals_shape(self):
        data = json.loads((REPO / "evals" / "evals.json").read_text(encoding="utf-8"))
        pos = [e for e in data["triggers"] if e["should_trigger"]]
        neg = [e for e in data["triggers"] if not e["should_trigger"]]
        self.assertGreaterEqual(len(pos), 12)
        self.assertGreaterEqual(len(neg), 8)

    def test_description_starts_with_triggers(self):
        text = (REPO / "SKILL.md").read_text(encoding="utf-8")
        meta, _, _, errors = fn.split_frontmatter(text)
        self.assertEqual(errors, [])
        self.assertIn("запиши грабли", meta["description"][:250])
        self.assertLessEqual(len(meta["description"]), 1024)


if __name__ == "__main__":
    unittest.main()
