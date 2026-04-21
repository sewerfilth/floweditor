from __future__ import annotations

import shutil
import sys
from pathlib import Path


def collect_dist(repo: Path, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    # Collect any dist/ outputs produced by PyInstaller under project root
    for d in repo.glob("dist*/**"):
        # copy files, skip intermediate build folders
        if d.is_file():
            rel = d.relative_to(repo)
            target = out / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(d, target)

    # Copy license files into a licenses/ folder for easy discovery
    lic_out = out / "licenses"
    lic_out.mkdir(parents=True, exist_ok=True)
    for fname in ("LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.txt", "THIRD_PARTY_NOTICES"):
        p = repo / fname
        if p.exists() and p.is_file():
            shutil.copy2(p, lic_out / p.name)


def main(argv: list[str] | None = None) -> int:
    repo = Path(__file__).resolve().parents[2]
    out = repo / "dist_upload"
    collect_dist(repo, out)
    print("Collected artifacts into:", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
