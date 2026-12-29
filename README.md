# CUTIE 🎀 — Customizable Discord Welcome Bot

CUTIE is a lightweight, cute, clean, and customizable Discord bot. Server owners can configure welcome/goodbye cards, button/reaction roles, support tickets, and team applications using private slash-command studios. Settings are stored separately per server.

**Stack:** Python 3.10+ · discord.py 2.x · SQLite  
**Startup file:** `bot.py`  
**Hosting target:** Bot-Hosting.net Python hosting or another host with a persistent Python process and writable storage.

## Features

- `C.clear` — confirmation-protected cleanup of the current channel's messages; `C.clear @member` removes only messages from the selected member in the current channel. Requires Manage Messages for the moderator and CUTIE. Newer messages are bulk-deleted in batches of up to 100; messages 14 days old or older are deleted individually because Discord disallows bulk deletion for them. Reports deleted/failed counts privately after confirmation.

- `/setup` — private main panel for Welcome, Goodbye, Banner and Refresh
- `/hex set` — private Welcome/Goodbye Color Studio with pastel presets and custom HEX
- `/channelguard setup` — private three-channel purpose-only control panel: Discord invite links, image/video attachments, and sequential counting; per-server settings and automatic deletion of off-purpose messages
- Welcome ON/OFF, channel selection, editable title/message/footer, preview and banner upload/remove
- Optional member/server placeholders in welcome and goodbye messages
- Role React Studio: `/role-setup` opens Button Studio, React Studio, Role Panel Manager and Role Permission Studio
- `/imp roles` — owner-locked Important Roles Studio to create/reuse 14 named role presets and assign a selected preset to a selected member; high-privilege presets can only be assigned by the Discord server owner
- Persistent button/reaction role panels, manager-role permission checks, role hierarchy validation and exclusive-role setting
- `/ticket setup` — private Ticket & Apply Control Center with Ticket Studio, Apply Studio, Permission Studio, Ticket Role and Apply Role Studio
- Ticket Studio: choose public panel channel, optional ticket category and transcript archive channel; publish one panel message with its description, wide banner below the text, and Need Help / Report Member buttons. Support channels are numbered sequentially per server as `Ticket-01`, `Ticket-02`… Reports use staff-only `Report-01`, `Report-02`… channels.
- Need Help creates private `Ticket-NN` channels with opener, bot, configured Ticket Support staff and Ticket Manager role access; one open ticket per member/server (database-enforced even for simultaneous clicks); staff Claim; Close & Transcript action; creates a private `Help-desk-NN` transcript channel with the matching per-server ticket number and also archives to the configured transcript channel when set; text transcript includes up to 500 recent messages; opener access is hidden on close while staff retain channel access
- Apply Studio: description with wide banner image below the text and Apply Now button below; private five-question application modal, configurable questions, each submission gets private per-server sequential `Apply-NN` channel with staff review embed and Accept/Reject actions; configured review channel receives a notification, applicant gets DM result; database index prevents duplicate pending applications
- Separate Ticket Manager and Apply Manager roles; separate Ticket Support and Apply Review staff roles; Manage Server permission is the admin override
- Ticket/Apply panel banner can be set by optional `TICKET_PANEL_BANNER` / `APPLY_PANEL_BANNER` environment variables (direct HTTP(S) image URLs). The URL banner takes priority and is shown as a wide embed image below the panel text; if unset/invalid, the saved upload image is used instead.
- `/ticket thumbnail panel:image` — upload a ticket or apply panel banner image attachment (PNG/JPG/JPEG/WEBP/GIF, up to 8 MB); image is saved to host data storage, not a temporary Discord attachment URL; republish the panel to show the updated thumbnail
- SQLite settings, ticket records and application statuses persist across bot restarts
- Safe mention defaults; token is loaded from a private environment variable or local `.env`

## CUTIE Gemini AI Assistant

- `/cutie image prompt` — create a high-quality square image from a text description and return it as a Discord attachment; requires `GEMINI_API_KEY`, uses the configured Gemini image model, and reports quota/model/Discord upload failures clearly.
- `/cutie ai` — owner-only private Gemini AI Control Panel; select member chat and owner channels, toggle AI/public chat/fun-troll/private owner assistant, choose Administrator or individual permission profile, and run a detailed read-only permission inventory covering every guild role's complete Discord permission flags, Administrator/elevated role grants, every returned category/channel type, CUTIE's effective access per channel, all explicit role and member channel overwrites, Verified/Unverified role existence, and cached threads. The long audit is split into multiple ephemeral report parts so rows are not silently omitted.
- Member AI channel: natural Hindi/Hinglish/English chat, friendly banter and playful trolling (not harassment); owner channel responds only to the Discord server owner and provides professional server-admin and Python/discord.py developer assistance. CUTIE's chat identity is provider-neutral and avoids naming Google/Gemini or repeating scripted introductions unless asked.
- Gemini configuration: set `GEMINI_API_KEY` privately in hosting Environment Variables; optional `GEMINI_MODEL` defaults to `gemini-3.5-flash-lite`; image generation uses optional `GEMINI_IMAGE_MODEL` (default `gemini-3.1-flash-lite-image`); a leading `models/` prefix is normalized automatically. AI stays OFF until enabled in its panel.
- Permission selections are a requested capability profile only. CUTIE cannot grant permissions to its own bot role through the panel; the server owner must grant those in Discord. Permission scan is read-only and reports the complete permission flag registry, all returned role grants and channel overwrites, and CUTIE's calculated channel access. It explicitly warns that it does not calculate effective permissions for every member, uncached threads, or every role-combination scenario; validate critical access with Discord's own permission UI before applying fixes. A Fix action is separate from scanning and requires a clear owner instruction, proposed change preview, approval and revalidation.
- Owner Action • Approval workflow supports creating/deleting roles, creating/deleting text channels, changing selected channel-overwrite permissions, and editing server-wide role permissions using exact typed action syntax. Allow/deny/reset commands are supported (role reset means remove that server-wide grant); every operation requires explicit owner approval. Every action shows a preview, requires an owner Approve button, and rechecks bot permissions, target existence and role hierarchy immediately before execution. New roles receive no elevated permissions by default; deleting a channel is irreversible and shown clearly before approval.
- Public and owner chat are separate; owner channel accepts messages from the Discord server owner only. AI replies suppress unintended mentions.

## CUTIE Music (mention commands)

- Mention CUTIE in a server text channel: `@Cutie play Ranjha` (Discord mention syntax is handled automatically).
- `@Cutie stop`, `pause`, `resume`, `skip`, `next`, `previous`, `queue`, `volume 50`, `loop`, `shuffle`, `remove 2`, `clear`, `nowplaying`, `lyrics Ranjha`, and `24/7` / `24/7 off`.
- Members must join a voice channel first. Music is isolated per server; the player card shows the matched track, thumbnail, duration, requester and Pause/Resume/Skip/Stop buttons.
- Search checks up to five YouTube results and rejects titles that do not sufficiently match the requested words instead of silently playing an unrelated result. Use the exact song title or a version label such as DJ Remix / Slowed Reverb for better matching.
- Voice playback requires `PyNaCl`, `yt-dlp`, and system FFmpeg installed on the host. Bot permissions include View Channel, Connect, Speak, Send Messages and Embed Links. Enable Message Content Intent in Discord Developer Portal.
- `24/7` saves the selected voice channel in SQLite and attempts to reconnect after a bot restart; actual continuous uptime still depends on host uptime and Discord voice availability. Lyrics lookup and previous-track history are not included in this first version.

## Commands

| Command | Purpose | Permission |
|---|---|---|
| `/setup` | Welcome/Goodbye/Banner control panel | Manage Server |
| `/hex set` | Welcome/Goodbye Color Studio | Manage Server |
| `/cutie ai` | Gemini AI Control Panel | Server Owner |
| `/cutie image` | Generate an image from a prompt | Server member (per-user cooldown) |
| `/role-setup` | Button/Reaction Role studios | Role React Manager or Manage Server |
| `/ticket setup` | Ticket & Apply Control Center | Manage Server |
| `/ticket thumbnail panel:image` | Upload Ticket or Apply panel thumbnail | Manage Server |

## Ticket & Apply setup

1. Start CUTIE and run `/ticket setup`.
2. In **Ticket Role Studio**, select the support staff role.
3. In **Permission Studio**, set the Ticket Manager and Apply Manager roles separately.
4. Open **Ticket Studio** and select the public ticket panel channel, optional category, and transcript log channel.
5. Press **Publish Ticket Panel**. Members use Create Ticket; CUTIE needs Manage Channels, View Channels, Send Messages, Embed Links and Read Message History permissions, plus access to the chosen category. Ticket Manager role is also granted private channel visibility automatically.
6. Open **Apply Role Studio** and select the application review staff role.
7. Open **Apply Studio**, select public panel and review channels, use **Edit Questions**, then **Publish Apply Panel**.
8. Optional: set `TICKET_PANEL_BANNER` and/or `APPLY_PANEL_BANNER` in the host Environment Variables to direct HTTP(S) image URLs, then restart CUTIE and republish the relevant panel. These env banners take priority over saved uploads. Or upload an image with `/ticket thumbnail`, choose Ticket or Apply and attach it; republish to apply the image.
9. Review staff use Accept/Reject on the private review-channel application embed. The applicant receives a result DM when possible.

## Repository structure

- `bot.py` — startup, slash commands, member join/leave events, logging and module registration
- `cutie_ai.py` — isolated Gemini AI chat, owner control panel, settings, permission profile and read-only audit
- `music.py` — mention-driven music queue, strict title matching, voice playback, controls and saved 24/7 connection setting
- `panel.py` — existing Welcome/Goodbye/Banner and color studios
- `role_react.py` — existing button/reaction role panels, persistent role views and role permissions
- `ticket_apply.py` — isolated Ticket & Apply studios, persistent buttons, private ticket creation, transcript, application forms and review controls
- `welcome.py` — welcome-card builder and message placeholder formatting
- `database.py` — existing welcome/goodbye SQLite settings
- `config.py` — defaults, token, data path and image limits
- `requirements.txt` — Python dependencies
- `.env.example` — safe example environment configuration
- `.gitignore` — excludes secrets and local data

## Optional Ticket & Apply panel banner environment variables

Set either or both in the host's private Environment Variables panel (or local `.env`):

```env
TICKET_PANEL_BANNER=https://your-image-host.example/ticket-banner.png
APPLY_PANEL_BANNER=https://your-image-host.example/apply-banner.png
```

Use a direct publicly reachable HTTP(S) image URL, not a webpage link. Leave a variable blank to use the image saved with `/ticket thumbnail` instead. Environment banners are shown as a wide embed image below the title/description; the panel buttons appear below the embed. Restart CUTIE and re-publish the panel after changing a variable. Do not put secrets in these variables.

## Discord setup

1. Create an application in the Discord Developer Portal.
2. Add a Bot user and keep its token private. Never add a real token to GitHub, chat or screenshots.
3. Enable Server Members Intent for join/leave events.
4. Invite CUTIE with OAuth2 scopes `bot` and `applications.commands`.
5. Grant View Channels, Send Messages, Embed Links, Attach Files, Read Message History and Manage Channels where features require them. Grant Manage Messages to CUTIE for `C.clear` and moderation cleanup. Grant Manage Roles only if CUTIE is expected to assign roles through its other role tools.
6. Set the bot role above any roles CUTIE needs to manage.
7. Install dependencies from `requirements.txt`, set `DISCORD_TOKEN` privately, and use `bot.py` as the startup file.
8. Run `/setup`, `/role-setup`, or `/ticket setup` in Discord to configure the desired feature.

## Bot-Hosting.net setup

1. Create a Python instance and upload/connect the repository.
2. Choose Python 3.10 or newer if available.
3. Install dependencies from `requirements.txt` and ensure the host has FFmpeg installed and available in PATH.
4. Add `DISCORD_TOKEN` in the host's private environment/secrets panel.
5. Set startup file to `bot.py`.
6. Ensure writable persistent storage. CUTIE saves data under `data/`; configure `CUTIE_DATA_DIR` if the host has a persistent-data path.
7. Start the bot and check the host console for errors and the online log.
8. Run the setup slash commands in Discord.

## Troubleshooting

- **Slash commands don't appear:** check startup logs, bot invite scopes and command sync; allow Discord a short time to refresh command suggestions.
- **Ticket creation fails:** CUTIE needs Manage Channels and permission to view the selected category. Check the bot's role and category overwrites.
- **Transcript isn't delivered:** set a Ticket Studio transcript log channel and grant View Channel, Send Messages and Attach Files there.
- **Applications can't be submitted:** set the Apply Studio review channel and grant CUTIE Send Messages and Embed Links there. For a private review channel, make sure the Apply Review staff and manager roles can view it.
- **Bot doesn't welcome new members:** confirm Server Members Intent is enabled and CUTIE is online.
- **Bot doesn't start:** verify token environment variable and dependency installation, then inspect host console logs.

## Privacy, safety, and hosting limits

- CUTIE stores guild IDs, channel/role IDs, configuration text, ticket opener/claim/status records, application statuses and image URLs in SQLite.
- Ticket transcripts include messages and attachment URLs from the ticket channel; staff should handle them as private support records.
- The bot does not need or store member passwords or Discord user tokens.
- Keep the bot token private and rotate it immediately if exposed.
- This repository is bot software; real uptime, storage persistence and resource limits depend on the host and its plan.
- New Ticket & Apply code has static review only until it is run on the host and verified in a real Discord server.

## License

No license file is included yet. Ask the repository owner before redistributing or reusing this project.

### CUTIE AI Permission Manager (feature branch)

The owner-only CUTIE AI control panel includes a permission audit and a confirmed action workflow. The audit reports CUTIE's actual bot permissions, visible text channels, and server roles with elevated permissions. Owner actions can create/delete roles and channels or set a role's channel overwrite for supported channel permissions using channel/role mentions or IDs. Supported overwrite states are `allow`, `deny`, and `reset` (clear that specific overwrite bit); every action requires explicit owner approval and rechecks the bot's Discord permission and role hierarchy before execution. AI replies use a natural, friendly feminine conversational tone without pretending to be a real human or mentioning its provider unless asked.
