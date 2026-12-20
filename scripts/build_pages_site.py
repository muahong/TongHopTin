"""Build the slim GitHub Pages site for the current edition.

GitHub Pages cannot publish the full ``docs/`` folder: it keeps every
historical snapshot, article sidecar and image and is far above the 1 GB
Pages limit. The live reader only needs ``docs/index.html``, the article
sidecars it names and the images it shows. This script lists those files and
copies them into a separate site folder. The repository itself is never
changed; every historical file stays in Git and in the private archive.

Usage in the Pages workflow (sparse, blob-less checkout):

    python scripts/build_pages_site.py list > paths.txt
    git sparse-checkout set --no-cone --stdin < paths.txt
    python scripts/build_pages_site.py copy _site
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"

# Files that are always part of the site when present.
BASE_FILES = ("index.html", "CNAME", ".nojekyll")
# Article bodies are loaded as ``<content>.json`` (``.js`` for file:// and live checks).
CONTENT_RE = re.compile(r'"content"\s*:\s*"(articles/[\w./-]+)"')
CONTENT_SUFFIXES = (".json", ".js")
# Any local reference such as src="images/x.jpg" or "img": "images/x.jpg".
LOCAL_REF_RE = re.compile(r'(?:src|href)\s*=\s*"([\w./-]+)"|"img"\s*:\s*"([\w./-]+)"')


def safe_relative(path: str) -> str | None:
    """Return a normalized docs-relative path, or None if it leaves docs/."""
    parts = [p for p in path.strip().split("/") if p and p != "."]
    if not parts or ".." in parts:
        return None
    return "/".join(parts)


def required_files(index_html: str) -> list[str]:
    """Return the docs-relative files the edition in ``index_html`` needs."""
    wanted: set[str] = set(BASE_FILES)
    for content in CONTENT_RE.findall(index_html):
        rel = safe_relative(content)
        if rel:
            wanted.update(rel + suffix for suffix in CONTENT_SUFFIXES)
    for match in LOCAL_REF_RE.finditer(index_html):
        rel = safe_relative(match.group(1) or match.group(2))
        # Only assets; page links to sources are absolute and skipped above.
        if rel and "." in rel.rsplit("/", 1)[-1] and not rel.endswith(".html"):
            wanted.add(rel)
    return sorted(wanted)


def sparse_patterns(files: list[str]) -> list[str]:
    """Non-cone sparse-checkout patterns: this script plus each needed file."""
    patterns = ["/scripts/build_pages_site.py"]
    patterns += ["/docs/" + glob_escape(f) for f in files]
    return patterns


def glob_escape(path: str) -> str:
    return re.sub(r"([*?\[\]\\!])", r"\\\1", path)


def copy_site(docs: Path, out: Path, files: list[str]) -> tuple[int, list[str]]:
    """Copy ``files`` from ``docs`` into ``out``. Returns (bytes, missing)."""
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    total, missing = 0, []
    for rel in files:
        src = docs / rel
        if not src.is_file():
            missing.append(rel)
            continue
        dest = out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        total += src.stat().st_size
    return total, missing


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="print sparse-checkout patterns for the site")
    copy = sub.add_parser("copy", help="copy the site into OUT")
    copy.add_argument("out", type=Path)
    parser.add_argument("--docs", type=Path, default=DOCS)
    args = parser.parse_args(argv)

    index = args.docs / "index.html"
    files = required_files(index.read_text(encoding="utf-8"))
    if args.command == "list":
        sys.stdout.write("\n".join(sparse_patterns(files)) + "\n")
        return 0

    total, missing = copy_site(args.docs, args.out, files)
    optional = set(BASE_FILES) - {"index.html"}
    # A missing hero image falls back to a placeholder in the reader; a missing
    # article body or index breaks the site, so those fail the build.
    fatal = [m for m in missing if m not in optional and not m.startswith("images/")]
    for rel in missing:
        print(("ERROR missing " if rel in fatal else "warning: missing ") + rel, file=sys.stderr)
    print(f"Site: {len(files) - len(missing)} files, {total / 1e6:.1f} MB -> {args.out}")
    return 1 if fatal else 0


if __name__ == "__main__":
    sys.exit(main())
