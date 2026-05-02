# 📁 Telegram Archive Bot

A powerful Telegram bot for archiving files, images, videos, and downloading music/videos from YouTube.

## Features

✨ **Archive Management**
- Save files, documents, photos, videos, audio, and stickers
- Assign custom names to files for easy searching
- Search files by keyword
- Organize and retrieve files instantly

🎵 **Media Download**
- Download music from YouTube with `/music` command
- Download videos in multiple qualities (360p, 480p, 720p)
- Cache downloaded content for instant re-delivery

🔍 **Smart Search**
- Search by custom names or original filenames
- Quick inline search with just text messages

## Quick Deploy on Railway

### 1. Go to Railway
https://railway.app/new?repo=https://github.com/knyaz3650-a11y/telegram-archive-bot

### 2. Connect GitHub
- Sign in with GitHub
- Select your repository

### 3. Add Environment Variable
- Name: `BOT_TOKEN`
- Value: Your Telegram bot token (from [@BotFather](https://t.me/BotFather))

### 4. Deploy!
Railway will build and start your bot automatically.

## Getting Your Bot Token

1. Open Telegram → Search [@BotFather](https://t.me/BotFather)
2. Send `/newbot`
3. Choose a name and username
4. Copy the token provided
5. Use it as your `BOT_TOKEN`

## Commands

| Command | Description |
|---------|-------------|
| `/start` | Show bot information |
| `/files` | List all archived files |
| `/search <keyword>` | Search files by keyword |
| `/music <song>` | Download music from YouTube |
| `/skip` | Skip naming a file |

## How to Use

1. **Save Files**: Send any file, photo, video, audio, or sticker to the bot
2. **Name Files**: Give your file a custom name (or `/skip`)
3. **Search**: Simply type a keyword to search your archive
4. **Download Music**: Use `/music Artist - Song` to download from YouTube
5. **View All**: Use `/files` to see all archived items

## Troubleshooting

### Bot not responding?
- Check if `BOT_TOKEN` is set correctly in Railway
- Check Railway logs for errors

### Music download failing?
- Try full format: `/music Artist Name - Song Title`
- Ensure the music exists on YouTube

## Tech Stack

- **python-telegram-bot** - Telegram API
- **yt-dlp** - YouTube downloader
- **SQLite** - Local database
- **FFmpeg** - Audio/video conversion
- **Docker** - Container deployment

---

**Your bot will run 24/7 on Railway for FREE!** ✨
