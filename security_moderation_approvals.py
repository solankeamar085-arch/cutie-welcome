"""Persistent, guild-scoped approval queue for CUTIE kick/ban actions."""
import logging
from pathlib import Path
import aiosqlite
import discord
from config import DB_PATH

log = logging.getLogger("cutie.security.approvals")


async def init_approval_db():
    Path(DB_PATH).expanduser().parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""CREATE TABLE IF NOT EXISTS cutie_moderation_approvals (
            approval_id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL,
            target_id INTEGER NOT NULL, requester_id INTEGER NOT NULL,
            action TEXT NOT NULL CHECK(action IN ('kick','ban')), reason TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending', reviewer_id INTEGER,
            case_id INTEGER, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            reviewed_at TEXT)""")
        await db.execute("CREATE INDEX IF NOT EXISTS idx_cutie_approval_guild_status ON cutie_moderation_approvals(guild_id,status,approval_id)")
        await db.commit()


async def create_approval(guild_id, target_id, requester_id, action, reason):
    if any(type(v) is not int or v <= 0 for v in (guild_id, target_id, requester_id)):
        raise ValueError("Invalid server, target or requester ID.")
    if action not in {"kick", "ban"} or not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 1000:
        raise ValueError("Only Kick/Ban with a valid reason can be requested.")
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT INTO cutie_moderation_approvals(guild_id,target_id,requester_id,action,reason) VALUES(?,?,?,?,?)",
            (guild_id, target_id, requester_id, action, reason.strip()),
        )
        await db.commit()
        return int(cur.lastrowid)


async def get_approval(guild_id, approval_id):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM cutie_moderation_approvals WHERE guild_id=? AND approval_id=?",
            (guild_id, approval_id),
        )
        row = await cur.fetchone()
    return dict(row) if row else None


async def pending_approvals(guild_id, limit=None):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        query = "SELECT * FROM cutie_moderation_approvals WHERE guild_id=? AND status='pending' ORDER BY approval_id DESC"
        params = [guild_id]
        if limit is not None:
            if type(limit) is not int or not 1 <= limit <= 1000:
                raise ValueError("Approval list limit must be between 1 and 1,000.")
            query += " LIMIT ?"
            params.append(limit)
        cur = await db.execute(query, params)
        return [dict(r) for r in await cur.fetchall()]


async def claim(guild_id, approval_id, reviewer_id):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "UPDATE cutie_moderation_approvals SET status='processing',reviewer_id=? "
            "WHERE guild_id=? AND approval_id=? AND status='pending'",
            (reviewer_id, guild_id, approval_id),
        )
        await db.commit()
        return cur.rowcount == 1


async def finish(guild_id, approval_id, status, reviewer_id, case_id=None):
    if status not in {"approved", "denied", "applied_uncased", "failed_to_publish"}:
        raise ValueError("Invalid status")
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE cutie_moderation_approvals SET status=?,reviewer_id=?,case_id=?,reviewed_at=CURRENT_TIMESTAMP "
            "WHERE guild_id=? AND approval_id=? AND status='processing'",
            (status, reviewer_id, case_id, guild_id, approval_id),
        )
        await db.commit()


async def mark_failed_to_publish(guild_id, approval_id):
    """Close an approval record if its Discord request message could not be posted."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE cutie_moderation_approvals SET status='failed_to_publish',reviewed_at=CURRENT_TIMESTAMP "
            "WHERE guild_id=? AND approval_id=? AND status='pending'",
            (guild_id, approval_id),
        )
        await db.commit()


async def release(guild_id, approval_id):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE cutie_moderation_approvals SET status='pending',reviewer_id=NULL "
            "WHERE guild_id=? AND approval_id=? AND status='processing'",
            (guild_id, approval_id),
        )
        await db.commit()


class ModerationApprovalView(discord.ui.View):
    def __init__(self, approval_id):
        super().__init__(timeout=None)
        self.approval_id = approval_id
        self.approve.custom_id = f"cutie:modapproval:{approval_id}:approve"
        self.deny.custom_id = f"cutie:modapproval:{approval_id}:deny"

    async def authorize(self, interaction, action):
        from security_staff import staff_permission_allowed
        g = interaction.guild
        ok = await staff_permission_allowed(
            g.id, interaction.user.id, g.owner_id,
            {r.id for r in getattr(interaction.user, "roles", [])},
            f"moderation.{action}",
        )
        if not ok:
            await interaction.response.send_message(
                f"Your CUTIE profile doesn't allow reviewing {action} requests. 💗",
                ephemeral=True,
            )
        return ok

    @discord.ui.button(label="Approve & Apply", emoji="✅", style=discord.ButtonStyle.success)
    async def approve(self, interaction, button):
        g = interaction.guild
        if g is None:
            return await interaction.response.send_message("Use this in its server 💗", ephemeral=True)
        row = await get_approval(g.id, self.approval_id)
        if not row or row["status"] != "pending":
            return await interaction.response.send_message("Request is no longer pending. 💗", ephemeral=True)
        if not await self.authorize(interaction, row["action"]):
            return
        if not await claim(g.id, self.approval_id, interaction.user.id):
            return await interaction.response.send_message("Another reviewer already handled this request. 💗", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        action_applied = False
        try:
            target = g.get_member(int(row["target_id"])) or await g.fetch_member(int(row["target_id"]))
            from security_moderation import execute_member_action, ActionAppliedCaseLoggingError
            case_id = await execute_member_action(g, target, interaction.user, row["action"], row["reason"])
            action_applied = True
            await finish(g.id, self.approval_id, "approved", interaction.user.id, case_id)
        except ActionAppliedCaseLoggingError:
            await finish(g.id, self.approval_id, "applied_uncased", interaction.user.id)
            log.critical("Approved moderation applied but case save failed (guild=%s request=%s)", g.id, self.approval_id)
            return await interaction.followup.send(
                "⚠️ Action was applied, but case logging failed. Don't retry; notify owner and check host logs. 💗",
                ephemeral=True,
            )
        except Exception as exc:
            log.exception("Approval processing failed (guild=%s request=%s)", g.id, self.approval_id)
            if action_applied:
                # Discord already applied the Kick/Ban. Never return this request to
                # pending if only the approval-status write failed: that could
                # allow another reviewer to repeat the moderation action.
                log.critical("Moderation action applied but approval status could not be saved; request remains processing (guild=%s request=%s)", g.id, self.approval_id)
                return await interaction.followup.send(
                    "⚠️ Discord action was applied, but CUTIE couldn't save the approval status. Don't retry; notify the owner and check host/database logs. 💗",
                    ephemeral=True,
                )
            await release(g.id, self.approval_id)
            return await interaction.followup.send(
                f"Action couldn't be applied; request returned to pending. Check bot permissions/hierarchy. ({type(exc).__name__}) 💗",
                ephemeral=True,
            )
        self.approve.disabled = True
        self.deny.disabled = True
        try:
            await interaction.message.edit(view=self)
        except discord.HTTPException:
            log.warning("Approval message update failed for request %s", self.approval_id)
        await interaction.followup.send(
            f"Approved and applied {row['action']} to member ID {row['target_id']}. Case #{case_id}. 💗",
            ephemeral=True,
        )

    @discord.ui.button(label="Deny Request", emoji="✖️", style=discord.ButtonStyle.danger)
    async def deny(self, interaction, button):
        g = interaction.guild
        if g is None:
            return await interaction.response.send_message("Use this in its server 💗", ephemeral=True)
        row = await get_approval(g.id, self.approval_id)
        if not row or row["status"] != "pending":
            return await interaction.response.send_message("Request is no longer pending. 💗", ephemeral=True)
        if not await self.authorize(interaction, row["action"]):
            return
        if not await claim(g.id, self.approval_id, interaction.user.id):
            return await interaction.response.send_message("Another reviewer already handled this request. 💗", ephemeral=True)
        await finish(g.id, self.approval_id, "denied", interaction.user.id)
        self.approve.disabled = True
        button.disabled = True
        await interaction.response.edit_message(view=self)
        log.info("Denied moderation approval guild=%s id=%s reviewer=%s", g.id, self.approval_id, interaction.user.id)


async def register_pending_views(bot):
    for guild in bot.guilds:
        try:
            # Restore every pending request so older buttons remain usable after restarts.
            for row in await pending_approvals(guild.id):
                bot.add_view(ModerationApprovalView(int(row["approval_id"])))
        except Exception:
            log.exception("Could not restore approval buttons for guild %s", guild.id)
