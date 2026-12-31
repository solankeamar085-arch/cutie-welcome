import logging
import re
import sqlite3
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

from config import DATA_DIR, DB_PATH
from success_messages import animate_interaction_success

log = logging.getLogger("cutie.embedmessage")
DB = Path(DB_PATH)
EMBED_DIR = Path(DATA_DIR) / "embed_banners"
ACCENT = 0xECA9D2
MAX_IMAGE_BYTES = 8 * 1024 * 1024
ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}


def connect():
    DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with connect() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS cutie_custom_embeds (
            guild_id INTEGER PRIMARY KEY, title TEXT NOT NULL DEFAULT 'Server Information',
            description TEXT NOT NULL DEFAULT 'Welcome to our community!',
            color INTEGER NOT NULL DEFAULT 15445975, author TEXT DEFAULT '',
            footer TEXT DEFAULT '', fields TEXT DEFAULT '', banner_path TEXT DEFAULT '',
            banner_url TEXT DEFAULT '', channel_id INTEGER, yes_label TEXT NOT NULL DEFAULT 'Yes',
            no_label TEXT NOT NULL DEFAULT 'No', yes_role_id INTEGER, no_role_id INTEGER,
            button_enabled INTEGER NOT NULL DEFAULT 1, updated_by INTEGER)""")
        con.execute("""CREATE TABLE IF NOT EXISTS cutie_embed_responses (
            guild_id INTEGER NOT NULL, message_id INTEGER NOT NULL, member_id INTEGER NOT NULL,
            choice TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(guild_id,message_id,member_id))""")



async def setup(bot: commands.Bot):
    init_db()
    bot.add_view(EmbedResponseView())

def config(guild_id: int):
    with connect() as con:
        row = con.execute("SELECT * FROM cutie_custom_embeds WHERE guild_id=?", (guild_id,)).fetchone()
        if row:
            return dict(row)
        con.execute("INSERT OR IGNORE INTO cutie_custom_embeds(guild_id) VALUES(?)", (guild_id,))
        row = con.execute("SELECT * FROM cutie_custom_embeds WHERE guild_id=?", (guild_id,)).fetchone()
        return dict(row)


def save(guild_id: int, **values):
    allowed = {"title", "description", "color", "author", "footer", "fields", "banner_path",
               "banner_url", "channel_id", "yes_label", "no_label", "yes_role_id",
               "no_role_id", "button_enabled", "updated_by"}
    updates = {k: v for k, v in values.items() if k in allowed}
    if not updates:
        return
    with connect() as con:
        con.execute("INSERT OR IGNORE INTO cutie_custom_embeds(guild_id) VALUES(?)", (guild_id,))
        query = ", ".join(f"{key}=?" for key in updates)
        con.execute(f"UPDATE cutie_custom_embeds SET {query} WHERE guild_id=?",
                    (*updates.values(), guild_id))


def valid_image(data: bytes, ext: str):
    signatures = {
        ".png": data.startswith(bytes([137, 80, 78, 71, 13, 10, 26, 10])),
        ".jpg": data.startswith(bytes([255, 216, 255])),
        ".jpeg": data.startswith(bytes([255, 216, 255])),
        ".gif": data.startswith((b"GIF87a", b"GIF89a")),
        ".webp": data.startswith(b"RIFF") and data[8:12] == b"WEBP",
    }
    return signatures.get(ext.lower(), False)

def success_embed(title: str, description: str):
    """Consistent cute success confirmation for successful studio actions."""
    embed = discord.Embed(
        title=f"✨ {title} ✨",
        description=f"🎉 {description}\n\n୨୧ **LOVE • Completed successfully** 💗",
        color=discord.Color(0xECA9D2),
    )
    embed.set_footer(text="Everything is saved • LOVE ♡")
    return embed


def make_embed(cfg):
    color = int(cfg.get("color") or ACCENT)
    embed = discord.Embed(
        title=(cfg.get("title") or "Server Information")[:256],
        description=(cfg.get("description") or "")[:4096],
        color=discord.Color(color),
    )
    if cfg.get("author"):
        embed.set_author(name=cfg["author"][:256])
    if cfg.get("footer"):
        embed.set_footer(text=cfg["footer"][:2048])
    # Each field is one line in the saved format: name | value | inline(0/1).
    for line in (cfg.get("fields") or "").splitlines()[:25]:
        parts = line.split("|", 2)
        if len(parts) >= 2 and parts[0].strip() and parts[1].strip():
            embed.add_field(name=parts[0].strip()[:256], value=parts[1].strip()[:1024],
                            inline=(len(parts) > 2 and parts[2].strip().lower() in {"1", "yes", "true"}))
    path = cfg.get("banner_path")
    if path and Path(path).is_file():
        embed.set_image(url="attachment://embed-banner" + Path(path).suffix.lower())
    elif cfg.get("banner_url", "").startswith(("https://", "http://")):
        embed.set_image(url=cfg["banner_url"])
    embed.set_footer(text=(cfg.get("footer") or "LOVE • Custom Embed")[:2048])
    return embed


def panel_embed(cfg, guild):
    e = discord.Embed(title="🎀 LOVE • Embed Message Studio",
        description="Customize your embed, banner, color, fields, channel and Yes/No role buttons. Changes save automatically.",
        color=discord.Color(ACCENT))
    e.add_field(name="📝 Content", value=f"**Title:** {discord.utils.escape_markdown(cfg['title'])}\n{discord.utils.escape_markdown(cfg['description'][:350])}", inline=False)
    e.add_field(name="🎨 Color", value=f"`#{int(cfg['color']):06X}`", inline=True)
    e.add_field(name="🖼️ Banner", value="Uploaded image" if cfg.get("banner_path") else (cfg.get("banner_url") or "Not set"), inline=True)
    ch = guild.get_channel(cfg.get("channel_id")) if cfg.get("channel_id") else None
    e.add_field(name="📣 Publish Channel", value=ch.mention if ch else "Not selected", inline=False)
    yes = guild.get_role(cfg.get("yes_role_id")) if cfg.get("yes_role_id") else None
    no = guild.get_role(cfg.get("no_role_id")) if cfg.get("no_role_id") else None
    e.add_field(name="🔘 Responses", value=f"**{cfg['yes_label']} ✅** → {yes.mention if yes else 'No role'}\n**{cfg['no_label']} ❌** → {no.mention if no else 'No role'}", inline=False)
    e.add_field(name="🔎 Fields", value=f"{len((cfg.get('fields') or '').splitlines())} configured", inline=True)
    e.set_footer(text="Private admin panel • LOVE ♡")
    return e


class EmbedEditorModal(discord.ui.Modal, title="LOVE • Edit Embed Content"):
    title_text = discord.ui.TextInput(label="Embed Title", max_length=256, required=False)
    description_text = discord.ui.TextInput(label="Description / Message", style=discord.TextStyle.paragraph, max_length=4000, required=False)
    author_text = discord.ui.TextInput(label="Author (optional)", max_length=256, required=False)
    footer_text = discord.ui.TextInput(label="Footer (optional)", max_length=2000, required=False)
    color_text = discord.ui.TextInput(label="Color HEX (example: #ECA9D2)", max_length=7, required=False)

    def __init__(self, guild_id):
        super().__init__()
        self.guild_id = guild_id
        cfg = config(guild_id)
        self.title_text.default = cfg["title"]
        self.description_text.default = cfg["description"]
        self.author_text.default = cfg.get("author") or ""
        self.footer_text.default = cfg.get("footer") or ""
        self.color_text.default = f"#{int(cfg['color']):06X}"

    async def on_submit(self, i):
        raw = self.color_text.value.strip().lstrip("#")
        if raw and not re.fullmatch(r"[0-9a-fA-F]{6}", raw):
            return await i.response.send_message("Color HEX must be 6 characters, e.g. #ECA9D2.", ephemeral=True)
        save(self.guild_id, title=self.title_text.value or "Server Information",
             description=self.description_text.value, author=self.author_text.value,
             footer=self.footer_text.value, color=int(raw, 16) if raw else ACCENT, updated_by=i.user.id)
        await animate_interaction_success(i, "Embed Updated!", "Your content and color have been saved.", ACCENT, "📝  ✧  🎨  ✧  💗")


class EmbedFieldsModal(discord.ui.Modal, title="LOVE • Embed Fields"):
    fields_text = discord.ui.TextInput(
        label="One field per line: Name | Value | Inline",
        style=discord.TextStyle.paragraph, required=False, max_length=4000,
        placeholder="Rules | Please read the rules | no\nCommunity | Welcome everyone | yes")

    def __init__(self, guild_id):
        super().__init__()
        self.guild_id = guild_id
        self.fields_text.default = config(guild_id).get("fields") or ""

    async def on_submit(self, i):
        lines = [x.strip() for x in self.fields_text.value.splitlines() if x.strip()]
        if len(lines) > 25 or any(len(x.split("|", 2)) < 2 for x in lines):
            return await i.response.send_message("Use Name | Value | Inline format; up to 25 fields.", ephemeral=True)
        save(self.guild_id, fields="\n".join(lines), updated_by=i.user.id)
        await animate_interaction_success(i, "Embed Fields Saved!", f"{len(lines)} embed field(s) saved.", ACCENT, "📑  ✧  ✨  ✧  💗")


class EmbedBannerModal(discord.ui.Modal, title="LOVE • Banner Image URL"):
    url = discord.ui.TextInput(label="Direct HTTP(S) image URL", max_length=500, required=False)

    def __init__(self, guild_id):
        super().__init__()
        self.guild_id = guild_id
        self.url.default = config(guild_id).get("banner_url") or ""

    async def on_submit(self, i):
        value = self.url.value.strip()
        if value and not value.startswith(("https://", "http://")):
            return await i.response.send_message("Please use a direct HTTP or HTTPS image URL.", ephemeral=True)
        save(self.guild_id, banner_url=value, banner_path="", updated_by=i.user.id)
        await animate_interaction_success(i, "Banner URL Saved!", "The banner URL is saved. You can also upload an image using /embedmessage banner.", ACCENT, "🖼️  ✧  🎀  ✧  💗")


class EmbedStudioView(discord.ui.View):
    def __init__(self, guild_id):
        super().__init__(timeout=600)
        self.guild_id = guild_id
        # Keep the native Discord channel picker directly in the main studio panel.
        self.add_item(EmbedPublishChannelSelect(guild_id))

    async def interaction_check(self, i):
        if i.guild_id != self.guild_id or not i.user.guild_permissions.manage_guild:
            await i.response.send_message("Manage Server permission is required to edit this embed panel.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Edit Content + Color", emoji="📝", style=discord.ButtonStyle.primary, row=0)
    async def edit_content(self, i, b):
        await i.response.send_modal(EmbedEditorModal(self.guild_id))

    @discord.ui.button(label="Edit Fields", emoji="📑", style=discord.ButtonStyle.secondary, row=0)
    async def edit_fields(self, i, b):
        await i.response.send_modal(EmbedFieldsModal(self.guild_id))

    @discord.ui.button(label="Banner Upload Help", emoji="🖼️", style=discord.ButtonStyle.secondary, row=0)
    async def banner_upload_help(self, i, b):
        await i.response.send_message("To upload a banner from your phone, run `/embedmessage` again and attach the image in its **banner** upload field. Supported: PNG, JPG/JPEG, WEBP or GIF, up to 8 MB. This studio does not use a banner URL picker.", ephemeral=True)

    @discord.ui.button(label="Preview", emoji="👀", style=discord.ButtonStyle.primary, row=1)
    async def preview(self, i, b):
        cfg = config(self.guild_id)
        file = discord.File(cfg["banner_path"], filename="embed-banner" + Path(cfg["banner_path"]).suffix.lower()) if cfg.get("banner_path") and Path(cfg["banner_path"]).is_file() else None
        await i.response.send_message(embed=make_embed(cfg), file=file, ephemeral=True)

    @discord.ui.button(label="Clear Banner", emoji="🧹", style=discord.ButtonStyle.secondary, row=1)
    async def clear_banner(self, i, b):
        save(self.guild_id, banner_path="", banner_url="", updated_by=i.user.id)
        await animate_interaction_success(i, "Banner Removed!", "The banner has been cleared from this server embed.", ACCENT, "🧹  ✧  🖼️  ✧  💗")

    @discord.ui.button(label="Publish Embed", emoji="📣", style=discord.ButtonStyle.success, row=2)
    async def publish(self, i, b):
        cfg = config(self.guild_id)
        channel = i.guild.get_channel(cfg.get("channel_id")) if cfg.get("channel_id") else None
        if not isinstance(channel, discord.TextChannel):
            return await i.response.send_message("Select a publish channel in the panel first.", ephemeral=True)
        file = discord.File(cfg["banner_path"], filename="embed-banner" + Path(cfg["banner_path"]).suffix.lower()) if cfg.get("banner_path") and Path(cfg["banner_path"]).is_file() else None
        try:
            msg = await channel.send(embed=make_embed(cfg), file=file, view=EmbedResponseView() if cfg["button_enabled"] else None)
        except discord.Forbidden:
            return await i.response.send_message("LOVE needs Send Messages, Embed Links and Attach Files permission in that channel.", ephemeral=True)
        await animate_interaction_success(i, "Embed Published!", f"Posted in {channel.mention}\n[Jump to message]({msg.jump_url})", ACCENT, "📣  ✧  🖼️  ✧  💗")

    @discord.ui.button(label="Response Role Setup", emoji="🎭", style=discord.ButtonStyle.secondary, row=3)
    async def response_role_setup(self, i, b):
        await i.response.send_message("Choose roles for the Yes/No buttons:", view=EmbedRoleConfigView(self.guild_id), ephemeral=True)

    @discord.ui.button(label="Refresh Panel", emoji="🔄", style=discord.ButtonStyle.secondary, row=3)
    async def refresh(self, i, b):
        await i.response.edit_message(embed=panel_embed(config(self.guild_id), i.guild), view=self)


class EmbedResponseView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    async def choose(self, i: discord.Interaction, choice: str):
        if not i.guild or not isinstance(i.user, discord.Member):
            return await i.response.send_message("This button only works inside a server.", ephemeral=True)
        cfg = config(i.guild.id)
        role_id = cfg.get("yes_role_id") if choice == "yes" else cfg.get("no_role_id")
        opposite_id = cfg.get("no_role_id") if choice == "yes" else cfg.get("yes_role_id")
        try:
            if opposite_id:
                role = i.guild.get_role(opposite_id)
                if role and role in i.user.roles:
                    await i.user.remove_roles(role, reason="LOVE custom embed response changed")
            if role_id:
                role = i.guild.get_role(role_id)
                if role and role not in i.user.roles:
                    await i.user.add_roles(role, reason="LOVE custom embed response")
        except discord.Forbidden:
            return await i.response.send_message("LOVE needs Manage Roles and its bot role must be above the selected response roles.", ephemeral=True)
        with connect() as con:
            con.execute("""INSERT INTO cutie_embed_responses(guild_id,message_id,member_id,choice)
                VALUES(?,?,?,?) ON CONFLICT(guild_id,message_id,member_id)
                DO UPDATE SET choice=excluded.choice,updated_at=CURRENT_TIMESTAMP""",
                (i.guild.id, i.message.id, i.user.id, choice))
        label = cfg["yes_label"] if choice == "yes" else cfg["no_label"]
        await animate_interaction_success(i, "Response Recorded!", f"Your choice **{label}** has been saved.", ACCENT, "🔘  ✧  💗  ✧  🎀")

    @discord.ui.button(label="Yes", emoji="✅", style=discord.ButtonStyle.success, custom_id="cutie:embed:yes", row=0)
    async def yes(self, i, b):
        await self.choose(i, "yes")

    @discord.ui.button(label="No", emoji="❌", style=discord.ButtonStyle.danger, custom_id="cutie:embed:no", row=0)
    async def no(self, i, b):
        await self.choose(i, "no")


class EmbedPublishChannelSelect(discord.ui.ChannelSelect):
    def __init__(self, guild_id):
        super().__init__(placeholder="🔎 Search publish channel", channel_types=[discord.ChannelType.text], min_values=1, max_values=1)
        self.guild_id = guild_id

    async def callback(self, i):
        if i.guild_id != self.guild_id or not i.user.guild_permissions.manage_guild:
            return await i.response.send_message("Manage Server permission required.", ephemeral=True)
        save(self.guild_id, channel_id=self.values[0].id, updated_by=i.user.id)
        await animate_interaction_success(i, "Publish Channel Set!", f"Selected {self.values[0].mention}. Tap Refresh Panel to update the studio preview.", ACCENT, "📍  ✧  📣  ✧  💗")


class EmbedChannelView(discord.ui.View):
    def __init__(self, guild_id):
        super().__init__(timeout=600)
        self.guild_id = guild_id
        self.add_item(EmbedPublishChannelSelect(guild_id))


class EmbedRoleSelectView(discord.ui.View):
    def __init__(self, guild_id, choice):
        super().__init__(timeout=600)
        self.guild_id = guild_id
        self.choice = choice
        self.add_item(EmbedRoleSelect(guild_id, choice))


class EmbedRoleSelect(discord.ui.RoleSelect):
    def __init__(self, guild_id, choice):
        super().__init__(placeholder=f"🔎 Search role for {choice.upper()} response", min_values=0, max_values=1)
        self.guild_id = guild_id
        self.choice = choice

    async def callback(self, i):
        if i.guild_id != self.guild_id or not i.user.guild_permissions.manage_guild:
            return await i.response.send_message("Manage Server permission required.", ephemeral=True)
        role = self.values[0] if self.values else None
        if role and (role.is_default() or role.managed):
            return await i.response.send_message("Choose a normal server role, not @everyone or a managed role.", ephemeral=True)
        key = "yes_role_id" if self.choice == "yes" else "no_role_id"
        save(self.guild_id, **{key: role.id if role else None, "updated_by": i.user.id})
        await animate_interaction_success(i, f"{self.choice.upper()} Response Role Saved!", f"{role.mention if role else 'No role'} is now configured.", ACCENT, "🛡️  ✧  🔘  ✧  💗")


class EmbedRoleConfigView(discord.ui.View):
    def __init__(self, guild_id):
        super().__init__(timeout=600)
        self.guild_id = guild_id

    @discord.ui.button(label="Set Yes Role", emoji="✅", style=discord.ButtonStyle.success)
    async def yes_role(self, i, b):
        await i.response.send_message("Choose the role for Yes response:", view=EmbedRoleSelectView(self.guild_id, "yes"), ephemeral=True)

    @discord.ui.button(label="Set No Role", emoji="❌", style=discord.ButtonStyle.danger)
    async def no_role(self, i, b):
        await i.response.send_message("Choose the role for No response:", view=EmbedRoleSelectView(self.guild_id, "no"), ephemeral=True)


@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
@app_commands.command(name="embedmessage", description="Open LOVE's fully customizable embed message studio")
@app_commands.describe(banner="Optional banner image upload from your phone")
async def embedmessage(interaction: discord.Interaction, banner: discord.Attachment = None):
    if not interaction.user.guild_permissions.manage_guild:
        return await interaction.response.send_message("Manage Server permission is required.", ephemeral=True)
    cfg = config(interaction.guild_id)
    if banner:
        ext = Path(banner.filename).suffix.lower()
        if ext not in ALLOWED_EXTENSIONS or banner.size > MAX_IMAGE_BYTES:
            return await interaction.response.send_message("Upload PNG/JPG/JPEG/WEBP/GIF up to 8 MB.", ephemeral=True)
        data = await banner.read()
        if not valid_image(data, ext):
            return await interaction.response.send_message("That file does not look like a valid image of its selected type.", ephemeral=True)
        EMBED_DIR.mkdir(parents=True, exist_ok=True)
        path = EMBED_DIR / f"{interaction.guild_id}-banner{ext}"
        path.write_bytes(data)
        save(interaction.guild_id, banner_path=str(path), banner_url="", updated_by=interaction.user.id)
        cfg = config(interaction.guild_id)
    view = EmbedStudioView(interaction.guild_id)
    await interaction.response.send_message(embed=panel_embed(cfg, interaction.guild), view=view, ephemeral=True)
    if banner:
        await animate_interaction_success(interaction, "Embed Banner Saved!", "Your uploaded banner is saved on the host and ready for preview or publishing. 🖼️", ACCENT, "🖼️  ✧  📣  ✧  💗")


def register_command(bot: commands.Bot):
    bot.tree.add_command(embedmessage)
