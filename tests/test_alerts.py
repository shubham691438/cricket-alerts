import asyncio
import json

import pytest

from app.adapters import DATA, ReplayProvider
from app.detector import Rules, Snapshot, State, detect
from app.store import Store
from app.worker import run_job

EXPECTED = [
    "New bowler: D. Marsh starts over 2",
    "New bowler: A. Flint starts over 3",
    "New batter: K. Stone",
    "New bowler: S. Croft starts over 4",
    "New batter: J. Reed",
    "New bowler: D. Marsh starts over 5",
    "New batter: N. Birch",
    "New bowler: J. Reed starts over 2",
]


def snap(over, ball, batters="AB", bowler="X", innings=1):
    return Snapshot(innings, over, ball, tuple(batters), bowler)


def run(*snaps, **rules):
    state = State()
    return [e.text for s in snaps for e in detect(state, s, Rules(**{"confirm_polls": 1, **rules}))]


class Recorder:
    def __init__(self, fail_first=0):
        self.sent, self.fail = [], fail_first

    async def send(self, event):
        if self.fail:
            self.fail -= 1
            raise ConnectionError("push service down")
        self.sent.append(event["text"])


def new_job(store, **rules):
    return store.create_job("sample_match", {"interval": 0, "rules": rules})


def test_strike_rotation_is_not_a_new_batter():
    assert run(snap(0, 1, "AB"), snap(0, 2, "BA")) == []


def test_starting_mid_match_does_not_alert_for_current_players():
    assert run(snap(12, 3), snap(12, 4)) == []


def test_lagging_bowler_waits_for_the_real_name():
    assert run(snap(0, 6), snap(1, 0), snap(1, 1, bowler="Y")) == ["New bowler: Y starts over 2"]


def test_mid_over_replacement_is_not_a_new_over():
    assert run(snap(0, 2), snap(0, 3, bowler="Y")) == []


def test_stale_response_is_ignored():
    assert run(snap(3, 2), snap(2, 5, "AC", "Z")) == []


def test_overturned_wicket_is_not_alerted():
    assert run(snap(0, 1), snap(0, 2, "AC"), snap(0, 2, "AB"), confirm_polls=2) == []


def test_same_bowler_after_missed_over_is_detected():
    assert run(snap(0, 6), snap(2, 1)) == ["New bowler: X starts over 3"]


def test_first_spell_rule_skips_returning_bowlers():
    feed = [snap(0, 1), snap(1, 1, bowler="Y"), snap(2, 1), snap(3, 1, bowler="Z")]
    assert run(*feed, bowler_rule="first_spell") == [
        "New bowler: Y starts over 2", "New bowler: Z starts over 4"]


def test_both_rule_needs_a_batter_and_bowler_change():
    feed = [snap(0, 1), snap(1, 1, bowler="Y"), snap(1, 4, "AC", "Y"), snap(5, 1, "AC", "Z")]
    assert run(*feed, alert_on="both") == ["New batter C and new bowler Y"]


def test_full_replay_sends_each_alert_once(tmp_path):
    store, phone = Store(tmp_path / "t.db"), Recorder()
    job = new_job(store)
    asyncio.run(run_job(store, ReplayProvider("sample_match"), phone, job))
    assert phone.sent == EXPECTED
    assert store.job(job)["status"] == "finished"


@pytest.mark.parametrize("stop_at", range(1, len(json.loads((DATA / "sample_match.json").read_text()))))
def test_restart_at_any_poll_neither_loses_nor_repeats(tmp_path, stop_at):
    phone, path = Recorder(), tmp_path / "t.db"

    class Interrupted(ReplayProvider):
        polls = 0

        async def fetch(self):
            if self.polls == stop_at:
                raise asyncio.CancelledError
            self.polls += 1
            return await super().fetch()

    store = Store(path)
    job = new_job(store)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(run_job(store, Interrupted("sample_match"), phone, job))
    store.db.close()
    # New process: same database, and the feed replays from the beginning.
    asyncio.run(run_job(Store(path), ReplayProvider("sample_match"), phone, job))
    assert phone.sent == EXPECTED


def test_failed_push_is_retried(tmp_path):
    store, phone = Store(tmp_path / "t.db"), Recorder(fail_first=3)
    asyncio.run(run_job(store, ReplayProvider("sample_match"), phone, new_job(store)))
    assert phone.sent == EXPECTED


def test_jobs_are_independent(tmp_path):
    store, phone = Store(tmp_path / "t.db"), Recorder()
    good, bad = new_job(store), new_job(store)

    class Broken:
        async def fetch(self):
            raise ConnectionError("down")

    async def both():
        broken = asyncio.create_task(run_job(store, Broken(), phone, bad))
        await run_job(store, ReplayProvider("sample_match"), phone, good)
        broken.cancel()

    asyncio.run(both())
    assert phone.sent == EXPECTED
    assert "down" in store.job(bad)["error"]


def test_published_demo_matches_the_detector():
    from build_demo import ROOT, record

    steps = json.loads((ROOT / "docs/replay.json").read_text())
    assert steps == record()
    assert [e for s in steps for e in s.get("events", [])] == EXPECTED
