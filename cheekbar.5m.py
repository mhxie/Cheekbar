#!/usr/bin/python3
# <xbar.title>cheekbar</xbar.title>
# <xbar.version>v0.3</xbar.version>
# <xbar.desc>Used and free space for mounted volumes, iCloud, Google Drive and rclone remotes.</xbar.desc>
# <xbar.dependencies>python3,rclone</xbar.dependencies>
# <swiftbar.hideAbout>true</swiftbar.hideAbout>
# <swiftbar.hideRunInTerminal>true</swiftbar.hideRunInTerminal>
# <swiftbar.hideDisablePlugin>true</swiftbar.hideDisablePlugin>
# <swiftbar.hideLastUpdated>true</swiftbar.hideLastUpdated>
# <swiftbar.hideSwiftBar>true</swiftbar.hideSwiftBar>
"""SwiftBar plugin: one menu for local volumes, iCloud, Google Drive and every rclone remote.

Run with no arguments it prints the menu. The Settings items in that menu run it again with
`toggle <row>`, `set <key> <json value>`, `pick <row> <hamster>` or `edit`, which change the config file below.
The Eject items run it with `eject <mount point> <volume identity>`.
The cloud menu can `hide <row>` or request a confirmed `disconnect <remote> <backend>`.
"""

import base64
import functools
import glob
import json
import os
import plistlib
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
import unicodedata
import zlib
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, unquote
from xml.parsers.expat import ExpatError

SCRIPT = os.path.abspath(__file__)
BUILD = os.path.join(os.path.dirname(os.path.realpath(SCRIPT)), ".build")
PANEL = os.path.join(BUILD, "Cheekbar")
DISKUTIL = "/usr/sbin/diskutil"
CONFIG_PATH = os.path.expanduser("~/.config/cheekbar/config.json")
DEFAULTS = {
    "hidden": [],  # row names left out of the menu
    "columns": ["bar", "percent", "amount"],  # what a row shows after its name; "total" is the fourth
    "title": None,  # row whose figure sits in the menu bar; None is the startup disk, "" is icon only
    "title_format": "size",  # that figure as a "size", as "percent" used, or "both"; percent needs a total
    "numbers": "free",  # which figure each row leads with: "free" or "used"
    "icloud_plan_gb": 0,  # macOS reports only what is left, so the plan size has to come from you
    "yellow_pct": 80,
    "warn_pct": 90,  # fill level that turns a row red, and its hamster and the menu bar icon solid
    "hamsters": {},  # row name -> the hamster drawn for it; a new row is given one no other row has
}
ICLOUD_PLANS = ((0, "Not set"), (5, "5 GB"), (50, "50 GB"), (200, "200 GB"), (2048, "2 TB"), (6144, "6 TB"), (12288, "12 TB"))
COLUMNS = ("bar", "percent", "amount", "total")
TIMEOUT = 15  # seconds allowed per external command
CELLS = 6
PLAIN = "emojize=false symbolize=false"
STYLE = "font=Menlo size=12 " + PLAIN
# Light and dark RGB pairs for both renderers. A deeper gold keeps yellow legible on light menus.
YELLOW = {"light": 0x8B6100, "dark": 0xFFD353}
RED = {"light": 0xC12A29, "dark": 0xFF7068}

# The hamsters are drawn in one ink, which macOS chooses, so they differ in how opaque their fur is.
CLEAR, LIGHT, MID, DARK, INK = 0, 48, 96, 136, 255
# Eyes and mouth for each fifth a row fills, as (row, distance from the centre line) and mirrored:
# asleep, calm, happy, delighted, stuffed. The cheeks puff out one pixel a side with each step.
FACES = (
    {(6, 2), (6, 3), (8, 0)},
    {(5, 2), (5, 3), (6, 2), (6, 3), (8, 1), (9, 0)},
    {(5, 2), (5, 3), (6, 2), (6, 3), (8, 0), (8, 2), (9, 1)},
    {(5, 3), (6, 2), (6, 4), (8, 0), (8, 2), (9, 1)},
    {(5, 3), (6, 2), (7, 3), (8, 1), (9, 0), (9, 2)},
)
WIDE = 6 + len(FACES)  # half the width, in points, that holds the fullest cheeks


def eye_patch(y, d):
    return 4 <= y <= 7 and 1 <= d <= 4 and (y in (5, 6) or d in (2, 3))


# name: (coat, shade of its markings, where they are). `side` is -1 left of the centre line, 1 right.
# Rows 0 to 2 are the ears, 3 and 4 the brow, 5 and 6 the eyes, 8 and 9 the mouth.
HAMSTERS = {
    "Golden": (LIGHT, None, None),
    "Pudding": (CLEAR, None, None),
    "Black bear": (DARK, CLEAR, lambda y, d, side: 7 <= y <= 9 and d <= 2),
    "Winter white": (LIGHT, DARK, lambda y, d, side: d == 0 and 3 <= y <= 5),
    "Robo": (MID, CLEAR, lambda y, d, side: y == 4 and d in (2, 3)),
    "Panda": (CLEAR, MID, lambda y, d, side: y <= 2 or eye_patch(y, d)),
    "Milk tea": (MID, CLEAR, lambda y, d, side: y >= 8 or (y == 7 and d <= 4)),
    "Blaze": (MID, CLEAR, lambda y, d, side: (d == 0 and 3 <= y <= 7) or (y in (8, 9) and d <= 2)),
    "Spotted": (CLEAR, DARK, lambda y, d, side: d in (3, 4) and y in ((3, 4) if side < 0 else (10, 11))
                or (side > 0 and y == 3 and d in (1, 2))),
    "Pirate": (CLEAR, MID, lambda y, d, side: side < 0 and (y <= 2 or eye_patch(y, d))),
    "Sable": (DARK, CLEAR, lambda y, d, side: eye_patch(y, d)),
    "Mink": (LIGHT, DARK, lambda y, d, side: y <= 2),
    "Bandit": (CLEAR, MID, lambda y, d, side: y in (5, 6) and d <= 5),
}


def load_config():
    """The saved settings. A file that cannot be read raises, so that no caller saves defaults over it."""
    try:
        with open(CONFIG_PATH, encoding="utf-8") as handle:
            saved = json.load(handle)
    except FileNotFoundError:
        saved = {}
    if not isinstance(saved, dict):
        raise ValueError("the file must hold one { } object")
    return with_defaults(saved)


def with_defaults(saved):
    """`saved` over the defaults, with values of the wrong type put back to theirs."""
    config = {**DEFAULTS, **saved}
    for key in ("hidden", "columns"):
        config[key] = [str(item) for item in config[key]] if isinstance(config[key], list) else list(DEFAULTS[key])
    if config["numbers"] != "used":
        config["numbers"] = "free"
    for key in ("icloud_plan_gb", "yellow_pct", "warn_pct"):
        if not isinstance(config[key], (int, float)) or isinstance(config[key], bool):
            config[key] = DEFAULTS[key]
    if not 0 < config["warn_pct"] <= 100:
        config["warn_pct"] = DEFAULTS["warn_pct"]
    if not 0 <= config["yellow_pct"] < config["warn_pct"]:
        config["yellow_pct"] = min(DEFAULTS["yellow_pct"], max(0, config["warn_pct"] - 10))
    picks = config["hamsters"] if isinstance(config["hamsters"], dict) else {}
    config["hamsters"] = {str(name): kind for name, kind in picks.items() if isinstance(kind, str) and kind in HAMSTERS}
    return config


def save_config(config):
    os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
    with open(CONFIG_PATH + ".tmp", "w", encoding="utf-8") as handle:
        json.dump(config, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    os.replace(CONFIG_PATH + ".tmp", CONFIG_PATH)


def change(command, *args):
    """Apply one Settings click. Arguments arrive percent-encoded, as `setting` wrote them."""
    if CONFIG_ERROR:  # nothing is saved over a broken file; it can only be opened
        if command == "edit":
            open_config()
        return
    config = load_config()
    args = [unquote(arg) for arg in args]
    if command == "hide" and len(args) == 1:
        config["hidden"] = sorted(set(config["hidden"]) | {args[0]})
    elif command == "toggle" and len(args) == 2 and isinstance(DEFAULTS.get(args[0]), list):
        config[args[0]] = sorted(set(config[args[0]]) ^ {args[1]})
    elif command == "set" and len(args) == 2 and args[0] in DEFAULTS:
        config[args[0]] = json.loads(args[1])
    elif command == "pick" and len(args) == 2 and args[1] in HAMSTERS:
        config["hamsters"][args[0]] = args[1]
    save_config(config)
    if command == "edit":
        open_config()


def open_config():
    subprocess.run(["/usr/bin/open", "-t", CONFIG_PATH], check=False)


try:
    CONFIG, CONFIG_ERROR = load_config(), ""
except (OSError, ValueError) as error:
    CONFIG, CONFIG_ERROR = with_defaults({}), str(error)
HIDDEN = set(CONFIG["hidden"])


def run(args, timeout=TIMEOUT):
    """Run a command; return (ok, stdout, stderr) and never raise."""
    try:
        done = subprocess.run(args, capture_output=True, timeout=timeout, encoding="utf-8", errors="replace")
        return done.returncode == 0, done.stdout, done.stderr
    except (OSError, subprocess.SubprocessError) as exc:
        return False, "", str(exc)


def clean(text):
    """Drop what would break a SwiftBar line: the parameter separator and newlines."""
    return re.sub(r"[|\r\n]+", " ", text).strip()


def last_line(text):
    lines = text.strip().splitlines()
    return re.sub(r"^\d{4}/\d\d/\d\d \d\d:\d\d:\d\d ", "", lines[-1]) if lines else ""


def width(text):
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def size(nbytes, binary=False):
    """Decimal units for disks, as Finder shows them; binary for clouds, as their own pages do."""
    base = 1024 if binary else 1000
    for power, unit in ((4, "TB"), (3, "GB"), (2, "MB")):
        if nbytes >= base ** power or power == 2:
            value = nbytes / base ** power
            return f"{value:.{2 if value < 10 else 1 if value < 100 else 0}f} {unit}"


def fill(row):
    """Percent used, or None when the source reports no total."""
    if row.get("total") and row.get("used") is not None:
        return 100 * row["used"] / row["total"]
    return None


def figure(row):
    """The row's leading figure as (amount, word), following the `numbers` setting where it can."""
    free, used = row.get("free"), row.get("used")
    if row.get("total") and used is not None:
        free = row["total"] - used
    if free is None or (CONFIG["numbers"] == "used" and used is not None):
        return (used, "used") if used is not None else (None, "")
    return free, "free"


def with_quota(row, total, used, free):
    if total and free is not None:
        used = total - free  # a provider's `used` can leave out mail, photos or trash that still count
    row.update(total=total, used=used, free=free)
    return row


def boot_name():
    try:
        for entry in os.scandir("/Volumes"):
            if entry.is_symlink() and os.path.realpath(entry.path) == "/":
                return entry.name
    except OSError:
        pass
    return "Startup disk"


def local_rows():
    """Every browsable, writable mounted filesystem, plus the startup disk.

    `mount` is the source because /Volumes also lists the hidden Recovery volume and holds
    the startup disk only as a symlink.
    """
    _, out, _ = run(["/sbin/mount"])
    rows, seen = [], set()
    for entry in out.splitlines():
        match = re.match(r"^(.+?) on (/.*) \(([^()]*)\)$", entry)
        if not match:
            continue
        path, flags = match.group(2), [flag.strip() for flag in match.group(3).split(",")]
        if flags[0] in ("devfs", "autofs") or "nobrowse" in flags:
            continue
        if "read-only" in flags and path != "/":
            continue  # installer disk images and the like: always 100% full, and they cannot fill up
        try:
            device, fs = os.stat(path).st_dev, os.statvfs(path)
        except OSError:
            continue
        total = fs.f_blocks * fs.f_frsize
        if not total or device in seen:
            continue
        seen.add(device)
        container = re.match(r"/dev/disk\d+", match.group(1)) if flags[0] == "apfs" else None
        rows.append({
            "name": boot_name() if path == "/" else os.path.basename(path),
            "path": path,
            "device": match.group(1),
            "pool": container.group() if container else path,  # volumes of one APFS container share its space
            "total": total,
            # Total minus available: an APFS volume's own count leaves out its siblings in the container.
            "used": total - fs.f_bavail * fs.f_frsize,
            "action": "href=file://" + quote(path),
        })
    return rows


def disk_info(target):
    ok, out, _ = run([DISKUTIL, "info", "-plist", target])
    if not ok:
        return {}
    try:
        info = plistlib.loads(out.encode("utf-8"))
    except (ValueError, plistlib.InvalidFileException, ExpatError):
        return {}
    return info if isinstance(info, dict) else {}


def physical_disks(info):
    """Resolve an APFS volume through its physical stores and a plain volume through its parent."""
    if "APFSContainerReference" in info:
        parents = [disk_info(store["APFSPhysicalStore"]).get("ParentWholeDisk")
                   for store in info.get("APFSPhysicalStores", [])]
    else:
        parents = [info.get("ParentWholeDisk")]
    if all(disk and re.fullmatch(r"disk\d+", disk) for disk in parents):
        return set(parents)
    return set()


def eject_target(path, startup_disks):
    if not startup_disks or not os.path.isabs(path) or path == "/":
        return None
    info = disk_info(path)
    if info.get("MountPoint") != path:
        return None
    disks = physical_disks(info)
    if len(disks) != 1 or disks & startup_disks:
        return None
    disk, = disks
    whole = disk_info(disk)
    if whole.get("VirtualOrPhysical") != "Physical" or not (
        whole.get("WholeDisk") and whole.get("Ejectable") and whole.get("RemovableMediaOrExternalDevice")
    ):
        return None
    uuid = info.get("VolumeUUID") or info.get("DiskUUID") or ""
    return disk, f"{info['DeviceIdentifier']}:{uuid}"


def eject(encoded_path, encoded_identity):
    path, identity = unquote(encoded_path), unquote(encoded_identity)
    target = eject_target(path, physical_disks(disk_info("/")))
    if target and target[1] == identity:
        ok, out, err = run([DISKUTIL, "eject", target[0]])
        if ok:
            return
        reason = (err or out).strip() or "macOS could not eject the disk."
    else:
        reason = "The volume is no longer available for eject. Reopen the menu and try again."
    ok, _, err = run([
        "/usr/bin/osascript", "-e", "on run argv", "-e",
        'display alert "Could not eject disk" message (item 1 of argv) as warning',
        "-e", "end run", "--", f"{os.path.basename(path)}\n\n{reason}",
    ])
    if not ok:
        print(f"{reason}\n{err}", file=sys.stderr)


def icloud_rows():
    _, out, err = run(["/usr/bin/brctl", "quota"])
    row = {"name": "iCloud", "cloud": {"provider": "icloud"}}
    match = re.search(r"(\d+) bytes of quota remaining", out)
    if not match:
        return [dict(row, note="unavailable", detail=last_line(err or out))]
    row["free"] = int(match.group(1))
    if CONFIG["icloud_plan_gb"]:
        row["total"] = CONFIG["icloud_plan_gb"] * 1024 ** 3
        row["used"] = max(0, row["total"] - row["free"])
    return [row]


def protobuf(buf):
    """Decode one protobuf message into {field number: value}; nested messages stay bytes."""
    fields, pos = {}, 0

    def varint():
        nonlocal pos
        value = shift = 0
        while True:
            byte = buf[pos]
            pos += 1
            value |= (byte & 0x7F) << shift
            shift += 7
            if not byte & 0x80:
                return value

    while pos < len(buf):
        key = varint()
        wire = key & 7
        if wire == 0:
            value = varint()
        else:
            length = {1: 8, 5: 4}[wire] if wire != 2 else varint()
            value, pos = buf[pos:pos + length], pos + length
        fields[key >> 3] = value
    return fields


def google_drive_rows():
    """Quota as last cached by Google Drive for desktop, so no sign-in of our own.

    The app keeps the account record as a protobuf blob in its metadata database. The format
    is undocumented: the path and field numbers here were read off a real record, where
    limit - used == remaining held.
    """
    rows = []
    pattern = os.path.expanduser("~/Library/Application Support/Google/DriveFS/[0-9]*/metadata_sqlite_db")
    for database in sorted(glob.glob(pattern)):
        row = {"name": "Google Drive", "cloud": {"provider": "googleDrive"},
               "action": "href=https://drive.google.com/drive/quota"}
        if rows:
            row["name"] += f" {len(rows) + 1}"
        try:
            db = sqlite3.connect(f"file:{quote(database)}?mode=ro", uri=True, timeout=2)
            try:
                (blob,) = db.execute("select value from properties where property = 'driveway_account'").fetchone()
            finally:
                db.close()
            quota = protobuf(protobuf(protobuf(protobuf(bytes(blob))[2])[3])[1])  # account > metadata > quota
            limit, used, remaining = (quota.get(field) for field in (1, 3, 8))
            if not all(value is None or isinstance(value, int) for value in (limit, used, remaining)):
                raise ValueError("quota record has an unexpected shape")
            with_quota(row, limit, used, remaining)
        except Exception as exc:  # another app's private format: any surprise becomes one unavailable row
            row["note"], row["detail"] = "unavailable", repr(exc)
        rows.append(row)
    return rows


def rclone_path():
    fallbacks = ("/opt/homebrew/bin/rclone", "/usr/local/bin/rclone")  # SwiftBar's PATH has no Homebrew
    return shutil.which("rclone") or next((path for path in fallbacks if os.access(path, os.X_OK)), None)


def remotes(exe):
    """Read names and provider types without reading any credentials."""
    ok, out, _ = run([exe, "listremotes", "--json"])
    if ok:
        try:
            return {item["name"] + ":": item["type"] for item in json.loads(out)}
        except (ValueError, KeyError, TypeError):
            pass
    # Older versions only support the plain listing.
    _, out, _ = run([exe, "listremotes"])
    return {name.strip(): "" for name in out.splitlines() if name.strip().endswith(":")}


def can_disconnect(exe, remote):
    ok, out, _ = run([exe, "backend", "features", remote])
    try:
        return ok and json.loads(out)["Features"]["Disconnect"] is True
    except (ValueError, KeyError, TypeError):
        return False


def disconnect(encoded_remote, encoded_backend):
    remote, backend = unquote(encoded_remote), unquote(encoded_backend)
    message = (f"This revokes rclone access to {remote} ({backend}). "
               "Other apps and sync jobs using this authorization may stop working.")
    ok, answer, _ = run([
        "/usr/bin/osascript", "-e", "on run argv", "-e",
        'set reply to display alert "Disconnect cloud storage?" message (item 1 of argv) as warning '
        'buttons {"Cancel", "Disconnect"} default button "Cancel" cancel button "Cancel"',
        "-e", "return button returned of reply", "-e", "end run", "--", message,
    ], timeout=None)
    if not ok or answer.strip() != "Disconnect":
        return
    # The panel may predate a rename, removal or backend change.
    exe = rclone_path()
    reason = "The remote changed or no longer supports disconnect. Refresh Cheekbar and try again."
    if exe and backend and remotes(exe).get(remote) == backend and can_disconnect(exe, remote):
        ok, out, err = run([exe, "config", "disconnect", remote])
        if ok:
            return
        reason = last_line(err or out) or "rclone could not disconnect the remote."
    run(["/usr/bin/osascript", "-e", "on run argv", "-e",
         'display alert "Could not disconnect" message (item 1 of argv) as warning',
         "-e", "end run", "--", f"{remote}\n\n{reason}"], timeout=None)


def rclone_rows():
    """One row per configured rclone remote, from `rclone about`."""
    exe = rclone_path()
    if not exe:
        return []
    configured = remotes(exe)

    def about(remote):
        row = {"name": remote[:-1]}
        if row["name"] in HIDDEN:
            return row  # still listed under Settings, but not worth a network call
        backend = configured[remote]
        row["cloud"] = dict(provider="rclone", executable=exe, remote=remote, backend=backend)
        ok, out, err = run([exe, "about", remote, "--json"])
        try:
            quota = json.loads(out) if ok else None
        except ValueError:
            quota = None
        if backend and os.access(PANEL, os.X_OK) and "config reconnect" not in err:
            row["cloud"]["canDisconnect"] = can_disconnect(exe, remote)
        if isinstance(quota, dict):
            return with_quota(row, quota.get("total"), quota.get("used"), quota.get("free"))
        if "config reconnect" in err:
            row["note"] = "rclone sign-in expired, click to reconnect"
            row["reconnect"] = [exe, "config", "reconnect", remote]
            row["action"] = f'bash="{exe}" param1=config param2=reconnect param3="{remote}" terminal=true'
        else:
            row["note"], row["detail"] = "unavailable", last_line(err)
        return row

    with ThreadPoolExecutor(max_workers=8) as pool:
        return list(pool.map(about, configured))


def collect(sources, binary=False):
    rows = []
    for source in sources:
        try:
            rows += source()
        except Exception as exc:  # one broken source must not blank the whole menu
            rows.append({"name": source.__name__, "note": "failed", "detail": repr(exc)})
    for row in rows:
        row["name"], row["binary"] = clean(row["name"]), binary
    return rows


def tint(pct):
    if pct is None:
        return None
    if pct >= CONFIG["warn_pct"]:
        return RED
    if pct >= CONFIG["yellow_pct"]:
        return YELLOW
    return None


def menu_color(color):
    return f' color=#{color["light"]:06x},#{color["dark"]:06x}' if color else ""


def display_row(row, percent_width=3):
    """Format once for the SwiftBar menu and the hover panel."""
    meter, tip = "", ""
    pct, (amount, word) = fill(row), figure(row)
    color = tint(pct)
    badge = ""
    if row.get("note"):
        meter = row["note"]
    elif amount is None:
        meter = "no quota reported"
    elif pct is None:
        badge = f"{size(amount, row['binary'])} {word}"
    else:
        # The section heading names the figure (free or used), so a row does not repeat it.
        used, total = (size(row[key], row["binary"]) for key in ("used", "total"))
        cells = min(CELLS, round(pct * CELLS / 100))
        figures = [size(amount, row["binary"])] if "amount" in CONFIG["columns"] else []
        if "total" in CONFIG["columns"]:
            figures.append(("/ " if figures else "of ") + total)
        parts = (
            "█" * cells + "░" * (CELLS - cells) if "bar" in CONFIG["columns"] else "",
            f"{pct:.0f}%".rjust(percent_width) if "percent" in CONFIG["columns"] else "",
        )
        meter = " ".join(part for part in parts if part)
        badge = " ".join(figures)
        free = size(row["total"] - row["used"], row["binary"])
        tip = f"{used} used, {free} free of {total}"
    return dict(name=row["name"], meter=meter, amount=badge, tint=color, cloud=row.get("cloud"),
                tip=row.get("detail") or tip, image=hamster(row["hamster"], level(row), color == RED, wide=True),
                href=row["action"][5:] if row.get("action", "").startswith("href=") else None,
                reconnect=row.get("reconnect"), eject=row.get("eject"))


def line(row, name_width, display):
    text = row["name"] + " " * (name_width - width(row["name"])) + " " + display["meter"]
    extra = menu_color(display["tint"])
    if display["tip"] and not row.get("detail"):
        extra += f' tooltip="{display["tip"]}"'
    if display["amount"]:
        extra += f' badge="{display["amount"]}"'
    image = portrait(display["image"])
    return f"{text.rstrip()} | {STYLE} {row.get('action', 'refresh=true')}{extra}{image}"


def summed(listed, group):
    """What a section's listed rows add up to, as (summary, percent used, tooltip).

    Volumes of one APFS container each report all of it, so a pool counts once. `group` is every
    row of the section: one that is hidden or reports no total is named as not counted.
    """
    counted = [row for row in listed if fill(row) is not None]
    if not counted:
        return "", None, ""
    pools = {row.get("pool", index): row for index, row in enumerate(counted)}.values()
    binary = counted[0]["binary"]
    used, total = (sum(row[key] for row in pools) for key in ("used", "total"))
    free, whole, word = size(total - used, binary), size(total, binary), CONFIG["numbers"]
    amount = size(used, binary) if word == "used" else free
    # Bars and percentages are always fill, so the percentage says so where the amount beside it is free space.
    text = f" · {word}  {amount} / {whole}"
    tip = f"{size(used, binary)} used, {free} free of {whole}"
    missed = [row["name"] for row in group if row not in counted]
    if missed:
        text += f"  ({len(counted)} of {len(group)})"
        tip += ". Not counted: " + ", ".join(missed).replace('"', "'")
    return text, 100 * used / total, tip


def setting(label, checked, *args):
    """A menu item that reruns this script with `args`, then refreshes the menu.

    SwiftBar hands the arguments to bash unquoted, so every character bash could act on is encoded.
    """
    encoded = (quote(arg, safe="").replace("~", "%7E") for arg in args)
    params = " ".join(f"param{index}={arg}" for index, arg in enumerate(encoded, 1))
    mark = " checked=true" if checked else ""
    return f'{label} | bash="{SCRIPT}" {params} terminal=false refresh=true {PLAIN}{mark}'


def mark_ejectable(rows):
    candidates = [
        row for row in rows
        if row.get("path") != "/" and re.fullmatch(r"/dev/disk\d+(?:s\d+)*", row.get("device", ""))
    ]
    if not candidates:
        return
    startup_disks = physical_disks(disk_info("/"))
    for row in candidates:
        target = eject_target(row["path"], startup_disks)
        if target:
            row["eject"] = ["eject", row["path"], target[1]]


def settings(rows, shown, title_name):
    """Both menus use the same choices, checkmarks and script arguments."""
    def choice(key, value, label):
        return dict(label=label, checked=CONFIG[key] == value, args=["set", key, json.dumps(value)])

    def toggle(key, value, label):
        selected = value in CONFIG[key]
        return dict(label=label, checked=not selected if key == "hidden" else selected,
                    args=["toggle", key, value])

    def picks(row):
        return [dict(label=kind, checked=row["hamster"] == kind,
                     args=["pick", row["name"], kind], image=hamster(kind, level(row), wide=True))
                for kind in HAMSTERS]

    titles = [choice("title", "", "Icon only")]
    for row in shown:
        if figure(row)[0] is not None:
            titles.append(dict(label=row["name"], checked=row["name"] == title_name,
                               args=["set", "title", json.dumps(row["name"])]))
    labels = ("Bar", "Percent used", CONFIG["numbers"].capitalize() + " space", "Total")
    plans = [choice("icloud_plan_gb", gb, label) for gb, label in ICLOUD_PLANS]
    if CONFIG["icloud_plan_gb"] not in dict(ICLOUD_PLANS):
        custom = size(CONFIG["icloud_plan_gb"] * 1024 ** 3, binary=True)
        plans.append(dict(label=f"Custom: {custom}", checked=True))
    yellow, red = CONFIG["yellow_pct"], CONFIG["warn_pct"]
    thresholds = sorted({50, 60, 70, 75, 80, 85, 90, 95, 100, yellow, red})
    warnings = [
        dict(label=f"Yellow · {yellow:g}%", children=[
            choice("yellow_pct", p, f"{p:g}%") for p in thresholds if p < red]),
        dict(label=f"Red · {red:g}%", children=[
            choice("warn_pct", p, f"{p:g}%") for p in thresholds if p > yellow]),
    ]
    return [
        dict(label="Show", children=[toggle("hidden", r["name"], r["name"]) for r in rows]),
        dict(label="Hamster", children=[dict(label=r["name"], children=picks(r)) for r in rows]),
        dict(label="Columns", children=[toggle("columns", k, label) for k, label in zip(COLUMNS, labels)]),
        dict(label="Menu bar", children=titles),
        dict(label="Menu bar format", children=[choice("title_format", "size", "Size"),
                                                 choice("title_format", "percent", "Percent used"),
                                                 choice("title_format", "both", "Size and percent")]),
        dict(label="Numbers", children=[choice("numbers", "free", "Free space"),
                                        choice("numbers", "used", "Used space")]),
        dict(label="iCloud plan", children=plans),
        dict(label="Warn at", children=warnings),
        dict(label="Edit config file", args=["edit"]),
    ]


def settings_lines(items, prefix="--"):
    for item in items:
        label = item["label"]
        if "children" in item:
            yield prefix + label + (" | " + PLAIN if prefix != "--" else "")
            yield from settings_lines(item["children"], prefix + "--")
        elif "args" in item:
            text = setting(label, item.get("checked"), *item["args"])
            yield prefix + text + (portrait(item["image"]) if "image" in item else "")
        else:
            yield prefix + label + " | checked=true refresh=true"


def panel_action(sections, options, updated):
    """Publish a complete snapshot before routing left clicks to the optional native panel."""
    if not os.access(PANEL, os.X_OK):
        return ""
    snapshot = dict(sections=sections, settings=options, updated=updated, configError=CONFIG_ERROR)
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=BUILD, delete=False) as handle:
            try:
                json.dump(snapshot, handle)
                handle.flush()
                os.replace(handle.name, os.path.join(BUILD, "menu.json"))
            finally:
                if os.path.exists(handle.name):
                    os.unlink(handle.name)
    except OSError:
        return ""
    return f' bash="{PANEL}" terminal=false'


def png(rows, scale):
    """PNG bytes for rows of alpha values in black ink, each value `scale` pixels square."""

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    lines = b"".join((b"\0" + b"".join(bytes((0, alpha)) * scale for alpha in row)) * scale for row in rows)
    header = struct.pack(">IIBBBBB", len(rows[0]) * scale, len(rows) * scale, 8, 4, 0, 0, 0)  # 8-bit grey and alpha
    # 2835 pixels a metre is 72 dpi, one pixel a point. Stating `scale` times that keeps the image
    # its drawn size in points and gives a retina screen the extra pixels.
    density = struct.pack(">IIB", 2835 * scale, 2835 * scale, 1)
    parts = (b"IHDR", header), (b"pHYs", density), (b"IDAT", zlib.compress(lines)), (b"IEND", b"")
    return b"\x89PNG\r\n\x1a\n" + b"".join(chunk(kind, data) for kind, data in parts)


@functools.lru_cache(maxsize=None)
def hamster(kind, level, solid=False, wide=False, gap=0):
    """A hamster head as base64 PNG. `kind` names its fur; `level` sets its face and how far its cheeks puff out.

    It is drawn here so that the plugin stays one file. It holds black and alpha only, which makes it a
    template image: macOS inks it to suit the menu bar. `solid` is the warning form, the head filled in
    and the face cut out of it, so that a warning does not depend on colour. `wide` gives every level
    the same width, which rows need to stay aligned. `gap` is clear pixels on the right, because
    SwiftBar sets the title almost flush against the image.
    """
    coat, shade, where = HAMSTERS[kind]
    # How far each row reaches from the centre line. The first two rows are the ear tops, which stop
    # short of the centre. The cheeks are every row from the eyes down.
    reach = [7, 8, 8, 8, 7, 7 + max(level - 1, 0)] + [7 + level] * 5 + [6 + level, 5 + level, 3 + level]
    inner = [4, 3] + [0] * 12
    face = FACES[level]
    blush = {(8, 3 + min(level, 2)), (8, 4 + min(level, 2))} if level else set()  # empty cheeks do not blush
    half = WIDE if wide else max(reach)

    def inside(y, d):
        return 0 <= y < len(reach) and inner[y] <= d < reach[y]

    def alpha(y, d, side):
        if not inside(y, d):
            return CLEAR
        if solid:
            return CLEAR if (y, d) in face else INK
        edge = not all(inside(*near) for near in ((y - 1, d), (y + 1, d), (y, d + 1), (y, max(d - 1, 0))))
        if edge or (y, d) in face or (y, d) == (2, inner[1]):  # the ear's inner edge runs on into the brow
            return INK
        fur = shade if where and where(y, d, side) else coat
        return min(INK, fur + 72) if (y, d) in blush else fur

    rows = []
    for y in range(len(reach)):
        left = [alpha(y, d, -1) for d in range(half - 1, -1, -1)]
        rows.append(left + [alpha(y, d, 1) for d in range(half)] + [CLEAR] * gap)
    return base64.b64encode(png(rows, 2)).decode()


def portrait(image):
    """Line parameters for a hamster in the dropdown, at the width every level shares.

    The size is spelled out because SwiftBar on macOS 26 and later otherwise shrinks a dropdown image
    wider than 16 points, and a pixel drawing blurs at a fraction of its size.
    """
    return f" templateImage={image} width={2 * WIDE} height=14"  # reach has 14 rows


def level(row):
    """How full a row is, as an index into FACES. No total: the middle one. Nothing to report: asleep."""
    pct = fill(row) if row else None
    if pct is None:
        return 0 if row and row.get("note") else len(FACES) // 2
    return min(len(FACES) - 1, int(max(pct, 0) * len(FACES) // 100))


def adopt(rows):
    """Give every row its hamster: the one picked for it, else one that no other row has.

    A new row's hamster is saved, so that a disk keeps its own while others come and go.
    """
    kinds, taken, new = list(HAMSTERS), dict(CONFIG["hamsters"]), {}
    for row in rows:
        if row["name"] not in taken:
            spare = [kind for kind in kinds if kind not in taken.values()]
            taken[row["name"]] = spare[0] if spare else kinds[len(taken) % len(kinds)]
            if not row.get("note"):  # a source that failed this once is not a disk to remember
                new[row["name"]] = taken[row["name"]]
        row["hamster"] = taken[row["name"]]
    if new:
        try:
            config = load_config()  # read again: a Settings click can land while the sources are queried
            config["hamsters"] = {**new, **config["hamsters"]}
            save_config(config)
        except (OSError, ValueError):
            pass  # the menu still shows them, and the next run tries again


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    sections = [
        ("Local", collect([local_rows])),
        ("Cloud", collect([icloud_rows, google_drive_rows, rclone_rows], binary=True)),
    ]
    rows = [row for _, group in sections for row in group]
    shown = [row for row in rows if row["name"] not in HIDDEN]
    adopt(rows)

    title_name = CONFIG["title"]
    if title_name is None:  # default: the startup disk
        title_name = next((row["name"] for row in rows if row.get("path") == "/"), "")
    subject = next((row for row in shown if row["name"] == title_name and figure(row)[0] is not None), None)
    title = ""
    if subject:
        title = size(figure(subject)[0], subject["binary"])
        if fill(subject) is not None and CONFIG["title_format"] in ("percent", "both"):
            percent = f"{fill(subject):.0f}%"
            title = percent if CONFIG["title_format"] == "percent" else f"{title} {percent}"
    # The menu bar shows the hamster of the row it names, or the startup disk's when it shows the icon alone.
    gauge = subject or next((row for row in shown if row.get("path") == "/"), None)
    kind = gauge["hamster"] if gauge else next(iter(HAMSTERS))
    fills = [fill(row) for row in shown]
    warn = any(tint(pct) == RED for pct in fills)
    icon = hamster(kind, level(gauge), solid=warn, gap=3 if title else 0)
    mark_ejectable(shown)
    options = settings(rows, shown, title_name)
    updated = time.strftime("%H:%M")
    name_width = max((width(row["name"]) for row in shown), default=0)
    percent_width = max([3] + [len(f"{pct:.0f}%") for pct in fills if pct is not None])
    panel_sections, lines = [], []
    for heading, group in sections:
        listed = [row for row in group if row in shown]
        if not listed:
            continue
        total, pct, tip = summed(listed, group)
        if not total and "amount" in CONFIG["columns"]:
            total = " · " + CONFIG["numbers"]
        tooltip = f' tooltip="{tip}"' if tip else ""
        percent = "" if pct is None else f"{pct:.0f}%" + (" used" if CONFIG["numbers"] == "free" else "")
        badge = f' badge="{percent}"' if percent else ""
        lines.extend(["---", f"{heading}{total} | size=11 refresh=true{tooltip}{badge}{menu_color(tint(pct))}"])
        displays = [display_row(row, percent_width) for row in listed]
        panel_sections.append(dict(title=heading, summary=total, percent=percent, tint=tint(pct), tip=tip, rows=displays))
        for row, display in zip(listed, displays):
            lines.append(line(row, name_width, display))
            if row.get("detail"):
                lines.append(f"--{clean(row['detail'])[:200]} | size=11 refresh=true {PLAIN}")
    action = panel_action(panel_sections, options, updated)
    print(f"{title} | templateImage={icon}{action}")
    for item in lines:
        print(item)
    print("---")
    if CONFIG_ERROR:
        tip = clean(CONFIG_ERROR).replace('"', "'")
        print(setting("Config file has an error, defaults in use. Click to fix", False, "edit") + f' color=red tooltip="{tip}"')
    ejectable = [row for row in shown if "eject" in row]
    if ejectable:
        print("Eject Disks | sfimage=eject")
        for row in ejectable:
            print("--" + setting(row["name"], False, *row["eject"]))
    print("Settings")
    print("\n".join(settings_lines(options)))
    print(f'Refresh | refresh=true tooltip="Updated {updated}"')


if __name__ == "__main__":
    try:
        if len(sys.argv) > 1 and sys.argv[1] == "eject":
            eject(*sys.argv[2:])
        elif len(sys.argv) == 4 and sys.argv[1] == "disconnect":
            disconnect(*sys.argv[2:])
        elif len(sys.argv) > 1:
            change(*sys.argv[1:])
        else:
            main()
    except Exception as exc:  # SwiftBar needs a header line even when everything else failed
        print("cheekbar | sfimage=exclamationmark.triangle.fill")
        print("---")
        print(clean(repr(exc)))
