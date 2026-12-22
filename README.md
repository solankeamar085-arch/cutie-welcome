# CUTIE 🎀 — Customizable Discord Welcome Bot

CUTIE is a lightweight, cute, clean, and customizable Discord welcome bot. Server owners can set up welcome cards and optional goodbye messages using private slash-command controls. Each server's preferences are stored separately.

**Stack:** Python 3.10+ · discord.py 2.x · SQLite  
**Startup file:** `bot.py`  
**Hosting target:** Bot-Hosting.net Python hosting or another host with a persistent Python process and writable storage.

## Features

- `/setup` — private main control panel with Welcome Setup, Goodbye Studio, and Banner Studio
- Welcome ON/OFF toggle
- Select a welcome text channel using Discord's channel picker
- Edit welcome card title, message, and footer in a modal
- `/hex set` — private Color Studio with Welcome/Goodbye target picker, 12 pastel presets, and custom 6-digit HEX
- Customize card accent color using the private color studio
- Custom card layout: server name + server icon in header, joining member avatar in the upper-right thumbnail, custom title/message, upload-only banner image, and custom footer
- Optional member/server details and account/join timestamps via message placeholders
- Banner Studio — request upload, then send an image attachment in the server channel
- **Image customization is upload-only; image URLs/links are not accepted**
- Upload accepts PNG, JPG, JPEG, WEBP, and GIF, up to 8 MB
- Banner Studio — remove the uploaded card image
- Welcome Setup — send a test card to the configured welcome channel
- Goodbye Studio — enable/disable messages, choose a separate channel, edit title/message/footer, and set an independent card color
- Role React Studio: `/role-setup` opens private Button Studio, React Studio, and Role Panel Manager, and Role Permission Studio to set/clear the single manager role directly from the private panel; `/perm-role` remains available as a shortcut
- Each role panel has an **Exclusive Roles** setting (default ON): when enabled, choosing a role removes other roles from that same panel; when disabled, members can keep multiple roles from that panel. Configure it in `/role-setup` → Role Panel Manager → select panel → Toggle Exclusive Roles
- SQLite stores settings separately per Discord server
- Safe mention policy prevents accidental @everyone/@here and role pings in bot messages
- Token is loaded from an environment variable or private local `.env`

## Custom message placeholders

| Placeholder | What it inserts |
|---|---|
| `{user}` / `{mention}` | Joining member mention |
| `{username}` / `{display_name}` / `{member}` | Member's display name |
| `{server}` / `{server_name}` | Server name |
| `{count}` / `{member_count}` | Current member count |
| `{member_id}` | Discord member ID |
| `{joined_at}` | Server join date/time (UTC) |
| `{created_at}` / `{account_created}` | Account creation date/time (UTC) |
| `{server_created}` | Server creation date/time (UTC) |


## Commands

| Command | Purpose | Permission |
|---|---|---|
| `/setup` | Open CUTIE's private main control panel | Manage Server |
| `/hex set` | Open the private Welcome/Goodbye color studio with 12 presets and Custom HEX | Manage Server |
| `/role-setup` | Open private Button Studio, React Studio, and Role Panel Manager | Configured Role React Manager role or Manage Server |
| `/perm-role` | Set or clear the single Role React Manager role | Manage Server |

## Repository structure

- `bot.py` — startup, slash commands, member join/leave events, logging
- `panel.py` — private setup dashboard, channel pickers, text modals, banner upload, and color studio
- `welcome.py` — welcome-card builder and message placeholder formatting
- `database.py` — SQLite initialization and per-server settings
- `config.py` — defaults, token, data path, image limits
- `requirements.txt` — Python dependencies
- `.env.example` — safe example environment configuration
- `.gitignore` — excludes secrets, local data, and uploaded images

## Discord setup

1. Create an application at the [Discord Developer Portal](https://discord.com/developers/applications).
2. Add a Bot user and copy its token privately. **Never add a real token to GitHub, chat, or screenshots.**
3. Under Bot settings, enable **Server Members Intent** so join/leave events can arrive.
4. Invite CUTIE using OAuth2 scopes `bot` and `applications.commands`.
5. Grant the bot View Channels, Send Messages, Embed Links, Attach Files, and Read Message History permissions in the channels it will use.
6. In your server, run `/setup`, open Welcome Setup or Goodbye Studio, select channels, and customize card text, footer, and colors.
7. In Banner Studio, tap **Upload banner**, send the actual image attachment in the channel within five minutes, then refresh the panel. Use Welcome Setup → **Test welcome** to preview.

## Bot-Hosting.net setup

1. Create a Python bot/server instance and upload or connect the repository.
2. Choose Python 3.10 or newer if the host offers a version selector.
3. Install dependencies from `requirements.txt` using the host's dependency installer.
4. Add `DISCORD_TOKEN` in the host's private environment/secrets panel.
5. Set the startup file to `bot.py`.
6. Ensure the host provides writable persistent storage. By default CUTIE saves data under `data/`; if supported, set `CUTIE_DATA_DIR` to the host's persistent data path.
7. Start the bot and check logs for the message `CUTIE is online`.
8. Run `/setup` in Discord to finish server setup.

For local testing, copy `.env.example` to `.env`, add the token there, install requirements, and run `python bot.py`. Keep `.env` private and out of GitHub.

## Troubleshooting

- **Slash commands don't appear:** wait a little after startup, check logs for command sync, and confirm the invite included `applications.commands`.
- **Bot doesn't welcome new members:** confirm Server Members Intent is enabled in the Developer Portal and that the bot is online.
- **Welcome card can't send:** check channel permissions for View Channel, Send Messages, Embed Links, and Attach Files.
- **Image disappears after restart/reinstall:** use persistent storage and back up the `data/` folder; temporary host storage can be wiped.
- **Bot doesn't start:** verify the token environment variable and dependency installation, then inspect host console logs.

## Privacy, safety, and hosting limits

- CUTIE saves guild IDs, selected channel IDs, customization text/color, and image paths in its SQLite settings database.
- Uploaded image files are saved on the bot host; server owners should only upload artwork they have permission to use.
- The bot does not need or store member passwords or Discord user tokens.
- Keep the bot token private and rotate it immediately if it is exposed.
- This repository is bot software, not a hosting provider. Real uptime, persistent storage, and resource limits depend on the host and its plan.
- Code has not been declared production-tested until it is run on a host and verified in a real Discord server.

## License

No license file is included yet. Ask the repository owner before redistributing or reusing this project.
