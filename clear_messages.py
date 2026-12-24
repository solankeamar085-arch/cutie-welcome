"""Permission-checked C.clear moderation command with explicit confirmation.

C.clear clears the current channel. C.clear @member clears only messages by
that member in the current channel. Discord bulk deletion is limited to messages
younger than 14 days; older messages are removed individually.
"""
from datetime import timedelta

import discord
from success_messages import animate_interaction_success
from discord.ext import commands

ACCENT = 0xECA9D2
BULK_LIMIT = 100
BULK_DELETE_AGE = timedelta(days=14)


def matches_author(message, member):
    """Return True for all channel messages, or only the chosen member's."""
    return member is None or message.author.id == member.id


def is_bulk_deletable(message, now):
    """Discord rejects bulk deletion of messages 14 days old or older."""
    return (now - message.created_at) < BULK_DELETE_AGE


class ClearConfirmView(discord.ui.View):
    def __init__(self, ctx, member):
        super().__init__(timeout=45)
        self.ctx = ctx
        self.member = member
        self.finished = False
        self.prompt_message = None

    async def interaction_check(self, interaction):
        if interaction.user.id != self.ctx.author.id:
            await interaction.response.send_message(
                "Only the moderator who started this clear operation can confirm it.",
                ephemeral=True,
            )
            return False
        if interaction.channel_id != self.ctx.channel.id:
            await interaction.response.send_message(
                "This confirmation belongs to another channel.", ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="Confirm Clear", emoji="🧹", style=discord.ButtonStyle.danger)
    async def confirm_clear(self, interaction, button):
        if self.finished:
            return await interaction.response.send_message(
                "This clear request has already been handled.", ephemeral=True
            )
        self.finished = True
        self.stop()
        await interaction.response.defer(ephemeral=True, thinking=True)

        ctx = self.ctx
        channel = ctx.channel
        now = discord.utils.utcnow()
        deleted = 0
        failed = 0
        recent = []
        older = []

        try:
            async for message in channel.history(limit=None, oldest_first=False):
                if matches_author(message, self.member):
                    (recent if is_bulk_deletable(message, now) else older).append(message)
        except (discord.Forbidden, discord.HTTPException):
            await interaction.followup.send(
                "❌ I couldn't read this channel's message history. Check View Channel and Read Message History permissions.",
                ephemeral=True,
            )
            return

        # Newer messages are grouped into Discord's 100-message bulk API batches.
        for start in range(0, len(recent), BULK_LIMIT):
            batch = recent[start:start + BULK_LIMIT]
            try:
                if len(batch) == 1:
                    await batch[0].delete(reason=f"C.clear by {ctx.author} ({ctx.author.id})")
                elif batch:
                    await channel.delete_messages(
                        batch, reason=f"C.clear by {ctx.author} ({ctx.author.id})"
                    )
                deleted += len(batch)
            except discord.HTTPException:
                # Retry individually so one stale/invalid message doesn't block the rest.
                for message in batch:
                    try:
                        await message.delete(reason=f"C.clear by {ctx.author} ({ctx.author.id})")
                        deleted += 1
                    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                        failed += 1

        # Messages older than 14 days cannot be bulk-deleted by Discord.
        for message in older:
            try:
                await message.delete(reason=f"C.clear (older message) by {ctx.author} ({ctx.author.id})")
                deleted += 1
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                failed += 1

        try:
            if self.prompt_message:
                await self.prompt_message.delete()
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            pass

        target = f"by {self.member.mention}" if self.member else "in this channel"
        result = (
            f"🧹 **Clear completed**\n"
            f"📍 Channel: {channel.mention}\n"
            f"🎯 Scope: {target}\n"
            f"🗑️ Deleted: **{deleted}** messages"
        )
        if failed:
            result += f"\n⚠️ Could not delete: **{failed}** messages (permissions, age/API limits, or messages already removed)."
        await animate_interaction_success(interaction, "Channel Clear Finished! 🧹", result, 0xF4B8D7, "🧹  ✧  🗑️  ✧  💗")

    @discord.ui.button(label="Cancel", emoji="✖️", style=discord.ButtonStyle.secondary)
    async def cancel_clear(self, interaction, button):
        self.finished = True
        self.stop()
        await interaction.response.edit_message(
            content="Clear cancelled. No channel messages were deleted.",
            embed=None,
            view=None,
        )


@commands.guild_only()
@commands.command(name="clear", help="C.clear [@member] — clear this channel or one member's messages")
async def clear_command(ctx, member: discord.Member = None):
    if not ctx.channel.permissions_for(ctx.author).manage_messages:
        return await ctx.reply(
            "🔐 You need **Manage Messages** permission in this channel to use C.clear.",
            mention_author=False,
        )
    bot_member = ctx.guild.me
    if bot_member is None:
        return await ctx.reply("⚠️ CUTIE couldn't resolve its server member permissions.", mention_author=False)
    bot_permissions = ctx.channel.permissions_for(bot_member)
    if not bot_permissions.view_channel or not bot_permissions.read_message_history:
        return await ctx.reply(
            "⚠️ CUTIE needs **View Channel** and **Read Message History** permissions in this channel.",
            mention_author=False,
        )
    if not bot_permissions.manage_messages:
        return await ctx.reply(
            "⚠️ CUTIE needs **Manage Messages** permission in this channel.",
            mention_author=False,
        )
    if member is not None and member.bot:
        return await ctx.reply("Choose a human member, not a bot. 🎀", mention_author=False)

    scope = f"only messages sent by {member.mention}" if member else "all messages in this channel"
    embed = discord.Embed(
        title="୨୧ CUTIE • Clear Messages",
        description=(
            f"Are you sure you want to delete **{scope}**?\n\n"
            "📍 This affects only the current channel.\n"
            "🕰️ Messages older than 14 days are deleted one-by-one because Discord blocks bulk deletion for them.\n"
            "⚠️ This action cannot be undone."
        ),
        color=discord.Color(ACCENT),
    )
    embed.set_footer(text="Only the moderator who started this command can confirm.")
    view = ClearConfirmView(ctx, member)
    view.prompt_message = await ctx.send(embed=embed, view=view)


def register_commands(bot):
    bot.add_command(clear_command)
