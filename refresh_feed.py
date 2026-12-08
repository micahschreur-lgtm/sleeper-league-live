#!/usr/bin/env python3
"""Publish read-only Sleeper league snapshots from the user's verified Apps Script feed.

No Google Drive connector, Sleeper API key, or GitHub personal access token required.
Runs inside GitHub Actions, which commits the output JSON files to the public repo.
"""

from __future__ import annotations

import json
import os
import pathlib
import time
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

FEED_URL = os.environ.get(
    "SLEEPER_FEED_URL",
    "https://script.google.com/macros/s/AKfycbzSxTIwRy8YtMphcbE8e00q_Hzm6lD9PLF-4U77AsHZIGEsVzzMPIzpWJiRAAlsKq7r-g/exec",
)
LEAGUE_ID = "1387638477616607232"
MY_ROSTER_ID = 2
OUTPUT_DIR = pathlib.Path("data")


def feed_url(view: str) -> str:
    parts = urlsplit(FEED_URL)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query["view"] = view
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def fetch(view: str) -> dict:
    url = feed_url(view)
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            req = Request(url, headers={"User-Agent": "Mozilla/5.0 (SleeperLeagueSync/1.0)", "Accept": "application/json"})
            with urlopen(req, timeout=150) as response:
                raw = response.read(12_000_000)
            response_obj = json.loads(raw)
            if not isinstance(response_obj, dict):
                raise ValueError(f"The {view} feed did not return a JSON object")
            if response_obj.get("ok") is not True:
                raise RuntimeError(f"The {view} feed reported an error: {response_obj.get('error', response_obj)}")
            league = response_obj.get("league") or {}
            if str(league.get("league_id")) != LEAGUE_ID:
                raise ValueError(f"Unexpected league for {view}: {league.get('league_id')}")
            return response_obj
        except Exception as exc:
            last_error = exc
            if attempt < 2:
                print(f"Attempt {attempt + 1} for {view} failed: {exc}. Retrying...")
                time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"Could not retrieve {view} feed after three attempts") from last_error


def write_json(filename: str, obj: dict) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUTPUT_DIR / filename
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    temp.replace(path)
    print(f"Wrote {path} ({path.stat().st_size:,} bytes)")


def main() -> None:
    summary = fetch("summary")
    available = fetch("available")
    team_micah = summary.get("team_micah") or {}
    if int(team_micah.get("roster_id", -1)) != MY_ROSTER_ID:
        raise ValueError("Roster #2 for Team Micah was not present; refusing to publish")
    players = available.get("available_players")
    if not isinstance(players, list) or not players:
        raise ValueError("No available players returned; refusing to publish an empty snapshot")
    if any(player.get("slot") != "FA" for player in players):
        raise ValueError("Some available-player records are not marked FA; refusing to publish")

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    meta = {"published_at_utc": now, "source": "Sleeper API via read-only Apps Script feed", "league_id": LEAGUE_ID}
    league_info = summary.get("league", {})

    write_json("status.json", {
        **meta,
        "ok": True,
        "league_name": league_info.get("name"),
        "season": league_info.get("season"),
        "week": league_info.get("week"),
        "team_roster_id": MY_ROSTER_ID,
        "free_agent_count": len(players),
        "data_fetched_at_utc": summary.get("fetched_at_utc"),
    })
    write_json("team_micah.json", {
        **meta, "league": league_info, "team_micah": team_micah,
    })
    write_json("all_rosters.json", {
        **meta, "league": {"name": league_info.get("name"), "week": league_info.get("week"), "roster_positions": league_info.get("roster_positions")},
        "standings": summary.get("standings", []),
        "all_rosters": summary.get("all_rosters", []),
    })
    write_json("top_free_agents.json", {
        **meta,
        "sort_order": "Sleeper trending adds (24h), then Sleeper search rank. NOT a fantasy projection.",
        "total_unrostered_count": len(players),
        "available_players": players[:150],
    })
    write_json("all_free_agents.json", {
        **meta, "total_unrostered_count": len(players),
        "available_players": players,
    })
    write_json("league_activity.json", {
        **meta,
        "current_week_transactions": summary.get("current_week_transactions", []),
        "current_week_matchups": summary.get("current_week_matchups", []),
    })
    print(f"Success: {league_info.get('name')} / week {league_info.get('week')}, {len(players)} free agents")


if __name__ == "__main__":
    main()
