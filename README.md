# CUTIE 🎀 — Discord Welcome Bot

A cute, customizable Discord welcome bot with interactive setup, welcome cards, upload-based image customization, goodbye messages, and settings saved separately for every server.

**Stack:** Python 3.10+ · discord.py 2.x · SQLite  
**Entry point:** `bot.py`  
**Hosting target:** Bot-Hosting.net Python bot hosting (or another host that supports persistent Python processes and writable storage)

## Features

- `/welcome` — private, administrator-only interactive setup panel
- Enable/disable welcome messages
- Select the welcome text channel from a Discord channel picker
- Edit welcome message and card footer
- Customize card accent color with HEX
- Welcome card includes member display name/avatar, server name, and member count
- `/welcome_image` — upload a PNG/JPG/JPEG/WEBP/GIF image attachment (8 MB max)
- **Image upload only: no image URL/link setting**
- `/welcome_image_remove` — remove the custom uploaded image
- `/welcome_test` — send a sample card to the configured channel
- `/goodbye` — toggle member-leave messages
- SQLite stores settings per guild; one server's configuration does not overwrite another's
- Token is read from an environment variable or local untracked `.env`

## Repository files

- `bot.py` — bot startup, slash commands, join/leave events
- `panel.py` — interactive configuration view, channel selector, edit/color modals
- `welcome.py` — welcome embed builder and message placeholders
- `database.py` — SQLite initialization and guild settings storage
- `config.py` — environment/configuration values and upload limits
- `requirements.txt` — Python dependencies
- `.env.example` — safe token configuration example
- `.gitignore` — ignores token, local database, and uploaded images

## Before you start

1. Create a Discord application and add a Bot user in the [Discord Developer Portal](https://discord.com/developers/applications).
2. Reset/copy the bot token privately. **Never paste the token into GitHub, chat, or a public file.**
3. In the Bot settings, enable **Server Members Intent**. CUTIE needs this to receive join/leave events.
4. Invite the bot to your server with OAuth2 scopes `bot` and `applications.commands`.
5. Give it these channel permissions: View Channels, Send Messages, Embed Links, Attach Files, and Read Message History.

## Run on a Python host

1. Upload/download the repository files to your Bot-Hosting.net bot instance.
2. Select a supported Python version (3.10 or newer).
3. Install dependencies using `pip install -r requirements.txt` or the host's dependency installer.
4. Set the environment variable `DISCORD_TOKEN` in the host's secret/environment settings to your bot token.
5. Set the startup file to `bot.py` (if the panel asks for one).
6. Start/restart the bot and inspect the console for `CUTIE is online`.
7. In your Discord server, run `/welcome`, choose a channel, and configure the card.

For local testing, copy `.env.example` to `.env`, replace the placeholder token, then run:

```bash
python -m pip install -r requirements.txt
python bot.py
```

## Commands

| Command | Purpose | Permission |
|---|---|---|
| `/welcome` | Open the setup panel | Manage Server |
| `/welcome_image` | Upload a custom card image | Manage Server |
| `/welcome_image_remove` | Remove uploaded card image | Manage Server |
| `/welcome_test` | Send a sample welcome card | Manage Server |
| `/goodbye` | Toggle leave messages | Manage Server |

## Message placeholders

- `{user}` — member mention
- `{server}` — server name
- `{count}` — current member count

Example: `Welcome {user} to **{server}**! You are member #{count} 🎀`

## Data and hosting notes

- SQLite database and uploaded images are stored inside the `data/` directory by default.
- Set `CUTIE_DATA_DIR` to a writable, persistent directory if your hosting panel supports it.
- If your host deletes files on reinstall/reset, database settings and uploaded images may be lost. Back up `data/` first.
- This repository is bot code, not a hosting service. Actual uptime, storage persistence, and resource limits depend on the host and its plan.
- Use the host's private environment variable manager for the token. The `.env` file is ignored by Git.
