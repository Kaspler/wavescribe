# SPDX-License-Identifier: Apache-2.0
"""``guides videos``: the short videos for each screen of the page, from the command line, as the
page lists, downloads and removes them (guide_videos.py). ``download`` is also the child process
the page's download runs. It works on this Mac's files; the page's own download is stopped on
the page, or with ``api stop-guide-videos``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from wavescribe import platform


def _data(args: argparse.Namespace) -> Path:
    from wavescribe.home import DATA_DIR

    return Path(args.data) if args.data else DATA_DIR


def cmd_guide_videos(args: argparse.Namespace) -> int:
    from wavescribe import guide_videos as gv

    data = _data(args)
    action = args.action or "list"
    if action == "download":
        return _download(args, data)
    if action == "remove":
        try:
            freed = gv.remove_downloaded(data)
        except gv.VideoError as e:
            print(f"wavescribe: {e}", file=sys.stderr)
            return 1
        out = {**gv.view(data), "freed_mb": gv.mb(freed)}
        if args.json:
            print(json.dumps(out, ensure_ascii=False))
        elif freed:
            print(f"Removed the downloaded screen videos: {out['freed_mb']} MB freed.")
        else:
            print("There were no downloaded screen videos to remove.")
        return 0
    out = gv.view(data)
    print(json.dumps(out, ensure_ascii=False) if args.json else render(out))
    return 0


def _download(args: argparse.Namespace, data: Path) -> int:
    from wavescribe import guide_videos as gv
    from wavescribe import modelfetch

    manifest = gv.load()
    if manifest is None:
        print(f"wavescribe: {gv.NOT_LISTED}", file=sys.stderr)
        return 1
    registry = gv.SetRegistry(data, manifest)
    code = modelfetch.run(registry, [registry.get(gv.SET_ID)])
    if args.json:
        print(json.dumps(gv.view(data), ensure_ascii=False))
    return code


def render(out: dict[str, Any]) -> str:
    from wavescribe.invocation import typed

    videos = out.get("videos") or []
    if not videos:
        return "No screen videos are listed for this version of Wavescribe."
    here = f"on this {platform.MACHINE}"
    left = f", {out['left_mb']} MB of it to download" if out.get("left_mb") else f", all {here}"
    lines = [
        f"The screen videos: {len(videos)}, {out['total_mb']} MB{left}. Recorded on version "
        f"{out['made_on']} by {out['source']}, under {out['licence']}."
    ]
    for v in videos:
        where = {
            "shipped": f"{here} (it comes with Wavescribe)",
            "downloaded": f"{here} (downloaded)",
        }.get(v.get("where") or "", f"not {here}")
        earlier = "" if v.get("current", True) else "; recorded on an earlier version"
        lines.append(f"  {v['screen']}: {v['duration_s']:g} s, {v['size_mb']} MB, {where}{earlier}")
    if out.get("left_mb"):
        lines.append(f"Download them: {typed('guides videos download')}")
    if out.get("removable"):
        lines.append(f"Remove the downloaded copy: {typed('guides videos remove')}")
    return "\n".join(lines)


def add_parser(sub: Any) -> None:
    here = f"on this {platform.MACHINE}"
    p = sub.add_parser("guides", help="the guides' short videos for each screen of the page")
    kinds = p.add_subparsers(dest="guides_part", metavar="PART", required=True)
    v = kinds.add_parser(
        "videos",
        help="list, download or remove the short videos for each screen",
        description="The short videos beside the notes on each screen of the page: which this "
        f"version lists and which are {here} (the default), downloading them (only this "
        "reaches the internet), and removing the downloaded copy.",
    )
    v.add_argument(
        "--json",
        action="store_true",
        help="print the listing as one JSON line (docs/AGENT_TOOLS.md)",
    )
    v.add_argument(
        "--data", metavar="DIR", help="the data folder the downloaded copy is in (default `data`)"
    )
    acts = v.add_subparsers(dest="action", metavar="ACTION")
    acts.add_parser("list", help=f"which videos this version lists, and which are {here}")
    d = acts.add_parser("download", help=f"download the videos not {here} (resumes)")
    d.set_defaults(network=True, terms_action="download")
    acts.add_parser("remove", help="remove the downloaded copy (never those that come with it)")
    v.set_defaults(func=cmd_guide_videos)
