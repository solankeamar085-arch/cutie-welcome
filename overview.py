import sqlite3
import discord
from discord import app_commands

from config import DB_PATH
from database import get_settings
from security_automod import RULES, get_all_automod_configs
from security_antinuke import RULES as ANTINUKE_RULES, get_rule_config
import leveling

ACCENT = 0xECA9D2


def _db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def _table_exists(con, name):
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _count(con, table, guild_id):
    if not _table_exists(con, table):
        return 0
    try:
        row = con.execute(f"SELECT COUNT(*) FROM {table} WHERE guild_id=?", (guild_id,)).fetchone()
        return int(row[0])
    except sqlite3.Error:
        return 0


def _embed_studio_configured(con, guild_id):
    """True when this guild has saved an Embed Studio publish channel."""
    if not _table_exists(con, "cutie_custom_embeds"):
        return False
    try:
        row = con.execute(
            "SELECT channel_id FROM cutie_custom_embeds WHERE guild_id=?", (guild_id,)
        ).fetchone()
        return bool(row and row["channel_id"])
    except sqlite3.Error:
        return False


async def _snapshot(guild):
    settings = await get_settings(guild.id)
    level_cfg = await leveling.get_config(guild.id)
    with _db() as con:
        ta = con.execute("SELECT * FROM cutie_ta_config WHERE guild_id=?", (guild.id,)).fetchone() if _table_exists(con, "cutie_ta_config") else None
        role_panels = _count(con, "role_panels", guild.id)
        tickets = _count(con, "cutie_tickets", guild.id)
        reports = _count(con, "cutie_reports", guild.id)
        applications = _count(con, "cutie_applications", guild.id)
        embed_studio = _embed_studio_configured(con, guild.id)

    modules = [
        ("🌷 Welcome", bool(settings.get("enabled") and settings.get("channel_id"))),
        ("🌙 Goodbye", bool(settings.get("goodbye_enabled") and (settings.get("goodbye_channel_id") or settings.get("channel_id")))),
        ("📈 Level / XP", bool(level_cfg.get("enabled"))),
        ("🎫 Ticket", bool(ta and ta["ticket_panel_channel"] and ta["ticket_category"] and ta["ticket_staff_role"])),
        ("🚨 Report", bool(ta and ta["report_staff_role"])),
        ("📝 Apply", bool(ta and ta["apply_panel_channel"] and ta["apply_review_channel"] and ta["apply_staff_role"])),
        ("🎀 Role Panels", role_panels > 0),
        ("🖼️ Embed Message Studio", embed_studio),
    ]
    me = guild.me
    security = [
        ("Manage Roles", bool(me and me.guild_permissions.manage_roles)),
        ("View Channels", bool(me and me.guild_permissions.view_channel)),
        ("Send Messages", bool(me and me.guild_permissions.send_messages)),
        ("Embed Links", bool(me and me.guild_permissions.embed_links)),
    ]
    return settings, level_cfg, ta, modules, security, role_panels, tickets, reports, applications


async def _security_snapshot(guild_id):
    """Return saved protection toggles and category whitelist counts; failures are marked unknown."""
    try:
        automod = await get_all_automod_configs(guild_id)
        antinuke = {key: await get_rule_config(guild_id, key) for key in ANTINUKE_RULES}
        with _db() as con:
            whitelist_count = _count(con, "cutie_security_whitelist", guild_id)
            staff_count = _count(con, "cutie_security_staff_access", guild_id)
            case_count = _count(con, "cutie_moderation_cases", guild_id)
        auto_on = sum(bool(cfg.get("enabled")) for cfg in automod.values())
        anti_on = sum(bool(cfg.get("enabled")) for cfg in antinuke.values())
        return {"known": True, "automod_on": auto_on, "automod_total": len(RULES),
                "antinuke_on": anti_on, "antinuke_total": len(ANTINUKE_RULES),
                "whitelist": whitelist_count, "staff": staff_count, "cases": case_count,
                "everyone_here": bool(automod.get("everyone_here", {}).get("enabled"))}
    except Exception:
        import logging
        logging.getLogger("cutie.overview").exception("Security overview snapshot failed for guild %s", guild_id)
        return {"known": False, "automod_on": 0, "automod_total": len(RULES),
                "antinuke_on": 0, "antinuke_total": len(ANTINUKE_RULES),
                "whitelist": None, "staff": None, "cases": None, "everyone_here": None}


def _utility_commands(bot):
    # Check commands actually registered in the bot tree, including grouped commands.
    expected = [('/setup', 'setup'), ('/cute ping', 'cute ping'), ('/hex set', 'hex set'), ('/overview', 'overview')]
    if bot is None:
        return [(label, False) for label, _ in expected]
    registered = set()
    for command in bot.tree.get_commands():
        registered.add(command.name)
        if isinstance(command, app_commands.Group):
            registered.update(f'{command.name} {child.name}' for child in command.commands)
    return [(label, command in registered) for label, command in expected]


def _percent(items):
    total = len(items)
    enabled = sum(bool(value) for _, value in items)
    return enabled, total, round(enabled * 100 / total) if total else 0


def _progress(percent, filled="💗", empty="🤍"):
    blocks = round(percent / 10)
    return filled * blocks + empty * (10 - blocks)


def _status_line(name, enabled):
    return f"{'🟢' if enabled else '🔴'} **{name}** — {'ON' if enabled else 'OFF'}"


async def build_category_embed(guild, category, bot=None):
    settings, level_cfg, ta, modules, security, role_panels, tickets, reports, applications = await _snapshot(guild)
    sec_detail = await _security_snapshot(guild.id)
    security_items = list(security)
    if sec_detail["known"]:
        security_items.extend([
            (f"🧹 AutoMod rules ({sec_detail['automod_on']}/{sec_detail['automod_total']} ON)", sec_detail["automod_on"] > 0),
            (f"🌋 AntiNuke rules ({sec_detail['antinuke_on']}/{sec_detail['antinuke_total']} ON)", sec_detail["antinuke_on"] > 0),
            ("📣 Everyone / Here protection", bool(sec_detail["everyone_here"])),
        ])
    groups = {
        "security": ("🛡️ Security", security_items, "Discord permission checks plus saved AutoMod / AntiNuke configuration. Green means some rules are enabled; this is not a live security audit."),
        "welcome": ("🌸 Welcome & Community", [m for m in modules if m[0] in ("🌷 Welcome", "🌙 Goodbye")], "Welcome and Goodbye status comes from saved server settings."),
        "roles": ("🎭 Roles & Role Panels", [m for m in modules if m[0] == "🎀 Role Panels"], "Role Panels shows configured panels. Auto Role Studio is not present in the current main branch, so it is intentionally excluded from the status percentage."),
        "embeds": ("🖼️ Embed Message Studio", [m for m in modules if m[0] == "🖼️ Embed Message Studio"], "ON means a publish channel is saved for this server; it does not confirm a successful live publish."),
        "level": ("📈 Level & XP", [m for m in modules if m[0] == "📈 Level / XP"], "Level / XP status comes from its saved configuration."),
        "support": ("🎫 Support & Management", [m for m in modules if m[0] in ("🎫 Ticket", "🚨 Report", "📝 Apply")], f"Activity snapshot: Tickets {tickets} • Reports {reports} • Applications {applications}."),
        "utility": ("🧰 Utility", None, "Utility commands are available bot-wide; this category shows command availability, not per-command toggles."),
    }
    title, items, note = groups[category]
    embed = discord.Embed(title=f"୨୧ CUTIE • {title}", color=discord.Color(ACCENT))
    if category == "utility":
        utility_items = _utility_commands(bot)
        enabled, total, percent = _percent(utility_items)
        embed.description = f"🧰 **Utility Health: {percent}%** • {enabled}/{total} available\n{_progress(percent, '🩵', '▫️')}\n\n" + "\n".join(_status_line(name, state) for name, state in utility_items) + f"\n\n{note}"
    else:
        enabled, total, percent = _percent(items)
        embed.description = f"**Category Status: {percent}%** • {enabled}/{total} enabled\n{_progress(percent)}\n\n" + "\n".join(_status_line(name, state) for name, state in items) + f"\n\n{note}"
    embed.set_footer(text="CUTIE • Category details ♡ | ON means saved/configured, not necessarily a live health probe.")
    return embed


async def build_overview(guild, bot=None):
    settings, level_cfg, ta, modules, security_checks, role_panels, tickets, reports, applications = await _snapshot(guild)
    active = sum(enabled for _, enabled in modules)
    total = len(modules)
    percent = round(active * 100 / total) if total else 0
    sec_ok = sum(ok for _, ok in security_checks)
    sec_percent = round(sec_ok * 100 / len(security_checks))
    sec_lines = "\n".join(f"{'🟢' if ok else '🔴'} {name}" for name, ok in security_checks)
    module_lines = "\n".join(f"{'🌷' if enabled else '🥀'} {name} • {'🟢 ON' if enabled else '🔴 OFF'}" for name, enabled in modules)
    utility_items = _utility_commands(bot)
    utility_ok, utility_total, utility_percent = _percent(utility_items)
    sec_detail = await _security_snapshot(guild.id)
    utility_lines = "\n".join(f"{'🩵' if ok else '🩶'} {name}" for name, ok in utility_items)

    e = discord.Embed(
        title="୨୧ CUTIE • System Overview",
        description="♡ Live module overview for this server\n> 🌸 **Bot status:** Online • Dashboard refreshed just now",
        color=discord.Color(ACCENT),
    )
    e.add_field(name="🌸 Active Modules", value=f"**{percent}%**  •  {active}/{total} enabled\n{_progress(percent)}", inline=True)
    e.add_field(name="🫧 Disabled Modules", value=f"**{100-percent}%**  •  {total-active}/{total} off\n{'🩶' * round((100-percent) / 10)}{'▫️' * (10-round((100-percent) / 10))}", inline=True)
    if sec_detail["known"]:
        security_detail_lines = (
            f"🧹 Automod rules ON: **{sec_detail['automod_on']}/{sec_detail['automod_total']}**"
            f"\n🌋 AntiNuke rules ON: **{sec_detail['antinuke_on']}/{sec_detail['antinuke_total']}**"
            f"\n📣 Everyone / Here protection: **{'ON' if sec_detail['everyone_here'] else 'OFF'}**"
            f"\n🧾 Whitelist entries: **{sec_detail['whitelist']}**"
            f"\n👥 Staff profiles: **{sec_detail['staff']}**"
            f"\n📚 Moderation cases: **{sec_detail['cases']}**"
        )
    else:
        security_detail_lines = "\n⚠️ Saved security configuration couldn't be read. Counts are Unknown; refresh or check database logs."
    e.add_field(
        name="🛡️ Security Status",
        value=f"**Discord permission checks: {sec_ok}/{len(security_checks)}**\n"
              f"{_progress(sec_percent, '💚', '❤️‍🩹')}\n{sec_lines}\n\n"
              f"**Security Configuration**\n{security_detail_lines}\n\n"
              "_Enabled means saved as ON; this isn't a live detector/Discord permission health probe._",
        inline=False,
    )
    e.add_field(name="🧰 Utility Status", value=f"**{utility_percent}% available** • {utility_ok}/{utility_total} commands\n{_progress(utility_percent, '🩵', '🩶')}\n{utility_lines}\n🗃️ Database-backed settings", inline=False)
    e.add_field(name="🌷 Module Status", value=module_lines, inline=False)
    category_rows = [
        ("🌸 Welcome", [m for m in modules if m[0] in ("🌷 Welcome", "🌙 Goodbye")]),
        ("🎭 Roles", [m for m in modules if m[0] == "🎀 Role Panels"]),
        ("📈 Level", [m for m in modules if m[0] == "📈 Level / XP"]),
        ("🎫 Support", [m for m in modules if m[0] in ("🎫 Ticket", "🚨 Report", "📝 Apply")]),
        ("🖼️ Embeds", [m for m in modules if m[0] == "🖼️ Embed Message Studio"]),
    ]
    category_summary = []
    for label, category_items in category_rows:
        on, count, pct = _percent(category_items)
        category_summary.append(f"{label} **{pct}%** ({on}/{count})")
    category_summary.extend([f"🛡️ Security **{sec_percent}%** ({sec_ok}/{len(security_checks)} perms)", f"🧰 Utility **{utility_percent}%** ({utility_ok}/{utility_total})"])
    e.add_field(name="🗂️ Category Health", value="\n".join(category_summary), inline=False)
    e.add_field(name="📊 Activity Snapshot", value=f"🎫 Tickets: **{tickets}**\n🚨 Reports: **{reports}**\n📝 Applications: **{applications}**\n🎀 Role panels: **{role_panels}**", inline=True)
    e.add_field(name="🏡 Server", value=f"Members: **{guild.member_count or 'Unknown'}**\nModules are counted from saved setup state.", inline=True)
    e.set_footer(text="CUTIE • Live configuration overview ♡ | Green means configured/enabled, not a full security audit.")
    return e


class CategorySelect(discord.ui.Select):
    def __init__(self, guild_id=None):
        options = [
            discord.SelectOption(label="Security", value="security", emoji="🛡️", description="Permission checks and protection status"),
            discord.SelectOption(label="Utility", value="utility", emoji="🧰", description="Utility commands and availability"),
            discord.SelectOption(label="Welcome & Community", value="welcome", emoji="🌸", description="Welcome and Goodbye"),
            discord.SelectOption(label="Roles & Role Panels", value="roles", emoji="🎭", description="Configured role panels status"),
            discord.SelectOption(label="Level & XP", value="level", emoji="📈", description="Leveling configuration"),
            discord.SelectOption(label="Support & Management", value="support", emoji="🎫", description="Tickets, reports and applications"),
            discord.SelectOption(label="Embed Studio", value="embeds", emoji="🖼️", description="Saved publish channel status"),
        ]
        super().__init__(placeholder="📂 Select a category to view its ON / OFF details…", min_values=1, max_values=1, options=options, custom_id="cutie:overview:category")
        self.guild_id = guild_id

    async def callback(self, interaction: discord.Interaction):
        if self.guild_id is not None and interaction.guild_id != self.guild_id:
            return await interaction.response.send_message("This overview belongs to another server 💗", ephemeral=True)
        await interaction.response.edit_message(embed=await build_category_embed(interaction.guild, self.values[0], interaction.client), view=OverviewView(self.guild_id))


class OverviewView(discord.ui.View):
    def __init__(self, guild_id=None):
        super().__init__(timeout=None)
        self.guild_id = guild_id
        self.add_item(CategorySelect(guild_id))

    @discord.ui.button(label="Refresh Overview", emoji="🔄", style=discord.ButtonStyle.primary, row=1, custom_id="cutie:overview:refresh")
    async def refresh(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.guild_id is not None and interaction.guild_id != self.guild_id:
            return await interaction.response.send_message("This overview belongs to another server 💗", ephemeral=True)
        await interaction.response.edit_message(embed=await build_overview(interaction.guild, interaction.client), view=OverviewView(self.guild_id))


@app_commands.guild_only()
async def overview_command(interaction: discord.Interaction):
    await interaction.response.send_message(
        embed=await build_overview(interaction.guild, interaction.client),
        view=OverviewView(interaction.guild_id),
        ephemeral=True,
    )
