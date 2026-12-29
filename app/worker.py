"""One independent asyncio task per match job."""
import asyncio
import logging

from .adapters import MatchFinished
from .detector import Rules, Snapshot, State, detect

log = logging.getLogger("worker")


async def deliver(store, notifier, job_id):
    """Send saved alerts. A failed send stays unsent and is retried on the next poll."""
    for event in store.events(job_id, unsent=True):
        try:
            await notifier.send(event)
        except Exception as e:
            log.warning("send failed, will retry: %s", e)
            return
        store.mark_sent(event["id"])


async def run_job(store, provider, notifier, job_id):
    job = store.job(job_id)
    state, interval = State.from_dict(job["state"]), job["config"]["interval"]
    state.pending.clear()  # polls from before a restart are not consecutive with new ones
    rules = Rules(**job["config"]["rules"])
    failures = 0
    try:
        while True:
            try:
                raw = await provider.fetch()
                events = detect(state, Snapshot.from_dict(raw), rules)
                store.save_poll(job_id, state, raw, events)
                failures = 0
            except MatchFinished:
                await deliver(store, notifier, job_id)
                store.set_status(job_id, "finished")
                return
            except Exception as e:  # provider outage or bad payload: keep the job alive
                failures += 1
                store.set_status(job_id, "running", f"{type(e).__name__}: {e}")
            await deliver(store, notifier, job_id)
            await asyncio.sleep(min(interval * 2 ** failures, 60))
    except Exception as e:
        log.exception("job %s crashed", job_id)
        store.set_status(job_id, "failed", str(e))
