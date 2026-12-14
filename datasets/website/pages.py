# SPDX-License-Identifier: GPL-2.0-or-later
"""English page-job planners, prize layouts, facts, and laureate schema builders."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

from website.data import (
    MEMBERS,
    _by_motivation,
    _category_slugs,
    _descending_records,
    _surname_key,
    _year_prefix,
    award_affiliation_country_counts,
    explorer_json,
    explorer_payload,
    index_profiles,
    index_rankings,
    index_records,
    load_gdp_per_capita,
    map_json,
    map_payload,
    nearby_payload,
    person_routes,
    plan_affiliation_countries,
    plan_affiliations,
    plan_awards_gdp_comparison,
    plan_city_awards_per_capita,
    plan_city_places,
    plan_country_places,
    plan_income_adjusted_award_rankings,
    plan_people,
    plan_per_capita_places,
    plan_recent_subject_awards,
    plan_subjects,
)
from website.models import (
    ABOUT_ROUTE,
    AFFILIATION_BLOCKLIST,
    AFFILIATION_ROWS,
    AFFILIATIONS_ROUTE,
    AWARDS_ROUTE,
    CITIES_PER_CAPITA_ROUTE,
    CITIES_ROUTE,
    COUNTRIES_ROUTE,
    COUNTRY_AFFILIATIONS_ROUTE,
    COUNTRY_UNIVERSITY_ROWS,
    COUNTRY_VIEWS,
    DATE_NOTE,
    DESCRIPTION_LIMIT,
    EXPLORER_ROUTE,
    FACT_FIELDS,
    HOMEPAGE_AWARD_YEAR_FROM,
    HOMEPAGE_AWARD_YEAR_TO,
    HOMEPAGE_ROWS,
    IDENTIFIER_FIELDS,
    MAP_ROUTE,
    NEARBY_ROUTE,
    NOBEL_QID,
    PEOPLE_ROUTE,
    PRIZE_PAGE_YEARS,
    SUBJECTS,
    SUBJECTS_ROUTE,
    UNIVERSITIES_ROUTE,
    UNIVERSITY_COUNTRIES_ROUTE,
    UNIVERSITY_KIND,
    UNIVERSITY_ROWS,
    WINNERS_SEGMENT,
    YEAR_ROUTED_PRIZES,
    Affiliation,
    AffiliationCountry,
    AffiliationProfile,
    AwardAffiliation,
    AwardCard,
    AwardRecord,
    Breadcrumb,
    BuildFailure,
    Fact,
    Language,
    Laureate,
    PageJob,
    Place,
    PrizeLayout,
    Ranking,
    ShareCard,
    SitePlan,
    Subject,
    _localized_affiliation_name,
    _nonblank,
    affiliation_slug,
    public_url,
    relative_route,
    slugify,
    wikipedia_search_url,
)

PEOPLE_PER_PAGE = 200

# Caps the ItemList structured-data block so a large page (a century of Nobel winners) doesn't add outsized
# JSON-LD parse weight to first load; the visible HTML list itself is never truncated.
ITEM_LIST_CAP = 200


def _page(
    template: str,
    route: str,
    title: str,
    description: str,
    breadcrumbs: Iterable[Breadcrumb],
    **context: Any,
) -> PageJob:
    return PageJob(template, route, title, description, tuple(breadcrumbs), context)


def _award_phrase(record: AwardRecord, language: Language | None = None) -> str:
    """'{Prize} in {Category} {Year}', or just '{Prize} {Year}' when the prize has no standing categories."""
    if language is not None:
        prize = language.term("prize", record.prize_name)
        if record.category:
            prize = language.text(
                "share.award-with-category",
                prize=prize,
                category=language.term("category", record.category),
            )
    else:
        prize = f"{record.prize_name} in {record.category}" if _nonblank(record.category) else record.prize_name
    return f"{prize} {record.year}"


def share_description(job: PageJob) -> str:
    card = job.context.get("share_card")
    if card is None:
        return job.description
    if not isinstance(card, ShareCard) or card.rank < 1 or card.award_count < 1 or not card.subjects:
        raise BuildFailure(f"invalid share card route={job.route}")
    if card.kind == "Laureate":
        person: Laureate = job.context["person"]
        if job.language is None:
            return f"{_names([_award_phrase(record) for record, _ in person.awards])} — {person.name}"
        return job.language.text(
            "share.laureate-description",
            awards=", ".join(_award_phrase(record, job.language) for record, _ in person.awards),
            name=person.name,
        )
    if card.kind == "Institution":
        affiliation: Affiliation = job.context["affiliation"]
        prizes = list(dict.fromkeys(link.record.prize_name for link in affiliation.awards))
        if job.language is None:
            return f"{_names(prizes)} laureates recorded at {affiliation.name}."
        return job.language.text(
            "share.institution-description",
            prizes=", ".join(job.language.term("prize", prize) for prize in prizes),
            institution=_localized_affiliation_name(job.language, affiliation),
        )
    return job.description


def _clamp(text: str, limit: int = DESCRIPTION_LIMIT) -> str:
    """Collapse whitespace and cut on a word boundary, so a description reads as a sentence in a result list."""
    collapsed = " ".join(text.split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[: limit - 1].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def _winner_description(record: AwardRecord, award_label: str) -> str:
    """Name, prize, motivation, then where they were.

    The unit is dropped before anything is clamped. A long one — "Department of Economics and School of Public
    Policy" — costs 78 of 160 characters and would eat the motivation, which is the reason the prize was won and
    outranks knowing which building they sat in.
    """
    lead = f"{record.full_name} won the {award_label} in {record.year}."
    motivation = record.motivation if _nonblank(record.motivation) else ""
    affiliation = next((item for item in record.affiliations if _nonblank(item.name)), None)
    if affiliation is None:
        return _clamp(f"{lead} {motivation}")

    places = [affiliation.name]
    if _nonblank(affiliation.sub_name):
        places.insert(0, f"{affiliation.sub_name}, {affiliation.name}")
    for place in places:
        candidate = " ".join(f"{lead} {motivation} At the time: {place}.".split())
        if len(candidate) <= DESCRIPTION_LIMIT:
            return candidate
    return _clamp(candidate)


def _facts(record: AwardRecord, birth_countries: frozenset[str]) -> tuple[Fact, ...]:
    """Facts panel rows with a stable field identity, minus anything the page already states.

    Type earns a row only for an organisation: 3047 of 3096 records are individuals, so on nearly every page the
    row reads "Individual" and tells the reader what the name above it already said. Birth year is dropped
    whenever a full birth date is present, for the same reason.

    Only a birth country with a generated born-in page links out. Death country has no page for Singapore or Jamaica,
    and citizenship is a list with no view of its own.
    """
    skip = set()
    if record.laureate_type != "Organization":
        skip.add("laureate_type")
    if _nonblank(record.birth_date):
        skip.add("birth_year")
    routes = (
        {"birth_country": f"{COUNTRIES_ROUTE}{slugify(record.birth_country)}/born/"}
        if record.birth_country in birth_countries
        else {}
    )
    return tuple(
        Fact(attribute, label, getattr(record, attribute), routes.get(attribute, ""))
        for label, attribute in FACT_FIELDS
        if attribute not in skip and _nonblank(getattr(record, attribute))
    )


def _identifiers(record: AwardRecord) -> tuple[tuple[str, str, str], ...]:
    """Facts panel rows as (label, value, url) for the registry ids this award carries.

    The id itself is the link text. Until now it lived only inside an href, so nothing that reads page text —
    a search engine, a retrieval agent — could match the literal "Q80917" against the laureate it names.

    ROR identifies the institution, not the person, and belongs to the affiliation recorded at the time of the award.
    """
    return tuple(
        (label, getattr(record, attribute), prefix + getattr(record, attribute))
        for label, attribute, prefix in IDENTIFIER_FIELDS
        if _nonblank(getattr(record, attribute))
    )


def _note(text: str) -> str:
    """Biographical note with the date-only parentheticals removed, since Facts lists Born and Died already.

    Every one of the 118 "(b. 1946)" notes and all 221 "(1951–2023)" notes restate a field that is already in the
    panel. Notes carrying anything else — "(posthumously awarded)" — keep that remainder.
    """
    return DATE_NOTE.sub("", text).strip(" ;").strip()


def _names(values: list[str], limit: int = 3) -> str:
    if len(values) > limit:
        return f"{', '.join(values[:limit])} and {len(values) - limit} more"
    if len(values) > 1:
        return f"{', '.join(values[:-1])} and {values[-1]}"
    return values[0] if values else ""


def _year_span(years: list[str]) -> str:
    prefixes = sorted({year[:4] for year in years if year})
    if not prefixes:
        return ""
    return prefixes[0] if prefixes[0] == prefixes[-1] else f"{prefixes[0]}-{prefixes[-1]}"


def _affiliation_schema(affiliation: AwardAffiliation) -> dict[str, Any]:
    payload: dict[str, Any] = {"@type": "Organization", "name": affiliation.name}
    # schema.org's department is an Organization, not a string. The parent stays the resolvable entity.
    if _nonblank(affiliation.sub_name):
        payload["department"] = {"@type": "Organization", "name": affiliation.sub_name}
    return payload


def _laureate_schema(record: AwardRecord, url: str) -> dict[str, Any]:
    """schema.org markup for one recipient, carrying only the fields the record actually holds."""
    payload: dict[str, Any] = {
        "@type": "Organization" if record.laureate_type == "Organization" else "Person",
        "name": record.full_name,
        "url": url,
    }
    if _nonblank(record.laureate_wikidata_qid):
        payload["sameAs"] = f"https://www.wikidata.org/wiki/{record.laureate_wikidata_qid}"
    if _nonblank(record.birth_date):
        payload["birthDate"] = record.birth_date
    if birth_place := ", ".join(value for value in (record.birth_city, record.birth_country) if _nonblank(value)):
        payload["birthPlace"] = {"@type": "Place", "name": birth_place}
    if _nonblank(record.death_date):
        payload["deathDate"] = record.death_date
    named = [affiliation for affiliation in record.affiliations if _nonblank(affiliation.name)]
    if len(named) == 1:
        payload["affiliation"] = _affiliation_schema(named[0])
    elif named:
        payload["affiliation"] = [_affiliation_schema(affiliation) for affiliation in named]
    return payload


def layout_prize(ranking: Ranking, prize_records: list[AwardRecord]) -> PrizeLayout:
    route = f"/{ranking.slug}/"
    categories = {record.category for record in prize_records if _nonblank(record.category)}
    routed_categories = len(categories) > 1 and ranking.slug not in YEAR_ROUTED_PRIZES
    category_slugs = _category_slugs(categories) if routed_categories else {}
    if routed_categories and any(not _nonblank(record.category) for record in prize_records):
        raise BuildFailure(f"blank routed category qid={ranking.qid}")

    parent_records: dict[str | None, list[AwardRecord]] = {}
    for record in prize_records:
        parent_records.setdefault(record.category if routed_categories else None, []).append(record)

    year_routes: dict[tuple[str | None, str], str] = {}
    year_records: dict[tuple[str | None, str], list[AwardRecord]] = {}
    for category, parent_group in parent_records.items():
        labels: dict[str, str] = {}
        parent_route = route
        if category is not None:
            parent_route += f"{category_slugs[category]}/"
        for record in parent_group:
            year_slug = slugify(record.year)
            previous = labels.setdefault(year_slug, record.year)
            if previous != record.year:
                raise BuildFailure(f"duplicate year slug qid={ranking.qid}")
            key = (category, record.year)
            year_routes[key] = parent_route + f"{year_slug}/"
            year_records.setdefault(key, []).append(record)

    # A category-routed prize also owns one page per year across every category: /nobel-prize/1921/. Nothing else
    # answers "Nobel Prize winners 1921" in one page, because its years are filed under the category.
    prize_year_routes: dict[str, str] = {}
    if routed_categories:
        prize_year_labels: dict[str, str] = {}
        for record in prize_records:
            year_slug = slugify(record.year)
            previous = prize_year_labels.setdefault(year_slug, record.year)
            if previous != record.year:
                raise BuildFailure(f"duplicate year slug qid={ranking.qid}")
            prize_year_routes[record.year] = route + f"{year_slug}/"

    record_routes: dict[str, str] = {}
    for key, grouped_records in year_records.items():
        winner_slugs: dict[str, str] = {}
        for record in grouped_records:
            winner_slug = slugify(record.full_name)
            if winner_slug in winner_slugs:
                raise BuildFailure(f"duplicate winner slug record_id={record.award_record_id}")
            winner_slugs[winner_slug] = record.award_record_id
            record_routes[record.award_record_id] = year_routes[key] + f"{winner_slug}/"

    return PrizeLayout(
        ranking,
        route,
        prize_records,
        routed_categories,
        category_slugs,
        year_routes,
        year_records,
        record_routes,
        prize_year_routes,
    )


def _year_groups(
    group: list[AwardRecord],
    record_routes: dict[str, str],
) -> tuple[tuple[str, tuple[tuple[AwardRecord, str], ...]], ...]:
    result: list[tuple[str, tuple[tuple[AwardRecord, str], ...]]] = []
    for record in group:
        if result and result[-1][0] == record.year:
            prior = result[-1][1] + ((record, record_routes[record.award_record_id]),)
            result[-1] = (record.year, prior)
        else:
            result.append((record.year, ((record, record_routes[record.award_record_id]),)))
    return tuple(result)


def plan_category_pages(layout: PrizeLayout) -> list[PageJob]:
    if not layout.routed_categories:
        return []

    jobs: list[PageJob] = []
    for category in sorted(layout.category_slugs):
        category_route = layout.route + f"{layout.category_slugs[category]}/"
        category_years = [
            (
                year,
                layout.year_routes[(category, year)],
                _year_prefix(year, grouped[0].award_record_id),
                _by_motivation(
                    (record, layout.record_routes[record.award_record_id])
                    for record in sorted(grouped, key=lambda item: item.award_record_id)
                ),
            )
            for (record_category, year), grouped in layout.year_records.items()
            if record_category == category
        ]
        category_years.sort(key=lambda item: item[0], reverse=True)
        category_years.sort(key=lambda item: item[2], reverse=True)
        title = f"{layout.ranking.prize_name} for {category}: Winners by Year"
        category_records = [record for record in layout.records if record.category == category]
        category_span = _year_span([record.year for record in category_records])
        jobs.append(
            _page(
                "category.html",
                category_route,
                title,
                _clamp(
                    f"All {len(category_records)} {layout.ranking.prize_name} laureates in {category}, {category_span}, "
                    f"with the citation for each award year."
                ),
                (
                    Breadcrumb("Home", "/"),
                    Breadcrumb(layout.ranking.prize_name, layout.route),
                    Breadcrumb(category, None),
                ),
                prize=layout.ranking,
                category=category,
                years=tuple(category_years),
                item_list=tuple(
                    (record.full_name, winner_route)
                    for _year, _route, _prefix, groups in category_years
                    for _motivation, members in groups
                    for record, winner_route in members
                )[:ITEM_LIST_CAP],
            )
        )
    return jobs


def plan_prize_page(layout: PrizeLayout, rank: int, subject_order: dict[str, int]) -> PageJob:
    category_links = (
        tuple(
            (category, layout.route + f"{layout.category_slugs[category]}/")
            for category in sorted(layout.category_slugs)
        )
        if layout.routed_categories
        else ()
    )
    if layout.routed_categories:
        # The prize owns an all-category page per year, and this is the only index that reaches them.
        first_records: dict[str, str] = {}
        for record in layout.records:
            first_records.setdefault(record.year, record.award_record_id)
        direct_years = [
            (year, route, _year_prefix(year, first_records[year]))
            for year, route in layout.prize_year_routes.items()
        ]
    else:
        direct_years = [
            (year, route, _year_prefix(year, layout.year_records[(None, year)][0].award_record_id))
            for (category, year), route in layout.year_routes.items()
            if category is None
        ]
    direct_years.sort(key=lambda item: item[0], reverse=True)
    direct_years.sort(key=lambda item: item[2], reverse=True)

    ordered_records = _descending_records(layout.records)
    recent_prefixes = {
        _year_prefix(record.year, record.award_record_id)
        for record in ordered_records
    }
    recent_prefixes = set(sorted(recent_prefixes, reverse=True)[:PRIZE_PAGE_YEARS])
    recent = [record for record in ordered_records if _year_prefix(record.year, record.award_record_id) in recent_prefixes]

    prize_title = f"{layout.ranking.prize_name}: Winners by Year"
    prize_span = _year_span([record.year for record in layout.records])
    if layout.ranking.qid == NOBEL_QID:
        prize_description = (
            f"Browse all {len(layout.records)} {layout.ranking.prize_name} laureates in Physics, Chemistry, and Physiology or Medicine, "
            f"{prize_span}, by award year, with the citation for each award."
        )
    else:
        prize_description = (
            f"Browse all {len(layout.records)} {layout.ranking.prize_name} laureates, {prize_span}, by award year, "
            "with a link to every winner and the citation for each award."
        )
    return _page(
        "prize.html",
        layout.route,
        prize_title,
        _clamp(prize_description),
        (Breadcrumb("Home", "/"), Breadcrumb(layout.ranking.prize_name, None)),
        prize=layout.ranking,
        routed_categories=layout.routed_categories,
        category_links=category_links,
        year_links=tuple(direct_years),
        recent_groups=_year_groups(recent, layout.record_routes),
        item_list=tuple((record.full_name, layout.record_routes[record.award_record_id]) for record in recent[:ITEM_LIST_CAP]),
        recent_years=PRIZE_PAGE_YEARS,
        winners_route=layout.route + f"{WINNERS_SEGMENT}/",
        recipient_count=len(layout.records),
        span=prize_span,
        share_card=ShareCard(
            "Prize",
            layout.ranking.prize_name,
            rank,
            len(layout.records),
            tuple(sorted({record.high_school_subject for record in layout.records}, key=subject_order.__getitem__)),
            layout.ranking.slug,
        ),
    )


def plan_winners_page(layout: PrizeLayout) -> PageJob:
    """List every recipient of one prize, including prizes without standing categories."""
    ascending = sorted(
        layout.records,
        key=lambda record: (_year_prefix(record.year, record.award_record_id), record.year, record.award_record_id),
    )
    prize_span = _year_span([record.year for record in layout.records])
    return _page(
        "winners.html",
        layout.route + f"{WINNERS_SEGMENT}/",
        f"{layout.ranking.prize_name}: every winner",
        _clamp(
            f"All {len(layout.records)} {layout.ranking.prize_name} recipients, {prize_span}, "
            "in one list with a link to every award."
        ),
        (
            Breadcrumb("Home", "/"),
            Breadcrumb(layout.ranking.prize_name, layout.route),
            Breadcrumb("Every winner", None),
        ),
        prize=layout.ranking,
        prize_route=layout.route,
        routed_categories=layout.routed_categories,
        winners=tuple((record, layout.record_routes[record.award_record_id]) for record in ascending),
        item_list=tuple(
            (record.full_name, layout.record_routes[record.award_record_id]) for record in ascending[:ITEM_LIST_CAP]
        ),
        span=prize_span,
    )


def _year_neighbours(
    layout: PrizeLayout,
) -> dict[tuple[str | None, str], tuple[tuple[str, str] | None, tuple[str, str] | None]]:
    """Link adjacent award years within one category so a year page is never a dead end."""
    neighbours: dict[tuple[str | None, str], tuple[tuple[str, str] | None, tuple[str, str] | None]] = {}
    years_by_category: dict[str | None, list[tuple[int, str, str]]] = {}
    for (category_key, year), route in layout.year_routes.items():
        prefix = _year_prefix(year, layout.year_records[(category_key, year)][0].award_record_id)
        years_by_category.setdefault(category_key, []).append((prefix, year, route))
    for category_key, entries in years_by_category.items():
        entries.sort()
        for index, (_, year, _route) in enumerate(entries):
            earlier = entries[index - 1] if index else None
            later = entries[index + 1] if index + 1 < len(entries) else None
            neighbours[(category_key, year)] = (
                (earlier[1], earlier[2]) if earlier else None,
                (later[1], later[2]) if later else None,
            )
    return neighbours


def plan_prize_year_pages(layout: PrizeLayout) -> list[PageJob]:
    """One page per award year across every category of a category-routed prize: /nobel-prize/1921/.

    The category year pages under it stay: this page is their union, and the two scopes answer different questions.
    Year-routed prizes already have exactly this page, so they get nothing here.
    """
    if not layout.routed_categories:
        return []

    by_year: dict[str, list[AwardRecord]] = {}
    for record in layout.records:
        by_year.setdefault(record.year, []).append(record)
    years = sorted(by_year, key=lambda year: _year_prefix(year, by_year[year][0].award_record_id))

    jobs: list[PageJob] = []
    for index, year in enumerate(years):
        ordered_group = sorted(by_year[year], key=lambda record: record.award_record_id)
        roll_call = _names([record.full_name for record in ordered_group])
        earlier = years[index - 1] if index else None
        later = years[index + 1] if index + 1 < len(years) else None
        # A shared citation only ever spans one category, so group inside a category. Left to itself _by_motivation
        # would read two categories whose motivations match — or are both blank — as one shared award.
        by_category: dict[str, list[AwardRecord]] = {}
        for record in ordered_group:
            by_category.setdefault(record.category, []).append(record)
        winners = tuple(
            group
            for category in sorted(by_category)
            for group in _by_motivation(
                (record, layout.record_routes[record.award_record_id]) for record in by_category[category]
            )
        )
        jobs.append(
            _page(
                "year.html",
                layout.prize_year_routes[year],
                f"{layout.ranking.prize_name} {year}: Winners",
                _clamp(f"{layout.ranking.prize_name}, {year}: awarded to {roll_call}."),
                [Breadcrumb("Home", "/"), Breadcrumb(layout.ranking.prize_name, layout.route), Breadcrumb(year, None)],
                prize=layout.ranking,
                category="",
                # The whole point of this page is that it spans categories, so every group has to name its own.
                show_group_categories=True,
                year=year,
                winners=winners,
                earlier_year=(earlier, layout.prize_year_routes[earlier]) if earlier else None,
                later_year=(later, layout.prize_year_routes[later]) if later else None,
            )
        )
    return jobs


def plan_year_pages(
    layout: PrizeLayout,
    base_url: str,
    routes_by_laureate: dict[str, str],
    birth_countries: frozenset[str],
) -> list[PageJob]:
    neighbours = _year_neighbours(layout)
    jobs: list[PageJob] = []
    for (routed_category, year), grouped_records in layout.year_records.items():
        route = layout.year_routes[(routed_category, year)]
        # A year-routed prize can award several topics in one year, so name the category in the heading only when
        # the year has exactly one; otherwise each recipient group carries its own.
        year_categories = {record.category for record in grouped_records if _nonblank(record.category)}
        display_category = next(iter(year_categories)) if len(year_categories) == 1 else ""
        ordered_group = sorted(grouped_records, key=lambda record: record.award_record_id)
        roll_call = _names([record.full_name for record in ordered_group])
        # The award leads, then the recipients: a long recipient name must not push the year page's description
        # into looking identical to the winner page's, which leads with the name.
        if display_category:
            title = f"{layout.ranking.prize_name} for {display_category} {year}: Winners"
            description = _clamp(f"{layout.ranking.prize_name} for {display_category}, {year}: awarded to {roll_call}.")
        else:
            title = f"{layout.ranking.prize_name} {year}: Winners"
            description = _clamp(f"{layout.ranking.prize_name}, {year}: awarded to {roll_call}.")
        crumbs = [Breadcrumb("Home", "/"), Breadcrumb(layout.ranking.prize_name, layout.route)]
        if routed_category is not None:
            crumbs.append(Breadcrumb(routed_category, layout.route + f"{layout.category_slugs[routed_category]}/"))
        crumbs.append(Breadcrumb(year, None))
        jobs.append(
            _page(
                "year.html",
                route,
                title,
                description,
                crumbs,
                prize=layout.ranking,
                category=display_category,
                show_group_categories=len(year_categories) > 1,
                year=year,
                winners=_by_motivation((record, layout.record_routes[record.award_record_id]) for record in ordered_group),
                earlier_year=neighbours[(routed_category, year)][0],
                later_year=neighbours[(routed_category, year)][1],
            )
        )

        for record in ordered_group:
            # Name first: people search for the person, not the prize, and the name survives SERP truncation.
            award_label = (
                f"{layout.ranking.prize_name} for {record.category}"
                if _nonblank(record.category)
                else layout.ranking.prize_name
            )
            winner_title = f"{record.full_name} — {award_label}, {record.year}"
            winner_description = _winner_description(record, award_label)
            person_route = routes_by_laureate.get(record.laureate_wikidata_qid, "")
            winner_crumbs = [
                Breadcrumb("Home", "/"),
                Breadcrumb(layout.ranking.prize_name, layout.route),
            ]
            if routed_category is not None:
                winner_crumbs.append(
                    Breadcrumb(routed_category, layout.route + f"{layout.category_slugs[routed_category]}/")
                )
            elif _nonblank(record.category):
                # A year-routed prize has no category page to link to, but the category is still where this award
                # sits, and the trail is the only place the page names it.
                winner_crumbs.append(Breadcrumb(record.category, None))
            # The trail is where a reader reaches for the person, so the name carries the link to their other awards.
            winner_crumbs.extend((Breadcrumb(record.year, route), Breadcrumb(record.full_name, person_route or None)))
            jobs.append(
                _page(
                    "winner.html",
                    layout.record_routes[record.award_record_id],
                    winner_title,
                    winner_description,
                    winner_crumbs,
                    record=record,
                    facts=_facts(record, birth_countries),
                    identifiers=_identifiers(record),
                    biographical_note=_note(record.biographical_note),
                    co_laureates=tuple(
                        (other, layout.record_routes[other.award_record_id])
                        for other in ordered_group
                        if other.award_record_id != record.award_record_id
                    ),
                    person_route=person_route,
                    affiliation_routes=tuple(
                        f"{AFFILIATIONS_ROUTE}{affiliation_slug(affiliation.name)}/"
                        if _nonblank(affiliation.name) and affiliation.name not in AFFILIATION_BLOCKLIST
                        else ""
                        for affiliation in record.affiliations
                    ),
                    schema={
                        **_laureate_schema(record, public_url(base_url, layout.record_routes[record.award_record_id])),
                        "award": f"{award_label}, {record.year}",
                    },
                    wikipedia_url=wikipedia_search_url(record.full_name),
                )
            )
    return jobs


def plan_person_pages(
    people: list[Laureate], base_url: str, explorer_people: list[dict[str, Any]], ranking_by_qid: dict[str, Ranking]
) -> list[PageJob]:
    ranking_by_route = {
        row["r"]: (rank, row["c"])
        for rank, row in enumerate(explorer_people, start=1)
        if row["r"]
    }
    jobs: list[PageJob] = []
    for person in people:
        ranking = ranking_by_route.get(relative_route(EXPLORER_ROUTE, person.route))
        if ranking is None or ranking[1] != len(person.awards):
            raise BuildFailure(f"invalid laureate share ranking qid={person.qid}")
        prizes = list(dict.fromkeys(record.prize_name for record, _ in person.awards))
        span = _year_span([record.year for record, _ in person.awards])
        # The title names only the most prestigious prize; scores are unique, so max() has one answer.
        top = max((record for record, _ in person.awards), key=lambda record: ranking_by_qid[record.award_wikidata_qid].score)
        top_years = ", ".join(sorted({record.year[:4] for record, _ in person.awards if record.award_wikidata_qid == top.award_wikidata_qid}))
        other_awards = len(prizes) > 1
        latest = person.awards[-1][0]
        birth_date = next((record.birth_date for record, _ in person.awards if _nonblank(record.birth_date)), "")
        recorded_birth_year = next((record.birth_year for record, _ in person.awards if _nonblank(record.birth_year)), "")
        birth_year = birth_date[:4] if len(birth_date) >= 4 else recorded_birth_year
        birth_country = next((record.birth_country for record, _ in person.awards if _nonblank(record.birth_country)), "")
        death_date = next((record.death_date for record, _ in person.awards if _nonblank(record.death_date)), "")
        lifespan = f"{birth_year}–{death_date[:4]}" if birth_year and len(death_date) >= 4 else ""
        author_openalex_id = next((record.author_openalex_id for record, _ in person.awards if _nonblank(record.author_openalex_id)), "")
        orc_id = next((record.orc_id for record, _ in person.awards if _nonblank(record.orc_id)), "")
        jobs.append(
            _page(
                "person.html",
                person.route,
                f"{person.name} — {top.prize_name} {top_years}{' & Other Awards' if other_awards else ''}",
                _clamp(
                    f"{person.name} won {len(person.awards)} recorded {'award' if len(person.awards) == 1 else 'awards'} "
                    f"({span}): {_names(prizes, limit=4)}."
                ),
                (Breadcrumb("Home", "/"), Breadcrumb("People", PEOPLE_ROUTE), Breadcrumb(person.name, None)),
                person=person,
                top_prize=top.prize_name,
                top_years=top_years,
                other_awards=other_awards,
                birth_year=birth_year,
                birth_country=birth_country,
                sex=next((record.sex[:1] for record, _ in person.awards if _nonblank(record.sex)), ""),
                lifespan=lifespan,
                wikipedia_url=wikipedia_search_url(person.name),
                author_openalex_id=author_openalex_id,
                orc_id=orc_id,
                schema={
                    **_laureate_schema(latest, public_url(base_url, person.route)),
                    "award": [f"{record.prize_name}, {record.year}" for record, _ in person.awards],
                },
                schema_record=latest,
                top_record=top,
                share_card=ShareCard(
                    "Laureate",
                    person.name,
                    ranking[0],
                    ranking[1],
                    tuple(name for name, _ in person.subjects),
                    person.route.rstrip("/").rsplit("/", 1)[-1],
                ),
            )
        )
    return jobs


def plan_subject_pages(
    subjects: list[Subject],
    records: list[AwardRecord],
    record_routes: dict[str, str],
) -> list[PageJob]:
    jobs = [
        _page(
            "subjects.html",
            SUBJECTS_ROUTE,
            "Awards by subject",
            "Browse awards and laureates by high school subject.",
            (Breadcrumb("Home", "/"), Breadcrumb("Subjects", None)),
            subjects=tuple(subjects),
            item_list=tuple((subject.name, subject.route) for subject in subjects),
            leader=subjects[0].award_count if subjects else 0,
        )
    ]
    for subject in subjects:
        recent = plan_recent_subject_awards(
            (record for record in records if record.high_school_subject == subject.name),
            record_routes,
        )
        jobs.append(
            _page(
                "subject.html",
                subject.route,
                f"{subject.name} awards and laureates",
                _clamp(
                    f"{subject.award_count} recorded {'award' if subject.award_count == 1 else 'awards'} in "
                    f"{subject.name}, received by {len(subject.people)} "
                    f"{'laureate' if len(subject.people) == 1 else 'laureates'}."
                ),
                (Breadcrumb("Home", "/"), Breadcrumb("Subjects", SUBJECTS_ROUTE), Breadcrumb(subject.name, None)),
                subject=subject,
            )
        )
        jobs.append(
            _page(
                "subject_affiliations.html",
                subject.affiliations_route,
                f"Where {subject.name} laureates worked",
                _clamp(
                    f"{len(subject.affiliations)} recorded "
                    f"{'institution' if len(subject.affiliations) == 1 else 'institutions'} behind "
                    f"{subject.award_count} {subject.name} {'award' if subject.award_count == 1 else 'awards'}, "
                    f"ranked by laureates."
                ),
                (
                    Breadcrumb("Home", "/"),
                    Breadcrumb("Subjects", SUBJECTS_ROUTE),
                    Breadcrumb(subject.name, subject.route),
                    Breadcrumb("Institutions", None),
                ),
                subject=subject,
                leader=subject.affiliations[0].count if subject.affiliations else 0,
            )
        )
        jobs.append(
            _page(
                "subject_recent.html",
                subject.recent_route,
                f"Recent {subject.name} prizes and recipients",
                _clamp(
                    f"{recent.recipient_count} recipients from {recent.prize_count} {subject.name} prize "
                    f"{'edition' if recent.prize_count == 1 else 'editions'}, {recent.start_year}-{recent.end_year}."
                ),
                (
                    Breadcrumb("Home", "/"),
                    Breadcrumb("Subjects", SUBJECTS_ROUTE),
                    Breadcrumb(subject.name, subject.route),
                    Breadcrumb("Recent", None),
                ),
                subject=subject,
                recent_groups=recent.groups,
                recent_recipient_count=recent.recipient_count,
                recent_prize_count=recent.prize_count,
                recent_start_year=recent.start_year,
                recent_end_year=recent.end_year,
            )
        )
    return jobs


def country_detail_tabs(slug: str) -> tuple[tuple[str, str], ...]:
    """The four tabs every ranked country carries: its Born, Awarded and Died views, then its timeline."""
    return tuple((view, f"{COUNTRIES_ROUTE}{slug}/{view}/") for view in ("born", "awarded", "died", "timeline"))


def plan_country_pages(country_places: dict[str, list[Place]]) -> list[PageJob]:
    jobs: list[PageJob] = []
    names = sorted({place.name for places in country_places.values() for place in places})
    places_by_view = {label: {place.name: place for place in places} for label, places in country_places.items()}
    for label, route in COUNTRY_VIEWS:
        places = country_places[label]
        covered = len({person.qid for place in places for person in place.people})
        if label == "Born":
            title = "Where laureates were born"
            description = (
                f"The birthplaces of {covered:,} laureates across {len(places)} countries, ranked. "
                "Birthplace only, not where the work was done."
            )
            blurb = "Every laureate counted once, by the country that holds their birthplace today."
            caveat = (
                "This is where laureates were <strong>born</strong>, not where they did the work. Many moved "
                "countries to study or research, so a country's place here reflects both who it produced and who it lost."
            )
            detail_title = "Laureates born in {name}"
            detail_description = (
                "{count} award-winning {laureates} born in {name}, with every prize each of them won."
            )
            detail_blurb = "{count} {laureates} on record were born here."
        elif label == "Awarded":
            title = "Where laureates were awarded"
            description = (
                f"The award-time institution countries of {covered:,} laureates across {len(places)} countries, ranked. "
                "Laureates may appear under more than one country."
            )
            blurb = f"{covered:,} laureates recorded at award-time institutions across {len(places)} countries."
            caveat = (
                "A laureate is counted once in every country where an institution was recorded for them. "
                "Because some laureates were affiliated with institutions in more than one country, the country column does not sum to the laureate total."
            )
            detail_title = "Laureates awarded in {name}"
            detail_description = (
                "{count} award-winning {laureates} recorded at institutions in {name}, with every prize each of them won."
            )
            detail_blurb = "{count} {laureates} on record were affiliated with institutions here when their awards were made."
        else:
            title = "Where laureates died"
            description = (
                f"The recorded death countries of {covered:,} laureates across {len(places)} countries, ranked. "
                "Living laureates and records without a death country are excluded."
            )
            blurb = f"{covered:,} laureates with a recorded country of death across {len(places)} countries."
            caveat = (
                "Living laureates appear nowhere in this view. A country of death may reflect retirement, travel, or exile, "
                "so it is often incidental and is the weakest of these country signals."
            )
            detail_title = "Laureates who died in {name}"
            detail_description = (
                "{count} award-winning {laureates} with a recorded country of death of {name}, with every prize each of them won."
            )
            detail_blurb = "{count} {laureates} on record died here."

        index_breadcrumbs = (
            (Breadcrumb("Home", "/"), Breadcrumb("Countries", None))
            if label == "Born"
            else (Breadcrumb("Home", "/"), Breadcrumb("Countries", COUNTRIES_ROUTE), Breadcrumb(label, None))
        )
        jobs.append(
            _page(
                "countries.html",
                route,
                title,
                _clamp(description),
                index_breadcrumbs,
                countries=tuple(places),
                item_list=tuple((place.name, place.route) for place in places[:ITEM_LIST_CAP]),
                leader=len(places[0].people) if places else 0,
                tab=label,
                eyebrow=f"{label} in",
                blurb=blurb,
                caveat=caveat,
                plain_counts=label == "Died",
            )
        )
        for name in names:
            slug = slugify(name)
            view_routes = dict(country_detail_tabs(slug))
            place = places_by_view[label].get(name) or Place(name, slug, view_routes[label.lower()], ())
            count = len(place.people)
            laureates = "laureate" if count == 1 else "laureates"
            detail_breadcrumbs = (
                Breadcrumb("Home", "/"),
                Breadcrumb("Countries", route),
                Breadcrumb(name, view_routes["born"]),
                Breadcrumb(label, None),
            )
            jobs.append(
                _page(
                    "country.html",
                    place.route,
                    detail_title.format(name=name),
                    _clamp(detail_description.format(count=count, laureates=laureates, name=name)),
                    detail_breadcrumbs,
                    place=place,
                    tab=label,
                    eyebrow=f"{label} in",
                    blurb=detail_blurb.format(count=count, laureates=laureates),
                    view_route=route,
                    return_label="All countries",
                    detail_tabs=tuple(view_routes.items()),
                )
            )
    return jobs


def plan_country_timeline_pages(records: Iterable[AwardRecord], record_routes: Mapping[str, str], ranked: set[str]) -> list[PageJob]:
    """Plan one newest-first timeline per country: every award won by someone born, based (award-time
    institution), or who died there. One row per award, marked with each way it belongs to the country.
    A country with no ranked view (only QID-less records) has no country tabs to show."""
    by_country: dict[str, list[tuple[AwardRecord, str, bool, bool, bool]]] = {}
    for record in records:
        born, died = record.birth_country.strip(), record.death_country.strip()
        based = {affiliation.country.strip() for affiliation in record.affiliations}
        for country in ({born, died} | based) - {""}:
            row = (record, record_routes[record.award_record_id], country == born, country in based, country == died)
            by_country.setdefault(country, []).append(row)

    jobs: list[PageJob] = []
    for name, rows in sorted(by_country.items()):
        slug = slugify(name)
        by_year: dict[str, list[tuple[AwardRecord, str, bool, bool, bool]]] = {}
        for row in sorted(rows, key=lambda row: (row[0].prize_name, row[0].category, _surname_key(row[0].full_name))):
            by_year.setdefault(row[0].year, []).append(row)
        years = tuple(sorted(by_year.items(), key=lambda item: -_year_prefix(item[0], item[1][0][0].award_record_id)))
        year_span = _year_span(list(by_year))
        jobs.append(
            _page(
                "country_timeline.html",
                f"{COUNTRIES_ROUTE}{slug}/timeline/",
                f"{name}: timeline of laureates",
                _clamp(f"{len(rows):,} science awards won by laureates born, based or who died in {name}, {year_span}, newest first."),
                (Breadcrumb("Home", "/"), Breadcrumb("Countries", COUNTRIES_ROUTE), Breadcrumb(name, None)),
                country=name,
                slug=slug,
                years=years,
                award_count=len(rows),
                year_span=year_span,
                detail_tabs=country_detail_tabs(slug) if name in ranked else (),
            )
        )
    return jobs


def plan_city_pages(cities: list[Place]) -> list[PageJob]:
    """Plan the award-time affiliation city index and its city detail pages."""
    covered = len({person.qid for city in cities for person in city.people})
    jobs = [
        _page(
            "countries.html",
            CITIES_ROUTE,
            "Cities where laureates were awarded",
            _clamp(
                f"The award-time institution cities of {covered:,} laureates across {len(cities)} cities, ranked. "
                "Laureates may appear under more than one city."
            ),
            (Breadcrumb("Home", "/"), Breadcrumb("Cities", None)),
            countries=tuple(cities),
            item_list=tuple((city.name, city.route) for city in cities[:ITEM_LIST_CAP]),
            leader=len(cities[0].people) if cities else 0,
            tab="Cities",
            eyebrow="Awarded in",
            blurb=f"{covered:,} laureates recorded at award-time institutions across {len(cities)} cities.",
            caveat=(
                "A laureate is counted once in every city where an institution was recorded for them. "
                "Different institution points in the same city remain one city."
            ),
            plain_counts=False,
        )
    ]
    for city in cities:
        count = len(city.people)
        laureates = "laureate" if count == 1 else "laureates"
        jobs.append(
            _page(
                "country.html",
                city.route,
                f"Laureates awarded in {city.name}",
                _clamp(f"{count} award-winning {laureates} recorded at institutions in {city.name}, with every prize each won."),
                (Breadcrumb("Home", "/"), Breadcrumb("Cities", CITIES_ROUTE), Breadcrumb(city.name, None)),
                place=city,
                tab="Cities",
                eyebrow="Awarded in",
                blurb=f"{count} {laureates} on record were affiliated with institutions here when their awards were made.",
                view_route=CITIES_ROUTE,
                return_label="All cities",
            )
        )
    return jobs


def plan_city_per_capita_page(rows: list[dict[str, int | float | str]], cities: list[Place]) -> PageJob:
    """Plan the award-recipient city rate table alongside the city ranking."""
    routes = {city.name: city.route for city in cities}
    table_rows = [{**row, "route": routes.get(f"{row['city']}, {row['country']}", "")} for row in rows]
    return _page(
        "city_per_capita.html",
        CITIES_PER_CAPITA_ROUTE,
        "Cities by award records as a share of population",
        "Award-recipient records at award-time institutions as a percentage of reviewed GeoNames city population.",
        (Breadcrumb("Home", "/"), Breadcrumb("Countries", COUNTRIES_ROUTE), Breadcrumb("Cities %", None)),
        cities=tuple(table_rows),
    )


def plan_affiliation_country_pages(
    affiliation_countries: list[AffiliationCountry],
    records: list[AwardRecord],
) -> list[PageJob]:
    recorded_affiliation_countries = sum(
        1
        for record in records
        if any(_nonblank(affiliation.country) for affiliation in record.affiliations)
    )
    jobs = [
        _page(
            "affiliation_countries.html",
            COUNTRY_AFFILIATIONS_ROUTE,
            "Countries by recorded institutions",
            _clamp(
                f"{len(affiliation_countries)} countries ranked by distinct institutions recorded for "
                f"{recorded_affiliation_countries:,} of {len(records):,} awards."
            ),
            (Breadcrumb("Home", "/"), Breadcrumb("Countries", COUNTRIES_ROUTE), Breadcrumb("Institutions", None)),
            countries=tuple(affiliation_countries),
            leader=len(affiliation_countries[0].members) if affiliation_countries else 0,
            recorded=recorded_affiliation_countries,
            total=len(records),
        )
    ]
    for place in affiliation_countries:
        jobs.append(
            _page(
                "affiliation_country.html",
                place.route,
                f"Where {place.name}'s laureates worked",
                _clamp(
                    f"{len(place.members)} recorded "
                    f"{'institution' if len(place.members) == 1 else 'institutions'} in {place.name}, "
                    f"ranked by laureates, with the city of each."
                ),
                (
                    Breadcrumb("Home", "/"),
                    Breadcrumb("Countries", COUNTRIES_ROUTE),
                    Breadcrumb("Institutions", COUNTRY_AFFILIATIONS_ROUTE),
                    Breadcrumb(place.name, None),
                ),
                place=place,
                leader=place.members[0].count if place.members else 0,
            )
        )
    return jobs


def plan_affiliation_pages(affiliations: list[Affiliation], records: list[AwardRecord]) -> list[PageJob]:
    recorded_affiliations = sum(
        1
        for record in records
        if any(_nonblank(affiliation.name) for affiliation in record.affiliations)
    )
    jobs = [
        _page(
            "affiliations.html",
            AFFILIATIONS_ROUTE,
            "Institutions with the most laureates",
            _clamp(
                f"The universities, institutes, and laboratories most often recorded against these awards, ranked by "
                f"laureate. Recorded for {recorded_affiliations:,} of {len(records):,} awards."
            ),
            (Breadcrumb("Home", "/"), Breadcrumb("Institutions", None)),
            affiliations=tuple(affiliations[:AFFILIATION_ROWS]),
            item_list=tuple((affiliation.name, affiliation.route) for affiliation in affiliations[:AFFILIATION_ROWS]),
            leader=affiliations[0].count if affiliations else 0,
            recorded=recorded_affiliations,
            total=len(records),
        )
    ]
    for rank, affiliation in enumerate(affiliations, start=1):
        span = _year_span([link.record.year for link in affiliation.awards])
        award_count = len({link.record.award_record_id for link in affiliation.awards})
        prizes = list(dict.fromkeys(link.record.prize_name for link in affiliation.awards))
        jobs.append(
            _page(
                "affiliation.html",
                affiliation.route,
                f"{affiliation.name} — {_names(prizes, limit=2)} ({span})",
                _clamp(
                    f"{affiliation.name} records {award_count} "
                    f"{'award' if award_count == 1 else 'awards'} ({span}) across {affiliation.count} "
                    f"{'laureate' if affiliation.count == 1 else 'laureates'}."
                ),
                (
                    Breadcrumb("Home", "/"),
                    Breadcrumb("Institutions", AFFILIATIONS_ROUTE),
                    Breadcrumb(affiliation.name, None),
                ),
                affiliation=affiliation,
                award_count=award_count,
                wikipedia_url=wikipedia_search_url(affiliation.name),
                share_card=ShareCard(
                    "Institution",
                    affiliation.name,
                    rank,
                    award_count,
                    tuple(name for name, _ in affiliation.subjects),
                    affiliation.slug,
                ),
            )
        )
    return jobs


def plan_university_pages(affiliations: list[Affiliation]) -> list[PageJob]:
    """Rank universities and colleges alone, overall and by country.

    Membership is the institution's recorded `kind`, never its name: ETH Zurich and Karolinska Institutet are
    universities, the Institute for Advanced Study and a university's own medical centre are not. An institution
    with no recorded kind is left out rather than guessed at.
    """
    universities = [
        affiliation for affiliation in affiliations if affiliation.profile and affiliation.profile.kind == UNIVERSITY_KIND
    ]
    countries = plan_affiliation_countries(universities)
    laureates = len({
        link.record.laureate_wikidata_qid
        for affiliation in universities
        for link in affiliation.awards
        if _nonblank(link.record.laureate_wikidata_qid)
    })
    return [
        _page(
            "universities.html",
            UNIVERSITIES_ROUTE,
            "Universities with the most award-winning laureates",
            _clamp(
                f"The {len(universities):,} universities and colleges recorded against these awards, ranked by the "
                f"laureates affiliated with them at the time of the award."
            ),
            (Breadcrumb("Home", "/"), Breadcrumb("Institutions", AFFILIATIONS_ROUTE), Breadcrumb("Universities", None)),
            universities=tuple(universities[:UNIVERSITY_ROWS]),
            leader=universities[0].count if universities else 0,
            total=len(universities),
            laureates=laureates,
        ),
        _page(
            "university_countries.html",
            UNIVERSITY_COUNTRIES_ROUTE,
            "Universities with the most award-winning laureates, by country",
            _clamp(
                f"{len(universities):,} universities and colleges in {len(countries)} countries, ranked within each "
                f"country by the laureates recorded there."
            ),
            (
                Breadcrumb("Home", "/"),
                Breadcrumb("Institutions", AFFILIATIONS_ROUTE),
                Breadcrumb("Universities", UNIVERSITIES_ROUTE),
                Breadcrumb("By country", None),
            ),
            countries=tuple(countries),
            rows=COUNTRY_UNIVERSITY_ROWS,
            total=len(universities),
        ),
    ]


def plan_home_page(
    rankings: list[Ranking],
    records: list[AwardRecord],
    people: list[Laureate],
    affiliations: list[Affiliation],
    country_places: dict[str, list[Place]],
    prize_routes: dict[str, str],
    ranking_by_qid: dict[str, Ranking],
    record_routes: dict[str, str],
) -> PageJob:
    """Plan the homepage last because it reports on laureates and routes from the whole site."""
    year_prefixes = [_year_prefix(record.year, record.award_record_id) for record in records]
    latest_year = max(year_prefixes)
    # At most two per prize, so the list shows the breadth of a season rather than one prize's whole cohort.
    recent: list[AwardRecord] = []
    seen_per_prize: dict[str, int] = {}
    for record in sorted(
        (record for record in records if _year_prefix(record.year, record.award_record_id) >= latest_year - 1),
        key=lambda record: (
            -_year_prefix(record.year, record.award_record_id),
            -ranking_by_qid[record.award_wikidata_qid].score,
            record.full_name,
        ),
    ):
        if seen_per_prize.get(record.award_wikidata_qid, 0) >= 2:
            continue
        seen_per_prize[record.award_wikidata_qid] = seen_per_prize.get(record.award_wikidata_qid, 0) + 1
        recent.append(record)
    decorated = sorted(
        (person for person in people if len(person.awards) > 1),
        key=lambda person: (-len(person.awards), _surname_key(person.name)),
    )
    top_countries = country_places["Awarded"][:7]
    affiliation_rates = plan_per_capita_places(country_places["Awarded"])
    # Nobel Prize and Fields Medal are the two prizes people actually search for by name; the rest of the
    # roster is named only by count, so both counts must track `rankings` instead of drifting into a stale "dozen".
    other_prize_count = len(rankings) - 2
    # The heading has to hold one line on a 320px phone, so it names one prize and counts the rest. The page title
    # is not width-bound and keeps the fuller phrasing, where "Fields Medal" and "Awards" still earn their search traffic.
    hero_heading = f"Nobel Prize & {len(rankings) - 1} More"
    return _page(
        "index.html",
        "/",
        f"PrizeAtlas: Nobel Prize, Fields Medal & {other_prize_count} More Awards",
        _clamp(
            f"Explore {len(people):,} laureates and {len(records):,} awards from the Nobel Prize, Fields Medal, and "
            f"{other_prize_count} more international prizes, {min(year_prefixes)}-{latest_year}, by year, country, and institution."
        ),
        (),
        hero_heading=hero_heading,
        prizes=tuple((ranking, prize_routes[ranking.qid]) for ranking in rankings),
        totals=(
            (len(people), "laureates"),
            (len(records), "awards"),
            (len(rankings), "prizes"),
            (f"{min(year_prefixes)}-{latest_year}", "years"),
            (len({record.birth_country for record in records if _nonblank(record.birth_country)}), "countries"),
        ),
        recent=tuple(
            (record, record_routes[record.award_record_id], ranking_by_qid[record.award_wikidata_qid])
            for record in recent[:HOMEPAGE_ROWS]
        ),
        decorated=tuple(decorated[:HOMEPAGE_ROWS]),
        top_countries=tuple(top_countries),
        affiliation_rates=tuple(affiliation_rates[:HOMEPAGE_ROWS]),
        top_institutions=tuple(affiliations[:HOMEPAGE_ROWS]),
    )


# Awards page card facts by prize slug: (founded, ((city, country), ...), ((laureate QID, display name), ...)).
# Founded is the year the prize was established, not first awarded. Places are where it is presented or, for a prize
# that moves, where it is based. Winners are the best-known recipients; each QID must have won that prize.
AWARD_FACTS: dict[str, tuple[int, tuple[tuple[str, str], ...], tuple[tuple[str, str], ...]]] = {
    "nobel-prize": (1895, (("Stockholm", "Sweden"),), (("Q937", "Albert Einstein"), ("Q7186", "Marie Curie"), ("Q39246", "Richard Feynman"))),
    "fields-medal": (
        1932, (("Berlin", "Germany"), ("Toronto", "Canada")),
        (("Q295981", "Terence Tao"), ("Q117346", "Grigori Perelman"), ("Q1771279", "Maryam Mirzakhani")),
    ),
    "turing-award": (
        1966, (("New York City", "United States"),), (("Q80", "Tim Berners-Lee"), ("Q92894", "Geoffrey Hinton"), ("Q17457", "Donald Knuth")),
    ),
    "max-planck-medal": (1929, (("Bad Honnef", "Germany"),), (("Q937", "Albert Einstein"), ("Q9021", "Max Planck"), ("Q40904", "Werner Heisenberg"))),
    "abel-prize": (2002, (("Oslo", "Norway"),), (("Q184433", "Andrew Wiles"), ("Q38636", "Karen Uhlenbeck"))),
    "lasker-award": (1945, (("New York City", "United States"),), (("Q200101", "Jonas Salk"), ("Q462843", "Tu Youyou"), ("Q88608397", "Katalin Karikó"))),
    "canada-gairdner-international-award": (1957, (("Toronto", "Canada"),), (("Q56068", "Jennifer Doudna"), ("Q88608397", "Katalin Karikó"))),
    "wolf-prize": (1975, (("Jerusalem", "Israel"),), (("Q17714", "Stephen Hawking"), ("Q173746", "Paul Erdős"), ("Q193803", "Roger Penrose"))),
    "kyoto-prize": (1984, (("Kyoto", "Japan"),), (("Q184746", "Jane Goodall"), ("Q17457", "Donald Knuth"))),
    "crafoord-prize": (
        1980, (("Lund", "Sweden"), ("Stockholm", "Sweden")),
        (("Q211029", "E. O. Wilson"), ("Q77141", "Alexander Grothendieck"), ("Q295981", "Terence Tao")),
    ),
    "the-brain-prize": (2010, (("Copenhagen", "Denmark"),), (("Q935993", "Karl Deisseroth"),)),
    "shaw-prize": (2002, (("", "Hong Kong"),), (("Q184433", "Andrew Wiles"), ("Q323320", "Kip Thorne"), ("Q728331", "James Peebles"))),
    "kavli-prize": (2005, (("Oslo", "Norway"),), (("Q323316", "Alan Guth"), ("Q323320", "Kip Thorne"))),
    "japan-prize": (1983, (("Tokyo", "Japan"),), (("Q80", "Tim Berners-Lee"), ("Q92743", "Vint Cerf"), ("Q56068", "Jennifer Doudna"))),
    "millennium-technology-prize": (
        2004, (("Helsinki", "Finland"),), (("Q80", "Tim Berners-Lee"), ("Q34253", "Linus Torvalds"), ("Q730065", "Shuji Nakamura")),
    ),
    "breakthrough-prize": (
        2012, (("Los Angeles", "United States"),), (("Q17714", "Stephen Hawking"), ("Q295981", "Terence Tao"), ("Q56068", "Jennifer Doudna")),
    ),
}


def plan_award_cards(
    rankings: list[Ranking], records_by_qid: Mapping[str, list[AwardRecord]], routes_by_laureate: dict[str, str]
) -> dict[str, AwardCard]:
    cards: dict[str, AwardCard] = {}
    for ranking in rankings:
        if ranking.slug not in AWARD_FACTS:
            raise BuildFailure(f"award facts missing slug={ranking.slug}")
        founded, places, notable = AWARD_FACTS[ranking.slug]
        records = records_by_qid[ranking.qid]
        winner_qids = {record.laureate_wikidata_qid for record in records}
        for qid, name in notable:
            if qid not in winner_qids:
                raise BuildFailure(f"award facts winner did not win slug={ranking.slug} qid={qid} name={name!r}")
        counts = Counter(record.high_school_subject for record in records if _nonblank(record.high_school_subject))
        cards[ranking.qid] = AwardCard(
            founded=founded,
            places=places,
            subjects=tuple((subject, f"{SUBJECTS_ROUTE}{slugify(subject)}/") for subject in sorted(counts, key=lambda s: (-counts[s], s))),
            winners=tuple((name, routes_by_laureate[qid]) for qid, name in notable),
        )
    return cards


def plan_awards_page(rankings: list[Ranking], prize_routes: dict[str, str], cards: dict[str, AwardCard]) -> PageJob:
    return _page(
        "awards.html",
        AWARDS_ROUTE,
        "Science Awards including Nobel Prize, Fields Medal, and Others",
        f"Browse {len(rankings)} international awards and their recipients.",
        (Breadcrumb("Home", "/"), Breadcrumb("Awards", None)),
        # The title carries the search terms; the heading only has to hold one line on a phone.
        heading="Science and Math Awards",
        prizes=tuple((ranking, prize_routes[ranking.qid]) for ranking in rankings),
        cards=cards,
        item_list=tuple((ranking.prize_name, prize_routes[ranking.qid]) for ranking in rankings),
    )


def plan_people_index(people: list[Laureate]) -> list[PageJob]:
    page_count = max(1, -(-len(people) // PEOPLE_PER_PAGE))
    jobs: list[PageJob] = []
    for number in range(1, page_count + 1):
        page_people = people[(number - 1) * PEOPLE_PER_PAGE : number * PEOPLE_PER_PAGE]
        route = PEOPLE_ROUTE if number == 1 else f"{PEOPLE_ROUTE}page-{number}/"
        crumbs = [Breadcrumb("Home", "/")]
        if number == 1:
            title = "Laureates A-Z"
        else:
            title = f"Laureates A-Z: page {number}"
            crumbs.append(Breadcrumb("People", PEOPLE_ROUTE))
        crumbs.append(Breadcrumb(title if number == 1 else f"Page {number}", None))
        jobs.append(
            _page(
                "people.html",
                route,
                title,
                f"Browse every laureate on record, listed by surname. Page {number} of {page_count}.",
                crumbs,
                people=tuple(page_people),
                item_list=tuple((person.name, person.route) for person in page_people),
                page_number=number,
                page_count=page_count,
                previous_route=("" if number == 1 else PEOPLE_ROUTE if number == 2 else f"{PEOPLE_ROUTE}page-{number - 1}/"),
                next_route=("" if number == page_count else f"{PEOPLE_ROUTE}page-{number + 1}/"),
            )
        )
    return jobs


def plan_map_pages(records: list[AwardRecord], affiliations: list[Affiliation]) -> list[PageJob]:
    atlas_payload = map_json(map_payload(records, affiliations))
    jobs = [
        _page(
            "map.html",
            MAP_ROUTE,
            "Map: Birthplaces and Institutions",
            "Explore where international award recipients were born and the institutions where they worked.",
            (),
            payload=atlas_payload,
            initial_subject="",
        )
    ]
    for subject_name in SUBJECTS:
        jobs.append(
            _page(
                "map.html",
                f"{MAP_ROUTE}{slugify(subject_name)}/",
                f"{subject_name} Map: Birthplaces and Institutions",
                f"Map recorded birthplaces and affiliated institutions for international awards classified under {subject_name}.",
                (),
                payload=atlas_payload,
                initial_subject=subject_name,
            )
        )
    return jobs


def plan_explorer_page(
    payload: dict[str, Any],
    generated: str,
    records: list[AwardRecord],
    people: list[Laureate],
) -> PageJob:
    women = sorted(
        (person for person in people if any(record.sex == "Female" for record, _ in person.awards)),
        key=lambda person: (-len(person.awards), _surname_key(person.name)),
    )
    sexed_records = sum(1 for record in records if record.sex in ("Female", "Male"))
    women_pct = round(100 * sum(1 for record in records if record.sex == "Female") / sexed_records) if sexed_records else 0
    return _page(
        "explorer.html",
        EXPLORER_ROUTE,
        "Data Explorer",
        "Explore ranked laureates across every international prize family by awards, points, country, and career.",
        (Breadcrumb("Home", "/"), Breadcrumb("Explorer", None)),
        payload=explorer_json(payload),
        generated=generated,
        top_women=tuple(women[:HOMEPAGE_ROWS]),
        women_pct=women_pct,
    )


def plan_nearby_page(
    records: list[AwardRecord],
    routes_by_laureate: dict[str, str],
    affiliations: list[Affiliation],
) -> PageJob:
    nearby = nearby_payload(records, routes_by_laureate, affiliations)
    return _page(
        "nearby.html",
        NEARBY_ROUTE,
        "Award Winners Near You",
        "Find the laureate birthplaces and institutions closest to you, ranked by distance, using your browser's location.",
        (Breadcrumb("Home", "/"), Breadcrumb("Nearby", None)),
        payload=map_json(nearby),
        places=len(nearby["places"]),
        laureates=len(nearby["people"]),
    )


def plan_about_page(
    rankings: list[Ranking],
    records: list[AwardRecord],
    people: list[Laureate],
    countries: list[Place],
    subjects: list[Subject],
    affiliations: list[Affiliation],
) -> PageJob:
    year_prefixes = [_year_prefix(record.year, record.award_record_id) for record in records]
    latest_year = max(year_prefixes)
    return _page(
        "about.html",
        ABOUT_ROUTE,
        "About This Site",
        _clamp(
            f"A free, static reference to {len(rankings)} international prizes and their {len(people):,} recipients, "
            "sorted by school subject, country, and institution."
        ),
        (Breadcrumb("Home", "/"), Breadcrumb("About", None)),
        totals=(
            (len(people), "laureates"),
            (len(records), "awards"),
            (len(rankings), "prizes"),
            (f"{min(year_prefixes)}-{latest_year}", "years"),
            (len(subjects), "subjects"),
            (len(countries), "countries"),
            (len(affiliations), "institutions"),
        ),
    )


def create_site_plan(
    rankings: list[Ranking],
    records: list[AwardRecord],
    base_url: str,
    generated: str,
    profiles: Iterable[AffiliationProfile] = (),
) -> SitePlan:
    if not rankings or not records:
        raise BuildFailure("ranking or awards table is empty")

    ranking_by_qid = index_rankings(rankings)
    records_by_qid = index_records(records)
    profiles_by_qid = index_profiles(profiles)
    if set(ranking_by_qid) != set(records_by_qid):
        raise BuildFailure("ranking rows do not match live awards")
    for qid, prize_records in records_by_qid.items():
        if ranking_by_qid[qid].prize_name != prize_records[0].prize_name:
            raise BuildFailure(f"ranking prize mismatch qid={qid}")

    rankings = sorted(rankings, key=lambda ranking: ranking.score, reverse=True)
    routes_by_laureate = person_routes(records)
    prize_routes = {ranking.qid: f"/{ranking.slug}/" for ranking in rankings}
    subject_counts = Counter(record.high_school_subject for record in records)
    subject_order = {
        name: index for index, name in enumerate(sorted(subject_counts, key=lambda subject: (-subject_counts[subject], subject)))
    }
    record_routes: dict[str, str] = {}
    jobs: list[PageJob] = []
    layouts: list[PrizeLayout] = []
    for rank, ranking in enumerate(rankings, start=1):
        layout = layout_prize(ranking, records_by_qid[ranking.qid])
        layouts.append(layout)
        record_routes.update(layout.record_routes)
        jobs.extend(plan_category_pages(layout))
        jobs.append(plan_prize_page(layout, rank, subject_order))
        jobs.append(plan_winners_page(layout))

    people = plan_people(records, routes_by_laureate, record_routes, subject_order)
    cities = plan_city_places(records, people)
    affiliations = plan_affiliations(records, record_routes, profiles_by_qid)
    country_places = {label: plan_country_places(people, label.lower(), MEMBERS[label]) for label, _route in COUNTRY_VIEWS}
    countries = country_places["Born"]
    birth_countries = frozenset(place.name for place in countries)
    affiliation_countries = plan_affiliation_countries(affiliations)
    subjects = plan_subjects(people, subject_counts, affiliations)
    explorer = explorer_payload(rankings, records, routes_by_laureate)
    city_awards_per_capita = plan_city_awards_per_capita(records)
    explorer["city_awards_per_capita"] = city_awards_per_capita
    homepage_award_counts = award_affiliation_country_counts(records, HOMEPAGE_AWARD_YEAR_FROM, HOMEPAGE_AWARD_YEAR_TO)
    homepage_comparison = plan_awards_gdp_comparison(
        explorer["countries"],
        homepage_award_counts,
        explorer["population"],
        load_gdp_per_capita()["ppp"],
    )
    income_adjusted_rankings = plan_income_adjusted_award_rankings(explorer["countries"], homepage_comparison)
    explorer["income_adjusted_awards"] = income_adjusted_rankings

    jobs.extend(plan_person_pages(people, base_url, explorer["people"], ranking_by_qid))
    for layout in layouts:
        jobs.extend(plan_year_pages(layout, base_url, routes_by_laureate, birth_countries))
        jobs.extend(plan_prize_year_pages(layout))
    jobs.extend(plan_subject_pages(subjects, records, record_routes))
    jobs.extend(plan_country_timeline_pages(records, record_routes, {place.name for places in country_places.values() for place in places}))
    jobs.extend(plan_country_pages(country_places))
    jobs.extend(plan_city_pages(cities))
    jobs.append(plan_city_per_capita_page(city_awards_per_capita, cities))
    jobs.extend(plan_affiliation_country_pages(affiliation_countries, records))
    jobs.extend(plan_affiliation_pages(affiliations, records))
    jobs.extend(plan_university_pages(affiliations))
    jobs.append(
        plan_home_page(
            rankings, records, people, affiliations, country_places, prize_routes, ranking_by_qid, record_routes
        )
    )
    jobs.append(plan_awards_page(rankings, prize_routes, plan_award_cards(rankings, records_by_qid, routes_by_laureate)))
    jobs.extend(plan_people_index(people))
    jobs.extend(plan_map_pages(records, affiliations))
    jobs.append(plan_explorer_page(explorer, generated, records, people))
    jobs.append(plan_nearby_page(records, routes_by_laureate, affiliations))
    jobs.append(plan_about_page(rankings, records, people, countries, subjects, affiliations))

    year_prefixes = [_year_prefix(record.year, record.award_record_id) for record in records]
    routes = [job.route for job in jobs]
    if len(routes) != len(set(routes)):
        raise BuildFailure("duplicate public route")
    pages = Counter(job.template for job in jobs)
    return SitePlan(
        tuple(jobs),
        len(rankings),
        pages["category.html"],
        pages["year.html"],
        pages["winner.html"],
        len(records),
        len(people),
        len(countries),
        len(subjects),
        f"{min(year_prefixes)}-{max(year_prefixes)}",
    )
