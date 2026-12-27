#!/usr/bin/env python3
"""Upload [MR] Recipe Editor jars to CurseForge via authors.curseforge.com console API.

Examples:
    py tools\\cf_console.py --list-versions
    py tools\\cf_console.py --version v1.4 --dry-run
    py tools\\cf_console.py --version v1.4
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
import time
from pathlib import Path

PORT = 9222
CHUNK = 5 * 1024 * 1024
JAR_RE = re.compile(
    r"^MrRecipeEditor-(?P<loader>Fabric|NeoForge)-(?P<mc>\d+\.\d+(?:\.\d+)?)-byMr712-v(?P<version>\d+(?:\.\d+)*)\.jar$"
)

VERSIONS_JS = """
const done = arguments[arguments.length - 1];
const projectId = arguments[0];
(async () => {
    try {
        const pr = await fetch(`/_api/projects/${projectId}`, {credentials: 'include'});
        const pjson = await pr.json();
        const gameId = pjson.gameId || 432;
        const classId = pjson.classId || 6;
        const r2 = await fetch(`/_api/project-files/${projectId}/create-project-file-form-data?gameId=${gameId}&classId=${classId}`, {credentials: 'include'});
        const fd = await r2.json();
        if (fd && Array.isArray(fd.versionsData) && fd.versionsData.length > 0) {
            done(JSON.stringify({source: 'form-data', data: fd}));
            return;
        }
        const r1 = await fetch(`/_api/project-files/${projectId}/get-game-versions`, {credentials: 'include'});
        const t1 = await r1.text();
        let items = [];
        try { items = JSON.parse(t1); } catch (e) {}
        done(JSON.stringify({source: 'get-game-versions', items}));
    } catch (e) {
        done(JSON.stringify({err: String(e)}));
    }
})();
"""

UPLOAD_JS = """
const done = arguments[arguments.length - 1];
const projectId = arguments[0];
const meta = arguments[1];
const chunks = arguments[2];
(async () => {
    const details = await fetch(`/_api/project-files/${projectId}/upload-file-details`, {
        method: 'POST',
        credentials: 'include',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(meta),
    });
    const text = await details.text();
    let parsed = {};
    try { parsed = JSON.parse(text); } catch (e) { parsed = {}; }
    if (!details.ok) {
        done({step: 'details', status: details.status, body: text.slice(0, 500)});
        return;
    }
    const data = parsed.data || parsed;
    const uploadId = data.uploadId;
    if (!uploadId) {
        done({step: 'details', status: details.status, body: text.slice(0, 500)});
        return;
    }
    for (let i = 0; i < chunks.length; i++) {
        const bin = atob(chunks[i]);
        const bytes = new Uint8Array(bin.length);
        for (let k = 0; k < bin.length; k++) bytes[k] = bin.charCodeAt(k);
        const fd = new FormData();
        fd.append('chunkedUploadId', uploadId);
        fd.append('chunkIndex', String(i + 1));
        fd.append('totalChunks', String(chunks.length));
        fd.append('file', new Blob([bytes]), meta.fileName);
        const r = await fetch('/_api/project-files/upload-file-chunk', {
            method: 'POST', credentials: 'include', body: fd,
        });
        const body = await r.text();
        if (!r.ok) {
            done({step: 'chunk', index: i + 1, status: r.status, body: body.slice(0, 500)});
            return;
        }
    }
    done({ok: true, uploadId: uploadId, status: details.status});
})();
"""

RELEASE = {"release": 1, "beta": 2, "alpha": 3}


def load_config() -> dict:
    cfg_path = Path(__file__).with_name("curseforge.json")
    if cfg_path.exists():
        return json.loads(cfg_path.read_text(encoding="utf-8"))
    return {}


def connect():
    import cf_real

    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options

    opts = Options()
    if cf_real.port_alive():
        opts.debugger_address = f"127.0.0.1:{PORT}"
    else:
        print("Launching Chrome directly via Selenium...", flush=True)
        opts.add_argument(f"--user-data-dir={cf_real.DST}")
        opts.add_argument("--no-first-run")
        opts.add_argument("--no-default-browser-check")
        opts.add_argument("--disable-extensions")
    driver = webdriver.Chrome(options=opts)
    driver.set_script_timeout(1800)
    driver.get("https://authors.curseforge.com/")
    for _ in range(30):
        time.sleep(1)
        if "authors.curseforge.com" in (driver.current_url or ""):
            return driver
    raise SystemExit("could not open the author console")


def game_versions(driver, project_id: str) -> dict[str, int]:
    raw = driver.execute_async_script(VERSIONS_JS, project_id)
    parsed = json.loads(raw)
    if parsed.get("err"):
        raise SystemExit(f"game versions failed: {parsed['err']}")
    if parsed.get("source") == "get-game-versions":
        return {(i.get("name") or "").strip().lower(): i.get("value") for i in parsed["items"]}
    out: dict[str, int] = {}
    for group in (parsed.get("data") or {}).get("versionsData", []):
        for entry in group:
            for ch in entry.get("choices", []):
                name = (ch.get("name") or "").strip().lower()
                if name and ch.get("id"):
                    out[name] = ch["id"]
    return out


def ids_for(versions: dict[str, int], mc: str, loader: str) -> list[int]:
    java = "java 25" if mc.startswith("26") else "java 21"
    wanted = [mc.lower(), loader.lower(), "client", java]
    ids = []
    for name in wanted:
        if name not in versions:
            raise SystemExit(f"game version {name!r} not offered; have: {sorted(versions)}")
        ids.append(versions[name])
    return ids


def main() -> int:
    cfg = load_config()
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", default=str(Path.home() / "Documents" / "MrRecipeEditor_all_builds"))
    parser.add_argument("--version", default="v1.4")
    parser.add_argument("--project", default=cfg.get("projectId") or "1726564")
    parser.add_argument("--only", default=None)
    parser.add_argument("--skip", action="append", default=[])
    parser.add_argument("--names", default=None)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--release-type", default="release",
                        choices=["release", "beta", "alpha"])
    parser.add_argument("--changelog", default=None)
    parser.add_argument("--changelog-file", default=None)
    parser.add_argument("--changelog-markdown", action="store_true")
    parser.add_argument("--list-versions", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--sleep", type=float, default=10.0)
    args = parser.parse_args()

    if args.changelog_file:
        changelog = Path(args.changelog_file).read_text(encoding="utf-8")
    else:
        changelog = args.changelog or (
            "v1.4\n"
            "- Added support for Minecraft 26.4 and 26.4.1 (Fabric & NeoForge).\n"
            "- Zero-dependency Fabric builds and clean NeoForge builds (no net.fabricmc stubs).\n"
            "- Fixed 26.4 GUI rendering and title-screen item component binding with unbound tags.\n"
            "- Fixed 1.21/1.21.1 AbstractFurnaceBlockEntityMixin descriptor crash on Fabric.\n"
            "- Fixed missing tag handling (Identifier/ResourceLocation) on 1.21.11-26.3.\n"
            "- Verified all 19 Minecraft versions (1.21-26.4.1) with live client gametests."
        )

    driver = connect()
    versions = game_versions(driver, args.project)
    if args.list_versions:
        for name, value in sorted(versions.items()):
            print(f"  {value:>6}  {name}")
        return 0
    if not versions:
        print("No game versions returned (not signed in?)", file=sys.stderr)
        return 1

    folder = Path(args.dir)
    jars = []
    for jar in sorted(folder.glob("*.jar")):
        m = JAR_RE.match(jar.name)
        if not m or ("v" + m.group("version")) != args.version:
            continue
        if args.only and args.only not in jar.name:
            continue
        if any(text in jar.name for text in args.skip):
            continue
        if args.names:
            wanted = {name.strip() for name in args.names.split(",") if name.strip()}
            if jar.name not in wanted:
                continue
        jars.append((jar, m))
    if args.limit:
        jars = jars[:args.limit]
    if not jars:
        print(f"No {args.version} jars in {folder}", file=sys.stderr)
        return 1

    print(f"Uploading {len(jars)} jars to project {args.project} as {args.version} ({args.release_type})", flush=True)
    failures = 0
    for jar, m in jars:
        mc, loader = m.group("mc"), m.group("loader")
        payload = {
            "fileLength": jar.stat().st_size,
            "fileName": jar.name,
            "displayName": f"[MR] Recipe Editor {loader} {mc} {args.version}",
            "releaseType": RELEASE[args.release_type],
            "gameVersionIds": ids_for(versions, mc, loader),
            "changelog": changelog,
            "changelogType": 5 if args.changelog_markdown else 1,
            "isMarkedForManualRelease": False,
            "parentFileId": None,
            "addedProjectRelations": [],
            "includeDefaultProjectRelations": True,
        }
        if args.dry_run:
            print(f"  {jar.name} -> {payload['displayName']} {payload['gameVersionIds']} (dry run)")
            continue
        data = jar.read_bytes()
        chunks = [base64.b64encode(data[i:i + CHUNK]).decode("ascii")
                  for i in range(0, len(data), CHUNK)]
        result = {}
        for attempt in range(1, 6):
            result = driver.execute_async_script(UPLOAD_JS, str(args.project), payload, chunks)
            if result.get("status") != 429:
                break
            wait = 10 * attempt
            print(f"  {jar.name} throttled (429), retry {attempt}/5 in {wait}s", flush=True)
            time.sleep(wait)
        if result.get("ok"):
            print(f"  {jar.name} -> ok (uploadId {result['uploadId']})", flush=True)
        else:
            failures += 1
            status = result.get("status")
            print(f"  {jar.name} FAILED at {result.get('step')}: "
                  f"{status} {result.get('body','')[:300]}", flush=True)
            if status == 401:
                print("    Session expired. Run: py tools\\cf_real.py  "
                      "and sign in in the Chrome window.", flush=True)
                break
        time.sleep(args.sleep)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
