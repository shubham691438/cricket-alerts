# Cricket change alerts

**[Try the live demo](https://shubham691438.github.io/cricket-alerts/)**

A FastAPI prototype that watches a cricket scoreboard and sends an alert when a new batter
comes in or a new bowler starts an over. It replays a fictional match, so no API key is needed.

![Demo](demo.png)

## Run it

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app
```

Open http://127.0.0.1:8000 and click **Replay match**. API docs are at `/docs`.
Run the tests with `.venv/bin/pytest`.

The live demo plays back recorded detector output. Run `.venv/bin/python build_demo.py` to refresh it.

## Feed problems it handles

| Problem | Behaviour |
|---|---|
| Batters swap ends | No alert |
| Feed still shows the previous bowler | Waits for the new name |
| Old response arrives late | Ignored |
| Wicket shown for one poll, then overturned | No alert (`confirm_polls`) |
| Feed or push service fails | Job stays alive and retries |
| App restarts | Resumes from saved state without repeating saved events |

## Options

- `alert_on`: `either`, or `both` for one alert when the two changes happen within an over
- `bowler_rule`: `every_over`, or `first_spell` for a bowler's first over of the innings
- `NTFY_URL`: send real phone notifications through an [ntfy](https://ntfy.sh) topic

## Limits

- No live score provider is connected. Add one by implementing `fetch()` in `app/adapters.py`.
- If the app dies after a push is accepted but before that is saved, that one alert can repeat.
- Jobs run inside one server process, so run a single worker.
