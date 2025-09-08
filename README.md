# Team Rekha Telegram Bot (Groups)

This bot:
- Sends an **off-hours** auto-reply in **groups** (outside 10:00–19:00 IST), **once per group per day**.
- Sends an **in-hours 15-minute inactivity** auto-reply in **groups** (toggle via `.env`), **once per group per day**.
- Provides a practical **/unread** and **/resolve <chat_id>** queue to track groups needing a human follow-up.

## Quick Start

```bash
python -m venv .venv
# macOS/Linux
source .venv/bin/activate
# Windows (PowerShell)
# .venv\Scripts\Activate.ps1

pip install -r requirements.txt
cp .env.example .env   # fill BOT_TOKEN
python bot.py
```

### .env
- `GROUPS_ONLY=true` → the bot acts only in groups (recommended).
- `IN_HOURS_INACTIVITY_IN_GROUPS=true` → enables the 15-minute in-hours message in groups.
- Hours are **Asia/Kolkata** by default; change via `TIMEZONE` if needed.

### Commands
- `/start` : Show config
- `/status` : Status for current group
- `/unread` : List groups that need a human reply (optionally restricted via `ADMIN_IDS`)
- `/resolve <chat_id>` : Mark a group as handled

### Notes
- Telegram bots **cannot mark chats unread**. `/unread` queue is the standard workaround.
- If you need DM support too, set `GROUPS_ONLY=false` in `.env`.
