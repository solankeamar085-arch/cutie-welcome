"""Owner/staff-gated Discord panel for saving Automod rule settings."""
import logging
import discord
from success_messages import animate_interaction_success
from security_automod import RULES, get_automod_config, save_automod_config
from security_staff import staff_permission_allowed

log = logging.getLogger("cutie.security.automod.ui")


class AutomodConfigModal(discord.ui.Modal):
    """One of two settings forms; Discord limits each modal to five inputs."""

    def __init__(self, panel, rule, config, section="basic"):
        title = f"Automod • {RULES[rule]}"
        super().__init__(title=(title if section == "basic" else f"{title} • Advanced"))
        self.panel, self.rule, self.config, self.section = panel, rule, config, section
        if section == "basic":
            self.enabled = discord.ui.TextInput(label="Enabled? true / false", default=str(config["enabled"]).lower(), max_length=5)
            self.threshold = discord.ui.TextInput(label="Trigger count (2–100)", default=str(config["threshold"]), max_length=3)
            self.window = discord.ui.TextInput(label="Window seconds (2–3600)", default=str(config["window_seconds"]), max_length=4)
            self.timeout = discord.ui.TextInput(label="Timeout seconds (60–2419200)", default=str(config["timeout_seconds"]), max_length=7)
            self.actions = discord.ui.TextInput(label="Actions, comma-separated", default=",".join(config["punishments"]), max_length=100)
            for item in (self.enabled, self.threshold, self.window, self.timeout, self.actions):
                self.add_item(item)
        else:
            self.max_mentions = discord.ui.TextInput(label="Max mentions (1–50)", default=str(config["max_mentions"]), max_length=2)
            self.max_caps = discord.ui.TextInput(label="Max caps percentage (1–100)", default=str(config["max_caps_percent"]), max_length=3)
            self.words = discord.ui.TextInput(label="Blocked words/phrases (comma-separated)", default=",".join(config["words"]), max_length=1000, required=False)
            self.allowed_domains = discord.ui.TextInput(label="Allowed link domains (comma-separated)", default=",".join(config["allowed_domains"]), max_length=1000, required=False)
            self.alert_channel = discord.ui.TextInput(
                label="Alert channel ID (blank = security log)",
                default=str(config.get("alert_channel_id") or ""),
                max_length=20,
                required=False,
            )
            for item in (self.max_mentions, self.max_caps, self.words, self.allowed_domains, self.alert_channel):
                self.add_item(item)

    async def on_submit(self, interaction):
        guild = interaction.guild
        if guild is None or interaction.guild_id != self.panel.guild_id:
            return await interaction.response.send_message("This Automod panel belongs to another server.", ephemeral=True)
        if interaction.user.id != self.panel.user_id:
            return await interaction.response.send_message("Only the staff member who opened this Automod panel can submit its settings.", ephemeral=True)
        allowed = await staff_permission_allowed(
            guild.id, interaction.user.id, guild.owner_id,
            {role.id for role in getattr(interaction.user, "roles", [])},
            "automod.configure",
        )
        if not allowed:
            return await interaction.response.send_message("Your CUTIE staff profile doesn't allow Automod configuration.", ephemeral=True)
        try:
            cfg = dict(self.config)
            if self.section == "basic":
                raw_enabled = str(self.enabled.value).strip().lower()
                if raw_enabled not in {"true", "false"}:
                    raise ValueError("Enabled must be true or false.")
                cfg.update({
                    "enabled": raw_enabled == "true",
                    "threshold": int(self.threshold.value),
                    "window_seconds": int(self.window.value),
                    "timeout_seconds": int(self.timeout.value),
                    "punishments": [x.strip() for x in self.actions.value.split(",") if x.strip()],
                })
            else:
                cfg.update({
                    "max_mentions": int(self.max_mentions.value),
                    "max_caps_percent": int(self.max_caps.value),
                    "words": [x.strip() for x in self.words.value.split(",") if x.strip()],
                    "allowed_domains": [x.strip() for x in self.allowed_domains.value.split(",") if x.strip()],
                    "alert_channel_id": (
                        int(self.alert_channel.value.strip())
                        if self.alert_channel.value.strip() else None
                    ),
                })
            saved = await save_automod_config(interaction.guild_id, self.rule, cfg, interaction.user.id)
            section_name = "basic" if self.section == "basic" else "advanced"
            await animate_interaction_success(interaction, "Automod Settings Saved!", f"Saved {section_name} settings for {RULES[self.rule]}. Enabled: {saved['enabled']}.", 0xF4B8D7, "🛡️  ✧  ⚙️  ✧  💗")
        except (ValueError, TypeError) as exc:
            await interaction.response.send_message(f"Invalid setting: {str(exc)[:250]}", ephemeral=True)
        except Exception:
            log.exception("Automod settings save failed")
            if not interaction.response.is_done():
                await interaction.response.send_message("Automod save failed safely. Check host logs.", ephemeral=True)


class AutomodConfigPanel(discord.ui.View):
    def __init__(self, guild_id, user_id):
        super().__init__(timeout=300)
        self.guild_id, self.user_id = guild_id, user_id
        self.selected_rule = None
        options = [discord.SelectOption(label=name, value=key) for key, name in RULES.items()]
        self.rule_select = discord.ui.Select(placeholder="Choose Automod rule", options=options, row=0)
        self.rule_select.callback = self.select_rule
        self.add_item(self.rule_select)

    async def interaction_check(self, interaction):
        if interaction.guild_id != self.guild_id or not interaction.guild:
            await interaction.response.send_message("This panel belongs to another server.", ephemeral=True)
            return False
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("Only the staff member who opened this Automod panel can use it.", ephemeral=True)
            return False
        allowed = await staff_permission_allowed(
            self.guild_id, interaction.user.id, interaction.guild.owner_id,
            {r.id for r in getattr(interaction.user, "roles", [])}, "automod.configure",
        )
        if not allowed:
            await interaction.response.send_message("Your CUTIE staff profile doesn't allow Automod configuration.", ephemeral=True)
            return False
        return True

    async def select_rule(self, interaction):
        self.selected_rule = self.rule_select.values[0]
        await interaction.response.send_message(
            f"Selected **{RULES[self.selected_rule]}**. Use the Basic or Advanced button below to edit settings.",
            ephemeral=True,
        )

    async def _open_settings_modal(self, interaction, section):
        if not self.selected_rule:
            return await interaction.response.send_message("Choose an Automod rule first.", ephemeral=True)
        try:
            cfg = await get_automod_config(self.guild_id, self.selected_rule)
        except Exception:
            log.exception("Automod settings load failed for guild=%s rule=%s", self.guild_id, self.selected_rule)
            return await interaction.response.send_message(
                "Automod settings couldn't be loaded. Check host/database logs; no settings were changed.",
                ephemeral=True,
            )
        await interaction.response.send_modal(AutomodConfigModal(self, self.selected_rule, cfg, section))

    @discord.ui.button(label="Basic Settings", style=discord.ButtonStyle.primary, row=1)
    async def basic_settings(self, interaction, button):
        await self._open_settings_modal(interaction, "basic")

    @discord.ui.button(label="Advanced Settings", style=discord.ButtonStyle.secondary, row=1)
    async def advanced_settings(self, interaction, button):
        await self._open_settings_modal(interaction, "advanced")
