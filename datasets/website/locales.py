# SPDX-License-Identifier: GPL-2.0-or-later
"""Multilingual i18n catalogue loading, validation, and localized site planning."""

from __future__ import annotations

import json
import posixpath
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any

import tomllib

from website.models import (
    EXPLORER_ROUTE,
    FACT_FIELDS,
    FIXED_STABLE_KEYS,
    I18N_DIR,
    LANGUAGE_CODES,
    MAP_ROUTE,
    NEARBY_ROUTE,
    NOBEL_QID,
    NUMBER_SEPARATORS,
    SEGMENT_DEFAULTS,
    SLUG,
    SUBJECTS,
    TEMPLATES,
    TITLE_LIMIT,
    WIKIDATA_QID,
    Affiliation,
    AffiliationCountry,
    AffiliationProfile,
    AwardRecord,
    Breadcrumb,
    BuildFailure,
    Language,
    Laureate,
    PageJob,
    Place,
    Ranking,
    SitePlan,
    Subject,
    _format_fields,
    _localized_affiliation_name,
    _localized_place_label,
    _localized_route_target,
    _nonblank,
    _term_route_slug,
    format_number,
    relative_route,
    slugify,
)
from website.pages import _clamp, _year_span, create_site_plan


def _catalogue_mapping(value: object, code: str, section: str) -> dict[str, str]:
    if not isinstance(value, dict):
        raise BuildFailure(f"language={code} {section} must be a table")
    result: dict[str, str] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not isinstance(item, str) or not item:
            raise BuildFailure(f"language={code} {section} invalid={key!r}")
        result[key] = item
    return result


def _language_from_catalogue(code: str, catalogue: Mapping[str, object], labels: Mapping[str, str]) -> Language:
    prefix = catalogue.get("prefix")
    group = catalogue.get("group")
    decimal = catalogue.get("decimal")
    if catalogue.get("code") != code:
        raise BuildFailure(f"language={code} code is invalid")
    if not isinstance(prefix, str) or (prefix and (not prefix.startswith("/") or not prefix.endswith("/"))):
        raise BuildFailure(f"language={code} prefix is invalid")
    if not isinstance(group, str) or not isinstance(decimal, str) or (group, decimal) != NUMBER_SEPARATORS[code]:
        raise BuildFailure(f"language={code} number separators are invalid")
    segments = _catalogue_mapping(catalogue.get("segments"), code, "segments")
    if set(segments) != set(SEGMENT_DEFAULTS):
        missing = sorted(set(SEGMENT_DEFAULTS) - set(segments))
        extra = sorted(set(segments) - set(SEGMENT_DEFAULTS))
        raise BuildFailure(f"language={code} segments keys missing={missing!r} extra={extra!r}")
    for key, value in segments.items():
        if not SLUG.fullmatch(value):
            raise BuildFailure(f"language={code} segments invalid={key}")
    ui = _catalogue_mapping(catalogue.get("ui"), code, "ui")
    for key, value in ui.items():
        _format_fields(value, code, key)
    raw_terms = catalogue.get("terms")
    if not isinstance(raw_terms, dict):
        raise BuildFailure(f"language={code} terms must be a table")
    required_term_sections = {"prize", "category", "country", "subject", "laureate_type"}
    if not required_term_sections.issubset(raw_terms):
        missing = sorted(required_term_sections - set(raw_terms))
        raise BuildFailure(f"language={code} terms missing={missing!r}")
    terms = {section: _catalogue_mapping(raw_terms[section], code, f"terms.{section}") for section in required_term_sections}
    raw_ranking = catalogue.get("ranking")
    if not isinstance(raw_ranking, dict):
        raise BuildFailure(f"language={code} ranking must be a table")
    ranking: dict[str, str] = {}
    for qid, item in raw_ranking.items():
        if not WIKIDATA_QID.fullmatch(qid) or not isinstance(item, dict) or not isinstance(item.get("blurb"), str) or not item["blurb"]:
            raise BuildFailure(f"language={code} ranking invalid={qid!r}")
        ranking[qid] = item["blurb"]
    reviewed = catalogue.get("reviewed")
    if not isinstance(reviewed, list) or not all(isinstance(key, str) for key in reviewed) or len(reviewed) != len(set(reviewed)):
        raise BuildFailure(f"language={code} reviewed is invalid")
    available = {
        *(f"segments.{key}" for key in segments),
        *(f"ui.{key}" for key in ui),
        *(f"terms.{section}.{key}" for section, values in terms.items() for key in values),
        *(f"ranking.{qid}.blurb" for qid in ranking),
    }
    unknown_reviewed = sorted(set(reviewed) - available)
    if unknown_reviewed:
        raise BuildFailure(f"language={code} reviewed missing={unknown_reviewed[0]}")
    return Language(
        code,
        prefix,
        MappingProxyType(segments),
        MappingProxyType(ui),
        MappingProxyType({section: MappingProxyType(values) for section, values in terms.items()}),
        MappingProxyType(ranking),
        MappingProxyType(dict(labels)),
        group,
        decimal,
        frozenset(reviewed),
    )


def _live_catalogue_values(
    rankings: Iterable[Ranking], records: Iterable[AwardRecord]
) -> dict[str, set[str]]:
    rankings = list(rankings)
    records = list(records)
    countries = {
        value.strip()
        for record in records
        for value in (
            record.birth_country,
            record.death_country,
            *(record.citizenship_countries.split(";")),
            *(affiliation.country for affiliation in record.affiliations),
        )
        if value.strip()
    }
    return {
        "prize": {ranking.prize_name for ranking in rankings} | {record.prize_name for record in records},
        "category": {record.category for record in records if _nonblank(record.category)},
        "country": countries,
        "subject": set(SUBJECTS) | {record.high_school_subject for record in records if _nonblank(record.high_school_subject)},
        "laureate_type": {"Individual", "Organization"},
    }


def _required_ui_keys(template_dir: Path) -> set[str]:
    keys = {
        match.group(1)
        for template in TEMPLATES
        for match in re.finditer(r"\b(?:t|browser_t)\(\s*[\"']([^\"']+)[\"']", (template_dir / template).read_text(encoding="utf-8"))
        if not match.group(1).endswith(".")
    }
    keys.update(f"home.total.{key}" for key in ("laureates", "awards", "prizes", "years", "countries", "subjects", "institutions"))
    keys.update(f"fact.{attribute}" for _label, attribute in FACT_FIELDS)
    keys.update(
        {
            "city.label", "home.hero_heading", "awards.heading", "common.all_cities", "meta.award-with-category",
            "meta.error.title", "meta.error.description",
        }
    )
    keys.update(f"view.{view}" for view in ("born", "awarded", "died", "timeline"))
    keys.update(
        f"crumb.{crumb}"
        for crumb in (
            "home", "awards", "people", "countries", "cities", "institutions", "universities", "by-country", "subjects", "recent",
            "every-winner", "page",
        )
    )
    for view in ("born", "awarded", "died", "cities"):
        keys.update((f"countries.{view}.eyebrow", f"countries.{view}.blurb", f"countries.{view}.caveat", f"country.{view}.eyebrow", f"country.{view}.blurb"))
    metadata = (
        "home", "awards", "people", "prize", "prize-winners", "category", "prize-year", "category-year", "winner", "person",
        "subjects", "subject", "subject-affiliations", "subject-recent", "countries-born", "countries-awarded", "countries-died",
        "cities", "country-born", "country-awarded", "country-died", "country-timeline", "city", "cities-per-capita", "affiliation-countries",
        "affiliation-country", "affiliations", "affiliation", "universities", "universities-countries", "map", "map-subject",
        "explorer", "nearby", "about",
    )
    keys.update(f"meta.{name}.{field}" for name in metadata for field in ("title", "description"))
    keys.update(
        {
            "share.laureate-description", "share.institution-description", "share.card.prize-kind", "share.card.rank-label",
            "share.card.award-count-label", "share.card.subjects-label",
        }
    )
    for generic in ("default", "laureates", "institutions", "universities", "map", "nearby"):
        keys.update((f"share.generic.{generic}.title", f"share.generic.{generic}.subtitle"))
    keys.update(
        {
            "llms.title", "llms.intro", "llms.pages", "llms.provenance", "llms.start_heading", "llms.start_prizes",
            "llms.start_people", "llms.start_countries", "llms.start_cities", "llms.start_affiliations", "llms.start_universities",
            "llms.start_subjects", "llms.start_about", "llms.patterns_heading", "llms.patterns", "llms.winner_heading",
            "llms.winner_intro", "llms.subject_heading", "llms.subject_intro", "llms.bulk_heading", "llms.bulk_intro",
            "llms.bulk_explorer", "llms.bulk_map", "llms.bulk_nearby", "llms.prize-winner", "llms.prize-year",
            "llms.prize_year.categories", "llms.prize_year.years", "llms.category", "llms.subject",
        }
    )
    return keys


def _validate_languages(
    languages: tuple[Language, ...], rankings: Iterable[Ranking], records: Iterable[AwardRecord], template_dir: Path
) -> None:
    by_code = {language.code: language for language in languages}
    if tuple(by_code) not in (("en",), LANGUAGE_CODES):
        raise BuildFailure(f"language codes must be en or {', '.join(LANGUAGE_CODES)}")
    if len({language.prefix for language in languages}) != len(languages):
        raise BuildFailure("language prefixes must be unique")
    english = by_code["en"]
    if english.prefix or dict(english.segments) != SEGMENT_DEFAULTS:
        raise BuildFailure("language=en route segments differ from public English routes")
    values = _live_catalogue_values(rankings, records)
    ranking_qids = {ranking.qid for ranking in rankings}
    english_ui = english.ui
    required_ui = _required_ui_keys(template_dir)
    plural_bases = {key for key in required_ui if f"{key}.one" in english_ui and f"{key}.other" in english_ui}
    required_ui.difference_update(plural_bases)
    required_ui.update(f"{key}.{form}" for key in plural_bases for form in ("one", "other"))
    for language in languages:
        if language.code != "en" and language.prefix != f"/{language.code}/":
            raise BuildFailure(f"language={language.code} prefix is invalid")
        for section, required in values.items():
            missing = sorted(required - set(language.terms[section]))
            if missing:
                raise BuildFailure(f"language={language.code} terms.{section} missing={missing[0]!r}")
        missing_rankings = sorted(ranking_qids - set(language.ranking))
        if missing_rankings:
            raise BuildFailure(f"language={language.code} ranking missing={missing_rankings[0]}")
        if set(language.ui) != set(english_ui):
            missing = sorted(set(english_ui) - set(language.ui))
            extra = sorted(set(language.ui) - set(english_ui))
            raise BuildFailure(f"language={language.code} ui keys missing={missing[:1]!r} extra={extra[:1]!r}")
        missing_ui = sorted(required_ui - set(language.ui))
        if missing_ui:
            raise BuildFailure(f"language={language.code} ui missing={missing_ui[0]}")
        for key, value in language.ui.items():
            if _format_fields(value, language.code, key) != _format_fields(english_ui[key], "en", key):
                raise BuildFailure(f"language={language.code} ui placeholders={key}")
        route_values = (
            *language.segments.values(),
            *(_term_route_slug(language, "category", value, slugify(value)) for value in values["category"]),
            *(_term_route_slug(language, "country", value, slugify(value)) for value in values["country"]),
            *(_term_route_slug(language, "subject", value, slugify(value)) for value in values["subject"]),
        )
        if any(not value for value in route_values):
            raise BuildFailure(f"language={language.code} route value is blank")
        reserved = {
            language.segment("country_affiliations"),
            language.segment("awarded"),
            language.segment("cities"),
            language.segment("cities-per-capita"),
            language.segment("died"),
        }
        for country in values["country"]:
            if _term_route_slug(language, "country", country, slugify(country)) in reserved:
                raise BuildFailure(f"language={language.code} country route collides={country!r}")
        if language.code == "en":
            for section in ("category", "country", "subject"):
                for value in values[section]:
                    if slugify(language.term(section, value)) != slugify(value):
                        raise BuildFailure(f"language=en terms.{section} route changed={value!r}")


def load_languages(
    rankings: Iterable[Ranking],
    records: Iterable[AwardRecord],
    i18n_dir: Path = I18N_DIR,
    language_codes: tuple[str, ...] = LANGUAGE_CODES,
) -> tuple[Language, ...]:
    """Load the selected committed catalogues before planning or creating any output directory."""
    if language_codes not in (("en",), LANGUAGE_CODES):
        raise BuildFailure(f"language codes must be en or {', '.join(LANGUAGE_CODES)}")
    labels_by_code = {code: {} for code in language_codes}
    if language_codes != ("en",):
        labels_path = i18n_dir / "labels.toml"
        try:
            labels_document = tomllib.loads(labels_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, tomllib.TOMLDecodeError) as error:
            raise BuildFailure("labels catalogue is missing or invalid") from error
        raw_labels = labels_document.get("labels")
        if not isinstance(raw_labels, dict):
            raise BuildFailure("labels catalogue is invalid")
        for qid, labels in raw_labels.items():
            if not WIKIDATA_QID.fullmatch(qid) or not isinstance(labels, dict):
                raise BuildFailure(f"labels invalid={qid!r}")
            for code in LANGUAGE_CODES[1:]:
                value = labels.get(code, "")
                if not isinstance(value, str):
                    raise BuildFailure(f"labels invalid={qid!r}")
                if value:
                    labels_by_code[code][qid] = value
    languages: list[Language] = []
    for code in language_codes:
        source = i18n_dir / f"{code}.toml"
        try:
            document = tomllib.loads(source.read_text(encoding="utf-8"))
        except (FileNotFoundError, tomllib.TOMLDecodeError) as error:
            raise BuildFailure(f"language={code} catalogue is missing or invalid") from error
        languages.append(_language_from_catalogue(code, document, labels_by_code[code]))
    result = tuple(languages)
    _validate_languages(result, rankings, records, i18n_dir.parent / "templates")
    return result


def _resolve_relative_route(source_route: str, value: str) -> str:
    if not value:
        return ""
    joined = posixpath.normpath(posixpath.join(source_route.strip("/") or ".", value.strip()))
    return "/" if joined == "." else f"/{joined.strip('/')}/"


def _localized_location_label(language: Language, city: str, country: str) -> str:
    if city and country:
        return language.city_label(city, country)
    if city:
        return city
    return language.term("country", country) if country else ""


def localized_explorer_payload(
    payload: dict[str, Any], language: Language, route_map: Mapping[str, str]
) -> dict[str, Any]:
    """Add localized labels while retaining all source keys used for joins and ranking."""
    localized = json.loads(json.dumps(payload))
    country_keys = list(localized["countries"])
    subject_keys = list(localized["subjects"])
    family_keys = [family["name"] for family in localized["families"]]
    localized["country_keys"] = country_keys
    localized["subject_keys"] = subject_keys
    localized["family_keys"] = family_keys
    localized["category_labels"] = {
        category: language.term("category", category)
        for person in localized["people"]
        for _year, _family, category, _subject in person["a"]
        if category
    }
    localized["countries"] = [language.term("country", country) for country in country_keys]
    localized["subjects"] = [language.term("subject", subject) for subject in subject_keys]
    for family, name in zip(localized["families"], family_keys, strict=True):
        family["key"] = name
        family["name"] = language.term("prize", name)
    localized_explorer_route = language.route(language.segment("explorer"))
    for person in localized["people"]:
        if person["r"]:
            target = _resolve_relative_route(EXPLORER_ROUTE, person["r"])
            person["r"] = relative_route(localized_explorer_route, _localized_route_target(target, route_map))
    for row in localized.get("city_awards_per_capita", ()):
        row["city_label"] = _localized_location_label(language, row["city"], row["country"])
    return localized


def localized_map_payload(
    payload: dict[str, Any], language: Language, page_route: str = MAP_ROUTE, route_map: Mapping[str, str] | None = None
) -> dict[str, Any]:
    localized = json.loads(json.dumps(payload))
    countries = {
        marker["country"]
        for markers in localized.values()
        if isinstance(markers, list)
        for marker in markers
        if marker.get("country")
    }
    localized["labels"] = {
        "subjects": {subject: language.term("subject", subject) for subject in SUBJECTS},
        "countries": {country: language.term("country", country) for country in countries},
    }
    for marker in (*localized.get("birth", ()), *localized.get("affiliation", ())):
        city = str(marker.get("city", ""))
        country = str(marker.get("country", ""))
        marker["title_key"] = marker["title"]
        marker["display_city"] = _localized_location_label(language, city, country)
        if marker.get("name"):
            marker["display_title"] = language.entity_label(str(marker.get("qid", "")), str(marker["name"]))
        else:
            marker["display_title"] = city or (language.term("country", country) if country else marker["title"])
        marker["title"] = marker["display_title"]
        if marker.get("r"):
            marker["r"] = relative_route(page_route, _localized_route_target(marker["r"], route_map or {}))
    return localized


def _localized_where(language: Language, value: str) -> str:
    for country in sorted(language.terms["country"], key=len, reverse=True):
        if value == country:
            return language.term("country", country)
        suffix = f", {country}"
        if value.endswith(suffix):
            return language.city_label(value[: -len(suffix)], country)
    return value


def localized_nearby_payload(
    payload: dict[str, Any], language: Language, route_map: Mapping[str, str]
) -> dict[str, Any]:
    localized = json.loads(json.dumps(payload))
    localized_route = language.route(language.segment("nearby"))
    for person in localized["people"]:
        if person[1]:
            target = _resolve_relative_route(NEARBY_ROUTE, person[1])
            person[1] = relative_route(localized_route, _localized_route_target(target, route_map))
    for place in localized["places"]:
        place["name_key"] = place["n"]
        if place["k"] == "a":
            place["n"] = language.entity_label(str(place.get("q", "")), str(place["n"]))
        elif not place["w"] and place["n"] in language.terms["country"]:
            place["n"] = language.term("country", place["n"])
        place["display_where"] = _localized_where(language, place["w"])
        if place["r"]:
            target = _resolve_relative_route(NEARBY_ROUTE, place["r"])
            place["r"] = relative_route(localized_route, _localized_route_target(target, route_map))
    return localized


def _stable_key(job: PageJob) -> str:
    """Return the language-independent identity for one canonical planner job."""
    context = job.context
    if key := FIXED_STABLE_KEYS.get(job.template):
        return key
    if job.template == "people.html":
        return f"people:{context['page_number']}"
    if job.template == "prize.html":
        return f"prize:{context['prize'].qid}"
    if job.template == "winners.html":
        return f"prize-winners:{context['prize'].qid}"
    if job.template == "category.html":
        return f"category:{context['prize'].qid}:{slugify(context['category'])}"
    if job.template == "winner.html":
        return f"winner:{context['record'].award_record_id}"
    if job.template == "person.html":
        return f"person:{context['person'].qid}"
    if job.template == "year.html":
        prize = context["prize"]
        parts = job.route.strip("/").split("/")
        if len(parts) == 2:
            return f"prize-year:{prize.qid}:{context['year']}"
        return f"category-year:{prize.qid}:{slugify(context['category'])}:{context['year']}"
    if job.template == "countries.html":
        return {"Born": "countries:born", "Awarded": "countries:awarded", "Died": "countries:died", "Cities": "cities"}[context["tab"]]
    if job.template == "country.html":
        if context["tab"] == "Cities":
            return f"city:{context['place'].slug}"
        return f"country:{context['tab'].lower()}:{context['place'].slug}"
    if job.template == "country_timeline.html":
        return f"country-timeline:{context['slug']}"
    if job.template == "affiliation_country.html":
        return f"affiliation-country:{context['place'].slug}"
    if job.template == "affiliation.html":
        return f"affiliation:{context['affiliation'].slug}"
    if job.template in {"subject.html", "subject_affiliations.html", "subject_recent.html"}:
        view = {
            "subject.html": "people",
            "subject_affiliations.html": "affiliations",
            "subject_recent.html": "recent",
        }[job.template]
        return f"subject:{slugify(context['subject'].name)}:{view}"
    if job.template == "map.html":
        return "map" if not context["initial_subject"] else f"map:{slugify(context['initial_subject'])}"
    raise BuildFailure(f"cannot assign stable key template={job.template} route={job.route}")


def _localized_award_route(language: Language, context: dict[str, Any], key: str, parts: list[str]) -> str:
    if key.startswith("people:"):
        number = int(key.rsplit(":", 1)[1])
        if number == 1:
            return language.route(language.segment("people"))
        return language.route(language.segment("people"), f"{language.segment('page')}-{number}")
    if key.startswith("prize:"):
        return language.route(parts[0])
    if key.startswith("prize-winners:"):
        return language.route(parts[0], language.segment("winners"))
    if key.startswith("category:"):
        return language.route(parts[0], _term_route_slug(language, "category", context["category"], parts[1]))
    if key.startswith("category-year:"):
        return language.route(parts[0], _term_route_slug(language, "category", context["category"], parts[1]), slugify(context["year"]))
    if key.startswith("prize-year:"):
        return language.route(parts[0], slugify(context["year"]))
    if key.startswith("winner:"):
        record: AwardRecord = context["record"]
        if len(parts) == 4:
            return language.route(parts[0], _term_route_slug(language, "category", record.category, parts[1]), parts[2], parts[3])
        return language.route(*parts)
    if key.startswith("person:"):
        return language.route(language.segment("people"), parts[-1])
    raise BuildFailure(f"cannot localize award route language={language.code} key={key}")


def _localized_place_route(language: Language, context: dict[str, Any], key: str) -> str:
    if key == "countries:born":
        return language.route(language.segment("countries"))
    if key == "countries:awarded":
        return language.route(language.segment("countries"), language.segment("awarded"))
    if key == "countries:died":
        return language.route(language.segment("countries"), language.segment("died"))
    if key.startswith("country:"):
        _country, view, _slug = key.split(":", 2)
        slug = _term_route_slug(language, "country", context["place"].name, context["place"].slug)
        return language.route(language.segment("countries"), slug, language.segment(view))
    if key.startswith("country-timeline:"):
        slug = _term_route_slug(language, "country", context["country"], context["slug"])
        return language.route(language.segment("countries"), slug, language.segment("timeline"))
    if key == "cities":
        return language.route(language.segment("countries"), language.segment("cities"))
    if key.startswith("city:"):
        return language.route(language.segment("countries"), language.segment("cities"), context["place"].slug)
    if key == "cities-per-capita":
        return language.route(language.segment("countries"), language.segment("cities-per-capita"))
    raise BuildFailure(f"cannot localize place route language={language.code} key={key}")


def _localized_directory_route(language: Language, context: dict[str, Any], key: str) -> str:
    if key == "affiliation-countries":
        return language.route(language.segment("countries"), language.segment("country_affiliations"))
    if key.startswith("affiliation-country:"):
        return language.route(
            language.segment("countries"),
            language.segment("country_affiliations"),
            _term_route_slug(language, "country", context["place"].name, context["place"].slug),
        )
    if key == "affiliations":
        return language.route(language.segment("affiliations"))
    if key.startswith("affiliation:"):
        return language.route(language.segment("affiliations"), context["affiliation"].slug)
    if key == "universities":
        return language.route(language.segment("universities"))
    if key == "universities:countries":
        return language.route(language.segment("universities"), language.segment("countries"))
    if key == "subjects":
        return language.route(language.segment("subjects"))
    if key.startswith("subject:"):
        _subject, canonical_slug, view = key.split(":", 2)
        subject: Subject = context["subject"]
        route = [language.segment("subjects"), _term_route_slug(language, "subject", subject.name, canonical_slug)]
        if view == "affiliations":
            route.append(language.segment("country_affiliations"))
        elif view == "recent":
            route.append(language.segment("recent"))
        return language.route(*route)
    if key == "map":
        return language.route(language.segment("map"))
    if key.startswith("map:"):
        canonical_slug = key.split(":", 1)[1]
        return language.route(language.segment("map"), _term_route_slug(language, "subject", context["initial_subject"], canonical_slug))
    if key in {"explorer", "nearby", "about"}:
        return language.route(language.segment(key))
    raise BuildFailure(f"cannot localize route language={language.code} key={key}")


def _localized_route(language: Language, job: PageJob, key: str) -> str:
    """Rebuild a canonical route from language-owned segments and source identity."""
    if key == "home":
        return language.route()
    if key == "awards":
        return language.route(language.segment("awards"))
    parts = job.route.strip("/").split("/") if job.route != "/" else []
    if key.startswith(("people:", "prize:", "prize-winners:", "category:", "category-year:", "prize-year:", "winner:", "person:")):
        return _localized_award_route(language, job.context, key, parts)
    if key in {"countries:born", "countries:awarded", "countries:died", "cities", "cities-per-capita"} or key.startswith(("country:", "country-timeline:", "city:")):
        return _localized_place_route(language, job.context, key)
    return _localized_directory_route(language, job.context, key)


def _validate_localized_jobs(jobs: Iterable[PageJob], language_codes: tuple[str, ...]) -> None:
    by_key: dict[str, dict[str, PageJob]] = {}
    route_owners: dict[str, PageJob] = {}
    for job in jobs:
        if job.language is None:
            raise BuildFailure(f"page has no language route={job.route}")
        siblings = by_key.setdefault(job.key, {})
        if job.language.code in siblings:
            raise BuildFailure(f"duplicate locale page key={job.key} language={job.language.code}")
        siblings[job.language.code] = job
        if existing := route_owners.get(job.route):
            raise BuildFailure(
                f"duplicate public route route={job.route} keys={existing.key},{job.key} "
                f"languages={existing.language.code},{job.language.code}"
            )
        route_owners[job.route] = job
    for key, siblings in by_key.items():
        if set(siblings) != set(language_codes):
            raise BuildFailure(f"locale parity key={key} languages={','.join(sorted(siblings))}")


def _localized_award_label(language: Language, record: AwardRecord) -> str:
    prize = language.term("prize", record.prize_name)
    return language.text("meta.award-with-category", prize=prize, category=language.term("category", record.category)) if record.category else prize


LEAD_ITEMS = 5  # awards or names a lead lists before "+ N more"

LEAD_CITATION_WORDS = 30  # keeps a lead near 40-80 words when the citation is long


def _more(language: Language, items: list[str]) -> str:
    """Join the first LEAD_ITEMS items, then say how many were left out."""
    shown = "; ".join(items[:LEAD_ITEMS])
    if len(items) <= LEAD_ITEMS:
        return shown
    return f"{shown} {language.text('affiliations.more', count=len(items) - LEAD_ITEMS)}"


def _person_lead(language: Language, context: Mapping[str, Any]) -> str:
    """One paragraph that answers "what has this person won": every award, the top citation, and where they were."""
    person: Laureate = context["person"]
    top: AwardRecord = context["top_record"]
    awards = [f"{_localized_award_label(language, record)}, {record.year}" for record, _ in reversed(person.awards)]
    parts = [
        language.text(
            "person.lead",
            name=person.name,
            awards=language.text("plural.award", count=len(person.awards)),
            year_span=_year_span([record.year for record, _ in person.awards]),
            award_list=_more(language, awards),
        )
    ]
    if _nonblank(top.motivation):
        words = top.motivation.split()
        motivation = " ".join(words[:LEAD_CITATION_WORDS]) + ("…" if len(words) > LEAD_CITATION_WORDS else "")
        parts.append(language.text("person.lead_citation", award=_localized_award_label(language, top), year=top.year, motivation=motivation))
    if first := next((item for item in top.affiliations if _nonblank(item.name)), None):
        parts.append(language.text("meta.winner.affiliation", institution=language.entity_label(first.wikidata_qid, first.name)).strip())
    return " ".join(parts)


def _prize_lead(language: Language, context: Mapping[str, Any]) -> str:
    """One paragraph that answers "who has won this prize": the count, the span, and the latest winners."""
    prize: Ranking = context["prize"]
    year, winners = context["recent_groups"][0]
    return language.text(
        "prize.lead",
        recipients=language.text("plural.laureate", count=context["recipient_count"]),
        prize=language.term("prize", prize.prize_name),
        year_span=context["span"],
        year=year,
        names=_more(language, [record.full_name for record, _ in winners]),
    )


def _localized_breadcrumbs(language: Language, breadcrumbs: Iterable[Breadcrumb]) -> tuple[Breadcrumb, ...]:
    fixed = {
        "Home": "crumb.home",
        "Awards": "crumb.awards",
        "People": "crumb.people",
        "Countries": "crumb.countries",
        "Cities": "crumb.cities",
        "Institutions": "crumb.institutions",
        "Universities": "crumb.universities",
        "By country": "crumb.by-country",
        "Subjects": "crumb.subjects",
        "Recent": "crumb.recent",
        "Every winner": "crumb.every-winner",
        "Born": "view.born",
        "Awarded": "view.awarded",
        "Died": "view.died",
    }
    result: list[Breadcrumb] = []
    for crumb in breadcrumbs:
        label = language.text(fixed[crumb.label]) if crumb.label in fixed else crumb.label
        for section in ("prize", "category", "country", "subject"):
            if crumb.label in language.terms[section]:
                label = language.term(section, crumb.label)
                break
        if crumb.label.startswith("Page "):
            label = language.text("crumb.page", page=crumb.label.removeprefix("Page "))
        result.append(Breadcrumb(label, crumb.route))
    return tuple(result)


def _country_index_people(places: Iterable[Place]) -> int:
    return len({person.qid for place in places for person in place.people})


def _localized_subject_place_metadata(language: Language, context: dict[str, Any], key: str) -> tuple[dict[str, Any], str] | None:
    num = lambda value: format_number(value, language)
    if key == "subjects":
        return {}, "subjects"
    if key.startswith("subject:"):
        subject: Subject = context["subject"]
        fields = {"subject": language.term("subject", subject.name), "award_count": num(subject.award_count), "person_count": num(len(subject.people))}
        name = {"people": "subject", "affiliations": "subject-affiliations", "recent": "subject-recent"}[key.rsplit(":", 1)[1]]
        if name == "subject-affiliations":
            fields["institution_count"] = num(len(subject.affiliations))
        elif name == "subject-recent":
            fields.update(
                recipient_count=num(context["recent_recipient_count"]),
                prize_count=num(context["recent_prize_count"]),
                year_from=context["recent_start_year"],
                year_to=context["recent_end_year"],
            )
        return fields, name
    if key.startswith("countries:"):
        view = key.split(":", 1)[1]
        places = context["countries"]
        return {"person_count": num(_country_index_people(places)), "country_count": num(len(places))}, f"countries-{view}"
    if key.startswith("country:"):
        _country, view, _slug = key.split(":", 2)
        place: Place = context["place"]
        return {"country": language.term("country", place.name), "person_count": num(len(place.people))}, f"country-{view}"
    if key.startswith("country-timeline:"):
        fields = {"country": language.term("country", context["country"]), "award_count": num(context["award_count"]), "year_span": context["year_span"]}
        return fields, "country-timeline"
    if key == "cities":
        places = context["countries"]
        return {"person_count": num(_country_index_people(places)), "city_count": num(len(places))}, "cities"
    if key.startswith("city:"):
        place = context["place"]
        return {"city": _localized_place_label(language, place), "person_count": num(len(place.people))}, "city"
    if key == "cities-per-capita":
        return {}, "cities-per-capita"
    return None


def _localized_directory_metadata(
    language: Language, context: dict[str, Any], key: str, plan: SitePlan
) -> tuple[dict[str, Any], str] | None:
    num = lambda value: format_number(value, language)
    if key == "affiliation-countries":
        return {
            "country_count": num(len(context["countries"])),
            "recorded_count": num(context["recorded"]),
            "award_count": num(context["total"]),
        }, "affiliation-countries"
    if key.startswith("affiliation-country:"):
        place: AffiliationCountry = context["place"]
        return {"country": language.term("country", place.name), "institution_count": num(len(place.members))}, "affiliation-country"
    if key == "affiliations":
        return {"recorded_count": num(context["recorded"]), "award_count": num(context["total"])}, "affiliations"
    if key.startswith("affiliation:"):
        affiliation: Affiliation = context["affiliation"]
        return {
            "institution": _localized_affiliation_name(language, affiliation),
            "prizes": ", ".join(language.term("prize", prize) for prize in dict.fromkeys(link.record.prize_name for link in affiliation.awards)),
            "year_span": _year_span([link.record.year for link in affiliation.awards]),
            "award_count": num(context["award_count"]),
            "person_count": num(affiliation.count),
        }, "affiliation"
    if key == "universities":
        return {"university_count": num(context["total"])}, "universities"
    if key == "universities:countries":
        return {"university_count": num(context["total"]), "country_count": num(len(context["countries"]))}, "universities-countries"
    if key == "map":
        return {}, "map"
    if key.startswith("map:"):
        return {"subject": language.term("subject", context["initial_subject"])}, "map-subject"
    if key in {"explorer", "nearby"}:
        return {"prize_count": num(plan.prize_count)}, key
    if key == "about":
        return {"prize_count": num(plan.prize_count), "person_count": num(plan.person_count)}, "about"
    return None


def _localized_metadata(language: Language, job: PageJob, plan: SitePlan) -> tuple[str, str]:
    """Produce translated metadata from canonical data without changing planner membership."""
    context = job.context
    key = _stable_key(job)
    years = plan.year_span.split("-", 1)
    year_from, year_to = (years[0], years[-1])
    num = lambda value: format_number(value, language)
    description_field = "description"
    if key == "home":
        fields = {
            "other_prize_count": num(plan.prize_count - 2),
            "people_count": num(plan.person_count),
            "award_count": num(plan.recipient_count),
            "year_from": year_from,
            "year_to": year_to,
        }
        name = "home"
    elif key == "awards":
        fields, name = {"prize_count": num(plan.prize_count)}, "awards"
    elif key.startswith("people:"):
        fields, name = {"page": context["page_number"], "page_count": context["page_count"]}, "people"
    elif key.startswith("prize-winners:"):
        prize = context["prize"]
        fields = {"prize": language.term("prize", prize.prize_name), "recipient_count": num(len(context["winners"])), "year_span": context["span"]}
        name = "prize-winners"
    elif key.startswith("prize:"):
        prize = context["prize"]
        prize_records = [
            candidate.context["record"]
            for candidate in plan.jobs
            if candidate.template == "winner.html" and candidate.context["record"].award_wikidata_qid == prize.qid
        ]
        fields = {
            "prize": language.term("prize", prize.prize_name),
            "recipient_count": num(len(prize_records)),
            "year_span": _year_span([record.year for record in prize_records]),
        }
        name = "prize"
        if prize.qid == NOBEL_QID:
            description_field = "description_nobel"
    elif key.startswith("category:"):
        prize = context["prize"]
        recipients = sum(len(members) for _year, _route, _prefix, groups in context["years"] for _motivation, members in groups)
        fields = {
            "prize": language.term("prize", prize.prize_name),
            "category": language.term("category", context["category"]),
            "recipient_count": num(recipients),
            "year_span": _year_span([year for year, *_rest in context["years"]]),
        }
        name = "category"
    elif key.startswith("category-year:"):
        fields = {
            "prize": language.term("prize", context["prize"].prize_name),
            "year": context["year"],
            "names": ", ".join(record.full_name for _motivation, members in context["winners"] for record, _route in members),
        }
        name = "category-year"
    elif key.startswith("prize-year:"):
        prize = language.term("prize", context["prize"].prize_name)
        award = (
            language.text("meta.award-with-category", prize=prize, category=language.term("category", context["category"]))
            if context["category"]
            else prize
        )
        fields = {
            "award": award,
            "year": context["year"],
            "names": ", ".join(record.full_name for _motivation, members in context["winners"] for record, _route in members),
        }
        name = "prize-year"
    elif key.startswith("winner:"):
        record: AwardRecord = context["record"]
        first = next((item for item in record.affiliations if item.name), None)
        fields = {
            "name": record.full_name,
            "award": _localized_award_label(language, record),
            "year": record.year,
            "motivation": record.motivation,
            "affiliation": language.text(
                "meta.winner.affiliation",
                institution=language.entity_label(first.wikidata_qid, first.name),
            ) if first else "",
        }
        name = "winner"
    elif key.startswith("person:"):
        person: Laureate = context["person"]
        fields = {
            "name": person.name,
            "prizes": ", ".join(language.term("prize", prize) for prize in dict.fromkeys(record.prize_name for record, _route in person.awards)),
            "prize": language.term("prize", context["top_prize"]),
            "years": context["top_years"],
            "year_span": _year_span([record.year for record, _route in person.awards]),
            "award_count": num(len(person.awards)),
        }
        name = "person"
    else:
        result = _localized_subject_place_metadata(language, context, key) or _localized_directory_metadata(language, context, key, plan)
        if result is None:
            raise BuildFailure(f"metadata missing key={key}")
        fields, name = result
    def metadata(field: str) -> str:
        catalogue_key = f"meta.{name}.{field}"
        try:
            required = _format_fields(language.ui[catalogue_key], language.code, catalogue_key)
            values = {key: fields[key] for key in required}
        except KeyError as error:
            raise BuildFailure(f"language={language.code} ui format={catalogue_key}") from error
        return language.text(catalogue_key, **values)

    title = metadata("title")
    # " & Other Awards" is the first thing to give up when the full title would be cut off in search results.
    if name == "person" and context["other_awards"] and len(more := metadata("title_more")) <= TITLE_LIMIT:
        title = more
    return title, _clamp(metadata(description_field))


def create_multilingual_site_plan(
    rankings: list[Ranking],
    records: list[AwardRecord],
    base_url: str,
    generated: str,
    languages: tuple[Language, ...],
    profiles: Iterable[AffiliationProfile] = (),
) -> SitePlan:
    """Plan every locale from one canonical data plan without changing membership or ordering."""
    canonical = create_site_plan(rankings, records, base_url, generated, profiles)
    localized: list[PageJob] = []
    for language in languages:
        for job in canonical.jobs:
            key = _stable_key(job)
            route = _localized_route(language, job, key)
            context = {**job.context, "_canonical_route": job.route}
            if tab := context.get("tab"):
                context["tab"] = {"Born": "born", "Awarded": "awarded", "Died": "died", "Cities": "cities"}[tab]
            title, description = _localized_metadata(language, job, canonical)
            localized.append(
                PageJob(job.template, route, title, description, _localized_breadcrumbs(language, job.breadcrumbs), context, language, key)
            )
    _validate_localized_jobs(localized, tuple(language.code for language in languages))
    return SitePlan(
        tuple(localized),
        canonical.prize_count,
        canonical.category_count,
        canonical.year_count,
        canonical.winner_count,
        canonical.recipient_count,
        canonical.person_count,
        canonical.country_count,
        canonical.subject_count,
        canonical.year_span,
    )
