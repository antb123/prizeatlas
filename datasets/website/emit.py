# SPDX-License-Identifier: GPL-2.0-or-later
"""HTML rendering, structured data, share images, sitemaps, llms.txt, CSV, and redirects."""

from __future__ import annotations

import csv
import datetime
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from xml.sax.saxutils import escape as xml_escape
from xml.sax.saxutils import unescape as xml_unescape

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from PIL import Image, ImageDraw, ImageFont

from website import blog_render, calendar_render
from website.data import explorer_json, load_country_flags, map_json
from website.locales import (
    _country_index_people,
    _localized_award_label,
    _localized_location_label,
    _person_lead,
    _prize_lead,
    localized_explorer_payload,
    localized_map_payload,
    localized_nearby_payload,
)
from website.models import (
    AFFILIATIONS_ROUTE,
    AWARD_COLUMNS,
    LANGUAGE_CODES,
    LANGUAGE_NAMES,
    MAP_ROUTE,
    NEARBY_ROUTE,
    PEOPLE_ROUTE,
    PRIZE_PAGE_YEARS,
    SHARE_IMAGE_FALLBACK,
    SHARE_IMAGE_HEIGHT,
    SHARE_IMAGE_INSTITUTIONS,
    SHARE_IMAGE_LAUREATES,
    SHARE_IMAGE_MAP,
    SHARE_IMAGE_NEARBY,
    SHARE_IMAGE_UNIVERSITIES,
    SHARE_IMAGE_WIDTH,
    SHARE_LOGO_FILE,
    SITEMAP_BYTE_LIMIT,
    SITEMAP_URL_LIMIT,
    TEMPLATES,
    UNIVERSITIES_ROUTE,
    AffiliationCountry,
    AwardAffiliation,
    AwardRecord,
    BuildFailure,
    Fact,
    Language,
    Laureate,
    PageJob,
    RankedAffiliation,
    Ranking,
    ShareCard,
    SitePlan,
    Subject,
    _language_routes,
    _localized_affiliation_name,
    _localized_place_label,
    _localized_route_target,
    _nonblank,
    _share_path_for_language,
    _term_route_slug,
    correction_mailto,
    format_number,
    public_url,
    relative_route,
    share_image_target,
    slugify,
)
from website.pages import share_description


def _localized_schema_affiliation(language: Language, schema: dict[str, Any], affiliation: AwardAffiliation) -> dict[str, Any]:
    localized = dict(schema)
    localized["name"] = language.entity_label(affiliation.wikidata_qid, affiliation.name)
    return localized


def _localized_schema(job: PageJob, schema: dict[str, Any]) -> dict[str, Any]:
    """Translate schema display fields while retaining names, dates, identifiers, and source prose."""
    language = job.language
    if language is None:
        return schema
    localized = dict(schema)
    record = job.context.get("record")
    if isinstance(record, AwardRecord):
        awards = (record,)
    else:
        person = job.context.get("person")
        awards = tuple(candidate for candidate, _route in person.awards) if isinstance(person, Laureate) else ()
        record = job.context.get("schema_record")
        if isinstance(person, Laureate) and not isinstance(record, AwardRecord):
            raise BuildFailure(f"person schema record missing route={job.route}")
    if awards and "award" in localized:
        labels = [f"{_localized_award_label(language, candidate)}, {candidate.year}" for candidate in awards]
        localized["award"] = labels if isinstance(localized["award"], list) else labels[0]
    if not isinstance(record, AwardRecord):
        return localized
    if _nonblank(record.birth_city) and _nonblank(record.birth_country):
        localized["birthPlace"] = {"@type": "Place", "name": language.city_label(record.birth_city, record.birth_country)}
    elif _nonblank(record.birth_country):
        localized["birthPlace"] = {"@type": "Place", "name": language.term("country", record.birth_country)}
    named = [affiliation for affiliation in record.affiliations if _nonblank(affiliation.name)]
    affiliation_schema = localized.get("affiliation")
    if len(named) == 1 and isinstance(affiliation_schema, dict):
        localized["affiliation"] = _localized_schema_affiliation(language, affiliation_schema, named[0])
    elif named and isinstance(affiliation_schema, list):
        if len(affiliation_schema) != len(named) or not all(isinstance(item, dict) for item in affiliation_schema):
            raise BuildFailure(f"schema affiliations differ from source route={job.route}")
        localized["affiliation"] = [
            _localized_schema_affiliation(language, item, affiliation)
            for item, affiliation in zip(affiliation_schema, named, strict=True)
        ]
    return localized


def _localized_item_list(job: PageJob) -> tuple[tuple[str, str], ...]:
    item_list = job.context.get("item_list")
    if not isinstance(item_list, tuple) or job.language is None:
        return item_list or ()
    language = job.language
    labels: dict[str, str] = {}
    if job.template == "awards.html":
        labels = {route: language.term("prize", ranking.prize_name) for ranking, route in job.context["prizes"]}
    elif job.template == "subjects.html":
        labels = {subject.route: language.term("subject", subject.name) for subject in job.context["subjects"]}
    elif job.template == "countries.html":
        labels = {
            place.route: _localized_place_label(language, place) if job.key == "cities" else language.term("country", place.name)
            for place in job.context["countries"]
        }
    elif job.template == "affiliations.html":
        labels = {affiliation.route: _localized_affiliation_name(language, affiliation) for affiliation in job.context["affiliations"]}
    return tuple((labels.get(route, name), route) for name, route in item_list)


def _structured_data(base_url: str, job: PageJob, route_map: Mapping[str, str] | None = None) -> str:
    route_map = route_map or {}
    localized_route = lambda route: _localized_route_target(route, route_map)
    home = public_url(base_url, localized_route("/"))
    # Every page names the site and its publisher; the @id lets crawlers merge the copies into one entity each.
    graph: list[dict[str, Any]] = [
        {"@type": "Organization", "@id": public_url(base_url, "/#organization"), "name": "PrizeAtlas", "url": public_url(base_url, "/"),
         "logo": public_url(base_url, f"/{SHARE_IMAGE_FALLBACK}"), "sameAs": ["https://x.com/prizeatlas"]},
        {"@type": "WebSite", "@id": home + "#website", "name": "PrizeAtlas", "url": home,
         "publisher": {"@id": public_url(base_url, "/#organization")},
         **({"inLanguage": job.language.code} if job.language is not None else {})},
    ]
    if job.breadcrumbs:
        # Google requires `item` on every ListItem except the final one. A crumb with no route names a place
        # the site does not page (a non-routed category), so drop every routeless intermediate crumb from the
        # structured trail and renumber. The visible HTML breadcrumb keeps every crumb; only this JSON-LD trail
        # is filtered. The final crumb always stays: it names the current page and may omit `item`.
        trail = [crumb for crumb in job.breadcrumbs[:-1] if crumb.route] + [job.breadcrumbs[-1]]
        graph.append(
            {
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {
                        "@type": "ListItem",
                        "position": position,
                        "name": crumb.label,
                        # Except the last crumb, which names the page the reader is on. Where it links onward — a
                        # winner page sends the name to the laureate — that link is for the reader, not a step.
                        **({"item": public_url(base_url, localized_route(crumb.route))} if position < len(trail) else {}),
                    }
                    for position, crumb in enumerate(trail, start=1)
                ],
            }
        )
    if schema := job.context.get("schema"):
        if not isinstance(schema, dict):
            raise BuildFailure(f"invalid schema route={job.route}")
        # A laureate's URL is their profile, the hub for all their awards, even on a single-award page.
        person_route = job.context.get("person_route")
        url = public_url(base_url, localized_route(person_route) if person_route else job.route)
        localized_schema = {**_localized_schema(job, schema), "url": url}
        if job.language is not None:
            localized_schema["inLanguage"] = job.language.code
        graph.append(localized_schema)
    if item_list := _localized_item_list(job):
        graph.append(
            {
                "@type": "ItemList",
                "itemListElement": [
                    {"@type": "ListItem", "position": position, "name": name, "url": public_url(base_url, localized_route(route))}
                    for position, (name, route) in enumerate(item_list, start=1)
                ],
            }
        )
    # Escaping "<" keeps a "</script>" inside any field from closing the block early; it stays valid JSON.
    return json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False).replace("<", "\\u003c")


def _sitemap_document(root: str, entries: list[str]) -> bytes:
    body = "\n".join(entries)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<{root} xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{body}\n</{root}>\n'.encode()


SITEMAP_ENTRY = re.compile(r"<url><loc>([^<]+)</loc><lastmod>([0-9-]+)</lastmod></url>")


def page_lastmods(staging: Path, dist: Path, routes: Iterable[str], base_url: str, today: str) -> dict[str, str]:
    """Date each route by when its HTML last changed: a page byte-identical to the previous build keeps its old date."""
    previous: dict[str, str] = {}
    for sitemap in dist.glob("sitemap*.xml"):
        previous.update((xml_unescape(loc), date) for loc, date in SITEMAP_ENTRY.findall(sitemap.read_text(encoding="utf-8")))
    lastmods: dict[str, str] = {}
    kept = 0
    for route in routes:
        page = Path(route.strip("/")) / "index.html"
        old = dist / page
        date = previous.get(public_url(base_url, route))
        unchanged = date is not None and old.is_file() and old.read_bytes() == (staging / page).read_bytes()
        lastmods[route] = date if unchanged else today
        kept += unchanged
    print(f"website sitemap lastmod routes={len(lastmods)} unchanged={kept} changed={len(lastmods) - kept} today={today}")
    return lastmods


def write_sitemaps(
    output: Path,
    lastmods: Mapping[str, str],
    base_url: str,
    *,
    url_limit: int = SITEMAP_URL_LIMIT,
    byte_limit: int = SITEMAP_BYTE_LIMIT,
) -> int:
    """Write sitemap.xml from route -> YYYY-MM-DD lastmod; past the protocol limits it becomes an index of numbered sitemaps."""
    locations = [(public_url(base_url, route), lastmods[route]) for route in sorted(lastmods)]
    entries = [f"  <url><loc>{xml_escape(location)}</loc><lastmod>{date}</lastmod></url>" for location, date in locations]
    single = _sitemap_document("urlset", entries)
    if len(entries) <= url_limit and len(single) <= byte_limit:
        (output / "sitemap.xml").write_bytes(single)
        return len(locations)

    empty_document_size = len(_sitemap_document("urlset", []))
    chunks: list[list[str]] = []
    chunk: list[str] = []
    chunk_size = empty_document_size
    for entry in entries:
        entry_size = len(entry.encode()) + (1 if chunk else 0)
        if chunk and (len(chunk) == url_limit or chunk_size + entry_size > byte_limit):
            chunks.append(chunk)
            chunk = [entry]
            chunk_size = empty_document_size + len(entry.encode())
        else:
            chunk.append(entry)
            chunk_size += entry_size
        if chunk_size > byte_limit:
            raise BuildFailure("one sitemap URL exceeds the byte limit")
    if chunk:
        chunks.append(chunk)
    if len(chunks) > url_limit:
        raise BuildFailure("sitemap index exceeds the URL limit")

    index_entries: list[str] = []
    for number, sitemap_entries in enumerate(chunks, start=1):
        filename = f"sitemap-{number:04d}.xml"
        (output / filename).write_bytes(_sitemap_document("urlset", sitemap_entries))
        index_entries.append(f"  <sitemap><loc>{xml_escape(base_url + filename)}</loc></sitemap>")
    index = _sitemap_document("sitemapindex", index_entries)
    if len(index) > byte_limit:
        raise BuildFailure("sitemap index exceeds the byte limit")
    (output / "sitemap.xml").write_bytes(index)
    return len(locations)


def write_country_redirects(environment: Environment, output: Path, base_url: str, jobs: Iterable[PageJob]) -> int:
    """Keep the pre-20261108 view-first country URLs working: /countries/{country}/, /countries/awarded/{country}/ and
    /countries/died/{country}/ each become a static redirect to the country-first view. Redirects stay out of the sitemap."""
    template = environment.get_template("country_redirect.html")
    count = 0
    for job in jobs:
        if job.template != "country.html" or not job.key.startswith("country:"):
            continue
        language = job.language
        _country, view, slug = job.key.split(":", 2)
        prefix = [language.segment("countries")] + ([] if view == "born" else [language.segment(view)])
        legacy = language.route(*prefix, _term_route_slug(language, "country", job.context["place"].name, slug))
        target = output / legacy.strip("/") / "index.html"
        if target.exists():
            raise BuildFailure(f"country redirect collides with a page route={legacy}")
        target.parent.mkdir(parents=True, exist_ok=True)
        html = template.render(lang=language.code, title=job.title, href=relative_route(legacy, job.route), canonical=public_url(base_url, job.route))
        target.write_text(html, encoding="utf-8")
        count += 1
    print(f"website country redirects written={count}")
    return count


def write_calendar(output: Path, website_dir: Path, base_url: str) -> list[str]:
    """Render the award calendar from website/calendar/events.toml into /awards/calendar/ and return its routes."""
    try:
        return calendar_render.render_calendar(website_dir / "calendar", output / "awards" / "calendar", base_url)
    except ValueError as error:
        raise BuildFailure(f"calendar render failed: {error}") from error


def write_blog(output: Path, website_dir: Path, routes: set[str], base_url: str) -> list[str]:
    """Lint and render website/blog/posts/*.html into /blog/ and return its routes."""
    if "/blog/" in routes:
        raise BuildFailure("/blog/ is a planned route and collides with the blog")
    try:
        return blog_render.render_blog(website_dir / "blog", output / "blog", base_url)
    except blog_render.BlogLintError as error:
        raise BuildFailure(f"blog lint failed: {error}") from error


def write_robots(output: Path, base_url: str) -> None:
    body = f"User-agent: *\nAllow: /\n\nSitemap: {public_url(base_url, '/sitemap.xml')}\n"
    (output / "robots.txt").write_text(body, encoding="utf-8")


def write_dataset_csv(output: Path, records: Iterable[AwardRecord]) -> None:
    """Dump the award records as RFC 4180 CSV, ordered by award_record_id for reproducible builds."""
    with (output / "awards.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(AWARD_COLUMNS)
        writer.writerows(
            [getattr(record, column) for column in AWARD_COLUMNS]
            for record in sorted(records, key=lambda record: record.award_record_id)
        )


def write_llms_txt(output: Path, base_url: str, plan: SitePlan, rankings: Iterable[Ranking], language: Language) -> None:
    """Write one localized machine-reader guide from the same plan as the pages."""
    jobs = tuple(job for job in plan.jobs if job.language == language)
    categories: dict[str, list[PageJob]] = {}
    for job in jobs:
        if job.template == "category.html":
            categories.setdefault(job.context["prize"].qid, []).append(job)
    entries: list[str] = []
    for ranking in sorted(rankings, key=lambda ranking: ranking.score, reverse=True):
        prize = next(job for job in jobs if job.key == f"prize:{ranking.qid}")
        winners = next(job for job in jobs if job.key == f"prize-winners:{ranking.qid}")
        entries.append(
            language.text(
                "llms.prize-winner",
                name=language.term("prize", ranking.prize_name),
                url=public_url(base_url, winners.route),
                score=ranking.score,
                blurb=language.ranking_blurb(ranking.qid),
                official_url=ranking.url,
            )
        )
        prize_categories = sorted(categories.get(ranking.qid, ()), key=lambda job: job.route)
        indexes = language.text("llms.prize_year.categories") if prize_categories else language.text("llms.prize_year.years")
        entries.append(language.text("llms.prize-year", name=language.term("prize", ranking.prize_name), url=public_url(base_url, prize.route), indexes=indexes))
        entries.extend(language.text("llms.category", title=job.title, url=public_url(base_url, job.route), description=job.description) for job in prize_categories)
    subjects = "\n".join(
        language.text(
            "llms.subject",
            title=job.title,
            url=public_url(base_url, job.route),
            description=job.description,
            subject=language.term("subject", job.context["subject"].name),
            recent_url=public_url(base_url, next(candidate for candidate in jobs if candidate.key == f"subject:{slugify(job.context['subject'].name)}:recent").route),
        )
        for job in sorted((job for job in jobs if job.template == "subject.html"), key=lambda job: job.route)
    )
    routes = _language_routes(language)
    institution_count = sum(1 for job in jobs if job.template == "affiliation.html")
    body = "\n\n".join(
        (
            language.text("llms.title"),
            language.text(
                "llms.intro",
                prize_count=format_number(plan.prize_count, language),
                person_count=format_number(plan.person_count, language),
                year_span=plan.year_span,
            ),
            language.text("llms.pages", page_count=format_number(len(jobs), language), sitemap_url=public_url(base_url, "/sitemap.xml")),
            language.text("llms.provenance"),
            "\n".join(
                (
                    language.text("llms.start_heading"),
                    language.text(
                        "llms.start_prizes",
                        url=public_url(base_url, language.route()),
                        prize_count=format_number(plan.prize_count, language),
                    ),
                    language.text("llms.start_people", url=public_url(base_url, routes["people_route"])),
                    language.text(
                        "llms.start_countries",
                        url=public_url(base_url, routes["countries_route"]),
                        country_count=format_number(plan.country_count, language),
                    ),
                    language.text("llms.start_cities", url=public_url(base_url, routes["cities_route"])),
                    language.text("llms.start_affiliations", url=public_url(base_url, routes["affiliations_route"])),
                    language.text(
                        "llms.start_universities",
                        url=public_url(base_url, routes["universities_route"]),
                        country_url=public_url(base_url, routes["university_countries_route"]),
                    ),
                    language.text("llms.start_subjects", url=public_url(base_url, routes["subjects_route"]), subject_count=plan.subject_count),
                    language.text("llms.start_about", url=public_url(base_url, routes["about_route"])),
                )
            ),
            "\n".join(
                (
                    language.text("llms.patterns_heading"),
                    language.text(
                        "llms.patterns",
                        winners_segment=language.segment("winners"),
                        institution_count=format_number(institution_count, language),
                    ),
                )
            ),
            "\n".join((language.text("llms.winner_heading"), language.text("llms.winner_intro", years=PRIZE_PAGE_YEARS), "\n".join(entries))),
            "\n".join(
                (
                    language.text("llms.subject_heading"),
                    language.text("llms.subject_intro", prize_count=format_number(plan.prize_count, language)),
                    subjects,
                )
            ),
            "\n".join(
                (
                    language.text("llms.bulk_heading"),
                    language.text("llms.bulk_intro"),
                    language.text("llms.bulk_explorer", url=public_url(base_url, routes["explorer_route"])),
                    language.text("llms.bulk_map", url=public_url(base_url, routes["map_route"])),
                    language.text("llms.bulk_nearby", url=public_url(base_url, routes["nearby_route"])),
                )
            ),
        )
    ) + "\n"
    destination = output / language.prefix.strip("/") if language.prefix else output
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "llms.txt").write_text(body, encoding="utf-8")


def _share_font(size: int, fonts: dict[int, ImageFont.FreeTypeFont]) -> ImageFont.FreeTypeFont:
    if size not in fonts:
        fonts[size] = ImageFont.load_default(size=size)
    return fonts[size]


def _share_text_width(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont) -> float:
    return draw.textlength(text, font=font)


def _share_wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    lines: list[str] = []
    line = ""
    for word in text.split():
        candidate = f"{line} {word}" if line else word
        if _share_text_width(draw, candidate, font) <= max_width:
            line = candidate
            continue
        if line:
            lines.append(line)
            line = ""
        while _share_text_width(draw, word, font) > max_width:
            split = 1
            while split < len(word) and _share_text_width(draw, word[: split + 1], font) <= max_width:
                split += 1
            lines.append(word[:split])
            word = word[split:]
        line = word
    if line:
        lines.append(line)
    return lines or [""]


def _share_ellipsize(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: int) -> str:
    candidate = text.rstrip()
    while candidate and _share_text_width(draw, candidate + "…", font) > max_width:
        candidate = candidate[:-1].rstrip()
    return candidate + "…"


def _share_fit(
    draw: ImageDraw.ImageDraw,
    text: str,
    fonts: dict[int, ImageFont.FreeTypeFont],
    max_width: int,
    max_lines: int,
    start_size: int,
    minimum_size: int,
) -> tuple[ImageFont.FreeTypeFont, list[str]]:
    for size in range(start_size, minimum_size - 1, -2):
        font = _share_font(size, fonts)
        lines = _share_wrap(draw, text, font, max_width)
        if len(lines) <= max_lines:
            return font, lines
    font = _share_font(minimum_size, fonts)
    lines = _share_wrap(draw, text, font, max_width)
    if len(lines) > max_lines:
        remaining = " ".join(lines[max_lines - 1 :])
        lines = [*lines[: max_lines - 1], _share_ellipsize(draw, remaining, font, max_width)]
    return font, lines


def _draw_share_lines(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    lines: Iterable[str],
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int],
    spacing: int,
) -> None:
    line_height = font.getbbox("Ag")[3] - font.getbbox("Ag")[1] + spacing
    for index, line in enumerate(lines):
        draw.text((x, y + index * line_height), line, font=font, fill=fill)


def _write_share_image(
    target: Path,
    fonts: dict[int, ImageFont.FreeTypeFont],
    page_url: str,
    card: ShareCard | None,
    language: Language,
    generic: str | None = None,
) -> None:
    paper = (244, 240, 231)
    surface = (251, 248, 241)
    ink = (38, 40, 35)
    muted = (101, 103, 95)
    accent = (82, 106, 85)
    rule = (203, 197, 184)
    image = Image.new("RGB", (SHARE_IMAGE_WIDTH, SHARE_IMAGE_HEIGHT), paper)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((48, 42, 1152, 588), radius=30, fill=surface, outline=rule, width=2)
    draw.rounded_rectangle((48, 42, 66, 588), radius=9, fill=accent)
    with Image.open(SHARE_LOGO_FILE) as logo:
        image.paste(logo, (96, 60), logo)
    draw.text((172, 78), "PRIZEATLAS", font=_share_font(28, fonts), fill=accent)

    if card is None:
        generic_key = {None: "default", "Laureates": "laureates", "Institutions": "institutions", "Universities": "universities", "Map": "map", "Nearby": "nearby"}[generic]
        title = language.text(f"share.generic.{generic_key}.title")
        subtitle = language.text(f"share.generic.{generic_key}.subtitle")
        name_font, name_lines = _share_fit(draw, title, fonts, 1008, 2, 66, 46)
        _draw_share_lines(draw, 96, 174, name_lines, name_font, ink, 12)
        draw.text(
            (96, 350),
            subtitle,
            font=_share_font(30, fonts),
            fill=muted,
        )
    else:
        if card.kind != "Prize" or card.rank < 1 or card.award_count < 1 or not card.subjects:
            raise BuildFailure(f"invalid share card slug={card.slug}")
        kind_font = _share_font(24, fonts)
        kind = language.text("share.card.prize-kind").upper()
        draw.text((1104 - _share_text_width(draw, kind, kind_font), 82), kind, font=kind_font, fill=muted)
        name_font, name_lines = _share_fit(draw, language.term("prize", card.name), fonts, 1008, 2, 66, 42)
        _draw_share_lines(draw, 96, 145, name_lines, name_font, ink, 10)
        draw.line((96, 326, 1104, 326), fill=rule, width=2)
        label_font = _share_font(20, fonts)
        value_font = _share_font(50, fonts)
        draw.text((96, 360), language.text("share.card.rank-label").upper(), font=label_font, fill=muted)
        draw.text((96, 388), f"#{format_number(card.rank, language)}", font=value_font, fill=ink)
        draw.text((340, 360), language.text("share.card.award-count-label").upper(), font=label_font, fill=muted)
        draw.text((340, 388), format_number(card.award_count, language), font=value_font, fill=ink)
        draw.text((610, 360), language.text("share.card.subjects-label").upper(), font=label_font, fill=muted)
        subjects_font, subject_lines = _share_fit(
            draw,
            " · ".join(language.term("subject", subject) for subject in card.subjects),
            fonts,
            494,
            3,
            27,
            20,
        )
        _draw_share_lines(draw, 610, 392, subject_lines, subjects_font, ink, 7)

    url_font, url_lines = _share_fit(draw, page_url, fonts, 1008, 2, 22, 16)
    _draw_share_lines(draw, 96, 526, url_lines, url_font, accent, 4)
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target, format="PNG", compress_level=9)


def write_share_images(output: Path, base_url: str, jobs: Iterable[PageJob]) -> None:
    jobs = tuple(jobs)
    fonts: dict[int, ImageFont.FreeTypeFont] = {}
    generic_images = (
        (SHARE_IMAGE_FALLBACK, None, "/"),
        (SHARE_IMAGE_LAUREATES, "Laureates", PEOPLE_ROUTE),
        (SHARE_IMAGE_INSTITUTIONS, "Institutions", AFFILIATIONS_ROUTE),
        (SHARE_IMAGE_UNIVERSITIES, "Universities", UNIVERSITIES_ROUTE),
        (SHARE_IMAGE_MAP, "Map", MAP_ROUTE),
        (SHARE_IMAGE_NEARBY, "Nearby", NEARBY_ROUTE),
    )
    languages = {job.language.code: job.language for job in jobs if job.language is not None}
    for language in languages.values():
        if language.code == "ja":
            continue
        routes = _language_routes(language)
        generic_routes = {
            "/": language.route(),
            PEOPLE_ROUTE: routes["people_route"],
            AFFILIATIONS_ROUTE: routes["affiliations_route"],
            UNIVERSITIES_ROUTE: routes["universities_route"],
            MAP_ROUTE: routes["map_route"],
            NEARBY_ROUTE: routes["nearby_route"],
        }
        for target, generic, route in generic_images:
            _write_share_image(
                output / _share_path_for_language(target, language),
                fonts,
                public_url(base_url, generic_routes[route]),
                None,
                language,
                generic,
            )

    owners: dict[str, str] = {}
    for job in jobs:
        if job.language is not None and job.language.code == "ja":
            continue
        card = job.context.get("share_card")
        if not isinstance(card, ShareCard) or card.kind != "Prize":
            continue
        target = share_image_target(job)
        if target in owners:
            raise BuildFailure(f"duplicate share image target={target} routes={owners[target]},{job.route}")
        owners[target] = job.route
        if job.language is None:
            raise BuildFailure(f"share image has no language route={job.route}")
        _write_share_image(output / target, fonts, public_url(base_url, job.route), card, job.language)


def _environment(website_dir: Path) -> Environment:
    environment = Environment(
        loader=FileSystemLoader(website_dir / "templates"),
        autoescape=select_autoescape(("html", "xml")),
        undefined=StrictUndefined,
    )
    environment.filters["slugify"] = slugify
    environment.globals["built"] = datetime.datetime.now(tz=datetime.UTC).date().isoformat()
    environment.globals["country_flags"] = load_country_flags()
    for name in TEMPLATES:
        environment.get_template(name)
    return environment


def _localized_subject(language: Language, subject: Subject) -> Subject:
    return replace(
        subject,
        affiliations=tuple(
            replace(row, place=_localized_location_label(language, row.city, row.country))
            if row.city or row.country
            else row
            for row in subject.affiliations
        ),
    )


def _localized_ranked_affiliation(language: Language, row: RankedAffiliation) -> RankedAffiliation:
    if not row.city and not row.country:
        return row
    return replace(row, place=_localized_location_label(language, row.city, row.country))


def _localized_affiliation_country(language: Language, place: AffiliationCountry) -> AffiliationCountry:
    return replace(place, members=tuple(_localized_ranked_affiliation(language, row) for row in place.members))


def _localized_fact(language: Language, fact: Fact) -> Fact:
    value = fact.value
    if fact.kind == "laureate_type":
        value = language.term("laureate_type", value)
    elif fact.kind in {"birth_country", "death_country"}:
        value = language.term("country", value)
    elif fact.kind == "citizenship_countries":
        value = "; ".join(language.term("country", country.strip()) for country in value.split(";") if country.strip())
    return Fact(fact.kind, language.text(f"fact.{fact.kind}"), value, fact.route)


def _route_maps(plan: SitePlan) -> dict[str, dict[str, str]]:
    routes = {code: {} for code in LANGUAGE_CODES}
    for job in plan.jobs:
        if job.language is None:
            raise BuildFailure(f"page has no language route={job.route}")
        canonical = job.context.get("_canonical_route")
        if not isinstance(canonical, str):
            raise BuildFailure(f"page has no canonical route key={job.key}")
        routes[job.language.code][canonical] = job.route
        routes[job.language.code][job.route] = job.route
    return routes


def _alternates(plan: SitePlan) -> dict[str, dict[str, str]]:
    result: dict[str, dict[str, str]] = {}
    for job in plan.jobs:
        result.setdefault(job.key, {})[job.language.code if job.language else ""] = job.route
    for key, entries in result.items():
        if set(entries) != set(LANGUAGE_CODES):
            raise BuildFailure(f"locale parity key={key} languages={','.join(sorted(entries))}")
    return result


def _render_job(
    environment: Environment,
    staging: Path,
    base_url: str,
    corrections_email: str,
    job: PageJob,
    route_map: Mapping[str, str] | None = None,
    alternates: Mapping[str, str] | None = None,
) -> str:
    language = job.language
    if language is None:
        raise BuildFailure(f"page has no language route={job.route}")
    route_map = route_map or {}
    alternates = alternates or {}

    def href(target: str) -> str:
        if not target or urlsplit(target).scheme:
            return target
        if target.startswith("."):
            return target
        return relative_route(job.route, _localized_route_target(target, route_map))

    def absolute_href(target: str) -> str:
        return public_url(base_url, _localized_route_target(target, route_map))

    context = dict(job.context)
    if totals := context.get("totals"):
        context["totals"] = tuple(
            (format_number(value, language) if isinstance(value, int) else value, label)
            for value, label in totals
        )
    if facts := context.get("facts"):
        context["facts"] = tuple(_localized_fact(language, fact) for fact in facts)
    if job.template == "subject_affiliations.html":
        context["subject"] = _localized_subject(language, context["subject"])
    elif job.template == "affiliation_country.html":
        context["place"] = _localized_affiliation_country(language, context["place"])
    elif job.template == "university_countries.html":
        context["countries"] = tuple(_localized_affiliation_country(language, place) for place in context["countries"])
    if job.template == "person.html":
        context["lead"] = _person_lead(language, context)
    elif job.template == "prize.html":
        context["lead"] = _prize_lead(language, context)
    if job.template == "explorer.html":
        context["payload"] = explorer_json(localized_explorer_payload(json.loads(context["payload"]), language, route_map))
    elif job.template == "map.html":
        context["payload"] = map_json(localized_map_payload(json.loads(context["payload"]), language, job.route, route_map))
    elif job.template == "nearby.html":
        context["payload"] = map_json(localized_nearby_payload(json.loads(context["payload"]), language, route_map))
    routes = _language_routes(language)
    country_views = (
        {"key": "born", "label": language.text("view.born"), "route": routes["countries_route"]},
        {"key": "awarded", "label": language.text("view.awarded"), "route": language.route(language.segment("countries"), language.segment("awarded"))},
        {"key": "died", "label": language.text("view.died"), "route": language.route(language.segment("countries"), language.segment("died"))},
    )
    if job.key == "home":
        context["hero_heading"] = language.text("home.hero_heading", more_count=format_number(len(context["prizes"]) - 1, language))
    elif job.key == "awards":
        context["heading"] = language.text("awards.heading")
    elif job.template == "countries.html":
        view = context["tab"]
        places = context["countries"]
        fields = {"person_count": format_number(_country_index_people(places), language), "place_count": format_number(len(places), language)}
        context["eyebrow"] = language.text(f"countries.{view}.eyebrow")
        context["blurb"] = language.text(f"countries.{view}.blurb", **fields)
        context["caveat"] = language.text(f"countries.{view}.caveat")
    elif job.template == "country.html":
        view = context["tab"]
        fields = {"person_count": format_number(len(context["place"].people), language)}
        context["eyebrow"] = language.text(f"country.{view}.eyebrow")
        context["blurb"] = language.text(f"country.{view}.blurb", **fields)
        context["return_label"] = language.text("common.all_cities" if view == "cities" else "common.all_countries")
    target_directory = staging / job.route.strip("/")
    target_directory.mkdir(parents=True, exist_ok=True)
    template = environment.get_template(job.template)
    page_url = public_url(base_url, job.route)
    root = urlsplit(base_url).path
    html = template.render(
        title=job.title,
        description=job.description,
        share_description=share_description(job),
        canonical=page_url,
        share_image=public_url(base_url, f"/{share_image_target(job)}"),
        share_image_width=SHARE_IMAGE_WIDTH,
        share_image_height=SHARE_IMAGE_HEIGHT,
        breadcrumbs=job.breadcrumbs,
        home_href=relative_route(job.route, language.route()),
        # Assets are root-relative: one URL per file however deep the page, so crawlers and caches see a single copy.
        favicon_href=root + "favicon.svg",
        style_href=root + "static/style.css",
        csv_href=root + "awards.csv",
        asset_href=lambda target: root + target if target else "",
        country_views=country_views,
        structured_data=_structured_data(base_url, job, route_map),
        href=href,
        absolute_href=absolute_href,
        alternates=dict(alternates),
        alternate_hrefs={code: relative_route(job.route, route) for code, route in alternates.items()},
        alternate_urls={code: public_url(base_url, route) for code, route in alternates.items()},
        language=language,
        language_names=LANGUAGE_NAMES,
        language_routes=routes,
        route=job.route,
        stable_key=job.key,
        is_city=job.key.startswith("city:"),
        t=lambda key, **fields: language.text(key, **fields),
        pattern=language.pattern,
        browser_t=language.pattern,
        term=language.term,
        term_slug=lambda section, value: _term_route_slug(language, section, value, slugify(value)),
        ranking_blurb=language.ranking_blurb,
        entity_label=language.entity_label,
        city_label=language.city_label,
        place_label=lambda place: _localized_place_label(language, place),
        format_number=lambda value, digits=None: format_number(value, language, digits),
        correction_href=lambda record_id="": correction_mailto(corrections_email, page_url, record_id),
        **routes,
        **context,
    )
    (target_directory / "index.html").write_text(html, encoding="utf-8")
    return job.route


def render_error_page(environment: Environment, output: Path, base_url: str, language: Language) -> None:
    """Render /404.html.

    Every other page links relatively, which the server resolves against the file's own directory. The error page is
    served for arbitrary request URLs, so its links must be absolute from the deployment root instead.
    """
    root = urlsplit(base_url).path
    routes = _language_routes(language)
    description = language.text("meta.error.description")
    html = environment.get_template("404.html").render(
        title=language.text("meta.error.title"),
        description=description,
        share_description=description,
        canonical="",
        share_image=public_url(base_url, f"/{SHARE_IMAGE_FALLBACK}"),
        share_image_width=SHARE_IMAGE_WIDTH,
        share_image_height=SHARE_IMAGE_HEIGHT,
        breadcrumbs=(),
        home_href=root,
        favicon_href=root + "favicon.svg",
        style_href=root + "static/style.css",
        csv_href=root + "awards.csv",
        country_views=(),
        structured_data="",
        href=lambda target: root + target.lstrip("/"),
        asset_href=lambda target: root + target,
        absolute_href=lambda target: public_url(base_url, target),
        alternates={},
        alternate_urls={},
        language=language,
        language_names=LANGUAGE_NAMES,
        language_routes=routes,
        route="/404.html",
        stable_key="",
        is_city=False,
        t=lambda key, **fields: language.text(key, **fields),
        pattern=language.pattern,
        browser_t=language.pattern,
        term=language.term,
        ranking_blurb=language.ranking_blurb,
        entity_label=language.entity_label,
        city_label=language.city_label,
        place_label=lambda place: _localized_place_label(language, place),
        format_number=lambda value, digits=None: format_number(value, language, digits),
        correction_href=lambda record_id="": "",  # The served URL is unknown at build time, so there is nothing to report against.
        **routes,
    )
    (output / "404.html").write_text(html, encoding="utf-8")


def _make_world_readable(root: Path) -> None:
    for path in (root, *root.rglob("*")):
        path.chmod(0o2775 if path.is_dir() else 0o644)
