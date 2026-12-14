## Status — revised 20261117

**Code rolled back 20261117.** Nothing below is in the working tree; this spec is under review before a fresh start.
Since the revision: the "Country codes" disclosure was dropped (it read badly), and the award page carries no code because its
"Affiliated at time of winning" section already shows the country. File and line references below describe the rolled-back attempt.

The birth→affiliation pair (`RU→US`) from the 20261109 draft was built, reviewed on the served front page and cut back.
Award entries now show only the **affiliation country at award time**, as ISO codes beside the recipient's name:

```
Recently awarded
Francis Halzen (US)        [Physics] Nobel Prize, 2026
Georg Nagel (DE)           [Biology] Nobel Prize, 2026
Hong Wang (FR)             [Math]    Fields Medal, 2026
Shinya Yamanaka (JP,US)    ...       (two affiliation countries)
▸ Country codes
```

The front-page layout above is the prototype under review. Award, person and year pages carry the earlier placement and are
**not confirmed** (see Open decisions). The filename keeps "country-pairs" because `docs/growth_goals_20261110.md` links to it.

## Goals

Award entries MUST show where the recipient was working when they won, compactly and without noise. Readers MUST be able to get
the full country names without decoding the codes. Less is more: show a code only when it is known.

## Decisions taken (20261117)

| Draft (20261109) | Now | Why |
| --- | --- | --- |
| `RU→US` birth → affiliation | `US` affiliation only | The pair was too much on a list row. |
| `US→US` for same-country | n/a — birth is not shown | Same-country pairs added nothing. |
| `?` for unknown or unmapped | Omitted; no known code → no label | `?` carries no information. |
| Label after the subject badge | Front page: `Name (US)` beside the name | The code ran into the prize name ("DE Nobel Prize"). |
| Identifiers `country_pair`, `pair.*` | `award_country`, `award_country.*` | No longer a pair. |

## Display contract

- Text: uppercase ISO 3166-1 alpha-2 codes, comma-joined, no spaces, sorted by code: `US`, `GB,US`.
- Front page (`Recently awarded`): `<a>Name</a> (US)` in a non-wrapping note beside the name; the right side stays subject + prize, year.
- Muted, 0.75rem, normal weight, no border, no flags, no JavaScript, no new links.
- Each label has a native `title` and an equal accessible name: "Affiliated in United Kingdom, United States at award time."
- Organizations never get a label. Aggregate lists (most decorated, top women, people/country directories) are unchanged.
- One collapsed native `<details>` per populated section ("Country codes") lists each entry's code and full names; omitted when empty.
  Whether to keep it is an open decision.

## Country resolution

`COUNTRY_CODES` in `website/build.py` maps every dataset country name to its ISO code (81 names, cross-checked against the ISO list
via pycountry on 20261117; reference URL in the comment). `United Kingdom` is `GB`. Unmapped or blank countries are dropped, never
guessed. `award_country(record)` reads all of `record.affiliations`, trims, deduplicates and sorts; it returns `None` for
organizations or when no affiliation country has a code.

```
record.affiliations ──► {country names} ∩ COUNTRY_CODES ──► sort by code ──► "GB,US"  ──► (GB,US)
                              │ empty / Organization
                              └──────────────────────────► None ──► no label
```

## Files

Paths relative to `datasets/`, line numbers as of 20261117 (uncommitted).

| File:line | Content |
| --- | --- |
| `website/build.py:66` | `_award_country.html` registered in `TEMPLATES` |
| `website/build.py:396–431` | `COUNTRY_CODES`, `AwardCountry`, `award_country()`, `award_country_explanation()` |
| `website/build.py:821` | `award_country.explanation` added to required UI keys (built in Python, not found by template scan) |
| `website/build.py:4519` | Jinja global `award_country` |
| `website/build.py:4715` | Render context `award_country_explanation` |
| `website/templates/_award_country.html` (new) | Macros `label(record)` and `legend(records)` |
| `website/templates/index.html:2,52–55,63` | Import; name-side `(code)` note; section legend |
| `website/templates/winner.html:2,15–20` | Unconfirmed: code after subject badge; legend |
| `website/templates/person.html:2,28,34` | Unconfirmed: code after subject badge per award; legend |
| `website/templates/year.html:2,15,25–27` | Unconfirmed: code after each recipient name; legend |
| `website/static/style.css:712–740` | `.award-country`, `.award-country-note` (nowrap), `.award-country-legend` |
| `website/i18n/{en,es,fr,ja}.toml` `[ui]` | `award_country.summary`, `.legend`, `.explanation` — added ahead of layout sign-off |
| `tests/test_build_website.py:3198–3307` | Four tests: codes/dedupe/unknowns; escaping and empty legend; full four-locale build; missing-key failure |

Unrelated uncommitted map-popup changes in `website/build.py` and `website/templates/map.html` are not part of this work.

## Open decisions

1. **Front page** — confirm the `Name (US)` layout as served.
2. **Legend** — keep the collapsed "Country codes" disclosure, or drop it now that each code has a hover title?
3. **Other surfaces** — award, person and year pages: restyle to the name-side `(US)` form, or remove and keep the front page only?
4. **Languages** — es/fr/ja copy exists; review only after 1–3 are settled.

## Verification

Run from `datasets/`:

- `uv run --with pytest --with pillow --with jinja2 python -m pytest tests/test_build_website.py -q`
- `uv run ruff check website/build.py tests/test_build_website.py`
- `uv run website/build.py --base-url https://example.org/awards/` (full build; `--home-only` does not copy `static/style.css`)
- Serve: `cd website/dist && python3 -m http.server 8000 --bind 127.0.0.1`; inspect the front page at 1280px and 360px.

Last run (20261117): the four award-country tests pass and ruff is clean; the full suite (64) was last run before the
affiliation-only change. Database hash unchanged across full and home-only builds.
