"""Record what the real detector does with the sample match, for the static demo in docs/."""
import json
from pathlib import Path

from app.detector import Rules, Snapshot, State, detect

ROOT = Path(__file__).parent


def record():
    state, steps = State(), []
    for raw in json.loads((ROOT / "data/sample_match.json").read_text()):
        if "error" in raw:
            steps.append({"note": "Feed timed out. Retrying."})
            continue
        s = Snapshot.from_dict(raw)
        stale, before = s.position < state.position, dict(state.pending)
        events = [e.text for e in detect(state, s, Rules())]
        if stale:
            note = "Old response arrived late. Ignored."
        elif events:
            note = "Change confirmed. Alert sent."
        elif state.pending:
            note = "Change spotted. Waiting for a second poll to confirm it."
        elif before:
            note = "The feed reversed that change. No alert sent."
        elif s.over > state.bowler_over:
            note = "New over, but the feed still shows the previous bowler. Waiting."
        else:
            note = "No change."
        steps.append({"note": note, "events": events, **({} if stale else {"board": raw})})
    return steps


if __name__ == "__main__":
    (ROOT / "docs/replay.json").write_text(json.dumps(record(), indent=1) + "\n")
