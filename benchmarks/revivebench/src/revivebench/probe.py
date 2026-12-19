"""Metadata-only GitHub candidate probe; never clones repositories."""

from __future__ import annotations

import argparse
import json
import urllib.parse
import urllib.request
from typing import Any

OSI = {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "GPL-2.0", "GPL-3.0", "LGPL-2.1", "MPL-2.0", "ISC"}


def github_search(topic: str, since: str, until: str, token: str | None = None) -> list[dict[str, Any]]:
    q = f"topic:{topic} created:{since}-01-01..{until}-12-31"
    u = "https://api.github.com/search/repositories?" + urllib.parse.urlencode({"q": q, "per_page": 100})
    req = urllib.request.Request(
        u, headers={"Accept": "application/vnd.github+json", **({"Authorization": "Bearer " + token} if token else {})}
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        payload = json.load(r)
    items = payload.get("items", []) if isinstance(payload, dict) else []
    return [item for item in items if isinstance(item, dict)]


def candidate(item: dict[str, Any]) -> dict[str, Any]:
    lic = (item.get("license") or {}).get("spdx_id") or "NOASSERTION"
    # Search metadata cannot prove a repository's death reason. Keep candidates
    # ineligible until a maintainer adds pinned commit evidence to the dataset.
    machine_evidence: list[str] = []
    return {
        "repo": item.get("full_name", ""),
        "commit_pinned": "",
        "license": lic,
        "stars_at_pin": item.get("stargazers_count", 0),
        "last_activity": item.get("updated_at"),
        "death_reasons": [],
        "size_mb": 0,
        "has_tests": False,
        "has_ci": False,
        "has_dockerfile": False,
        "python_requires_evidence": "",
        "notes": "metadata candidate only; pin, license snapshot and machine death evidence required",
        "machine_evidence": machine_evidence,
        "eligible": lic in OSI and bool(machine_evidence),
        "candidate": True,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--topic", required=True)
    p.add_argument("--since", required=True)
    p.add_argument("--until", required=True)
    p.add_argument("--out", default="candidates.jsonl")
    a = p.parse_args(argv)
    try:
        xs = github_search(a.topic, a.since, a.until)
    except Exception as e:
        p.error(f"GitHub API unavailable: {e}")
    with open(a.out, "w", encoding="utf-8", newline="\n") as f:
        for i in xs:
            f.write(json.dumps(candidate(i), sort_keys=True) + "\n")
    return 0
