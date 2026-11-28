"""Runs on a new or edited submission issue: checks it and adds the mod to mods.json.

The person who added a mod, or the owner of its repo, can submit it again to update its listing."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import github as gh  # noqa: E402
import images  # noqa: E402
import indexlib as il  # noqa: E402
import scan  # noqa: E402

OK = "Listed! It will show up in Mod Manager within a few minutes."
UPDATED = "Updated! The new details show up in Mod Manager within a few minutes."


def check(fields, mods, submitter=None, admin=None):
    """Returns (entry, None) or (None, reason). An owner re-submitting a listed mod gets the updated entry."""
    repo = il.parse_repo(fields.get("repo", ""))
    if not repo:
        return None, il.BAD_LINK
    info = gh.repo_info(repo)
    if not info:
        return None, il.BAD_LINK
    fields = dict(fields, repo=info["full_name"])
    release = gh.latest_release(info["full_name"])
    if release:
        assets = il.latest_block(release)["assets"]
        if assets and not any(a["name"].lower().endswith(".dll") for a in assets):
            if not il.zip_has_dll(gh.download(assets[0]["url"])):
                return None, il.NO_FILES
    listed = next((m for m in mods if m.get("id") == info["full_name"].lower()), None)
    mine = listed is not None and (submitter or "").lower() in il.owners(listed, admin)
    existing = {m["id"] for m in mods if not (mine and m is listed)}
    entry, reason = il.validate_submission(fields, existing, release, submitter=submitter)
    if reason == il.LISTED and listed is not None:
        reason = il.NOT_YOURS_EDIT.format(who=il._owner_names(listed), name=listed.get("name", listed["id"]))
    if entry and mine:
        entry = il.update_listing(listed, entry)
    return entry, reason


def apply_image(entry, text, download, root="."):
    """The Image field: empty keeps the current picture, "none" removes it, a picture or link replaces it.
    Returns (entry, note for the comment or None, picture file that's no longer used or None)."""
    old = entry.get("image")
    if not (text or "").strip():
        return entry, None, None
    if images.wants_removal(text):
        entry.pop("image", None)
        return entry, None, old
    try:
        rel = images.save(entry["id"], images.fetch(text, download), root)
    except images.ImageError as e:
        return entry, f"The picture wasn't used: {e}.", None
    entry["image"] = rel
    return entry, None, old if old != rel else None


def safety_check(entry, old, download):
    """Runs the automatic check when the release changed. Returns a note if it couldn't run."""
    scan.carry_hashes(entry, old)
    if not scan.needs_scan(entry):
        return None
    try:
        scan.scan_entry(entry, lambda url: download(url, scan.MAX_SCAN + 1))
    except Exception as e:
        print(f"safety check failed for {entry['id']}: {e}")
        if old and old.get("scan"):
            entry["scan"] = old["scan"]
        return "The automatic safety check couldn't download the files; it runs again within an hour."
    return None


def main():
    with open(os.environ["GITHUB_EVENT_PATH"], "r", encoding="utf-8") as f:
        issue = json.load(f)["issue"]
    number = issue["number"]
    submitter = (issue.get("user") or {}).get("login")
    repo = os.environ["GITHUB_REPOSITORY"]
    mods = gh.load_mods()
    fields = il.parse_issue_form(issue.get("body") or "")
    entry, reason = check(fields, mods, submitter, admin=repo.split("/")[0])
    if reason:
        gh.call("POST", f"/repos/{repo}/issues/{number}/comments",
                {"body": f"Couldn't list this mod: {reason} Edit the issue to try again."})
        return
    old = next((m for m in mods if m.get("id") == entry["id"]), None)
    entry, image_note, unused = apply_image(entry, fields.get("image"), gh.download)
    check_note = safety_check(entry, old, gh.download)
    if unused and not any(m.get("image") == unused for m in mods if m.get("id") != entry["id"]):
        images.delete(unused)
    gh.save_mods(il.add_entry(mods, entry))
    # No "closes #N" here: GitHub would close the issue itself and the close below would fail.
    gh.commit_and_push(f"{'Update' if old else 'Add'} {entry['name']} ({entry['repo']}) (#{number})")
    parts = [UPDATED if old else OK, check_note or scan.report(entry), image_note]
    gh.call("POST", f"/repos/{repo}/issues/{number}/comments", {"body": "\n\n".join(p for p in parts if p)})
    gh.close_issue(repo, number)


def has_image():
    """True when the submission's Image field has a picture or link (so the workflow installs Pillow)."""
    with open(os.environ["GITHUB_EVENT_PATH"], "r", encoding="utf-8") as f:
        body = json.load(f)["issue"].get("body") or ""
    text = il.parse_issue_form(body).get("image") or ""
    return bool(text.strip()) and not images.wants_removal(text)


if __name__ == "__main__":
    if "--has-image" in sys.argv:
        sys.exit(0 if has_image() else 1)
    main()
