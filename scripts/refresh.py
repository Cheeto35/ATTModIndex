"""Updates every listed mod's latest release.

Usage: python scripts/refresh.py [--local FILE] [--no-push]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import github as gh  # noqa: E402
import indexlib as il  # noqa: E402
import scan  # noqa: E402


def refresh(mods, download=None):
    download = download or gh.download
    out = []
    for entry in mods:
        try:
            info = gh.repo_info(entry["repo"])
            release = gh.latest_release(entry["repo"]) if info else None
        except Exception as e:  # GitHub hiccup: leave this entry as it was
            print(f"skip {entry.get('id')}: {e}")
            out.append(entry)
            continue
        out.append(check(il.refresh_entry(entry, release, repo_exists=info is not None), entry, download))
    return out


def check(new, old, download):
    """The automatic safety check, for releases that changed since the last one (or were never checked)."""
    if new.get("unavailable"):
        return new
    scan.carry_hashes(new, old)
    if scan.needs_scan(new):
        try:
            scan.scan_entry(new, lambda url: download(url, scan.MAX_SCAN + 1))
            print(f"checked {new['id']} {new['latest'].get('tag')}: "
                  f"{len(new['scan']['warnings'])} warnings, {len(new['scan']['notes'])} notes")
        except Exception as e:  # try again next hour
            print(f"couldn't check {new.get('id')}: {e}")
    return new


def main():
    args = sys.argv[1:]
    path = args[args.index("--local") + 1] if "--local" in args else "mods.json"
    gh.save_mods(refresh(gh.load_mods(path)), path)
    if "--local" not in args and "--no-push" not in args:
        gh.commit_and_push("Refresh latest releases", path)


if __name__ == "__main__":
    main()
