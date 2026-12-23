import logging

import discord
from discord import app_commands
from discord.ext import commands

from config import DB_PATH, DATA_DIR

log = logging.getLogger("cutie.security")
LOG_CATEGORY_NAME = "CUTIE SECURITY"
LOG_CHANNEL_NAME = "cutie-security-logs"


async def init_db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    import aiosqlite
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS cutie_security_settings (
                guild_id INTEGER PRIMARY KEY,
                log_channel_id INTEGER,
                log_category_id INTEGER,
                auto_setup_completed INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.commit()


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
        "auto_setup_completed": 0,
    }


async def save_log_setup(guild_id: int, channel_id: int, category_id: int):
    import aiosqlite
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            INSERT INTO cutie_security_settings
                (guild_id, log_channel_id, log_category_id, auto_setup_completed, updated_at)
            VALUES (?, ?, ?, 1, CURRENT_TIMESTAMP)
            ON CONFLICT(guild_id) DO UPDATE SET
                log_channel_id=excluded.log_channel_id,
                log_category_id=excluded.log_category_id,
                auto_setup_completed=1,
                updated_at=CURRENT_TIMESTAMP
        """, (guild_id, channel_id, category_id))
        await db.commit()


async def auto_create_security_logs(guild: discord.Guild) -> tuple[discord.TextChannel, bool]:
    """Create or safely reuse the dedicated security category/log channel."""
    settings = await get_security_settings(guild.id)
    saved_channel_id = settings.get("log_channel_id")
    existing = guild.get_channel(int(saved_channel_id)) if saved_channel_id else None
    if not isinstance(existing, discord.TextChannel):
        # Recover by name if the saved channel was removed/recreated outside the bot.
        existing = discord.utils.get(guild.text_channels, name=LOG_CHANNEL_NAME)
    category = existing.category if existing and existing.category else discord.utils.get(
        guild.categories, name=LOG_CATEGORY_NAME
    )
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

    if category is None:
        category = await guild.create_category(
            LOG_CATEGORY_NAME,
            overwrites=overwrites,
            reason="CUTIE Security Auto Setup",
        )
    else:
        # Existing category may have permissive overwrites; explicitly secure it.
        await category.edit(overwrites=overwrites, reason="Secure CUTIE Security Auto Setup category")

    if existing:
        # A channel found by name may have been public or misconfigured. Repair
        # its overwrites before saving/reusing it; do not trust its old ACL.
        await existing.edit(
            category=category,
            overwrites=overwrites,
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

    await save_log_setup(guild.id, channel.id, category.id)
    log.info("Prepared security log channel %s for guild %s (created=%s)", channel.id, guild.id, created)
    return channel, created



def security_embed(guild: discord.Guild) -> discord.Embed:
    embed = discord.Embed(
        title="🛡️ CUTIE • Security Control Center",
        description=(
            "Configure server protection from one private panel.\n\n"
            "🌋 AntiNuke Setup\n🧹 Automod Setup\n🔨 Moderation Setup\n"
            "🧾 Whitelist Setup\n👥 Staff Permission Manager\n"
            "📁 Auto Setup — create/reuse a private security logs channel"
        ),
        color=discord.Color(0xECA9D2),
    )
    embed.set_footer(text="CUTIE Security • Server owner safeguards stay protected")
    return embed


class SecurityPanel(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=300)
        self.guild_id = guild_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild_id != self.guild_id:
            await interaction.response.send_message("This security panel belongs to another server 💗", ephemeral=True)
            return False
        if not interaction.user.guild_permissions.manage_guild:
            await interaction.response.send_message("Manage Server permission is required to configure security 💗", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Auto Setup", emoji="📁", style=discord.ButtonStyle.success, row=0)
    async def auto_setup(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        if guild is None:
            return await interaction.response.send_message("Use this panel inside a server 💗", ephemeral=True)
        me = guild.me
        if me is None or not me.guild_permissions.manage_channels or not me.guild_permissions.manage_roles:
            return await interaction.response.send_message(
                "CUTIE needs **Manage Channels** and **Manage Roles** permissions to create a private logs channel. Please grant them and try again 💗",
                ephemeral=True,
            )
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            channel, created = await auto_create_security_logs(guild)
            title = "Security Logs Created!" if created else "Security Logs Already Set!"
            description = (
                f"Private security logs are ready in {channel.mention}.\n"
                "Members are blocked from viewing the channel; CUTIE and the server owner have access. "
                "Admin roles with Discord's channel override permissions can also access it.\n"
                "Setup is saved in the database and repeated Auto Setup won't create duplicates."
            )
            embed = discord.Embed(title=f"🎀 {title}", description=f"✨  ♡  ✦  ♡  ✨\n\n{description}\n\n╰┈➤ **Done with care!** 💗", color=discord.Color(0xBFE8D0))
            await interaction.followup.send(embed=embed, ephemeral=True)
        except (discord.Forbidden, discord.HTTPException, PermissionError, RuntimeError) as exc:
            log.exception("Security Auto Setup failed for guild %s", guild.id)
            await interaction.followup.send(
                f"Auto Setup couldn't finish: {str(exc)[:700]}\nCheck CUTIE's channel/role permissions and try again 💗",
                ephemeral=True,
            )

    @discord.ui.button(label="AntiNuke", emoji="🌋", style=discord.ButtonStyle.secondary, row=1)
    async def antinuke(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("AntiNuke rules and action controls are being added in this security feature branch. This button is reserved until its settings are fully functional 💗", ephemeral=True)

    @discord.ui.button(label="Automod", emoji="🧹", style=discord.ButtonStyle.secondary, row=1)
    async def automod(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("Automod rules and per-rule punishment controls are being added in this security feature branch. This button is reserved until its settings are fully functional 💗", ephemeral=True)

    @discord.ui.button(label="Moderation", emoji="🔨", style=discord.ButtonStyle.secondary, row=2)
    async def moderation(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("Moderation tools and case/punishment settings are being added in this security feature branch. This button is reserved until their permissions and persistence are fully functional 💗", ephemeral=True)

    @discord.ui.button(label="Whitelist", emoji="🧾", style=discord.ButtonStyle.secondary, row=2)
    async def whitelist(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("Category-based whitelist management is being added in this security feature branch. This button is reserved until add/remove/view and exemptions are fully functional 💗", ephemeral=True)

    @discord.ui.button(label="Staff Permissions", emoji="👥", style=discord.ButtonStyle.primary, row=3)
    async def staff_permissions(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("Low / Medium / Melium / High role and member permission profiles are being added here with backend-enforced checks and audit logs 💗", ephemeral=True)


async def setup(bot: commands.Bot):
    await init_db()


@commands.guild_only()
@app_commands.checks.has_permissions(manage_guild=True)
async def security_command(interaction: discord.Interaction):
    if interaction.guild is None:
        return await interaction.response.send_message("Use /security inside a server 💗", ephemeral=True)
    await interaction.response.send_message(
        embed=security_embed(interaction.guild), view=SecurityPanel(interaction.guild_id), ephemeral=True
    )


def register_command(bot: commands.Bot):
    bot.tree.add_command(app_commands.Command(name="security", description="Open CUTIE Security Control Center", callback=security_command))
