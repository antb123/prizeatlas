# SPDX-License-Identifier: GPL-2.0-or-later
from __future__ import annotations

import csv
import json
import re
import shutil
import sqlite3
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit
from xml.etree import ElementTree

import tomllib
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import fetch_wikidata_labels as label_tool
from scripts import translate_catalogue as translation_tool
from website import build
from website import pages as website_pages

# Both affiliation stores spell the six columns the same way: the flat columns are position 1, the table is 2+.
AFFILIATION_COLUMNS = (
    "affiliation_name",
    "affiliation_sub_name",
    "affiliation_city",
    "affiliation_country",
    "affiliation_coordinates",
    "affiliation_wikidata_qid",
)


def award(extras: tuple[dict[str, str], ...] = (), **values: str) -> build.AwardRecord:
    """One record composed the way `read_database` composes it: the flat values are position 1, `extras` follow."""
    rows = (values, *extras)
    return build.AwardRecord(
        *(values.get(column, "Physics" if column == "high_school_subject" else "") for column in build.AWARD_COLUMNS),
        affiliations=tuple(
            build.AwardAffiliation(position, *(row.get(column, "") for column in AFFILIATION_COLUMNS))
            for position, row in enumerate(rows, start=1)
            if any(row.get(column, "") for column in AFFILIATION_COLUMNS)
        ),
    )


class WebsiteBuildTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary.name)
        self.website = self.directory / "website"
        shutil.copytree(Path(build.__file__).parent / "templates", self.website / "templates")
        shutil.copytree(Path(build.__file__).parent / "static", self.website / "static")
        shutil.copytree(Path(build.__file__).parent / "i18n", self.website / "i18n")
        shutil.copytree(Path(build.__file__).parent / "calendar", self.website / "calendar")
        # A minimal source blog, so sitemap counts do not move with every published post.
        blog = self.website / "blog"
        (blog / "posts").mkdir(parents=True)
        shutil.copyfile(Path(build.__file__).parent / "blog" / "blog.css", blog / "blog.css")
        (blog / "posts" / "20261110-fixture.html").write_text('<h1>Fixture</h1>\n<p class="lede">Fixture.</p>\n')
        # Award cards require facts for every prize; fixture prizes have no real laureates, so they name no notable winners.
        slugs = ("alpha-prize", "fields-medal", "first-prize", "japan-prize", "nobel-prize", "second-prize", "test-prize", "turing-award", "wolf-prize", "zeta-prize")
        facts = mock.patch.object(website_pages, "AWARD_FACTS", {slug: (1900, (), ()) for slug in slugs})
        facts.start()
        self.addCleanup(facts.stop)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def create_database(
        self,
        rankings: list[tuple[str, str, str, str, int]],
        records: list[dict[str, str]],
        extras: dict[str, list[dict[str, str]]] | None = None,
        profiles: list[tuple[str, str]] | None = None,
    ) -> Path:
        database = self.directory / "awards.sqlite3"
        columns = ", ".join(f'"{column}" TEXT' for column in build.AWARD_COLUMNS)
        placeholders = ", ".join("?" for _ in build.AWARD_COLUMNS)
        with sqlite3.connect(database) as connection:
            connection.execute(f"CREATE TABLE awards ({columns}) STRICT")
            connection.execute(
                """
                CREATE TABLE award_ranking (
                    award_wikidata_qid TEXT PRIMARY KEY,
                    prize_name TEXT NOT NULL UNIQUE,
                    slug TEXT NOT NULL,
                    url TEXT NOT NULL,
                    score INTEGER NOT NULL UNIQUE,
                    blurb TEXT NOT NULL,
                    reasoning TEXT NOT NULL
                ) STRICT
                """
            )
            connection.execute(
                """
                CREATE TABLE affiliations (
                    affiliation_wikidata_qid TEXT PRIMARY KEY,
                    logo_url TEXT NOT NULL DEFAULT '',
                    description TEXT NOT NULL DEFAULT '',
                    application_url TEXT NOT NULL DEFAULT '',
                    kind TEXT NOT NULL DEFAULT ''
                ) STRICT
                """
            )
            connection.execute(
                """
                CREATE TABLE award_extra_affiliations (
                    award_record_id          TEXT    NOT NULL REFERENCES awards(award_record_id),
                    position                 INTEGER NOT NULL CHECK (position >= 2),
                    affiliation_name         TEXT    NOT NULL DEFAULT '',
                    affiliation_sub_name     TEXT    NOT NULL DEFAULT '',
                    affiliation_city         TEXT    NOT NULL DEFAULT '',
                    affiliation_country      TEXT    NOT NULL DEFAULT '',
                    affiliation_coordinates  TEXT    NOT NULL DEFAULT '',
                    affiliation_wikidata_qid TEXT    NOT NULL DEFAULT '',
                    PRIMARY KEY (award_record_id, position)
                ) STRICT
                """
            )
            connection.executemany(
                "INSERT INTO award_ranking VALUES (?, ?, ?, ?, ?, 'Blurb.', 'Reasoning.')",
                rankings,
            )
            connection.executemany(
                f"INSERT INTO awards VALUES ({placeholders})",
                [
                    tuple(record.get(column, "Physics" if column == "high_school_subject" else "") for column in build.AWARD_COLUMNS)
                    for record in records
                ],
            )
            connection.executemany(
                "INSERT INTO award_extra_affiliations VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (record_id, position, *(extra.get(column, "") for column in AFFILIATION_COLUMNS))
                    for record_id, rows in (extras or {}).items()
                    for position, extra in enumerate(rows, start=2)
                ],
            )
            connection.executemany(
                "INSERT INTO affiliations (affiliation_wikidata_qid, kind) VALUES (?, ?)",
                profiles or (),
            )
        self.extend_test_catalogues(rankings, records, extras or {})
        return database

    def extend_test_catalogues(
        self,
        rankings: list[tuple[str, str, str, str, int]],
        records: list[dict[str, str]],
        extras: dict[str, list[dict[str, str]]],
    ) -> None:
        """Keep fixture-only vocabulary explicit while production catalogues stay closed."""
        values = {
            "prize": {ranking[1] for ranking in rankings} | {record.get("prize_name", "") for record in records},
            "category": {record.get("category", "") for record in records},
            "country": {
                value.strip()
                for record in records
                for value in (
                    record.get("birth_country", ""),
                    record.get("death_country", ""),
                    record.get("affiliation_country", ""),
                    *record.get("citizenship_countries", "").split(";"),
                )
            }
            | {row.get("affiliation_country", "").strip() for rows in extras.values() for row in rows},
            "subject": set(build.SUBJECTS) | {record.get("high_school_subject", "Physics") for record in records},
        }
        for code in build.LANGUAGE_CODES:
            path = self.website / "i18n" / f"{code}.toml"
            content = path.read_text(encoding="utf-8")
            catalogue = tomllib.loads(content)
            for section, entries in values.items():
                missing = sorted(value for value in entries if value and value not in catalogue["terms"][section])
                if not missing:
                    continue
                header = f"[terms.{section}]\n"
                additions = "".join(f"{json.dumps(value, ensure_ascii=False)} = {json.dumps(value, ensure_ascii=False)}\n" for value in missing)
                content = content.replace(header, header + additions, 1)
            missing_rankings = [ranking for ranking in rankings if ranking[0] not in catalogue["ranking"]]
            for qid, _name, _slug, _url, _score in missing_rankings:
                content += f"\n[ranking.{qid}]\nblurb = \"Blurb.\"\n"
            path.write_text(content, encoding="utf-8")

    def test_slug_and_base_url_contract(self) -> None:
        self.assertEqual("physics", build.slugify("Physics"))
        self.assertEqual("1983-1984", build.slugify("1983/1984"))
        language = build.Language("en", "", {}, {}, {"category": {"Agriculture": "Agriculture"}}, {}, {}, ",", ".")
        ranking = build.Ranking("Q1", "Wolf Prize", "wolf-prize", "https://example.org/wolf", 100, "Blurb.", "Reasoning.")
        job = build.PageJob(
            "year.html",
            "/wolf-prize/agriculture/1983-1984/",
            "",
            "",
            (),
            {"prize": ranking, "category": "Agriculture", "year": "1983/1984"},
        )
        self.assertEqual(
            "/wolf-prize/agriculture/1983-1984/",
            build._localized_route(language, job, "category-year:Q1:agriculture:1983-1984"),
        )
        special = build.PageJob(
            "year.html",
            "/breakthrough-prize/2013-special/",
            "",
            "",
            (),
            {"prize": ranking, "category": "", "year": "2013 (special)"},
        )
        self.assertEqual(
            "/breakthrough-prize/2013-special/",
            build._localized_route(language, special, "prize-year:Q1:2013-special"),
        )
        route_map = {
            "/subjects/physics/": "/es/temas/fisica/",
            "/es/temas/fisica/": "/es/temas/fisica/",
        }
        self.assertEqual("/es/temas/fisica/", build._localized_route_target("/subjects/physics/", route_map))
        self.assertEqual("/es/temas/fisica/", build._localized_route_target("/es/temas/fisica/", route_map))
        with self.assertRaisesRegex(build.BuildFailure, "unmapped internal route"):
            build._localized_route_target("/subjects/missing/", route_map)
        self.assertEqual("ngo-bao-chau", build.slugify("Ngô Bao Châu"))
        self.assertEqual("sren", build.slugify("Søren"))
        self.assertEqual("frank-h-shu", build.slugify("Frank H. Shu (徐遐生)"))
        self.assertEqual(
            "https://en.wikipedia.org/w/index.php?search=Ng%C3%B4+B%E1%BA%A3o+Ch%C3%A2u",
            build.wikipedia_search_url("Ngô Bảo Châu"),
        )
        self.assertEqual("https://example.org/awards/", build.normalize_base_url("https://example.org/awards"))
        self.assertEqual("http://localhost:8000/", build.normalize_base_url("http://localhost:8000"))
        for value in (
            "http://example.org/",
            "https:///awards/",
            "https://user@example.org/",
            "https://example.org/?query=yes",
            "https://example.org/#fragment",
        ):
            with self.subTest(value=value), self.assertRaises(build.BuildFailure):
                build.normalize_base_url(value)

    def test_server_number_and_plural_rules_match_browser_locales(self) -> None:
        languages = {
            code: build.Language(code, prefix, {}, {}, {}, {}, {}, group, decimal)
            for code, prefix, group, decimal in (
                ("en", "", ",", "."),
                ("es", "/es/", ".", ","),
                ("fr", "/fr/", "\u202f", ","),
                ("ja", "/ja/", ",", "."),
            )
        }
        expected = {"en": "1,986", "es": "1.986", "fr": "1\u202f986", "ja": "1,986"}
        for code, language in languages.items():
            with self.subTest(code=code):
                self.assertEqual(expected[code], build.format_number(1986.0, language))
                self.assertEqual(expected[code] + language.decimal + "5", build.format_number(1986.5, language, 1))
                self.assertEqual(expected[code] + language.decimal + "123", build.format_number(1986.12345, language))
        self.assertEqual(("other", "one", "other"), tuple(languages["en"].plural_form(value) for value in (0, 1, 2)))
        self.assertEqual(("other", "one", "other"), tuple(languages["es"].plural_form(value) for value in (0, 1, 2)))
        self.assertEqual(("one", "one", "other"), tuple(languages["fr"].plural_form(value) for value in (0, 1, 2)))
        self.assertEqual(("other", "other", "other"), tuple(languages["ja"].plural_form(value) for value in (0, 1, 2)))

        french = self.website / "i18n/fr.toml"
        french.write_text(french.read_text(encoding="utf-8").replace('group = "\u202f"', 'group = "\u00a0"', 1), encoding="utf-8")
        with self.assertRaisesRegex(build.BuildFailure, "language=fr number separators are invalid"):
            build.load_languages((), (), self.website / "i18n")

    def test_label_authoring_uses_exact_affiliation_qid_union_and_rolls_back(self) -> None:
        database = self.create_database(
            [("Q1", "Test Prize", "test-prize", "https://example.org/test", 100)],
            [
                {
                    "award_record_id": "test-1",
                    "year": "2001",
                    "prize_name": "Test Prize",
                    "award_wikidata_qid": "Q1",
                    "full_name": "Test Winner",
                    "affiliation_name": "Primary University",
                    "affiliation_wikidata_qid": "Q10",
                }
            ],
            extras={"test-1": [{"affiliation_name": "Second University", "affiliation_wikidata_qid": "Q20"}]},
        )
        self.assertEqual(["Q10", "Q20"], label_tool.read_affiliation_qids(database))

        destination = self.directory / "labels.toml"
        labels = {"Q10": {"es": "Universidad Primaria", "fr": "Université primaire"}, "Q20": {}}
        with mock.patch.object(label_tool, "fetch_batch", return_value=labels):
            self.assertEqual((1, 1), label_tool.build_snapshot(database, destination))
        self.assertEqual(labels["Q10"], tomllib.loads(destination.read_text(encoding="utf-8"))["labels"]["Q10"])

        destination.write_bytes(b"unchanged\n")
        with (
            mock.patch.object(label_tool, "fetch_batch", side_effect=label_tool.LabelFetchFailure("request failed")),
            self.assertRaises(label_tool.LabelFetchFailure),
        ):
            label_tool.build_snapshot(database, destination)
        self.assertEqual(b"unchanged\n", destination.read_bytes())

    def test_catalogue_translation_preserves_reviewed_dotted_keys_and_rejects_placeholder_changes(self) -> None:
        source_document = {
            "code": "en",
            "prefix": "",
            "group": ",",
            "decimal": ".",
            "reviewed": [],
            "segments": {"awards": "awards"},
            "ui": {"message.value": "Hello {name} in {place}", "reviewed.value": "English source"},
            "terms": {"prize": {"Test Prize": "Test Prize"}},
            "ranking": {"Q1": {"blurb": "English blurb"}},
        }
        target_document = {
            **source_document,
            "code": "es",
            "prefix": "/es/",
            "group": ".",
            "decimal": ",",
            "reviewed": ["ui.reviewed.value"],
            "ui": {"message.value": "Borrador", "reviewed.value": "Corrección humana"},
        }
        source = self.directory / "en.toml"
        target = self.directory / "es.toml"
        source.write_text(translation_tool.render_catalogue(source_document), encoding="utf-8")
        original_target = translation_tool.render_catalogue(target_document)
        target.write_text(original_target, encoding="utf-8")

        def translate(value: str, _code: str) -> str:
            return "Hola zzxqf1zz, zzxqf0zz" if value == "Hello zzxqf0zz in zzxqf1zz" else value

        translated, preserved = translation_tool.translate_catalogue(source, target, "es", translate)
        result = tomllib.loads(target.read_text(encoding="utf-8"))
        self.assertGreater(translated, 0)
        self.assertEqual(1, preserved)
        self.assertEqual("Hola {place}, {name}", result["ui"]["message.value"])
        self.assertEqual("Corrección humana", result["ui"]["reviewed.value"])

        corruptions = (
            "Hola zzxqf0zz",
            "Hola zzxqf0zz y zzxqf0zz",
            "Hola zzxqf0zz, zzxqf1zz y zzxqf2zz",
            "Hola zzxqfxzz y zzxqf1zz",
        )
        for corrupted in corruptions:
            with self.subTest(corrupted=corrupted):
                target.write_text(original_target, encoding="utf-8")

                def corrupt(value: str, _code: str, replacement: str = corrupted) -> str:
                    return replacement if value == "Hello zzxqf0zz in zzxqf1zz" else value

                with self.assertRaises(translation_tool.CatalogueTranslationFailure):
                    translation_tool.translate_catalogue(source, target, "es", corrupt)
                self.assertEqual(original_target.encode(), target.read_bytes())

    def test_explorer_payload_serialization_and_route(self) -> None:
        rankings = [
            build.Ranking("Q1", "First Prize", "first-prize", "https://example.org/first", 100, "Blurb.", "Reasoning."),
            build.Ranking("Q2", "Second Prize", "second-prize", "https://example.org/second", 60, "Blurb.", "Reasoning."),
        ]

        records = [
            award(
                award_record_id="first-1",
                year="2001",
                category="Physics",
                prize_name="First Prize",
                award_wikidata_qid="Q1",
                laureate_wikidata_qid="Q100",
                laureate_type="Individual",
                full_name="Alice Example",
                birth_date="1970-04-03",
                birth_country="Belgium",
                death_country="France",
                affiliation_country="United States",
                citizenship_countries="Belgium; Canada",
                extras=({"affiliation_country": "Belgium"},),
            ),
            award(
                award_record_id="second-1",
                year="1999",
                prize_name="Second Prize",
                award_wikidata_qid="Q2",
                laureate_wikidata_qid="Q100",
                laureate_type="Individual",
                full_name="Alice Example",
                birth_country="Germany",
                death_country="Germany",
                affiliation_country="Canada",
                citizenship_countries="France",
                extras=({"affiliation_country": "Switzerland"},),
            ),
            award(
                award_record_id="second-2",
                year="2002",
                category="Peace",
                prize_name="Second Prize",
                award_wikidata_qid="Q2",
                laureate_type="Organization",
                full_name="Example </script> Institute",
                birth_date="unknown",
                birth_year="unknown",
                affiliation_country="Japan",
            ),
        ]
        population_file = self.directory / "population.json"
        population_file.write_text(
            json.dumps(
                {
                    "population": {
                        "Belgium": 11,
                        "France": 22,
                        "United States": 33,
                        "Canada": 44,
                        "Switzerland": 55,
                        "Japan": 66,
                    },
                    "gdp_per_capita": {
                        "nominal": {"Belgium": 10_000, "Germany": 20_000},
                        "ppp": {"Belgium": 15_000, "Germany": 25_000},
                    }
                }
            )
        )

        payload = build.explorer_payload(rankings, records, {"Q100": "/people/alice-example/"}, population_file)

        self.assertEqual(
            {
                "families": [{"name": "First Prize", "score": 100}, {"name": "Second Prize", "score": 60}],
                "countries": ["Belgium", "France", "United States", "Canada", "Switzerland", "Japan"],
                "subjects": ["Physics"],
                "population": [11, 22, 33, 44, 55, 66],
                "people": [
                    {
                        "n": "Alice Example",
                        "o": 0,
                        "r": "../people/alice-example/",
                        "c": 2,
                        "p": 1.6,
                        "a": [[1999, 1, "", 0], [2001, 0, "Physics", 0]],
                        "bc": 0,
                        "dc": 1,
                        "ac": [0, 2, 3, 4],
                        "cc": [0, 1, 3],
                        "by": 1970,
                    },
                    {
                        "n": "Example </script> Institute",
                        "o": 1,
                        "r": "",
                        "c": 1,
                        "p": 0.6,
                        "a": [[2002, 1, "Peace", 0]],
                        "bc": None,
                        "dc": None,
                        "ac": [5],
                        "cc": [],
                        "by": None,
                    },
                ],
            },
            payload,
        )
        serialized = build.explorer_json(payload)
        self.assertNotIn("<", serialized)
        self.assertEqual("Example </script> Institute", json.loads(serialized)["people"][1]["n"])

        plan = build.create_site_plan(rankings, records, "https://example.org/", "2026-07-26")
        explorer = next(job for job in plan.jobs if job.route == build.EXPLORER_ROUTE)
        self.assertEqual("explorer.html", explorer.template)
        self.assertEqual("Data Explorer", explorer.title)

    def test_awards_gdp_payload_counts_award_affiliations_per_million(self) -> None:
        rankings = [build.Ranking("Q1", "First Prize", "first-prize", "https://example.org/first", 100, "Blurb.", "Reasoning.")]
        records = [
            award(
                award_record_id=f"first-{index}",
                year="2000",
                prize_name="First Prize",
                award_wikidata_qid="Q1",
                full_name=f"Example {index}",
                birth_country="Birthland",
                affiliation_country="Affiliated A",
                extras=({"affiliation_country": "Affiliated A"}, {"affiliation_country": "Affiliated B"}),
            )
            for index in range(5)
        ]
        snapshot_file = self.directory / "population.json"
        snapshot_file.write_text(
            json.dumps(
                {
                    "population": {"Affiliated A": 1_000_000, "Affiliated B": 2_000_000},
                    "gdp_per_capita": {
                        "nominal": {"Affiliated A": 1_000, "Affiliated B": 2_000},
                        "ppp": {"Affiliated A": 5_000, "Affiliated B": 1_000},
                    },
                }
            )
        )

        payload = build.explorer_payload(rankings, records, {}, snapshot_file)
        counts = build.award_affiliation_country_counts(records)
        gdp_per_capita = build.load_gdp_per_capita(snapshot_file)
        nominal = build.plan_awards_gdp_comparison(payload["countries"], counts, payload["population"], gdp_per_capita["nominal"])
        ppp = build.plan_awards_gdp_comparison(payload["countries"], counts, payload["population"], gdp_per_capita["ppp"])

        self.assertEqual(["Birthland", "Affiliated A", "Affiliated B"], payload["countries"])
        self.assertEqual(
            [
                {
                    "country_idx": 1,
                    "award_count": 5,
                    "population": 1_000_000,
                    "awards_per_million": 5.0,
                    "gdp_per_capita": 1_000.0,
                },
                {
                    "country_idx": 2,
                    "award_count": 5,
                    "population": 2_000_000,
                    "awards_per_million": 2.5,
                    "gdp_per_capita": 2_000.0,
                },
            ],
            nominal,
        )
        self.assertEqual(5_000, ppp[0]["gdp_per_capita"])
        self.assertNotIn(0, [row["country_idx"] for row in nominal])

    def test_awards_gdp_comparison_filters_and_sorts(self) -> None:
        countries = [
            "Tie A",
            "Tie B",
            *(f"Country {index:02d}" for index in range(1, 17)),
            "Missing GDP",
            "Zero GDP",
            "Missing population",
            "Zero population",
            "Below",
        ]
        award_counts = {name: 5 for name in countries}
        award_counts["Below"] = 4
        populations = [1_000_000, 1_000_000, *(1_000_000 + index * 1_000 for index in range(1, 17)), 1_000_000, 1_000_000, None, 0, 1_000_000]
        nominal = {name: 1_000 + index for index, name in enumerate(countries[:18])}
        nominal["Tie A"] = nominal["Tie B"] = 1_000
        nominal["Zero GDP"] = 0
        nominal["Missing population"] = 1_000
        nominal["Zero population"] = 1_000
        nominal["Below"] = 1_000
        ppp = dict(nominal)
        ppp["Country 16"] = 1

        nominal_rows = build.plan_awards_gdp_comparison(countries, award_counts, populations, nominal)
        ppp_rows = build.plan_awards_gdp_comparison(countries, award_counts, populations, ppp)
        nominal_names = [countries[int(row["country_idx"])] for row in nominal_rows]
        ppp_names = [countries[int(row["country_idx"])] for row in ppp_rows]

        self.assertEqual(18, len(nominal_rows))
        self.assertEqual(["Tie A", "Tie B", *(f"Country {index:02d}" for index in range(1, 17))], nominal_names)
        self.assertEqual(nominal_names, ppp_names)
        self.assertNotIn("Missing GDP", nominal_names)
        self.assertNotIn("Zero GDP", nominal_names)
        self.assertNotIn("Missing population", nominal_names)
        self.assertNotIn("Zero population", nominal_names)
        self.assertNotIn("Below", nominal_names)
        self.assertAlmostEqual(5.0, nominal_rows[0]["awards_per_million"])
        self.assertEqual(5, nominal_rows[0]["award_count"])
        self.assertEqual(1_000_000, nominal_rows[0]["population"])
        self.assertEqual(1_000, nominal_rows[0]["gdp_per_capita"])

    def test_city_awards_per_capita_counts_each_award_once_per_city(self) -> None:
        population_file = self.directory / "city_populations.csv"
        population_file.write_text(
            "city,country,population,geoname_id\nCambridge,United States,100,1\nCambridge,United Kingdom,200,2\n",
            encoding="utf-8",
        )
        records = [
            award(
                award_record_id="cambridge-one",
                affiliation_city="Cambridge",
                affiliation_country="United States",
                extras=({"affiliation_city": "Cambridge", "affiliation_country": "United States"},),
            ),
            award(
                award_record_id="cambridge-two",
                affiliation_city="Cambridge",
                affiliation_country="United States",
            ),
            award(
                award_record_id="cambridge-uk",
                affiliation_city="Cambridge",
                affiliation_country="United Kingdom",
            ),
            award(
                award_record_id="missing-population",
                affiliation_city="Missing",
                affiliation_country="United States",
            ),
        ]

        rows = build.plan_city_awards_per_capita(records, population_file)

        self.assertEqual(
            [
                {
                    "city": "Cambridge",
                    "country": "United States",
                    "population": 100,
                    "geoname_id": 1,
                    "award_count": 2,
                    "awards_per_million": 20_000.0,
                },
                {
                    "city": "Cambridge",
                    "country": "United Kingdom",
                    "population": 200,
                    "geoname_id": 2,
                    "award_count": 1,
                    "awards_per_million": 5_000.0,
                },
            ],
            rows,
        )

    def test_award_affiliation_country_counts_filters_years(self) -> None:
        records = [
            award(
                award_record_id=f"test-{year}",
                year=str(year),
                affiliation_country="Included",
                extras=({"affiliation_country": "Included"}, {"affiliation_country": "Second"}),
            )
            for year in (2014, 2015, 2025, 2026, 2027)
        ]

        counts = build.award_affiliation_country_counts(records, build.HOMEPAGE_AWARD_YEAR_FROM, build.HOMEPAGE_AWARD_YEAR_TO)

        self.assertEqual({"Included": 3, "Second": 3}, counts)

    def test_gdp_per_capita_snapshot_uses_dataset_country_names(self) -> None:
        snapshot = json.loads((Path(build.__file__).parent / "population.json").read_text())
        metrics = snapshot["gdp_per_capita"]

        self.assertIn("NY.GDP.PCAP.CD", snapshot["gdp_per_capita_source"]["nominal"])
        self.assertIn("NY.GDP.PCAP.PP.CD", snapshot["gdp_per_capita_source"]["ppp"])
        for metric in metrics.values():
            self.assertIn("Czech Republic", metric)
            self.assertIn("South Korea", metric)
            self.assertIn("Turkey", metric)
            self.assertNotIn("Czechia", metric)
            self.assertNotIn("Korea, Rep.", metric)
            self.assertNotIn("Turkiye", metric)
            self.assertNotIn("Taiwan", metric)

    def test_per_capita_places_match_explorer_affiliation_rules(self) -> None:
        def people(count: int) -> tuple[build.Laureate, ...]:
            return tuple(build.Laureate(f"Q{index}", f"Person {index}", f"/people/{index}/", ()) for index in range(count))

        places = [
            build.Place("First", "first", "/countries/awarded/first/", people(7)),
            build.Place("Second", "second", "/countries/awarded/second/", people(10)),
            build.Place("Missing population", "missing-population", "/countries/awarded/missing-population/", people(12)),
            build.Place("Below threshold", "below-threshold", "/countries/awarded/below-threshold/", people(4)),
        ]
        population_file = self.directory / "population.json"
        population_file.write_text(json.dumps({"population": {"First": 1_000_000, "Second": 2_000_000}}))

        rates = build.plan_per_capita_places(places, population_file)

        self.assertEqual([("First", 7.0), ("Second", 5.0)], [(place.name, rate) for place, rate in rates])

    def test_income_adjusted_rankings_sort_by_rate(self) -> None:
        country_names = [f"Country {index}" for index in range(16)]
        comparison = [
            {
                "country_idx": index,
                "award_count": index + 5,
                "population": 1_000_000,
                "awards_per_million": index + 0.125,
                "gdp_per_capita": 1_000.0,
            }
            for index in range(16)
        ]
        rankings = build.plan_income_adjusted_award_rankings(country_names, comparison)

        self.assertEqual(list(range(15, -1, -1)), [row["country_idx"] for row in rankings])
        self.assertEqual(15.125, rankings[0]["rate"])

    def test_homepage_renders_income_adjusted_award_ranking(self) -> None:
        database = self.create_database(
            [("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100)],
            [
                {
                    "award_record_id": f"test-{index}",
                    "award_wikidata_qid": "Q1",
                    "prize_name": "Test Prize",
                    "year": "2026",
                    "full_name": f"Test Winner {index}",
                    "laureate_wikidata_qid": f"Q{index + 10}",
                    "affiliation_country": "United States",
                }
                for index in range(5)
            ],
        )

        build.build_site(database, "https://example.org/", self.website)

        # The GDP ranking lives in the explorer only; the homepage no longer repeats it.
        home = (self.website / "dist/index.html").read_text()
        self.assertNotIn("<h2>Award records relative to GDP</h2>", home)
        explorer = (self.website / "dist/explorer/index.html").read_text()
        self.assertIn("<h2 id=\"gdp-h\">Recent award records relative to GDP</h2>", explorer)
        self.assertIn("Every country with at least 5 recorded award-recipient rows from 2015–2026", explorer)
        self.assertIn("const INCOME_ADJUSTED_AWARDS = DATA.income_adjusted_awards;", explorer)
        self.assertIn("rate.format(row.rate)", explorer)

    def test_build_home_page_only_rewrites_index(self) -> None:
        database = self.create_database(
            [("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100)],
            [
                {
                    "award_record_id": "test-1",
                    "award_wikidata_qid": "Q1",
                    "prize_name": "Test Prize",
                    "year": "2000",
                    "full_name": "Test Winner",
                }
            ],
        )
        build.build_site(database, "https://example.org/", self.website)
        template = self.website / "templates/index.html"
        template.write_text(template.read_text().replace("</header>", "</header>\n<p>Homepage preview</p>", 1))

        build.build_home_page(database, "https://example.org/", self.website)

        self.assertIn("Homepage preview", (self.website / "dist/index.html").read_text())

    def test_english_only_build_omits_localized_output_and_alternates(self) -> None:
        database = self.create_database(
            [("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100)],
            [
                {
                    "award_record_id": "test-1",
                    "award_wikidata_qid": "Q1",
                    "prize_name": "Test Prize",
                    "year": "2000",
                    "full_name": "Test Winner",
                }
            ],
        )
        (self.website / "i18n/es.toml").write_text("invalid = [")
        (self.website / "i18n/fr.toml").unlink()
        (self.website / "i18n/ja.toml").write_text("invalid = [")
        (self.website / "i18n/labels.toml").unlink()

        plan = build.build_site(database, "https://example.org/awards/", self.website, en_only=True)

        self.assertTrue(plan.jobs)
        self.assertEqual({"en"}, {job.language.code for job in plan.jobs if job.language})
        output = self.website / "dist"
        self.assertTrue((output / "index.html").is_file())
        self.assertTrue((output / "llms.txt").is_file())
        self.assertFalse((output / "es").exists())
        self.assertFalse((output / "fr").exists())
        self.assertFalse((output / "ja").exists())
        winner = (output / "test-prize/2000/test-winner/index.html").read_text()
        self.assertIn('<html lang="en">', winner)
        self.assertNotIn('rel="alternate"', winner)
        self.assertNotIn('class="language-switcher"', winner)
        sitemap = (output / "sitemap.xml").read_text()
        self.assertNotIn("https://example.org/awards/es/", sitemap)
        self.assertNotIn("https://example.org/awards/fr/", sitemap)
        self.assertNotIn("https://example.org/awards/ja/", sitemap)

    def test_home_page_refresh_does_not_add_alternates_to_english_only_output(self) -> None:
        database = self.create_database(
            [("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100)],
            [
                {
                    "award_record_id": "test-1",
                    "award_wikidata_qid": "Q1",
                    "prize_name": "Test Prize",
                    "year": "2000",
                    "full_name": "Test Winner",
                }
            ],
        )
        (self.website / "dist").mkdir()

        with mock.patch.object(build, "_render_job") as render:
            build.build_home_page(database, "https://example.org/", self.website)

        self.assertEqual({}, render.call_args.args[-1])

    def test_home_page_refresh_requires_every_localized_output_directory(self) -> None:
        database = self.create_database(
            [("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100)],
            [
                {
                    "award_record_id": "test-1",
                    "award_wikidata_qid": "Q1",
                    "prize_name": "Test Prize",
                    "year": "2000",
                    "full_name": "Test Winner",
                }
            ],
        )
        output = self.website / "dist"
        (output / "es").mkdir(parents=True)
        (output / "fr").mkdir()

        with mock.patch.object(build, "_render_job") as render:
            build.build_home_page(database, "https://example.org/", self.website)

        self.assertEqual({}, render.call_args.args[-1])
        (output / "ja").mkdir()

        with mock.patch.object(build, "_render_job") as render:
            build.build_home_page(database, "https://example.org/", self.website)

        self.assertEqual(
            {"en": "/", "es": "/es/", "fr": "/fr/", "ja": "/ja/"},
            render.call_args.args[-1],
        )

    def test_en_only_cli_reports_start_and_finish_times(self) -> None:
        plan = build.SitePlan((), 1, 2, 3, 4, 5, 6, 7, 8, "2000–2001")
        with mock.patch.object(build, "build_site", return_value=plan) as build_site, mock.patch("builtins.print") as output:
            result = build.main(["--base-url", "https://example.org/", "--en-only"])

        self.assertEqual(0, result)
        self.assertTrue(build.parse_args(["--base-url", "https://example.org/", "--en-only"]).en_only)
        self.assertTrue(build_site.call_args.kwargs["en_only"])
        messages = [call.args[0] for call in output.call_args_list]
        self.assertRegex(messages[0], r"^website build started_at=\d{4}-\d{2}-\d{2}T.*\+00:00$")
        self.assertIn("generated_pages=0", messages[1])
        self.assertRegex(messages[2], r"^website build finished_at=\d{4}-\d{2}-\d{2}T.*\+00:00$")

    def test_cli_reports_finish_time_after_build_failure(self) -> None:
        with mock.patch.object(build, "build_site", side_effect=RuntimeError("render failed")), mock.patch("builtins.print") as output:
            result = build.main(["--base-url", "https://example.org/"])

        self.assertEqual(1, result)
        messages = [call.args[0] for call in output.call_args_list]
        self.assertRegex(messages[0], r"^website build started_at=\d{4}-\d{2}-\d{2}T.*\+00:00$")
        self.assertEqual("website build failed: render failed", messages[1])
        self.assertRegex(messages[2], r"^website build finished_at=\d{4}-\d{2}-\d{2}T.*\+00:00$")

    def test_explorer_section_order_and_chart_limits(self) -> None:
        explorer_html = (Path(build.__file__).parent / "templates/explorer.html").read_text()
        section_markers = (
            'id="local-winners"',
            'id="board-h"',
            'id="country-h"',
            'id="gdp-h"',
            'id="young-h"',
            'id="age-h"',
            'id="flow-h"',
            'id="time-h"',
        )
        section_positions = [explorer_html.index(marker) for marker in section_markers]

        self.assertEqual(sorted(section_positions), section_positions)
        self.assertIn("PEOPLE.filter((p) => p.bc === countryIdx).slice(0, TOP_N)", explorer_html)
        self.assertIn(".filter((p) => p.by && p.a.some(([year]) => year - p.by < 40))", explorer_html)
        self.assertNotIn('id="gdp-select"', explorer_html)
        self.assertIn('{{ t("explorer.gdp_note") }}', explorer_html)
        self.assertIn("const INCOME_ADJUSTED_AWARDS = DATA.income_adjusted_awards;", explorer_html)
        self.assertIn("const rows = INCOME_ADJUSTED_AWARDS;", explorer_html)
        self.assertIn('class: "bar"', explorer_html)
        self.assertIn("rate.format(row.rate)", explorer_html)
        self.assertNotIn('class: "scatter-dot"', explorer_html)
        self.assertIn(".explorer #gdp-chart { overflow-x: auto; }", explorer_html)
        self.assertIn(".explorer #gdp-chart svg { min-width: 720px; }", explorer_html)
        self.assertIn("gdp-chart-title", explorer_html)
        self.assertIn("gdp-chart-desc", explorer_html)
        self.assertNotIn("awards per $1,000", explorer_html)
        self.assertIn('<option value="pc">{{ t("explorer.country_cities_per_million") }}</option>', explorer_html)
        self.assertIn("const CITY_AWARDS_PER_CAPITA = DATA.city_awards_per_capita;", explorer_html)
        self.assertIn('"cityChartAria": t("explorer.city_chart_aria")', explorer_html)

    def test_laureate_share_rank_uses_explorer_server_order(self) -> None:
        rankings = [
            build.Ranking("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100, "Blurb.", "Reasoning."),
        ]
        records = [
            award(
                award_record_id="zoe",
                award_wikidata_qid="Q1",
                prize_name="Test Prize",
                year="2000",
                full_name="Zoë Alpha",
                laureate_wikidata_qid="Q1",
            ),
            award(
                award_record_id="elodie",
                award_wikidata_qid="Q1",
                prize_name="Test Prize",
                year="2000",
                full_name="Élodie Beta",
                laureate_wikidata_qid="Q2",
            ),
        ]

        plan = build.create_site_plan(rankings, records, "https://example.org/", "2026-07-29")
        cards = {
            job.context["share_card"].name: job.context["share_card"]
            for job in plan.jobs
            if job.template == "person.html"
        }

        self.assertEqual(1, cards["Zoë Alpha"].rank)
        self.assertEqual(2, cards["Élodie Beta"].rank)
        explorer_template = (Path(build.__file__).parent / "templates/explorer.html").read_text()
        self.assertIn("count: (a, b) => a.c - b.c || b.n.localeCompare(a.n)", explorer_template)

    def test_map_coordinates_aggregation_serialization_and_routes(self) -> None:
        self.assertEqual(((-180.0, -90.0), (180.0, 90.0)), build.parse_map_points("-180,-90;180,90", "r1", "affiliation_coordinates", True))
        self.assertEqual(((-73.9, 40.7),), build.parse_map_points("-73.9,40.7", "r1", "birth_coordinates", False))
        for value in ("181,0", "0,91", "nan,0", "1", "1,2,3", "1,2;3,4"):
            with self.subTest(value=value), self.assertRaisesRegex(
                build.BuildFailure,
                "record_id=safe-id field=birth_coordinates",
            ):
                build.parse_map_points(value, "safe-id", "birth_coordinates", False)

        records = [
            award(
                award_record_id="r1",
                year="1999",
                high_school_subject="Math",
                birth_city="Paris",
                birth_country="France",
                birth_coordinates="2.35,48.86",
                affiliation_name="Paris Academy",
                affiliation_city="Paris",
                affiliation_country="France",
                affiliation_coordinates="2.35,48.86",
                extras=(
                    {
                        "affiliation_name": "Boston Institute",
                        "affiliation_city": "Boston",
                        "affiliation_country": "United States",
                        "affiliation_coordinates": "-71.06,42.36",
                    },
                ),
            ),
            award(
                award_record_id="r2",
                year="2001",
                high_school_subject="Physics",
                birth_city="Paris",
                birth_country="France",
                birth_coordinates="2.35,48.86",
                affiliation_name="Paris Institute",
                affiliation_city="Paris",
                affiliation_country="France",
                affiliation_coordinates="2.35,48.86",
            ),
            award(
                award_record_id="r3",
                year="2024",
                high_school_subject="Biology",
                birth_country="Belgium",
                birth_coordinates="4.35,50.85",
            ),
        ]

        payload = build.map_payload(records)
        paris_birth = next(marker for marker in payload["birth"] if marker["title"] == "Paris")
        self.assertEqual(2, paris_birth["count"])
        self.assertEqual({"Math": 1, "Physics": 1}, paris_birth["subjects"])
        self.assertEqual({"1990s": 1, "2000s": 1}, paris_birth["decades"])
        self.assertEqual({"1990s": 1}, paris_birth["subject_decades"]["Math"])
        belgium_birth = next(marker for marker in payload["birth"] if marker["country"] == "Belgium")
        self.assertEqual("", belgium_birth["city"])
        self.assertEqual("Belgium", belgium_birth["title"])

        # Two institutions share the Paris point; r1's second affiliation stands alone in Boston with its own label.
        self.assertEqual(2, len(payload["affiliation"]))
        paris_institution = next(marker for marker in payload["affiliation"] if marker["count"] == 2)
        self.assertEqual("Paris Academy", paris_institution["title"])
        self.assertEqual(1, paris_institution["extra_labels"])
        boston_institution = next(marker for marker in payload["affiliation"] if marker["count"] == 1)
        self.assertEqual("Boston Institute", boston_institution["title"])

        serialized = build.map_json({"birth": [{"title": "</script>"}], "affiliation": []})
        self.assertNotIn("<", serialized)
        self.assertEqual("</script>", json.loads(serialized)["birth"][0]["title"])

        rankings = [build.Ranking("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100, "Blurb.", "Reasoning.")]
        routed_records = [
            award(
                award_record_id="r4",
                award_wikidata_qid="Q1",
                prize_name="Test Prize",
                year="2024",
                high_school_subject="Biology",
                full_name="Example Winner",
                birth_coordinates="4.35,50.85",
            )
        ]
        plan = build.create_site_plan(rankings, routed_records, "https://example.org/", "2026-07-26")
        map_jobs = [job for job in plan.jobs if job.route.startswith(build.MAP_ROUTE)]
        self.assertEqual(1 + len(build.SUBJECTS), len(map_jobs))
        self.assertEqual(len(map_jobs), len({job.route for job in map_jobs}))
        self.assertEqual(len(map_jobs), len({job.title for job in map_jobs}))
        self.assertEqual(len(map_jobs), len({job.description for job in map_jobs}))
        biology = next(job for job in map_jobs if job.route == "/map/biology/")
        self.assertEqual("map.html", biology.template)
        self.assertEqual("Biology Map: Birthplaces and Institutions", biology.title)
        self.assertEqual("Biology", biology.context["initial_subject"])
        map_template = (Path(build.__file__).parent / "templates/map.html").read_text()
        self.assertIn('<details class="map-controls" open>', map_template)
        self.assertIn('<summary>{{ t("map.controls") }}</summary>', map_template)
        self.assertIn('.map-controls:not([open]) > .controls { display: none; }', map_template)
        self.assertIn("controls.open = !narrow.matches;", map_template)

    def test_nearby_payload_groups_places_and_people(self) -> None:
        records = [
            award(
                award_record_id="r3",
                year="2000",
                full_name="Zed < Example",
                laureate_wikidata_qid="Q3",
                birth_city="Shared",
                birth_country="France",
                birth_coordinates="2,48",
                affiliation_name="Common Institute",
                affiliation_wikidata_qid="Q10",
                affiliation_city="Paris",
                affiliation_country="France",
                affiliation_coordinates="2,48",
            ),
            award(
                award_record_id="r1",
                year="2000",
                full_name="Alice & Example",
                laureate_wikidata_qid="Q1",
                birth_city="Shared",
                birth_country="France",
                birth_coordinates="2,48",
                affiliation_name="Common Institute",
                affiliation_wikidata_qid="Q10",
                affiliation_city="Paris",
                affiliation_country="France",
                affiliation_coordinates="2,48",
            ),
            award(
                award_record_id="r2",
                year="2000",
                full_name="Alice & Example",
                laureate_wikidata_qid="Q1",
                affiliation_name="Common Institute",
                affiliation_wikidata_qid="Q10",
                affiliation_city="Paris",
                affiliation_country="France",
                affiliation_coordinates="2,48",
            ),
            award(
                award_record_id="r4",
                year="2000",
                full_name="Bob Example",
                laureate_wikidata_qid="Q2",
                affiliation_name="Other Institute",
                affiliation_city="Paris",
                affiliation_country="France",
                affiliation_coordinates="2,48",
            ),
        ]
        routes = {"Q1": "/people/alice/", "Q2": "/people/bob/", "Q3": "/people/zed/"}
        affiliations = [
            build.Affiliation("Common Institute", "common-institute", "/affiliations/common-institute/", 2, (), (), (), None, "", "", "Q10")
        ]

        payload = build.nearby_payload(records, routes, affiliations)
        self.assertEqual(
            [["Alice & Example", "../people/alice/"], ["Bob Example", "../people/bob/"], ["Zed < Example", "../people/zed/"]],
            payload["people"],
        )
        self.assertEqual(["a", "b"], [place["k"] for place in payload["places"]])
        institution, birthplace = payload["places"]
        self.assertEqual("Common Institute", institution["n"])
        self.assertEqual(1, institution["x"])
        self.assertEqual("../affiliations/common-institute/", institution["r"])
        self.assertEqual(2, institution["c"])
        self.assertEqual([0, 1, 2], institution["p"])
        self.assertEqual([0, 2], birthplace["p"])
        self.assertEqual(build.map_json(payload), build.map_json(build.nearby_payload(list(reversed(records)), routes, affiliations)))
        self.assertNotIn("<", build.map_json(payload))

        spanish = build.Language(
            "es",
            "/es/",
            {"nearby": "cerca"},
            {"city.label": "{city}, {country}"},
            {"country": {"France": "Francia"}, "subject": {subject: subject for subject in build.SUBJECTS}},
            {},
            {"Q10": "Instituto Común"},
            ".",
            ",",
        )
        localized = build.localized_nearby_payload(payload, spanish, {})
        localized_institution, localized_birthplace = localized["places"]
        self.assertEqual(("Q10", "Instituto Común", "Paris, Francia"), (
            localized_institution["q"], localized_institution["n"], localized_institution["display_where"]
        ))
        self.assertEqual("Francia", localized_birthplace["display_where"])
        localized_map = build.localized_map_payload(build.map_payload(records), spanish)
        common_marker = next(marker for marker in localized_map["affiliation"] if marker["qid"] == "Q10")
        self.assertEqual(("Common Institute", "Instituto Común"), (common_marker["title_key"], common_marker["title"]))
        ranked = build.RankedAffiliation(affiliations[0], 2, "Paris, France", "Paris", "France")
        country = build.AffiliationCountry("France", "france", "/countries/affiliations/france/", (ranked,), 2, 1)
        self.assertEqual("Paris, Francia", build._localized_affiliation_country(spanish, country).members[0].place)

    def test_complete_build_routes_metadata_escaping_and_relative_links(self) -> None:
        rankings = [
            ("Q1", "Nobel Prize", "nobel-prize", "https://example.org/nobel", 100),
            ("Q2", "Turing Award", "turing-award", "https://example.org/turing", 90),
            ("Q3", "Japan Prize", "japan-prize", "https://example.org/japan", 80),
        ]
        records = [
            {
                "award_record_id": "nobel-1",
                "award_wikidata_qid": "Q1",
                "prize_name": "Nobel Prize",
                "prize": "The Nobel Prize in Physics 1939",
                "category": "Physics",
                "year": "1939",
                "full_name": "Ernest Orlando Lawrence",
                "laureate_type": "Individual",
                "high_school_subject": "Biology",
                "birth_city": "Canton",
                "birth_country": "United States",
                "birth_coordinates": "-81.3784,40.7989",
                "affiliation_coordinates": "-122.2583,37.8719",
                "motivation": "<em>unsafe</em>",
            },
            {
                "award_record_id": "nobel-2",
                "award_wikidata_qid": "Q1",
                "prize_name": "Nobel Prize",
                "prize": "The Nobel Prize in Chemistry 1940",
                "category": "Chemistry",
                "year": "1940",
                "full_name": "Example Chemist",
            },
            {
                "award_record_id": "turing-1",
                "award_wikidata_qid": "Q2",
                "prize_name": "Turing Award",
                "prize": "Turing Award",
                "category": "Computer science",
                "year": "1989",
                "full_name": "Organization Example",
                "laureate_type": "Organization",
            },
            {
                "award_record_id": "japan-1",
                "award_wikidata_qid": "Q3",
                "prize_name": "Japan Prize",
                "prize": "Japan Prize",
                "category": "Electronics, Information and Communication",
                "year": "2000",
                "full_name": "First Recipient",
            },
            {
                "award_record_id": "japan-2",
                "award_wikidata_qid": "Q3",
                "prize_name": "Japan Prize",
                "prize": "Japan Prize",
                "category": "Electronics / Information and Communication",
                "year": "2001",
                "full_name": "Second Recipient",
            },
        ]
        database = self.create_database(rankings, records)

        plan = build.build_site(database, "https://example.org/awards/", self.website)

        # Japan Prize routes by year, so only the Nobel Prize contributes category pages.
        self.assertEqual((3, 2, 5), (plan.prize_count, plan.category_count, plan.winner_count))
        siblings: dict[str, dict[str, build.PageJob]] = {}
        for job in plan.jobs:
            self.assertIsNotNone(job.language)
            siblings.setdefault(job.key, {})[job.language.code] = job
        self.assertTrue(siblings)
        self.assertTrue(all(set(group) == set(build.LANGUAGE_CODES) for group in siblings.values()))
        self.assertEqual(len(build.LANGUAGE_CODES) * len(siblings), len(plan.jobs))
        self.assertFalse(any(job.route.startswith("/en/") for job in plan.jobs))
        home_totals = {label: value for value, label in siblings["home"]["en"].context["totals"]}
        self.assertIsInstance(home_totals["laureates"], int)
        self.assertIsInstance(home_totals["awards"], int)
        self.assertEqual("1939-2001", home_totals["years"])
        deep_siblings = siblings["winner:nobel-1"]
        self.assertEqual("/ja/nobel-prize/physics/1939/ernest-orlando-lawrence/", deep_siblings["ja"].route)
        self.assertEqual("/ja/nobel-prize/physics/", siblings["category:Q1:physics"]["ja"].route)
        self.assertEqual("/ja/subjects/biology/", siblings["subject:biology:people"]["ja"].route)
        self.assertEqual("static/share/prize-nobel-prize.png", build.share_image_target(siblings["prize:Q1"]["ja"]))
        japanese_winner = (self.website / "dist/ja/nobel-prize/physics/1939/ernest-orlando-lawrence/index.html").read_text()
        self.assertIn("ノーベル賞", japanese_winner)
        self.assertIn("物理学", japanese_winner)
        for code, job in deep_siblings.items():
            html = (self.website / "dist" / job.route.strip("/") / "index.html").read_text()
            self.assertIn(f'<html lang="{code}">', html)
            self.assertIn(f'<link rel="canonical" href="https://example.org/awards{job.route}">', html)
            for alternate_code, alternate_job in deep_siblings.items():
                self.assertIn(
                    f'<link rel="alternate" hreflang="{alternate_code}" href="https://example.org/awards{alternate_job.route}">',
                    html,
                )
                self.assertRegex(
                    html,
                    rf'hreflang="{alternate_code}" lang="{alternate_code}"[^>]*>{alternate_code}</a>',
                )
            self.assertIn(
                f'<link rel="alternate" hreflang="x-default" href="https://example.org/awards{deep_siblings["en"].route}">',
                html,
            )
            switcher = html.split('<nav class="language-switcher"', 1)[1].split("</nav>", 1)[0]
            self.assertLess(switcher.index(">en</a>"), switcher.index(">fr</a>"))
            self.assertLess(switcher.index(">fr</a>"), switcher.index(">es</a>"))
            self.assertLess(switcher.index(">es</a>"), switcher.index(">ja</a>"))
            structured_match = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.DOTALL)
            self.assertIsNotNone(structured_match)
            graph = json.loads(structured_match.group(1))["@graph"]
            person_schema = next(item for item in graph if item.get("@type") == "Person")
            expected_award = job.language.text(
                "meta.award-with-category",
                prize=job.language.term("prize", "Nobel Prize"),
                category=job.language.term("category", "Physics"),
            )
            self.assertEqual(f"{expected_award}, 1939", person_schema["award"])
            self.assertEqual(job.language.city_label("Canton", "United States"), person_schema["birthPlace"]["name"])
        physics = self.website / "dist/nobel-prize/physics/1939/ernest-orlando-lawrence/index.html"
        physics_category = self.website / "dist/nobel-prize/physics/index.html"
        turing = self.website / "dist/turing-award/1989/organization-example/index.html"
        self.assertTrue(physics.is_file())
        self.assertTrue(turing.is_file())
        # The Japan Prize picks its topic afresh each year, so its winners sit under the year, not a category slug.
        self.assertTrue((self.website / "dist/japan-prize/2000/first-recipient/index.html").is_file())
        self.assertFalse((self.website / "dist/japan-prize/electronics-information-and-communication").exists())
        japan_html = (self.website / "dist/japan-prize/index.html").read_text()
        self.assertIn('href="2000/"', japan_html)
        self.assertIn('href="2001/"', japan_html)

        physics_html = physics.read_text()
        self.assertIn("<title>Ernest Orlando Lawrence — Nobel Prize for Physics, 1939 | PrizeAtlas</title>", physics_html)
        self.assertIn('href="/awards/favicon.svg"', physics_html)
        self.assertIn('href="/awards/static/style.css"', physics_html)
        self.assertIn("&lt;em&gt;unsafe&lt;/em&gt;", physics_html)
        self.assertNotIn("<em>unsafe</em>", physics_html)
        self.assertIn('href="../"', physics_html)
        self.assertIn('href="../../../../awards/">Awards</a>', physics_html)
        self.assertIn(
            'href="https://en.wikipedia.org/w/index.php?search=Ernest+Orlando+Lawrence"',
            physics_html,
        )
        self.assertIn('href="https://chatgpt.com/?q=', physics_html)
        self.assertIn('href="https://www.perplexity.ai/search?q=', physics_html)
        self.assertIn('href="https://search.brave.com/ask?q=', physics_html)
        self.assertIn(
            'Explain%20to%20me%20in%20clear%20language%3A%20%22Ernest%20Orlando%20Lawrence%20awarded%20Nobel%20Prize%20in%20Physics%201939%20%3Cem%3Eunsafe%3C/em%3E%22',
            physics_html,
        )
        self.assertIn('<p class="ask-ai" aria-label="Read more about this award">', physics_html)
        self.assertIn(
            'Explain%20to%20me%20in%20clear%20language%3A%20%22Organization%20Example%20awarded%20Turing%20Award%20in%20Computer%20science%201989%22',
            turing.read_text(),
        )
        physics_category_html = physics_category.read_text()
        self.assertIn('href="1939/ernest-orlando-lawrence/">Ernest Orlando Lawrence</a>', physics_category_html)
        self.assertIn("&lt;em&gt;unsafe&lt;/em&gt;", physics_category_html)
        home_html = (self.website / "dist/index.html").read_text()
        self.assertIn("<title>PrizeAtlas: Nobel Prize, Fields Medal &amp; 1 More Awards</title>", home_html)
        self.assertIn('<meta property="og:site_name" content="PrizeAtlas">', home_html)
        self.assertIn('<a class="site-name" href="./"><img class="site-logo" src="/awards/favicon.svg" width="28" height="28" alt="">PrizeAtlas</a>', home_html)
        self.assertIn("<h1>Nobel Prize &amp; 2 More</h1>", home_html)
        self.assertIn("<h2>Prizes</h2>", home_html)
        self.assertNotIn("<span>Score</span>", home_html)
        self.assertIn('src="/awards/static/logos/nobel-prize.png" alt=""', home_html)
        self.assertIn('href="awards/">Awards</a>', home_html)
        self.assertIn('<dt><a href="awards/">3</a></dt>', home_html)
        self.assertIn('<dd><a href="awards/">prizes</a></dd>', home_html)
        self.assertTrue((self.website / "dist/static/logos/nobel-prize.png").is_file())
        awards_html = (self.website / "dist/awards/index.html").read_text()
        self.assertIn("<title>Science Awards including Nobel Prize, Fields Medal, and Others | PrizeAtlas</title>", awards_html)
        self.assertIn('<link rel="canonical" href="https://example.org/awards/awards/">', awards_html)
        home_awards = re.search(r'<section id="awards">.*?</section>', home_html, re.DOTALL)
        awards_page_awards = re.search(r'<section id="awards">.*?</section>', awards_html, re.DOTALL)
        self.assertIsNotNone(home_awards)
        self.assertIsNotNone(awards_page_awards)
        self.assertIn('href="https://example.org/nobel" aria-label="Nobel Prize official website"', awards_html)
        self.assertLess(home_awards.group(0).index(">Nobel Prize</a>"), home_awards.group(0).index(">Turing Award</a>"))
        self.assertLess(home_awards.group(0).index(">Turing Award</a>"), home_awards.group(0).index(">Japan Prize</a>"))
        self.assertEqual(len(rankings), awards_html.count("<article>"))
        self.assertIn('src="/awards/static/logos/nobel-prize.png" alt="Nobel Prize logo"', awards_html)
        self.assertIn("<p>Blurb.</p>", awards_html)
        self.assertNotIn('<span>Score</span>', awards_html)
        self.assertIn('href="./">Awards</a>', awards_html)
        for excluded in (
            "<h1>Nobel Prize, Fields Medal &amp; 1 More Awards</h1>",
            "An editorial ranking",
            "Most decorated",
            "Recently awarded",
            '<dl class="totals">',
        ):
            self.assertNotIn(excluded, awards_html)
        turing_html = turing.read_text()
        self.assertIn("<title>Organization Example — Turing Award for Computer science, 1989 | PrizeAtlas</title>", turing_html)
        self.assertIn("<dt>Type</dt><dd>Organization</dd>", turing_html)
        self.assertNotIn("/computer-science/", turing_html)

        map_html = (self.website / "dist/map/index.html").read_text()
        biology_map_html = (self.website / "dist/map/biology/index.html").read_text()
        self.assertIn('<body class="map-layout">', map_html)
        self.assertIn('href="/awards/static/style.css"', map_html)
        self.assertIn('href="./">Map</a>', map_html)
        self.assertIn("leaflet@1.9.4", map_html)
        self.assertIn("sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=", map_html)
        self.assertIn("tile.openstreetmap.org", map_html)
        self.assertIn("OpenStreetMap", map_html)
        self.assertIn("mapped points", map_html)
        self.assertIn("<noscript>", map_html)
        self.assertIn("document.createElement", map_html)
        self.assertIn('element.setAttribute("tabindex", "0")', map_html)
        self.assertIn('event.key !== "Enter" && event.key !== " "', map_html)
        self.assertIn("prefers-reduced-motion: reduce", map_html)
        self.assertIn('const plannedSubject = "Biology";', biology_map_html)
        nearby_html = (self.website / "dist/nearby/index.html").read_text()
        nearby_data = re.search(r'<script id="nearby-data" type="application/json">(.*?)</script>', nearby_html, re.DOTALL)
        self.assertIsNotNone(nearby_data)
        self.assertEqual({"people", "places"}, set(json.loads(nearby_data.group(1))))
        explorer_html = (self.website / "dist/explorer/index.html").read_text()
        self.assertIn('href="../nearby/">Find the winners nearest you</a>', explorer_html)

        root = ElementTree.parse(self.website / "dist/sitemap.xml").getroot()
        locations = [element.text for element in root.findall(".//{*}loc")]
        # Every planned page, plus the two pre-rendered calendar pages and the two fixture blog pages copied in unplanned.
        self.assertEqual(len(plan.jobs) + 4, len(locations))
        self.assertIn("https://example.org/awards/awards/calendar/2026/", locations)
        self.assertIn("https://example.org/awards/awards/calendar/2027/", locations)
        self.assertIn("https://example.org/awards/blog/", locations)
        self.assertIn("https://example.org/awards/blog/fixture/", locations)
        self.assertTrue((self.website / "dist/blog/fixture/index.html").exists())
        self.assertFalse((self.website / "dist/blog/posts").exists())
        self.assertIn('href="/awards/blog/">Blog</a>', (self.website / "dist/es/index.html").read_text())
        self.assertIn(
            "https://example.org/awards/nobel-prize/physics/1939/ernest-orlando-lawrence/",
            locations,
        )
        self.assertIn("https://example.org/awards/map/", locations)
        self.assertIn("https://example.org/awards/map/biology/", locations)
        self.assertIn("https://example.org/awards/nearby/", locations)
        self.assertIn("https://example.org/awards/awards/", locations)
        for path in (self.website / "dist", *(self.website / "dist").rglob("*")):
            mode = stat.S_IMODE(path.stat().st_mode)
            self.assertEqual(0o2775 if path.is_dir() else 0o644, mode, path)

        dist = self.website / "dist"
        generated = {path.resolve() for path in dist.rglob("*") if path.is_file()}
        for html_path in dist.rglob("*.html"):
            document = html_path.read_text()
            static_html = re.sub(r"<script\b[^>]*>.*?</script>", "", document, flags=re.DOTALL)
            for href in re.findall(r'href="([^"]+)"', static_html):
                if urlsplit(href).scheme or href.startswith("#"):
                    continue
                if href.startswith("/"):
                    # Only the error page links absolutely; its links carry the deployment path prefix.
                    self.assertTrue(href.startswith("/awards/"), f"{html_path}: {href}")
                    resolved = (dist / href[len("/awards/") :]).resolve()
                else:
                    resolved = (html_path.parent / href).resolve()
                target = resolved / "index.html" if href.endswith("/") else resolved
                self.assertIn(target, generated, f"{html_path}: {href}")

    def test_year_routed_prize_names_each_topic_in_the_year(self) -> None:
        rankings = [("Q3", "Japan Prize", "japan-prize", "https://example.org/japan", 80)]
        records = [
            {
                "award_record_id": "japan-1",
                "award_wikidata_qid": "Q3",
                "prize_name": "Japan Prize",
                "category": "Life Sciences",
                "year": "2000",
                "full_name": "Biology Laureate",
                "motivation": "for work in biology",
            },
            {
                "award_record_id": "japan-2",
                "award_wikidata_qid": "Q3",
                "prize_name": "Japan Prize",
                "category": "Materials and Production",
                "year": "2000",
                "full_name": "Materials Laureate",
                "motivation": "for work in materials",
            },
        ]
        database = self.create_database(rankings, records)

        build.build_site(database, "https://example.org/", self.website)

        year_html = (self.website / "dist/japan-prize/2000/index.html").read_text()
        # Two topics share one year, so neither may claim the heading; each recipient group names its own.
        self.assertIn("<title>Japan Prize 2000: Winners | PrizeAtlas</title>", year_html)
        self.assertIn('<p class="group-category">Life Sciences</p>', year_html)
        self.assertIn('<p class="group-category">Materials and Production</p>', year_html)

    def test_correction_links_carry_the_page_and_the_record_id(self) -> None:
        (self.directory / ".env").write_text("# corrections\nCORRECTIONS_EMAIL = 'fixme@example.org'\n", encoding="utf-8")
        rankings = [("Q1", "Nobel Prize", "nobel-prize", "https://example.org/nobel", 100)]
        records = [
            {
                "award_record_id": "nobel-1",
                "award_wikidata_qid": "Q1",
                "prize_name": "Nobel Prize",
                "category": "Physics",
                "year": "2024",
                "full_name": "Geoffrey Hinton",
            },
            {
                "award_record_id": "nobel-2",
                "award_wikidata_qid": "Q1",
                "prize_name": "Nobel Prize",
                "category": "Chemistry",
                "year": "2024",
                "full_name": "Second Laureate",
            },
        ]
        database = self.create_database(rankings, records)

        build.build_site(database, "https://example.org/", self.website)

        winner = (self.website / "dist/nobel-prize/physics/2024/geoffrey-hinton/index.html").read_text()
        self.assertIn("mailto:fixme%40example.org?subject=Correction%3A%20nobel-1", winner)
        self.assertIn("Page%3A%20https%3A//example.org/nobel-prize/physics/2024/geoffrey-hinton/%0ARecord%3A%20nobel-1", winner)
        # The footer reports the page it sits on and names no record.
        home = (self.website / "dist/index.html").read_text()
        self.assertIn("mailto:fixme%40example.org?subject=Correction%3A%20https%3A//example.org/", home)
        self.assertNotIn("Record%3A", home)
        # A 404 is served for arbitrary URLs, so it has no page of its own to report.
        self.assertNotIn("mailto:", (self.website / "dist/404.html").read_text())

    def test_correction_links_vanish_without_a_configured_address(self) -> None:
        rankings = [("Q1", "Nobel Prize", "nobel-prize", "https://example.org/nobel", 100)]
        records = [
            {
                "award_record_id": "nobel-1",
                "award_wikidata_qid": "Q1",
                "prize_name": "Nobel Prize",
                "category": "Physics",
                "year": "2024",
                "full_name": "Geoffrey Hinton",
            },
            {
                "award_record_id": "nobel-2",
                "award_wikidata_qid": "Q1",
                "prize_name": "Nobel Prize",
                "category": "Chemistry",
                "year": "2024",
                "full_name": "Second Laureate",
            },
        ]
        database = self.create_database(rankings, records)

        build.build_site(database, "https://example.org/", self.website)

        winner = (self.website / "dist/nobel-prize/physics/2024/geoffrey-hinton/index.html").read_text()
        self.assertNotIn("mailto:", winner)
        self.assertNotIn("Report a correction", winner)

    def test_metadata_is_unique_and_structured_data_is_safe(self) -> None:
        rankings = [("Q1", "Nobel Prize", "nobel-prize", "https://example.org/nobel", 100)]
        records = [
            {
                "award_record_id": "nobel-1",
                "award_wikidata_qid": "Q1",
                "prize_name": "Nobel Prize",
                "category": "Physics",
                "year": "2024",
                "full_name": "Geoffrey Hinton",
                "laureate_wikidata_qid": "Q92894",
                "laureate_type": "Individual",
                "birth_date": "1947-12-06",
                "birth_city": "London",
                "birth_country": "United Kingdom",
                "affiliation_name": "University of Toronto",
                # A citation that would close the JSON-LD block early if it were not escaped.
                "motivation": "for work on </script><script>alert(1)</script> networks",
            },
            {
                "award_record_id": "nobel-2",
                "award_wikidata_qid": "Q1",
                "prize_name": "Nobel Prize",
                "category": "Chemistry",
                "year": "2024",
                "full_name": "Second Laureate",
                "laureate_wikidata_qid": "Q2",
                "high_school_subject": "Chemistry",
            },
        ]
        database = self.create_database(rankings, records)

        plan = build.build_site(database, "https://example.org/", self.website)

        winner = (self.website / "dist/nobel-prize/physics/2024/geoffrey-hinton/index.html").read_text()
        self.assertIn('<meta property="og:title" content="Geoffrey Hinton — Nobel Prize for Physics, 2024 | PrizeAtlas">', winner)
        self.assertIn('<meta name="twitter:card" content="summary_large_image">', winner)
        self.assertIn('<meta property="og:url" content="https://example.org/nobel-prize/physics/2024/geoffrey-hinton/">', winner)
        self.assertIn('<meta property="og:image" content="https://example.org/static/share/default.png">', winner)
        self.assertIn("At the time: University of Toronto.", winner)

        jobs = {job.route: job for job in plan.jobs}
        self.assertEqual("nobel-1", jobs["/people/geoffrey-hinton/"].context["schema_record"].award_record_id)
        cards = {
            route: job.context["share_card"]
            for route, job in jobs.items()
            if "share_card" in job.context
        }
        self.assertEqual(
            build.ShareCard("Laureate", "Geoffrey Hinton", 1, 1, ("Physics",), "geoffrey-hinton"),
            cards["/people/geoffrey-hinton/"],
        )
        self.assertEqual(
            build.ShareCard("Prize", "Nobel Prize", 1, 2, ("Chemistry", "Physics"), "nobel-prize"),
            cards["/nobel-prize/"],
        )
        self.assertEqual(
            build.ShareCard("Institution", "University of Toronto", 1, 1, ("Physics",), "university-of-toronto"),
            cards["/affiliations/university-of-toronto/"],
        )
        image_urls = {
            "/": "default.png",
            "/people/": "laureates.png",
            "/people/geoffrey-hinton/": "laureates.png",
            "/nobel-prize/": "prize-nobel-prize.png",
            "/affiliations/": "institutions.png",
            "/affiliations/university-of-toronto/": "institutions.png",
            "/universities/": "universities.png",
            "/map/": "map.png",
            "/nearby/": "nearby.png",
        }
        for route, filename in image_urls.items():
            html = (self.website / "dist" / route.strip("/") / "index.html").read_text()
            url = f"https://example.org/static/share/{filename}"
            self.assertIn(f'<meta property="og:image" content="{url}">', html)
            self.assertIn('<meta property="og:image:width" content="1200">', html)
            self.assertIn('<meta property="og:image:height" content="630">', html)
            self.assertIn(f'<meta name="twitter:image" content="{url}">', html)
            with Image.open(self.website / "dist/static/share" / filename) as image:
                self.assertEqual(("PNG", "RGB", (1200, 630)), (image.format, image.mode, image.size))

        self.assertEqual(
            {
                "default.png",
                "institutions.png",
                "laureates.png",
                "map.png",
                "nearby.png",
                "prize-nobel-prize.png",
                "universities.png",
            },
            {path.name for path in (self.website / "dist/static/share").glob("*.png")},
        )
        person = (self.website / "dist/people/geoffrey-hinton/index.html").read_text()
        prize = (self.website / "dist/nobel-prize/index.html").read_text()
        institution = (self.website / "dist/affiliations/university-of-toronto/index.html").read_text()
        self.assertIn(
            '<meta property="og:description" content="Nobel Prize in Physics 2024 — Geoffrey Hinton">',
            person,
        )
        self.assertIn(
            '<meta property="og:description" content="Nobel Prize laureates recorded at University of Toronto.">',
            institution,
        )
        self.assertIn(
            '<meta property="og:description" content="Browse all 2 Nobel Prize laureates, 2024, by award year, '
            'with a link to every winner and the citation for each award.">',
            prize,
        )

        fallback = self.website / "dist/static/share/default.png"
        with Image.open(fallback) as image:
            self.assertEqual(("PNG", "RGB", (1200, 630)), (image.format, image.mode, image.size))
        fallback_bytes = fallback.read_bytes()
        homepage = (self.website / "dist/index.html").read_text()
        error_page = (self.website / "dist/404.html").read_text()
        self.assertNotIn('href="people/">People</a>', homepage.split("</header>", 1)[0])
        self.assertIn('href="people/">People</a>', homepage.split("<footer>", 1)[1])
        self.assertIn('<meta property="og:image" content="https://example.org/static/share/default.png">', homepage)
        self.assertIn('<meta property="og:image" content="https://example.org/static/share/default.png">', error_page)
        self.assertNotIn("Laureates recognized by the widest range of these prizes.", homepage)
        self.assertNotIn("Top Institutions", homepage)
        self.assertIn("<h2>Affiliated Institutions</h2>", homepage)
        self.assertNotIn("not by institutional quality", homepage)
        self.assertIn('href="affiliations/university-of-toronto/">University of Toronto</a>', homepage)
        build.build_site(database, "https://example.org/", self.website)
        self.assertEqual(fallback_bytes, fallback.read_bytes())

        block = winner.split('<script type="application/ld+json">')[1].split("</script>")[0]
        payload = json.loads(block)
        graph = {entry["@type"]: entry for entry in payload["@graph"]}
        self.assertEqual("Geoffrey Hinton", graph["Person"]["name"])
        self.assertEqual("https://www.wikidata.org/wiki/Q92894", graph["Person"]["sameAs"])
        self.assertEqual("1947-12-06", graph["Person"]["birthDate"])
        self.assertEqual("London, United Kingdom", graph["Person"]["birthPlace"]["name"])
        self.assertEqual("Nobel Prize for Physics, 2024", graph["Person"]["award"])
        breadcrumb_list = graph["BreadcrumbList"]["itemListElement"]
        # Every all-routed crumb survives; only the final one omits `item`.
        self.assertEqual(
            ["Home", "Nobel Prize", "Physics", "2024", "Geoffrey Hinton"],
            [entry["name"] for entry in breadcrumb_list],
        )
        self.assertEqual([1, 2, 3, 4, 5], [entry["position"] for entry in breadcrumb_list])
        self.assertEqual(
            [
                "https://example.org/",
                "https://example.org/nobel-prize/",
                "https://example.org/nobel-prize/physics/",
                "https://example.org/nobel-prize/physics/2024/",
            ],
            [entry["item"] for entry in breadcrumb_list[:-1]],
        )
        self.assertNotIn("item", breadcrumb_list[-1])
        # Citations never enter the schema, so the injected tag cannot reach the block at all.
        self.assertNotIn("alert(1)", block)

        # A field that does reach the schema is escaped, so "</script>" cannot close the block early.
        hostile = award(full_name="Test", affiliation_name="</script><script>alert(1)</script>")
        rendered = build._structured_data(
            "https://example.org/",
            build.PageJob("winner.html", "/x/", "t", "d", (), {"schema": build._laureate_schema(hostile, "https://example.org/x/")}),
        )
        self.assertNotIn("<script>", rendered)
        self.assertIn("\\u003c/script>", rendered)
        self.assertEqual("</script><script>alert(1)</script>", json.loads(rendered)["@graph"][-1]["affiliation"]["name"])

        source = award(
            ({"affiliation_name": "Second University"},),
            full_name="Test",
            affiliation_name="First University",
        )
        schema = build._laureate_schema(source, "https://example.org/x/")
        schema["affiliation"].pop()
        language = build.Language("en", "", {}, {}, {}, {}, {}, ",", ".")
        job = build.PageJob("winner.html", "/x/", "t", "d", (), {"record": source}, language)
        with self.assertRaisesRegex(build.BuildFailure, "schema affiliations differ from source"):
            build._localized_schema(job, schema)

    def test_structured_data_drops_non_routed_intermediate_breadcrumb(self) -> None:
        crumbs = (
            build.Breadcrumb("Home", "/"),
            build.Breadcrumb("Japan Prize", "/japan-prize/"),
            build.Breadcrumb("Earth Science", None),
            build.Breadcrumb("1990", "/japan-prize/1990/"),
            build.Breadcrumb("William Jason Morgan", None),
        )
        rendered = build._structured_data("https://example.org/", build.PageJob("winner.html", "/japan-prize/1990/morgan/", "t", "d", crumbs, {}))
        graph = {entry["@type"]: entry for entry in json.loads(rendered)["@graph"]}
        entries = graph["BreadcrumbList"]["itemListElement"]
        # The non-routed category is dropped from the structured trail, positions stay contiguous.
        self.assertEqual(
            ["Home", "Japan Prize", "1990", "William Jason Morgan"],
            [entry["name"] for entry in entries],
        )
        self.assertEqual([1, 2, 3, 4], [entry["position"] for entry in entries])
        self.assertEqual(
            [
                "https://example.org/",
                "https://example.org/japan-prize/",
                "https://example.org/japan-prize/1990/",
            ],
            [entry["item"] for entry in entries[:-1]],
        )
        # The final entry names the current page and must not carry a person-page item.
        self.assertNotIn("item", entries[-1])

    def test_index_pages_carry_item_list_structured_data(self) -> None:
        def item_list(route: str) -> list[dict]:
            html = (self.website / "dist" / route.strip("/") / "index.html").read_text()
            block = html.split('<script type="application/ld+json">')[1].split("</script>")[0]
            graph = {entry["@type"]: entry for entry in json.loads(block)["@graph"]}
            return graph["ItemList"]["itemListElement"]

        rankings = [("Q1", "Nobel Prize", "nobel-prize", "https://example.org/nobel", 100)]
        records = [
            {
                "award_record_id": "nobel-1",
                "award_wikidata_qid": "Q1",
                "prize_name": "Nobel Prize",
                "category": "Physics",
                "year": "2024",
                "full_name": "Geoffrey Hinton",
                "laureate_wikidata_qid": "Q92894",
                "birth_country": "United Kingdom",
                "affiliation_name": "University of Toronto",
            },
        ]
        database = self.create_database(rankings, records)
        build.build_site(database, "https://example.org/", self.website)

        self.assertEqual(
            [{"@type": "ListItem", "position": 1, "name": "Nobel Prize", "url": "https://example.org/nobel-prize/"}],
            item_list("/awards/"),
        )
        self.assertEqual(
            [
                {
                    "@type": "ListItem",
                    "position": 1,
                    "name": "Geoffrey Hinton",
                    "url": "https://example.org/people/geoffrey-hinton/",
                }
            ],
            item_list("/people/"),
        )
        self.assertEqual(
            [
                {
                    "@type": "ListItem",
                    "position": 1,
                    "name": "University of Toronto",
                    "url": "https://example.org/affiliations/university-of-toronto/",
                }
            ],
            item_list("/affiliations/"),
        )
        self.assertEqual(
            [{"@type": "ListItem", "position": 1, "name": "Physics", "url": "https://example.org/subjects/physics/"}],
            item_list("/subjects/"),
        )
        self.assertEqual(
            [
                {
                    "@type": "ListItem",
                    "position": 1,
                    "name": "United Kingdom",
                    "url": "https://example.org/countries/united-kingdom/born/",
                }
            ],
            item_list("/countries/"),
        )
        self.assertEqual(
            [
                {
                    "@type": "ListItem",
                    "position": 1,
                    "name": "Geoffrey Hinton",
                    "url": "https://example.org/nobel-prize/2024/geoffrey-hinton/",
                }
            ],
            item_list("/nobel-prize/winners/"),
        )

        # A prize with more winners than ITEM_LIST_CAP still renders every winner on the page itself, but the
        # structured-data block stays capped so the JSON-LD parsed before first paint never balloons with it.
        with mock.patch.object(website_pages, "ITEM_LIST_CAP", 1):
            many_records = records + [
                {
                    "award_record_id": "nobel-2",
                    "award_wikidata_qid": "Q1",
                    "prize_name": "Nobel Prize",
                    "category": "Chemistry",
                    "year": "2024",
                    "full_name": "Second Laureate",
                    "laureate_wikidata_qid": "Q2",
                }
            ]
            (self.directory / "awards.sqlite3").unlink()
            capped_database = self.create_database(rankings, many_records)
            build.build_site(capped_database, "https://example.org/", self.website)
            winners_html = (self.website / "dist/nobel-prize/winners/index.html").read_text()
            self.assertEqual(1, len(item_list("/nobel-prize/winners/")))
            self.assertIn(">Second Laureate</a>", winners_html)

        # The homepage has no breadcrumbs and no laureate, so it carries only the site-wide publisher and website.
        home_block = (self.website / "dist/index.html").read_text().split('<script type="application/ld+json">', 1)[1].split("</script>", 1)[0]
        self.assertEqual(["Organization", "WebSite"], [node["@type"] for node in json.loads(home_block)["@graph"]])

        # Legacy-URL redirects are noindex stubs, not pages, and carry no description.
        pages = [html for path in (self.website / "dist").rglob("*.html") if 'content="noindex"' not in (html := path.read_text())]
        descriptions = [re.search(r'name="description" content="([^"]*)"', html).group(1) for html in pages]
        self.assertEqual(len(descriptions), len(set(descriptions)), "every page needs its own description")

    def test_category_page_item_list_follows_visible_recipients_in_every_language(self) -> None:
        def item_list(route: str) -> list[dict]:
            html = (self.website / "dist" / route.strip("/") / "index.html").read_text()
            block = html.split('<script type="application/ld+json">')[1].split("</script>")[0]
            graph = {entry["@type"]: entry for entry in json.loads(block)["@graph"]}
            return graph["ItemList"]["itemListElement"]

        rankings = [("Q1", "Nobel Prize", "nobel-prize", "https://example.org/nobel", 100)]
        shared = "for foundational discoveries in machine learning"
        records = [
            {"award_record_id": "nobel-1", "award_wikidata_qid": "Q1", "prize_name": "Nobel Prize", "category": "Physics",
             "year": "2024", "full_name": "John J. Hopfield", "motivation": shared},
            {"award_record_id": "nobel-2", "award_wikidata_qid": "Q1", "prize_name": "Nobel Prize", "category": "Physics",
             "year": "2024", "full_name": "Geoffrey Hinton", "motivation": shared},
            {"award_record_id": "nobel-3", "award_wikidata_qid": "Q1", "prize_name": "Nobel Prize", "category": "Physics",
             "year": "2023", "full_name": "Pierre Agostini", "motivation": "for attosecond pulses of light"},
            {"award_record_id": "nobel-4", "award_wikidata_qid": "Q1", "prize_name": "Nobel Prize", "category": "Chemistry",
             "year": "2024", "full_name": "David Baker", "motivation": "for computational protein design"},
        ]
        plan = build.build_site(self.create_database(rankings, records), "https://example.org/", self.website)
        jobs = {(job.key, job.language.code): job for job in plan.jobs}

        # Newest year first, recipients within a year in record order: the order the page prints them.
        names = ["John J. Hopfield", "Geoffrey Hinton", "Pierre Agostini"]
        english = (self.website / "dist/nobel-prize/physics/index.html").read_text()
        visible = [
            name
            for recipients in re.findall(r'class="recipient-names">(.*?)</p>', english, re.DOTALL)
            for name in re.findall(r">([^<]+)</a>", recipients)
        ]
        self.assertEqual(names, visible)
        self.assertEqual(
            [
                {"@type": "ListItem", "position": 1, "name": "John J. Hopfield", "url": "https://example.org/nobel-prize/physics/2024/john-j-hopfield/"},
                {"@type": "ListItem", "position": 2, "name": "Geoffrey Hinton", "url": "https://example.org/nobel-prize/physics/2024/geoffrey-hinton/"},
                {"@type": "ListItem", "position": 3, "name": "Pierre Agostini", "url": "https://example.org/nobel-prize/physics/2023/pierre-agostini/"},
            ],
            item_list("/nobel-prize/physics/"),
        )
        # Every language keeps the personal names and points each entry at its own localized award page.
        for code in build.LANGUAGE_CODES:
            category = jobs[("category:Q1:physics", code)]
            expected = [
                build.public_url("https://example.org/", jobs[(f"winner:{record_id}", code)].route)
                for record_id in ("nobel-1", "nobel-2", "nobel-3")
            ]
            entries = item_list(category.route)
            self.assertEqual(names, [entry["name"] for entry in entries], code)
            self.assertEqual(expected, [entry["url"] for entry in entries], code)

        with mock.patch.object(website_pages, "ITEM_LIST_CAP", 2):
            (self.directory / "awards.sqlite3").unlink()
            build.build_site(self.create_database(rankings, records), "https://example.org/", self.website)
            self.assertEqual(names[:2], [entry["name"] for entry in item_list("/nobel-prize/physics/")])
            self.assertIn(">Pierre Agostini</a>", (self.website / "dist/nobel-prize/physics/index.html").read_text())

    def test_nobel_prize_hub_description_names_the_covered_prizes(self) -> None:
        def description(route: str) -> str:
            html = (self.website / "dist" / route.strip("/") / "index.html").read_text()
            return re.search(r'name="description" content="([^"]*)"', html).group(1)

        rankings = [
            ("Q7191", "Nobel Prize", "nobel-prize", "https://example.org/nobel", 100),
            ("Q28835", "Fields Medal", "fields-medal", "https://example.org/fields", 90),
        ]
        records = [
            {"award_record_id": "nobel-1", "award_wikidata_qid": "Q7191", "prize_name": "Nobel Prize", "category": "Physics",
             "year": "2024", "full_name": "Geoffrey Hinton"},
            {"award_record_id": "fields-1", "award_wikidata_qid": "Q28835", "prize_name": "Fields Medal", "category": "",
             "year": "2022", "full_name": "Maryna Viazovska"},
        ]
        build.build_site(self.create_database(rankings, records), "https://example.org/", self.website, en_only=True)

        self.assertEqual(
            "Browse all 1 Nobel Prize laureates in Physics, Chemistry, and Physiology or Medicine, 2024, by award year, "
            "with the citation for each award.",
            description("/nobel-prize/"),
        )
        self.assertEqual(
            "Browse all 1 Fields Medal laureates, 2022, by award year, with a link to every winner and the citation for each award.",
            description("/fields-medal/"),
        )

    def test_shared_citation_prints_once_and_year_pages_link_neighbours(self) -> None:
        rankings = [("Q1", "Nobel Prize", "nobel-prize", "https://example.org/nobel", 100)]
        shared = "for foundational discoveries in machine learning"
        records = [
            {
                "award_record_id": "nobel-1",
                "award_wikidata_qid": "Q1",
                "prize_name": "Nobel Prize",
                "category": "Physics",
                "year": "2024",
                "full_name": "John J. Hopfield",
                "motivation": shared,
            },
            {
                "award_record_id": "nobel-2",
                "award_wikidata_qid": "Q1",
                "prize_name": "Nobel Prize",
                "category": "Physics",
                "year": "2024",
                "full_name": "Geoffrey Hinton",
                "motivation": shared,
            },
            {
                "award_record_id": "nobel-3",
                "award_wikidata_qid": "Q1",
                "prize_name": "Nobel Prize",
                "category": "Physics",
                "year": "2023",
                "full_name": "Solo Laureate",
                "motivation": "for something else entirely",
            },
            {
                "award_record_id": "nobel-4",
                "award_wikidata_qid": "Q1",
                "prize_name": "Nobel Prize",
                "category": "Chemistry",
                "year": "2024",
                "full_name": "Other Category",
            },
        ]
        database = self.create_database(rankings, records)

        build.build_site(database, "https://example.org/", self.website)

        # Two laureates share one citation, so it appears once on both the category and the year page.
        category_html = (self.website / "dist/nobel-prize/physics/index.html").read_text()
        self.assertEqual(1, category_html.count(shared))
        self.assertIn("John J. Hopfield", category_html)
        self.assertIn("Geoffrey Hinton", category_html)

        year_html = (self.website / "dist/nobel-prize/physics/2024/index.html").read_text()
        self.assertEqual(1, year_html.count(shared))
        # 2024 is the latest Physics year, so it links back to 2023 and offers no next link.
        self.assertIn('href="../2023/"', year_html)
        self.assertNotIn('rel="next"', year_html)
        self.assertIn('rel="next"', (self.website / "dist/nobel-prize/physics/2023/index.html").read_text())
        # Chemistry has a single year, so its year page has no neighbours at all.
        self.assertNotIn("<nav class=\"pagination\"", (self.website / "dist/nobel-prize/chemistry/2024/index.html").read_text())

        hinton = (self.website / "dist/nobel-prize/physics/2024/geoffrey-hinton/index.html").read_text()
        self.assertIn("Shared with", hinton)
        self.assertIn('href="../john-j-hopfield/"', hinton)
        # A sole recipient has nobody to share with.
        self.assertNotIn("Shared with", (self.website / "dist/nobel-prize/physics/2023/solo-laureate/index.html").read_text())

    def test_person_pages_merge_awards_by_laureate_qid(self) -> None:
        rankings = [
            ("Q1", "Nobel Prize", "nobel-prize", "https://example.org/nobel", 100),
            ("Q2", "Wolf Prize", "wolf-prize", "https://example.org/wolf", 90),
        ]
        records = [
            {
                "award_record_id": "wolf-1",
                "award_wikidata_qid": "Q2",
                "prize_name": "Wolf Prize",
                "category": "Medicine",
                "year": "2011",
                "full_name": "Shinya Yamanaka",
                "laureate_wikidata_qid": "Q188345",
                "sex": "Male",
            },
            {
                "award_record_id": "nobel-1",
                "award_wikidata_qid": "Q1",
                "prize_name": "Nobel Prize",
                "category": "Medicine",
                "year": "2012",
                "full_name": "Shinya Yamanaka",
                "laureate_wikidata_qid": "Q188345",
            },
            {
                "award_record_id": "nobel-2",
                "award_wikidata_qid": "Q1",
                "prize_name": "Nobel Prize",
                "category": "Physics",
                "year": "2012",
                "full_name": "Unlinked Laureate",
            },
            *(
                {
                    "award_record_id": f"{prize}-long",
                    "award_wikidata_qid": qid,
                    "prize_name": name,
                    "category": "Medicine",
                    "year": "2013",
                    "full_name": "Bartholomew Montgomery-Fitzwilliam",
                    "laureate_wikidata_qid": "Q999",
                }
                for prize, qid, name in (("wolf", "Q2", "Wolf Prize"), ("nobel", "Q1", "Nobel Prize"))
            ),
        ]
        database = self.create_database(rankings, records)

        plan = build.build_site(database, "https://example.org/", self.website)

        self.assertEqual(2, plan.person_count)
        # A title that would run past 60 characters gives up " & Other Awards" first.
        long_html = (self.website / "dist/people/bartholomew-montgomery-fitzwilliam/index.html").read_text()
        self.assertIn("<title>Bartholomew Montgomery-Fitzwilliam — Nobel Prize 2013 | PrizeAtlas</title>", long_html)
        person = self.website / "dist/people/shinya-yamanaka/index.html"
        person_html = person.read_text()
        # The title names the most prestigious prize and its year, not every prize.
        self.assertIn("<title>Shinya Yamanaka — Nobel Prize 2012 &amp; Other Awards | PrizeAtlas</title>", person_html)
        # The most recent award leads the list.
        self.assertIn("Male</p>", person_html)
        awards_html = person_html.split('<ol class="person-awards">', 1)[1]
        self.assertLess(awards_html.index("Nobel Prize"), awards_html.index("Wolf Prize"))
        # Wolf Prize has a single category here, so it is not category-routed; Nobel has two and is.
        self.assertIn('href="../../wolf-prize/2011/shinya-yamanaka/"', person_html)
        self.assertIn('href="../../nobel-prize/medicine/2012/shinya-yamanaka/"', person_html)

        linked = (self.website / "dist/nobel-prize/medicine/2012/shinya-yamanaka/index.html").read_text()
        self.assertIn('href="../../../../people/shinya-yamanaka/">Shinya Yamanaka</a>', linked)
        self.assertIn(">Wikipedia <span", linked)
        # A record without a laureate QID cannot be merged, so it gets no person page and no link.
        unlinked = (self.website / "dist/nobel-prize/physics/2012/unlinked-laureate/index.html").read_text()
        self.assertNotIn('href="../../../../people/unlinked-laureate/"', unlinked)
        self.assertFalse((self.website / "dist/people/unlinked-laureate").exists())

        index_html = (self.website / "dist/people/index.html").read_text()
        self.assertIn('href="shinya-yamanaka/"', index_html)
        # The footer People link resolves from nested pages.
        self.assertIn('href="../people/"', (self.website / "dist/nobel-prize/index.html").read_text())
        self.assertIn('href="../../../../people/"', linked)

    def test_ambiguous_laureate_identity_fails_the_build(self) -> None:
        shared_qid = [
            {
                "award_record_id": "nobel-1",
                "award_wikidata_qid": "Q1",
                "prize_name": "Nobel Prize",
                "year": "1962",
                "full_name": "Francis Harry Compton Crick",
                "laureate_wikidata_qid": "Q123280",
            },
            {
                "award_record_id": "nobel-2",
                "award_wikidata_qid": "Q1",
                "prize_name": "Nobel Prize",
                "year": "1963",
                "full_name": "F.H.C. Crick",
                "laureate_wikidata_qid": "Q123280",
            },
        ]
        with self.assertRaises(build.BuildFailure) as caught:
            build.person_routes([build.AwardRecord(*(record.get(column, "") for column in build.AWARD_COLUMNS)) for record in shared_qid])
        self.assertIn("two names", str(caught.exception))

        colliding = [
            {**shared_qid[0], "laureate_wikidata_qid": "Q1000", "full_name": "Renée Descartes"},
            {**shared_qid[1], "laureate_wikidata_qid": "Q2000", "full_name": "Renee Descartes"},
        ]
        with self.assertRaises(build.BuildFailure) as caught:
            build.person_routes([build.AwardRecord(*(record.get(column, "") for column in build.AWARD_COLUMNS)) for record in colliding])
        self.assertIn("duplicate person slug", str(caught.exception))

    def test_people_index_paginates_and_lists_everyone_once(self) -> None:
        rankings = [("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100)]
        records = [
            {
                "award_record_id": f"record-{number:03d}",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2000",
                "full_name": f"Laureate Number{number:03d}",
                "laureate_wikidata_qid": f"Q{number}",
            }
            for number in range(1, 251)
        ]
        database = self.create_database(rankings, records)

        with mock.patch.object(website_pages, "PEOPLE_PER_PAGE", 100):
            plan = build.build_site(database, "https://example.org/", self.website)

        self.assertEqual(250, plan.person_count)
        first = (self.website / "dist/people/index.html").read_text()
        third = (self.website / "dist/people/page-3/index.html").read_text()
        self.assertIn('href="page-2/"', first)
        self.assertNotIn("rel=\"prev\"", first)
        self.assertIn('href="../"', third)
        self.assertNotIn("rel=\"next\"", third)

        listed = []
        for page in (self.website / "dist/people/index.html", *sorted((self.website / "dist/people").glob("page-*/index.html"))):
            body = page.read_text().split('class="people-index"')[1].split("</ul>")[0]
            listed.extend(re.findall(r'<li>\s*<a href="([^"]+)"', body))
        self.assertEqual(250, len(listed))
        self.assertEqual(250, len(set(listed)))

    def test_country_tabs_split_people_and_recorded_institutions(self) -> None:
        rankings = [("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100)]
        records = [
            {
                "award_record_id": "alice-one",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2000",
                "full_name": "Alice Alpha",
                "laureate_wikidata_qid": "Q100",
                "birth_country": "Belgium",
                "affiliation_name": "University One",
                "affiliation_country": "United States",
            },
            {
                "award_record_id": "alice-two",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2001",
                "full_name": "Alice Alpha",
                "laureate_wikidata_qid": "Q100",
                "birth_country": "Belgium",
                "affiliation_name": "University One",
                "affiliation_country": "United States",
            },
            {
                "award_record_id": "bob",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2002",
                "full_name": "Bob Beta",
                "laureate_wikidata_qid": "Q200",
                "birth_country": "Belgium",
                "affiliation_name": "Belgian Academy",
                "affiliation_country": "Belgium",
            },
            {
                "award_record_id": "carol",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2003",
                "full_name": "Carol Gamma",
                "laureate_wikidata_qid": "Q300",
                "birth_country": "Canada",
                "affiliation_name": "Joint Institute; Partner Lab",
                "affiliation_country": "Canada",
            },
            {
                "award_record_id": "dave",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2004",
                "full_name": "Dave Delta",
                "laureate_wikidata_qid": "Q400",
                "birth_country": "Canada",
                "affiliation_name": "University One",
                "affiliation_city": "Boston",
                "affiliation_country": "United States",
                "affiliation_coordinates": "-71.0589,42.3601",
            },
        ]
        # The second country of a multi-country award is a second affiliation row, not a ";" inside one.
        extras = {
            "alice-one": [{"affiliation_name": "University One", "affiliation_country": "Belgium"}],
            "alice-two": [{"affiliation_name": "University One", "affiliation_country": "Belgium"}],
            "carol": [{"affiliation_name": "Joint Institute; Partner Lab", "affiliation_country": "Switzerland"}],
        }
        database = self.create_database(rankings, records, extras)

        build.build_site(database, "https://example.org/", self.website)

        born_belgium = (self.website / "dist/countries/belgium/born/index.html").read_text()
        awarded_belgium = (self.website / "dist/countries/belgium/awarded/index.html").read_text()
        died_belgium = (self.website / "dist/countries/belgium/died/index.html").read_text()
        timeline_belgium = (self.website / "dist/countries/belgium/timeline/index.html").read_text()
        legacy_awarded = (self.website / "dist/countries/awarded/belgium/index.html").read_text()
        people = (self.website / "dist/countries/index.html").read_text()
        institutions = (self.website / "dist/countries/affiliations/index.html").read_text()
        belgium = (self.website / "dist/countries/affiliations/belgium/index.html").read_text()
        canada = (self.website / "dist/countries/affiliations/canada/index.html").read_text()
        switzerland = (self.website / "dist/countries/affiliations/switzerland/index.html").read_text()
        united_states = (self.website / "dist/countries/affiliations/united-states/index.html").read_text()
        cities = (self.website / "dist/countries/cities/index.html").read_text()
        cities_per_capita = (self.website / "dist/countries/cities-per-capita/index.html").read_text()
        boston = (self.website / "dist/countries/cities/boston-united-states/index.html").read_text()
        sitemap = (self.website / "dist/sitemap.xml").read_text()

        # Born, Awarded, and Died lists flag each country; the Cities lists flag each city's country.
        flag = '<img class="flag" width="20" height="15" src="/static/flags/{}.svg" alt="" loading="lazy">'
        self.assertIn(flag.format("be") + "Belgium</a>", people)
        self.assertIn(flag.format("us") + "United States</a>", (self.website / "dist/countries/awarded/index.html").read_text())
        self.assertIn(flag.format("us") + "Boston, United States</a>", cities)
        self.assertIn('<span>' + flag.format("us"), cities_per_capita)
        llms = (self.website / "dist/llms.txt").read_text()

        self.assertIn('href="affiliations/">Institutions</a>', people)
        self.assertLess(born_belgium.index("Alice Alpha"), born_belgium.index("Bob Beta"))
        self.assertIn('href="../">Born</a>', institutions)
        self.assertIn('aria-current="page">Institutions</a>', institutions)
        self.assertLess(institutions.index(">Belgium</a>"), institutions.index(">Canada</a>"))
        self.assertIn(">2</span>", institutions)
        self.assertEqual(1, belgium.count(">University One</a>"))
        self.assertIn(">Belgian Academy</a>", belgium)
        self.assertIn(">Joint Institute; Partner Lab</a>", canada)
        self.assertIn(">Joint Institute; Partner Lab</a>", switzerland)
        # Country detail tabs stay inside the country; heading comes first, global tabs are gone.
        self.assertLess(awarded_belgium.index("<h1>Belgium</h1>"), awarded_belgium.index('href="../born/">Born</a>'))
        self.assertIn('href="./" aria-current="page">Awarded</a>', awarded_belgium)
        self.assertIn('href="../died/">Died</a>', awarded_belgium)
        self.assertNotIn("Cities %", awarded_belgium)
        self.assertIn('href="../../awarded/">All countries</a>', awarded_belgium)
        self.assertIn('href="../timeline/">Timeline</a>', awarded_belgium)
        self.assertIn('href="./" aria-current="page">Timeline</a>', timeline_belgium)
        self.assertIn('href="../awarded/">Awarded</a>', timeline_belgium)
        self.assertIn("No recipients recorded for this view.", died_belgium)
        self.assertIn('href="belgium/born/"', people)
        # Pre-20261108 view-first URLs are static redirects, kept out of the sitemap.
        self.assertIn('url=../../belgium/awarded/', legacy_awarded)
        self.assertIn('<link rel="canonical" href="https://example.org/countries/belgium/awarded/">', legacy_awarded)
        self.assertIn('url=born/', (self.website / "dist/countries/canada/index.html").read_text())
        self.assertIn("<loc>https://example.org/countries/belgium/awarded/</loc>", sitemap)
        self.assertNotIn("<loc>https://example.org/countries/belgium/</loc>", sitemap)
        self.assertNotIn("<loc>https://example.org/countries/awarded/belgium/</loc>", sitemap)
        self.assertTrue((self.website / "dist/es/paises/belgica/nacidos/index.html").is_file())
        self.assertIn("url=../../belgica/premiados/", (self.website / "dist/es/paises/premiados/belgica/index.html").read_text())
        self.assertTrue((self.website / "dist/ja/countries/belgium/timeline/index.html").is_file())
        # Timeline: one row per award, newest first, born or based in Belgium.
        self.assertLess(timeline_belgium.index("Bob Beta"), timeline_belgium.index("Alice Alpha"))
        self.assertEqual(2, timeline_belgium.count(">Alice Alpha</a>"))
        self.assertNotIn("Carol Gamma", timeline_belgium)
        self.assertIn('<span class="subject-badge">Born</span> <span class="subject-badge">Based</span>', timeline_belgium)
        self.assertTrue((self.website / "dist/affiliations/university-one/index.html").is_file())
        # Counts are scoped to the country: University One holds two laureates in the US but only one in Belgium.
        self.assertRegex(united_states, r"(?s)>University One</a>.*?rank-count[^>]*>2<")
        self.assertRegex(belgium, r"(?s)>University One</a>.*?rank-count[^>]*>1<")
        # The city recorded for the institution in this country rides on the row.
        self.assertIn("Boston", united_states)
        self.assertRegex(united_states, r"(?s)1 institution ·\s*2 laureates ·\s*1 city")
        self.assertIn('href="./" aria-current="page">Cities</a>', cities)
        self.assertIn('href="../cities-per-capita/">Cities %</a>', cities)
        self.assertIn('aria-current="page">Cities %</a>', cities_per_capita)
        self.assertIn("Boston, United States", cities_per_capita)
        self.assertIn('href="../">All cities</a>', boston)
        self.assertIn('href="../../../people/dave-delta/"', boston)
        self.assertIn("https://example.org/countries/cities/boston-united-states/", sitemap)
        self.assertIn("[Cities](https://example.org/countries/cities/)", llms)

    def test_city_places_group_qid_linked_affiliations_by_city_and_country(self) -> None:
        records = [
            award(
                award_record_id="alice-one",
                year="2000",
                full_name="Alice Alpha",
                laureate_wikidata_qid="Q1",
                affiliation_city="Boston",
                affiliation_country="United States",
                affiliation_coordinates="-71.0589,42.3601",
            ),
            award(
                award_record_id="alice-two",
                year="2001",
                full_name="Alice Alpha",
                laureate_wikidata_qid="Q1",
                affiliation_city="Boston",
                affiliation_country="United States",
                affiliation_coordinates="-71.0600,42.3600",
                extras=(
                    {
                        "affiliation_city": "Cambridge",
                        "affiliation_country": "United States",
                        "affiliation_coordinates": "-71.1097,42.3736",
                    },
                ),
            ),
            award(
                award_record_id="bob",
                year="2002",
                full_name="Bob Beta",
                laureate_wikidata_qid="Q2",
                affiliation_city="Cambridge",
                affiliation_country="United Kingdom",
                affiliation_coordinates="0.1218,52.2053",
            ),
            award(
                award_record_id="carol",
                year="2003",
                full_name="Carol Gamma",
                laureate_wikidata_qid="Q3",
                affiliation_city="Cambridge",
                affiliation_country="United States",
                affiliation_coordinates="-71.1100,42.3740",
                extras=(
                    {
                        "affiliation_city": "Boston",
                        "affiliation_country": "United States",
                        "affiliation_coordinates": "-71.0590,42.3600",
                    },
                ),
            ),
        ]
        routes = build.person_routes(records)
        people = build.plan_people(records, routes, {record.award_record_id: "/award/" for record in records}, {"Physics": 0})

        cities = build.plan_city_places(records, people)

        self.assertEqual(
            ["Boston, United States", "Cambridge, United States", "Cambridge, United Kingdom"],
            [city.name for city in cities],
        )
        self.assertEqual([2, 2, 1], [len(city.people) for city in cities])
        self.assertEqual(
            ["/countries/cities/boston-united-states/", "/countries/cities/cambridge-united-states/", "/countries/cities/cambridge-united-kingdom/"],
            [city.route for city in cities],
        )
        self.assertEqual(["Alice Alpha", "Carol Gamma"], [person.name for person in cities[0].people])

        missing_point = award(
            award_record_id="missing-point",
            year="2004",
            full_name="Missing Point",
            laureate_wikidata_qid="Q4",
            affiliation_city="Paris",
            affiliation_country="France",
        )
        with self.assertRaisesRegex(build.BuildFailure, "record_id=missing-point field=affiliation_coordinates"):
            build.plan_city_places([missing_point], build.plan_people([missing_point], build.person_routes([missing_point]), {"missing-point": "/"}, {"Physics": 0}))

    def test_second_affiliation_places_one_award_under_both_institutions(self) -> None:
        rankings = [("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100)]
        records = [
            {
                "award_record_id": "shared-one",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2000",
                "full_name": "Alice Alpha",
                "laureate_wikidata_qid": "Q100",
                "birth_country": "Japan",
                "affiliation_name": "Paris Institute",
                "affiliation_city": "Paris",
                "affiliation_country": "France",
                "affiliation_coordinates": "2.3522,48.8566",
            }
        ]
        extras = {
            "shared-one": [
                {
                    "affiliation_name": "Boston Institute",
                    "affiliation_city": "Boston",
                    "affiliation_country": "United States",
                    "affiliation_coordinates": "-71.0589,42.3601",
                }
            ]
        }
        database = self.create_database(rankings, records, extras)

        build.build_site(database, "https://example.org/", self.website)

        winner = (self.website / "dist/test-prize/2000/alice-alpha/index.html").read_text()
        # Position orders the affiliations, so the flat row is named before the one from the extras table.
        self.assertIn(">Paris Institute</a>", winner)
        self.assertIn(">Boston Institute</a>", winner)
        self.assertLess(winner.index("Paris Institute"), winner.index("Boston Institute"))
        # A small flag sits beside the birth country and beside each affiliation's place.
        self.assertIn('<dd><img class="flag" width="20" height="15" src="/static/flags/jp.svg" alt="" loading="lazy">', winner)
        self.assertIn('<p class="place"><img class="flag" width="20" height="15" src="/static/flags/fr.svg" alt="" loading="lazy">Paris, France</p>', winner)
        self.assertIn('<p class="place"><img class="flag" width="20" height="15" src="/static/flags/us.svg" alt="" loading="lazy">Boston, United States</p>', winner)

        # One award, two recorded institutions: neither ranking under-counts it.
        paris = (self.website / "dist/affiliations/paris-institute/index.html").read_text()
        boston = (self.website / "dist/affiliations/boston-institute/index.html").read_text()
        self.assertIn('href="../../test-prize/2000/alice-alpha/">Alice Alpha</a>', paris)
        self.assertIn('href="../../test-prize/2000/alice-alpha/">Alice Alpha</a>', boston)

        # Each institution is placed by its own affiliation row, so neither country page borrows the other's city.
        france = (self.website / "dist/countries/affiliations/france/index.html").read_text()
        united_states = (self.website / "dist/countries/affiliations/united-states/index.html").read_text()
        self.assertIn(">Paris Institute</a>", france)
        self.assertIn("Paris", france)
        self.assertNotIn("Boston", france)
        self.assertIn(">Boston Institute</a>", united_states)
        self.assertIn("Boston", united_states)
        self.assertNotIn("Paris", united_states)

        # The institution ranking and its by-country view flag each row by the country recorded for it.
        flag = '<img class="flag" width="20" height="15" src="/static/flags/{}.svg" alt="" loading="lazy">'
        institutions = (self.website / "dist/affiliations/index.html").read_text()
        self.assertIn(flag.format("fr") + "Paris Institute</a>", institutions)
        self.assertIn(flag.format("us") + "Boston Institute</a>", institutions)
        by_country = (self.website / "dist/countries/affiliations/index.html").read_text()
        self.assertIn(flag.format("fr") + "France</a>", by_country)
        self.assertIn(flag.format("us") + "United States</a>", by_country)

    def test_repeated_parent_affiliation_counts_one_share_card_award(self) -> None:
        rankings = [("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100)]
        records = [
            {
                "award_record_id": "shared-one",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2000",
                "full_name": "Alice Alpha",
                "laureate_wikidata_qid": "Q100",
                "affiliation_name": "University One",
                "affiliation_sub_name": "Department One",
            }
        ]
        extras = {
            "shared-one": [{"affiliation_name": "University One", "affiliation_sub_name": "Department Two"}],
        }
        database = self.create_database(rankings, records, extras)

        plan = build.build_site(database, "https://example.org/", self.website)

        job = next(job for job in plan.jobs if job.route == "/affiliations/university-one/")
        self.assertEqual(1, job.context["share_card"].award_count)
        page = (self.website / "dist/affiliations/university-one/index.html").read_text()
        self.assertIn("1 recorded award.", page)

    def test_affiliation_ranking_discloses_units_after_the_first_three(self) -> None:
        rankings = [("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100)]
        records = [
            {
                "award_record_id": f"one-{index}",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2000",
                "full_name": f"One Person {index}",
                "laureate_wikidata_qid": f"Q10{index}",
                "affiliation_name": "University One",
                "affiliation_sub_name": f"Unit {letter}",
            }
            for index, letter in enumerate("ABCDE", start=1)
        ]
        records.extend(
            {
                "award_record_id": f"three-{index}",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2000",
                "full_name": f"Three Person {index}",
                "laureate_wikidata_qid": f"Q20{index}",
                "affiliation_name": "University Three",
                "affiliation_sub_name": f"Unit {letter}",
            }
            for index, letter in enumerate("ABC", start=1)
        )
        records.append(
            {
                "award_record_id": "unitless",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2000",
                "full_name": "Unitless Person",
                "laureate_wikidata_qid": "Q301",
                "affiliation_name": "Unitless Institute",
            }
        )
        database = self.create_database(rankings, records)

        build.build_site(database, "https://example.org/", self.website)

        page = (self.website / "dist/affiliations/index.html").read_text()
        one_start = page.index('href="university-one/"')
        three_start = page.index('href="university-three/"')
        unitless_start = page.index('href="unitless-institute/"')
        one = page[one_start:three_start]
        three = page[three_start:unitless_start]
        unitless = page[unitless_start:page.index("</ol>", unitless_start)]

        visible, disclosure = one.split('<details class="rank-units-more">', 1)
        hidden = disclosure.split("</details>", 1)[0]
        self.assertLess(visible.index("Unit A"), visible.index("Unit B"))
        self.assertLess(visible.index("Unit B"), visible.index("Unit C"))
        self.assertNotIn("Unit D", visible)
        self.assertNotIn("Unit E", visible)
        self.assertIn("<summary>+ 2 more</summary>", hidden)
        self.assertLess(hidden.index("Unit D"), hidden.index("Unit E"))
        self.assertRegex(one, r'rank-count[^>]*>5<')

        self.assertNotIn("<details", three)
        self.assertLess(three.index("Unit A"), three.index("Unit B"))
        self.assertLess(three.index("Unit B"), three.index("Unit C"))
        self.assertNotIn("rank-units", unitless)
        self.assertNotIn("<details", unitless)
        self.assertRegex(unitless, r'rank-count[^>]*>1<')

    def test_university_pages_include_only_classified_universities(self) -> None:
        rankings = [("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100)]
        records = [
            {
                "award_record_id": "university-one",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2000",
                "full_name": "Alice Alpha",
                "laureate_wikidata_qid": "Q100",
                "affiliation_name": "University One",
                "affiliation_country": "United States",
                "affiliation_wikidata_qid": "Q10",
            },
            {
                "award_record_id": "institute-one",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2001",
                "full_name": "Bob Beta",
                "laureate_wikidata_qid": "Q200",
                "affiliation_name": "Institute One",
                "affiliation_country": "United States",
                "affiliation_wikidata_qid": "Q20",
            },
            {
                "award_record_id": "university-two",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2002",
                "full_name": "Carol Gamma",
                "laureate_wikidata_qid": "Q300",
                "affiliation_name": "University Two",
                "affiliation_country": "Belgium",
                "affiliation_wikidata_qid": "Q30",
            },
        ]
        database = self.create_database(
            rankings,
            records,
            profiles=[("Q10", "university"), ("Q20", "institute"), ("Q30", "university")],
        )

        build.build_site(database, "https://example.org/", self.website)

        overall = (self.website / "dist/universities/index.html").read_text()
        countries = (self.website / "dist/universities/countries/index.html").read_text()
        institutions = (self.website / "dist/affiliations/index.html").read_text()
        sitemap = (self.website / "dist/sitemap.xml").read_text()
        llms = (self.website / "dist/llms.txt").read_text()

        self.assertIn("Universities with the most award-winning laureates", overall)
        self.assertIn(">University One</a>", overall)
        self.assertIn(">University Two</a>", overall)
        self.assertNotIn(">Institute One</a>", overall)
        self.assertIn(">University One</a>", countries)
        self.assertIn(">University Two</a>", countries)
        self.assertNotIn(">Institute One</a>", countries)
        self.assertIn('href="../universities/">Universities</a>', institutions)
        self.assertIn("https://example.org/universities/", sitemap)
        self.assertIn("https://example.org/universities/countries/", sitemap)
        self.assertIn("[Universities](https://example.org/universities/)", llms)

    def test_subject_institutions_tab_ranks_by_in_subject_laureates(self) -> None:
        rankings = [("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100)]
        records = [
            {
                "award_record_id": "bio-one",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2000",
                "full_name": "Alice Alpha",
                "laureate_wikidata_qid": "Q100",
                "high_school_subject": "Biology",
                "affiliation_name": "University One",
                "affiliation_city": "Boston",
                "affiliation_country": "United States",
                "affiliation_coordinates": "-71.0589,42.3601",
            },
            {
                "award_record_id": "bio-two",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2001",
                "full_name": "Bob Beta",
                "laureate_wikidata_qid": "Q200",
                "high_school_subject": "Biology",
                "affiliation_name": "University One",
                "affiliation_city": "Boston",
                "affiliation_country": "United States",
                "affiliation_coordinates": "-71.0600,42.3600",
            },
            {
                "award_record_id": "physics-one",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2002",
                "full_name": "Carol Gamma",
                "laureate_wikidata_qid": "Q300",
                "high_school_subject": "Physics",
                "affiliation_name": "University One",
                "affiliation_city": "Boston",
                "affiliation_country": "United States",
                "affiliation_coordinates": "-71.0570,42.3610",
            },
            {
                "award_record_id": "bio-three",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2003",
                "full_name": "Dave Delta",
                "laureate_wikidata_qid": "Q400",
                "high_school_subject": "Biology",
                "affiliation_name": "Second Institute",
                "affiliation_city": "Oslo",
                "affiliation_country": "Norway",
                "affiliation_coordinates": "10.7522,59.9139",
            },
        ]
        database = self.create_database(rankings, records)

        build.build_site(database, "https://example.org/", self.website)

        biology = (self.website / "dist/subjects/biology/index.html").read_text()
        biology_institutions = (self.website / "dist/subjects/biology/affiliations/index.html").read_text()
        physics_institutions = (self.website / "dist/subjects/physics/affiliations/index.html").read_text()

        self.assertIn('href="affiliations/">Institutions</a>', biology)
        self.assertIn('href="../">People</a>', biology_institutions)
        self.assertIn('aria-current="page">Institutions</a>', biology_institutions)
        # Ranked by laureates within the subject, so the two-laureate institution leads.
        self.assertLess(
            biology_institutions.index(">University One</a>"),
            biology_institutions.index(">Second Institute</a>"),
        )
        self.assertRegex(biology_institutions, r"(?s)>University One</a>.*?rank-count[^>]*>2<")
        # The same institution holds one laureate in Physics, never its worldwide three.
        self.assertRegex(physics_institutions, r"(?s)>University One</a>.*?rank-count[^>]*>1<")
        self.assertIn("Boston, United States", biology_institutions)
        self.assertNotIn(">Second Institute</a>", physics_institutions)

    def test_subject_pages_and_badges(self) -> None:
        rankings = [("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100)]
        records = [
            {
                "award_record_id": "math-alice",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2000",
                "full_name": "Alice Alpha",
                "laureate_wikidata_qid": "Q100",
                "high_school_subject": "Math",
            },
            {
                "award_record_id": "computer-alice",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2001",
                "full_name": "Alice Alpha",
                "laureate_wikidata_qid": "Q100",
                "high_school_subject": "CS",
            },
            {
                "award_record_id": "math-bob-one",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2002",
                "full_name": "Bob Beta",
                "laureate_wikidata_qid": "Q200",
                "high_school_subject": "Math",
            },
            {
                "award_record_id": "math-bob-two",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2003",
                "full_name": "Bob Beta",
                "laureate_wikidata_qid": "Q200",
                "high_school_subject": "Math",
            },
        ]
        database = self.create_database(rankings, records)

        plan = build.build_site(database, "https://example.org/awards/", self.website)

        self.assertEqual(2, plan.subject_count)
        index = (self.website / "dist/subjects/index.html").read_text()
        self.assertLess(index.index("Math"), index.index("CS"))
        math = (self.website / "dist/subjects/math/index.html").read_text()
        self.assertLess(math.index("Bob Beta"), math.index("Alice Alpha"))
        self.assertIn("2 awards", math)
        alice = (self.website / "dist/people/alice-alpha/index.html").read_text()
        self.assertIn('href="../../subjects/math/"', alice)
        self.assertIn('href="../../subjects/cs/"', alice)
        locations = [element.text for element in ElementTree.parse(self.website / "dist/sitemap.xml").getroot().findall(".//{*}loc")]
        self.assertIn("https://example.org/awards/subjects/", locations)
        self.assertIn("https://example.org/awards/subjects/math/", locations)
        self.assertIn("https://example.org/awards/subjects/cs/", locations)

    def test_subject_recent_pages_group_three_calendar_years_by_prize_and_recipient(self) -> None:
        rankings = [
            ("Q1", "Zeta Prize", "zeta-prize", "https://example.org/zeta", 100),
            ("Q2", "Alpha Prize", "alpha-prize", "https://example.org/alpha", 50),
        ]
        records = [
            {
                "award_record_id": "math-old",
                "award_wikidata_qid": "Q1",
                "prize_name": "Zeta Prize",
                "year": "2022",
                "full_name": "Old Recipient",
                "laureate_wikidata_qid": "Q100",
                "high_school_subject": "Math",
            },
            {
                "award_record_id": "math-2023",
                "award_wikidata_qid": "Q1",
                "prize_name": "Zeta Prize",
                "year": "2023",
                "full_name": "Third Year Recipient",
                "laureate_wikidata_qid": "Q200",
                "high_school_subject": "Math",
            },
            {
                "award_record_id": "math-2024",
                "award_wikidata_qid": "Q1",
                "prize_name": "Zeta Prize",
                "year": "2024",
                "full_name": "Second Year Recipient",
                "laureate_wikidata_qid": "Q300",
                "high_school_subject": "Math",
            },
            {
                "award_record_id": "math-alpha-a",
                "award_wikidata_qid": "Q2",
                "prize_name": "Alpha Prize",
                "year": "2025",
                "full_name": "Alice Alpha",
                "laureate_wikidata_qid": "Q400",
                "high_school_subject": "Math",
            },
            {
                "award_record_id": "math-alpha-b",
                "award_wikidata_qid": "Q2",
                "prize_name": "Alpha Prize",
                "year": "2025",
                "full_name": "Bob Beta",
                "laureate_wikidata_qid": "Q500",
                "high_school_subject": "Math",
            },
            {
                "award_record_id": "math-zeta",
                "award_wikidata_qid": "Q1",
                "prize_name": "Zeta Prize",
                "year": "2025",
                "full_name": "Zeta Recipient",
                "laureate_wikidata_qid": "Q600",
                "high_school_subject": "Math",
            },
            {
                "award_record_id": "physics-2010",
                "award_wikidata_qid": "Q1",
                "prize_name": "Zeta Prize",
                "year": "2010",
                "full_name": "Physics Recipient",
                "laureate_wikidata_qid": "Q700",
                "high_school_subject": "Physics",
            },
        ]
        database = self.create_database(rankings, records)

        build.build_site(database, "https://example.org/awards/", self.website)

        math = (self.website / "dist/subjects/math/index.html").read_text()
        recent = (self.website / "dist/subjects/math/recent/index.html").read_text()
        self.assertIn('href="recent/">Recent</a>', math)
        self.assertIn('href="../">People</a>', recent)
        self.assertIn('href="../affiliations/">Institutions</a>', recent)
        self.assertIn('aria-current="page">Recent</a>', recent)
        self.assertIn("5 recipients from", recent)
        self.assertIn("4 prize editions", recent)
        self.assertIn("2023–2025", recent)
        self.assertNotIn("Old Recipient", recent)

        year_2025 = recent.index("<h3>2025</h3>")
        year_2024 = recent.index("<h3>2024</h3>")
        year_2023 = recent.index("<h3>2023</h3>")
        self.assertLess(year_2025, year_2024)
        self.assertLess(year_2024, year_2023)
        latest = recent[year_2025:year_2024]
        self.assertLess(latest.index("Alpha Prize"), latest.index("Zeta Prize"))
        self.assertLess(latest.index("Alice Alpha"), latest.index("Bob Beta"))

        # Every populated subject gets the same Recent view, even when only one year falls inside its window.
        physics_recent = (self.website / "dist/subjects/physics/recent/index.html").read_text()
        self.assertIn("2008–2010", physics_recent)
        self.assertIn("Physics Recipient", physics_recent)

        locations = [
            element.text for element in ElementTree.parse(self.website / "dist/sitemap.xml").getroot().findall(".//{*}loc")
        ]
        self.assertIn("https://example.org/awards/subjects/math/recent/", locations)
        self.assertIn("https://example.org/awards/subjects/physics/recent/", locations)

    def test_invalid_subject_fails_the_build(self) -> None:
        rankings = [("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100)]
        database = self.create_database(
            rankings,
            [
                {
                    "award_record_id": "record-1",
                    "award_wikidata_qid": "Q1",
                    "prize_name": "Test Prize",
                    "year": "2000",
                    "full_name": "Example Winner",
                    "high_school_subject": "Geography",
                }
            ],
        )

        with self.assertRaisesRegex(build.BuildFailure, "invalid subject record_id=record-1"):
            build.build_site(database, "https://example.org/", self.website)

    def test_missing_subject_fails_the_build(self) -> None:
        rankings = [("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100)]
        database = self.create_database(
            rankings,
            [
                {
                    "award_record_id": "record-1",
                    "award_wikidata_qid": "Q1",
                    "prize_name": "Test Prize",
                    "year": "2000",
                    "full_name": "Example Winner",
                    "high_school_subject": "",
                }
            ],
        )

        with self.assertRaisesRegex(build.BuildFailure, "missing subject record_id=record-1"):
            build.build_site(database, "https://example.org/", self.website)

    def test_error_page_and_robots_serve_from_the_deployment_root(self) -> None:
        rankings = [("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100)]
        records = [
            {
                "award_record_id": "record-1",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2000",
                "full_name": "Example Winner",
            }
        ]
        database = self.create_database(rankings, records)

        plan = build.build_site(database, "https://example.org/awards/", self.website)

        robots = (self.website / "dist/robots.txt").read_text()
        self.assertIn("Sitemap: https://example.org/awards/sitemap.xml", robots)

        error_html = (self.website / "dist/404.html").read_text()
        self.assertIn("<title>Page not found | PrizeAtlas</title>", error_html)
        self.assertIn('<meta name="robots" content="noindex">', error_html)
        self.assertIn('href="/awards/static/style.css"', error_html)
        self.assertIn('href="/awards/favicon.svg"', error_html)
        self.assertIn('href="/awards/"', error_html)
        self.assertIn('href="/awards/awards/">Awards</a>', error_html)
        self.assertIn('href="/awards/map/">Map</a>', error_html)
        self.assertIn('href="/awards/blog/">Blog</a>', error_html)
        self.assertNotIn("<link rel=\"canonical\"", error_html)

        # The error page is not a route: it must stay out of the sitemap and the page counts.
        root = ElementTree.parse(self.website / "dist/sitemap.xml").getroot()
        locations = [element.text for element in root.findall(".//{*}loc")]
        self.assertEqual(len(plan.jobs) + 4, len(locations))  # two calendar pages and two blog pages are not planned jobs
        self.assertNotIn("https://example.org/awards/404.html", locations)

    def test_dataset_csv_dumps_every_award_and_is_linked_from_every_footer(self) -> None:
        rankings = [("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100)]
        records = [
            {
                "award_record_id": "test-02",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2001",
                "category": "Mathematics",
                "full_name": "Second Winner",
                "laureate_wikidata_qid": "Q10",
                "motivation": 'For saying "hello", clearly',
                "affiliation_name": "First Institute",
                "affiliation_country": "France",
                "affiliation_wikidata_qid": "Q2",
                "orc_id": "0000-0002-0254-0778",
                "affiliate_ror": "03vek6s52",
                "author_openalex_id": "A1969205032",
                "institution_openalex_id": "I136199984",
            },
            {
                "award_record_id": "test-01",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2000",
                "category": "Physics",
                "full_name": "First Winner",
                "laureate_wikidata_qid": "Q11",
            },
        ]
        database = self.create_database(
            rankings,
            records,
            {"test-02": [{"affiliation_name": "Second Institute", "affiliation_country": "France"}]},
        )

        build.build_site(database, "https://example.org/awards/", self.website)

        with (self.website / "dist/awards.csv").open(newline="") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(list(build.AWARD_COLUMNS), rows[0])
        self.assertEqual(
            ["orc_id", "affiliate_ror", "author_openalex_id", "institution_openalex_id"],
            list(build.AWARD_COLUMNS[-4:]),
        )
        self.assertEqual(len(records), len(rows) - 1)
        self.assertEqual(["test-01", "test-02"], [row[0] for row in rows[1:]])
        self.assertEqual('For saying "hello", clearly', rows[2][build.AWARD_COLUMNS.index("motivation")])
        self.assertEqual("First Institute", rows[2][build.AWARD_COLUMNS.index("affiliation_name")])
        self.assertEqual("0000-0002-0254-0778", rows[2][build.AWARD_COLUMNS.index("orc_id")])
        self.assertEqual("03vek6s52", rows[2][build.AWARD_COLUMNS.index("affiliate_ror")])
        self.assertEqual("A1969205032", rows[2][build.AWARD_COLUMNS.index("author_openalex_id")])
        self.assertEqual("I136199984", rows[2][build.AWARD_COLUMNS.index("institution_openalex_id")])

        nested_html = (self.website / "dist/test-prize/physics/2000/index.html").read_text()
        self.assertIn('href="/awards/awards.csv" download', nested_html)
        error_html = (self.website / "dist/404.html").read_text()
        self.assertIn('href="/awards/awards.csv" download', error_html)

    def test_latest_thirty_prefixes_and_same_prefix_labels(self) -> None:
        rankings = [("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100)]
        records = []
        for offset in range(31):
            year = str(2000 - offset)
            records.append(
                {
                    "award_record_id": f"record-{offset:02d}",
                    "award_wikidata_qid": "Q1",
                    "prize_name": "Test Prize",
                    "year": year,
                    "full_name": f"Winner {offset}",
                }
            )
        records.append(
            {
                "award_record_id": "record-special",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "1971 (special)",
                "full_name": "Special Winner",
            }
        )
        database = self.create_database(rankings, records)

        build.build_site(database, "https://example.org/", self.website)

        html = (self.website / "dist/test-prize/index.html").read_text()
        # The prize page carries the most recent 30 award years; older years live on their own year pages.
        self.assertIn("Winner 29", html)
        self.assertIn("Special Winner", html)
        self.assertNotIn("Winner 30", html)
        self.assertIn('href="1970/"', html)
        self.assertTrue((self.website / "dist/test-prize/1970/winner-30/index.html").is_file())

    def test_scoped_collisions_preserve_previous_output(self) -> None:
        rankings = [("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100)]
        cases = (
            [
                {
                    "award_record_id": "one",
                    "award_wikidata_qid": "Q1",
                    "prize_name": "Test Prize",
                    "year": "1983/1984",
                    "full_name": "One",
                },
                {
                    "award_record_id": "two",
                    "award_wikidata_qid": "Q1",
                    "prize_name": "Test Prize",
                    "year": "1983-1984",
                    "full_name": "Two",
                },
            ],
            [
                {
                    "award_record_id": "one",
                    "award_wikidata_qid": "Q1",
                    "prize_name": "Test Prize",
                    "year": "1983",
                    "full_name": "Same Winner",
                },
                {
                    "award_record_id": "two",
                    "award_wikidata_qid": "Q1",
                    "prize_name": "Test Prize",
                    "year": "1983",
                    "full_name": "Same-Winner",
                },
            ],
        )
        for number, records in enumerate(cases):
            with self.subTest(number=number):
                database = self.create_database(rankings, records)
                dist = self.website / "dist"
                dist.mkdir(exist_ok=True)
                marker = dist / "marker"
                marker.write_bytes(b"previous")
                with self.assertRaises(build.BuildFailure):
                    build.build_site(database, "https://example.org/", self.website)
                self.assertEqual(b"previous", marker.read_bytes())
                database.unlink()

    def test_category_routed_prize_gets_a_year_page_spanning_every_category(self) -> None:
        rankings = [("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100)]
        records = [
            {
                "award_record_id": f"record-{number}",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "category": category,
                "year": year,
                "full_name": name,
            }
            for number, (year, category, name) in enumerate(
                [
                    ("1950", "Physics", "Physics Winner"),
                    ("1950", "Chemistry", "Chemistry Winner"),
                    ("1951", "Physics", "Later Winner"),
                ]
            )
        ]
        database = self.create_database(rankings, records)

        build.build_site(database, "https://example.org/awards/", self.website)

        year_page = (self.website / "dist/test-prize/1950/index.html").read_text()
        self.assertIn("<h1>Test Prize 1950: Winners</h1>", year_page)
        self.assertIn("Physics Winner", year_page)
        self.assertIn("Chemistry Winner", year_page)
        # Spanning categories means each group has to name its own.
        self.assertIn('<p class="group-category">Physics</p>', year_page)
        self.assertIn('<p class="group-category">Chemistry</p>', year_page)
        self.assertIn('rel="next" href="../1951/"', year_page)

        # The per-category year pages stay: the two scopes answer different questions.
        self.assertTrue((self.website / "dist/test-prize/physics/1950/index.html").exists())

        # The prize page indexes categories and years both, and is the only route into the year pages.
        prize = (self.website / "dist/test-prize/index.html").read_text()
        self.assertIn("<h2>Categories</h2>", prize)
        self.assertIn("<h2>Award years</h2>", prize)
        self.assertIn('<li><a href="1950/">1950</a></li>', prize)

        locations = [
            element.text for element in ElementTree.parse(self.website / "dist/sitemap.xml").getroot().findall(".//{*}loc")
        ]
        self.assertIn("https://example.org/awards/test-prize/1950/", locations)

    def test_year_routed_prize_gains_no_duplicate_year_page(self) -> None:
        rankings = [("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100)]
        records = [
            {
                "award_record_id": "record-1",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "1950",
                "full_name": "Only Winner",
            }
        ]
        database = self.create_database(rankings, records)

        build.build_site(database, "https://example.org/awards/", self.website)

        # A prize without routed categories already files its years at the top level; nothing extra is planned.
        self.assertIn("<h1>Test Prize 1950: Winners</h1>", (self.website / "dist/test-prize/1950/index.html").read_text())
        prize = (self.website / "dist/test-prize/index.html").read_text()
        self.assertNotIn("<h2>Categories</h2>", prize)
        self.assertIn("<h2>Award years</h2>", prize)

    def test_winner_facts_carry_registry_ids_as_readable_text(self) -> None:
        rankings = [("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100)]
        records = [
            {
                "award_record_id": "record-1",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2001",
                "full_name": "Named Winner",
                "laureate_wikidata_qid": "Q80917",
                "orc_id": "0009-0003-1393-0987",
                "author_openalex_id": "A5083138872",
                "affiliate_ror": "01hhn8329",
                "affiliation_name": "Test University",
            }
        ]
        database = self.create_database(rankings, records)

        build.build_site(database, "https://example.org/awards/", self.website)

        winner = (self.website / "dist/test-prize/2001/named-winner/index.html").read_text()
        # The id has to be page text, not just an href, or nothing reading the page can match it.
        self.assertIn(">ORCID</abbr></dt><dd><a href=\"https://orcid.org/0009-0003-1393-0987\"", winner)
        # Each registry abbreviation carries its explanation as hover text.
        self.assertIn("<abbr title=\"ORCID — a persistent identifier for this researcher\">ORCID</abbr>", winner)
        self.assertIn("<abbr title=\"ROR — Research Organization Registry ID for the institution\">ROR</abbr>", winner)
        self.assertIn(">0009-0003-1393-0987</a>", winner)
        self.assertIn(">Q80917</a>", winner)
        self.assertIn(">A5083138872</a>", winner)
        self.assertIn(">01hhn8329</a>", winner)
        self.assertIn("<h2>Affiliated at time of winning</h2>", winner)

    def test_winner_facts_omit_registry_ids_the_record_lacks(self) -> None:
        rankings = [("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100)]
        records = [
            {
                "award_record_id": "record-1",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2001",
                "full_name": "Bare Winner",
                "laureate_wikidata_qid": "Q80917",
            }
        ]
        database = self.create_database(rankings, records)

        build.build_site(database, "https://example.org/awards/", self.website)

        winner = (self.website / "dist/test-prize/2001/bare-winner/index.html").read_text()
        self.assertIn(">WDATA</abbr></dt>", winner)
        self.assertNotIn(">ORCID</abbr></dt>", winner)
        self.assertNotIn(">OpenAlex</abbr></dt>", winner)
        self.assertNotIn(">ROR</abbr></dt>", winner)
        self.assertNotIn("<dt>Affiliated with</dt>", winner)

    def test_winners_page_lists_every_recipient_oldest_first(self) -> None:
        rankings = [("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100)]
        records = [
            {
                "award_record_id": f"record-{number}",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "category": category,
                "year": year,
                "full_name": name,
            }
            for number, (year, category, name) in enumerate(
                [
                    ("2001", "Physics", "Recent Winner"),
                    ("1950", "Physics", "Early Winner"),
                    ("1950", "Chemistry", "Other Early Winner"),
                ]
            )
        ]
        database = self.create_database(rankings, records)

        build.build_site(database, "https://example.org/awards/", self.website)

        winners = (self.website / "dist/test-prize/winners/index.html").read_text()
        self.assertIn("<h1>Test Prize: every winner</h1>", winners)
        self.assertIn("<h2>3 recipients, 1950-2001</h2>", winners)
        # Oldest first, and the category column appears because this prize routes by category.
        self.assertEqual(
            ["Early Winner", "Other Early Winner", "Recent Winner"],
            re.findall(r'<td><a href="[^"]*">([^<]*)</a></td>', winners),
        )
        self.assertEqual(["1950", "1950", "2001"], re.findall(r"<td>(\d{4})</td>", winners))
        self.assertIn('<td><a href="../physics/1950/early-winner/">Early Winner</a></td>', winners)

        # The prize page still stops at the recent years, so it has to point at the complete list.
        prize = (self.website / "dist/test-prize/index.html").read_text()
        self.assertIn('<a href="winners/">every Test Prize winner</a>', prize)

        locations = [
            element.text for element in ElementTree.parse(self.website / "dist/sitemap.xml").getroot().findall(".//{*}loc")
        ]
        self.assertIn("https://example.org/awards/test-prize/winners/", locations)

    def test_llms_txt_lists_every_prize_with_absolute_urls(self) -> None:
        rankings = [
            ("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100),
            ("Q2", "Second Prize", "second-prize", "https://example.org/second", 40),
        ]
        records = [
            {
                "award_record_id": "one",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "1950",
                "full_name": "Example Winner",
            },
            {
                "award_record_id": "two",
                "award_wikidata_qid": "Q2",
                "prize_name": "Second Prize",
                "year": "2000",
                "full_name": "Other Winner",
            },
        ]
        database = self.create_database(rankings, records)

        build.build_site(database, "https://example.org/awards/", self.website)

        llms = (self.website / "dist/llms.txt").read_text()
        self.assertTrue(llms.startswith("# PrizeAtlas\n"))
        self.assertIn("1950-2000", llms)
        self.assertIn("https://example.org/awards/sitemap.xml", llms)
        # Highest score first, each prize named by its complete winner list and linked out to the awarding body.
        self.assertEqual(
            [
                "- [Every Test Prize winner](https://example.org/awards/test-prize/winners/): score 100/100. ",
                "- [Every Second Prize winner](https://example.org/awards/second-prize/winners/): score 40/100. ",
            ],
            [line[: line.index("Blurb.")] for line in llms.splitlines() if line.startswith("- [Every")],
        )
        self.assertIn("Awarding body: https://example.org/prize", llms)
        # Neither prize has categories here, so the by-year line must not promise any.
        self.assertIn("  - [Test Prize by year](https://example.org/awards/test-prize/): every award year\n", llms)
        # Every subject page is named explicitly.
        self.assertIn("- [Physics awards and laureates](https://example.org/awards/subjects/physics/): ", llms)
        self.assertIn("[Recent Physics prizes and recipients](https://example.org/awards/subjects/physics/recent/)", llms)
        # It is a guide to the site, not a page of it: no route, so no sitemap entry.
        locations = [
            element.text for element in ElementTree.parse(self.website / "dist/sitemap.xml").getroot().findall(".//{*}loc")
        ]
        self.assertNotIn("https://example.org/awards/llms.txt", locations)

    def test_sitemap_lastmod_keeps_date_of_unchanged_pages(self) -> None:
        dist, staging = self.directory / "dist", self.directory / "staging"
        for root, same, changed in ((dist, "same", "old"), (staging, "same", "new")):
            for route, html in (("same", same), ("changed", changed)):
                (root / route).mkdir(parents=True)
                (root / route / "index.html").write_text(html)
        build.write_sitemaps(dist, {"/same/": "2026-01-02", "/changed/": "2026-01-02"}, "https://example.org/")
        (staging / "new").mkdir()
        (staging / "new" / "index.html").write_text("new")

        lastmods = build.page_lastmods(staging, dist, ["/same/", "/changed/", "/new/"], "https://example.org/", "2026-11-17")

        self.assertEqual({"/same/": "2026-01-02", "/changed/": "2026-11-17", "/new/": "2026-11-17"}, lastmods)
        build.write_sitemaps(staging, lastmods, "https://example.org/")
        self.assertIn("<url><loc>https://example.org/same/</loc><lastmod>2026-01-02</lastmod></url>", (staging / "sitemap.xml").read_text())

    def test_sitemap_splits_at_url_limit(self) -> None:
        output = self.directory / "sitemaps"
        output.mkdir()
        routes = {f"/route-{number}/": "2026-11-17" for number in range(50_001)}

        self.assertEqual(50_001, build.write_sitemaps(output, routes, "https://example.org/base/"))

        index = ElementTree.parse(output / "sitemap.xml").getroot()
        sitemap_locations = [element.text for element in index.findall(".//{*}loc")]
        self.assertEqual(
            [
                "https://example.org/base/sitemap-0001.xml",
                "https://example.org/base/sitemap-0002.xml",
            ],
            sitemap_locations,
        )
        page_locations = []
        for sitemap in sorted(output.glob("sitemap-*.xml")):
            page_locations.extend(element.text for element in ElementTree.parse(sitemap).getroot().findall(".//{*}loc"))
        self.assertEqual(50_001, len(page_locations))
        self.assertEqual(len(page_locations), len(set(page_locations)))

    def test_generated_directories_stay_group_writable(self) -> None:
        output = self.directory / "generated"
        child = output / "child"
        child.mkdir(parents=True)
        generated_file = child / "index.html"
        generated_file.write_text("generated")

        build._make_world_readable(output)

        self.assertEqual(0o2775, stat.S_IMODE(output.stat().st_mode))
        self.assertEqual(0o2775, stat.S_IMODE(child.stat().st_mode))
        self.assertEqual(0o644, stat.S_IMODE(generated_file.stat().st_mode))

    def test_worker_failure_preserves_output_and_uses_eight_workers(self) -> None:
        rankings = [("Q1", "Test Prize", "test-prize", "https://example.org/prize", 100)]
        records = [
            {
                "award_record_id": "one",
                "award_wikidata_qid": "Q1",
                "prize_name": "Test Prize",
                "year": "2000",
                "full_name": "Winner",
            }
        ]
        database = self.create_database(rankings, records)
        dist = self.website / "dist"
        dist.mkdir()
        marker = dist / "marker"
        marker.write_bytes(b"previous")
        real_executor = build.ThreadPoolExecutor
        workers: list[int] = []
        staging_modes: list[int] = []

        def executor(*args: object, **kwargs: object) -> object:
            workers.append(kwargs["max_workers"])
            return real_executor(*args, **kwargs)

        def fail_render(_environment: object, staging: Path, *_args: object) -> None:
            staging_modes.append(stat.S_IMODE(staging.stat().st_mode))
            raise RuntimeError("render failed")

        with (
            mock.patch.object(build, "ThreadPoolExecutor", side_effect=executor),
            mock.patch.object(build, "_render_job", side_effect=fail_render),
            self.assertRaises(RuntimeError),
        ):
            build.build_site(database, "https://example.org/", self.website)

        self.assertEqual([8], workers)
        self.assertEqual({0o2775}, set(staging_modes))
        self.assertEqual(b"previous", marker.read_bytes())

    def test_promotion_replaces_generated_output_without_backup(self) -> None:
        staging = self.website / ".dist-staging-test"
        dist = self.website / "dist"
        staging.mkdir()
        dist.mkdir()
        (staging / "new").write_bytes(b"new")
        (dist / "old").write_bytes(b"old")

        build._promote(staging, dist)

        self.assertEqual(b"new", (dist / "new").read_bytes())
        self.assertFalse((dist / "old").exists())
        self.assertFalse(staging.exists())
        self.assertEqual([], list(self.website.glob(".dist-backup-*")))

    def test_dist_cleanup_failure_does_not_promote_staging(self) -> None:
        staging = self.website / ".dist-staging-test"
        dist = self.website / "dist"
        staging.mkdir()
        dist.mkdir()
        (staging / "new").write_bytes(b"new")
        (dist / "old").write_bytes(b"old")

        with mock.patch.object(build.shutil, "rmtree", side_effect=OSError("forced cleanup failure")), self.assertRaises(OSError):
            build._promote(staging, dist)

        self.assertEqual(b"old", (dist / "old").read_bytes())
        self.assertTrue(staging.is_dir())
        self.assertEqual([], list(self.website.glob(".dist-backup-*")))

    def test_build_sweeps_stale_staging_and_uses_base_url_for_blog_and_calendar(self) -> None:
        stale = self.website / ".dist-staging-orphaned"
        stale.mkdir()
        (stale / "leftover.html").write_text("stale")
        database = self.create_database(
            [("Q38104", "Nobel Prize", "nobel-prize", "https://www.nobelprize.org/", 100)],
            [{
                "award_record_id": "nobel-000001",
                "year": "2025",
                "category": "Physics",
                "prize": "The Nobel Prize in Physics 2025",
                "prize_name": "Nobel Prize",
                "award_wikidata_qid": "Q38104",
                "laureate_wikidata_qid": "Q1",
                "laureate_type": "Individual",
                "full_name": "Ada Test",
                "high_school_subject": "Physics",
            }],
        )

        build.build_site(database, "http://localhost:8000/awards/", self.website, en_only=True)

        self.assertFalse(stale.exists())
        blog_html = (self.website / "dist/blog/fixture/index.html").read_text()
        cal_html = (self.website / "dist/awards/calendar/2026/index.html").read_text()
        self.assertIn('<link rel="canonical" href="http://localhost:8000/awards/blog/fixture/">', blog_html)
        self.assertIn('<link rel="canonical" href="http://localhost:8000/awards/awards/calendar/2026/">', cal_html)

    def test_blog_lint_error_raises_build_failure(self) -> None:
        (self.website / "blog/posts/20261110-fixture.html").write_text("<h1>Bad</h1>\n<script>alert(1)</script>\n")
        with self.assertRaisesRegex(build.BuildFailure, "blog lint failed"):
            build.write_blog(self.directory / "out", self.website, set(), "https://example.org/")


if __name__ == "__main__":
    unittest.main()
