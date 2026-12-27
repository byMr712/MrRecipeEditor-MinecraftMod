#!/usr/bin/env python3
"""Run Chrome on a dedicated profile with remote debugging enabled for CurseForge auth."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

PORT = 9222
CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
# Reuse the existing signed-in author console profile.
DST = Path(os.environ["LOCALAPPDATA"]) / "AtlasMapExtended" / "cf_real"

PING_JS = """
const done = arguments[arguments.length - 1];
fetch('https://authors.curseforge.com/_api/project-members/project-titles',
      {credentials: 'include'})
  .then(async r => done({status: r.status, ct: r.headers.get('content-type') || '',
                         body: (await r.text()).slice(0, 160)}))
  .catch(e => done({status: 0, ct: '', body: String(e)}));
"""


def chrome_running() -> int:
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq chrome.exe", "/NH"],
                         capture_output=True, text=True, timeout=20).stdout
    return out.lower().count("chrome.exe")


def port_alive() -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def ensure_profile() -> None:
    (DST / "Default").mkdir(parents=True, exist_ok=True)
    print(f"profile: {DST} (sign in once; the session persists)", flush=True)


def launch() -> bool:
    subprocess.Popen([
        str(CHROME),
        f"--remote-debugging-port={PORT}",
        f"--user-data-dir={DST}",
        "--no-first-run", "--no-default-browser-check",
        "--disable-extensions",
        "https://authors.curseforge.com/",
    ])
    for _ in range(90):
        if port_alive():
            return True
        time.sleep(1)
    return False


def attach_verify() -> int:
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options

    opts = Options()
    opts.debugger_address = f"127.0.0.1:{PORT}"
    driver = webdriver.Chrome(options=opts)
    driver.set_script_timeout(120)
    result = {"status": 0, "ct": "", "body": ""}
    for _ in range(40):
        result = driver.execute_async_script(PING_JS)
        if result.get("status") == 200 and "json" in (result.get("ct") or ""):
            print(f"SIGNED IN: {result['body']}", flush=True)
            return 0
        time.sleep(2)
    print(f"NOT SIGNED IN: {result}", file=sys.stderr, flush=True)
    return 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--wait", type=float, default=600)
    args = parser.parse_args()

    if not args.check:
        running = chrome_running()
        if running:
            print(f"Chrome is running ({running}). Close all windows; waiting...", flush=True)
        deadline = time.time() + args.wait
        while time.time() < deadline and chrome_running():
            time.sleep(2)
        if chrome_running():
            print("Chrome is still running.", file=sys.stderr, flush=True)
            return 1
        ensure_profile()
        if not launch():
            print("DevTools port did not open.", file=sys.stderr, flush=True)
            return 1

    return attach_verify()


if __name__ == "__main__":
    raise SystemExit(main())
