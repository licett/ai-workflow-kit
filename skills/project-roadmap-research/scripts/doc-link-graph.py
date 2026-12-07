#!/usr/bin/env python3
"""Build a repository markdown link graph across root *.md, docs/, and assessment/."""
import argparse
import json
import os
import re

LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")


def is_local_link(link: str) -> bool:
    if not link:
        return False
    if link.startswith("#") or "://" in link or link.startswith("mailto:"):
        return False
    return True


def normalize_link(base_dir: str, link: str) -> str | None:
    target = link.split("#", 1)[0].strip()
    if not target:
        return None
    if not target.lower().endswith((".md", ".markdown")):
        return None
    return os.path.normpath(os.path.join(base_dir, target))


def collect_md_files(root: str) -> list[str]:
    files: list[str] = []
    for name in sorted(os.listdir(root)):
        fp = os.path.join(root, name)
        if os.path.isfile(fp) and name.lower().endswith((".md", ".markdown")):
            files.append(fp)
    for sub in ("docs", "assessment"):
        sub_root = os.path.join(root, sub)
        if not os.path.isdir(sub_root):
            continue
        for dirpath, _dirs, filenames in os.walk(sub_root):
            for name in sorted(filenames):
                if name.lower().endswith((".md", ".markdown")):
                    files.append(os.path.join(dirpath, name))
    return files


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a repository markdown link graph.")
    parser.add_argument("root", nargs="?", default=".")
    args = parser.parse_args()

    root = os.path.abspath(args.root)
    edges = []

    for file_path in collect_md_files(root):
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                content = f.read()
        except Exception:
            continue
        dirpath = os.path.dirname(file_path)
        for match in LINK_RE.finditer(content):
            link = match.group(1).strip()
            if not is_local_link(link):
                continue
            target = normalize_link(dirpath, link)
            if not target:
                continue
            edges.append(
                {
                    "from": os.path.relpath(file_path, root),
                    "to": os.path.relpath(os.path.abspath(target), root),
                }
            )

    print(json.dumps({"root": root, "edges": edges}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
