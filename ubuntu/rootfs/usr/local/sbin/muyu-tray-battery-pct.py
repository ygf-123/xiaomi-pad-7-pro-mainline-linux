#!/usr/bin/env python3
"""Guarantee the Plasma tray battery applet has showPercentage=true.

Why this exists (2026-12-31):
  Applet ids under [Containments][N][Applets][M] in
  ~/.config/plasma-org.kde.plasma.desktop-appletsrc are not stable.  After a
  tray rebuild / plasmashell restart the battery applet can move to a new id
  while the old id is reused by another plugin (e.g. keyboardlayout).  The
  per-applet setting showPercentage=true then stays attached to the *old* id,
  so the tray renders a bare battery icon with no percentage while the tray
  settings still look like "Show percentage" is on.

What it does:
  For every applet whose plugin is org.kde.plasma.battery, make sure its
  [Configuration][General] section carries showPercentage=true.
  An explicit "showPercentage=false" is left alone (user chose that), and the
  key is only added when it is missing, so the script is idempotent.

When to run:
  Before plasmashell starts (see start-plasma).  plasmashell rewrites the file
  when it exits, so patching it while plasmashell is alive is pointless; the
  script therefore skips itself if a plasmashell process is running unless
  --force is given.  Always exits 0: a config hiccup must never block login.
"""

import os
import re
import sys

PLUGIN = "org.kde.plasma.battery"
KEY = "showPercentage"

HEADER_RE = re.compile(r"^\[(.+)\]\s*$")
APPLET_RE = re.compile(r"^\[Containments\]\[\d+\]\[Applets\]\[\d+\]$")


def default_path():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(
        os.path.expanduser("~"), ".config"
    )
    return os.path.join(base, "plasma-org.kde.plasma.desktop-appletsrc")


def plasmashell_running():
    try:
        pids = os.listdir("/proc")
    except OSError:
        return False
    for pid in pids:
        if not pid.isdigit():
            continue
        try:
            with open("/proc/%s/comm" % pid, "r") as fh:
                if fh.read().strip() == "plasmashell":
                    return True
        except OSError:
            continue
    return False


def parse_sections(lines):
    """Return [{header, hline, body_start, body_end}] (body_end exclusive)."""
    headers = []
    for i, line in enumerate(lines):
        m = HEADER_RE.match(line)
        if m:
            headers.append((i, m.group(1)))
    sections = []
    for k, (i, name) in enumerate(headers):
        end = headers[k + 1][0] if k + 1 < len(headers) else len(lines)
        sections.append(
            {"header": name, "hline": i, "body_start": i + 1, "body_end": end}
        )
    return sections


def last_nonempty(lines, start, end):
    for i in range(end - 1, start - 1, -1):
        if lines[i].strip():
            return i
    return start - 1


def main(argv):
    force = "--force" in argv
    args = [a for a in argv[1:] if a != "--force"]
    path = args[0] if args else default_path()

    if not os.path.exists(path):
        print("muyu-tray-battery-pct: %s missing, nothing to do" % path)
        return 0
    # The guard only makes sense for the live config: an explicit path is an
    # offline file (tests, repairs) and is safe to edit either way.
    if not args and plasmashell_running() and not force:
        print(
            "muyu-tray-battery-pct: plasmashell is running (it rewrites the "
            "file on exit); skipping. Pass --force to patch anyway."
        )
        return 0

    with open(path, "r", encoding="utf-8") as fh:
        text = fh.read()
    lines = text.splitlines()
    sections = parse_sections(lines)
    by_name = {s["header"]: s for s in sections}

    # Collect battery applets (only leaf applet sections, not their children).
    batteries = []
    for s in sections:
        if not APPLET_RE.match("[" + s["header"] + "]"):
            continue
        body = lines[s["body_start"] : s["body_end"]]
        if any(l.strip() == "plugin=" + PLUGIN for l in body):
            batteries.append(s["header"])

    edits = []  # (insert_at, [new lines], description)
    for applet in batteries:
        gen_name = applet + "][Configuration][General"
        cfg_name = applet + "][Configuration"
        gen = by_name.get(gen_name)
        cfg = by_name.get(cfg_name)

        if gen is not None:
            body = [l.strip() for l in lines[gen["body_start"] : gen["body_end"]]]
            if any(l.startswith(KEY + "=") for l in body):
                continue  # already present (true or explicit false)
            at = last_nonempty(lines, gen["body_start"], gen["body_end"]) + 1
            edits.append((at, [KEY + "=true"], "[%s] add %s=true" % (gen_name, KEY)))
        elif cfg is not None:
            at = last_nonempty(lines, cfg["body_start"], cfg["body_end"]) + 1
            edits.append(
                (
                    at,
                    ["", "[" + gen_name + "]", KEY + "=true"],
                    "[%s] create section with %s=true" % (gen_name, KEY),
                )
            )
        else:
            at = None
            for s in sections:
                if s["header"] == applet:
                    at = last_nonempty(lines, s["body_start"], s["body_end"]) + 1
                    break
            if at is None:
                continue
            edits.append(
                (
                    at,
                    ["", "[" + gen_name + "]", KEY + "=true"],
                    "[%s] create section with %s=true" % (gen_name, KEY),
                )
            )

    if not edits:
        if batteries:
            print(
                "muyu-tray-battery-pct: battery applet(s) [%s] already carry "
                "%s; nothing to change" % ("], [".join(batteries), KEY)
            )
        else:
            print("muyu-tray-battery-pct: no %s applet found; nothing to do" % PLUGIN)
        return 0

    # Apply bottom-up so earlier line indexes stay valid.
    for at, new_lines, desc in sorted(edits, key=lambda e: e[0], reverse=True):
        lines[at:at] = new_lines
        print("muyu-tray-battery-pct: %s" % desc)

    new_text = "\n".join(lines)
    if not new_text.endswith("\n"):
        new_text += "\n"
    # Collapse blank-line runs left behind by inserting a new section so the
    # layout stays in the one-blank-line-per-section style Plasma writes.
    new_text = re.sub(r"\n{3,}", "\n\n", new_text)
    tmp = path + ".muyu-tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(new_text)
    os.replace(tmp, path)
    print("muyu-tray-battery-pct: wrote %s" % path)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except Exception as exc:  # never break login
        print("muyu-tray-battery-pct: error: %r" % (exc,))
        sys.exit(0)
