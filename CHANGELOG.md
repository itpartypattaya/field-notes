# Changelog

## Unreleased

Fixes from three independent code reviews.

- **Installers never delete a real folder**, not even with `--force` / `-Force`: only a symlink or
  junction is replaced. A clone that already lives in an agent's skill folder is reported as in place
  and the other agent is linked to it. The exit code is non-zero when an agent was not linked or the
  store index was not created.
- **`install.ps1`** is saved in UTF-8 with BOM and runs in the stock Windows PowerShell 5.1.
- **`install.sh` in Git Bash** creates a junction. Before, `ln -s` silently copied the repository, so
  `git pull` did not reach the agents. If you installed that way, the skill folders hold plain copies:
  remove them and run the installer again.
- **`migrate`** loses nothing silently: metadata that does not fit the new fields stays in the note;
  the hand-kept index is saved as `INDEX.old.md` (also when plain `index` replaces it); notes that
  already have frontmatter are copied when `--from` is another directory; a note that is not UTF-8 is
  skipped with a reason; skipped notes and unfilled required fields give exit code 1.
- **Masking and `lint`**: Telegram bot tokens inside Bot API URLs, `npm_…`, `Authorization: Basic`,
  `password=…`. A user name with spaces no longer swallows the words after the path. `lint` may report
  secrets in old notes that it did not see before. A function call (`password=getpass()`) is not a
  password; a string passed to one (`password=SecretStr("…")`) is.
- **`lint`** does not check UNC links (`\\server\share`): the check could reach the network.
- **`touch`** refuses `fixed-upstream` without an `upstream` link and a note dated in the future.
- **`grep` and `search`** accept strings that start with a dash (`--dry-run`) and the `--` separator.
  `grep` works without `INDEX.md`; `search` without a store says so instead of "no matches".
- **`fn.sh`** picks the same store as `fieldnotes.py` when `HOME` and `USERPROFILE` differ on Windows
  (`USERPROFILE` wins) and expands `~/` in `$FIELD_NOTES_DIR`; `$FIELD_NOTES_PYTHON` may contain
  spaces; without Python, `init` reports a failed write of the index.
- Docs: `--json` is listed only for the commands that have it; how Codex on Windows runs the skill when
  `sh` is not on PATH.
- Tests: 37 → 83, including both installers in Git Bash, PowerShell 5.1 and PowerShell 7.

## 2.0.1 — 2026-10-08

Fixes from a full code review (Codex CLI, gpt-6.1-sol).

- **Store lock** is now an OS file lock (`fcntl.flock` / `msvcrt.locking`): the OS releases it when
  the owner exits, so a lock held by a live process is never broken by age.
- **`migrate`** removes the legacy `**Date:** · **Area:** · **Status:**` line only right after the
  first `# Title`; the same line inside a code block or elsewhere in the body is kept.
  A file whose first line is `---` followed by spaces is treated as frontmatter and, if damaged, skipped.
- **Frontmatter parser** reports unclosed quotes and lists instead of accepting them; backslash
  escapes before a closing quote are handled (`"C:\\" # comment`).
- **Masking** in `issue-draft`: user names with spaces (`C:\Users\First Last\…`, `/home/First Last/…`)
  and whole Claude project slugs (`C--Users-<name>-…`) are masked.
- **Secret patterns** (shared by `issue-draft` and `lint`): Telegram bot tokens ending in `-`,
  `ghr_`/all `gh*_` tokens, GitLab `glpat-` and friends, lower-case `bearer`, Google API keys,
  Stripe `sk_live_`/`rk_live_`, JWTs.
- **`lint`**: dates must be exactly `YYYY-MM-DD` (Python 3.11+ `fromisoformat` also accepts
  `20260101` and week dates); unsupported `schema_version` is an error.
- **`search`**: short and technical terms (`C++`, `C#`, `R`, `Go`) are matched as whole words and no
  longer dropped from the query.
- **`fn.sh`**: `grep` searches the literal string (special characters escaped) and tells "no matches"
  (exit 1) from a search error (exit 2); `--root`, `--read-only` and `--json` are honoured by the shell
  commands too; without Python `init`/`new` refuse `--read-only`, validate the slug and never
  overwrite a note created in parallel. `root --json` prints JSON in both the shell and Python paths.
- Tests: 23 → 37, including a live two-process lock test and shell-wrapper tests.

## 2.0.0 — 2026-10-08

- `scripts/fieldnotes.py`: notes with flat frontmatter, `INDEX.md` generated under a store lock,
  `lint`, ranked `search`, `touch`, `issue-draft` with masking, `migrate` from 1.x.
- Statuses `workaround`, `needs-verification`, `fixed-upstream`, `obsolete`, `promoted`; `upstream`
  and `tool_version` fields.
- `fn.sh` became a wrapper with Python discovery and a reduced fallback mode.
- Trigger phrases first in the description; `evals/evals.json`; README in English and Russian.
