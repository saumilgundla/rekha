import os
import logging
from datetime import datetime, timedelta, timezone, date
from zoneinfo import ZoneInfo
from dotenv import load_dotenv
from typing import Dict, Optional, Set

from telegram import Update
from telegram.ext import (
    ApplicationBuilder, ContextTypes, CommandHandler, MessageHandler, filters
)

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
TZ_NAME = os.getenv("TIMEZONE", "Asia/Kolkata")
TZ = ZoneInfo(TZ_NAME)

WORK_START_HOUR = int(os.getenv("WORK_START_HOUR", "10"))
WORK_END_HOUR   = int(os.getenv("WORK_END_HOUR", "19"))

INACTIVITY_MINUTES = int(os.getenv("INACTIVITY_MINUTES", "15"))
COOLDOWN_HOURS     = int(os.getenv("COOLDOWN_HOURS", "6"))

ADMIN_IDS = {
    int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()
}

GROUPS_ONLY = os.getenv("GROUPS_ONLY", "true").lower() == "true"
IN_HOURS_INACTIVITY_IN_GROUPS = os.getenv("IN_HOURS_INACTIVITY_IN_GROUPS", "true").lower() == "true"

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s", level=logging.INFO
)
logger = logging.getLogger("team-rekha-bot")

# ---- State ----
last_user_msg_at: Dict[int, datetime]   = {}  # UTC, last incoming message
last_auto_sent_at: Dict[int, datetime]  = {}  # UTC, last in-hours 15-min auto-ack
last_auto_sent_day: Dict[int, date]     = {}  # local date (IST), daily-cap per chat
pending_chats: Set[int]                 = set()

# ---- Messages (English only) ----
ACK_15MIN = (
    "Hello! We’ve noted your message. "
    "Our team will get back to you shortly.

— Rekha Interiors"
)


ACK_OFF_HOURS = (
    "Hello! Thank you for reaching out to Rekha Interiors.\n"
    "Our team will get back to you shortly, and our working hours are 10AM to 7PM (IST).\n\n"
    "— Rekha Interiors"
)

# ---- Helpers ----
def now_utc() -> datetime:
    return datetime.now(timezone.utc)

def now_local() -> datetime:
    return now_utc().astimezone(TZ)

def is_working_hours(dt_local: Optional[datetime] = None) -> bool:
    if dt_local is None:
        dt_local = now_local()
    return WORK_START_HOUR <= dt_local.hour < WORK_END_HOUR

def human_ts(ts: Optional[datetime]) -> str:
    return ts.astimezone(TZ).strftime("%Y-%m-%d %H:%M:%S %Z") if ts else "—"

def today_local() -> date:
    return now_local().date()

def already_sent_today(chat_id: int) -> bool:
    return last_auto_sent_day.get(chat_id) == today_local()

def record_sent_today(chat_id: int) -> None:
    last_auto_sent_day[chat_id] = today_local()

def ensure_admin(update: Update) -> bool:
    user_id = update.effective_user.id if update.effective_user else None
    return (user_id in ADMIN_IDS) if ADMIN_IDS else True

def is_group_chat(update: Update) -> bool:
    ct = update.effective_chat.type if update.effective_chat else ""
    return ct in ("group", "supergroup")

# ---- Commands ----
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Team Rekha bot is live ✅\n"
        f"Working hours: {WORK_START_HOUR:02d}:00–{WORK_END_HOUR:02d}:00 IST\n"
        f"In-hours inactivity auto-ack after {INACTIVITY_MINUTES} minutes "
        f"({'ON' if IN_HOURS_INACTIVITY_IN_GROUPS else 'OFF'} in groups).\n"
        "Off-hours group auto-reply is enabled (once per group per day).\n"
        "Daily cap: max one auto-message per chat per day.\n"
        "Commands: /status, /unread, /resolve <chat_id>"
    )

async def status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    sent_day = last_auto_sent_day.get(chat_id)
    await update.message.reply_text(
        "📊 Status\n"
        f"Local time: {now_local():%Y-%m-%d %H:%M:%S %Z}\n"
        f"Last user message: {human_ts(last_user_msg_at.get(chat_id))}\n"
        f"Last in-hours auto-ack: {human_ts(last_auto_sent_at.get(chat_id))}\n"
        f"Auto message already sent today: {'Yes' if sent_day == today_local() else 'No'}\n"
        f"In pending queue: {'Yes' if chat_id in pending_chats else 'No'}"
    )

async def unread(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not ensure_admin(update):
        return
    if not pending_chats:
        await update.message.reply_text("No pending chats. 🎉")
        return
    lines = ["📝 Pending chats needing human reply:"]
    for cid in list(pending_chats)[:50]:
        lines.append(f"- chat_id: {cid} | last user msg: {human_ts(last_user_msg_at.get(cid))}")
    if len(pending_chats) > 50:
        lines.append(f"... and {len(pending_chats) - 50} more")
    await update.message.reply_text("\n".join(lines))

async def resolve(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not ensure_admin(update):
        return
    args = context.args or []
    if not args or not args[0].isdigit():
        await update.message.reply_text("Usage: /resolve <chat_id>")
        return
    cid = int(args[0])
    if cid in pending_chats:
        pending_chats.discard(cid)
        await update.message.reply_text(f"Resolved chat_id {cid}. Removed from pending queue.")
    else:
        await update.message.reply_text(f"chat_id {cid} is not in the pending queue.")

# ---- Core message handler ----
async def handle_incoming(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_chat or not update.message:
        return

    # If configured to act only in groups, ignore non-group chats
    if GROUPS_ONLY and not is_group_chat(update):
        return

    chat_id = update.effective_chat.id
    user = update.effective_user
    from_bot = (user.is_bot if user else False)

    # Track last message time
    last_user_msg_at[chat_id] = now_utc()

    # Cancel any prior inactivity job for this chat
    job_name = f"inactivity-{chat_id}"
    for job in context.job_queue.get_jobs_by_name(job_name):
        job.schedule_removal()

    local_now = now_local()
    in_hours = is_working_hours(local_now)

    # --- OFF-HOURS: reply in groups once/day; skip if message is from a bot (including this bot)
    if not in_hours:
        if (not from_bot) and (not already_sent_today(chat_id)):
            try:
                await update.message.reply_text(ACK_OFF_HOURS)
                record_sent_today(chat_id)   # daily cap
                pending_chats.add(chat_id)   # mark for human follow-up
            except Exception as e:
                logger.exception(f"Failed off-hours reply in chat {chat_id}: {e}")
        return

    # --- IN-HOURS: optional 15-min inactivity notice (in groups if enabled)
    if IN_HOURS_INACTIVITY_IN_GROUPS:
        run_at = now_utc() + timedelta(minutes=INACTIVITY_MINUTES)
        context.job_queue.run_once(
            inactivity_check_job, when=run_at, data={"chat_id": chat_id}, name=job_name
        )

# ---- Inactivity job (in-hours only) ----
async def inactivity_check_job(context: ContextTypes.DEFAULT_TYPE):
    job_data = context.job.data or {}
    chat_id = job_data.get("chat_id")
    if chat_id is None:
        return

    if not is_working_hours():
        return

    now = now_utc()
    last_in = last_user_msg_at.get(chat_id)
    if not last_in or now - last_in < timedelta(minutes=INACTIVITY_MINUTES):
        return

    # Daily cap
    if already_sent_today(chat_id):
        return

    # Optional extra rate limit (across days)
    last_sent = last_auto_sent_at.get(chat_id)
    if COOLDOWN_HOURS > 0 and last_sent and (now - last_sent) < timedelta(hours=COOLDOWN_HOURS):
        return

    try:
        await context.bot.send_message(chat_id=chat_id, text=ACK_15MIN)
        last_auto_sent_at[chat_id] = now
        record_sent_today(chat_id)
        pending_chats.add(chat_id)
    except Exception as e:
        logger.exception(f"Failed 15-min ack in chat {chat_id}: {e}")

# ---- Main ----
def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN not set.")
    app = ApplicationBuilder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("status", status))
    app.add_handler(CommandHandler("unread", unread))
    app.add_handler(CommandHandler("resolve", resolve))
    app.add_handler(MessageHandler(filters.ALL & ~filters.StatusUpdate.ALL, handle_incoming))

    logger.info("Starting Team Rekha bot…")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
