"""Pure change detection: (previous state, scoreboard snapshot) -> new events.

No I/O here, so every awkward feed case can be unit tested.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Optional


@dataclass(frozen=True)
class Snapshot:
    innings: int
    over: int  # completed overs, so 4.2 on the scoreboard is over=4, ball=2
    ball: int
    batters: tuple[str, ...]
    bowler: Optional[str]
    score: str = ""

    @property
    def position(self):
        return (self.innings, self.over, self.ball)

    @classmethod
    def from_dict(cls, d):
        return cls(d["innings"], d["over"], d["ball"], tuple(d.get("batters") or ()),
                   d.get("bowler"), d.get("score", ""))


@dataclass(frozen=True)
class Event:
    key: str  # unique per match; the database refuses a second copy
    kind: str  # new_batter | new_bowler | both
    text: str


@dataclass
class Rules:
    alert_on: str = "either"  # either | both (batter and bowler change within one over)
    bowler_rule: str = "every_over"  # every_over | first_spell (first time bowling this innings)
    confirm_polls: int = 2  # a change must appear in this many accepted polls


@dataclass
class State:
    position: tuple[int, int, int] = (0, 0, 0)
    batters_seen: list[str] = field(default_factory=list)
    bowlers_seen: list[str] = field(default_factory=list)
    bowler: str | None = None
    bowler_over: int = -1  # last over whose bowler is confirmed
    pending: dict[str, int] = field(default_factory=dict)
    unpaired: dict[str, list] = field(default_factory=dict)  # kind -> [over, name]

    @classmethod
    def from_dict(cls, d):
        return cls(**{**d, "position": tuple(d["position"])})

    to_dict = asdict


def _bowler_changed(state: State, s: Snapshot) -> bool:
    if not s.bowler or s.over <= state.bowler_over:
        return False  # same over: a mid-over injury replacement did not start it
    if s.bowler != state.bowler:
        return True
    # Same name as the last confirmed over. Nobody bowls two overs in a row, so one
    # over later this is a lagging feed. After a longer gap it can be genuine.
    return s.over - state.bowler_over > 1 and s.ball > 0


def detect(state: State, s: Snapshot, rules: Rules) -> list[Event]:
    """Update `state` in place and return the confirmed events."""
    if s.position < state.position:
        return []  # stale or out-of-order response
    if s.innings != state.position[0]:
        state.batters_seen, state.bowlers_seen = [], []
        state.bowler, state.bowler_over = None, -1
        state.pending, state.unpaired = {}, {}
    state.position = s.position

    # The opening pair and first bowler we see are the baseline, not changes.
    if len(state.batters_seen) < 2:
        for name in s.batters:
            if name not in state.batters_seen and len(state.batters_seen) < 2:
                state.batters_seen.append(name)
    if state.bowler is None and s.bowler:
        state.bowler, state.bowler_over = s.bowler, s.over
        state.bowlers_seen.append(s.bowler)

    candidates = [("new_batter", n) for n in s.batters if n not in state.batters_seen]
    if _bowler_changed(state, s):
        candidates.append(("new_bowler", s.bowler))

    pending, events = {}, []
    for kind, name in candidates:
        tag = f"{kind}:{name}:{s.over if kind == 'new_bowler' else ''}"
        count = state.pending.get(tag, 0) + 1
        if count < rules.confirm_polls:
            pending[tag] = count
            continue
        if kind == "new_batter":
            state.batters_seen.append(name)
            event = Event(f"{s.innings}:batter:{name}", kind, f"New batter: {name}")
        else:
            first = name not in state.bowlers_seen
            state.bowler, state.bowler_over = name, s.over
            if first:
                state.bowlers_seen.append(name)
            elif rules.bowler_rule == "first_spell":
                continue
            event = Event(f"{s.innings}:over:{s.over}", kind,
                          f"New bowler: {name} starts over {s.over + 1}")
        if rules.alert_on == "either":
            events.append(event)
        else:
            events += _pair(state, s, kind, name)
    state.pending = pending
    return events


def _pair(state: State, s: Snapshot, kind: str, name: str) -> list[Event]:
    other = "new_bowler" if kind == "new_batter" else "new_batter"
    match = state.unpaired.get(other)
    if match and s.over - match[0] <= 1:
        names = {kind: name, other: match[1]}
        state.unpaired = {}
        return [Event(f"{s.innings}:both:{names['new_batter']}", "both",
                      f"New batter {names['new_batter']} and new bowler {names['new_bowler']}")]
    state.unpaired[kind] = [s.over, name]
    return []
