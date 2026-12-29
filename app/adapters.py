"""The two parts to swap for production: where scores come from and where alerts go."""
import json
import logging
import os
from pathlib import Path

import httpx

DATA = Path(__file__).parent.parent / "data"
log = logging.getLogger("alerts")


class MatchFinished(Exception):
    pass


class ReplayProvider:
    """Plays a recorded match, one snapshot per poll.

    A live provider needs the same `fetch()`, returning the same dictionary shape.
    """

    def __init__(self, match_id):
        self.frames = iter(json.loads((DATA / f"{match_id}.json").read_text()))

    async def fetch(self) -> dict:
        try:
            frame = next(self.frames)
        except StopIteration:
            raise MatchFinished
        if "error" in frame:
            raise ConnectionError(frame["error"])
        return frame


class LogNotifier:
    async def send(self, event):
        log.warning("ALERT %s", event["text"])


class NtfyNotifier:
    """Real phone push through an ntfy topic, e.g. NTFY_URL=https://ntfy.sh/<private-topic>"""

    def __init__(self, url):
        self.url = url

    async def send(self, event):
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(self.url, content=event["text"].encode(),
                                  headers={"Title": "Cricket alert"})
            r.raise_for_status()


def default_notifier():
    url = os.getenv("NTFY_URL")
    return NtfyNotifier(url) if url else LogNotifier()
