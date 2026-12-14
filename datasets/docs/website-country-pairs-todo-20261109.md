## Implementation contract — revised 20261117

Implements `docs/website-country-pairs-20261109.md`: affiliation-country codes at award time, shown as `Name (US)`.
Prototype on the English front page first; widen to other pages or languages only after layout sign-off.
No database writes, ranking changes or deployment. Preserve unrelated uncommitted changes (map popups, root `awards.sqlite3`).

## Done

- [x] T1 — `COUNTRY_CODES` (81 names, ISO-checked) and `award_country()` in `website/build.py:396–431`; organizations and
      unknown/unmapped countries yield no label → `test_award_country_codes_dedupe_sort_and_drop_unknowns`.
- [x] T2a — Front page: `Name (US)` beside the name, non-wrapping note (`index.html:52–55`, `style.css:722`) → served and
      screenshotted at 1280px; every recent-award row fits.
- [x] T2b — Shared partial `_award_country.html` with `label` and `legend` macros, registered in `TEMPLATES` → escaping and empty-legend test.
- [x] T3 — `award_country.summary/.legend/.explanation` in all four catalogues → `test_missing_award_country_copy_fails_the_build`.
- [x] Rename from `country_pair` / `pair.*` to `award_country` / `award_country.*`.

## Waiting on decisions

- [ ] D1 — Confirm front-page layout as served.
- [ ] D2 — Keep or drop the collapsed "Country codes" legend. If dropped: remove `legend` macro, its calls, `.award-country-legend`
      CSS, and the `award_country.summary` / `.legend` keys; update the full-build test.
- [ ] D3 — Award, person, year pages: restyle to name-side `(US)` or remove. Files: `winner.html:15–20`, `person.html:28,34`,
      `year.html:15`, and their assertions in `test_award_pages_show_affiliation_country_codes`.
- [ ] D4 — Review es/fr/ja copy after D1–D3.

## Verify before commit

- [ ] Full suite: `uv run --with pytest --with pillow --with jinja2 python -m pytest tests/test_build_website.py -q` → all pass.
- [ ] `uv run ruff check website/build.py tests/test_build_website.py` → clean.
- [ ] Full build, then serve `website/dist` and check the front page at 360px and 1280px.
- [ ] `git diff --check`; changed files limited to those listed in the spec. Commit only when asked.
