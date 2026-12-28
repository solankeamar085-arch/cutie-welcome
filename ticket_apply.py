import asyncio
import io
import logging
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import discord
from success_messages import animate_interaction_success
from discord import app_commands
from discord.ext import commands

from config import DB_PATH, DATA_DIR, MAX_IMAGE_BYTES, ALLOWED_IMAGE_EXTENSIONS

log = logging.getLogger("cutie.ticket_apply")
PINK, PURPLE = 0xECA9D2, 0xB9A7F4
QUESTIONS = ["Why would you like to join our team?", "What experience do you have?",
             "How active are you?", "What makes you a good fit?",
             "Anything else you want us to know?"]


def numbered_channel_name(prefix, number):
    """Create a predictable Discord-safe sequential channel name from a DB ID."""
    return f"{prefix}-{number:02d}"


def valid_image_bytes(extension, data):
    """Check real image signatures, not only the user-supplied filename."""
    if extension in {".jpg", ".jpeg"}:
        return data.startswith(b"\xff\xd8\xff")
    if extension == ".png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if extension == ".gif":
        return data.startswith((b"GIF87a", b"GIF89a"))
    if extension == ".webp":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return False


def connect():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


async def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connect() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS cutie_ta_config (
          guild_id INTEGER PRIMARY KEY, ticket_panel_channel INTEGER, ticket_category INTEGER,
          ticket_staff_role INTEGER, ticket_manager_role INTEGER, ticket_log_channel INTEGER,
          report_staff_role INTEGER, report_manager_role INTEGER,
          ticket_title TEXT NOT NULL DEFAULT 'Need a little help? 🎀',
          ticket_description TEXT NOT NULL DEFAULT 'Press below to open a private support ticket.',
          ticket_footer TEXT NOT NULL DEFAULT 'CUTIE Support • Private tickets • Staff will assist you',
          ticket_thumbnail TEXT, apply_panel_channel INTEGER, apply_review_channel INTEGER,
          apply_staff_role INTEGER, apply_manager_role INTEGER,
          apply_title TEXT NOT NULL DEFAULT 'Join our team ✨',
          apply_description TEXT NOT NULL DEFAULT 'Ready to apply? Press below and answer a few questions.',
          apply_thumbnail TEXT, question_1 TEXT NOT NULL DEFAULT 'Why would you like to join our team?',
          question_2 TEXT NOT NULL DEFAULT 'What experience do you have?',
          question_3 TEXT NOT NULL DEFAULT 'How active are you?',
          question_4 TEXT NOT NULL DEFAULT 'What makes you a good fit?',
          question_5 TEXT NOT NULL DEFAULT 'Anything else you want us to know?'
        );
        CREATE TABLE IF NOT EXISTS cutie_tickets (
          ticket_id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL,
          ticket_number INTEGER, channel_id INTEGER NOT NULL UNIQUE, opener_id INTEGER NOT NULL,
          claimed_by INTEGER, status TEXT NOT NULL DEFAULT 'open', created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS cutie_reports (
          report_id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL,
          report_number INTEGER, channel_id INTEGER NOT NULL UNIQUE, reporter_id INTEGER NOT NULL,
          reported_user_id INTEGER NOT NULL, reason TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open',
          created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS cutie_applications (
          application_id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL,
          application_number INTEGER, applicant_id INTEGER NOT NULL, review_channel_id INTEGER NOT NULL,
          review_message_id INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
          created_at TEXT NOT NULL
        );
        CREATE UNIQUE INDEX IF NOT EXISTS cutie_one_pending_application
          ON cutie_applications(guild_id, applicant_id) WHERE status='pending';
        CREATE UNIQUE INDEX IF NOT EXISTS cutie_one_open_ticket
          ON cutie_tickets(guild_id, opener_id) WHERE status='open';
        """)
        # Upgrade existing CUTIE databases without deleting existing records.
        config_columns = {row['name'] for row in con.execute('PRAGMA table_info(cutie_ta_config)')}
        for name in ('report_staff_role', 'report_manager_role', 'ticket_footer'):
            if name not in config_columns:
                column_type = "TEXT NOT NULL DEFAULT 'CUTIE Support • Private tickets • Staff will assist you'" if name == 'ticket_footer' else 'INTEGER'
                con.execute(f'ALTER TABLE cutie_ta_config ADD COLUMN {name} {column_type}')
        for table, number_column, primary_column in (
            ("cutie_tickets", "ticket_number", "ticket_id"),
            ("cutie_applications", "application_number", "application_id"),
            ("cutie_reports", "report_number", "report_id"),
        ):
            columns = {row["name"] for row in con.execute(f"PRAGMA table_info({table})")}
            if number_column not in columns:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {number_column} INTEGER")
            existing = con.execute(
                f"SELECT guild_id, MAX({number_column}) AS max_num FROM {table} GROUP BY guild_id"
            ).fetchall()
            counters = {row["guild_id"]: row["max_num"] or 0 for row in existing}
            missing = con.execute(
                f"SELECT {primary_column}, guild_id FROM {table} WHERE {number_column} IS NULL ORDER BY guild_id, {primary_column}"
            ).fetchall()
            for row in missing:
                counters[row["guild_id"]] = counters.get(row["guild_id"], 0) + 1
                con.execute(
                    f"UPDATE {table} SET {number_column}=? WHERE {primary_column}=?",
                    (counters[row["guild_id"]], row[primary_column]),
                )
            con.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS cutie_{number_column}_per_guild ON {table}(guild_id, {number_column})")
        con.commit()
        # Recover tickets interrupted while closing (for example, a host restart).
        # They become closable again; staff can rerun transcript/close actions.
        recovered = con.execute("UPDATE cutie_tickets SET status='open' WHERE status='closing'").rowcount
        if recovered:
            log.warning("Recovered %d ticket(s) left in closing state after interruption", recovered)
        con.commit()


def config(gid):
    with connect() as con:
        row = con.execute("SELECT * FROM cutie_ta_config WHERE guild_id=?", (gid,)).fetchone()
        if row:
            return dict(row)
        con.execute("INSERT INTO cutie_ta_config(guild_id) VALUES(?)", (gid,))
        con.commit()
        return dict(con.execute("SELECT * FROM cutie_ta_config WHERE guild_id=?", (gid,)).fetchone())


def save(gid, **values):
    allowed = set(config(gid)) - {"guild_id"}
    values = {k: v for k, v in values.items() if k in allowed}
    if values:
        with connect() as con:
            con.execute("UPDATE cutie_ta_config SET " + ", ".join(k+"=?" for k in values) + " WHERE guild_id=?",
                        (*values.values(), gid))
            con.commit()


def admin(i):
    return bool(i.guild and i.user.guild_permissions.manage_guild)


def manager(i, cfg, key):
    rid = cfg.get(key)
    return admin(i) or bool(rid and isinstance(i.user, discord.Member) and any(r.id == rid for r in i.user.roles))


def staff(i, role_id):
    return bool(role_id and isinstance(i.user, discord.Member) and any(r.id == role_id for r in i.user.roles))


def embed(title, description, image=None, color=PINK):
    e = discord.Embed(title=title[:256], description=description[:4000], color=discord.Color(color))
    if image:
        e.set_image(url=image)
    e.set_footer(text="CUTIE • Cozy community tools ♡")
    return e


def report_embed(number, reporter_mention, reporter_id, reported_mention, reported_id, reason):
    """Build a readable, safely mention-limited report summary for staff."""
    description = (
        f"**Report #{number:02d}**\n"
        f"Reporter: {reporter_mention} (`{reporter_id}`)\n"
        f"Reported member: {reported_mention} (`{reported_id}`)\n\n"
        f"**Reason / details**\n{reason.strip()}"
    )
    return embed("🚨 Member Report", description, color=0xF08A8A)



async def animated_success(i, title, description):
    """Show a short, polished ephemeral progress animation ending in success."""
    frames = [
        embed("✨ CUTIE • Processing", "🔄 Preparing your private request...", color=PURPLE),
        embed("✨ CUTIE • Almost there", "🗂️ Saving details and finishing setup...", color=PURPLE),
        embed(title, f"✅ **SUCCESS**\n\n{description}\n\n🎉 Done • CUTIE", color=0xA8DDB8),
    ]
    message = await i.followup.send(embed=frames[0], ephemeral=True, wait=True)
    await asyncio.sleep(0.45)
    await message.edit(embed=frames[1])
    await asyncio.sleep(0.45)
    await message.edit(embed=frames[2])


def environment_banner_url(variable):
    """Return a safe HTTP(S) banner URL from an optional environment variable."""
    value = os.getenv(variable, "").strip()
    if not value:
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme in {"http", "https"} and parsed.hostname and not parsed.username and not parsed.password:
            return value
    except ValueError:
        pass
    log.warning("Ignoring invalid panel banner URL in environment variable %s", variable)
    return None


def panel_banner_embed(url, color=PINK):
    """Create a clean image-only embed so the banner appears above panel text/buttons."""
    banner = discord.Embed(color=discord.Color(color))
    banner.set_image(url=url)
    return banner


def panel_embed_and_file(title, description, image_path=None, color=PINK):
    # Discord embed: text first, wide banner below, panel buttons underneath.
    e = embed(title, description, color=color)
    file = None
    if image_path:
        path = Path(image_path)
        if path.is_file():
            filename = path.name
            e.set_image(url=f'attachment://{filename}')
            file = discord.File(path, filename=filename)
    return e, file


def home(cfg):
    def role_status(key):
        return f"<@&{cfg[key]}>" if cfg.get(key) else "Not set"
    def channel_status(key):
        return f"<#{cfg[key]}>" if cfg.get(key) else "Not set"
    return embed("🎀 CUTIE • Ticket & Apply Control Center",
        "**Public panels**\n"
        f"🎫 Ticket panel: {channel_status('ticket_panel_channel')}\n"
        f"📝 Apply panel: {channel_status('apply_panel_channel')}\n\n"
        "**Ticket setup**\n"
        f"🗂️ Category: {channel_status('ticket_category')}\n"
        f"📜 Transcript log: {channel_status('ticket_log_channel')}\n"
        f"🎭 Ticket Staff: {role_status('ticket_staff_role')}\n"
        f"🛡️ Ticket Manager: {role_status('ticket_manager_role')}\n"
        f"🚨 Report Staff: {role_status('report_staff_role')}\n"
        f"🚨 Report Manager: {role_status('report_manager_role')}\n\n"
        "**Application setup**\n"
        f"📝 Review channel: {channel_status('apply_review_channel')}\n"
        f"🎭 Application Staff: {role_status('apply_staff_role')}\n"
        f"🛡️ Apply Manager: {role_status('apply_manager_role')}\n\n"
        f"🖼️ Ticket banner: {'Upload saved' if cfg.get('ticket_thumbnail') else ('Environment URL set' if environment_banner_url('TICKET_PANEL_BANNER') else 'Not set')} • Apply banner: {'Upload saved' if cfg.get('apply_thumbnail') else ('Environment URL set' if environment_banner_url('APPLY_PANEL_BANNER') else 'Not set')}\n\n"
        "Use Ticket Studio, Apply Studio, Permission Studio and Banner Studio below. Settings save automatically; publish panels again after changing their text or banner.")


class HomePanel(discord.ui.View):
    def __init__(self, gid):
        super().__init__(timeout=600)
        self.gid = gid
    async def interaction_check(self, i):
        if i.guild_id != self.gid or not admin(i):
            await i.response.send_message("Manage Server permission is required for setup controls 💗", ephemeral=True)
            return False
        return True
    @discord.ui.button(label="Ticket Studio", emoji="🎫", style=discord.ButtonStyle.primary, row=0)
    async def ticket(self, i, b):
        await i.response.edit_message(embed=embed("🎫 CUTIE • Ticket Studio",
            "Configure the public panel channel, ticket category, transcript log channel, Ticket Support and Report Staff roles. Edit title/description/footer, review logs and publish from here. The image manager explains the supported upload flow."),
            view=TicketStudio(self.gid))
    @discord.ui.button(label="Apply Studio", emoji="📝", style=discord.ButtonStyle.primary, row=0)
    async def apply(self, i, b):
        cfg=config(self.gid)
        await i.response.edit_message(embed=embed("📝 CUTIE • Apply Studio",
            "Choose a public panel channel and staff review channel, edit your five questions, then publish.\n"
            f"Review channel: {'<#'+str(cfg['apply_review_channel'])+'>' if cfg.get('apply_review_channel') else 'Not set'}", color=PURPLE),
            view=ApplyStudio(self.gid))
    @discord.ui.button(label="Permission Studio", emoji="🛡️", style=discord.ButtonStyle.secondary, row=1)
    async def permission(self, i, b):
        await i.response.edit_message(embed=embed("🛡️ CUTIE • Permission Studio",
            "Configure Ticket, Apply and Report Manager roles. Each area also has its own staff role. Manage Server permission is the admin override."),
            view=PermissionStudio(self.gid))
    @discord.ui.button(label="Banner Studio", emoji="🖼️", style=discord.ButtonStyle.secondary, row=1)
    async def banners(self, i, b):
        cfg=config(self.gid)
        await i.response.edit_message(embed=embed("🖼️ CUTIE • Banner Studio",
            f"Ticket banner: {'Saved' if cfg.get('ticket_thumbnail') else 'Not set'}\nApply banner: {'Saved' if cfg.get('apply_thumbnail') else 'Not set'}\n\nUpload from this same control center using the /ticket thumbnail command (select Ticket or Apply and attach an image). PNG, JPG, JPEG, WEBP and GIF are supported up to 8 MB. Use the controls below to remove saved banners. Environment banner URLs override uploaded images."),
            view=BannerStudio(self.gid))
    @discord.ui.button(label="Refresh", emoji="🔄", style=discord.ButtonStyle.secondary, row=4)
    async def refresh(self, i, b):
        await i.response.edit_message(embed=home(config(self.gid)), view=self)
    @discord.ui.button(label="Home", emoji="🏠", style=discord.ButtonStyle.secondary, row=4)
    async def go_home(self, i, b):
        await i.response.edit_message(embed=home(config(self.gid)), view=self)


class Studio(discord.ui.View):
    def __init__(self, gid):
        super().__init__(timeout=600); self.gid=gid
    async def interaction_check(self, i):
        if i.guild_id != self.gid or not admin(i):
            await i.response.send_message("Manage Server permission is required 💗", ephemeral=True); return False
        return True
    @discord.ui.button(label="Home", emoji="🏠", style=discord.ButtonStyle.secondary, row=4)
    async def home_btn(self, i, b):
        await i.response.edit_message(embed=home(config(self.gid)), view=HomePanel(self.gid))
    @discord.ui.button(label="Refresh", emoji="🔄", style=discord.ButtonStyle.secondary, row=4)
    async def refresh_btn(self, i, b):
        await animate_interaction_success(i, "Studio Settings Saved!", "Settings are saved automatically. Reopen this studio to refresh 💗", 0xECA9D2, "⚙️  ✧  🎫  ✧  💗")


class ApplyPanelTextModal(discord.ui.Modal, title="📝 Edit Apply Panel Text"):
    title_input = discord.ui.TextInput(label="Panel title", max_length=256)
    description_input = discord.ui.TextInput(label="Panel description", style=discord.TextStyle.paragraph, max_length=4000)
    def __init__(self,gid):
        super().__init__(); self.gid=gid; cfg=config(gid)
        self.title_input.default=cfg.get("apply_title") or "Join our team ✨"
        self.description_input.default=cfg.get("apply_description") or "Ready to apply? Press below and answer a few questions."
    async def on_submit(self,i):
        title=self.title_input.value.strip(); description=self.description_input.value.strip()
        if not title or not description:
            return await i.response.send_message("Title and description can't be blank. Please edit and try again 💗",ephemeral=True)
        save(self.gid,apply_title=title,apply_description=description)
        await animate_interaction_success(i, "Apply Panel Content Saved!", "Title and description saved. Press Publish Apply Panel to apply changes 💗", 0xECA9D2, "📝  ✧  📋  ✧  💗")


class TicketPanelTextModal(discord.ui.Modal, title="🎫 Edit Ticket Panel Text"):
    title_input = discord.ui.TextInput(label="Panel title", max_length=256)
    description_input = discord.ui.TextInput(label="Panel description", style=discord.TextStyle.paragraph, max_length=4000)
    footer_input = discord.ui.TextInput(label="Panel footer", max_length=2048)
    def __init__(self,gid):
        super().__init__(); self.gid=gid; cfg=config(gid)
        self.title_input.default=cfg.get("ticket_title") or "Need a little help? 🎀"
        self.description_input.default=cfg.get("ticket_description") or "Press below to open a private support ticket."
        self.footer_input.default=cfg.get("ticket_footer") or "CUTIE Support • Private tickets • Staff will assist you"
    async def on_submit(self,i):
        title=self.title_input.value.strip(); description=self.description_input.value.strip(); footer=self.footer_input.value.strip()
        if not title or not description or not footer:
            return await i.response.send_message("Title, description and footer can't be blank. Please edit and try again 💗",ephemeral=True)
        save(self.gid,ticket_title=title,ticket_description=description,ticket_footer=footer)
        await animate_interaction_success(i, "Ticket Panel Content Saved!", "Title, description and footer saved. Press Publish Ticket Panel to apply changes 💗", 0xECA9D2, "🎫  ✧  📝  ✧  💗")


class TicketStudio(Studio):
    def __init__(self,gid):
        super().__init__(gid); self.add_item(TicketPanelChannel()); self.add_item(TicketCategory()); self.add_item(TicketLogChannel())
    @discord.ui.button(label="Ticket Staff Role", emoji="🎭", style=discord.ButtonStyle.secondary, row=3)
    async def staff_role(self,i,b):
        await i.response.edit_message(embed=embed("🎭 CUTIE • Ticket Staff Role","Set or clear the role allowed to view and manage member support tickets."),view=TicketRoles(self.gid))
    @discord.ui.button(label="Report Staff Roles", emoji="🚨", style=discord.ButtonStyle.secondary, row=3)
    async def report_role(self,i,b):
        await i.response.edit_message(embed=embed("🚨 CUTIE • Report Staff Roles","Set Report Staff and Report Manager access for private report rooms."),view=ReportRoles(self.gid))
    @discord.ui.button(label="Edit Panel Text", emoji="✏️", style=discord.ButtonStyle.primary, row=3)
    async def edit_text(self,i,b):
        await i.response.send_modal(TicketPanelTextModal(self.gid))
    @discord.ui.button(label="Ticket Logs", emoji="📜", style=discord.ButtonStyle.secondary, row=3)
    async def show_logs(self,i,b):
        with connect() as con:
            rows=con.execute("SELECT ticket_number,channel_id,opener_id,status,created_at FROM cutie_tickets WHERE guild_id=? ORDER BY ticket_id DESC LIMIT 10",(self.gid,)).fetchall()
            reports=con.execute("SELECT report_number,channel_id,reporter_id,reported_user_id,status,created_at FROM cutie_reports WHERE guild_id=? ORDER BY report_id DESC LIMIT 10",(self.gid,)).fetchall()
        lines=["**Recent Tickets**"]
        lines += [f"Ticket-{r['ticket_number']:02d} • <#{r['channel_id']}> • <@{r['opener_id']}> • {r['status']} • {r['created_at']}" for r in rows] or ["No tickets recorded yet."]
        lines += ["", "**Recent Reports**"]
        lines += [f"Report-{r['report_number']:02d} • <#{r['channel_id']}> • Reporter <@{r['reporter_id']}> → <@{r['reported_user_id']}> • {r['status']}" for r in reports] or ["No reports recorded yet."]
        await i.response.send_message(embed=embed("📜 CUTIE • Ticket & Report Logs","\n".join(lines)[:4000]),ephemeral=True)
    @discord.ui.button(label="Publish Ticket Panel", emoji="📣", style=discord.ButtonStyle.success, row=3)
    async def publish(self,i,b):
        cfg=config(self.gid); ch=i.guild.get_channel(cfg.get("ticket_panel_channel")) if cfg.get("ticket_panel_channel") else None
        if not isinstance(ch,discord.TextChannel):
            return await i.response.send_message("Select a valid public text channel first 🌷",ephemeral=True)
        me=i.guild.me
        perms=ch.permissions_for(me) if me else None
        if not perms or not (perms.view_channel and perms.send_messages and perms.embed_links):
            return await i.response.send_message("CUTIE needs View Channel, Send Messages and Embed Links in the panel channel 💗",ephemeral=True)
        env_banner = environment_banner_url("TICKET_PANEL_BANNER")
        if not env_banner and cfg.get("ticket_thumbnail") and not perms.attach_files:
            return await i.response.send_message("CUTIE also needs Attach Files to publish the saved thumbnail 💗",ephemeral=True)
        panel_embed, panel_file = panel_embed_and_file(cfg["ticket_title"], cfg["ticket_description"], None if env_banner else cfg.get("ticket_thumbnail"))
        if env_banner:
            panel_embed.set_image(url=env_banner)
        panel_embed.set_footer(text=cfg.get("ticket_footer") or "CUTIE Support • Private tickets • Staff will assist you")
        try:
            # Publish one panel embed with description, wide banner image, and Need Help / Report Member buttons.
            await ch.send(embed=panel_embed, file=panel_file, view=TicketOpenView())
        except discord.HTTPException:
            log.exception("Ticket panel publish failed"); return await i.response.send_message("Publish failed. Check bot channel permissions and host logs 💗",ephemeral=True)
        await animate_interaction_success(i, "Ticket Panel Published!", f"Ticket panel published in {ch.mention} 🎫", 0xECA9D2, "🎫  ✧  📣  ✧  💗")


class ApplyStudio(Studio):
    def __init__(self,gid):
        super().__init__(gid); self.add_item(ApplyPanelChannel()); self.add_item(ApplyReviewChannel())
    @discord.ui.button(label="Application Staff Role", emoji="🎭", style=discord.ButtonStyle.secondary, row=2)
    async def staff_role(self,i,b):
        await i.response.edit_message(embed=embed("🎭 CUTIE • Application Staff Role","Choose or clear the staff role allowed to review applications.",color=PURPLE),view=ApplyRoles(self.gid))
    @discord.ui.button(label="Edit Apply Panel Text", emoji="✏️", style=discord.ButtonStyle.primary, row=2)
    async def edit_text(self,i,b):
        await i.response.send_modal(ApplyPanelTextModal(self.gid))
    @discord.ui.button(label="Edit Questions", emoji="📝", style=discord.ButtonStyle.primary, row=2)
    async def edit_questions(self,i,b):
        await i.response.send_modal(QuestionModal(self.gid))
    @discord.ui.button(label="Publish Apply Panel", emoji="📣", style=discord.ButtonStyle.success, row=3)
    async def publish(self,i,b):
        cfg=config(self.gid); ch=i.guild.get_channel(cfg.get("apply_panel_channel")) if cfg.get("apply_panel_channel") else None
        if not isinstance(ch,discord.TextChannel):
            return await i.response.send_message("Select a valid public apply panel channel first 🌷",ephemeral=True)
        review_ch=i.guild.get_channel(cfg.get("apply_review_channel")) if cfg.get("apply_review_channel") else None
        if not isinstance(review_ch,discord.TextChannel):
            return await i.response.send_message("Select a valid staff review text channel first 💗",ephemeral=True)
        review_role=i.guild.get_role(cfg.get("apply_staff_role")) if cfg.get("apply_staff_role") else None
        if not review_role:
            return await i.response.send_message("Set the Application Review Staff role in Apply Role Studio before publishing 🌷",ephemeral=True)
        me=i.guild.me
        review_perms=review_ch.permissions_for(me) if me else None
        panel_perms=ch.permissions_for(me) if me else None
        if not review_perms or not (review_perms.view_channel and review_perms.send_messages and review_perms.embed_links):
            return await i.response.send_message("CUTIE needs View Channel, Send Messages and Embed Links in the review channel 💗",ephemeral=True)
        if not panel_perms or not (panel_perms.view_channel and panel_perms.send_messages and panel_perms.embed_links):
            return await i.response.send_message("CUTIE needs View Channel, Send Messages and Embed Links in the public apply panel channel 💗",ephemeral=True)
        env_banner = environment_banner_url("APPLY_PANEL_BANNER")
        if not env_banner and cfg.get("apply_thumbnail") and not panel_perms.attach_files:
            return await i.response.send_message("CUTIE also needs Attach Files to publish the saved thumbnail 💗",ephemeral=True)
        panel_embed, panel_file = panel_embed_and_file(cfg["apply_title"], cfg["apply_description"], None if env_banner else cfg.get("apply_thumbnail"), PURPLE)
        if env_banner:
            panel_embed.set_image(url=env_banner)
        panel_embed.set_footer(text="CUTIE Team Applications • Staff will review your submission")
        try:
            # Publish one panel embed with description, wide banner image, and Apply Now button below.
            await ch.send(embed=panel_embed, file=panel_file, view=ApplyOpenView())
        except discord.HTTPException:
            log.exception("Apply panel publish failed"); return await i.response.send_message("Publish failed. Check bot permissions and host logs 💗",ephemeral=True)
        await animate_interaction_success(i, "Apply Panel Published!", f"Apply panel published in {ch.mention} 📝", 0xECA9D2, "📝  ✧  📣  ✧  💗")


class RoleStudio(Studio):
    role_key = ""
    placeholder = "Choose role"
    def __init__(self,gid):
        super().__init__(gid); self.add_item(RoleSaveSelect(self.role_key,self.placeholder))
    @discord.ui.button(label="Clear Staff Role", emoji="🗑️", style=discord.ButtonStyle.danger, row=3)
    async def clear_role(self,i,b):
        save(self.gid,**{self.role_key:None})
        await animate_interaction_success(i, "Staff Role Cleared!", "This staff role has been cleared 💗", 0xECA9D2, "🧹  ✧  🛡️  ✧  💗")


class TicketRoles(RoleStudio):
    role_key="ticket_staff_role"; placeholder="🎫 Ticket Support Staff role"

class ReportRoles(RoleStudio):
    role_key="report_staff_role"; placeholder="🚨 Report Staff role"
    def __init__(self,gid):
        super().__init__(gid); self.add_item(RoleSaveSelect("report_manager_role","🚨 Report Manager role",row=1))


class ApplyRoles(RoleStudio):
    role_key="apply_staff_role"; placeholder="📝 Application Review Staff role"


class PermissionStudio(Studio):
    def __init__(self,gid):
        super().__init__(gid); self.add_item(RoleSaveSelect("ticket_manager_role","🛡️ Ticket Manager role")); self.add_item(RoleSaveSelect("apply_manager_role","🛡️ Apply Manager role",row=1)); self.add_item(RoleSaveSelect("report_manager_role","🚨 Report Manager role",row=2))
    @discord.ui.button(label="Clear Ticket Manager", emoji="🗑️", style=discord.ButtonStyle.danger, row=3)
    async def clear_ticket_manager(self,i,b):
        save(self.gid,ticket_manager_role=None); await animate_interaction_success(i, "Ticket Manager Role Cleared!", "Ticket Manager role cleared 💗", 0xECA9D2, "🧹  ✧  🎫  ✧  💗")
    @discord.ui.button(label="Clear Apply Manager", emoji="🗑️", style=discord.ButtonStyle.danger, row=3)
    async def clear_apply_manager(self,i,b):
        save(self.gid,apply_manager_role=None); await animate_interaction_success(i, "Apply Manager Role Cleared!", "Apply Manager role cleared 💗", 0xECA9D2, "🧹  ✧  📝  ✧  💗")
    @discord.ui.button(label="Clear Report Manager", emoji="🗑️", style=discord.ButtonStyle.danger, row=3)
    async def clear_report_manager(self,i,b):
        save(self.gid,report_manager_role=None); await animate_interaction_success(i, "Report Manager Role Cleared!", "Report Manager role cleared 💗", 0xECA9D2, "🧹  ✧  📄  ✧  💗")


class BannerStudio(Studio):
    @discord.ui.button(label="Remove Ticket Banner", emoji="🗑️", style=discord.ButtonStyle.danger, row=0)
    async def remove_ticket(self,i,b):
        cfg=config(self.gid); path=cfg.get("ticket_thumbnail")
        if path:
            try:
                Path(path).unlink(missing_ok=True)
            except OSError:
                log.exception("Could not remove ticket banner file")
                return await i.response.send_message("Couldn't remove the saved banner file. Check host storage/logs 💗",ephemeral=True)
        save(self.gid,ticket_thumbnail=None)
        await animate_interaction_success(i, "Ticket Banner Removed!", "Ticket banner removed. Environment banner URL, if configured, still overrides uploads 💗", 0xECA9D2, "🧹  ✧  🎫  ✧  💗")
    @discord.ui.button(label="Remove Apply Banner", emoji="🗑️", style=discord.ButtonStyle.danger, row=0)
    async def remove_apply(self,i,b):
        cfg=config(self.gid); path=cfg.get("apply_thumbnail")
        if path:
            try:
                Path(path).unlink(missing_ok=True)
            except OSError:
                log.exception("Could not remove apply banner file")
                return await i.response.send_message("Couldn't remove the saved banner file. Check host storage/logs 💗",ephemeral=True)
        save(self.gid,apply_thumbnail=None)
        await animate_interaction_success(i, "Apply Banner Removed!", "Apply banner removed. Environment banner URL, if configured, still overrides uploads 💗", 0xECA9D2, "🧹  ✧  📝  ✧  💗")


class RoleSaveSelect(discord.ui.RoleSelect):
    def __init__(self,key,placeholder,row=0):
        super().__init__(placeholder=placeholder,min_values=1,max_values=1,row=row); self.key=key
    async def callback(self,i):
        role = self.values[0]
        if role.id == i.guild.default_role.id:
            return await i.response.send_message("The @everyone role can't be used here because it would make private tickets visible to all members. Choose a staff or manager role 💗",ephemeral=True)
        save(self.view.gid,**{self.key:role.id})
        # Verify the value was persisted for the exact guild this studio belongs to.
        saved=config(self.view.gid).get(self.key)
        if saved != role.id:
            log.error("Role selection persistence mismatch: guild_id=%s setting=%s selected_role=%s saved=%s",
                      self.view.gid,self.key,role.id,saved)
            return await i.response.send_message("Role selection couldn't be verified in this server's settings. Please retry; if it happens again, check the bot's database path and logs 💗",ephemeral=True)
        await animate_interaction_success(i, "Role Saved!", f"Saved role: {role.mention} for this server 💗", 0xECA9D2, "🛡️  ✧  🎫  ✧  💗")


class ChannelSaveSelect(discord.ui.ChannelSelect):
    key=""
    def __init__(self,placeholder,types,row=0):
        super().__init__(channel_types=types,placeholder=placeholder,min_values=1,max_values=1,row=row)
    async def callback(self,i):
        channel = self.values[0]
        save(self.view.gid,**{self.key:channel.id})
        if config(self.view.gid).get(self.key) != channel.id:
            return await i.response.send_message("Channel save couldn't be verified. Please retry and check CUTIE's database/logs if it repeats 💗",ephemeral=True)
        await animate_interaction_success(i, "Channel Saved!", f"Saved channel: {channel.mention} for this server 💗", 0xECA9D2, "📍  ✧  🎫  ✧  💗")


class TicketPanelChannel(ChannelSaveSelect):
    key="ticket_panel_channel"
    def __init__(self): super().__init__("📍 Ticket public panel channel",[discord.ChannelType.text],0)
class TicketLogChannel(ChannelSaveSelect):
    key="ticket_log_channel"
    def __init__(self): super().__init__("📜 Transcript log channel",[discord.ChannelType.text],1)
class ApplyPanelChannel(ChannelSaveSelect):
    key="apply_panel_channel"
    def __init__(self): super().__init__("📍 Apply public panel channel",[discord.ChannelType.text],0)
class ApplyReviewChannel(ChannelSaveSelect):
    key="apply_review_channel"
    def __init__(self): super().__init__("📝 Application review channel",[discord.ChannelType.text],1)


class TicketCategory(discord.ui.ChannelSelect):
    def __init__(self): super().__init__(channel_types=[discord.ChannelType.category],placeholder="🗂️ Optional ticket category",min_values=1,max_values=1,row=2)
    async def callback(self,i):
        category = self.values[0]
        save(self.view.gid,ticket_category=category.id)
        if config(self.view.gid).get("ticket_category") != category.id:
            return await i.response.send_message("Ticket category save couldn't be verified. Please retry 💗",ephemeral=True)
        await animate_interaction_success(i, "Ticket Category Saved!", f"New tickets will use {category.name} when configured 📁", 0xECA9D2, "📁  ✧  🎫  ✧  💗")


class QuestionModal(discord.ui.Modal,title="📝 CUTIE • Application Questions"):
    q1=discord.ui.TextInput(label="Question 1",max_length=180)
    q2=discord.ui.TextInput(label="Question 2",max_length=180)
    q3=discord.ui.TextInput(label="Question 3",max_length=180)
    q4=discord.ui.TextInput(label="Question 4",max_length=180)
    q5=discord.ui.TextInput(label="Question 5",max_length=180)
    def __init__(self,gid):
        super().__init__(); self.gid=gid; cfg=config(gid)
        for n,f in enumerate((self.q1,self.q2,self.q3,self.q4,self.q5),1):
            f.default=cfg.get(f"question_{n}") or QUESTIONS[n-1]
    async def on_submit(self,i):
        values = {f"question_{n}":f.value.strip() for n,f in enumerate((self.q1,self.q2,self.q3,self.q4,self.q5),1)}
        save(self.gid,**values)
        saved = config(self.gid)
        if any(saved.get(key) != value for key,value in values.items()):
            return await i.response.send_message("Question save couldn't be verified. Please retry and check CUTIE's database/logs if it repeats 💗",ephemeral=True)
        await animate_interaction_success(i, "Application Questions Saved!", "All five application questions are saved for this server 💗", 0xECA9D2, "📝  ✧  📋  ✧  💗")


class TicketOpenView(discord.ui.View):
    def __init__(self): super().__init__(timeout=None)
    @discord.ui.button(label="Need Help",emoji="🎫",style=discord.ButtonStyle.success,row=0,custom_id="cutie:ticket:create")
    async def create_ticket(self,i,b):
        cfg=config(i.guild_id)
        staff_role=i.guild.get_role(cfg.get("ticket_staff_role")) if cfg.get("ticket_staff_role") else None
        if not staff_role:
            return await i.response.send_message("Ticket support staff role isn't configured yet. Please contact a server admin 🌷", ephemeral=True)
        if not i.guild.me or not i.guild.me.guild_permissions.manage_channels:
            return await i.response.send_message("CUTIE needs Manage Channels permission to create private tickets 💗", ephemeral=True)
        cat=i.guild.get_channel(cfg.get("ticket_category")) if cfg.get("ticket_category") else None
        if cfg.get("ticket_category") and not isinstance(cat,discord.CategoryChannel):
            return await i.response.send_message("The saved ticket category no longer exists. Ask an admin to select it again in Ticket Studio 🌷",ephemeral=True)
        if isinstance(cat,discord.CategoryChannel):
            cat_perms=cat.permissions_for(i.guild.me)
            if not cat_perms.view_channel or not cat_perms.manage_channels:
                return await i.response.send_message("CUTIE needs View Channel and Manage Channels access in the selected ticket category 💗",ephemeral=True)
        with connect() as con:
            row=con.execute("SELECT channel_id FROM cutie_tickets WHERE guild_id=? AND opener_id=? AND status='open'",(i.guild_id,i.user.id)).fetchone()
        if row:
            existing=i.guild.get_channel(row["channel_id"])
            if existing: return await i.response.send_message(f"You already have an open ticket: {existing.mention} 💗",ephemeral=True)
            with connect() as con:
                con.execute("UPDATE cutie_tickets SET status='closed' WHERE guild_id=? AND channel_id=?",(i.guild_id,row["channel_id"]))
                con.commit()
        overwrites={i.guild.default_role:discord.PermissionOverwrite(view_channel=False),
                    i.user:discord.PermissionOverwrite(view_channel=True,send_messages=True,read_message_history=True)}
        if i.guild.me: overwrites[i.guild.me]=discord.PermissionOverwrite(view_channel=True,send_messages=True,read_message_history=True,manage_channels=True)
        sr=i.guild.get_role(cfg.get("ticket_staff_role")) if cfg.get("ticket_staff_role") else None
        if sr: overwrites[sr]=discord.PermissionOverwrite(view_channel=True,send_messages=True,read_message_history=True)
        manager_role=i.guild.get_role(cfg.get("ticket_manager_role")) if cfg.get("ticket_manager_role") else None
        if manager_role: overwrites[manager_role]=discord.PermissionOverwrite(view_channel=True,send_messages=True,read_message_history=True)
        await i.response.defer(ephemeral=True,thinking=True)
        try:
            ch=await i.guild.create_text_channel("ticket-pending",
                category=cat if isinstance(cat,discord.CategoryChannel) else None,overwrites=overwrites,reason="CUTIE support ticket")
            try:
                with connect() as con:
                    con.execute("BEGIN IMMEDIATE")
                    number=con.execute("SELECT COALESCE(MAX(ticket_number),0)+1 FROM cutie_tickets WHERE guild_id=?",(i.guild_id,)).fetchone()[0]
                    con.execute("INSERT INTO cutie_tickets(guild_id,ticket_number,channel_id,opener_id,created_at) VALUES(?,?,?,?,?)",(i.guild_id,number,ch.id,i.user.id,datetime.now(timezone.utc).isoformat()))
                    con.commit()
                    ticket_row=con.execute("SELECT ticket_id,ticket_number FROM cutie_tickets WHERE channel_id=?",(ch.id,)).fetchone()
                await ch.edit(name=numbered_channel_name("Ticket",ticket_row["ticket_number"]),reason="Set per-server sequential CUTIE ticket channel name")
            except sqlite3.IntegrityError:
                # Another click may have created a ticket after our initial lookup.
                try:
                    await ch.delete(reason="CUTIE duplicate ticket cleanup")
                except discord.HTTPException:
                    log.exception("Could not clean up duplicate ticket channel")
                try:
                    with connect() as con:
                        row=con.execute("SELECT channel_id FROM cutie_tickets WHERE guild_id=? AND opener_id=? AND status='open'",(i.guild_id,i.user.id)).fetchone()
                    existing=i.guild.get_channel(row["channel_id"]) if row else None
                except sqlite3.Error:
                    log.exception("Could not retrieve existing ticket after duplicate insert")
                    existing=None
                await i.followup.send(f"You already have an open ticket: {existing.mention} 💗" if existing else "A ticket was already created or database lookup failed. Please check the ticket channel list and ask an admin if needed 💗",ephemeral=True)
                return
            except sqlite3.Error:
                log.exception("Ticket database insert failed")
                try:
                    await ch.delete(reason="CUTIE ticket database insert failed; cleanup")
                except discord.HTTPException:
                    log.exception("Could not clean up channel after ticket database failure")
                await i.followup.send("CUTIE created a channel but couldn't save its ticket record. Cleanup was attempted; please check the channel list and host database/logs before trying again 🌷",ephemeral=True)
                return
            except discord.HTTPException:
                log.exception("Could not rename ticket channel after database insert")
                try:
                    with connect() as con:
                        con.execute("DELETE FROM cutie_tickets WHERE channel_id=? AND status='open'",(ch.id,))
                        con.commit()
                except sqlite3.Error: log.exception("Could not roll back ticket DB record after channel rename failure")
                try: await ch.delete(reason="CUTIE ticket rename failed cleanup")
                except discord.HTTPException: log.exception("Could not clean up ticket channel after rename failure")
                await i.followup.send("CUTIE couldn't finish naming your ticket channel; cleanup was attempted. Please try again or contact staff 🌷",ephemeral=True)
                return
            try:
                await ch.send(embed=embed("🎫 Support Ticket",f"Hi {i.user.mention}! Describe your issue here and our staff will help.\n\n"
                    f"Support role: {sr.mention if sr else 'Not configured'}\nUse Claim or Close & Transcript below.",color=PURPLE),
                    view=TicketControls(),allowed_mentions=discord.AllowedMentions(users=True,roles=False,everyone=False))
            except discord.HTTPException:
                with connect() as con:
                    con.execute("UPDATE cutie_tickets SET status='closed' WHERE guild_id=? AND channel_id=? AND status='open'",(i.guild_id,ch.id))
                    con.commit()
                try:
                    await ch.delete(reason="CUTIE ticket setup message failed; cleaning up")
                except discord.HTTPException:
                    log.exception("Ticket welcome message failed and channel cleanup failed")
                await i.followup.send("Ticket channel was created, but CUTIE couldn't send its setup message. The incomplete ticket was closed and cleanup attempted. Check bot channel permissions/logs, then try again 💗",ephemeral=True)
                return
            await animated_success(i, "🎫 Ticket Created Successfully", f"Your private ticket is ready: {ch.mention}. Support staff can now help you.")
        except discord.HTTPException:
            log.exception("Ticket creation failed"); await i.followup.send("Couldn't create ticket. CUTIE needs Manage Channels and category access 💗",ephemeral=True)


    @discord.ui.button(label="Report Member",emoji="🚨",style=discord.ButtonStyle.danger,row=0,custom_id="cutie:report:open")
    async def report_member(self,i,b):
        if not i.guild or not i.guild.me or not i.guild.me.guild_permissions.manage_channels:
            return await i.response.send_message("CUTIE needs Manage Channels permission to create a private report channel 💗",ephemeral=True)
        cfg=config(i.guild_id)
        staff_role_id=cfg.get("report_staff_role")
        if not staff_role_id:
            log.warning("Report Member clicked with no Report Staff role saved: guild_id=%s",i.guild_id)
            return await i.response.send_message("Report Staff role is missing from this server's saved settings. Admin: open /ticket setup → Ticket Studio → Report Staff Roles, select the role again, wait for the 'saved for this server' confirmation, then press Refresh. If it still fails, restart/redeploy CUTIE so it uses the same persistent database 💗",ephemeral=True)
        if not i.guild.get_role(staff_role_id):
            log.warning("Saved Report Staff role no longer exists in guild: guild_id=%s role_id=%s",i.guild_id,staff_role_id)
            return await i.response.send_message("The saved Report Staff role ID isn't present in this server anymore (the role may have been deleted or changed servers). Admin: select the current staff role again in /ticket setup → Ticket Studio → Report Staff Roles 💗",ephemeral=True)
        await i.response.send_message("Select the member you want to report. They will not be given access to the report channel.",view=ReportTargetView(),ephemeral=True)


class ReportTargetView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=180)
        select = discord.ui.UserSelect(placeholder="🔎 Search member to report", min_values=1, max_values=1)
        select.callback = self.target
        self.add_item(select)

    async def target(self, i):
        target = i.data.get("values", [])
        if not target:
            return await i.response.send_message("Please select a server member first 🌷", ephemeral=True)
        target_id = int(target[0])
        if target_id == i.user.id:
            return await i.response.send_message("You can't report yourself through this panel 🌷", ephemeral=True)
        if target_id == i.guild.me.id:
            return await i.response.send_message("Please select a server member, not CUTIE 🌷", ephemeral=True)
        await i.response.send_modal(ReportReasonModal(target_id))


class ReportReasonModal(discord.ui.Modal):
    def __init__(self,target_id):
        super().__init__(title="🚨 CUTIE • Member Report")
        self.target_id=target_id
        self.reason=discord.ui.TextInput(label="Report reason / details",style=discord.TextStyle.paragraph,min_length=5,max_length=1000,required=True,placeholder="Explain what happened clearly...")
        self.add_item(self.reason)
    async def on_submit(self,i):
        cfg=config(i.guild_id); staff_role=i.guild.get_role(cfg.get("report_staff_role")) if cfg.get("report_staff_role") else None
        manager_role=i.guild.get_role(cfg.get("report_manager_role")) if cfg.get("report_manager_role") else None
        if not staff_role:
            return await i.response.send_message("Report Staff role is not configured. Please contact an admin 🌷",ephemeral=True)
        if not i.guild.me or not i.guild.me.guild_permissions.manage_channels:
            return await i.response.send_message("CUTIE needs Manage Channels permission 💗",ephemeral=True)
        await i.response.defer(ephemeral=True,thinking=True)
        overwrites={i.guild.default_role:discord.PermissionOverwrite(view_channel=False),i.guild.me:discord.PermissionOverwrite(view_channel=True,send_messages=True,read_message_history=True,manage_channels=True),staff_role:discord.PermissionOverwrite(view_channel=True,send_messages=True,read_message_history=True)}
        if manager_role: overwrites[manager_role]=discord.PermissionOverwrite(view_channel=True,send_messages=True,read_message_history=True)
        ch=None
        report_saved=False
        try:
            ch=await i.guild.create_text_channel("report-pending",overwrites=overwrites,reason="CUTIE private member report")
            with connect() as con:
                con.execute("BEGIN IMMEDIATE")
                number=con.execute("SELECT COALESCE(MAX(report_number),0)+1 FROM cutie_reports WHERE guild_id=?",(i.guild_id,)).fetchone()[0]
                con.execute("INSERT INTO cutie_reports(guild_id,report_number,channel_id,reporter_id,reported_user_id,reason,created_at) VALUES(?,?,?,?,?,?,?)",(i.guild_id,number,ch.id,i.user.id,self.target_id,self.reason.value.strip(),datetime.now(timezone.utc).isoformat()))
                con.commit()
                report_saved=True
            await ch.edit(name=numbered_channel_name("Report",number),reason="Set sequential CUTIE report channel name")
            target=i.guild.get_member(self.target_id)
            e=report_embed(number, i.user.mention, i.user.id, target.mention if target else f"<@{self.target_id}>", self.target_id, self.reason.value)
            # Keep report mentions readable without pinging the reported member.
            await ch.send(embed=e,allowed_mentions=discord.AllowedMentions.none())
            await animated_success(i, "🚨 Report Submitted Successfully", f"Your private report channel is {ch.mention}. Only report staff, report managers, and server admins can view it. Staff will review your report.")
        except (discord.HTTPException,sqlite3.Error):
            log.exception("Member report creation failed")
            if report_saved and ch:
                try:
                    with connect() as con:
                        con.execute("DELETE FROM cutie_reports WHERE guild_id=? AND channel_id=?",(i.guild_id,ch.id))
                        con.commit()
                except sqlite3.Error:
                    log.exception("Could not roll back report DB record after channel setup failure")
            if ch:
                try: await ch.delete(reason="CUTIE report creation failed cleanup")
                except discord.HTTPException: log.exception("Could not clean up failed report channel")
            await i.followup.send("Couldn't complete the report. Cleanup was attempted; please contact server staff and check CUTIE host logs 🌷",ephemeral=True)


class TicketControls(discord.ui.View):
    def __init__(self): super().__init__(timeout=None)
    async def ticket_row(self,i):
        with connect() as con: row=con.execute("SELECT * FROM cutie_tickets WHERE guild_id=? AND channel_id=?",(i.guild_id,i.channel_id)).fetchone()
        if not row or row["status"]!="open":
            await i.response.send_message("Ticket already closed or not registered 🌷",ephemeral=True); return None
        return dict(row)
    @discord.ui.button(label="Claim",emoji="🙋",style=discord.ButtonStyle.primary,custom_id="cutie:ticket:claim")
    async def claim(self,i,b):
        row=await self.ticket_row(i)
        if not row:return
        cfg=config(i.guild_id)
        if not manager(i,cfg,"ticket_manager_role") and not staff(i,cfg.get("ticket_staff_role")):
            return await i.response.send_message("Only ticket staff or Ticket Manager can claim 💗",ephemeral=True)
        try:
            with connect() as con:
                changed=con.execute(
                    "UPDATE cutie_tickets SET claimed_by=? WHERE ticket_id=? AND status='open' AND claimed_by IS NULL",
                    (i.user.id,row["ticket_id"])
                ).rowcount
                con.commit()
        except sqlite3.Error:
            log.exception("Ticket claim database update failed")
            return await i.response.send_message("Couldn't save the claim due to a database issue. Please try again or contact an admin 🌷",ephemeral=True)
        if not changed:
            with connect() as con:
                current=con.execute("SELECT claimed_by,status FROM cutie_tickets WHERE ticket_id=?",(row["ticket_id"],)).fetchone()
            if not current or current["status"]!="open":
                return await i.response.send_message("This ticket is already closed 🌷",ephemeral=True)
            claimed=i.guild.get_member(current["claimed_by"]) if current["claimed_by"] else None
            return await i.response.send_message(f"Already claimed by {claimed.mention if claimed else 'another staff member'} 💗",ephemeral=True)
        await i.response.send_message(embed=embed("🙋 Ticket Claimed",f"{i.user.mention} is handling this ticket 💗",color=PURPLE))
    @discord.ui.button(label="Close & Transcript",emoji="🔒",style=discord.ButtonStyle.danger,custom_id="cutie:ticket:close")
    async def close(self,i,b):
        row=await self.ticket_row(i)
        if not row:return
        cfg=config(i.guild_id)
        if i.user.id!=row["opener_id"] and not manager(i,cfg,"ticket_manager_role") and not staff(i,cfg.get("ticket_staff_role")):
            return await i.response.send_message("Only opener, ticket staff, or Ticket Manager can close 💗",ephemeral=True)
        await i.response.defer(ephemeral=True,thinking=True)
        try:
            with connect() as con:
                changed=con.execute("UPDATE cutie_tickets SET status='closing' WHERE ticket_id=? AND status='open'",(row["ticket_id"],)).rowcount
                con.commit()
        except sqlite3.Error:
            log.exception("Ticket close reservation failed")
            return await i.followup.send("Couldn't start closing this ticket because of a database issue. Please try again or contact an admin 🌷",ephemeral=True)
        if not changed:
            return await i.followup.send("This ticket is already being closed or has been closed 🌷",ephemeral=True)
        lines=[f"CUTIE Transcript | Server {i.guild.name} | Channel {i.channel.name}",
               f"Opener ID {row['opener_id']} | Opened {row['created_at']}",
               f"Closed by {i.user} ({i.user.id})",""]
        try:
            async for m in i.channel.history(limit=500,oldest_first=True):
                body=m.content or ""
                if m.embeds: body+=" [embed: "+" | ".join((e.title or "")+" "+(e.description or "") for e in m.embeds)+"]"
                if m.attachments: body+=" [attachments: "+", ".join(a.url for a in m.attachments)+"]"
                lines.append(f"[{m.created_at.isoformat()}] {m.author} ({m.author.id}): {body}")
        except discord.HTTPException:
            lines.append("Transcript incomplete: Discord history fetch failed.")
            log.exception("Ticket transcript history fetch failed")
        logch=i.guild.get_channel(cfg.get('ticket_log_channel')) if cfg.get('ticket_log_channel') else None
        transcript_sent=False
        payload='\n'.join(lines).encode('utf-8')
        if len(payload)>7_500_000: payload=payload[:7_500_000]+b'\n[Transcript truncated to fit Discord upload limit.]'
        # Make a private per-ticket transcript room using Help-desk-NN numbering.
        try:
            log_overwrites={i.guild.default_role:discord.PermissionOverwrite(view_channel=False)}
            if i.guild.me: log_overwrites[i.guild.me]=discord.PermissionOverwrite(view_channel=True,send_messages=True,read_message_history=True,manage_channels=True)
            staff_role=i.guild.get_role(cfg.get('ticket_staff_role')) if cfg.get('ticket_staff_role') else None
            manager_role=i.guild.get_role(cfg.get('ticket_manager_role')) if cfg.get('ticket_manager_role') else None
            if staff_role: log_overwrites[staff_role]=discord.PermissionOverwrite(view_channel=True,send_messages=True,read_message_history=True)
            if manager_role: log_overwrites[manager_role]=discord.PermissionOverwrite(view_channel=True,send_messages=True,read_message_history=True)
            category=i.guild.get_channel(cfg.get('ticket_category')) if cfg.get('ticket_category') else None
            log_channel=await i.guild.create_text_channel(numbered_channel_name('Help-desk',row['ticket_number']),category=category if isinstance(category,discord.CategoryChannel) else None,overwrites=log_overwrites,reason='CUTIE ticket transcript log')
            await log_channel.send(embed=embed('📜 Ticket Transcript',f"Ticket #{row['ticket_id']} • Closed by {i.user.mention}"),file=discord.File(io.BytesIO(payload),filename=f"ticket-{row['ticket_id']}.txt"))
            transcript_sent=True
        except discord.HTTPException: log.exception('Help-desk transcript channel creation/delivery failed')
        # Keep the configured shared transcript channel as an additional archive destination.
        if isinstance(logch,discord.TextChannel):
            try:
                await logch.send(embed=embed('📜 Ticket Transcript',f"Ticket #{row['ticket_id']} • Closed by {i.user.mention}"),file=discord.File(io.BytesIO(payload),filename=f"ticket-{row['ticket_id']}.txt"))
                transcript_sent=True
            except discord.HTTPException: log.exception('Shared transcript delivery failed')
        try:
            with connect() as con:
                changed=con.execute("UPDATE cutie_tickets SET status='closed' WHERE ticket_id=? AND status='closing'",(row["ticket_id"],)).rowcount
                con.commit()
        except sqlite3.Error:
            log.exception("Ticket close final database update failed")
            await i.followup.send("Transcript processing finished, but CUTIE couldn't finalize the ticket status. It may remain marked as closing; please check the host database/logs 🌷",ephemeral=True)
            return
        if not changed:
            return await i.followup.send("Ticket close status changed unexpectedly. Please ask an admin to check host logs 🌷",ephemeral=True)
        channel_locked=False; final_message_sent=False
        try:
            # Use the saved user ID even if Discord's member cache is cold.
            # Permission overwrites can target a Snowflake/Object by ID, so a
            # restart or cache miss must not leave the ticket opener unlocked.
            opener = i.guild.get_member(row["opener_id"]) or discord.Object(id=row["opener_id"])
            await i.channel.set_permissions(opener, view_channel=False, reason="CUTIE ticket closed")
            channel_locked=True
        except discord.HTTPException: log.exception("Ticket closed in database but channel permission lock failed")
        transcript_status='sent to log channel' if transcript_sent else 'not delivered; check the log channel and bot permissions'
        try:
            await i.channel.send(embed=embed("🔒 Ticket Closed",f"Closed by {i.user}. Transcript {transcript_status} 💗"))
            final_message_sent=True
        except discord.HTTPException: log.exception("Ticket close final message failed")
        details=[]
        if not channel_locked: details.append("channel permissions could not be locked")
        if not final_message_sent: details.append("close notice could not be posted")
        if not transcript_sent: details.append("transcript delivery failed or no log channel is set")
        if details: await i.followup.send("Ticket status is closed in CUTIE's database, but: "+", ".join(details)+". Please check bot permissions and host logs 🌷",ephemeral=True)
        else: await i.followup.send("Ticket closed, channel locked, and transcript sent to the configured log channel 💗",ephemeral=True)


class ApplyOpenView(discord.ui.View):
    def __init__(self): super().__init__(timeout=None)
    @discord.ui.button(label="Apply Now",emoji="📝",style=discord.ButtonStyle.success,custom_id="cutie:apply:open")
    async def open_apply(self,i,b):
        with connect() as con: row=con.execute("SELECT 1 FROM cutie_applications WHERE guild_id=? AND applicant_id=? AND status='pending'",(i.guild_id,i.user.id)).fetchone()
        if row:return await i.response.send_message("You already have a pending application 💗",ephemeral=True)
        await i.response.send_modal(ApplicationModal(i.guild_id))


class ApplicationModal(discord.ui.Modal):
    def __init__(self,gid):
        super().__init__(title="📝 CUTIE • Team Application"); self.gid=gid; cfg=config(gid); self.fields=[]
        for n in range(1,6):
            f=discord.ui.TextInput(label=(cfg.get(f"question_{n}") or QUESTIONS[n-1])[:45],style=discord.TextStyle.paragraph,max_length=800,required=n<=3)
            self.add_item(f); self.fields.append(f)
    async def on_submit(self,i):
        cfg=config(self.gid); ch=i.guild.get_channel(cfg.get('apply_review_channel')) if cfg.get('apply_review_channel') else None
        if not isinstance(ch,discord.TextChannel): return await i.response.send_message('Application review channel is not configured 🌷',ephemeral=True)
        staff_role=i.guild.get_role(cfg.get('apply_staff_role')) if cfg.get('apply_staff_role') else None
        if not staff_role: return await i.response.send_message('Application review staff role is not configured. Please contact a server admin 🌷',ephemeral=True)
        if not i.guild.me or not i.guild.me.guild_permissions.manage_channels:
            return await i.response.send_message('CUTIE needs Manage Channels permission to create private application channels 💗',ephemeral=True)
        application_embed=embed('📝 New Team Application',f'Applicant: {i.user.mention} (ID {i.user.id})\nSubmitted {datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}',color=PURPLE)
        for n,field in enumerate(self.fields,1):
            question=(cfg.get(f'question_{n}') or QUESTIONS[n-1])[:256]
            answer=field.value.strip() or '(No answer provided)'
            application_embed.add_field(name=question,value=answer[:1024],inline=False)
        await i.response.defer(ephemeral=True,thinking=True)
        msg=None; application_channel=None
        try:
            staff_role=i.guild.get_role(cfg.get('apply_staff_role')) if cfg.get('apply_staff_role') else None
            manager_role=i.guild.get_role(cfg.get('apply_manager_role')) if cfg.get('apply_manager_role') else None
            overwrites={i.guild.default_role:discord.PermissionOverwrite(view_channel=False),i.user:discord.PermissionOverwrite(view_channel=True,send_messages=True,read_message_history=True)}
            if i.guild.me: overwrites[i.guild.me]=discord.PermissionOverwrite(view_channel=True,send_messages=True,read_message_history=True,manage_channels=True)
            if staff_role: overwrites[staff_role]=discord.PermissionOverwrite(view_channel=True,send_messages=True,read_message_history=True)
            if manager_role: overwrites[manager_role]=discord.PermissionOverwrite(view_channel=True,send_messages=True,read_message_history=True)
            application_channel=await i.guild.create_text_channel('apply-pending',overwrites=overwrites,reason='CUTIE private application channel')
            msg=await application_channel.send(embed=application_embed,view=ReviewView(),allowed_mentions=discord.AllowedMentions(users=True,roles=False,everyone=False))
            try:
                with connect() as con:
                    con.execute("BEGIN IMMEDIATE")
                    number=con.execute("SELECT COALESCE(MAX(application_number),0)+1 FROM cutie_applications WHERE guild_id=?",(i.guild_id,)).fetchone()[0]
                    con.execute('INSERT INTO cutie_applications(guild_id,application_number,applicant_id,review_channel_id,review_message_id,created_at) VALUES(?,?,?,?,?,?)',(i.guild_id,number,i.user.id,application_channel.id,msg.id,datetime.now(timezone.utc).isoformat()))
                    con.commit()
                    app_row=con.execute('SELECT application_id,application_number FROM cutie_applications WHERE review_message_id=?',(msg.id,)).fetchone()
                try:
                    await application_channel.edit(name=numbered_channel_name('Apply',app_row['application_number']),reason='Set per-server sequential application channel name')
                except discord.HTTPException:
                    log.exception('Could not rename application channel after DB insert')
                    with connect() as con:
                        con.execute("DELETE FROM cutie_applications WHERE review_message_id=? AND status='pending'",(msg.id,))
                        con.commit()
                    try: await application_channel.delete(reason='CUTIE application rename failed cleanup')
                    except discord.HTTPException: log.exception('Could not clean up application channel after rename failure')
                    await i.followup.send('CUTIE could not finish naming your application channel; cleanup was attempted. Please try again 🌷',ephemeral=True)
                    return
                try:
                    await ch.send(embed=embed('📝 New Application Received',f'Applicant: {i.user.mention}\nPrivate review channel: {application_channel.mention}',color=PURPLE),allowed_mentions=discord.AllowedMentions(users=True,roles=False,everyone=False))
                except discord.HTTPException:
                    log.exception('Application submitted but staff review-channel notification failed')
            except sqlite3.IntegrityError:
                try: await application_channel.delete(reason='CUTIE duplicate application cleanup')
                except discord.HTTPException: log.exception('Could not clean up duplicate application channel')
                return await i.followup.send('You already have a pending application 💗',ephemeral=True)
            except sqlite3.Error:
                log.exception('Application database insert failed')
                try: await application_channel.delete(reason='CUTIE application DB failure cleanup')
                except discord.HTTPException: log.exception('Could not clean up application channel after database failure')
                await i.followup.send('CUTIE could not save your application. Cleanup was attempted; please try again later 🌷',ephemeral=True)
                return
            await animated_success(i, "📝 Application Submitted Successfully", f"Your private review channel is {application_channel.mention}. Staff will review your application.")
        except discord.HTTPException:
            log.exception('Application channel creation/submission failed')
            if application_channel:
                try: await application_channel.delete(reason='CUTIE failed application cleanup')
                except discord.HTTPException: log.exception('Could not clean up failed application channel')
            await i.followup.send('Could not submit your application. Please check bot permissions and try again 🌷',ephemeral=True)

class ReviewView(discord.ui.View):
    def __init__(self):super().__init__(timeout=None)
    async def decide(self,i,status):
        cfg=config(i.guild_id)
        if not manager(i,cfg,"apply_manager_role") and not staff(i,cfg.get("apply_staff_role")):
            return await i.response.send_message("Only application staff, Apply Manager, or server admins can review 💗",ephemeral=True)
        await i.response.defer(ephemeral=True,thinking=True)
        try:
            with connect() as con:
                row=con.execute("SELECT * FROM cutie_applications WHERE guild_id=? AND review_message_id=?",(i.guild_id,i.message.id)).fetchone()
                if not row or row["status"]!="pending": return await i.followup.send("Already reviewed 🌷",ephemeral=True)
                changed=con.execute("UPDATE cutie_applications SET status=? WHERE application_id=? AND status='pending'",(status,row["application_id"])).rowcount
                con.commit()
        except sqlite3.Error:
            log.exception("Application review database update failed")
            return await i.followup.send("Couldn't save this review decision because of a database issue. No decision was confirmed; please try again or contact an admin 🌷",ephemeral=True)
        if not changed: return await i.followup.send("This application was already reviewed 🌷",ephemeral=True)
        e=i.message.embeds[0] if i.message.embeds else embed("Application","Reviewed")
        e.color=discord.Color(0xA8DDB8 if status=="accepted" else 0xF0A4A4)
        e.add_field(name="Status",value=f"{status.title()} by {i.user.mention}",inline=False)
        review_message_updated=False
        try:
            await i.message.edit(embed=e,view=None)
            review_message_updated=True
        except discord.HTTPException: log.exception("Application status saved, but review message update failed")
        if not review_message_updated:
            await i.followup.send(f"Decision saved as **{status}** in CUTIE's database, but the review message buttons couldn't be removed. Further clicks will be blocked by the saved status. Please manually update/archive this message 🌷",ephemeral=True)
        member=i.guild.get_member(row["applicant_id"])
        if member:
            try:
                await member.send(embed=embed(f"Application {status.title()}","Thank you for applying. Contact server staff if you have questions 💗",color=PURPLE))
            except discord.HTTPException:
                log.exception("Application decision saved but applicant DM failed")
                try: await i.followup.send(f"Decision saved as **{status}**, but I couldn't DM the applicant (they may have DMs closed). Please notify them manually 💗",ephemeral=True)
                except discord.HTTPException: log.exception("Could not notify reviewer about applicant DM failure")
    @discord.ui.button(label="Accept",emoji="✅",style=discord.ButtonStyle.success,custom_id="cutie:apply:accept")
    async def accept(self,i,b):await self.decide(i,"accepted")
    @discord.ui.button(label="Reject",emoji="❌",style=discord.ButtonStyle.danger,custom_id="cutie:apply:reject")
    async def reject(self,i,b):await self.decide(i,"rejected")


class TicketGroup(app_commands.Group):
    def __init__(self):super().__init__(name="ticket",description="CUTIE ticket and application studios")
    @app_commands.command(name="setup",description="Open CUTIE Ticket & Apply Control Panel")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    async def setup_panel(self,i):
        await i.response.send_message(embed=home(config(i.guild_id)),view=HomePanel(i.guild_id),ephemeral=True)
    @app_commands.command(name="thumbnail",description="Upload panel thumbnail image attachment")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.choices(panel=[app_commands.Choice(name="Ticket",value="ticket"),app_commands.Choice(name="Apply",value="apply")])
    async def thumbnail(self,i,panel:app_commands.Choice[str],image:discord.Attachment):
        extension=Path(image.filename or "").suffix.lower()
        if extension not in ALLOWED_IMAGE_EXTENSIONS or (image.content_type and not image.content_type.startswith("image/")):
            return await i.response.send_message("Upload a PNG, JPG, JPEG, WEBP or GIF image 🖼️",ephemeral=True)
        if image.size>MAX_IMAGE_BYTES:return await i.response.send_message("Image limit is 8 MB 💗",ephemeral=True)
        try:
            data=await image.read()
            if len(data)>MAX_IMAGE_BYTES or not valid_image_bytes(extension,data):
                return await i.response.send_message("This file doesn't match a supported real image format, or exceeds 8 MB 💗",ephemeral=True)
            DATA_DIR.mkdir(parents=True,exist_ok=True)
            target=DATA_DIR/f"cutie_{panel.value}_thumbnail_{i.guild_id}{extension}"
            previous=config(i.guild_id).get(panel.value+"_thumbnail")
            target.write_bytes(data)
            save(i.guild_id,**{panel.value+"_thumbnail":str(target)})
            # Remove an older extension variant only after the new upload was saved.
            if previous and previous != str(target):
                try:
                    Path(previous).unlink(missing_ok=True)
                except OSError:
                    log.warning("New %s banner saved, but old banner file cleanup failed: %s",panel.value,previous,exc_info=True)
        except (OSError,discord.HTTPException):
            log.exception("Panel thumbnail save failed")
            return await i.response.send_message("Couldn't save this image. Check host storage and try again 💗",ephemeral=True)
        await i.response.send_message(embed=embed("🖼️ Thumbnail Saved",f"Saved image for {panel.name} panel on the host. Publish/re-publish the panel to apply it 💗"),ephemeral=True)


async def setup(bot):
    await init_db()
    bot.add_view(TicketOpenView()); bot.add_view(TicketControls())
    bot.add_view(ApplyOpenView()); bot.add_view(ReviewView())
    bot.tree.add_command(TicketGroup())