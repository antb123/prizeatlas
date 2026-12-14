# PrizeAtlas Architecture Cleanup Spec (80/20)

## Goal

Cut maintenance drag in **3 behavior-preserving commits** without changing the core stack (read-only `datasets/awards.sqlite3`, static Jinja/Pillow build, inline `uv` deps, zero runtime server).

Baseline: 198 passing tests (`unittest discover tests`), 37 `ruff` errors, 5,036-line `website/build.py`.

---

## Prerequisites

0. **Commit current WIP first** (`award_extra_affiliations.tsv` / `load_extra_affiliations.py` deletions, `scripts/add_winner.py`, modified/untracked docs) so cleanup commits stay isolated.
0.5. **Verify build determinism:** Snapshot `datasets/website/dist/` to `/tmp/dist-prior`, run `build.py` twice on unchanged code on the same UTC day (resetting `dist/` from `/tmp/dist-prior` before each run), and confirm `diff -r` is empty. *(Needed because `build.py:4651` stamps today's UTC date and `:4222-4237` reads prior `dist/` for sitemap `lastmod`.)*

---

## Commit 1 — Prune Dead Code & Restore Green Lint (`ruff` = 0)

- **Delete 11 retired scripts** in `datasets/scripts/` (1,222 LOC, all unimported, preserved in git history):
  `extract_names.py`, `extract_bt.py`, `merge_batches.py`, `merge_bt.py`, `split_bt.py`, `audit_deep.py`, `enrich_fields.py`, `enrich_breakthrough.py`, `enrich_crafoord.py`, `fill_max_planck_motivations.py`, `fix_shaw_categories.py`, plus untracked `scripts/normalize_affiliations.py.20260729-080656.bak`.
- **Delete disposable prototype & unused template:** `datasets/map-mvp/` (3 files, 4.7 MB) and `datasets/website/templates/country_views.html`.
- **Clean git tracking & `.gitignore`:** `git rm --cached datasets/old/*.csv` (keeps local archive, stops tracking files under gitignored `/old/`); remove dead `/map-mvp/dist/` (`:15`) and `/website/.dist-backup-*/` (`:14`) from `datasets/.gitignore`.
- **Remove CSV mode from `datasets/scripts/enrich.py`** (`:495-550`, `:611-629`, `write_csv`, `resolve_award_qids`, `.enrich-cache.json`): allow `--dry-run` with `--db` instead, and update `datasets/tests/test_enrich_json.py:64-92` to test `--db --dry-run`. *(Clears `C901` at `:493` and `SIM115` at `:544`, `:612`.)*
- **Fix all 16 remaining `ruff` errors:**
  - Remove non-executable `#!/usr/bin/env python3` shebangs (`EXE001`) from `scripts/check_nominatim_affiliations.py:1`, `enrich.py:1`, `enrich_affiliations.py:1`, `enrich_application_urls.py:1`, `lookup_city_populations.py:1`, `lookup_coordinates.py:1`, `lookup_nominatim.py:1`, `reverse_nominatim.py:1`.
  - Fix `scripts/build_blog.py:31` (`E501`), `:161` (`DTZ007`); `scripts/lookup_nominatim.py:34` (`TRY004`); `scripts/reverse_nominatim.py:54` (`TRY004`); `tests/test_check_nominatim_affiliations.py:63-64` (`B006`, `SIM115`); `tests/test_lookup_coordinates.py:68`, `:85` (`SIM117`).
- **Update docs in same commit:**
  - `AGENTS.md`: drop retired CSV tool notes, note historical CSVs live in git history, keep a 1-line `import_sqlite.py` warning.
  - `datasets/docs/new_laureate_runbook_20261006.md`: remove obsolete `award_extra_affiliations.tsv` steps at `:175-177`, `:224`, `:245`, `:271`.

**Gate:** `uv run ruff check .` exits 0; all 198 unit tests pass.

---

## Commit 2 — Safe Builds & Unified Blog/Calendar

- **Cleanup & progress in `datasets/website/build.py`:**
  - Sweep stale `website_dir.glob(".dist-staging-*")` directories at the start of `build_site()` (`:4923-4972`).
  - Catch `SIGTERM` and `SIGHUP` to raise `SystemExit(128 + signum)` so `finally: shutil.rmtree(staging)` cleans up (restore prior handlers in `finally`).
  - Add `--progress` (`parse_args`, `:5001-5008`): during the `ThreadPoolExecutor` render loop (`:4942-4955`) when `sys.stderr.isatty()`, write `\rbuilding %3d%%  %5d/%-5d pages` to stderr and clear (`\r\033[K`) before returning so stdout logs never collide.
- **Simplify `start.sh` (`:25-58`) and `startdev.sh` (`:45-82`):** remove backgrounding, temp logs, `trap … kill`, and the staging polling loop; run `uv run website/build.py --base-url ... --progress` directly. Keep `startdev.sh`'s `--en-only`, port check, stats block, and `http.server`.
- **Render blog & calendar inside `build_site()`:**
  - Add the 2-line `sys.path` guard at the top of `website/build.py` (`if __package__ in (None, ""): sys.path.insert(0, str(Path(__file__).resolve().parent.parent))`).
  - Move rendering from `scripts/build_blog.py` and `scripts/build_calendar.py` into `datasets/website/blog_render.py` and `datasets/website/calendar_render.py`, accepting `(source_dir, output_dir, base_url)`. Replace `Linter.fail`'s `SystemExit` (`:56-57`, `:156-163`) with `BlogLintError(ValueError)` wrapped in `BuildFailure` by `build.py`. Keep `scripts/build_blog.py` as a thin `--check` lint CLI and delete `scripts/build_calendar.py`.
  - Update `write_calendar()` (`:4311-4315`) and `write_blog()` (`:4318-4324`) to render directly into `staging/` with `normalized_base_url`.
  - `git rm` committed generated HTML (`website/blog/index.html`, `website/blog/2026-science-laureates-by-country/index.html`, `website/calendar/2026/index.html`, `website/calendar/2027/index.html`), keeping source files (`posts/*.html`, `events.toml`, `*.css`).
  - Update tests (`tests/test_build_blog.py:29-32`, `tests/test_build_website.py:59-66`) and docs (`AGENTS.md`, `datasets/docs/website_blog_20261108.md`).

**Gate:** `ruff` = 0; 198 tests pass; `SIGTERM` leaves zero `.dist-staging-*` dirs; built with `https://prizeatlas.org/`, `dist/blog/` and `dist/awards/calendar/` are byte-identical before and after.

---

## Commit 3 — Split `datasets/website/build.py` (5,036L) into 5 Modules + Thin `build.py`

Keep `uv run website/build.py` and `build.py.lock` unchanged (no `pyproject.toml`, no `website/__init__.py`).

**Strict one-way import order (AST-verified zero cycles):**
`models` → `data` → `pages` → `locales` → `emit` → `build`

| Module | Source Ranges (`datasets/website/build.py`) | Responsibility |
| --- | --- | --- |
| `website/models.py` (~608L) | `L43-89`, `L91-92`, `L94-659`, `L673-687`, `L936-959`, `L1616-1645`, `L3890-3891`, `L4658-4680` | Leaf (0 internal imports): constants, 20 dataclasses, `BuildFailure`, URL/format/share-path helpers |
| `website/data.py` (~920L) | `L962-1372`, `L1484-1602`, `L1941-2408` | `read_database`, loaders, domain planners, `explorer`/`map`/`nearby` payloads |
| `website/pages.py` (~1,411L) | `L90`, `L93`, `L1605-1613`, `L1648-1816`, `L2411-3718` | `layout_prize`, all `plan_*_page(s)`, `create_site_plan`, `AWARD_FACTS`, facts, `_laureate_schema` |
| `website/locales.py` (~797L) | `L662-670`, `L690-933`, `L1375-1481`, `L3721-3887`, `L3894-4211` | Catalogue loading/validation, localized payloads/routes/metadata, `create_multilingual_site_plan` |
| `website/emit.py` (~740L) | `L1819-1938`, `L4214-4655`, `L4683-4920` | JSON-LD, Jinja rendering, PIL share images, sitemaps, `llms.txt`, robots, CSV, redirects, `_promote` |
| `website/build.py` (~140L) | `L1-42`, `L4923-5036` + re-exports | PEP 723 header, signals/progress, `build_site`, `build_home_page`, CLI `main`, test re-exports |

**Test updates (`datasets/tests/test_build_website.py`, keep as one file, zero assertion changes):**
Update only the 4 constant patches that move to `website/pages.py`: `AWARD_FACTS` (`:69`), `ITEM_LIST_CAP` (`:1762`, `:1840`), `PEOPLE_PER_PAGE` (`:2064`) → `pages.*`. The other 8 patches (`_render_job`, `build_site`, `ThreadPoolExecutor`, `shutil.rmtree`) stay unchanged in `build.py`.

**Gate:** Same-UTC-day build from `/tmp/dist-prior` before vs. after has empty `diff -r`; `ruff` = 0; all 198 tests pass.

---

## Explicitly Out of Scope (Not 80/20)

- Extracting `scripts/_common.py` (saves ~45 lines across 2 rarely touched crosswalk scripts at the cost of `sys.path` boilerplate).
- Moving 20 historical docs between `docs/`, `docs/specs/`, and `docs/research/`.
- Adding `check.sh`, `pyproject.toml`, SQLite schema migrations, `README.md` branding edits, or SEO/data fixes.
