# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "jinja2==3.1.6",
#     "pillow==11.3.0",
# ]
# ///
# SPDX-License-Identifier: GPL-2.0-or-later
"""Build the static awards website from awards.sqlite3."""


from __future__ import annotations

import argparse
import datetime
import shutil
import signal
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from website.data import (
    award_affiliation_country_counts,
    explorer_json,
    explorer_payload,
    load_gdp_per_capita,
    map_json,
    map_payload,
    nearby_payload,
    parse_map_points,
    person_routes,
    plan_awards_gdp_comparison,
    plan_city_awards_per_capita,
    plan_city_places,
    plan_income_adjusted_award_rankings,
    plan_people,
    plan_per_capita_places,
    read_database,
)
from website.emit import (
    _alternates,
    _environment,
    _localized_affiliation_country,
    _localized_schema,
    _make_world_readable,
    _render_job,
    _route_maps,
    _structured_data,
    page_lastmods,
    render_error_page,
    write_blog,
    write_calendar,
    write_country_redirects,
    write_dataset_csv,
    write_llms_txt,
    write_robots,
    write_share_images,
    write_sitemaps,
)
from website.locales import (
    _localized_route,
    create_multilingual_site_plan,
    load_languages,
    localized_map_payload,
    localized_nearby_payload,
)
from website.models import (
    AWARD_COLUMNS,
    DATASET_DIR,
    EXPLORER_ROUTE,
    HOMEPAGE_AWARD_YEAR_FROM,
    HOMEPAGE_AWARD_YEAR_TO,
    LANGUAGE_CODES,
    MAP_ROUTE,
    SCRIPT_DIR,
    SUBJECTS,
    Affiliation,
    AffiliationCountry,
    AwardAffiliation,
    AwardRecord,
    Breadcrumb,
    BuildFailure,
    Language,
    Laureate,
    PageJob,
    Place,
    RankedAffiliation,
    Ranking,
    ShareCard,
    SitePlan,
    _localized_route_target,
    format_number,
    normalize_base_url,
    public_url,
    read_env,
    share_image_target,
    slugify,
    wikipedia_search_url,
)
from website.pages import _laureate_schema, create_site_plan

__all__ = [
    "AWARD_COLUMNS",
    "EXPLORER_ROUTE",
    "HOMEPAGE_AWARD_YEAR_FROM",
    "HOMEPAGE_AWARD_YEAR_TO",
    "LANGUAGE_CODES",
    "MAP_ROUTE",
    "SUBJECTS",
    "Affiliation",
    "AffiliationCountry",
    "AwardAffiliation",
    "AwardRecord",
    "Breadcrumb",
    "BuildFailure",
    "Language",
    "Laureate",
    "PageJob",
    "Place",
    "RankedAffiliation",
    "Ranking",
    "ShareCard",
    "SitePlan",
    "_install_termination_handlers",
    "_laureate_schema",
    "_localized_affiliation_country",
    "_localized_route",
    "_localized_route_target",
    "_localized_schema",
    "_make_world_readable",
    "_promote",
    "_restore_signal_handlers",
    "_structured_data",
    "_sweep_stale_staging",
    "award_affiliation_country_counts",
    "build_home_page",
    "build_site",
    "create_site_plan",
    "explorer_json",
    "explorer_payload",
    "format_number",
    "load_gdp_per_capita",
    "load_languages",
    "localized_map_payload",
    "localized_nearby_payload",
    "main",
    "map_json",
    "map_payload",
    "nearby_payload",
    "normalize_base_url",
    "page_lastmods",
    "parse_args",
    "parse_map_points",
    "person_routes",
    "plan_awards_gdp_comparison",
    "plan_city_awards_per_capita",
    "plan_city_places",
    "plan_income_adjusted_award_rankings",
    "plan_people",
    "plan_per_capita_places",
    "public_url",
    "share_image_target",
    "slugify",
    "wikipedia_search_url",
    "write_blog",
    "write_sitemaps",
]


def _promote(staging: Path, dist: Path) -> None:
    if dist.exists():
        shutil.rmtree(dist)
    staging.rename(dist)


def _sweep_stale_staging(website_dir: Path) -> None:
    for stale in website_dir.glob(".dist-staging-*"):
        if stale.is_dir():
            shutil.rmtree(stale)


def _install_termination_handlers() -> list[tuple[int, Any]]:
    if threading.current_thread() is not threading.main_thread():
        return []
    previous: list[tuple[int, Any]] = []

    def handle_signal(signum: int, _frame: Any) -> None:
        raise SystemExit(128 + signum)

    for signum in (signal.SIGTERM, signal.SIGHUP):
        previous.append((signum, signal.getsignal(signum)))
        signal.signal(signum, handle_signal)
    return previous


def _restore_signal_handlers(previous: list[tuple[int, Any]]) -> None:
    for signum, handler in previous:
        signal.signal(signum, handler)


def build_site(
    database: Path,
    base_url: str,
    website_dir: Path = SCRIPT_DIR,
    en_only: bool = False,
    progress: bool = False,
) -> SitePlan:
    normalized_base_url = normalize_base_url(base_url)
    corrections_email = read_env(website_dir.parent / ".env").get("CORRECTIONS_EMAIL", "")
    print(f"website build config corrections_email={corrections_email or '(unset)'}")
    rankings, profiles, records = read_database(database)
    generated = datetime.datetime.fromtimestamp(database.stat().st_mtime, tz=datetime.UTC).date().isoformat()
    language_codes = ("en",) if en_only else LANGUAGE_CODES
    languages = load_languages(rankings, records, website_dir / "i18n", language_codes)
    plan = create_multilingual_site_plan(rankings, records, normalized_base_url, generated, languages, profiles)
    route_maps = _route_maps(plan)
    alternate_maps = {job.key: {} for job in plan.jobs} if en_only else _alternates(plan)
    environment = _environment(website_dir)
    _sweep_stale_staging(website_dir)
    previous_handlers = _install_termination_handlers()
    staging = Path(tempfile.mkdtemp(prefix=".dist-staging-", dir=website_dir))
    staging.chmod(0o2775)
    dist = website_dir / "dist"
    show_progress = progress and sys.stderr.isatty()
    try:
        shutil.copytree(website_dir / "static", staging / "static")
        shutil.copyfile(website_dir / "static" / "favicon.svg", staging / "favicon.svg")
        write_share_images(staging, normalized_base_url, plan.jobs)
        total_jobs = len(plan.jobs)
        with ThreadPoolExecutor(max_workers=8) as executor:
            rendered = executor.map(
                lambda job: _render_job(
                    environment,
                    staging,
                    normalized_base_url,
                    corrections_email,
                    job,
                    route_maps[job.language.code],
                    alternate_maps[job.key],
                ),
                plan.jobs,
            )
            for completed, _ in enumerate(rendered, 1):
                if show_progress and (completed % 100 == 0 or completed == total_jobs):
                    percent = completed * 100 // total_jobs if total_jobs else 100
                    print(f"\rbuilding {percent:3d}%  {completed:5d}/{total_jobs:<5d} pages", end="", file=sys.stderr, flush=True)
        if show_progress:
            print("\r\033[K", end="", file=sys.stderr, flush=True)
        write_country_redirects(environment, staging, normalized_base_url, plan.jobs)
        calendar_routes = write_calendar(staging, website_dir, normalized_base_url)
        blog_routes = write_blog(staging, website_dir, {job.route for job in plan.jobs}, normalized_base_url)
        sitemap_routes = [*(job.route for job in plan.jobs), *calendar_routes, *blog_routes]
        today = datetime.datetime.now(tz=datetime.UTC).date().isoformat()
        write_sitemaps(staging, page_lastmods(staging, dist, sitemap_routes, normalized_base_url, today), normalized_base_url)
        write_robots(staging, normalized_base_url)
        write_dataset_csv(staging, records)
        for language in languages:
            write_llms_txt(staging, normalized_base_url, plan, rankings, language)
        render_error_page(environment, staging, normalized_base_url, languages[0])
        _make_world_readable(staging)
        _promote(staging, dist)
    finally:
        if show_progress:
            print("\r\033[K", end="", file=sys.stderr, flush=True)
        if staging.exists():
            shutil.rmtree(staging)
        _restore_signal_handlers(previous_handlers)
    return plan


def build_home_page(database: Path, base_url: str, website_dir: Path = SCRIPT_DIR) -> None:
    """Update the homepage in an existing site build without rewriting every generated file."""
    normalized_base_url = normalize_base_url(base_url)
    output = website_dir / "dist"
    if not output.is_dir():
        raise BuildFailure("website/dist is missing; run a full website build first")
    corrections_email = read_env(website_dir.parent / ".env").get("CORRECTIONS_EMAIL", "")
    rankings, profiles, records = read_database(database)
    generated = datetime.datetime.fromtimestamp(database.stat().st_mtime, tz=datetime.UTC).date().isoformat()
    languages = load_languages(rankings, records, website_dir / "i18n")
    plan = create_multilingual_site_plan(rankings, records, normalized_base_url, generated, languages, profiles)
    route_maps = _route_maps(plan)
    alternate_maps = _alternates(plan)
    home = next(job for job in plan.jobs if job.key == "home" and job.language and job.language.code == "en")
    home_alternates = alternate_maps["home"] if all((output / code).is_dir() for code in LANGUAGE_CODES[1:]) else {}
    _render_job(
        _environment(website_dir),
        output,
        normalized_base_url,
        corrections_email,
        home,
        route_maps["en"],
        home_alternates,
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--database", type=Path, default=DATASET_DIR / "awards.sqlite3")
    parser.add_argument("--progress", action="store_true", help="show render progress on stderr when attached to a TTY")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--home-only", action="store_true", help="update website/dist/index.html only")
    mode.add_argument("--en-only", action="store_true", help="build the complete English site only")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    print(f"website build started_at={datetime.datetime.now(tz=datetime.UTC).isoformat()}", flush=True)
    try:
        if args.home_only:
            build_home_page(args.database.resolve(), args.base_url)
            print("website home page complete")
            return 0
        plan = build_site(args.database.resolve(), args.base_url, en_only=args.en_only, progress=args.progress)
        print(
            "website build complete "
            f"prizes={plan.prize_count} categories={plan.category_count} year_pages={plan.year_count} "
            f"winner_pages={plan.winner_count} people={plan.person_count} countries={plan.country_count} subjects={plan.subject_count} "
            f"recipients={plan.recipient_count} "
            f"sitemap_urls={len(plan.jobs)} generated_pages={len(plan.jobs)}"
        )
        return 0
    except Exception as error:  # noqa: BLE001 - every worker failure must map to exit status 1.
        print(f"website build failed: {error}", file=sys.stderr)
        return 1
    finally:
        print(f"website build finished_at={datetime.datetime.now(tz=datetime.UTC).isoformat()}", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
