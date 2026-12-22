# CUTIE 🎀

A cute, customizable Discord welcome bot with interactive setup, welcome cards, and per-server settings. Built with Python and discord.py; intended for Bot-Hosting.net or another Python host.

## Features
- Slash command `/welcome` opens an administrator-only interactive setup panel.
- Configure welcome on/off, welcome channel, message, embed accent color, and footer.
- New-member welcome card with member avatar, server name/icon, and member count.
- Upload a welcome image with `/welcome_image image:<attachment>` (image URL fields are intentionally not provided).
- Preview with `/welcome_test`.
- Optional goodbye message toggle and channel.
- Settings are isolated by Discord server and stored in SQLite.
- Uploads are saved under `data/guild_images/`; check your hosting provider's storage persistence policy.

## Requirements
- Python 3.10+
- Discord bot application and token
- Server Members Intent enabled in the Discord Developer Portal

## Setup
1. Download or upload this repository to your Python hosting panel.
2. Install packages from `requirements.txt`.
3. Copy `.env.example` to `.env` and put your bot token in `DISCORD_TOKEN`.
4. In the Discord Developer Portal, enable **Server Members Intent** for the bot.
5. Start the bot with `python bot.py`.
6. Invite it with the `bot` and `applications.commands` scopes and permissions to View Channels, Send Messages, Embed Links, Attach Files, and Read Message History.
7. In your server, use `/welcome` to configure it.

## Commands
- `/welcome` — Open the configuration panel (Manage Server permission required).
- `/welcome_image` — Upload a welcome image attachment (Manage Server required).
- `/welcome_test` — Send a preview to the configured channel.
- `/goodbye` — Toggle goodbye messages from the panel.

## Message variables
Use `{user}`, `{server}`, and `{count}` in the welcome message. Example:
`Welcome {user} to **{server}**! You are member #{count} 🎀`

## Notes
- Never upload your bot token to GitHub. Keep it in the host's environment variables or an untracked `.env`.
- SQLite and uploaded images need persistent storage to survive host resets. If the host uses ephemeral storage, back up `data/`.
- This repository contains code; it does not itself provide hosting or guarantee 24/7 uptime.
