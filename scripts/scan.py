"""The automatic safety check: looks inside each listed mod's files for things malware does.

It reads the DLL's references (which code it calls, which Windows functions it imports, which text it
contains) without running anything. Findings are "warnings" (things harmful mods do) or "notes" (normal
for some mods, worth knowing). Nothing is blocked: Mod Manager shows the findings before installing.

No automatic check can prove a mod is safe; this one catches the common, obvious tricks.
"""
import datetime
import hashlib
import io
import re
import unicodedata
import zipfile

import dotnet

SCAN_VERSION = 1
MAX_SCAN = 200 * 1024 * 1024  # bigger files aren't checked (and say so)
PROGRAM_EXTS = (".exe", ".bat", ".cmd", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".scr", ".msi", ".com",
                ".hta", ".lnk", ".reg")

WARNING, NOTE = "warning", "note"

# (level, text, members) — members are (type, method) pairs; "*" matches every method of the type.
MEMBER_RULES = [
    (WARNING, "Can start other programs on your PC",
     {("System.Diagnostics.Process", "Start"), ("System.Diagnostics.ProcessStartInfo", ".ctor")}),
    (WARNING, "Can read or change the Windows registry",
     {("Microsoft.Win32.Registry", "*"), ("Microsoft.Win32.RegistryKey", "*")}),
    (NOTE, "Can delete files or folders",
     {("System.IO.File", "Delete"), ("System.IO.Directory", "Delete"), ("System.IO.FileInfo", "Delete"),
      ("System.IO.DirectoryInfo", "Delete")}),
    (NOTE, "Loads other DLL files", {("System.Reflection.Assembly", "LoadFrom"),
                                     ("System.Reflection.Assembly", "LoadFile"),
                                     ("System.Reflection.Assembly", "UnsafeLoadFrom")}),
    (NOTE, "Can open web pages in your browser", {("UnityEngine.Application", "OpenURL")}),
]
LOAD_BYTES = {("System.Reflection.Assembly", "Load"), ("System.AppDomain", "Load")}
LOAD_BYTES_TEXT = "Loads extra code from inside itself, which this check can't see"
NETWORK_TYPES = ("System.Net.WebClient", "System.Net.WebRequest", "System.Net.HttpWebRequest",
                 "System.Net.Http.", "System.Net.Sockets.", "UnityEngine.Networking.UnityWebRequest",
                 "System.Net.FtpWebRequest", "System.Net.Mail.")
NETWORK_TEXT = "Connects to the internet"

# Windows functions (lower case, without A/W endings) that tamper with other programs or watch the keyboard.
IMPORT_RULES = [
    (WARNING, "Uses Windows functions that can change other programs' memory",
     {"virtualallocex", "writeprocessmemory", "createremotethread", "ntunmapviewofsection", "setthreadcontext",
      "queueuserapc", "ntwritevirtualmemory", "zwunmapviewofsection"}),
    (WARNING, "Can watch your keyboard or mouse outside the game", {"setwindowshookex", "getasynckeystate",
                                                                    "registerrawinputdevices"}),
    (WARNING, "Can read your clipboard", {"getclipboarddata"}),
]

# Text inside the code. Each pattern is matched case-insensitively against strings the DLL contains.
STRING_RULES = [
    (WARNING, "Mentions where browsers, Discord, Steam or crypto wallets keep your logins (password stealers "
              "do this)",
     [r"local storage\\leveldb", r"\\discord(canary|ptb)?\\", r"\blogin data\b", r"\\network\\cookies",
      r"\blocal state\b", r"google\\chrome\\user data", r"mozilla\\firefox\\profiles", r"wallet\.dat",
      r"\\exodus\\", r"metamask", r"telegram desktop\\tdata", r"roblosecurity", r"loginusers\.vdf",
      r"\\ssfn"]),
    (WARNING, "Contains a Discord or Telegram bot link (often used to send stolen data)",
     [r"discord(app)?\.com/api/webhooks", r"api\.telegram\.org/bot"]),
    (WARNING, "Can start other programs on your PC", [r"\bcmd(\.exe)?\s+/c\b", r"powershell", r"\bmshta\b",
                                                      r"\brundll32\b", r"\bregsvr32\b"]),
    (WARNING, "Looks up risky code by name, a way to hide what it does",
     [r"^System\.Diagnostics\.Process$", r"^Microsoft\.Win32\.Registry", r"^System\.Net\.WebClient$"]),
]
_STRING_RES = [(level, text, [re.compile(p, re.I) for p in pats]) for level, text, pats in STRING_RULES]
_URL = re.compile(r"\b(?:https?|wss?|ftp)://([A-Za-z0-9.-]+)", re.I)
QUIET_HOSTS = ("github.com", "githubusercontent.com", "localhost", "127.0.0.1", "w3.org", "microsoft.com",
               "aka.ms", "unity3d.com", "unity.com", "xmlsoap.org", "townshiptale.com", "alta.vr",
               "altavr.io")

OBFUSCATED = "Its code is scrambled (obfuscated), so this check can't see what it does"
NATIVE = "Isn't a normal mod DLL (native code), so this check can't look inside it"
UNREADABLE = "Couldn't be checked: the file is damaged or isn't a DLL"
TOO_BIG = "Too big to check"
PROGRAM = "Comes with a program or script file: {name}"


def _base(name):
    name = name.lower()
    return name[:-1] if name[-1:] in ("a", "w") and name[:-1] in _ALL_IMPORTS else name


_ALL_IMPORTS = set().union(*(names for _, _, names in IMPORT_RULES))


def _quiet(host):
    host = host.lower().rstrip(".")
    return any(host == q or host.endswith("." + q) for q in QUIET_HOSTS)


def _looks_scrambled(name):
    """Obfuscators give code invisible or unprintable names; names in other languages are fine."""
    if not name or name.startswith("<"):
        return False
    odd = sum(1 for c in name if unicodedata.category(c)[0] in "CZM" or ord(c) > 0xFFFF)
    return odd * 2 >= len(name)


def scan_dll(data):
    """Findings for one DLL: a list of (level, text)."""
    if len(data) > MAX_SCAN:
        return [(WARNING, TOO_BIG)]
    try:
        a = dotnet.read(data)
    except dotnet.NotDotNet:
        return [(WARNING, NATIVE)]
    except dotnet.BadFile:
        return [(WARNING, UNREADABLE)]
    found = []
    members = {(t, m) for t, m, _ in a.member_refs}
    for level, text, rule in MEMBER_RULES:
        if any((t, m) in rule or (t, "*") in rule for t, m in members):
            found.append((level, text))
    if any((t, m) in LOAD_BYTES and dotnet.first_param_is_byte_array(sig) for t, m, sig in a.member_refs):
        found.append((WARNING, LOAD_BYTES_TEXT))
    imports = {_base(name) for _, name in a.imports}
    for level, text, names in IMPORT_RULES:
        if imports & names:
            found.append((level, text))
    for level, text, pats in _STRING_RES:
        if any(p.search(s) for s in a.strings for p in pats):
            found.append((level, text))
    uses_net = any(t.startswith(NETWORK_TYPES) or t in NETWORK_TYPES for t in a.type_refs)
    if uses_net:
        hosts = sorted({h.lower() for s in a.strings for h in _URL.findall(s) if not _quiet(h)})
        found.append((NOTE, NETWORK_TEXT + (" (mentions " + ", ".join(hosts[:4]) + ")" if hosts else "")))
    own = [n for n in a.type_defs + a.method_defs if n]
    if len(own) >= 10 and sum(map(_looks_scrambled, own)) * 3 >= len(own):
        found.append((WARNING, OBFUSCATED))
    elif any("confusedby" in n.lower() for n in a.type_defs + a.type_refs):
        found.append((WARNING, OBFUSCATED))
    return found


def scan_file(name, data):
    """Findings for one release file (a .dll or a .zip of them): a list of (level, text, file name)."""
    if name.lower().endswith(".dll"):
        return [(lvl, text, name) for lvl, text in scan_dll(data)]
    out = []
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for info in z.infolist():
                inner = info.filename.replace("\\", "/").rsplit("/", 1)[-1]
                if info.is_dir() or not inner:
                    continue
                low = inner.lower()
                if low.endswith(PROGRAM_EXTS):
                    out.append((WARNING, PROGRAM.format(name=inner), name))
                elif low.endswith(".dll"):
                    if info.file_size > MAX_SCAN:
                        out.append((WARNING, TOO_BIG, f"{name}/{inner}"))
                    else:
                        out += [(lvl, text, f"{name}/{inner}") for lvl, text in scan_dll(z.read(info))]
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError):
        out.append((WARNING, UNREADABLE, name))
    return out


def summarize(findings):
    """Groups findings by text: {"warnings": [{text, files}], "notes": [...]}, warnings first."""
    out = {"warnings": [], "notes": []}
    for level, text, file in findings:
        bucket = out["warnings" if level == WARNING else "notes"]
        item = next((x for x in bucket if x["text"] == text), None)
        if item is None:
            bucket.append({"text": text, "files": [file]})
        elif file not in item["files"]:
            item["files"].append(file)
    return out


def pick_assets(assets):
    """The files Mod Manager installs: every .dll, else the first .zip (same rule as the app)."""
    dlls = [a for a in assets if a["name"].lower().endswith(".dll")]
    return dlls or [a for a in assets if a["name"].lower().endswith(".zip")][:1]


def _same_file(old, new):
    """True when a release file is unchanged since it was checked."""
    if not old.get("sha256") or old.get("url") != new.get("url") or old.get("size") != new.get("size"):
        return False
    if new.get("digest") and old.get("digest") and new["digest"] != old["digest"]:
        return False
    if new.get("updated") and old.get("updated") and new["updated"] != old["updated"]:
        return False
    return True


def needs_scan(entry, old=None):
    scan = entry.get("scan")
    if not isinstance(scan, dict) or scan.get("version") != SCAN_VERSION:
        return True
    latest = entry.get("latest") or {}
    if scan.get("tag") != latest.get("tag"):
        return True
    return any(not a.get("sha256") for a in pick_assets(latest.get("assets") or []))


def carry_hashes(entry, old):
    """Copies the checked hashes from the old entry onto release files that haven't changed."""
    old_assets = {a.get("url"): a for a in (old or {}).get("latest", {}).get("assets") or []}
    for a in (entry.get("latest") or {}).get("assets") or []:
        prev = old_assets.get(a.get("url"))
        if prev and _same_file(prev, a):
            a["sha256"] = prev["sha256"]
    if old and old.get("scan") and not entry.get("scan") and not needs_scan(dict(entry, scan=old["scan"])):
        entry["scan"] = old["scan"]
    return entry


def scan_entry(entry, download, today=None):
    """Downloads the files Mod Manager would install, records their sha256 and the findings.
    Raises on a download failure (the caller keeps the old result and tries again later)."""
    latest = entry.get("latest") or {}
    findings = []
    for a in pick_assets(latest.get("assets") or []):
        data = download(a["url"])
        a["sha256"] = hashlib.sha256(data).hexdigest()
        findings += scan_file(a["name"], data)
    entry["scan"] = {"version": SCAN_VERSION, "tag": latest.get("tag"),
                     "date": today or datetime.date.today().isoformat(), **summarize(findings)}
    return entry


def report(entry):
    """A short summary for the submission issue's comment."""
    scan = entry.get("scan") or {}
    warnings, notes = scan.get("warnings") or [], scan.get("notes") or []
    if not warnings and not notes:
        return "Automatic safety check: nothing risky found."
    lines = ["Automatic safety check found:"]
    lines += [f"- ⚠ {w['text']} ({', '.join(w['files'])})" for w in warnings]
    lines += [f"- {n['text']} ({', '.join(n['files'])})" for n in notes]
    lines.append("Mod Manager shows these to people before they install. Nothing was blocked.")
    return "\n".join(lines)
