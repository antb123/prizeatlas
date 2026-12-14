#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""add_winner.py — add one prize winner to awards.sqlite3 from Wikidata and OpenAlex.

    uv run scripts/add_winner.py "Frank Jülicher" max_planck_medal 2027 --share 1/1 --motivation "In recognition of …"

Exit 0: the row is in awards.sqlite3 and committed (not pushed). Exit 1: one 'add_winner fail' line, the database unchanged.
Only awards.sqlite3 changes. A field the sources do not have stays blank and is listed in blank=.
The person is found by exact name on Wikidata; two or more people with that name fail, rerun with --qid.
Institutions are the person's current employers (P108 with no end date); a unit whose parent is already in the data is recorded
as the parent, with the unit as sub-name. The home page build runs against the new database before it replaces the old one.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

DATASETS = Path(__file__).resolve().parents[1]
DATABASE = DATASETS / "awards.sqlite3"
USER_AGENT = "prizeatlas-data-curation/1.0 (https://prizeatlas.org/)"
SEX = {"Q6581097": "Male", "Q6581072": "Female"}
COUNTRY = {"People's Republic of China": "China"}       # Wikidata label -> the spelling the data uses
REPORTED = ("birth_date", "birth_city", "birth_country", "sex", "orc_id", "author_openalex_id",
            "affiliation_name", "affiliation_coordinates", "affiliate_ror", "institution_openalex_id")


class Fail(Exception):
    pass


def get_json(url: str) -> dict | None:
    """JSON from a URL; None when the server says 404."""
    try:
        with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=30) as response:
            return json.load(response)
    except HTTPError as error:
        if error.code == 404:
            return None
        raise


def entity(qid: str) -> dict:
    query = urlencode({"action": "wbgetentities", "ids": qid, "props": "labels|claims|sitelinks", "languages": "en", "sitefilter": "enwiki", "format": "json"})
    return get_json(f"https://www.wikidata.org/w/api.php?{query}")["entities"][qid]


def label(item: dict) -> str:
    return item.get("labels", {}).get("en", {}).get("value", "")


def values(item: dict, prop: str) -> list:
    """Current values of a claim: preferred rank if any, else every claim with no end time (P582)."""
    claims = [c for c in item.get("claims", {}).get(prop, []) if c["rank"] != "deprecated" and "datavalue" in c["mainsnak"]]
    preferred = [c for c in claims if c["rank"] == "preferred"]
    current = preferred or [c for c in claims if "P582" not in c.get("qualifiers", {})]
    return [c["mainsnak"]["datavalue"]["value"] for c in current]


def ids(item: dict, prop: str) -> list[str]:
    return [value["id"] for value in values(item, prop)]


def first(item: dict, prop: str) -> str:
    found = values(item, prop)
    return found[0] if found else ""


def first_id(item: dict, prop: str) -> str:
    found = ids(item, prop)
    return found[0] if found else ""


def date(item: dict, prop: str) -> str:
    """A Wikidata time at its stated precision: YYYY-MM-DD, YYYY-MM or YYYY."""
    found = values(item, prop)
    if not found:
        return ""
    time, precision = found[0]["time"].lstrip("+").split("T")[0], found[0]["precision"]
    if precision >= 11:
        return time
    if precision == 10:
        return time[:7]
    return time[:4]


def point(item: dict) -> str:
    found = values(item, "P625")
    return f"{found[0]['longitude']:.4f},{found[0]['latitude']:.4f}" if found else ""


def country(qid: str) -> str:
    name = label(entity(qid))
    return COUNTRY.get(name, name)


def place(prop: str, person: dict) -> tuple[str, str, str]:
    """(city, country, coordinates) of a person's place claim. A place that is itself a country gives no city."""
    places = ids(person, prop)
    if not places:
        return "", "", ""
    item = entity(places[0])
    countries = ids(item, "P17")
    if not countries:
        return "", "", ""
    if countries[0] == places[0]:
        return "", country(places[0]), ""
    return label(item), country(countries[0]), point(item)


def find_person(name: str) -> str:
    query = urlencode({"action": "wbsearchentities", "search": name, "language": "en", "type": "item", "limit": 10, "format": "json"})
    hits = get_json(f"https://www.wikidata.org/w/api.php?{query}")["search"]
    named = [hit["id"] for hit in hits if hit.get("match", {}).get("text", "").casefold() == name.casefold()]
    people = [qid for qid in dict.fromkeys(named) if "Q5" in ids(entity(qid), "P31")]
    if len(people) != 1:
        raise Fail(f"step=qid reason={len(people)} people named {name!r} on Wikidata {','.join(people)} (rerun with --qid)")
    return people[0]


def author_openalex(orcid: str) -> str:
    """The OpenAlex profile with the most works for an ORCID; one ORCID can map to several fragments."""
    if not orcid:
        return ""
    found = get_json(f"https://api.openalex.org/authors?filter=orcid:{orcid}&select=id,works_count")["results"]
    if not found:
        return ""
    return max(found, key=lambda author: author["works_count"])["id"].removeprefix("https://openalex.org/")


def institution_openalex(ror: str) -> str:
    found = get_json(f"https://api.openalex.org/institutions/ror:{ror}") if ror else None
    return found["id"].removeprefix("https://openalex.org/") if found else ""


def affiliation(qid: str, known: dict[str, str]) -> dict[str, str]:
    """One employer as affiliation columns. City is kept only with coordinates: the build refuses a city without a point."""
    unit = entity(qid)
    parents = [parent for parent in ids(unit, "P749") if parent in known]
    top_qid = parents[0] if parents else qid
    top = entity(top_qid) if parents else unit
    coordinates = point(unit)
    located = ids(unit, "P131")
    countries = ids(unit, "P17")
    return {
        "affiliation_name": known.get(top_qid) or top.get("sitelinks", {}).get("enwiki", {}).get("title") or label(top),
        "affiliation_sub_name": label(unit) if parents else "",
        "affiliation_city": label(entity(located[0])) if located and coordinates else "",
        "affiliation_country": country(countries[0]) if countries else "",
        "affiliation_coordinates": coordinates,
        "affiliation_wikidata_qid": top_qid,
        "affiliate_ror": first(top, "P6782"),
    }


def research(db: sqlite3.Connection, args: argparse.Namespace) -> tuple[dict[str, str], list[dict[str, str]]]:
    """The new awards row and its second and later affiliations. Reads the database, writes nothing."""
    latest = db.execute("SELECT * FROM awards WHERE award_record_id GLOB ? AND COALESCE(category, '') = ? ORDER BY award_record_id DESC LIMIT 1",
                        (f"{args.prefix}-*", args.category)).fetchone()
    if latest is None:
        raise Fail(f"step=prize reason=no rows for prefix={args.prefix} category={args.category!r}")
    qid = args.qid or find_person(args.name)
    duplicate = db.execute("SELECT award_record_id FROM awards WHERE prize_name = ? AND year = ? AND (laureate_wikidata_qid = ? OR full_name = ?)",
                           (latest["prize_name"], args.year, qid, args.name)).fetchone()
    if duplicate:
        raise Fail(f"step=insert reason=already in database record={duplicate[0]}")
    last = db.execute("SELECT max(award_record_id) FROM awards WHERE award_record_id GLOB ?", (f"{args.prefix}-*",)).fetchone()[0]
    same_person = db.execute("SELECT full_name FROM awards WHERE laureate_wikidata_qid = ? LIMIT 1", (qid,)).fetchone()
    known = dict(db.execute("SELECT affiliation_wikidata_qid, affiliation_name FROM awards WHERE COALESCE(affiliation_wikidata_qid, '') <> ''"
                            " UNION SELECT affiliation_wikidata_qid, affiliation_name FROM award_extra_affiliations WHERE affiliation_wikidata_qid <> ''"))

    person = entity(qid)
    born = date(person, "P569")
    birth_city, birth_country, birth_coordinates = place("P19", person)
    death_city, death_country, _ = place("P20", person)
    orcid = first(person, "P496")
    employers = [affiliation(employer, known) for employer in ids(person, "P108")]
    row = {
        "award_record_id": f"{args.prefix}-{int(last.rsplit('-', 1)[1]) + 1:06d}",
        "year": args.year,
        "category": args.category,
        "prize": latest["prize"].replace(latest["year"], args.year),
        "prize_name": latest["prize_name"],
        "award_wikidata_qid": latest["award_wikidata_qid"],
        "motivation": args.motivation,
        "prize_share": args.share,
        "laureate_wikidata_qid": qid,
        "laureate_type": "Individual",
        "full_name": same_person[0] if same_person else args.name,
        "birth_date": born,
        "birth_year": born[:4],
        "birth_city": birth_city,
        "birth_country": birth_country,
        "birth_coordinates": birth_coordinates,
        "citizenship_countries": "; ".join(country(state) for state in ids(person, "P27")),
        "sex": SEX.get(first_id(person, "P21"), ""),
        "death_date": date(person, "P570"),
        "death_city": death_city,
        "death_country": death_country,
        "high_school_subject": latest["high_school_subject"] or "",
        "orc_id": orcid,
        "author_openalex_id": author_openalex(orcid),
    }
    if employers:
        row |= employers[0] | {"institution_openalex_id": institution_openalex(employers[0]["affiliate_ror"])}
    extras = [{key: value for key, value in employer.items() if key != "affiliate_ror"} for employer in employers[1:]]
    return row, extras


def write(db: sqlite3.Connection, row: dict[str, str], extras: list[dict[str, str]]) -> None:
    columns = [column for _, column, *_ in db.execute("PRAGMA table_info(awards)")]
    db.execute(f"INSERT INTO awards ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})", [row.get(column, "") for column in columns])
    for position, extra in enumerate(extras, start=2):
        db.execute(f"INSERT INTO award_extra_affiliations (award_record_id, position, {', '.join(extra)}) VALUES (?, ?, {', '.join('?' * len(extra))})",
                   [row["award_record_id"], position, *extra.values()])


def run(command: list[str], step: str) -> str:
    done = subprocess.run(command, check=False, cwd=DATASETS, capture_output=True, text=True)
    if done.returncode != 0:
        lines = (done.stderr or done.stdout).strip().splitlines() or ["no output"]
        raise Fail(f"step={step} reason={lines[-1]}")
    return done.stdout.strip()


def add(args: argparse.Namespace) -> tuple[dict[str, str], str]:
    db = sqlite3.connect(f"{DATABASE.as_uri()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    row, extras = research(db, args)
    db.close()

    work = DATABASE.with_name(DATABASE.name + ".work")
    shutil.copyfile(DATABASE, work)
    try:
        db = sqlite3.connect(work)
        with db:
            write(db, row, extras)
        db.close()
        run(["uv", "run", "website/build.py", "--base-url", "https://example.org/awards/", "--database", str(work), "--home-only"], "build")
        os.replace(work, DATABASE)
    finally:
        work.unlink(missing_ok=True)

    message = f"Add {args.year} {row['prize_name']} winner {row['full_name']}\n\n{row['award_record_id']} {row['laureate_wikidata_qid']}"
    run(["git", "commit", "--quiet", "-m", message, "--", DATABASE.name], "commit")
    return row, run(["git", "rev-parse", "--short", "HEAD"], "commit")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("name", help="the winner's name as the prize source prints it")
    parser.add_argument("prefix", help="award_record_id prefix of the prize, e.g. max_planck_medal, nobel, wolf_prize")
    parser.add_argument("year", help="award year as the prize family writes it, e.g. 2027")
    parser.add_argument("--category", default="", help="formal category where the prize has one, e.g. Physics")
    parser.add_argument("--motivation", default="", help="citation from the prize source")
    parser.add_argument("--share", default="", help="prize share from the prize source, e.g. 1/2")
    parser.add_argument("--qid", default="", help="the winner's Wikidata QID, when the name matches more than one person")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        row, commit = add(args)
    except Fail as error:
        print(f"add_winner fail name={args.name!r} {error}", file=sys.stderr)
        return 1
    except Exception as error:  # noqa: BLE001 - the contract is exit 1 with one line, whatever broke.
        print(f"add_winner fail name={args.name!r} step=error reason={type(error).__name__}: {error}", file=sys.stderr)
        return 1
    blank = [field for field in REPORTED if not row.get(field)]
    print(f"add_winner ok record={row['award_record_id']} qid={row['laureate_wikidata_qid']} commit={commit} blank={','.join(blank) or '-'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
