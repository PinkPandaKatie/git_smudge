#!/usr/bin/env python3

import argparse
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
VERSION_PATTERN = re.compile(r'^VERSION = "(\d+\.\d+\.\d+)"$', re.MULTILINE)
CHANGELOG_HEADING = re.compile(r"^\[Version ([^\s]+) \(")
REQUIRED_ASSET_SUFFIXES = (".msi", ".whl", ".tar.gz")


def get_version():
    match = VERSION_PATTERN.search((ROOT / "git_smudge" / "__init__.py").read_text())
    if match is None:
        raise ValueError("Could not read the project version")
    return match.group(1)


def validate_tag(tag):
    version = get_version()
    if tag != f"v{version}":
        raise ValueError(f"Tag {tag} does not match project version {version}")
    return version


def search_forward(lines, idx, func, limit=None):
    end = len(lines) if limit is None else min(idx + limit, len(lines))
    while idx < end:
        line = lines[idx]
        res = func(idx, line)
        if res is not None:
            return idx, res
        idx += 1
    return len(lines), None


def make_release_notes(tag, output):
    version = validate_tag(tag)
    lines = (ROOT / "CHANGELOG.md").read_text().splitlines()
    def match_header(idx, line):
        return match if (match := CHANGELOG_HEADING.match(line)) and match.group(1) == version else None
    start, _ = search_forward(lines, 0, match_header)
    if start >= len(lines):
        raise ValueError(f"No CHANGELOG.md section found for version {version}")

    end, _ = search_forward(lines, start + 1, lambda idx, line: CHANGELOG_HEADING.match(line))


    def match_body_start(idx, line):
        line = line.strip()
        res = line and not re.fullmatch(r"=+", line)
        return res if res else None
    
    body_start, _ = search_forward(lines, start + 1, match_body_start)

    notes = "\n".join(lines[body_start:end]).strip()
    if not notes:
        raise ValueError(f"CHANGELOG.md section for version {version} is empty")

    output.write_text(notes + "\n")


def check_assets(assets_dir):
    assets = [path for path in assets_dir.glob("*") if path.is_file()]
    for suffix in REQUIRED_ASSET_SUFFIXES:
        if not any(path.name.endswith(suffix) for path in assets):
            raise ValueError(f"Missing release asset matching *{suffix}")


def main():
    parser = argparse.ArgumentParser(description="Prepare git-smudge release metadata")
    subparsers = parser.add_subparsers(dest="command", required=True)

    version_parser = subparsers.add_parser("version", help="validate and print a tag version")
    version_parser.add_argument("tag")

    assets_parser = subparsers.add_parser("check-assets", help="check the presence of assets")
    assets_parser.add_argument("assets_dir", type=Path)

    notes_parser = subparsers.add_parser("notes", help="extract release notes from CHANGELOG.md")
    notes_parser.add_argument("tag")
    notes_parser.add_argument("output", type=Path)

    args = parser.parse_args()
    try:
        if args.command == "version":
            print(validate_tag(args.tag))
        elif args.command == "check-assets":
            check_assets(args.assets_dir)
        else:
            make_release_notes(args.tag, args.output)
    except ValueError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
