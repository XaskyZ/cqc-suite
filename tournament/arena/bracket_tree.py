# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Tree layout of a bracket: boxes and connector lines computed on the server and drawn as one inline SVG
(attributes only, so the page's content security policy is not touched)."""
from .models import Match

W, H = 260, 94          # match box
GAP_X, PITCH = 60, 110   # distance between columns, vertical step of one box slot
LEFT, TOP = 16, 40
HIDDEN = (Match.Resolution.BYE, Match.Resolution.EMPTY)
BRACKET_TITLES = {"upper": "Верхняя сетка", "lower": "Нижняя сетка", "final": "Гранд-финал", "reset": "Гранд-финал"}


def _short(text, n=26):
    return text if len(text) <= n else text[: n - 1] + "…"


def _slot(match, side):
    name = match.side_name(side)
    if name:
        return name
    source = getattr(match, f"source_{side}")
    if source is None:
        return "Команда определится"
    outcome = "Проигравший" if getattr(match, f"source_{side}_outcome") == "loser" else "Победитель"
    return f"{outcome} {source.key}"


def _visible_sources(match, by_id):
    """Visible matches that feed this one with their winner; byes and empty nodes are looked through."""
    found = []
    for side in ("a", "b"):
        source = by_id.get(getattr(match, f"source_{side}_id"))
        if source is None or getattr(match, f"source_{side}_outcome") != "winner":
            continue
        if source.resolution in HIDDEN:
            found.extend(_visible_sources(source, by_id))
        else:
            found.append(source)
    return found


def _place(group, links, ys, column_of=None, order_key=None):
    """Columns (by round unless column_of says otherwise); a match sits at the middle of its feeders,
    boxes never overlap. Returns column key -> column number."""
    column_of = column_of or {m.pk: m.round for m in group}
    order_key = order_key or (lambda m: (m.index, m.pk))
    columns = {}
    for match in group:
        columns.setdefault(column_of[match.pk], []).append(match)
    order = sorted(columns)
    for key in order:
        wanted = []
        for match in sorted(columns[key], key=order_key):
            feeders = [ys[s.pk] for s in links[match.pk] if s.pk in ys]
            # whole pixels: templates localize floats («832,0»), which SVG attributes reject
            wanted.append((sum(feeders) // len(feeders) if feeders else None, match))
        floor = None
        for number, (y, match) in enumerate(wanted):
            y = number * PITCH if y is None else y
            if floor is not None and y < floor:
                y = floor
            ys[match.pk] = y
            floor = y + PITCH
    return {k: i for i, k in enumerate(order)}


def _depth(group, links):
    """Upper bracket column = how many real games come before this one. A second-round match whose
    teams both came through byes stands in the first column, next to the games played at the same time."""
    depth = {}
    for match in sorted(group, key=lambda m: m.round):
        depth[match.pk] = max((depth[s.pk] + 1 for s in links[match.pk] if s.pk in depth), default=0)
    return depth


def build(all_matches, url_for):
    """Boxes, connector lines and captions of the bracket, or None when there is nothing to draw."""
    all_by_id = {m.pk: m for m in all_matches}
    if all_matches and not hasattr(all_matches[0], "eta"):
        from .eta import annotate
        annotate(all_matches, all_matches)
    visible = [m for m in all_matches if m.resolution not in HIDDEN and not (m.bracket == "reset" and not m.active)]
    if not visible:
        return None
    shown = {m.pk for m in visible}
    links = {m.pk: [s for s in _visible_sources(m, all_by_id) if s.pk in shown] for m in visible}
    groups = {name: [m for m in visible if m.bracket == name] for name in ("upper", "lower", "final", "reset")}
    ys, col = {}, {}
    upper_depth = _depth(groups["upper"], links)
    sizes = {}
    for m in all_matches:
        if m.bracket == "upper":
            sizes[m.round] = sizes.get(m.round, 0) + 1
    upper_cols = _place(groups["upper"], links, ys, upper_depth,
                        lambda m: ((m.index - 1) / sizes[m.round], m.round, m.pk))  # place in the full bracket, top to bottom
    for m in groups["upper"]:
        col[m.pk] = upper_cols[upper_depth[m.pk]]
    upper_bottom = max((ys[m.pk] for m in groups["upper"]), default=-PITCH) + PITCH
    lower_ys = {}
    lower_cols = _place(groups["lower"], links, lower_ys)
    lower_top = upper_bottom + 48 if groups["upper"] else 0
    for m in groups["lower"]:
        ys[m.pk] = lower_ys[m.pk] + lower_top
        col[m.pk] = lower_cols[m.round]
    start = max([len(upper_cols), len(lower_cols)])
    tail = groups["final"] + groups["reset"]
    tail_ys = dict(ys)
    tail_cols = _place(sorted(tail, key=lambda m: (m.bracket == "reset", m.round, m.index)), links, tail_ys)
    for m in tail:
        ys[m.pk] = tail_ys[m.pk]
        col[m.pk] = start + (1 if m.bracket == "reset" else 0)
    boxes, paths, titles = [], [], []
    for m in visible:
        x, y = LEFT + col[m.pk] * (W + GAP_X), TOP + ys[m.pk]
        rows = []
        for n, side in enumerate(("a", "b")):
            team_id = getattr(m, f"team_{side}_id")
            rows.append({"name": _short(_slot(m, side)), "score": getattr(m, f"score_{side}"), "known": bool(team_id or getattr(m, f"team_{side}_name")), "team_id": team_id,
                         "win": m.side_won(side), "y": y + 24 + n * 35, "text_y": y + 47 + n * 35})
        boxes.append({"match": m, "x": x, "y": y, "w": W, "h": H, "href": url_for(m), "rows": rows,
                      "key_y": y + 17, "row_h": 34, "stream_x": x + 104, "stream_y": y + 4, "stream_text_x": x + 139, "score_x": x + W - 10, "name_x": x + 10, "row_w": W - 2, "row_x": x + 1})
        for source in links[m.pk]:
            sx, sy = LEFT + col[source.pk] * (W + GAP_X) + W, TOP + ys[source.pk] + H // 2
            mid = x - GAP_X // 2
            paths.append(f"M{sx} {sy} H{mid} V{y + H // 2} H{x}")
    for name, items in (("upper", groups["upper"]), ("lower", groups["lower"])):
        if items:
            titles.append({"x": LEFT, "y": TOP + min(ys[m.pk] for m in items) - 16, "text": BRACKET_TITLES[name]})
    if tail:
        top = min(ys[m.pk] for m in tail)
        titles.append({"x": LEFT + start * (W + GAP_X), "y": TOP + top - 16, "text": BRACKET_TITLES["final"]})
    width = LEFT * 2 + (max(col.values()) + 1) * W + max(col.values()) * GAP_X
    height = TOP + max(ys.values()) + H + 16
    return {"boxes": boxes, "paths": paths, "titles": titles, "width": width, "height": height}
