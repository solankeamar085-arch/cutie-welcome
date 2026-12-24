"""CUTIE relationship, love calculator, and marriage features.

All relationship records are guild-scoped and persisted in SQLite. This module
keeps the playful relationship score separate from real user identity or status.
"""
import asyncio
import logging
import random
from datetime import datetime, timezone

import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands

from config import DB_PATH

log = logging.getLogger("cutie.relationships")
PINK = discord.Color(0xF4B8D7)


def pair_key(first: int, second: int) -> tuple[int, int]:
    """Return a stable, order-independent member pair."""
    if first == second:
        raise ValueError("A member cannot be paired with themselves.")
    return (min(first, second), max(first, second))


async def init_relationship_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS love_pairs (
                guild_id INTEGER NOT NULL,
                user_one INTEGER NOT NULL,
                user_two INTEGER NOT NULL,
                percent INTEGER NOT NULL CHECK(percent BETWEEN 0 AND 100),
                friendship INTEGER NOT NULL CHECK(friendship BETWEEN 0 AND 100),
                ship_score INTEGER NOT NULL CHECK(ship_score BETWEEN 0 AND 100),
                created_at TEXT NOT NULL,
                PRIMARY KEY (guild_id, user_one, user_two)
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS marriages (
                guild_id INTEGER NOT NULL,
                user_one INTEGER NOT NULL,
                user_two INTEGER NOT NULL,
                married_at TEXT NOT NULL,
                PRIMARY KEY (guild_id, user_one),
                UNIQUE (guild_id, user_two)
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS marriage_history (
                guild_id INTEGER NOT NULL,
                user_one INTEGER NOT NULL,
                user_two INTEGER NOT NULL,
                action TEXT NOT NULL,
                action_at TEXT NOT NULL
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS relationship_settings (
                guild_id INTEGER PRIMARY KEY,
                enabled INTEGER NOT NULL DEFAULT 1,
                banner_url TEXT,
                proposal_banner_url TEXT,
                proposal_title TEXT NOT NULL DEFAULT '୨୧ CUTIE • A LITTLE PROPOSAL 💍',
                proposal_message TEXT NOT NULL DEFAULT '💌 {proposer} has a special question for you…\n\nWill you marry me? ❤️',
                love_title TEXT NOT NULL DEFAULT '୨୧ CUTIE • LOVE METER ♡',
                love_message TEXT NOT NULL DEFAULT '{user_one} + {user_two} = {percent}% love! 💗',
                color INTEGER NOT NULL DEFAULT 16029911,
                cooldown_seconds INTEGER NOT NULL DEFAULT 8,
                leaderboard_enabled INTEGER NOT NULL DEFAULT 1
            )
        """)
        # Add proposal customization columns to older server databases.
        for column, definition in (
            ("proposal_banner_url", "TEXT"),
            ("proposal_title", "TEXT NOT NULL DEFAULT '୨୧ CUTIE • A LITTLE PROPOSAL 💍'"),
            ("proposal_message", "TEXT NOT NULL DEFAULT '💌 {proposer} has a special question for you…\n\nWill you marry me? ❤️'"),
        ):
            try:
                await db.execute(f"ALTER TABLE relationship_settings ADD COLUMN {column} {definition}")
            except aiosqlite.OperationalError as exc:
                if "duplicate column" not in str(exc).lower():
                    raise
        await db.commit()


async def get_relationship_settings(guild_id: int):
    """Return persisted settings for a guild, creating safe defaults if absent."""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        await db.execute("INSERT OR IGNORE INTO relationship_settings (guild_id) VALUES (?)", (guild_id,))
        await db.commit()
        cur = await db.execute("SELECT * FROM relationship_settings WHERE guild_id=?", (guild_id,))
        row = await cur.fetchone()
        return dict(row)


async def update_relationship_settings(guild_id: int, **changes):
    """Persist only explicitly supported settings using bound SQL values."""
    allowed = {
        "enabled", "banner_url", "proposal_banner_url", "proposal_title",
        "proposal_message", "love_title", "love_message", "color",
        "cooldown_seconds", "leaderboard_enabled",
    }
    values = {key: value for key, value in changes.items() if key in allowed}
    if not values:
        return await get_relationship_settings(guild_id)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT OR IGNORE INTO relationship_settings (guild_id) VALUES (?)", (guild_id,))
        assignments = ", ".join(f"{key}=?" for key in values)
        await db.execute(
            f"UPDATE relationship_settings SET {assignments} WHERE guild_id=?",
            (*values.values(), guild_id),
        )
        await db.commit()
    return await get_relationship_settings(guild_id)


async def get_saved_love(guild_id: int, first: int, second: int):
    one, two = pair_key(first, second)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM love_pairs WHERE guild_id=? AND user_one=? AND user_two=?",
            (guild_id, one, two),
        )
        return await cur.fetchone()


async def save_love(guild_id: int, first: int, second: int, percent: int, friendship: int, ship_score: int):
    one, two = pair_key(first, second)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            INSERT INTO love_pairs (guild_id,user_one,user_two,percent,friendship,ship_score,created_at)
            VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(guild_id,user_one,user_two) DO UPDATE SET
                percent=excluded.percent, friendship=excluded.friendship,
                ship_score=excluded.ship_score, created_at=excluded.created_at
        """, (guild_id, one, two, percent, friendship, ship_score, datetime.now(timezone.utc).isoformat()))
        await db.commit()


async def get_marriage(guild_id: int, member_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM marriages WHERE guild_id=? AND (user_one=? OR user_two=?)",
            (guild_id, member_id, member_id),
        )
        return await cur.fetchone()


async def record_marriage(guild_id: int, first: int, second: int, married_at: str):
    one, two = pair_key(first, second)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("BEGIN IMMEDIATE")
        cur = await db.execute(
            "SELECT user_one,user_two FROM marriages WHERE guild_id=? AND (user_one IN (?,?) OR user_two IN (?,?))",
            (guild_id, one, two, one, two),
        )
        if await cur.fetchone():
            await db.rollback()
            return False
        await db.execute("INSERT INTO marriages VALUES (?,?,?,?)", (guild_id, one, two, married_at))
        await db.execute(
            "INSERT INTO marriage_history VALUES (?,?,?,?,?)",
            (guild_id, one, two, "married", married_at),
        )
        await db.commit()
        return True


async def remove_marriage(guild_id: int, member_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("BEGIN IMMEDIATE")
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM marriages WHERE guild_id=? AND (user_one=? OR user_two=?)",
            (guild_id, member_id, member_id),
        )
        row = await cur.fetchone()
        if not row:
            await db.rollback()
            return None
        now = datetime.now(timezone.utc).isoformat()
        await db.execute(
            "INSERT INTO marriage_history VALUES (?,?,?,?,?)",
            (guild_id, row["user_one"], row["user_two"], "divorced", now),
        )
        await db.execute(
            "DELETE FROM marriages WHERE guild_id=? AND user_one=? AND user_two=?",
            (guild_id, row["user_one"], row["user_two"]),
        )
        await db.commit()
        return row


def love_embed(first: discord.Member, second: discord.Member, row) -> discord.Embed:
    percent = int(row["percent"])
    title = "୨୧ CUTIE • LOVE METER ♡"
    if percent >= 90:
        verdict = "Soulmate energy! 💞"
    elif percent >= 70:
        verdict = "A lovely match! 🌷"
    elif percent >= 45:
        verdict = "Cute chemistry is growing ✨"
    elif percent >= 20:
        verdict = "A sweet friendship could bloom 🌸"
    else:
        verdict = "A chaotic duo—and that's okay! 😅"
    embed = discord.Embed(
        title=title,
        description=f"**{first.display_name}**  ♡  **{second.display_name}**\n\n"
                    f"💗 **Love:** {percent}%\n"
                    f"🤝 **Friendship:** {row['friendship']}%\n"
                    f"✨ **Ship score:** {row['ship_score']}%\n\n{verdict}",
        color=PINK,
    )
    embed.set_thumbnail(url=first.display_avatar.url)
    embed.set_footer(text="୨୧ CUTIE • fun compatibility, not a real-life prediction ♡")
    return embed


class MarriageProposalView(discord.ui.View):
    def __init__(self, guild_id: int, proposer: discord.Member, recipient: discord.Member):
        super().__init__(timeout=120)
        self.guild_id = guild_id
        self.proposer = proposer
        self.recipient = recipient
        self.completed = False

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.recipient.id:
            await interaction.response.send_message("This proposal is only for the person tagged in it. 💌", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Accept ❤️", style=discord.ButtonStyle.success)
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.completed:
            await interaction.response.send_message("This proposal has already been answered.", ephemeral=True)
            return
        self.completed = True
        now = datetime.now(timezone.utc).isoformat()
        created = await record_marriage(self.guild_id, self.proposer.id, self.recipient.id, now)
        for item in self.children:
            item.disabled = True
        if created:
            embed = discord.Embed(
                title="💍 ୨୧ CUTIE • IT’S OFFICIAL! ♡",
                description=f"🌸 **A brand-new couple alert!** 🌸\n\n💌 {self.proposer.mention} asked a very special question…\n❤️ {self.recipient.mention} said **YES!**\n\n🎉 Everyone send them some love, hearts & cute wishes! 😭💗\n\n🎀 **Their special date:** <t:{int(datetime.now(timezone.utc).timestamp())}:D>\n✨ May their CUTIE story be full of kindness, laughter and sweet memories!",
                color=PINK,
            )
            await interaction.response.edit_message(content="🎉 **THEY SAID YES!** 🎉", embed=embed, view=self)
        else:
            await interaction.response.edit_message(
                content="One of you is already married in this server. Proposal couldn't be accepted. 💗",
                embed=None, view=self,
            )

    @discord.ui.button(label="Deny 💌", style=discord.ButtonStyle.secondary)
    async def decline(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.completed = True
        for item in self.children:
            item.disabled = True
        embed = discord.Embed(title="୨୧ CUTIE • A KIND LITTLE ANSWER 💌", description=f"{self.recipient.mention} has gently declined {self.proposer.mention}’s proposal.\n\nNo hard feelings—everyone deserves to choose what feels right. 🌷\nPlease keep it kind, respect their answer, and send both members good vibes. ♡", color=PINK)
        embed.set_footer(text="୨୧ CUTIE • respect is always cute ♡")
        await interaction.response.edit_message(content="💌 **Proposal answered**", embed=embed, view=self)

    async def on_timeout(self):
        for item in self.children:
            item.disabled = True




class RelationshipTextModal(discord.ui.Modal):
    def __init__(self, guild_id: int, field: str, label: str, current: str, placeholder: str):
        super().__init__(title=f"CUTIE • Edit {label}")
        self.guild_id, self.field = guild_id, field
        self.value = discord.ui.TextInput(label=label, default=current[:4000], max_length=4000, style=discord.TextStyle.paragraph, placeholder=placeholder)
        self.add_item(self.value)

    async def on_submit(self, interaction: discord.Interaction):
        await update_relationship_settings(self.guild_id, **{self.field: self.value.value})
        await interaction.response.send_message(f"Saved your custom {self.field.replace('_', ' ')}! 💗", ephemeral=True)


class RelationshipBannerModal(discord.ui.Modal):
    def __init__(self, guild_id: int, current: str = ""):
        super().__init__(title="CUTIE • Proposal Banner")
        self.guild_id = guild_id
        self.value = discord.ui.TextInput(label="Banner image URL (HTTPS)", default=current[:400], max_length=400, placeholder="Paste a direct HTTPS image URL")
        self.add_item(self.value)

    async def on_submit(self, interaction: discord.Interaction):
        value = self.value.value.strip()
        if value and not value.startswith("https://"):
            await interaction.response.send_message("Banner must use a secure HTTPS image URL. 💌", ephemeral=True)
            return
        await update_relationship_settings(self.guild_id, proposal_banner_url=value or None)
        await interaction.response.send_message("Proposal banner saved (or cleared)! 💗", ephemeral=True)


class RelationshipSetupPanel(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=300)
        self.guild_id = guild_id

    @discord.ui.button(label="Edit Proposal Text 💌", style=discord.ButtonStyle.primary)
    async def edit_text(self, interaction: discord.Interaction, button: discord.ui.Button):
        settings = await get_relationship_settings(self.guild_id)
        await interaction.response.send_modal(RelationshipTextModal(self.guild_id, "proposal_message", "Proposal message", settings["proposal_message"], "Use {proposer} and {recipient} placeholders"))

    @discord.ui.button(label="Edit Proposal Title 🎀", style=discord.ButtonStyle.primary)
    async def edit_title(self, interaction: discord.Interaction, button: discord.ui.Button):
        settings = await get_relationship_settings(self.guild_id)
        await interaction.response.send_modal(RelationshipTextModal(self.guild_id, "proposal_title", "Proposal title", settings["proposal_title"], "Your cute proposal heading"))

    @discord.ui.button(label="Banner URL / Remove 🖼️", style=discord.ButtonStyle.secondary)
    async def edit_banner(self, interaction: discord.Interaction, button: discord.ui.Button):
        settings = await get_relationship_settings(self.guild_id)
        await interaction.response.send_modal(RelationshipBannerModal(self.guild_id, settings["proposal_banner_url"] or ""))

    @discord.ui.button(label="Toggle Love & Marriage 💗", style=discord.ButtonStyle.success)
    async def toggle(self, interaction: discord.Interaction, button: discord.ui.Button):
        settings = await get_relationship_settings(self.guild_id)
        enabled = not bool(settings["enabled"])
        await update_relationship_settings(self.guild_id, enabled=int(enabled))
        await interaction.response.send_message(f"Love & Marriage is now {'enabled' if enabled else 'disabled'} for this server. 💗", ephemeral=True)

    @discord.ui.button(label="Restore Defaults ♡", style=discord.ButtonStyle.secondary)
    async def defaults(self, interaction: discord.Interaction, button: discord.ui.Button):
        await update_relationship_settings(self.guild_id, proposal_title="୨୧ CUTIE • A LITTLE PROPOSAL 💍", proposal_message="💌 {proposer} has a special question for you…\n\nWill you marry me? ❤️", proposal_banner_url=None, color=16029911, enabled=1)
        await interaction.response.send_message("Proposal defaults restored! 💗", ephemeral=True)



def register_commands(bot: discord.Client):
    @app_commands.guild_only()
    async def meter(interaction: discord.Interaction, member: discord.Member | None = None):
        target = member or interaction.user
        if target.id == interaction.user.id:
            candidates = [m for m in interaction.guild.members if not m.bot and m.id != target.id]
            if not candidates:
                await interaction.response.send_message("I need at least one other server member for a love meter. 💗", ephemeral=True)
                return
            target = random.choice(candidates)
        if target.bot or target.id == interaction.user.id:
            await interaction.response.send_message("Choose another human server member, please. 🎀", ephemeral=True)
            return
        saved = await get_saved_love(interaction.guild_id, interaction.user.id, target.id)
        if saved is None:
            percent = random.randint(0, 100)
            friendship = random.randint(20, 100)
            ship_score = max(0, min(100, int(percent * 0.75 + friendship * 0.25)))
            await save_love(interaction.guild_id, interaction.user.id, target.id, percent, friendship, ship_score)
            saved = await get_saved_love(interaction.guild_id, interaction.user.id, target.id)
        first, second = sorted((interaction.user, target), key=lambda member: member.id)
        await interaction.response.send_message(embed=love_embed(first, second, saved))

    @app_commands.guild_only()
    async def marry(interaction: discord.Interaction, member: discord.Member):
        if member.bot or member.id == interaction.user.id:
            await interaction.response.send_message("You can propose to another human member only. 💍", ephemeral=True)
            return
        if await get_marriage(interaction.guild_id, interaction.user.id) or await get_marriage(interaction.guild_id, member.id):
            await interaction.response.send_message("One of you is already married in this server. 💗", ephemeral=True)
            return
        embed = discord.Embed(
            title="୨୧ CUTIE • A LITTLE PROPOSAL 💍",
            description=f"💌 **Someone has a special question!**\n\n{interaction.user.mention} is asking {member.mention}:\n**Will you marry me?** ❤️😅\n\nOnly the person receiving this request can answer.\nChoose **Accept ❤️** or **Deny 💌** below. This request expires in 2 minutes. 🌷",
            color=PINK,
        )
        embed.set_footer(text="୨୧ CUTIE • love, respect, and kindness ♡")
        await interaction.response.send_message(content=f"💗 {member.mention} — you have a special CUTIE request!", embed=embed, view=MarriageProposalView(interaction.guild_id, interaction.user, member), allowed_mentions=discord.AllowedMentions(users=[member], roles=False, everyone=False))

    @app_commands.guild_only()
    async def divorce(interaction: discord.Interaction):
        row = await get_marriage(interaction.guild_id, interaction.user.id)
        if not row:
            await interaction.response.send_message("You don't have a CUTIE marriage record in this server. 💌", ephemeral=True)
            return
        partner_id = row["user_two"] if row["user_one"] == interaction.user.id else row["user_one"]
        partner = interaction.guild.get_member(partner_id)
        removed = await remove_marriage(interaction.guild_id, interaction.user.id)
        if removed:
            partner_text = partner.mention if partner else f"<@{partner_id}>"
            await interaction.response.send_message(
                f"💔 {interaction.user.mention} and {partner_text}'s CUTIE marriage record has been ended. "
                "The history was saved. Please treat each other kindly.",
                allowed_mentions=discord.AllowedMentions(users=[interaction.user] + ([partner] if partner else []), roles=False, everyone=False),
            )

    @app_commands.guild_only()
    async def couple(interaction: discord.Interaction, member: discord.Member | None = None):
        target = member or interaction.user
        row = await get_marriage(interaction.guild_id, target.id)
        if not row:
            await interaction.response.send_message(f"{target.mention} doesn't have a CUTIE marriage record yet. 💗", ephemeral=True)
            return
        partner_id = row["user_two"] if row["user_one"] == target.id else row["user_one"]
        partner = interaction.guild.get_member(partner_id)
        date = datetime.fromisoformat(row["married_at"])
        embed = discord.Embed(
            title="୨୧ CUTIE • COUPLE PROFILE ♡",
            description=f"**{target.display_name}** ♡ **{partner.display_name if partner else 'Former member'}**\n"
                        f"💍 Married since <t:{int(date.timestamp())}:D>\n"
                        f"⏳ Together for <t:{int(date.timestamp())}:R>",
            color=PINK,
        )
        embed.set_thumbnail(url=target.display_avatar.url)
        embed.set_footer(text="୨୧ CUTIE • sweet memories ♡")
        await interaction.response.send_message(embed=embed)

    love_group = app_commands.Group(name="love", description="CUTIE Love Meter and relationship setup")

    @love_group.command(name="meter", description="Calculate a fun love and friendship score with a member")
    @app_commands.guild_only()
    async def love_meter(interaction: discord.Interaction, member: discord.Member | None = None):
        await meter(interaction, member)

    @love_group.command(name="setup", description="Open the Love & Marriage customization panel")
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    async def love_setup(interaction: discord.Interaction, banner: discord.Attachment | None = None):
        settings = await get_relationship_settings(interaction.guild_id)
        if banner is not None:
            if not (banner.content_type or "").lower().startswith("image/"):
                await interaction.response.send_message("Please attach an image file for the proposal banner. 🖼️", ephemeral=True)
                return
            if banner.size > 8 * 1024 * 1024:
                await interaction.response.send_message("Banner image must be 8 MB or smaller. 💌", ephemeral=True)
                return
            await update_relationship_settings(interaction.guild_id, proposal_banner_url=banner.url)
            settings = await get_relationship_settings(interaction.guild_id)
        embed = discord.Embed(title="୨୧ CUTIE • LOVE & MARRIAGE SETUP ♡", description="Customize proposal title, message, and banner below. Settings save automatically per server. 💗\n\nPlaceholders: {proposer} and {recipient}\n\nTo upload a banner, run this setup command again and attach an image in its **banner** option. Use the Banner button to remove or set an HTTPS image URL.", color=discord.Color(settings["color"]))
        if settings["proposal_banner_url"]:
            embed.set_image(url=settings["proposal_banner_url"])
        await interaction.response.send_message(embed=embed, view=RelationshipSetupPanel(interaction.guild_id), ephemeral=True)

    bot.tree.add_command(love_group)
    @bot.command(name="marry", help="Send a cute marriage proposal: c.marry @member")
    async def prefix_marry(ctx: commands.Context, member: discord.Member):
        if ctx.guild is None:
            return await ctx.reply("This command only works inside a server. 💗")
        if member.bot or member.id == ctx.author.id:
            return await ctx.reply("You can propose to another human member only. 💍")
        if await get_marriage(ctx.guild.id, ctx.author.id) or await get_marriage(ctx.guild.id, member.id):
            return await ctx.reply("One of you is already married in this server. 💗")
        settings = await get_relationship_settings(ctx.guild.id)
        if not settings["enabled"]:
            return await ctx.reply("Love & Marriage is disabled in this server. 💗")
        message = (settings["proposal_message"] or "💌 {proposer} has a special question for you…\n\nWill you marry me? ❤️")
        message = message.replace("{proposer}", ctx.author.mention).replace("{recipient}", member.mention)
        embed = discord.Embed(title=(settings["proposal_title"] or "୨୧ CUTIE • A LITTLE PROPOSAL 💍")[:256], description=f"{message[:4000]}\n\nOnly {member.mention} can answer. 🌷", color=discord.Color(settings["color"]))
        if settings["proposal_banner_url"]:
            embed.set_image(url=settings["proposal_banner_url"])
        embed.set_footer(text="୨୧ CUTIE • love, respect, and kindness ♡")
        await ctx.send(content=f"💗 {member.mention} — you have a special CUTIE request!", embed=embed, view=MarriageProposalView(ctx.guild.id, ctx.author, member), allowed_mentions=discord.AllowedMentions(users=[member], roles=False, everyone=False))
    bot.tree.add_command(app_commands.Command(name="divorce", description="End your CUTIE marriage record", callback=divorce))
    bot.tree.add_command(app_commands.Command(name="couple", description="Show a member's CUTIE couple profile", callback=couple))
