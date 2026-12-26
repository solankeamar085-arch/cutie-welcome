import logging

import discord
from discord import app_commands
from discord.ext import commands

from config import DB_PATH, DATA_DIR
from security_staff import StaffPermissionManager, init_staff_db
from security_antinuke import init_antinuke_db, AntiNukeConfigView
from security_whitelist import init_whitelist_db

log = logging.getLogger("cutie.security")
LOG_CATEGORY_NAME = "CUTIE SECURITY"
LOG_CHANNEL_NAME = "cutie-security-logs"
QUARANTINE_ROLE_NAME = "[ Z+Cutie's Quarantine ]"
PRIME_SECURITY_ROLE_NAME = "Cutie Prime Security™"
UNBYPASSABLE_SECURITY_ROLE_NAME = "Cutie Unbypassable Security™"
SECURITY_ROLE_NAMES = (
    QUARANTINE_ROLE_NAME,
    PRIME_SECURITY_ROLE_NAME,
    UNBYPASSABLE_SECURITY_ROLE_NAME,
)
ROLE_SETTING_KEYS = {
    "quarantine": "quarantine_role_id",
    "prime": "prime_security_role_id",
    "unbypassable": "unbypassable_security_role_id",
}


async def init_db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    import aiosqlite
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS cutie_security_settings (
                guild_id INTEGER PRIMARY KEY,
                log_channel_id INTEGER,
                log_category_id INTEGER,
                quarantine_role_id INTEGER,
                prime_security_role_id INTEGER,
                unbypassable_security_role_id INTEGER,
                auto_setup_completed INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        cursor = await db.execute("PRAGMA table_info(cutie_security_settings)")
        columns = {row[1] for row in await cursor.fetchall()}
        migrations = {
            "quarantine_role_id": "INTEGER",
            "prime_security_role_id": "INTEGER",
            "unbypassable_security_role_id": "INTEGER",
        }
        for name, definition in migrations.items():
            if name not in columns:
                await db.execute(f"ALTER TABLE cutie_security_settings ADD COLUMN {name} {definition}")
        await db.commit()
    await init_staff_db()
    await init_antinuke_db()
    await init_whitelist_db()
    from security_moderation import init_moderation_db
    await init_moderation_db()
    from security_moderation_approvals import init_approval_db
    await init_approval_db()
    from security_automod import init_automod_db
    await init_automod_db()


async def get_security_settings(guild_id: int) -> dict:
    import aiosqlite
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT * FROM cutie_security_settings WHERE guild_id = ?", (guild_id,)
        )
        row = await cursor.fetchone()
    return dict(row) if row else {
        "guild_id": guild_id, "log_channel_id": None, "log_category_id": None,
        "quarantine_role_id": None, "prime_security_role_id": None,
        "unbypassable_security_role_id": None, "auto_setup_completed": 0,
    }


async def save_log_setup(
    guild_id: int, channel_id: int, category_id: int,
    role_ids: dict[str, int] | None = None,
):
    import aiosqlite
    async with aiosqlite.connect(DB_PATH) as db:
        role_ids = role_ids or {}
        await db.execute("""
            INSERT INTO cutie_security_settings
                (guild_id, log_channel_id, log_category_id,
                 quarantine_role_id, prime_security_role_id, unbypassable_security_role_id,
                 auto_setup_completed, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 1, CURRENT_TIMESTAMP)
            ON CONFLICT(guild_id) DO UPDATE SET
                log_channel_id=excluded.log_channel_id,
                log_category_id=excluded.log_category_id,
                quarantine_role_id=COALESCE(excluded.quarantine_role_id, cutie_security_settings.quarantine_role_id),
                prime_security_role_id=COALESCE(excluded.prime_security_role_id, cutie_security_settings.prime_security_role_id),
                unbypassable_security_role_id=COALESCE(excluded.unbypassable_security_role_id, cutie_security_settings.unbypassable_security_role_id),
                auto_setup_completed=1,
                updated_at=CURRENT_TIMESTAMP
        """, (
            guild_id, channel_id, category_id,
            role_ids.get("quarantine"), role_ids.get("prime"), role_ids.get("unbypassable"),
        ))
        await db.commit()


def _category_has_other_channels(category, existing_channel) -> bool:
    """Return true when a category contains channels other than the security log."""
    if category is None:
        return False
    return any(child.id != getattr(existing_channel, "id", None) for child in category.channels)


def _staff_log_overwrites(guild, role_ids: dict[str, int]) -> dict:
    """Return read-only log access for configured security staff roles only."""
    overwrites = {}
    for key in ("prime", "unbypassable"):
        role_id = role_ids.get(key)
        role = guild.get_role(int(role_id)) if role_id else None
        if role is not None:
            overwrites[role] = discord.PermissionOverwrite(
                view_channel=True, read_message_history=True, send_messages=False
            )
    return overwrites


async def auto_create_security_logs(guild: discord.Guild) -> tuple[discord.TextChannel, bool]:
    """Create or safely reuse the dedicated security category/log channel."""
    settings = await get_security_settings(guild.id)
    saved_channel_id = settings.get("log_channel_id")
    existing = guild.get_channel(int(saved_channel_id)) if saved_channel_id else None
    if not isinstance(existing, discord.TextChannel):
        # Recover by name if the saved channel was removed/recreated outside the bot.
        existing = discord.utils.get(guild.text_channels, name=LOG_CHANNEL_NAME)
    saved_category_id = settings.get("log_category_id")
    category = existing.category if existing and existing.category else (
        guild.get_channel(int(saved_category_id)) if saved_category_id else None
    )
    if not isinstance(category, discord.CategoryChannel):
        category = discord.utils.get(guild.categories, name=LOG_CATEGORY_NAME)
    me = guild.me
    if me is None:
        raise RuntimeError("CUTIE bot member is not available in this server yet.")
    if not me.guild_permissions.manage_channels:
        raise PermissionError("CUTIE needs Manage Channels to create and secure the private security log channel.")

    # Apply privacy at category level too, so sibling channels inherit a private default.
    overwrites = {
        guild.default_role: discord.PermissionOverwrite(
            view_channel=False, send_messages=False, read_message_history=False
        ),
        me: discord.PermissionOverwrite(
            view_channel=True, send_messages=True, embed_links=True,
            attach_files=True, read_message_history=True, manage_messages=True
        ),
    }
    owner = guild.owner
    if owner:
        overwrites[owner] = discord.PermissionOverwrite(
            view_channel=True, send_messages=True, read_message_history=True
        )

    # Never rewrite a shared category's ACL: that could unexpectedly hide
    # unrelated channels or revoke staff access. If it contains other channels,
    # create a dedicated category and move only the security log channel.
    if _category_has_other_channels(category, existing):
        category = None
    if category is None:
        category = await guild.create_category(
            LOG_CATEGORY_NAME,
            overwrites=overwrites,
            reason="CUTIE Security Auto Setup — dedicated private category",
        )
    else:
        # Tighten public/default access while preserving explicit role/member
        # overwrites. A category with only the log channel can still have custom
        # staff ACLs; replacing the full map would silently revoke them.
        # Unrelated categories are never edited.
        safe_category_overwrites = {**category.overwrites, **overwrites}
        await category.edit(
            overwrites=safe_category_overwrites,
            reason="Secure CUTIE Security category while preserving custom role/member access",
        )

    if existing:
        # Repair public/default access and bot/owner baseline while preserving
        # explicit custom role/member ACLs on the reused log channel.
        # A full replacement would silently revoke owner-configured access.
        safe_channel_overwrites = {**existing.overwrites, **overwrites}
        await existing.edit(
            category=category,
            overwrites=safe_channel_overwrites,
            topic="Private CUTIE security, moderation and protection event logs. Configure staff access in /security.",
            reason="Secure existing CUTIE Security Auto Setup log channel",
        )
        channel = existing
        created = False
    else:
        channel = await guild.create_text_channel(
            LOG_CHANNEL_NAME,
            category=category,
            overwrites=overwrites,
            topic="Private CUTIE security, moderation and protection event logs. Configure staff access in /security.",
            reason="CUTIE Security Auto Setup",
        )
        created = True

    # Create/reuse the three role markers with safe, least-privilege defaults.
    # Role-based CUTIE permissions will be enforced by the bot's permission layer;
    # these Discord roles intentionally do not receive Administrator or other
    # server-wide destructive permissions during setup.
    role_specs = (
        ("quarantine", QUARANTINE_ROLE_NAME, discord.Color(0x7D8491)),
        ("prime", PRIME_SECURITY_ROLE_NAME, discord.Color(0xE8B45B)),
        ("unbypassable", UNBYPASSABLE_SECURITY_ROLE_NAME, discord.Color(0xD86A83)),
    )
    role_ids = {}
    created_roles = []
    for key, role_name, role_color in role_specs:
        saved_id = settings.get(ROLE_SETTING_KEYS[key])
        role = guild.get_role(int(saved_id)) if saved_id else None
        if role is None:
            role = discord.utils.get(guild.roles, name=role_name)
        if role is None:
            role = await guild.create_role(
                name=role_name,
                permissions=discord.Permissions.none(),
                colour=role_color,
                hoist=(key == "quarantine"),
                mentionable=False,
                reason="CUTIE Security Auto Setup — create least-privilege security role",
            )
            created_roles.append(role_name)
        # Existing server roles may already have owner-configured permissions;
        # never silently rewrite their permission sets during an idempotent setup.
        role_ids[key] = role.id

    # Backend staff profiles also need native Discord channel visibility.
    # Grant read-only access to the two configured staff marker roles; the
    # quarantine role intentionally receives no access. CUTIE commands still
    # enforce the finer-grained profile permissions independently.
    staff_overwrites = _staff_log_overwrites(guild, role_ids)
    if staff_overwrites:
        await category.edit(
            overwrites={**category.overwrites, **staff_overwrites},
            reason="Grant configured CUTIE security staff roles read-only log visibility",
        )
        await channel.edit(
            overwrites={**channel.overwrites, **staff_overwrites},
            reason="Grant configured CUTIE security staff roles read-only log visibility",
        )

    await save_log_setup(guild.id, channel.id, category.id, role_ids)
    log.info(
        "Prepared security setup for guild %s (channel_created=%s, roles_created=%s)",
        guild.id, created, created_roles,
    )
    return channel, created




class EveryoneHereTagToggleModal(discord.ui.Modal):
    def __init__(self, guild_id, user_id, config):
        super().__init__(title="Everyone / Here Tag Protection")
        self.guild_id, self.user_id = guild_id, user_id
        self.enabled = discord.ui.TextInput(label="Protection ON or OFF", default="ON" if config.get("enabled") else "OFF", max_length=3)
        self.add_item(self.enabled)

    async def on_submit(self, interaction):
        if interaction.guild is None or interaction.guild.id != self.guild_id or interaction.user.id != self.user_id:
            return await interaction.response.send_message("This form belongs to its original server and staff member.", ephemeral=True)
        from security_staff import staff_permission_allowed
        allowed = await staff_permission_allowed(interaction.guild.id, interaction.user.id, interaction.guild.owner_id, {r.id for r in getattr(interaction.user, "roles", [])}, "automod.configure")
        if not allowed:
            return await interaction.response.send_message("Your CUTIE staff profile doesn't allow this setting.", ephemeral=True)
        raw = str(self.enabled.value).strip().lower()
        if raw not in {"on", "off", "true", "false"}:
            return await interaction.response.send_message("Enter ON or OFF only. No changes were made.", ephemeral=True)
        try:
            from security_automod import get_automod_config, save_automod_config
            config = await get_automod_config(self.guild_id, "everyone_here")
            config["enabled"] = raw in {"on", "true"}
            saved = await save_automod_config(self.guild_id, "everyone_here", config, interaction.user.id)
            state = "ON" if saved["enabled"] else "OFF"
            await interaction.response.send_message(f"Everyone / Here tag protection is now **{state}**. Default actions: alert, delete message, 5-minute timeout. 💗", ephemeral=True)
        except Exception:
            log.exception("Everyone/Here tag setting save failed")
            if not interaction.response.is_done():
                await interaction.response.send_message("Setting failed safely; no success was reported. Check host logs.", ephemeral=True)


class EveryoneHereTagPanel(discord.ui.View):
    def __init__(self, guild_id, user_id):
        super().__init__(timeout=300)
        self.guild_id, self.user_id = guild_id, user_id

    async def interaction_check(self, interaction):
        if interaction.guild_id != self.guild_id or interaction.user.id != self.user_id:
            await interaction.response.send_message("This tag panel belongs to its original server and staff member.", ephemeral=True)
            return False
        from security_staff import staff_permission_allowed
        allowed = await staff_permission_allowed(self.guild_id, interaction.user.id, interaction.guild.owner_id, {r.id for r in getattr(interaction.user, "roles", [])}, "automod.configure")
        if not allowed:
            await interaction.response.send_message("Your CUTIE staff profile doesn't allow tag settings.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Tag Protection ON / OFF", emoji="🔔", style=discord.ButtonStyle.primary)
    async def toggle(self, interaction, button):
        try:
            from security_automod import get_automod_config
            config = await get_automod_config(self.guild_id, "everyone_here")
        except Exception:
            log.exception("Everyone/Here tag config load failed")
            return await interaction.response.send_message("Tag settings couldn't be loaded; no changes were made.", ephemeral=True)
        await interaction.response.send_modal(EveryoneHereTagToggleModal(self.guild_id, self.user_id, config))

    @discord.ui.button(label="Whitelist Roles / Members", emoji="🧾", style=discord.ButtonStyle.secondary)
    async def whitelist_roles(self, interaction, button):
        from security_whitelist_ui import WhitelistPanel
        await interaction.response.send_message("Whitelist is preset to Everyone / Here Mention. Add/remove roles or members by ID, or view entries. 💗", view=WhitelistPanel(self.guild_id, self.user_id, category="everyone_here"), ephemeral=True)


def security_embed(guild: discord.Guild) -> discord.Embed:
    embed = discord.Embed(
        title="🛡️ CUTIE • Security Control Center",
        description=(
            "Configure server protection from one private panel.\n\n"
            "🌋 AntiNuke Setup\n🧹 Automod Setup\n🔨 Moderation Setup\n"
            "🧾 Whitelist Setup\n📣 Everyone / Here Tag Protection (ON/OFF + role whitelist)\n👥 Staff Permission Manager\n"
            "📁 Auto Setup — private security logs + Quarantine, Prime Security and Unbypassable Security roles"
        ),
        color=discord.Color(0xECA9D2),
    )
    embed.set_footer(text="CUTIE Security • Server owner safeguards stay protected")
    return embed


def moderation_cases_embed(cases: list[dict], page: int) -> discord.Embed:
    embed = discord.Embed(
        title="📚 CUTIE • Recent Moderation Cases",
        description=f"Page {page + 1} • 10 server-scoped records per page. Open a case with /case-view and resolve open records with /case-resolve.",
        color=discord.Color(0xECA9D2))
    for case in cases:
        reason = discord.utils.escape_markdown(str(case["reason"])[:160])
        label = f"#{case['case_id']} · {case['case_type']} · {case['status']}"
        value = f"Target ID: {case['target_id']}  •  Staff ID: {case['moderator_id']}\n{reason}"
        embed.add_field(name=discord.utils.escape_markdown(label)[:256],
                        value=value[:1024] or "—", inline=False)
    embed.set_footer(text="Private panel • Guild-isolated records • Viewing never triggers moderation")
    return embed


class ModerationCaseHistoryView(discord.ui.View):
    def __init__(self, guild_id: int, user_id: int, page: int = 0):
        super().__init__(timeout=180)
        self.guild_id = guild_id
        self.user_id = user_id
        self.page = page
        self.previous.disabled = page == 0
        # No page after the first is known to exist until the initial query runs.
        self.next.disabled = True
        self.status_filter = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild_id != self.guild_id or interaction.user.id != self.user_id:
            await interaction.response.send_message("This private case-history panel belongs to its original staff member and server. 💗", ephemeral=True)
            return False
        if not await _case_permission(interaction):
            return False
        return True

    async def refresh_page(self, interaction: discord.Interaction, page: int):
        from security_moderation import list_cases
        try:
            cases = await list_cases(self.guild_id, status=self.status_filter, limit=10, offset=page * 10)
        except Exception:
            log.exception("Unable to page moderation history for guild %s", self.guild_id)
            return await interaction.response.send_message("Couldn't load case history. Check host/database logs; no records were changed. 💗", ephemeral=True)
        selected = cases
        if not selected:
            return await interaction.response.send_message("No more moderation cases on that page. 💗", ephemeral=True)
        self.page = page
        self.previous.disabled = page == 0
        self.next.disabled = len(cases) < 10
        await interaction.response.edit_message(embed=moderation_cases_embed(selected, page), view=self)

    @discord.ui.button(label="Previous", emoji="⬅️", style=discord.ButtonStyle.secondary)
    async def previous(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.refresh_page(interaction, max(0, self.page - 1))

    @discord.ui.button(label="Next", emoji="➡️", style=discord.ButtonStyle.secondary)
    async def next(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.refresh_page(interaction, self.page + 1)

    @discord.ui.button(label="Open Cases Only", emoji="🔎", style=discord.ButtonStyle.primary, row=1)
    async def open_only(self, interaction: discord.Interaction, button: discord.ui.Button):
        previous_filter = self.status_filter
        previous_page = self.page
        previous_label = button.label
        self.status_filter = None if self.status_filter == "open" else "open"
        self.page = 0
        button.label = "Show All Cases" if self.status_filter == "open" else "Open Cases Only"
        from security_moderation import list_cases
        try:
            cases = await list_cases(self.guild_id, status=self.status_filter, limit=10, offset=0)
        except Exception:
            self.status_filter = previous_filter
            self.page = previous_page
            button.label = previous_label
            log.exception("Unable to change moderation case history filter for guild %s", self.guild_id)
            return await interaction.response.send_message(
                "Couldn't load case history. Check host/database logs; no records were changed. 💗",
                ephemeral=True,
            )
        if not cases:
            self.status_filter = previous_filter
            self.page = previous_page
            button.label = previous_label
            return await interaction.response.send_message(
                "No moderation cases found for that filter. 💗", ephemeral=True)
        self.previous.disabled = True
        self.next.disabled = len(cases) < 10
        await interaction.response.edit_message(embed=moderation_cases_embed(cases, 0), view=self)


class SecurityPanel(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=300)
        self.guild_id = guild_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild_id != self.guild_id:
            await interaction.response.send_message("This security panel belongs to another server 💗", ephemeral=True)
            return False
        from security_staff import staff_permission_allowed
        allowed = await staff_permission_allowed(
            self.guild_id, interaction.user.id, interaction.guild.owner_id,
            {role.id for role in getattr(interaction.user, "roles", [])},
            "security.monitor",
        )
        if not allowed:
            await interaction.response.send_message("Your CUTIE staff profile does not allow access to the Security Control Center 💗", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Auto Setup", emoji="📁", style=discord.ButtonStyle.success, row=0)
    async def auto_setup(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        if guild is None:
            return await interaction.response.send_message("Use this panel inside a server 💗", ephemeral=True)
        from security_staff import staff_permission_allowed
        allowed = await staff_permission_allowed(
            guild.id, interaction.user.id, guild.owner_id,
            {role.id for role in getattr(interaction.user, "roles", [])},
            "security.auto_setup",
        )
        if not allowed:
            return await interaction.response.send_message("Your CUTIE staff profile does not allow Security Auto Setup 💗", ephemeral=True)
        me = guild.me
        if me is None or not me.guild_permissions.manage_channels or not me.guild_permissions.manage_roles:
            return await interaction.response.send_message(
                "CUTIE needs **Manage Channels** and **Manage Roles** permissions to secure the logs channel and create the three security roles. Please grant them and try again 💗",
                ephemeral=True,
            )
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            channel, created = await auto_create_security_logs(guild)
            settings = await get_security_settings(guild.id)
            role_mentions = []
            for role_name, key in (
                (QUARANTINE_ROLE_NAME, "quarantine_role_id"),
                (PRIME_SECURITY_ROLE_NAME, "prime_security_role_id"),
                (UNBYPASSABLE_SECURITY_ROLE_NAME, "unbypassable_security_role_id"),
            ):
                role = guild.get_role(int(settings[key])) if settings.get(key) else discord.utils.get(guild.roles, name=role_name)
                role_mentions.append(f"• {role.mention if role else role_name}")
            title = "Security Auto Setup Complete!"
            description = (
                f"Private security logs: {channel.mention}\n\n"
                "**Created / Reused Roles**\n" + "\n".join(role_mentions) + "\n\n"
                "Newly created roles start with **no Discord server-wide permissions** (no Administrator). "
                "Existing same-name roles are reused without changing their permissions; review them manually before assigning to staff. "
                "CUTIE staff privileges will be handled through its permission manager, not by giving roles dangerous global powers.\n"
                "Members are blocked from viewing the logs; CUTIE and the server owner have access. "
                "Discord administrators may still bypass channel visibility as Discord's native behavior.\n"
                "Setup is saved; repeated Auto Setup reuses the channel and roles without duplicates."
            )
            embed = discord.Embed(title=f"🎀 {title}", description=f"✨  ♡  ✦  ♡  ✨\n\n{description}\n\n╰┈➤ **Done with care!** 💗", color=discord.Color(0xBFE8D0))
            await interaction.followup.send(embed=embed, ephemeral=True)
        except (discord.Forbidden, discord.HTTPException, PermissionError, RuntimeError) as exc:
            log.exception("Security Auto Setup failed for guild %s", guild.id)
            await interaction.followup.send(
                f"Auto Setup couldn't finish: {str(exc)[:700]}\nCheck CUTIE's channel/role permissions and try again 💗",
                ephemeral=True,
            )
        except Exception:
            log.exception("Unexpected Security Auto Setup error for guild %s", guild.id)
            await interaction.followup.send(
                "Auto Setup hit an unexpected error. No success was reported; check the host logs and retry after fixing the issue 💗",
                ephemeral=True,
            )

    @discord.ui.button(label="AntiNuke", emoji="🌋", style=discord.ButtonStyle.secondary, row=1)
    async def antinuke(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        if guild is None:
            return await interaction.response.send_message("Use this panel inside a server 💗", ephemeral=True)
        from security_staff import staff_permission_allowed
        allowed = await staff_permission_allowed(
            guild.id, interaction.user.id, guild.owner_id,
            {role.id for role in getattr(interaction.user, "roles", [])},
            "antinuke.configure",
        )
        if not allowed:
            return await interaction.response.send_message(
                "Your CUTIE staff profile does not allow AntiNuke configuration. "
                "Server owner or assigned Melium/High access is required 💗",
                ephemeral=True,
            )
        await interaction.response.send_message(
            embed=discord.Embed(
                title="🌋 CUTIE • AntiNuke Rule Studio",
                description=(
                    "Choose a rule, threshold, time window and punishment actions. "
                    "Each rule has its own ON/OFF state and settings. Alerts are always included; save is audit-logged.\n\n"
                    "**Live detection:** CUTIE listens for supported Discord audit/gateway events and applies configured thresholds. "
                    "Alerts and eligible timeouts may run automatically; kick/ban/role-strip/quarantine remain manual review only. "
                    "Audit-log access and bot role permissions are required, and uncertain actor attribution fails closed."
                ),
                color=discord.Color(0xECA9D2),
            ),
            view=AntiNukeConfigView(guild.id, interaction.user.id),
            ephemeral=True,
        )

    @discord.ui.button(label="Automod", emoji="🧹", style=discord.ButtonStyle.secondary, row=1)
    async def automod(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        if guild is None:
            return await interaction.response.send_message("Use this panel inside a server 💗", ephemeral=True)
        from security_staff import staff_permission_allowed
        allowed = await staff_permission_allowed(
            guild.id, interaction.user.id, guild.owner_id,
            {role.id for role in getattr(interaction.user, "roles", [])},
            "automod.configure",
        )
        if not allowed:
            return await interaction.response.send_message(
                "Your CUTIE staff profile does not allow Automod configuration. Server owner or assigned Melium/High access is required 💗",
                ephemeral=True,
            )
        from security_automod_ui import AutomodConfigPanel
        await interaction.response.send_message(
            content="Choose a rule to configure its enabled state, threshold, time window, timeout and punishment actions. Settings are saved with an audit entry. Enabled message rules are enforced by CUTIE Automod; alert, delete-message and timeout actions depend on bot permissions and role hierarchy. Unsupported actions remain log-only. 💗",
            view=AutomodConfigPanel(guild.id, interaction.user.id), ephemeral=True,
        )


    @discord.ui.button(label="Everyone / Here Tags", emoji="📣", style=discord.ButtonStyle.primary, row=2)
    async def everyone_here_tags(self, interaction, button):
        guild = interaction.guild
        if guild is None:
            return await interaction.response.send_message("Use this panel inside a server 💗", ephemeral=True)
        from security_staff import staff_permission_allowed
        allowed = await staff_permission_allowed(guild.id, interaction.user.id, guild.owner_id, {r.id for r in getattr(interaction.user, "roles", [])}, "automod.configure")
        if not allowed:
            return await interaction.response.send_message("Your CUTIE staff profile doesn't allow tag protection settings.", ephemeral=True)
        await interaction.response.send_message("📣 **Everyone / Here Tag Protection**\nToggle protection and manage exempt roles/members. Enabled protection applies configured rule actions (default: alert, delete, 5-minute timeout). 💗", view=EveryoneHereTagPanel(guild.id, interaction.user.id), ephemeral=True)
    @discord.ui.button(label="Moderation", emoji="🔨", style=discord.ButtonStyle.secondary, row=2)
    async def moderation(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        if guild is None:
            return await interaction.response.send_message("Use this panel inside a server 💗", ephemeral=True)
        await interaction.response.send_message(
            "🔨 **CUTIE Moderation Cases**\n"
            "Case records are guild-isolated, audit logged and can be opened/resolved using these commands:\n"
            "• `/case-add` — create a warn/note/timeout/kick/ban record (case logging only; does not execute punishment)\n"
            "• `/case-list` — list recent cases or filter by member\n"
            "• `/case-resolve` — close an open case\n\n"
            "Every command checks CUTIE staff permission `moderation.manage_cases`. 💗",
            ephemeral=True)

    @discord.ui.button(label="Whitelist", emoji="🧾", style=discord.ButtonStyle.secondary, row=2)
    async def whitelist(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        if guild is None:
            return await interaction.response.send_message("Use this panel inside a server 💗", ephemeral=True)
        from security_staff import staff_permission_allowed
        allowed = await staff_permission_allowed(
            guild.id, interaction.user.id, guild.owner_id,
            {role.id for role in getattr(interaction.user, "roles", [])},
            "whitelist.manage",
        )
        if not allowed:
            return await interaction.response.send_message(
                "Your CUTIE staff profile does not allow whitelist management. Server owner or assigned Melium/High access is required 💗",
                ephemeral=True,
            )
        from security_whitelist_ui import WhitelistPanel
        await interaction.response.send_message(
            content="Choose a category, then add/remove a member or role using Discord native select menus, or view current entries. 💗",
            view=WhitelistPanel(guild.id, interaction.user.id), ephemeral=True,
        )

    @discord.ui.button(label="Recent Cases", emoji="📚", style=discord.ButtonStyle.success, row=4)
    async def recent_cases(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        if guild is None:
            return await interaction.response.send_message("Use this panel inside a server 💗", ephemeral=True)
        if not await _case_permission(interaction):
            return
        from security_moderation import list_cases
        try:
            cases = await list_cases(guild.id, limit=10)
        except Exception:
            log.exception("Unable to load recent moderation cases for guild %s", guild.id)
            return await interaction.response.send_message(
                "CUTIE couldn't load the case history. Check host/database logs; no records were changed. 💗",
                ephemeral=True)
        if not cases:
            return await interaction.response.send_message(
                "📚 No moderation cases have been recorded for this server yet. 💗", ephemeral=True)
        await interaction.response.send_message(
            embed=moderation_cases_embed(cases, page=0),
            view=ModerationCaseHistoryView(guild.id, interaction.user.id, page=0),
            ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @discord.ui.button(label="Staff Permissions", emoji="👥", style=discord.ButtonStyle.primary, row=3)
    async def staff_permissions(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        if guild is None or guild.owner_id != interaction.user.id:
            return await interaction.response.send_message("Only the server owner can configure CUTIE staff permission profiles 💗", ephemeral=True)
        await interaction.response.send_message(
            embed=discord.Embed(title="👥 CUTIE • Staff Permission Manager",
                description="Choose a role or member, select Low / Medium / Melium / High, then Save or Remove. Changes are owner-only and audit-logged. Unknown permissions are denied by default.",
                color=discord.Color(0xECA9D2)),
            view=StaffPermissionManager(guild.id, guild.owner_id), ephemeral=True)


async def setup(bot: commands.Bot):
    await init_db()
    from security_antinuke_events import register_antinuke_listeners
    register_antinuke_listeners(bot)
    from security_moderation_approvals import register_pending_views
    approval_views_restored = False
    async def restore_moderation_approval_views():
        nonlocal approval_views_restored
        if approval_views_restored:
            return
        approval_views_restored = True
        await register_pending_views(bot)
    bot.add_listener(restore_moderation_approval_views, "on_ready")


@commands.guild_only()
async def security_command(interaction: discord.Interaction):
    if interaction.guild is None:
        return await interaction.response.send_message("Use /security inside a server 💗", ephemeral=True)
    from security_staff import staff_permission_allowed
    allowed = await staff_permission_allowed(
        interaction.guild.id, interaction.user.id, interaction.guild.owner_id,
        {role.id for role in getattr(interaction.user, "roles", [])},
        "security.monitor",
    )
    if not allowed:
        return await interaction.response.send_message("Your CUTIE staff profile does not allow access to the Security Control Center 💗", ephemeral=True)
    await interaction.response.send_message(
        embed=security_embed(interaction.guild), view=SecurityPanel(interaction.guild_id), ephemeral=True
    )



@app_commands.guild_only()
@app_commands.command(name="security-audit", description="View recent CUTIE staff security permission changes")
@app_commands.describe(limit="Number of recent audit entries to show (1–25)")
async def security_audit(interaction: discord.Interaction, limit: int = 15):
    guild = interaction.guild
    if guild is None:
        return await interaction.response.send_message("Use this command inside a server 💗", ephemeral=True)
    from security_staff import staff_permission_allowed, list_security_audit
    allowed = await staff_permission_allowed(
        guild.id, interaction.user.id, guild.owner_id,
        {role.id for role in getattr(interaction.user, "roles", [])},
        "security.monitor",
    )
    if not allowed:
        return await interaction.response.send_message(
            "Your CUTIE staff profile doesn't allow viewing the Security Audit History 💗",
            ephemeral=True,
        )
    if type(limit) is not int or not 1 <= limit <= 25:
        return await interaction.response.send_message("Choose a limit between 1 and 25.", ephemeral=True)
    try:
        rows = await list_security_audit(guild.id, limit)
    except Exception:
        log.exception("Unable to load security audit history for guild %s", guild.id)
        return await interaction.response.send_message(
            "CUTIE couldn't load the audit history. Check host/database logs; no records were changed. 💗",
            ephemeral=True,
        )
    embed = discord.Embed(
        title="୨୧ CUTIE • Security Audit History",
        description="Recent changes to CUTIE staff permission profiles. This is not a full Discord server audit-log mirror.",
        color=discord.Color(0xECA9D2),
    )
    if not rows:
        embed.add_field(name="No entries yet", value="Staff profile changes will appear here after the owner saves or removes an assignment.", inline=False)
    for row in rows:
        action = discord.utils.escape_markdown(str(row["action"])[:80])
        target_type = discord.utils.escape_markdown(str(row.get("target_type") or "—"))
        target_id = row.get("target_id")
        details = row.get("details") or {}
        profile = discord.utils.escape_markdown(str(details.get("profile", "—"))[:30])
        changes = []
        if details.get("allow"):
            changes.append("Allow: " + ", ".join(discord.utils.escape_markdown(str(v)[:40]) for v in details["allow"][:8]))
        if details.get("deny"):
            changes.append("Deny: " + ", ".join(discord.utils.escape_markdown(str(v)[:40]) for v in details["deny"][:8]))
        detail_text = " • ".join(changes) or "Profile: " + profile
        embed.add_field(
            name=f"#{row['id']} · {action}"[:256],
            value=f"Actor: <@{row['actor_id']}> · Target: {target_type} {target_id or '—'}\n{detail_text[:700]}\nTime: {discord.utils.escape_markdown(str(row['created_at'])[:40])}",
            inline=False,
        )
    embed.set_footer(text=f"CUTIE • Showing {len(rows)} security audit entries")
    await interaction.response.send_message(embed=embed, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


async def _case_permission(interaction: discord.Interaction) -> bool:
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message("Use this command inside a server 💗", ephemeral=True)
        return False
    from security_staff import staff_permission_allowed
    allowed = await staff_permission_allowed(
        guild.id, interaction.user.id, guild.owner_id,
        {role.id for role in getattr(interaction.user, "roles", [])},
        "moderation.manage_cases",
    )
    if not allowed:
        await interaction.response.send_message("Your CUTIE staff profile does not allow moderation case management 💗", ephemeral=True)
    return allowed

@app_commands.guild_only()
@app_commands.command(name="case-add", description="Create a CUTIE moderation case record (does not punish)")
@app_commands.describe(target="Member the case concerns", case_type="Case label", reason="Reason / staff note")
@app_commands.choices(case_type=[
    app_commands.Choice(name="Warn record", value="warn"),
    app_commands.Choice(name="Staff note", value="note"),
    app_commands.Choice(name="Timeout record", value="timeout"),
    app_commands.Choice(name="Kick record", value="kick"),
    app_commands.Choice(name="Ban record", value="ban"),
])
async def case_add(interaction: discord.Interaction, target: discord.Member, case_type: str, reason: str):
    if not await _case_permission(interaction): return
    from security_moderation import create_case
    try:
        case_id = await create_case(interaction.guild.id, target.id, interaction.user.id, case_type, reason)
    except ValueError as exc:
        return await interaction.response.send_message(str(exc), ephemeral=True)
    except Exception:
        log.exception("Unable to create moderation case for guild %s", interaction.guild.id)
        return await interaction.response.send_message(
            "CUTIE couldn't save this case. Check host/database logs; no success was reported. 💗",
            ephemeral=True,
        )
    await interaction.response.send_message(
        f"Created CUTIE case **#{case_id}** for {target.mention}. Type: **{case_type}**.\n"
        "This command records the case only; it has not executed a punishment. 💗",
        ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


def _format_case_list_line(case: dict) -> str:
    """Render untrusted case fields safely for Discord Markdown output."""
    case_type = discord.utils.escape_markdown(str(case["case_type"]))
    status = discord.utils.escape_markdown(str(case["status"]))
    reason = discord.utils.escape_markdown(str(case["reason"])[:120])
    return f"**#{case['case_id']}** · <@{case['target_id']}> · {case_type} · {status} · {reason}"

@app_commands.guild_only()
@app_commands.command(name="case-list", description="List recent CUTIE moderation cases")
@app_commands.describe(target="Optional member filter")
async def case_list(interaction: discord.Interaction, target: discord.Member | None = None):
    if not await _case_permission(interaction): return
    from security_moderation import list_cases
    try:
        cases = await list_cases(interaction.guild.id, target.id if target else None, limit=10)
    except Exception:
        log.exception("Unable to list moderation cases for guild %s", interaction.guild.id)
        return await interaction.response.send_message(
            "CUTIE couldn't load moderation cases. Check host/database logs; no records were changed. 💗",
            ephemeral=True,
        )
    if not cases:
        return await interaction.response.send_message("No moderation cases found for this server/filter 💗", ephemeral=True)
    lines = [_format_case_list_line(c) for c in cases]
    # Discord limits ordinary message content to 2,000 characters. Reasons can
    # make ten valid case rows exceed that limit, so trim safely before sending.
    header = "**Recent CUTIE Cases**\n"
    output_lines = []
    truncated = False
    for line in lines:
        candidate = header + "\n".join(output_lines + [line])
        if len(candidate) > 1850:
            truncated = True
            break
        output_lines.append(line)
    content = header + "\n".join(output_lines)
    if truncated:
        content += "\n…Some cases omitted to fit Discord's message limit. Use /case-view for details."
    await interaction.response.send_message(
        content, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

@app_commands.guild_only()
@app_commands.command(name="case-resolve", description="Resolve an open CUTIE moderation case")
@app_commands.describe(case_id="Case number", note="Optional resolution note")
async def case_resolve(interaction: discord.Interaction, case_id: int, note: str = ""):
    if not await _case_permission(interaction): return
    from security_moderation import resolve_case
    try:
        changed = await resolve_case(interaction.guild.id, case_id, interaction.user.id, note)
    except ValueError as exc:
        return await interaction.response.send_message(str(exc), ephemeral=True)
    except Exception:
        log.exception("Unable to resolve moderation case for guild %s", interaction.guild.id)
        return await interaction.response.send_message(
            "CUTIE couldn't update this case. Check host/database logs; no success was reported. 💗",
            ephemeral=True,
        )
    if not changed:
        return await interaction.response.send_message("Case not found in this server or already resolved 💗", ephemeral=True)
    await interaction.response.send_message(f"Resolved case **#{case_id}** and wrote an audit record 💗", ephemeral=True)

@app_commands.guild_only()
@app_commands.command(name="case-view", description="View one CUTIE moderation case from this server")
@app_commands.describe(case_id="Case number to inspect")
async def case_view(interaction: discord.Interaction, case_id: int):
    if not await _case_permission(interaction):
        return
    from security_moderation import get_case
    try:
        case = await get_case(interaction.guild.id, case_id)
    except ValueError as exc:
        return await interaction.response.send_message(str(exc), ephemeral=True)
    except Exception:
        log.exception("Unable to load moderation case %s for guild %s", case_id, interaction.guild.id)
        return await interaction.response.send_message(
            "CUTIE couldn't load this case. Check host/database logs; no records were changed. 💗",
            ephemeral=True,
        )
    if case is None:
        return await interaction.response.send_message(
            "Case not found in this server 💗", ephemeral=True)
    # Case reasons and notes are user/staff supplied text; escape Markdown and
    # disable mentions so viewing a record cannot ping anyone or inject formatting.
    reason = discord.utils.escape_markdown(str(case["reason"])[:1000])
    note = discord.utils.escape_markdown(str(case["resolution_note"])[:500])
    embed = discord.Embed(
        title=f"CUTIE Moderation Case #{case['case_id']}",
        color=discord.Color(0xECA9D2),
        description=f"**Reason**\n{reason}",
    )
    embed.add_field(name="Target ID", value=str(case["target_id"]), inline=True)
    embed.add_field(name="Moderator ID", value=str(case["moderator_id"]), inline=True)
    embed.add_field(name="Type", value=discord.utils.escape_markdown(str(case["case_type"])), inline=True)
    embed.add_field(name="Status", value=discord.utils.escape_markdown(str(case["status"])), inline=True)
    embed.add_field(name="Created", value=discord.utils.escape_markdown(str(case["created_at"])), inline=True)
    if case["status"] == "resolved":
        embed.add_field(name="Resolved by", value=str(case["resolved_by"] or "Unknown"), inline=True)
        embed.add_field(name="Resolved at", value=discord.utils.escape_markdown(str(case["resolved_at"] or "Unknown")), inline=True)
        embed.add_field(name="Resolution note", value=note or "—", inline=False)
    await interaction.response.send_message(
        embed=embed, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


@app_commands.guild_only()
@app_commands.command(name="moderate", description="Checked moderation; Kick/Ban require approval")
@app_commands.describe(target="Member to moderate", action="Action to apply", reason="Reason", duration_seconds="Timeout length in seconds (timeout only)")
@app_commands.choices(action=[
    app_commands.Choice(name="Warn (record only)", value="warn"),
    app_commands.Choice(name="Timeout", value="timeout"),
    app_commands.Choice(name="Kick (approval required)", value="kick"),
    app_commands.Choice(name="Ban (approval required)", value="ban"),
])
async def moderate_member(interaction: discord.Interaction, target: discord.Member,
                         action: str, reason: str, duration_seconds: int | None = None):
    if interaction.guild is None:
        return await interaction.response.send_message("Use this command inside a server 💗", ephemeral=True)
    key = {"warn":"moderation.warn","timeout":"moderation.timeout","kick":"moderation.kick","ban":"moderation.ban"}.get(action)
    if key is None:
        return await interaction.response.send_message("Unsupported action; denied safely 💗", ephemeral=True)
    from security_staff import staff_permission_allowed
    allowed = await staff_permission_allowed(interaction.guild.id, interaction.user.id, interaction.guild.owner_id,
        {role.id for role in getattr(interaction.user,"roles",[])}, key)
    if not allowed:
        return await interaction.response.send_message(f"Your CUTIE staff profile does not allow **{action}**. 💗", ephemeral=True)
    from security_moderation import validate_action, execute_member_action
    # Apply the documented safe default before validation so omitted timeout
    # duration is treated consistently by the command and execution layer.
    if action == "timeout" and duration_seconds is None:
        duration_seconds = 600
    try:
        clean_reason = validate_action(action, reason, duration_seconds if action == "timeout" else None)
    except ValueError as exc:
        return await interaction.response.send_message(str(exc), ephemeral=True)
    if action in {"kick","ban"}:
        guild = interaction.guild
        me = guild.me
        if target.id in {interaction.user.id, guild.owner_id} or (me and target.id == me.id):
            return await interaction.response.send_message("CUTIE won't create an approval request against yourself, the server owner, or the bot. 💗", ephemeral=True)
        if target.top_role >= interaction.user.top_role and interaction.user.id != guild.owner_id:
            return await interaction.response.send_message("Your highest role must be above the target before requesting Kick/Ban. 💗", ephemeral=True)
        if me is None or target.top_role >= me.top_role:
            return await interaction.response.send_message("CUTIE's highest role must be above the target before an approval request can be created. 💗", ephemeral=True)
        if action == "kick" and not me.guild_permissions.kick_members:
            return await interaction.response.send_message("CUTIE needs Kick Members permission before creating this request. 💗", ephemeral=True)
        if action == "ban" and not me.guild_permissions.ban_members:
            return await interaction.response.send_message("CUTIE needs Ban Members permission before creating this request. 💗", ephemeral=True)
        settings = await get_security_settings(interaction.guild.id)
        channel = interaction.guild.get_channel(int(settings.get("log_channel_id") or 0))
        if not isinstance(channel, discord.TextChannel):
            return await interaction.response.send_message("CUTIE Security approval log isn't configured. Use Security Auto Setup first; no request was created. 💗", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        approval_id = None
        try:
            from security_moderation_approvals import create_approval, ModerationApprovalView, mark_failed_to_publish
            approval_id = await create_approval(interaction.guild.id,target.id,interaction.user.id,action,clean_reason)
            embed = discord.Embed(title=f"୨୧ CUTIE • {action.title()} Approval Request",
                description=("**No punishment has been applied yet.**\n\n"
                    f"Target: {target.mention} ({target.id})\nRequested by: {interaction.user.mention} ({interaction.user.id})\n"
                    f"Reason: {discord.utils.escape_markdown(clean_reason)}\nRequest: #{approval_id}\n\n"
                    "Only staff with matching CUTIE moderation permission can approve or deny."),
                color=discord.Color(0xECA9D2))
            embed.set_footer(text="CUTIE Security • Approval required • Server-scoped request")
            approval_view = ModerationApprovalView(approval_id)
            interaction.client.add_view(approval_view)
            await channel.send(embed=embed,view=approval_view,allowed_mentions=discord.AllowedMentions.none())
        except Exception:
            log.exception("Failed to publish approval request in guild %s",interaction.guild.id)
            if approval_id is not None:
                try:
                    await mark_failed_to_publish(interaction.guild.id, approval_id)
                except Exception:
                    log.exception("Could not close unpublished approval record (guild=%s request=%s)",interaction.guild.id,approval_id)
            return await interaction.followup.send("Couldn't publish the approval request. No Kick/Ban was executed; check host logs. 💗",ephemeral=True)
        return await interaction.followup.send(f"Approval request #{approval_id} sent to Security logs. No action has been applied yet. 💗",ephemeral=True)
    await interaction.response.defer(ephemeral=True,thinking=True)
    try:
        case_id = await execute_member_action(interaction.guild,target,interaction.user,action,clean_reason,duration_seconds)
    except (ValueError,PermissionError) as exc:
        return await interaction.followup.send(str(exc),ephemeral=True)
    except Exception as exc:
        from security_moderation import ActionAppliedCaseLoggingError
        if isinstance(exc,ActionAppliedCaseLoggingError):
            log.critical("Moderation applied but case save failed in guild %s",interaction.guild.id)
            return await interaction.followup.send("Action was applied, but case logging failed. Don't retry; notify owner and check logs. 💗",ephemeral=True)
        if isinstance(exc,discord.Forbidden):
            return await interaction.followup.send("Discord rejected this action. Check bot permissions and role hierarchy. 💗",ephemeral=True)
        if isinstance(exc,discord.HTTPException):
            log.exception("Moderation action failed in guild %s",interaction.guild.id)
            return await interaction.followup.send("Discord returned an error. Check logs and target state before retrying. 💗",ephemeral=True)
        log.exception("Unexpected moderation error in guild %s",interaction.guild.id)
        return await interaction.followup.send("Unexpected moderation error. Check host logs before retrying. 💗",ephemeral=True)
    result = "Warning recorded (no punishment applied)." if action == "warn" else f"Action applied: **{action}**."
    await interaction.followup.send(f"{result}\nTarget: {target.mention}\nCase: #{case_id}\nReason: {discord.utils.escape_markdown(clean_reason[:500])} 💗",ephemeral=True,allowed_mentions=discord.AllowedMentions.none())


def register_command(bot: commands.Bot):
    bot.tree.add_command(app_commands.Command(name="security", description="Open CUTIE Security Control Center", callback=security_command))
    bot.tree.add_command(case_add)
    bot.tree.add_command(case_list)
    bot.tree.add_command(case_resolve)
    bot.tree.add_command(case_view)
    bot.tree.add_command(security_audit)
    bot.tree.add_command(moderate_member)
