# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Demo league seed. Player tuple: (role, nickname, discord_id, stars or None).
Real rosters are not published; replace with your own data."""

SEASON = "Сезон 1"


def _team(name, emoji, n):
    roles = ["jungle", "roam", "mid", "exp", "gold"]
    players = [(r, f"{name} {r}", str(100000000000000000 + n * 10 + i), None) for i, r in enumerate(roles)]
    return (name, emoji, players[0][2], players[0][1], players)


TEAMS = {
    "A": [_team("Alpha", "🔥", 1), _team("Bravo", "⚡", 2), _team("Charlie", "🌀", 3), _team("Delta", "🛡", 4)],
    "B": [_team("Echo", "🌒", 5), _team("Foxtrot", "🦊", 6), _team("Golf", "⛳", 7), _team("Hotel", "🏨", 8)],
}
