#!/usr/bin/env python3
"""Build addon release zips for CI (portable counterpart of addons_xml_generator.py).

Walks each addon directory, applies the same skip lists as the Windows generator
(but keeps the bundled wiki/ docs — they power the in-addon Wiki tab), drops
git-ignored paths, and writes zips/<addon>/<addon>-<version>.zip with the addon
folder as the archive root.

Usage:
  python .github/scripts/build_zips.py                 # both known addons
  python .github/scripts/build_zips.py <addon-dir>...  # explicit targets
"""
from __future__ import annotations

import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

DEFAULT_ADDONS = ("repository.pseudotv", "plugin.video.pseudotv.live")

# Same as addons_xml_generator.py, minus "wiki" (shipped on purpose).
SKIP_DIRS = {
    "tests", "tools", "graphify-out", ".opencode", ".github",
    "__pycache__", ".pytest_cache", ".git", ".idea",
}
SKIP_FILES = {
    "todo.md", "generator.log", "AGENTS.md", "SESSION_BACKUP.md",
    "task_plan.md", "progress.md", "findings.md", "pytest.ini",
    ".gitignore", ".gitattributes", ".project", "TODO_PERFORMANCE.md",
}


def git_ignored(paths: list[str]) -> set[str]:
    """Return the subset of paths git considers ignored (best-effort)."""
    if not paths:
        return set()
    try:
        out = subprocess.run(
            ["git", "check-ignore", "--stdin"],
            input="\n".join(paths),
            capture_output=True,
            text=True,
            check=False,
        ).stdout
    except OSError:
        return set()
    return {line.strip() for line in out.splitlines() if line.strip()}


def collect_files(addon: str) -> list[str]:
    files: list[str] = []
    for root, dirs, names in os.walk(addon):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in names:
            if name.endswith(".zip") or name in SKIP_FILES:
                continue
            files.append(f"{root}/{name}".replace(os.sep, "/"))
    ignored = git_ignored(files)
    return [f for f in files if f not in ignored]


def build(addon: str) -> Path | None:
    addon_xml = Path(addon) / "addon.xml"
    if not addon_xml.is_file():
        print(f"skip {addon}: no addon.xml")
        return None
    version = ET.parse(addon_xml).getroot().get("version") or ""
    if not version:
        print(f"skip {addon}: no version in addon.xml")
        return None

    out = Path("zips") / addon / f"{addon}-{version}.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    files = collect_files(addon)
    if not files:
        print(f"skip {addon}: no files collected")
        return None
    with ZipFile(out, "w", ZIP_DEFLATED) as zf:
        for rel in files:
            zf.write(rel)  # arcname = rel, so zip root is the addon folder
    print(f"built {out} ({len(files)} files)")
    return out


def main() -> int:
    targets = sys.argv[1:] or list(DEFAULT_ADDONS)
    built = [p for t in targets if (p := build(t))]
    if not built:
        print("no zips built")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
