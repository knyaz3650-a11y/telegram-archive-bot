import hashlib
import logging
import os
import sqlite3
import threading
import tempfile
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    filters, ContextTypes, CallbackQueryHandler, ConversationHandler
)
import yt_dlp

TOKEN = os.environ.get("BOT_TOKEN")
PORT = int(os.environ.get("BOT_PORT", 3000))
DB_PATH = os.environ.get("DB_PATH", os.path.join(os.path.dirname(__file__), "my_archive.db"))
NODE_PATH = "/usr/bin/node"

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Video sifat tanlash uchun qisqa token → to'liq so'rov xaritalash
_vq_store: dict[str, str] = {}

def store_vq(query: str) -> str:
    token = hashlib.md5(query.encode()).hexdigest()[:8]
    _vq_store[token] = query
    return token

def get_vq(token: str) -> str:
    return _vq_store.get(token, token)

# Suhbat holatlari
WAITING_FOR_NAME = 1

# ── Uyg'onish serveri ───────────────────────────────────────────────────────
class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Bot ishlayapti!")

    def log_message(self, format, *args):
        pass

def run_health_server():
    server = HTTPServer(("0.0.0.0", PORT), HealthHandler)
    server.serve_forever()

# ── Ma'lumotlar bazasi ──────────────────────────────────────────────────────
def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS storage (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            file_id TEXT,
            file_name TEXT,
            custom_name TEXT,
            file_type TEXT,
            date TEXT
        )
    """)
    try:
        c.execute("ALTER TABLE storage ADD COLUMN custom_name TEXT")
    except Exception:
        pass
    c.execute("""
        CREATE TABLE IF NOT EXISTS music_cache (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            query TEXT UNIQUE,
            file_id TEXT,
            title TEXT,
            performer TEXT,
            duration INTEGER
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS video_cache (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            query TEXT UNIQUE,
            file_id TEXT,
            title TEXT,
            duration INTEGER
        )
    """)
    conn.commit()
    conn.close()

def get_video_cache(query):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT file_id, title, duration FROM video_cache WHERE query=?", (query.lower(),))
    row = c.fetchone()
    conn.close()
    return row

def save_video_cache(query, file_id, title, duration):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    try:
        c.execute(
            "INSERT OR REPLACE INTO video_cache (query, file_id, title, duration) VALUES (?,?,?,?)",
            (query.lower(), file_id, title, duration)
        )
        conn.commit()
    except Exception:
        pass
    conn.close()

def get_music_cache(query):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT file_id, title, performer, duration FROM music_cache WHERE query=?", (query.lower(),))
    row = c.fetchone()
    conn.close()
    return row

def save_music_cache(query, file_id, title, performer, duration):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    try:
        c.execute(
            "INSERT OR REPLACE INTO music_cache (query, file_id, title, performer, duration) VALUES (?,?,?,?,?)",
            (query.lower(), file_id, title, performer, duration)
        )
        conn.commit()
    except Exception:
        pass
    conn.close()

def save_to_db(user_id, file_id, file_name, file_type):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute(
        "INSERT INTO storage (user_id, file_id, file_name, file_type, date) VALUES (?,?,?,?,?)",
        (user_id, file_id, file_name, file_type, datetime.now().strftime("%d.%m.%Y %H:%M"))
    )
    last_id = c.lastrowid
    conn.commit()
    conn.close()
    return last_id

def update_custom_name(db_id, custom_name):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("UPDATE storage SET custom_name=? WHERE id=?", (custom_name, db_id))
    conn.commit()
    conn.close()

def get_user_files(user_id):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute(
        "SELECT id, file_id, file_name, custom_name, file_type FROM storage WHERE user_id=? ORDER BY id DESC",
        (user_id,)
    )
    rows = c.fetchall()
    conn.close()
    return rows

def search_files(user_id, keyword):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    kw = f"%{keyword.lower()}%"
    c.execute(
        """SELECT id, file_id, file_name, custom_name, file_type FROM storage
           WHERE user_id=?
             AND (LOWER(custom_name) LIKE ? OR LOWER(file_name) LIKE ?)
           ORDER BY id DESC LIMIT 10""",
        (user_id, kw, kw)
    )
    rows = c.fetchall()
    conn.close()
    return rows

# ── /start ──────────────────────────────────────────────────────────────────
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👋 Salom! Men sizning shaxsiy arxiv botingizman.\n\n"
        "📁 Fayl, rasm yoki video yuboring — men uni saqlayman.\n"
        "🔍 Kerak bo'lganda shunchaki nomini yozing — topib beraman!\n"
        "🎵 /music <nom> — YouTube dan musiqa yuklab beraman!\n\n"
        "📜 /files — barcha fayllar ro'yxati"
    )

# ── Fayl qabul qilish ───────────────────────────────────────────────────────
async def handle_incoming_file(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    user_id = msg.from_user.id

    file_id = None
    file_name = "Nomsiz"
    f_type = "Hujjat"

    if msg.document:
        file_id = msg.document.file_id
        file_name = msg.document.file_name or "Hujjat"
        f_type = "📄 Hujjat"
    elif msg.photo:
        file_id = msg.photo[-1].file_id
        file_name = f"Rasm_{datetime.now().strftime('%H%M%S')}.jpg"
        f_type = "🖼 Rasm"
    elif msg.video:
        file_id = msg.video.file_id
        file_name = msg.video.file_name or f"Video_{datetime.now().strftime('%H%M%S')}.mp4"
        f_type = "🎬 Video"
    elif msg.audio:
        file_id = msg.audio.file_id
        file_name = msg.audio.file_name or "Audio.mp3"
        f_type = "🎵 Audio"
    elif msg.voice:
        file_id = msg.voice.file_id
        file_name = f"Voice_{datetime.now().strftime('%H%M%S')}.ogg"
        f_type = "🎤 Ovozli xabar"
    elif msg.video_note:
        file_id = msg.video_note.file_id
        file_name = f"VideoNote_{datetime.now().strftime('%H%M%S')}.mp4"
        f_type = "📹 Video xabar"
    elif msg.sticker:
        file_id = msg.sticker.file_id
        file_name = f"Sticker_{datetime.now().strftime('%H%M%S')}.webp"
        f_type = "🎭 Stiker"

    if not file_id:
        return ConversationHandler.END

    db_id = save_to_db(user_id, file_id, file_name, f_type)
    context.user_data["pending_id"] = db_id
    context.user_data["pending_type"] = f_type

    await msg.reply_text(
        f"✅ {f_type} saqlandi!\n\n"
        f"📝 Bu faylga nom bering (masalan: «Pasport», «Loyiha video», «Onaning rasmi»)\n"
        f"Nom bermaslik uchun /skip yozing."
    )
    return WAITING_FOR_NAME

async def receive_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    db_id = context.user_data.get("pending_id")
    custom_name = update.message.text.strip()

    if db_id and custom_name:
        update_custom_name(db_id, custom_name)
        await update.message.reply_text(
            f"✅ Nom saqlandi: «{custom_name}»\n"
            f"Keyinchalik shu nomni yozsangiz — bot topib beradi!"
        )
    context.user_data.pop("pending_id", None)
    return ConversationHandler.END

async def skip_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("pending_id", None)
    await update.message.reply_text("ℹ️ Nom berilmadi. /files orqali ko'rishingiz mumkin.")
    return ConversationHandler.END

# ── /files ──────────────────────────────────────────────────────────────────
async def list_files(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    files = get_user_files(user_id)

    if not files:
        await update.message.reply_text("📭 Sizda hali saqlangan fayllar yo'q.")
        return

    text = "📂 Sizning arxivlingiz (oxirgi 15 ta):\n\n"
    keyboard = []

    for f in files[:15]:
        db_id, f_id, f_name, custom_name, f_type = f
        display = custom_name if custom_name else f_name
        text += f"{f_type} {display}\n"
        keyboard.append([
            InlineKeyboardButton(f"📥 {display[:30]}", callback_data=f"get_{db_id}")
        ])

    reply_markup = InlineKeyboardMarkup(keyboard)
    await update.message.reply_text(text, reply_markup=reply_markup)

# ── Oddiy matn → avtomatik qidirish ─────────────────────────────────────────
async def quick_search(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    keyword = update.message.text.strip()

    if not keyword:
        return

    results = search_files(user_id, keyword)

    if not results:
        keyboard = InlineKeyboardMarkup([[
            InlineKeyboardButton(
                f"🎵 YouTube dan qidirish: {keyword[:30]}",
                callback_data=f"music_{keyword[:50]}"
            )
        ]])
        await update.message.reply_text(
            f"❌ Arxivda «{keyword}» topilmadi.\n"
            f"YouTube dan qidirib ko'rasizmi?",
            reply_markup=keyboard
        )
        return

    await update.message.reply_text(
        f"🔍 «{keyword}» — {len(results)} ta natija topildi:"
    )

    for row in results:
        db_id, f_id, f_name, custom_name, f_type = row
        display = custom_name if custom_name else f_name
        caption = f"{f_type} {display}"
        try:
            if "Rasm" in f_type:
                await context.bot.send_photo(chat_id=update.message.chat_id, photo=f_id, caption=caption)
            elif "Video xabar" in f_type:
                await context.bot.send_video_note(chat_id=update.message.chat_id, video_note=f_id)
            elif "Ovozli" in f_type:
                await context.bot.send_voice(chat_id=update.message.chat_id, voice=f_id, caption=caption)
            elif "Stiker" in f_type:
                await context.bot.send_sticker(chat_id=update.message.chat_id, sticker=f_id)
            else:
                await context.bot.send_document(chat_id=update.message.chat_id, document=f_id, caption=caption)
        except Exception as e:
            logger.error(f"Yuborishda xato: {e}")
            await update.message.reply_text(f"❌ {display} yuborishda xato.")

# ── /search ─────────────────────────────────────────────────────────────────
async def search(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    keyword = " ".join(context.args).strip() if context.args else ""

    if not keyword:
        await update.message.reply_text(
            "🔍 Qidirish uchun: /search <nom>\n"
            "Masalan: /search pasport"
        )
        return

    results = search_files(user_id, keyword)

    if not results:
        await update.message.reply_text(
            f"❌ «{keyword}» bo'yicha hech narsa topilmadi.\n"
            f"Fayl nomlarini /files orqali ko'ring."
        )
        return

    await update.message.reply_text(
        f"🔍 «{keyword}» bo'yicha {len(results)} ta natija — fayllar yuborilmoqda..."
    )

    for row in results:
        db_id, f_id, f_name, custom_name, f_type = row
        display = custom_name if custom_name else f_name
        caption = f"{f_type} {display}"
        try:
            if "Rasm" in f_type:
                await context.bot.send_photo(chat_id=update.message.chat_id, photo=f_id, caption=caption)
            elif "Video xabar" in f_type:
                await context.bot.send_video_note(chat_id=update.message.chat_id, video_note=f_id)
            elif "Ovozli" in f_type:
                await context.bot.send_voice(chat_id=update.message.chat_id, voice=f_id, caption=caption)
            elif "Stiker" in f_type:
                await context.bot.send_sticker(chat_id=update.message.chat_id, sticker=f_id)
            else:
                await context.bot.send_document(chat_id=update.message.chat_id, document=f_id, caption=caption)
        except Exception as e:
            logger.error(f"Yuborishda xato: {e}")
            await update.message.reply_text(f"❌ {display} yuborishda xato.")

# ── /music — YouTube dan musiqa yuklab yuborish ──────────────────────────────
def get_ydl_opts(out_path):
    return {
        "format": "bestaudio/best",
        "outtmpl": out_path,
        "quiet": True,
        "noplaylist": True,
        "default_search": "ytmsearch",
        "postprocessors": [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "128",
        }],
        "max_filesize": 45 * 1024 * 1024,
    }

def get_video_ydl_opts(out_path, height=480):
    return {
        "format": (
            f"bestvideo[height<={height}][ext=mp4]+bestaudio[ext=m4a]"
            f"/best[height<={height}][ext=mp4]/best[height<={height}]"
        ),
        "outtmpl": out_path,
        "quiet": True,
        "noplaylist": True,
        "default_search": "ytsearch1",
        "merge_output_format": "mp4",
        "max_filesize": 45 * 1024 * 1024,
    }

def video_quality_buttons(query):
    token = store_vq(query)
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("📱 360p", callback_data=f"vq360_{token}"),
        InlineKeyboardButton("🖥 480p", callback_data=f"vq480_{token}"),
        InlineKeyboardButton("🎬 720p", callback_data=f"vq720_{token}"),
    ]])

async def download_and_send_music(chat_id, song_query, status_msg, context):
    cached = get_music_cache(song_query)
    if cached:
        f_id, title, performer, duration = cached
        try:
            await status_msg.edit_text(f"⚡ Keshdan: {title}...")
            await context.bot.send_audio(
                chat_id=chat_id,
                audio=f_id,
                title=title,
                performer=performer,
                duration=duration,
                caption=f"🎵 {title}",
                reply_markup=video_quality_buttons(song_query)
            )
            await status_msg.delete()
            return
        except Exception:
            pass

    tmp_dir = tempfile.mkdtemp()
    out_path = os.path.join(tmp_dir, "%(title)s.%(ext)s")
    try:
        await status_msg.edit_text(f"⬇️ Yuklanmoqda: {song_query}...")
        with yt_dlp.YoutubeDL(get_ydl_opts(out_path)) as ydl:
            info = ydl.extract_info(song_query, download=True)
            title = info.get("title", song_query)
            duration = info.get("duration", 0)
            uploader = info.get("uploader", "")

        audio_file = next(
            (os.path.join(tmp_dir, f) for f in os.listdir(tmp_dir) if f.endswith(".mp3")),
            None
        )
        if not audio_file:
            await status_msg.edit_text("❌ Yuklanmadi. Boshqa nom bilan qidiring.")
            return

        await status_msg.edit_text(f"📤 Yuborilmoqda: {title}...")
        with open(audio_file, "rb") as af:
            sent = await context.bot.send_audio(
                chat_id=chat_id,
                audio=af,
                title=title,
                performer=uploader,
                duration=duration,
                caption=f"🎵 {title}",
                reply_markup=video_quality_buttons(song_query)
            )

        if sent and sent.audio:
            save_music_cache(song_query, sent.audio.file_id, title, uploader, duration)

        await status_msg.delete()

    except yt_dlp.utils.DownloadError as e:
        logger.error(f"Yuklab olishda xato: {e}")
        await status_msg.edit_text(
            f"❌ Topilmadi: «{song_query}»\n"
            "Artist nomi + qo'shiq nomi ko'rinishida yozing."
        )
    except Exception as e:
        logger.error(f"Kutilmagan xato: {e}")
        await status_msg.edit_text("❌ Xato yuz berdi. Qaytadan urinib ko'ring.")
    finally:
        for f in os.listdir(tmp_dir):
            try:
                os.remove(os.path.join(tmp_dir, f))
            except Exception:
                pass
        try:
            os.rmdir(tmp_dir)
        except Exception:
            pass

async def download_and_send_video(chat_id, song_query, status_msg, context, height=480):
    cache_key = f"{song_query}_{height}"
    cached = get_video_cache(cache_key)
    if cached:
        f_id, title, duration = cached
        try:
            await status_msg.edit_text(f"⚡ Keshdan: {title}...")
            await context.bot.send_video(
                chat_id=chat_id,
                video=f_id,
                duration=duration,
                caption=f"🎬 {title} ({height}p)",
                supports_streaming=True
            )
            await status_msg.delete()
            return
        except Exception:
            pass

    tmp_dir = tempfile.mkdtemp()
    out_path = os.path.join(tmp_dir, "%(title)s.%(ext)s")
    try:
        with yt_dlp.YoutubeDL(get_video_ydl_opts(out_path, height=height)) as ydl:
            info = ydl.extract_info(song_query, download=True)
            title = info.get("title", song_query)
            duration = info.get("duration", 0)

        video_file = next(
            (os.path.join(tmp_dir, f) for f in os.listdir(tmp_dir) if f.endswith(".mp4")),
            None
        )
        if not video_file:
            await status_msg.edit_text("❌ Video yuklanmadi. Boshqa nom bilan qidiring.")
            return

        file_size = os.path.getsize(video_file)
        if file_size > 50 * 1024 * 1024:
            await status_msg.edit_text("❌ Video hajmi 50 MB dan oshadi. Faqat audio olish uchun /music dan foydalaning.")
            return

        await status_msg.edit_text(f"📤 Yuborilmoqda: {title} ({height}p)...")
        with open(video_file, "rb") as vf:
            sent = await context.bot.send_video(
                chat_id=chat_id,
                video=vf,
                duration=duration,
                caption=f"🎬 {title} ({height}p)",
                supports_streaming=True
            )

        if sent and sent.video:
            save_video_cache(cache_key, sent.video.file_id, title, duration)

        await status_msg.delete()

    except yt_dlp.utils.DownloadError as e:
        logger.error(f"Video yuklab olishda xato: {e}")
        await status_msg.edit_text(
            f"❌ Topilmadi: «{song_query}»\n"
            "Artist nomi + qo'shiq nomi ko'rinishida yozing."
        )
    except Exception as e:
        logger.error(f"Kutilmagan xato (video): {e}")
        await status_msg.edit_text("❌ Xato yuz berdi. Qaytadan urinib ko'ring.")
    finally:
        for f in os.listdir(tmp_dir):
            try:
                os.remove(os.path.join(tmp_dir, f))
            except Exception:
                pass
        try:
            os.rmdir(tmp_dir)
        except Exception:
            pass

async def music(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = " ".join(context.args).strip() if context.args else ""
    if not query:
        await update.message.reply_text(
            "🎵 Qanday musiqa kerak?\n\n"
            "Misol: /music Shaxriyor Umirov Yoningdaman"
        )
        return
    msg = await update.message.reply_text(f"🔍 Qidirilmoqda: {query}...")
    await download_and_send_music(update.message.chat_id, query, msg, context)

# ── Tugma bosilganda ────────────────────────────────────────────────────────
async def button_click(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    data = query.data

    # 🎵 YouTube musiqa qidirish tugmasi
    if data.startswith("music_"):
        song_query = data[len("music_"):]
        status_msg = await query.edit_message_text(f"🔍 Qidirilmoqda: {song_query}...")
        await download_and_send_music(query.message.chat_id, song_query, status_msg, context)
        return

    # 🎬 Video sifat tanlash tugmasi (audio xabardan)
    if data.startswith("video_"):
        song_query = data[len("video_"):]
        token = store_vq(song_query)
        await query.edit_message_reply_markup(
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("📱 360p", callback_data=f"vq360_{token}"),
                InlineKeyboardButton("🖥 480p", callback_data=f"vq480_{token}"),
                InlineKeyboardButton("🎬 720p", callback_data=f"vq720_{token}"),
            ]])
        )
        return

    # 🎬 Tanlangan sifatda video yuklab berish
    for prefix, height in [("vq360_", 360), ("vq480_", 480), ("vq720_", 720)]:
        if data.startswith(prefix):
            token = data[len(prefix):]
            song_query = get_vq(token)
            status_msg = await query.edit_message_text(
                f"⬇️ {height}p video yuklanmoqda: {song_query}...\n⏳ Biroz vaqt olishi mumkin"
            )
            await download_and_send_video(query.message.chat_id, song_query, status_msg, context, height=height)
            return

    # 📥 Arxivdan fayl yuborish
    if data.startswith("get_"):
        db_id = data.split("_")[1]

        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("SELECT file_id, file_type, custom_name, file_name FROM storage WHERE id=?", (db_id,))
        res = c.fetchone()
        conn.close()

        if res:
            f_id, f_type, custom_name, f_name = res
            display = custom_name if custom_name else f_name
            try:
                if "Rasm" in f_type:
                    await context.bot.send_photo(chat_id=query.message.chat_id, photo=f_id, caption=display)
                elif "Video xabar" in f_type:
                    await context.bot.send_video_note(chat_id=query.message.chat_id, video_note=f_id)
                elif "Ovozli" in f_type:
                    await context.bot.send_voice(chat_id=query.message.chat_id, voice=f_id, caption=display)
                elif "Stiker" in f_type:
                    await context.bot.send_sticker(chat_id=query.message.chat_id, sticker=f_id)
                else:
                    await context.bot.send_document(chat_id=query.message.chat_id, document=f_id, caption=display)
            except Exception as e:
                logger.error(f"Yuborishda xato: {e}")
                await query.message.reply_text(f"❌ Faylni yuborishda xato: {e}")
        else:
            await query.message.reply_text("❌ Fayl topilmadi.")

# ── Ishga tushirish ─────────────────────────────────────────────────────────
def main():
    if not TOKEN:
        raise ValueError("BOT_TOKEN muhit o'zgaruvchisi o'rnatilmagan.")

    init_db()

    t = threading.Thread(target=run_health_server, daemon=True)
    t.start()

    app = Application.builder().token(TOKEN).build()

    conv = ConversationHandler(
        entry_points=[
            MessageHandler(
                filters.Document.ALL | filters.PHOTO | filters.VIDEO |
                filters.AUDIO | filters.VOICE | filters.VIDEO_NOTE | filters.Sticker.ALL,
                handle_incoming_file
            )
        ],
        states={
            WAITING_FOR_NAME: [
                CommandHandler("skip", skip_name),
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_name),
            ]
        },
        fallbacks=[CommandHandler("skip", skip_name)],
        per_user=True,
        per_chat=True,
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("files", list_files))
    app.add_handler(CommandHandler("search", search))
    app.add_handler(CommandHandler("music", music))
    app.add_handler(conv)
    app.add_handler(CallbackQueryHandler(button_click))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, quick_search))

    logger.info("Bot ishga tushdi!")
    print("🚀 Arxiv boti ishga tushdi!")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
