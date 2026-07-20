#!/usr/bin/env python3
"""
Bot Telegram Broadcaster
------------------------
Sebar pesan otomatis ke grup-grup tempat bot sudah tergabung,
dengan format pesan, interval, dan daftar grup yang bisa diatur.

Catatan penting:
- Bot HANYA bisa mengirim ke grup yang sudah menambahkannya (member/admin).
  Ini batasan platform Telegram, bukan batasan kode. Tidak ada cara resmi
  bagi sebuah bot untuk masuk/mengirim ke grup sembarang lewat username.
- Untuk grup publik, kamu bisa pakai @username; untuk grup privat pakai chat_id
  numerik (bot akan otomatis menangkap chat_id saat ditambahkan ke grup).

Install:
    pip install "python-telegram-bot>=21.0"

Jalankan:
    export BOT_TOKEN="123456:ABC..."     # token dari @BotFather
    export ADMIN_ID="123456789"          # user id kamu (dari @userinfobot)
    python broadcast_bot.py
"""

import os
import json
import logging
from pathlib import Path

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CommandHandler,
    ChatMemberHandler,
    ContextTypes,
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
log = logging.getLogger("broadcast_bot")

CONFIG_PATH = Path("config.json")
JOB_NAME = "broadcast_job"

DEFAULT_CONFIG = {
    "message": "Halo semuanya! Ini pesan broadcast.",
    "parse_mode": "HTML",       # HTML / Markdown / None
    "interval": 3600,           # detik
    "groups": {},               # {chat_id(str): judul_grup}
    "running": False,
}


# ----------------------------- Persistensi -----------------------------

def load_config() -> dict:
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            # lengkapi field yang mungkin belum ada
            return {**DEFAULT_CONFIG, **data}
        except Exception as e:
            log.warning("Gagal baca config, pakai default: %s", e)
    return dict(DEFAULT_CONFIG)


def save_config(cfg: dict) -> None:
    CONFIG_PATH.write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8"
    )


# ----------------------------- Keamanan --------------------------------

ADMIN_ID = int(os.environ.get("ADMIN_ID", "0"))


def is_admin(update: Update) -> bool:
    return update.effective_user and update.effective_user.id == ADMIN_ID


def admin_only(func):
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not is_admin(update):
            await update.effective_message.reply_text("⛔ Kamu bukan admin bot ini.")
            return
        return await func(update, context)
    return wrapper


# ----------------------------- Broadcast -------------------------------

async def do_broadcast(context: ContextTypes.DEFAULT_TYPE) -> None:
    cfg = context.bot_data["cfg"]
    text = cfg["message"]
    pm = cfg["parse_mode"]
    parse_mode = {"HTML": ParseMode.HTML, "Markdown": ParseMode.MARKDOWN_V2}.get(pm)

    sukses, gagal = 0, 0
    for chat_id, title in list(cfg["groups"].items()):
        try:
            await context.bot.send_message(
                chat_id=int(chat_id) if chat_id.lstrip("-").isdigit() else chat_id,
                text=text,
                parse_mode=parse_mode,
            )
            sukses += 1
        except Exception as e:
            gagal += 1
            log.warning("Gagal kirim ke %s (%s): %s", title, chat_id, e)

    log.info("Broadcast selesai: %d sukses, %d gagal", sukses, gagal)
    if ADMIN_ID:
        try:
            await context.bot.send_message(
                ADMIN_ID, f"📤 Broadcast selesai: {sukses} sukses, {gagal} gagal."
            )
        except Exception:
            pass


def schedule_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """(Re)pasang job broadcast sesuai interval di config."""
    cfg = context.bot_data["cfg"]
    for job in context.job_queue.get_jobs_by_name(JOB_NAME):
        job.schedule_removal()
    context.job_queue.run_repeating(
        do_broadcast,
        interval=cfg["interval"],
        first=cfg["interval"],   # tunggu 1 interval sebelum kirim pertama
        name=JOB_NAME,
    )


# ----------------------------- Commands --------------------------------

@admin_only
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🤖 <b>Bot Broadcaster</b>\n\n"
        "Perintah:\n"
        "/setpesan &lt;teks&gt; — atur isi pesan\n"
        "/setmode &lt;HTML|Markdown|none&gt; — atur format parsing\n"
        "/setinterval &lt;detik&gt; — atur jeda broadcast\n"
        "/addgrup &lt;@username|chat_id&gt; [nama] — tambah grup manual\n"
        "/hapusgrup &lt;chat_id&gt; — hapus grup\n"
        "/listgrup — lihat daftar grup\n"
        "/testkirim — kirim sekali sekarang\n"
        "/mulai — mulai broadcast otomatis\n"
        "/stop — hentikan broadcast\n"
        "/status — lihat status & konfigurasi\n\n"
        "💡 Cara termudah tambah grup: <b>add bot ini ke grup</b>, "
        "bot otomatis mencatat grupnya.",
        parse_mode=ParseMode.HTML,
    )


@admin_only
async def cmd_setpesan(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.partition(" ")[2].strip()
    if not text:
        await update.message.reply_text("Format: /setpesan <teks pesan>")
        return
    cfg = context.bot_data["cfg"]
    cfg["message"] = text
    save_config(cfg)
    await update.message.reply_text("✅ Pesan diperbarui.")


@admin_only
async def cmd_setmode(update: Update, context: ContextTypes.DEFAULT_TYPE):
    arg = (context.args[0] if context.args else "").strip()
    mapping = {"html": "HTML", "markdown": "Markdown", "none": None, "off": None}
    if arg.lower() not in mapping:
        await update.message.reply_text("Format: /setmode <HTML|Markdown|none>")
        return
    cfg = context.bot_data["cfg"]
    cfg["parse_mode"] = mapping[arg.lower()]
    save_config(cfg)
    await update.message.reply_text(f"✅ Mode parsing: {cfg['parse_mode']}")


@admin_only
async def cmd_setinterval(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text("Format: /setinterval <detik>  (mis. 3600)")
        return
    detik = int(context.args[0])
    if detik < 10:
        await update.message.reply_text("Minimal 10 detik biar tidak kena flood limit.")
        return
    cfg = context.bot_data["cfg"]
    cfg["interval"] = detik
    save_config(cfg)
    if cfg["running"]:
        schedule_job(context)
    await update.message.reply_text(f"✅ Interval diatur ke {detik} detik.")


@admin_only
async def cmd_addgrup(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Format: /addgrup <@username|chat_id> [nama]")
        return
    chat_id = context.args[0]
    nama = " ".join(context.args[1:]) or chat_id
    cfg = context.bot_data["cfg"]
    cfg["groups"][chat_id] = nama
    save_config(cfg)
    await update.message.reply_text(
        f"✅ Grup ditambahkan: {nama} ({chat_id})\n"
        "⚠️ Pastikan bot sudah menjadi member grup tsb, kalau tidak pengiriman gagal."
    )


@admin_only
async def cmd_hapusgrup(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Format: /hapusgrup <chat_id>")
        return
    cfg = context.bot_data["cfg"]
    key = context.args[0]
    if key in cfg["groups"]:
        nama = cfg["groups"].pop(key)
        save_config(cfg)
        await update.message.reply_text(f"🗑️ Dihapus: {nama} ({key})")
    else:
        await update.message.reply_text("Grup tidak ditemukan.")


@admin_only
async def cmd_listgrup(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cfg = context.bot_data["cfg"]
    if not cfg["groups"]:
        await update.message.reply_text("Belum ada grup. Tambahkan bot ke grup dulu.")
        return
    lines = [f"• {nama} — <code>{cid}</code>" for cid, nama in cfg["groups"].items()]
    await update.message.reply_text(
        "📋 <b>Daftar grup:</b>\n" + "\n".join(lines), parse_mode=ParseMode.HTML
    )


@admin_only
async def cmd_testkirim(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("📤 Mengirim sekarang...")
    await do_broadcast(context)


@admin_only
async def cmd_mulai(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cfg = context.bot_data["cfg"]
    if not cfg["groups"]:
        await update.message.reply_text("Belum ada grup tujuan.")
        return
    cfg["running"] = True
    save_config(cfg)
    schedule_job(context)
    await update.message.reply_text(
        f"▶️ Broadcast aktif. Kirim tiap {cfg['interval']} detik ke {len(cfg['groups'])} grup."
    )


@admin_only
async def cmd_stop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cfg = context.bot_data["cfg"]
    cfg["running"] = False
    save_config(cfg)
    for job in context.job_queue.get_jobs_by_name(JOB_NAME):
        job.schedule_removal()
    await update.message.reply_text("⏹️ Broadcast dihentikan.")


@admin_only
async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cfg = context.bot_data["cfg"]
    status = "🟢 AKTIF" if cfg["running"] else "🔴 NONAKTIF"
    preview = cfg["message"][:200] + ("..." if len(cfg["message"]) > 200 else "")
    await update.message.reply_text(
        f"<b>Status:</b> {status}\n"
        f"<b>Interval:</b> {cfg['interval']} detik\n"
        f"<b>Mode:</b> {cfg['parse_mode']}\n"
        f"<b>Jumlah grup:</b> {len(cfg['groups'])}\n"
        f"<b>Pesan:</b>\n{preview}",
        parse_mode=ParseMode.HTML,
    )


# ------------------- Auto-catat grup saat bot ditambahkan --------------

async def track_chats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Otomatis simpan/hapus grup saat status bot berubah."""
    result = update.my_chat_member
    if not result:
        return
    chat = result.chat
    if chat.type not in ("group", "supergroup"):
        return

    new_status = result.new_chat_member.status
    cfg = context.bot_data["cfg"]
    cid = str(chat.id)

    if new_status in ("member", "administrator"):
        cfg["groups"][cid] = chat.title or cid
        save_config(cfg)
        log.info("Bot ditambahkan ke grup: %s (%s)", chat.title, cid)
        if ADMIN_ID:
            await context.bot.send_message(
                ADMIN_ID, f"➕ Ditambahkan ke grup: {chat.title} ({cid})"
            )
    elif new_status in ("left", "kicked"):
        if cid in cfg["groups"]:
            cfg["groups"].pop(cid)
            save_config(cfg)
            log.info("Bot keluar dari grup: %s", cid)


# ------------------------------- Main ----------------------------------

def main():
    token = os.environ.get("BOT_TOKEN")
    if not token:
        raise SystemExit("Set environment variable BOT_TOKEN dulu.")
    if not ADMIN_ID:
        raise SystemExit("Set environment variable ADMIN_ID dulu.")

    app = Application.builder().token(token).build()
    cfg = load_config()
    app.bot_data["cfg"] = cfg

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("setpesan", cmd_setpesan))
    app.add_handler(CommandHandler("setmode", cmd_setmode))
    app.add_handler(CommandHandler("setinterval", cmd_setinterval))
    app.add_handler(CommandHandler("addgrup", cmd_addgrup))
    app.add_handler(CommandHandler("hapusgrup", cmd_hapusgrup))
    app.add_handler(CommandHandler("listgrup", cmd_listgrup))
    app.add_handler(CommandHandler("testkirim", cmd_testkirim))
    app.add_handler(CommandHandler("mulai", cmd_mulai))
    app.add_handler(CommandHandler("stop", cmd_stop))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(ChatMemberHandler(track_chats, ChatMemberHandler.MY_CHAT_MEMBER))

    # kalau sebelumnya running, lanjutkan otomatis saat restart
    async def resume(app_: Application):
        if cfg["running"] and cfg["groups"]:
            app_.job_queue.run_repeating(
                do_broadcast, interval=cfg["interval"],
                first=cfg["interval"], name=JOB_NAME,
            )
            log.info("Broadcast dilanjutkan otomatis.")
    app.post_init = resume

    log.info("Bot berjalan...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
