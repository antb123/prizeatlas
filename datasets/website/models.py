# SPDX-License-Identifier: GPL-2.0-or-later
"""Core data models, constants, and URL/formatting helpers for the static awards website."""

from __future__ import annotations

import hashlib
import math
import posixpath
import re
import string
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any
from urllib.parse import quote, quote_plus, urlsplit, urlunsplit

SCRIPT_DIR = Path(__file__).resolve().parent

DATASET_DIR = SCRIPT_DIR.parent

I18N_DIR = SCRIPT_DIR / "i18n"

SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")

YEAR_PREFIX = re.compile(r"([0-9]{4})")

# A biographical note that is only a birth or lifespan restates the Facts panel: "(b. 1946)", "(born 1961)",
# "(1951–2023)", and the empty "(b. -)".
DATE_NOTE = re.compile(r"\(\s*(?:b\.|born)?\s*(?:-|[0-9]{4})(?:\s*[–—-]\s*[0-9]{4})?\s*\)", re.IGNORECASE)

WIKIDATA_QID = re.compile(r"Q[1-9][0-9]*")

SITEMAP_URL_LIMIT = 50_000

SITEMAP_BYTE_LIMIT = 52_428_800

TEMPLATES = (
    "base.html",
    "index.html",
    "awards.html",
    "_awards.html",
    "prize.html",
    "winners.html",
    "category.html",
    "year.html",
    "winner.html",
    "person.html",
    "people.html",
    "_view_tabs.html",
    "countries.html",
    "country.html",
    "country_timeline.html",
    "country_redirect.html",
    "city_per_capita.html",
    "affiliation_countries.html",
    "affiliation_country.html",
    "affiliations.html",
    "affiliation.html",
    "universities.html",
    "university_countries.html",
    "subjects.html",
    "subject.html",
    "subject_affiliations.html",
    "subject_recent.html",
    "explorer.html",
    "nearby.html",
    "map.html",
    "about.html",
    "404.html",
)

AWARDS_ROUTE = "/awards/"

PEOPLE_ROUTE = "/people/"

TITLE_LIMIT = 60  # characters a search result shows before cutting; the " | PrizeAtlas" suffix may be cut

HOMEPAGE_ROWS = 8

COUNTRIES_ROUTE = "/countries/"

CITIES_ROUTE = "/countries/cities/"

CITIES_PER_CAPITA_ROUTE = "/countries/cities-per-capita/"

COUNTRY_AFFILIATIONS_ROUTE = "/countries/affiliations/"

COUNTRY_AFFILIATIONS_SEGMENT = "affiliations"

COUNTRY_VIEWS = (
    ("Born", COUNTRIES_ROUTE),
    ("Awarded", "/countries/awarded/"),
    ("Died", "/countries/died/"),
)

RESERVED_COUNTRY_SEGMENTS = frozenset({COUNTRY_AFFILIATIONS_SEGMENT, "awarded", "cities", "cities-per-capita", "died"})

AFFILIATIONS_ROUTE = "/affiliations/"

AFFILIATION_SLUG_MAX = 80

UNIVERSITIES_ROUTE = "/universities/"

UNIVERSITY_COUNTRIES_ROUTE = "/universities/countries/"

# The one affiliations.kind that names a degree-granting university or college; institutes, laboratories, hospitals,
# companies and government bodies are ranked under Institutions instead.
UNIVERSITY_KIND = "university"

UNIVERSITY_ROWS = 40

COUNTRY_UNIVERSITY_ROWS = 10

SUBJECTS_ROUTE = "/subjects/"

EXPLORER_ROUTE = "/explorer/"

NEARBY_ROUTE = "/nearby/"

MAP_ROUTE = "/map/"

MAP_POPUP_NAMES = 8

ABOUT_ROUTE = "/about/"

SUBJECTS = (
    "Biology", "Physics", "Chemistry", "Math", "CS",
    "History", "Lit", "Arts", "Economics", "Earth Science",
)

POPULATION_FILE = SCRIPT_DIR / "population.json"

CITY_POPULATION_FILE = SCRIPT_DIR / "city_populations.csv"

COUNTRY_CODES_FILE = SCRIPT_DIR / "country_codes.tsv"

GDP_PER_CAPITA_MIN_AWARDS = 5

HOMEPAGE_AWARD_YEAR_FROM = 2015

HOMEPAGE_AWARD_YEAR_TO = 2026

AFFILIATION_ROWS = 50

# Recorded in the affiliation column but not an institution.
AFFILIATION_BLOCKLIST = frozenset({"Freelance"})

PRIZE_PAGE_YEARS = 30

SUBJECT_RECENT_YEARS = 3

# The prize page shows recent years only. Its complete index of recipients lives one segment below.
WINNERS_SEGMENT = "winners"

DESCRIPTION_LIMIT = 160

# The site covers three of the six Nobel prizes, so the Nobel hub's description names them.
NOBEL_QID = "Q7191"

SHARE_IMAGE_WIDTH = 1200

SHARE_IMAGE_HEIGHT = 630

SHARE_IMAGE_DIRECTORY = "static/share"

SHARE_IMAGE_FALLBACK = f"{SHARE_IMAGE_DIRECTORY}/default.png"

SHARE_LOGO_FILE = SCRIPT_DIR / "share_logo.png"

SHARE_IMAGE_LAUREATES = f"{SHARE_IMAGE_DIRECTORY}/laureates.png"

SHARE_IMAGE_INSTITUTIONS = f"{SHARE_IMAGE_DIRECTORY}/institutions.png"

SHARE_IMAGE_UNIVERSITIES = f"{SHARE_IMAGE_DIRECTORY}/universities.png"

SHARE_IMAGE_MAP = f"{SHARE_IMAGE_DIRECTORY}/map.png"

SHARE_IMAGE_NEARBY = f"{SHARE_IMAGE_DIRECTORY}/nearby.png"

# Prizes whose "category" is a topic chosen afresh each year rather than a standing division. Routing those by
# category yields a page per award; they browse by year instead.
YEAR_ROUTED_PRIZES = frozenset({"japan-prize"})

FACT_FIELDS = (
    ("Type", "laureate_type"),
    ("Born", "birth_date"),
    ("Birth year", "birth_year"),
    ("Birth city", "birth_city"),
    ("Birth country", "birth_country"),
    ("Citizenship", "citizenship_countries"),
    ("Died", "death_date"),
    ("Death city", "death_city"),
    ("Death country", "death_country"),
)

LANGUAGE_CODES = ("en", "es", "fr", "ja")

LANGUAGE_NAMES = {"en": "en", "fr": "fr", "es": "es", "ja": "ja"}

FIXED_STABLE_KEYS = {
    "index.html": "home",
    "awards.html": "awards",
    "city_per_capita.html": "cities-per-capita",
    "affiliation_countries.html": "affiliation-countries",
    "affiliations.html": "affiliations",
    "universities.html": "universities",
    "university_countries.html": "universities:countries",
    "subjects.html": "subjects",
    "explorer.html": "explorer",
    "nearby.html": "nearby",
    "about.html": "about",
}

NUMBER_SEPARATORS = {"en": (",", "."), "es": (".", ","), "fr": ("\u202f", ","), "ja": (",", ".")}

SEGMENT_DEFAULTS = {
    "awards": "awards",
    "people": "people",
    "countries": "countries",
    "awarded": "awarded",
    "died": "died",
    "cities": "cities",
    "cities-per-capita": "cities-per-capita",
    "country_affiliations": "affiliations",
    "affiliations": "affiliations",
    "universities": "universities",
    "subjects": "subjects",
    "explorer": "explorer",
    "nearby": "nearby",
    "map": "map",
    "about": "about",
    "winners": "winners",
    "recent": "recent",
    "page": "page",
    "timeline": "timeline",
    "born": "born",
}

IDENTIFIER_FIELDS = (
    ("ORCID", "orc_id", "https://orcid.org/"),
    ("WDATA", "laureate_wikidata_qid", "https://www.wikidata.org/wiki/"),
    ("OpenAlex", "author_openalex_id", "https://openalex.org/authors/"),
    ("ROR", "affiliate_ror", "https://ror.org/"),
)

AWARD_COLUMNS = (
    "award_record_id",
    "year",
    "category",
    "prize",
    "prize_name",
    "award_wikidata_qid",
    "motivation",
    "prize_share",
    "laureate_wikidata_qid",
    "laureate_type",
    "full_name",
    "birth_date",
    "birth_year",
    "birth_city",
    "birth_country",
    "birth_coordinates",
    "citizenship_countries",
    "sex",
    "affiliation_name",
    "affiliation_sub_name",
    "affiliation_wikidata_qid",
    "affiliation_city",
    "affiliation_country",
    "affiliation_coordinates",
    "death_date",
    "death_city",
    "death_country",
    "biographical_note",
    "high_school_subject",
    "orc_id",
    "affiliate_ror",
    "author_openalex_id",
    "institution_openalex_id",
)


class BuildFailure(Exception):
    """The website cannot be built without violating its contract."""


@dataclass(frozen=True, slots=True)
class Language:
    """One immutable, offline catalogue and its locale-owned route vocabulary."""
    code: str
    prefix: str
    segments: Mapping[str, str]
    ui: Mapping[str, str]
    terms: Mapping[str, Mapping[str, str]]
    ranking: Mapping[str, str]
    labels: Mapping[str, str]
    group: str
    decimal: str
    reviewed: frozenset[str] = frozenset()

    def route(self, *components: str) -> str:
        parts = [self.prefix.strip("/")] if self.prefix else []
        parts.extend(component.strip("/") for component in components if component.strip("/"))
        return "/" + "/".join(parts) + "/" if parts else "/"

    def segment(self, key: str) -> str:
        try:
            return self.segments[key]
        except KeyError as error:
            raise BuildFailure(f"language={self.code} segments missing={key}") from error

    def text(self, key: str, /, count: float | None = None, **fields: object) -> str:
        selected_key = key
        if count is not None and key not in self.ui:
            selected_key = f"{key}.{self.plural_form(count)}"
        try:
            value = self.ui[selected_key]
        except KeyError as error:
            raise BuildFailure(f"language={self.code} ui missing={selected_key}") from error
        if count is not None:
            fields["count"] = format_number(count, self)
        if count is None and not fields and selected_key.endswith((".one", ".other")):
            return value
        required = set(_format_fields(value, self.code, selected_key))
        if set(fields) != required:
            raise BuildFailure(f"language={self.code} ui format={selected_key}")
        try:
            return value.format(**fields)
        except (IndexError, KeyError, TypeError, ValueError) as error:
            raise BuildFailure(f"language={self.code} ui format={selected_key}") from error

    def pattern(self, key: str) -> str:
        """Return a validated UI format pattern for inert browser JSON only."""
        try:
            return self.ui[key]
        except KeyError as error:
            raise BuildFailure(f"language={self.code} ui missing={key}") from error

    def plural_form(self, count: float) -> str:
        if self.code == "ja":
            return "other"
        return "one" if (self.code == "fr" and count in (0, 1)) or (self.code != "fr" and count == 1) else "other"

    def term(self, section: str, value: str) -> str:
        try:
            return self.terms[section][value]
        except KeyError as error:
            raise BuildFailure(f"language={self.code} terms.{section} missing={value!r}") from error

    def ranking_blurb(self, qid: str) -> str:
        try:
            return self.ranking[qid]
        except KeyError as error:
            raise BuildFailure(f"language={self.code} ranking missing={qid}") from error

    def entity_label(self, qid: str, recorded: str) -> str:
        if self.code == "en" or not qid:
            return recorded
        return self.labels.get(qid, recorded) or recorded

    def city_label(self, city: str, country: str) -> str:
        return self.text("city.label", city=city, country=self.term("country", country))


@dataclass(frozen=True, slots=True)
class Fact:
    kind: str
    label: str
    value: str
    route: str


@dataclass(frozen=True, slots=True)
class Ranking:
    qid: str
    prize_name: str
    slug: str
    url: str
    score: int
    blurb: str
    reasoning: str
    logo: str = ""


@dataclass(frozen=True, slots=True)
class AwardCard:
    founded: int
    places: tuple[tuple[str, str], ...]    # (city, country); a blank city shows the country alone
    subjects: tuple[tuple[str, str], ...]  # (subject, route), most awarded first
    winners: tuple[tuple[str, str], ...]   # (display name, person route)


@dataclass(frozen=True, slots=True)
class AwardRecord:
    award_record_id: str
    year: str
    category: str
    prize: str
    prize_name: str
    award_wikidata_qid: str
    motivation: str
    prize_share: str
    laureate_wikidata_qid: str
    laureate_type: str
    full_name: str
    birth_date: str
    birth_year: str
    birth_city: str
    birth_country: str
    birth_coordinates: str
    citizenship_countries: str
    sex: str
    affiliation_name: str
    affiliation_sub_name: str
    affiliation_wikidata_qid: str
    affiliation_city: str
    affiliation_country: str
    affiliation_coordinates: str
    death_date: str
    death_city: str
    death_country: str
    biographical_note: str
    high_school_subject: str
    orc_id: str
    affiliate_ror: str
    author_openalex_id: str
    institution_openalex_id: str
    affiliations: tuple[AwardAffiliation, ...] = ()


@dataclass(frozen=True, slots=True)
class AwardAffiliation:
    """One recorded affiliation of one award. `position` orders rows; it does not rank them."""
    position: int
    name: str
    sub_name: str
    city: str
    country: str
    coordinates: str
    wikidata_qid: str


@dataclass(frozen=True, slots=True)
class AwardLink:
    """An award as it appears under one institution, carrying the affiliation row that placed it there."""
    record: AwardRecord
    affiliation: AwardAffiliation
    route: str


@dataclass(frozen=True, slots=True)
class AffiliationProfile:
    qid: str
    logo_url: str
    description: str
    application_url: str
    kind: str

    @property
    def wikidata_url(self) -> str:
        return f"https://www.wikidata.org/wiki/{self.qid}"


@dataclass(frozen=True, slots=True)
class Affiliation:
    """An institution and the constituent units recorded under it. `count` is laureates, not awards, so it is the
    size of the union of the units' members and is never their sum."""
    name: str
    slug: str
    route: str
    count: int
    units: tuple[tuple[str, int], ...]
    awards: tuple[AwardLink, ...]
    subjects: tuple[tuple[str, str], ...]
    profile: AffiliationProfile | None
    openalex_id: str
    ror: str
    qid: str = ""


@dataclass(frozen=True, slots=True)
class Breadcrumb:
    label: str
    route: str | None


@dataclass(frozen=True, slots=True)
class PageJob:
    template: str
    route: str
    title: str
    description: str
    breadcrumbs: tuple[Breadcrumb, ...]
    context: dict[str, Any]
    language: Language | None = None
    key: str = ""


@dataclass(frozen=True, slots=True)
class ShareCard:
    kind: str
    name: str
    rank: int
    award_count: int
    subjects: tuple[str, ...]
    slug: str


@dataclass(frozen=True, slots=True)
class Laureate:
    qid: str
    name: str
    route: str
    awards: tuple[tuple[AwardRecord, str], ...]
    subjects: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class Place:
    name: str
    slug: str
    route: str
    people: tuple[Laureate, ...]
    city: str = ""
    country: str = ""


@dataclass(frozen=True, slots=True)
class RankedAffiliation:
    """An institution ranked inside one country or one subject. `count` is laureates within that slice, never the
    institution's worldwide total, so the rows of a page can be compared with each other."""
    affiliation: Affiliation
    count: int
    place: str
    city: str = ""
    country: str = ""


@dataclass(frozen=True, slots=True)
class AffiliationCountry:
    name: str
    slug: str
    route: str
    members: tuple[RankedAffiliation, ...]
    laureates: int
    cities: int


@dataclass(frozen=True, slots=True)
class Subject:
    name: str
    route: str
    affiliations_route: str
    recent_route: str
    award_count: int
    people: tuple[Laureate, ...]
    affiliations: tuple[RankedAffiliation, ...] = ()


@dataclass(frozen=True, slots=True)
class RecentSubjectAwards:
    start_year: int
    end_year: int
    recipient_count: int
    prize_count: int
    groups: tuple[tuple[str, tuple[tuple[str, tuple[tuple[AwardRecord, str], ...]], ...]], ...]


@dataclass(frozen=True, slots=True)
class PrizeLayout:
    """Every route one prize owns, allocated before any of its pages are built."""
    ranking: Ranking
    route: str
    records: list[AwardRecord]
    routed_categories: bool
    category_slugs: dict[str, str]
    year_routes: dict[tuple[str | None, str], str]
    year_records: dict[tuple[str | None, str], list[AwardRecord]]
    record_routes: dict[str, str]
    prize_year_routes: dict[str, str]


@dataclass(frozen=True, slots=True)
class SitePlan:
    jobs: tuple[PageJob, ...]
    prize_count: int
    category_count: int
    year_count: int
    winner_count: int
    recipient_count: int
    person_count: int
    country_count: int
    subject_count: int
    year_span: str


def slugify(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    ascii_value = normalized.encode("ascii", errors="ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_value).strip("-")
    if not slug:
        raise BuildFailure("derived slug is empty")
    return slug


def _term_route_slug(language: Language, section: str, value: str, canonical: str) -> str:
    """Use canonical ASCII routes for Japanese, whose translated terms are not ASCII slugs."""
    return canonical if language.code == "ja" else slugify(language.term(section, value))


def affiliation_slug(name: str) -> str:
    base = slugify(name)
    if len(base) <= AFFILIATION_SLUG_MAX:
        return base
    digest = hashlib.sha1(name.encode()).hexdigest()[:8]
    return f"{base[: AFFILIATION_SLUG_MAX - 9].rstrip('-')}-{digest}"


def normalize_base_url(value: str) -> str:
    parsed = urlsplit(value)
    allowed_scheme = parsed.scheme == "https" or (parsed.scheme == "http" and parsed.hostname == "localhost")
    if (
        not allowed_scheme
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise BuildFailure("base URL must be credential-free HTTPS without query or fragment")
    path = parsed.path.rstrip("/") + "/"
    return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def validate_official_url(value: str) -> None:
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or parsed.password is not None:
        raise BuildFailure("invalid official URL")


def public_url(base_url: str, route: str) -> str:
    return base_url + route.lstrip("/")


def read_env(path: Path) -> dict[str, str]:
    """Read KEY=VALUE lines from a .env file. A missing file is not an error — every setting it holds is optional."""
    if not path.exists():
        return {}
    settings = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        key, separator, value = stripped.partition("=")
        if separator:
            settings[key.strip()] = value.strip().strip("\"'")
    return settings


def correction_mailto(email: str, page_url: str, record_id: str = "") -> str:
    """Prefilled mailto: for a data correction. Empty when no address is configured, which hides the link entirely."""
    if not email:
        return ""
    subject = f"Correction: {record_id or page_url}"
    record_line = f"Record: {record_id}\n" if record_id else ""
    body = f"Page: {page_url}\n{record_line}\nWhat is wrong:\n\n\nWhere it can be checked:\n\n"
    return f"mailto:{quote(email)}?subject={quote(subject)}&body={quote(body)}"


def wikipedia_search_url(name: str) -> str:
    return f"https://en.wikipedia.org/w/index.php?search={quote_plus(name)}"


def relative_route(source_route: str, target_route: str) -> str:
    source = source_route.strip("/") or "."
    target = target_route.strip("/") or "."
    relative = posixpath.relpath(target, source)
    return "./" if relative == "." else relative + "/"


def _localized_route_target(target: str, route_map: Mapping[str, str]) -> str:
    if not route_map or not target.startswith("/"):
        return target
    try:
        return route_map[target]
    except KeyError as error:
        raise BuildFailure(f"unmapped internal route target={target}") from error


def _text(value: object) -> str:
    return "" if value is None else str(value)


def _nonblank(value: str) -> bool:
    return bool(value.strip())


def _format_fields(value: str, code: str, key: str) -> tuple[str, ...]:
    fields: list[str] = []
    try:
        parsed = string.Formatter().parse(value)
    except ValueError as error:
        raise BuildFailure(f"language={code} ui invalid-placeholder={key}") from error
    for _literal, field, _format, _conversion in parsed:
        if field is None:
            continue
        if not field or any(token in field for token in ".["):
            raise BuildFailure(f"language={code} ui invalid-placeholder={key}")
        fields.append(field)
    if len(fields) != len(set(fields)):
        raise BuildFailure(f"language={code} ui duplicate-placeholder={key}")
    return tuple(sorted(fields))


def format_number(value: float, language: Language | str, digits: int | None = None) -> str:
    """Deterministic locale formatting without process-global locale state."""
    if isinstance(language, str):
        try:
            group, decimal = NUMBER_SEPARATORS[language]
        except KeyError as error:
            raise BuildFailure(f"language={language} number is invalid") from error
    else:
        group, decimal = language.group, language.decimal
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
        raise BuildFailure(f"language={language.code if isinstance(language, Language) else language} number is invalid")
    if digits is not None and (not isinstance(digits, int) or digits < 0):
        raise BuildFailure(f"language={language.code if isinstance(language, Language) else language} number digits are invalid")
    if digits is None and isinstance(value, float):
        if value.is_integer():
            rendered = f"{int(value):,}"
        else:
            rounded = Decimal(str(value)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
            rendered = f"{rounded:,f}".rstrip("0").rstrip(".")
    else:
        rendered = f"{value:,.{digits}f}" if digits is not None else f"{value:,}"
    whole, separator, fraction = rendered.partition(".")
    localized = whole.replace(",", group)
    return localized if not separator else localized + decimal + fraction


def share_image_target(job: PageJob) -> str:
    key = job.key
    if key.startswith(("person:", "people:")):
        target = SHARE_IMAGE_LAUREATES
    elif key == "affiliations" or key.startswith("affiliation:"):
        target = SHARE_IMAGE_INSTITUTIONS
    elif key == "universities" or key == "universities:countries":
        target = SHARE_IMAGE_UNIVERSITIES
    elif key == "map":
        target = SHARE_IMAGE_MAP
    elif key == "nearby":
        target = SHARE_IMAGE_NEARBY
    else:
        card = job.context.get("share_card")
        if card is None:
            target = SHARE_IMAGE_FALLBACK
        else:
            if not isinstance(card, ShareCard):
                raise BuildFailure(f"invalid share card route={job.route}")
            if card.kind != "Prize" or not SLUG.fullmatch(card.slug):
                raise BuildFailure(f"invalid share card route={job.route}")
            target = f"{SHARE_IMAGE_DIRECTORY}/prize-{card.slug}.png"
    return _share_path_for_language(target, job.language)


def _share_path_for_language(target: str, language: Language | None) -> str:
    if language is not None and language.code not in {"en", "ja"}:
        filename = target.rsplit("/", 1)[-1]
        return f"{SHARE_IMAGE_DIRECTORY}/{language.code}/{filename}"
    return target


def _localized_affiliation_name(language: Language, affiliation: Affiliation) -> str:
    return language.entity_label(affiliation.qid, affiliation.name)


def _language_routes(language: Language) -> dict[str, str]:
    return {
        "awards_route": language.route(language.segment("awards")),
        "people_route": language.route(language.segment("people")),
        "countries_route": language.route(language.segment("countries")),
        "cities_route": language.route(language.segment("countries"), language.segment("cities")),
        "cities_per_capita_route": language.route(language.segment("countries"), language.segment("cities-per-capita")),
        "country_affiliations_route": language.route(language.segment("countries"), language.segment("country_affiliations")),
        "affiliations_route": language.route(language.segment("affiliations")),
        "universities_route": language.route(language.segment("universities")),
        "university_countries_route": language.route(language.segment("universities"), language.segment("countries")),
        "subjects_route": language.route(language.segment("subjects")),
        "explorer_route": language.route(language.segment("explorer")),
        "nearby_route": language.route(language.segment("nearby")),
        "map_route": language.route(language.segment("map")),
        "about_route": language.route(language.segment("about")),
    }


def _localized_place_label(language: Language, place: Place | AffiliationCountry) -> str:
    if city := getattr(place, "city", ""):
        return language.city_label(city, getattr(place, "country", ""))
    return language.term("country", place.name)
