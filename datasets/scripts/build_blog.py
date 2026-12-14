#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Lint website/blog/posts/*.html (and verify byte budgets) without running a full site build.

    uv run scripts/build_blog.py --check
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from website.blog_render import BlogLintError, build_pages

BLOG_DIR = Path(__file__).resolve().parent.parent / "website" / "blog"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="lint every post without writing output (default)")
    parser.parse_args(argv)
    try:
        posts, _pages = build_pages(BLOG_DIR / "posts")
    except BlogLintError as error:
        raise SystemExit(str(error)) from None
    print(f"blog check ok posts={len(posts)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
