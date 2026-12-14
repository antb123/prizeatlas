# SPDX-License-Identifier: GPL-2.0-or-later
"""SQLite database reader, static loaders, domain planners, and interactive payloads."""

from __future__ import annotations

import csv
import json
import math
import sqlite3
from collections import Counter
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from website.models import (
    AFFILIATION_BLOCKLIST,
    AFFILIATIONS_ROUTE,
    AWARD_COLUMNS,
    CITIES_ROUTE,
    CITY_POPULATION_FILE,
    COUNTRIES_ROUTE,
    COUNTRY_AFFILIATIONS_ROUTE,
    COUNTRY_AFFILIATIONS_SEGMENT,
    COUNTRY_CODES_FILE,
    EXPLORER_ROUTE,
    GDP_PER_CAPITA_MIN_AWARDS,
    MAP_POPUP_NAMES,
    NEARBY_ROUTE,
    PEOPLE_ROUTE,
    POPULATION_FILE,
    RESERVED_COUNTRY_SEGMENTS,
    SLUG,
    SUBJECT_RECENT_YEARS,
    SUBJECTS,
    SUBJECTS_ROUTE,
    WIKIDATA_QID,
    YEAR_PREFIX,
    Affiliation,
    AffiliationCountry,
    AffiliationProfile,
    AwardAffiliation,
    AwardLink,
    AwardRecord,
    BuildFailure,
    Laureate,
    Place,
    RankedAffiliation,
    Ranking,
    RecentSubjectAwards,
    Subject,
    _nonblank,
    _text,
    affiliation_slug,
    relative_route,
    slugify,
    validate_official_url,
)


def _year_prefix(value: str, record_id: str) -> int:
    match = YEAR_PREFIX.match(value)
    if not match:
        raise BuildFailure(f"invalid year record_id={record_id}")
    return int(match.group(1))


def load_population(country_names: list[str], population_file: Path = POPULATION_FILE) -> list[int | None]:
    """Return population figures aligned positionally with country_names."""
    snapshot = json.loads(population_file.read_text(encoding="utf-8"))
    figures = snapshot["population"]
    return [figures.get(name) for name in country_names]


def load_city_populations(population_file: Path = CITY_POPULATION_FILE) -> dict[tuple[str, str], tuple[int, int]]:
    """Load reviewed GeoNames city populations as {(city, country): (population, geoname_id)}."""
    populations: dict[tuple[str, str], tuple[int, int]] = {}
    with population_file.open(newline="", encoding="utf-8") as source:
        for row in csv.DictReader(source):
            city, country = row["city"].strip(), row["country"].strip()
            try:
                population, geoname_id = int(row["population"]), int(row["geoname_id"])
            except (KeyError, TypeError, ValueError) as error:
                raise BuildFailure(f"invalid city population city={city!r} country={country!r}") from error
            if not city or not country or population <= 0 or geoname_id <= 0 or (city, country) in populations:
                raise BuildFailure(f"invalid city population city={city!r} country={country!r}")
            populations[city, country] = population, geoname_id
    return populations


def load_country_flags(codes_file: Path = COUNTRY_CODES_FILE) -> dict[str, str]:
    """Map country names to their flag in static/flags/; a country without a code has no flag."""
    with codes_file.open(newline="", encoding="utf-8") as source:
        return {row["country"]: f"static/flags/{row['iso2']}.svg" for row in csv.DictReader(source, delimiter="\t")}


def load_gdp_per_capita(population_file: Path = POPULATION_FILE) -> dict[str, dict[str, float]]:
    """Load the two fixed 2024 World Bank GDP-per-capita snapshots."""
    snapshot = json.loads(population_file.read_text(encoding="utf-8"))
    return {
        metric: {name: float(value) for name, value in snapshot["gdp_per_capita"][metric].items()}
        for metric in ("nominal", "ppp")
    }


def plan_awards_gdp_comparison(
    country_names: list[str],
    award_counts: dict[str, int],
    populations: list[int | None],
    gdp_per_capita: dict[str, float],
) -> list[dict[str, int | float]]:
    """Compare award records and GDP per capita on the same per-person basis."""
    rows = [
        {
            "country_idx": index,
            "award_count": count,
            "population": population,
            "awards_per_million": count / population * 1_000_000,
            "gdp_per_capita": gdp,
        }
        for index, name in enumerate(country_names)
        if (count := award_counts.get(name, 0)) >= GDP_PER_CAPITA_MIN_AWARDS
        and (population := populations[index]) is not None
        and population > 0
        and (gdp := gdp_per_capita.get(name)) is not None
        and gdp > 0
    ]
    rows.sort(key=lambda row: (-float(row["awards_per_million"]), country_names[int(row["country_idx"])]))
    return rows


def award_affiliation_country_counts(
    records: Iterable[AwardRecord],
    year_from: int | None = None,
    year_to: int | None = None,
) -> dict[str, int]:
    """Count each award record once per distinct affiliation country in the requested years."""
    counts: dict[str, int] = {}
    for record in records:
        year = _year_prefix(record.year, record.award_record_id)
        if (year_from is not None and year < year_from) or (year_to is not None and year > year_to):
            continue
        for country in {affiliation.country.strip() for affiliation in record.affiliations if _nonblank(affiliation.country)}:
            counts[country] = counts.get(country, 0) + 1
    return counts


def plan_city_awards_per_capita(
    records: Iterable[AwardRecord], population_file: Path = CITY_POPULATION_FILE
) -> list[dict[str, int | float | str]]:
    """Rank award-recipient records by award-time city population."""
    counts: dict[tuple[str, str], int] = {}
    for record in records:
        places = {(affiliation.city.strip(), affiliation.country.strip()) for affiliation in record.affiliations}
        for city, country in places:
            if city and country:
                counts[city, country] = counts.get((city, country), 0) + 1

    populations = load_city_populations(population_file)
    rows = [
        {
            "city": city,
            "country": country,
            "population": population,
            "geoname_id": geoname_id,
            "award_count": count,
            "awards_per_million": count / population * 1_000_000,
        }
        for (city, country), count in counts.items()
        if (population_entry := populations.get((city, country))) is not None
        for population, geoname_id in (population_entry,)
    ]
    rows.sort(key=lambda row: (-float(row["awards_per_million"]), str(row["city"]), str(row["country"])))
    return rows


def explorer_payload(
    rankings: list[Ranking],
    records: list[AwardRecord],
    routes_by_laureate: dict[str, str],
    population_file: Path = POPULATION_FILE,
) -> dict[str, Any]:
    family_index = {ranking.prize_name: index for index, ranking in enumerate(rankings)}
    people: dict[str, dict[str, Any]] = {}
    countries: dict[str, int] = {}
    subjects: dict[str, int] = {}

    def country_index(name: str) -> int:
        if name not in countries:
            countries[name] = len(countries)
        return countries[name]

    def subject_index(name: str) -> int:
        if name not in subjects:
            subjects[name] = len(subjects)
        return subjects[name]

    for record in records:
        year = _year_prefix(record.year, record.award_record_id)
        if record.prize_name not in family_index:
            raise BuildFailure(f"prize missing from award_ranking record_id={record.award_record_id}")
        key = record.laureate_wikidata_qid or f"row:{record.award_record_id}"
        person = people.setdefault(
            key,
            {
                "n": record.full_name,
                "o": 1 if record.laureate_type == "Organization" else 0,
                "r": relative_route(EXPLORER_ROUTE, routes_by_laureate[record.laureate_wikidata_qid])
                if record.laureate_wikidata_qid
                else "",
                "a": [],
                "bc": None,
                "dc": None,
                "ac": set(),
                "cc": set(),
                "by": None,
            },
        )
        person["a"].append([year, family_index[record.prize_name], record.category or "", subject_index(record.high_school_subject)])
        if person["by"] is None:
            birth_match = YEAR_PREFIX.match(record.birth_date or "") or YEAR_PREFIX.match(record.birth_year or "")
            if birth_match:
                person["by"] = int(birth_match.group(1))
        if record.birth_country and person["bc"] is None:
            person["bc"] = country_index(record.birth_country)
        if record.death_country and person["dc"] is None:
            person["dc"] = country_index(record.death_country)
        for affiliation in record.affiliations:
            if _nonblank(affiliation.country):
                person["ac"].add(country_index(affiliation.country.strip()))
        for name in record.citizenship_countries.split(";"):
            if name.strip():
                person["cc"].add(country_index(name.strip()))

    ranked: list[dict[str, Any]] = []
    for person in people.values():
        person["a"].sort()
        points = round(sum(rankings[family].score / 100 for _, family, _, _ in person["a"]), 2)
        ranked.append(
            {
                "n": person["n"],
                "o": person["o"],
                "r": person["r"],
                "c": len(person["a"]),
                "p": points,
                "a": person["a"],
                "bc": person["bc"],
                "dc": person["dc"],
                "ac": sorted(person["ac"]),
                "cc": sorted(person["cc"]),
                "by": person["by"],
            }
        )
    ranked.sort(key=lambda person: (-person["p"], -person["c"], person["n"]))

    country_names = list(countries)
    populations = load_population(country_names, population_file)
    return {
        "families": [{"name": ranking.prize_name, "score": ranking.score} for ranking in rankings],
        "countries": country_names,
        "subjects": list(subjects),
        "population": populations,
        "people": ranked,
    }


def explorer_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


def parse_map_points(value: str, record_id: str, field: str, multiple: bool) -> tuple[tuple[float, float], ...]:
    segments = value.split(";") if multiple else [value]
    if not multiple and ";" in value:
        raise BuildFailure(f"invalid coordinate record_id={record_id} field={field}")

    points: list[tuple[float, float]] = []
    for segment in segments:
        parts = segment.strip().split(",")
        if len(parts) != 2:
            raise BuildFailure(f"invalid coordinate record_id={record_id} field={field}")
        try:
            longitude, latitude = (float(part.strip()) for part in parts)
        except ValueError as error:
            raise BuildFailure(f"invalid coordinate record_id={record_id} field={field}") from error
        if (
            not math.isfinite(longitude)
            or not math.isfinite(latitude)
            or not -180 <= longitude <= 180
            or not -90 <= latitude <= 90
        ):
            raise BuildFailure(f"invalid coordinate record_id={record_id} field={field}")
        points.append((longitude, latitude))
    return tuple(points)


def _map_display_label(kind: str, label: tuple[str, ...]) -> str:
    if kind == "birth":
        city, country = label
        return city or country or "Unnamed birthplace"
    name, city, country, _qid = label
    return name or city or country or "Unnamed institution"


def map_payload(records: list[AwardRecord], affiliations: Iterable[Affiliation] = ()) -> dict[str, list[dict[str, object]]]:
    routes_by_slug = {affiliation.slug: affiliation.route for affiliation in affiliations}
    labels: dict[str, dict[tuple[float, float], Counter[tuple[str, ...]]]] = {
        "birth": {},
        "affiliation": {},
    }
    subjects: dict[str, dict[tuple[float, float], Counter[str]]] = {"birth": {}, "affiliation": {}}
    decades: dict[str, dict[tuple[float, float], Counter[str]]] = {"birth": {}, "affiliation": {}}
    subject_decades: dict[str, dict[tuple[float, float], Counter[tuple[str, str]]]] = {
        "birth": {},
        "affiliation": {},
    }
    born: dict[tuple[float, float], dict[str, str]] = {}

    def add(kind: str, point: tuple[float, float], label: tuple[str, ...], subject: str, decade: str) -> None:
        labels[kind].setdefault(point, Counter())[label] += 1
        subjects[kind].setdefault(point, Counter())[subject] += 1
        decades[kind].setdefault(point, Counter())[decade] += 1
        subject_decades[kind].setdefault(point, Counter())[(subject, decade)] += 1

    for record in records:
        subject = record.high_school_subject
        decade = f"{_year_prefix(record.year, record.award_record_id) // 10 * 10}s"
        if _nonblank(record.birth_coordinates):
            point = parse_map_points(
                record.birth_coordinates,
                record.award_record_id,
                "birth_coordinates",
                multiple=False,
            )[0]
            add("birth", point, (record.birth_city.strip(), record.birth_country.strip()), subject, decade)
            born.setdefault(point, {})[record.laureate_wikidata_qid or f"row:{record.award_record_id}"] = record.full_name.strip()

        for affiliation in record.affiliations:
            if not _nonblank(affiliation.coordinates):
                continue
            point = parse_map_points(
                affiliation.coordinates,
                record.award_record_id,
                "affiliation_coordinates",
                multiple=False,
            )[0]
            label = (
                affiliation.name.strip(),
                affiliation.city.strip(),
                affiliation.country.strip(),
                affiliation.wikidata_qid.strip(),
            )
            add("affiliation", point, label, subject, decade)

    result: dict[str, list[dict[str, object]]] = {"birth": [], "affiliation": []}
    for kind, points in labels.items():
        for point, point_labels in sorted(points.items()):
            ordered_labels = sorted(point_labels.items(), key=lambda item: (-item[1], item[0]))
            primary = ordered_labels[0][0]
            marker: dict[str, object] = {
                "lng": point[0],
                "lat": point[1],
                "count": sum(point_labels.values()),
                "title": _map_display_label(kind, primary),
                "extra_labels": len(point_labels) - 1,
                "subjects": dict(sorted(subjects[kind][point].items())),
                "decades": dict(sorted(decades[kind][point].items())),
                "subject_decades": {
                    subject_name: dict(sorted(
                        (decade_name, count)
                        for (bucket_subject, decade_name), count in subject_decades[kind][point].items()
                        if bucket_subject == subject_name
                    ))
                    for subject_name in sorted(subjects[kind][point])
                },
            }
            if kind == "birth":
                marker["city"], marker["country"] = primary
                names = sorted(set(born[point].values()))
                marker["people"] = names[:MAP_POPUP_NAMES]
                marker["more"] = len(names) - len(marker["people"])
            else:
                marker["name"], marker["city"], marker["country"], marker["qid"] = primary
                marker["r"] = routes_by_slug.get(affiliation_slug(primary[0]), "") if primary[0] else ""
            result[kind].append(marker)
    return result


def map_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")


def nearby_payload(
    records: list[AwardRecord],
    routes_by_laureate: dict[str, str],
    affiliations: Iterable[Affiliation] = (),
) -> dict[str, Any]:
    """Return every recorded coordinate grouped into places and their laureates."""
    people: dict[str, str] = {}
    routed_people: set[str] = set()
    places: dict[tuple[str, tuple[float, float]], dict[str, Any]] = {}
    affiliations_by_slug = {affiliation.slug: affiliation for affiliation in affiliations}

    def add(
        kind: str,
        point: tuple[float, float],
        name: str,
        where: str,
        record: AwardRecord,
        affiliation: Affiliation | None = None,
    ) -> None:
        key = record.laureate_wikidata_qid or f"row:{record.award_record_id}"
        people[key] = min(people.get(key, record.full_name), record.full_name)
        if record.laureate_wikidata_qid:
            routed_people.add(key)
        place = places.setdefault(
            (kind, point),
            {"names": Counter(), "where": {}, "people": set(), "affiliations": {}},
        )
        place["names"][name] += 1
        place["where"].setdefault(name, Counter())[where] += 1
        place["people"].add(key)
        if affiliation is not None:
            place["affiliations"][name] = affiliation

    for record in records:
        if _nonblank(record.birth_coordinates):
            point = parse_map_points(record.birth_coordinates, record.award_record_id, "birth_coordinates", multiple=False)[0]
            city = record.birth_city.strip()
            country = record.birth_country.strip()
            add("b", point, city or country or "Unnamed birthplace", country if city else "", record)

        for affiliation in record.affiliations:
            if not _nonblank(affiliation.coordinates):
                continue
            point = parse_map_points(affiliation.coordinates, record.award_record_id, "affiliation_coordinates", multiple=False)[0]
            city = affiliation.city.strip()
            country = affiliation.country.strip()
            name = affiliation.name.strip()
            where_parts = [part for part in (city, country) if part]
            if not name:
                name = where_parts.pop(0) if where_parts else "Unnamed institution"
            matched_affiliation = affiliations_by_slug.get(affiliation_slug(name)) if affiliation.name.strip() else None
            add("a", point, name, ", ".join(where_parts), record, matched_affiliation)

    ordered_people = sorted(people, key=lambda key: (people[key], key))
    person_index = {key: index for index, key in enumerate(ordered_people)}
    result_places: list[dict[str, Any]] = []
    for (kind, point), place in sorted(places.items()):
        headline = min(place["names"].items(), key=lambda item: (-item[1], item[0]))[0]
        where = min(place["where"][headline].items(), key=lambda item: (-item[1], item[0]))[0]
        affiliation = place["affiliations"].get(headline)
        result_places.append(
            {
                "k": kind,
                "g": [point[0], point[1]],
                "n": headline,
                "w": where,
                "q": affiliation.qid if affiliation else "",
                "x": len(place["names"]) - 1,
                "p": [person_index[key] for key in sorted(place["people"], key=lambda key: (people[key], key))],
                "r": relative_route(NEARBY_ROUTE, affiliation.route) if affiliation else "",
                "c": affiliation.count if affiliation else 0,
            }
        )
    return {
        "people": [
            [people[key], relative_route(NEARBY_ROUTE, routes_by_laureate[key]) if key in routed_people else ""]
            for key in ordered_people
        ],
        "places": result_places,
    }


def _descending_records(records: Iterable[AwardRecord]) -> list[AwardRecord]:
    ordered = sorted(records, key=lambda record: record.award_record_id)
    ordered.sort(key=lambda record: record.year, reverse=True)
    ordered.sort(key=lambda record: _year_prefix(record.year, record.award_record_id), reverse=True)
    return ordered


def _category_slugs(categories: set[str]) -> dict[str, str]:
    grouped: dict[str, list[str]] = {}
    for category in categories:
        grouped.setdefault(slugify(category), []).append(category)
    result: dict[str, str] = {}
    for base, values in grouped.items():
        for number, category in enumerate(sorted(values), start=1):
            result[category] = base if number == 1 else f"{base}-{number}"
    return result


def _read_affiliation(row: sqlite3.Row, position: int) -> AwardAffiliation:
    """Read one affiliation from either store — both spell the six columns the same way."""
    return AwardAffiliation(
        position=position,
        name=_text(row["affiliation_name"]),
        sub_name=_text(row["affiliation_sub_name"]),
        city=_text(row["affiliation_city"]),
        country=_text(row["affiliation_country"]),
        coordinates=_text(row["affiliation_coordinates"]),
        wikidata_qid=_text(row["affiliation_wikidata_qid"]),
    )


def read_database(database: Path) -> tuple[list[Ranking], list[AffiliationProfile], list[AwardRecord]]:
    if not database.is_file():
        raise BuildFailure("database is missing")
    with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN")
        ranking_rows = connection.execute(
            """
            SELECT award_wikidata_qid, prize_name, slug, url, score, blurb, reasoning
            FROM award_ranking
            ORDER BY score DESC
            """
        ).fetchall()
        profile_rows = connection.execute(
            "SELECT affiliation_wikidata_qid, logo_url, description, application_url, kind "
            "FROM affiliations ORDER BY affiliation_wikidata_qid"
        ).fetchall()
        award_rows = connection.execute(f"SELECT {', '.join(AWARD_COLUMNS)} FROM awards").fetchall()
        # Positions 2+ live in their own table, which a database predating this feature simply does not have.
        extra_rows: list[sqlite3.Row] = []
        if connection.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'award_extra_affiliations'").fetchone():
            extra_rows = connection.execute(
                """
                SELECT award_record_id, position, affiliation_name, affiliation_sub_name, affiliation_wikidata_qid,
                       affiliation_city, affiliation_country, affiliation_coordinates
                FROM award_extra_affiliations
                ORDER BY award_record_id, position
                """
            ).fetchall()
        connection.commit()

    rankings = [
        Ranking(
            qid=_text(row["award_wikidata_qid"]),
            prize_name=_text(row["prize_name"]),
            slug=_text(row["slug"]),
            url=_text(row["url"]),
            score=row["score"],
            blurb=_text(row["blurb"]),
            reasoning=_text(row["reasoning"]),
            logo={
                "nobel-prize": "static/logos/nobel-prize.png",
                "fields-medal": "static/logos/fields-medal.png",
                "turing-award": "static/logos/turing-award.jpg",
                "max-planck-medal": "static/logos/max-planck-medal.png",
                "abel-prize": "static/logos/abel-prize.png",
                "lasker-award": "static/logos/lasker-award.svg",
                "canada-gairdner-international-award": "static/logos/canada-gairdner-international-award.svg",
                "wolf-prize": "static/logos/wolf-prize.png",
                "kyoto-prize": "static/logos/kyoto-prize.png",
                "crafoord-prize": "static/logos/crafoord-prize.png",
                "shaw-prize": "static/logos/shaw-prize.png",
                "japan-prize": "static/logos/japan-prize.png",
                "breakthrough-prize": "static/logos/breakthrough-prize.svg",
                "kavli-prize": "static/logos/kavli-prize.png",
                "millennium-technology-prize": "static/logos/millennium-technology-prize.svg",
                "the-brain-prize": "static/logos/the-brain-prize.png",
            }.get(_text(row["slug"]), ""),
        )
        for row in ranking_rows
    ]
    profiles = [
        AffiliationProfile(
            qid=_text(row["affiliation_wikidata_qid"]),
            logo_url=_text(row["logo_url"]),
            description=_text(row["description"]),
            application_url=_text(row["application_url"]),
            kind=_text(row["kind"]),
        )
        for row in profile_rows
    ]
    extras: dict[str, list[AwardAffiliation]] = {}
    for row in extra_rows:
        extras.setdefault(_text(row["award_record_id"]), []).append(_read_affiliation(row, row["position"]))

    records: list[AwardRecord] = []
    for row in award_rows:
        # The flat columns are position 1 and the table is positions 2+; a wholly blank flat set records no affiliation.
        first = _read_affiliation(row, 1)
        rest = extras.get(_text(row["award_record_id"]), ())
        recorded = any(_nonblank(value) for value in (first.name, first.sub_name, first.city, first.country, first.coordinates, first.wikidata_qid))
        records.append(
            AwardRecord(
                *(_text(row[column]) for column in AWARD_COLUMNS),
                affiliations=(first, *rest) if recorded else tuple(rest),
            )
        )
    return rankings, profiles, records


def _by_motivation(pairs: Iterable[tuple[AwardRecord, str]]) -> tuple[tuple[str, tuple[tuple[AwardRecord, str], ...]], ...]:
    """Collapse recipients who share one citation into a single group.

    A shared prize carries one motivation for every recipient. Printing it under each name repeats the same sentence
    two or three times per year. Groups keep the order in which their first recipient appeared.
    """
    groups: dict[str, list[tuple[AwardRecord, str]]] = {}
    for record, route in pairs:
        groups.setdefault(record.motivation, []).append((record, route))
    return tuple((motivation, tuple(members)) for motivation, members in groups.items())


def _named_affiliations(record: AwardRecord) -> tuple[AwardAffiliation, ...]:
    """The affiliation rows that name an institution the rankings should count."""
    return tuple(item for item in record.affiliations if _nonblank(item.name) and item.name not in AFFILIATION_BLOCKLIST)


def _born_countries(person: Laureate) -> Iterable[str]:
    return next(((record.birth_country.strip(),) for record, _ in person.awards if _nonblank(record.birth_country)), ())


def _awarded_countries(person: Laureate) -> Iterable[str]:
    return {affiliation.country.strip() for record, _ in person.awards for affiliation in record.affiliations if _nonblank(affiliation.country)}


def _died_countries(person: Laureate) -> Iterable[str]:
    return next(((record.death_country.strip(),) for record, _ in person.awards if _nonblank(record.death_country)), ())


MEMBERS = {
    "Born": _born_countries,
    "Awarded": _awarded_countries,
    "Died": _died_countries,
}


def plan_country_places(
    people: list[Laureate],
    view: str,
    countries_for: Callable[[Laureate], Iterable[str]],
) -> list[Place]:
    """Rank countries by distinct laureates under one country-membership rule."""
    by_country: dict[str, list[Laureate]] = {}
    for person in people:
        for country in countries_for(person):
            by_country.setdefault(country, []).append(person)

    countries: list[Place] = []
    slugs: dict[str, str] = {}
    for name, members in by_country.items():
        slug = slugify(name)
        if slug in slugs:
            raise BuildFailure(f"duplicate country slug slug={slug} name={name!r} other={slugs[slug]!r}")
        if slug in RESERVED_COUNTRY_SEGMENTS:
            raise BuildFailure(f"country slug collides with a reserved route slug={slug} name={name!r}")
        slugs[slug] = name
        countries.append(
            Place(
                name,
                slug,
                f"{COUNTRIES_ROUTE}{slug}/{view}/",
                tuple(sorted(members, key=lambda person: (-len(person.awards), _surname_key(person.name)))),
            )
        )
    countries.sort(key=lambda place: (-len(place.people), place.name))
    return countries


def plan_city_places(records: Iterable[AwardRecord], people: Iterable[Laureate]) -> list[Place]:
    """Rank affiliation cities by distinct, QID-linked laureates.

    A city is its present-day city/country pair.  Coordinates are evidence for every
    included affiliation, but do not split a city when institutions have different
    points within it.
    """
    people_by_qid = {person.qid: person for person in people}
    members_by_place: dict[tuple[str, str], set[str]] = {}
    for record in records:
        qid = record.laureate_wikidata_qid.strip()
        if not qid:
            continue
        for affiliation in record.affiliations:
            city, country = affiliation.city.strip(), affiliation.country.strip()
            if not city or not country:
                continue
            parse_map_points(affiliation.coordinates, record.award_record_id, "affiliation_coordinates", multiple=False)
            members_by_place.setdefault((city, country), set()).add(qid)

    slugs: dict[str, str] = {}
    cities: list[Place] = []
    for (city, country), members in members_by_place.items():
        name = f"{city}, {country}"
        slug = slugify(f"{city}-{country}")
        if slug in slugs:
            raise BuildFailure(f"duplicate city slug slug={slug} name={name!r} other={slugs[slug]!r}")
        slugs[slug] = name
        cities.append(
            Place(
                name,
                slug,
                f"{CITIES_ROUTE}{slug}/",
                tuple(
                    sorted(
                        (people_by_qid[qid] for qid in members),
                        key=lambda person: (-len(person.awards), _surname_key(person.name)),
                    )
                ),
                city,
                country,
            )
        )
    cities.sort(key=lambda place: (-len(place.people), place.name))
    return cities


def plan_per_capita_places(places: Iterable[Place], population_file: Path = POPULATION_FILE) -> list[tuple[Place, float]]:
    """Rank country places by distinct laureates per million people, matching the Explorer rate views."""
    places = list(places)
    populations = load_population([place.name for place in places], population_file)
    rates = [
        (place, len(place.people) / population * 1_000_000)
        for place, population in zip(places, populations, strict=True)
        if population and len(place.people) >= 5
    ]
    return sorted(rates, key=lambda entry: (-entry[1], entry[0].name))


def plan_income_adjusted_award_rankings(
    country_names: list[str],
    comparison: list[dict[str, int | float]],
) -> list[dict[str, int | float]]:
    """Rank award records per $1 billion of 2024 GDP PPP."""
    rows = [
        {
            **row,
            "rate": float(row["awards_per_million"]) / float(row["gdp_per_capita"]) * 1_000,
        }
        for row in comparison
    ]
    return sorted(rows, key=lambda row: (-float(row["rate"]), country_names[int(row["country_idx"])]))


def plan_affiliations(
    records: list[AwardRecord],
    record_routes: dict[str, str],
    profiles_by_qid: dict[str, AffiliationProfile],
) -> list[Affiliation]:
    """Rank affiliations by laureate, never by award record.

    Affiliations are keyed on (institution, unit) so that a school ranks under its parent while still being shown.
    Someone recorded under both Harvard Medical School and Harvard University appears in two units and once in
    Harvard's own count, which is why a parent's count is a union and not a sum.
    """
    laureates_by_name: dict[str, set[str]] = {}
    units_by_name: dict[str, dict[str, set[str]]] = {}
    awards_by_name: dict[str, list[AwardLink]] = {}
    for record in records:
        for affiliation in _named_affiliations(record):
            awards_by_name.setdefault(affiliation.name, []).append(AwardLink(record, affiliation, record_routes[record.award_record_id]))
            if _nonblank(record.laureate_wikidata_qid):
                laureates_by_name.setdefault(affiliation.name, set()).add(record.laureate_wikidata_qid)
                if affiliation.sub_name:
                    units_by_name.setdefault(affiliation.name, {}).setdefault(affiliation.sub_name, set()).add(record.laureate_wikidata_qid)

    names_by_slug: dict[str, list[str]] = {}
    for name in set(awards_by_name) | set(laureates_by_name):
        names_by_slug.setdefault(affiliation_slug(name), []).append(name)

    affiliations: list[Affiliation] = []
    for slug, names in names_by_slug.items():
        display = max(names, key=lambda name: (len(awards_by_name.get(name, ())), name))
        laureates: set[str] = set()
        units: dict[str, set[str]] = {}
        awards: list[AwardLink] = []
        for name in names:
            laureates.update(laureates_by_name.get(name, ()))
            for unit, members in units_by_name.get(name, {}).items():
                units.setdefault(unit, set()).update(members)
            awards.extend(awards_by_name.get(name, ()))
        awards.sort(
            key=lambda link: (_year_prefix(link.record.year, link.record.award_record_id), link.record.award_record_id),
            reverse=True,
        )
        subject_counts: dict[str, int] = {}
        for link in awards:
            subject_counts[link.record.high_school_subject] = subject_counts.get(link.record.high_school_subject, 0) + 1
        subjects = tuple(
            (subject, f"{SUBJECTS_ROUTE}{slugify(subject)}/")
            for subject in sorted(subject_counts, key=lambda subject: (-subject_counts[subject], subject))
        )
        qids = {link.affiliation.wikidata_qid for link in awards if _nonblank(link.affiliation.wikidata_qid)}
        matched_profiles = [profiles_by_qid[qid] for qid in qids if qid in profiles_by_qid]
        if matched_profiles and len(qids) != 1:
            raise BuildFailure(f"conflicting affiliation metadata route={AFFILIATIONS_ROUTE}{slug}/ qids={','.join(sorted(qids))}")
        openalex_ids = {
            link.record.institution_openalex_id
            for link in awards
            if link.affiliation.position == 1 and _nonblank(link.record.institution_openalex_id)
        }
        rors = {
            link.record.affiliate_ror
            for link in awards
            if link.affiliation.position == 1 and _nonblank(link.record.affiliate_ror)
        }
        affiliations.append(
            Affiliation(
                display,
                slug,
                f"{AFFILIATIONS_ROUTE}{slug}/",
                len(laureates),
                _ranked(units),
                tuple(awards),
                subjects,
                matched_profiles[0] if matched_profiles else None,
                next(iter(openalex_ids), ""),
                next(iter(rors), ""),
                next(iter(qids)) if len(qids) == 1 else "",
            )
        )
    affiliations.sort(key=lambda affiliation: (-affiliation.count, affiliation.name))
    return affiliations


def plan_affiliation_countries(affiliations: list[Affiliation]) -> list[AffiliationCountry]:
    """Group institutions under the countries their awards were recorded in.

    Every count here is scoped to the country. An institution recorded in two countries contributes only the laureates
    recorded there to each page, so the rows of one page can be compared with each other and the country's own laureate
    total is the union of its rows rather than their sum.
    """
    members_by_country: dict[str, list[RankedAffiliation]] = {}
    laureates_by_country: dict[str, set[str]] = {}
    cities_by_country: dict[str, set[str]] = {}
    slugs: dict[str, str] = {}
    for affiliation in affiliations:
        laureates: dict[str, set[str]] = {}
        cities: dict[str, list[str]] = {}
        for link in affiliation.awards:
            if not _nonblank(link.affiliation.country):
                continue
            name = link.affiliation.country.strip()
            laureates.setdefault(name, set()).add(link.record.laureate_wikidata_qid)
            if _nonblank(link.affiliation.city):
                cities.setdefault(name, []).append(link.affiliation.city.strip())
        for name, qids in laureates.items():
            slug = slugify(name)
            if slugs.setdefault(slug, name) != name:
                raise BuildFailure(f"duplicate affiliation country slug slug={slug} name={name!r} other={slugs[slug]!r}")
            city = _commonest(cities.get(name, ()))
            members_by_country.setdefault(name, []).append(RankedAffiliation(affiliation, len(qids), city))
            laureates_by_country.setdefault(name, set()).update(qids)
            if city:
                cities_by_country.setdefault(name, set()).add(city)

    countries = [
        AffiliationCountry(
            name,
            slugify(name),
            f"{COUNTRY_AFFILIATIONS_ROUTE}{slugify(name)}/",
            tuple(sorted(members, key=lambda row: (-row.count, row.affiliation.name))),
            len(laureates_by_country[name]),
            len(cities_by_country.get(name, ())),
        )
        for name, members in members_by_country.items()
    ]
    countries.sort(key=lambda country: (-len(country.members), country.name))
    return countries


def plan_subject_affiliations(affiliations: list[Affiliation]) -> dict[str, tuple[RankedAffiliation, ...]]:
    """Rank institutions per subject, counting laureates within the subject rather than across the institution."""
    members: dict[str, list[RankedAffiliation]] = {}
    for affiliation in affiliations:
        laureates: dict[str, set[str]] = {}
        locations: dict[str, list[tuple[str, str]]] = {}
        for link in affiliation.awards:
            laureates.setdefault(link.record.high_school_subject, set()).add(link.record.laureate_wikidata_qid)
            if _nonblank(link.affiliation.city) or _nonblank(link.affiliation.country):
                locations.setdefault(link.record.high_school_subject, []).append(
                    (link.affiliation.city.strip(), link.affiliation.country.strip())
                )
        for subject, qids in laureates.items():
            city, country = _commonest(locations.get(subject, ())) if locations.get(subject) else ("", "")
            members.setdefault(subject, []).append(RankedAffiliation(affiliation, len(qids), ", ".join(part for part in (city, country) if part), city, country))
    return {
        subject: tuple(sorted(rows, key=lambda row: (-row.count, row.affiliation.name)))
        for subject, rows in members.items()
    }


def _commonest(values: Iterable[str]) -> str:
    counts = Counter(values)
    return max(counts, key=lambda value: (counts[value], value)) if counts else ""


def _ranked(units: dict[str, set[str]]) -> tuple[tuple[str, int], ...]:
    return tuple(sorted(((unit, len(members)) for unit, members in units.items()), key=lambda row: (-row[1], row[0])))


def _surname_key(name: str) -> tuple[str, str]:
    """Order people by the last word of their name, then the whole name."""
    slug = slugify(name)
    return (slug.rsplit("-", 1)[-1], slug)


def person_routes(records: list[AwardRecord]) -> dict[str, str]:
    """Map each laureate QID to its page route.

    The QID is the identity: one person holds one route no matter how many awards they won. Records without a QID get
    no person page — they cannot be merged with confidence, and a wrong merge is worse than a missing page.
    """
    names: dict[str, str] = {}
    for record in records:
        if not _nonblank(record.laureate_wikidata_qid):
            continue
        previous = names.setdefault(record.laureate_wikidata_qid, record.full_name)
        if previous != record.full_name:
            raise BuildFailure(f"laureate recorded under two names qid={record.laureate_wikidata_qid} names={previous!r} {record.full_name!r}")

    routes: dict[str, str] = {}
    owners: dict[str, str] = {}
    for qid, name in names.items():
        slug = slugify(name)
        if slug in owners:
            raise BuildFailure(f"duplicate person slug slug={slug} qid={qid} other_qid={owners[slug]}")
        owners[slug] = qid
        routes[qid] = f"{PEOPLE_ROUTE}{slug}/"
    return routes


def plan_people(
    records: list[AwardRecord],
    routes: dict[str, str],
    record_routes: dict[str, str],
    subject_order: dict[str, int],
) -> list[Laureate]:
    grouped: dict[str, list[AwardRecord]] = {}
    for record in records:
        if _nonblank(record.laureate_wikidata_qid):
            grouped.setdefault(record.laureate_wikidata_qid, []).append(record)

    people = [
        Laureate(
            qid,
            awards[0].full_name,
            routes[qid],
            tuple(
                (record, record_routes[record.award_record_id])
                for record in sorted(awards, key=lambda record: (_year_prefix(record.year, record.award_record_id), record.award_record_id))
            ),
            tuple(
                (subject, f"{SUBJECTS_ROUTE}{slugify(subject)}/")
                for subject in sorted(
                    {record.high_school_subject for record in awards if _nonblank(record.high_school_subject)},
                    key=subject_order.__getitem__,
                )
            ),
        )
        for qid, awards in grouped.items()
    ]
    people.sort(key=lambda person: _surname_key(person.name))
    return people


def plan_subjects(people: list[Laureate], subject_counts: dict[str, int], affiliations: list[Affiliation]) -> list[Subject]:
    by_subject = plan_subject_affiliations(affiliations)
    subjects: list[Subject] = []
    for name in sorted(subject_counts, key=lambda subject: (-subject_counts[subject], subject)):
        members: list[Laureate] = []
        for person in people:
            awards = tuple((record, route) for record, route in person.awards if record.high_school_subject == name)
            if awards:
                members.append(Laureate(person.qid, person.name, person.route, awards, person.subjects))
        members.sort(key=lambda person: (-len(person.awards), _surname_key(person.name)))
        route = f"{SUBJECTS_ROUTE}{slugify(name)}/"
        subjects.append(
            Subject(
                name,
                route,
                f"{route}{COUNTRY_AFFILIATIONS_SEGMENT}/",
                f"{route}recent/",
                subject_counts[name],
                tuple(members),
                by_subject.get(name, ()),
            )
        )
    return subjects


def plan_recent_subject_awards(records: Iterable[AwardRecord], record_routes: dict[str, str]) -> RecentSubjectAwards:
    subject_records = list(records)
    latest_year = max(_year_prefix(record.year, record.award_record_id) for record in subject_records)
    earliest_year = latest_year - SUBJECT_RECENT_YEARS + 1
    recent_records = [
        record
        for record in subject_records
        if earliest_year <= _year_prefix(record.year, record.award_record_id) <= latest_year
    ]
    recent_records.sort(key=lambda record: (record.prize_name, record.full_name, record.award_record_id))
    recent_records.sort(key=lambda record: (_year_prefix(record.year, record.award_record_id), record.year), reverse=True)
    by_year: dict[str, dict[str, list[tuple[AwardRecord, str]]]] = {}
    for record in recent_records:
        by_year.setdefault(record.year, {}).setdefault(record.prize_name, []).append(
            (record, record_routes[record.award_record_id])
        )
    groups = tuple(
        (year, tuple((prize_name, tuple(recipients)) for prize_name, recipients in prizes.items()))
        for year, prizes in by_year.items()
    )
    return RecentSubjectAwards(earliest_year, latest_year, len(recent_records), sum(len(prizes) for _, prizes in groups), groups)


def index_rankings(rankings: list[Ranking]) -> dict[str, Ranking]:
    ranking_by_qid: dict[str, Ranking] = {}
    slugs: set[str] = set()
    scores: set[int] = set()
    for ranking in rankings:
        if ranking.qid in ranking_by_qid:
            raise BuildFailure(f"duplicate ranking qid={ranking.qid}")
        if not SLUG.fullmatch(ranking.slug):
            raise BuildFailure(f"invalid prize slug qid={ranking.qid}")
        if ranking.slug in slugs:
            raise BuildFailure("duplicate prize slug")
        if (
            type(ranking.score) is not int
            or not 0 <= ranking.score <= 100
            or ranking.score in scores
            or not all(_nonblank(value) for value in (ranking.prize_name, ranking.blurb, ranking.reasoning))
        ):
            raise BuildFailure(f"invalid ranking qid={ranking.qid}")
        validate_official_url(ranking.url)
        ranking_by_qid[ranking.qid] = ranking
        slugs.add(ranking.slug)
        scores.add(ranking.score)
    return ranking_by_qid


def index_records(records: list[AwardRecord]) -> dict[str, list[AwardRecord]]:
    live_names: dict[str, str] = {}
    records_by_qid: dict[str, list[AwardRecord]] = {}
    seen_record_ids: set[str] = set()
    for record in records:
        if not record.award_record_id or record.award_record_id in seen_record_ids:
            raise BuildFailure("missing or duplicate award record ID")
        seen_record_ids.add(record.award_record_id)
        if not _nonblank(record.full_name):
            raise BuildFailure(f"missing winner name record_id={record.award_record_id}")
        if not _nonblank(record.high_school_subject):
            raise BuildFailure(f"missing subject record_id={record.award_record_id}")
        if record.high_school_subject not in SUBJECTS:
            raise BuildFailure(f"invalid subject record_id={record.award_record_id}")
        _year_prefix(record.year, record.award_record_id)
        previous_name = live_names.setdefault(record.award_wikidata_qid, record.prize_name)
        if previous_name != record.prize_name:
            raise BuildFailure(f"inconsistent prize name qid={record.award_wikidata_qid}")
        records_by_qid.setdefault(record.award_wikidata_qid, []).append(record)
    return records_by_qid


def index_profiles(profiles: Iterable[AffiliationProfile]) -> dict[str, AffiliationProfile]:
    profiles_by_qid: dict[str, AffiliationProfile] = {}
    for profile in profiles:
        if not WIKIDATA_QID.fullmatch(profile.qid):
            raise BuildFailure(f"invalid affiliation QID qid={profile.qid}")
        if profile.qid in profiles_by_qid:
            raise BuildFailure(f"duplicate affiliation profile qid={profile.qid}")
        profiles_by_qid[profile.qid] = profile
    return profiles_by_qid
