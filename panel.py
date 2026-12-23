import asyncio
import logging
import discord
from pathlib import Path

from database import get_settings, save_settings
from welcome import build_welcome, format_message
from config import ALLOWED_IMAGE_EXTENSIONS, IMAGE_DIR, MAX_IMAGE_BYTES


def status(value):
    return "🟢 **ON**" if value else "⚪ **OFF**"

def cute_success(title, description, color=0xECA9D2, theme="✨  ♡  ✦  ♡  ✨"):
    e=discord.Embed(
        title=f"🎀 {title}",
        description=f"{theme}\n\n{description}\n\n╰┈➤ **Done with love by CUTIE** 💗",
        color=discord.Color(color),
    )
    e.set_footer(text="CUTIE • Sweet little updates 🌸")
    return e


def cute_loading(title, color=0xECA9D2, theme="🌸  →  ✨  →  💗"):
    e=discord.Embed(
        title=f"⏳ {title}",
        description=f"{theme}\n\nA tiny moment… CUTIE is working on it ♡",
        color=discord.Color(color),
    )
    e.set_footer(text="CUTIE • Please wait a little 🌷")
    return e


async def send_success(interaction, title, description, color=0xECA9D2, theme="✨  ♡  ✦  ♡  ✨"):
    await interaction.response.send_message(
        embed=cute_loading("Saving your cute changes…",color,theme),
        ephemeral=True,
    )
    await asyncio.sleep(0.35)
    await interaction.edit_original_response(
        embed=cute_loading("✨ Almost ready…",color,"🌸  →  💫  →  🎀")
    )
    await asyncio.sleep(0.35)
    await interaction.edit_original_response(embed=cute_success(title,description,color,theme))


async def send_followup_success(interaction, title, description, color=0xECA9D2, theme="✨  ♡  ✦  ♡  ✨"):
    msg=await interaction.followup.send(
        embed=cute_loading("Finishing up…",color,theme),
        ephemeral=True,
        wait=True,
    )
    await asyncio.sleep(0.35)
    await msg.edit(embed=cute_loading("✨ Almost ready…",color,"🌸  →  💫  →  🎀"))
    await asyncio.sleep(0.35)
    await msg.edit(embed=cute_success(title,description,color,theme))


def home_embed(guild, settings):
    e=discord.Embed(title="🎀 CUTIE • Control Center",
        description="Your server’s little welcome & goodbye corner 🌷\nChoose a setup below and make every moment feel special ✨",
        color=discord.Color(0xECA9D2))
    e.add_field(name="🌷 Welcome",value=f"{status(settings['enabled'])}  •  {guild.get_channel(settings['channel_id']).mention if settings['channel_id'] and guild.get_channel(settings['channel_id']) else 'Channel not set'}",inline=False)
    e.add_field(name="👋 Goodbye",value=f"{status(settings['goodbye_enabled'])}  •  {guild.get_channel(settings['goodbye_channel_id']).mention if settings['goodbye_channel_id'] and guild.get_channel(settings['goodbye_channel_id']) else 'Channel not set'}",inline=False)
    e.add_field(name="🖼️ Banner",value="🩷 Custom image added" if settings.get("image_path") else "🤍 Member avatar card",inline=False)
    member_roles = [x for x in str(settings.get("auto_member_role_ids") or "").split(",") if x]
    bot_roles = [x for x in str(settings.get("auto_bot_role_ids") or "").split(",") if x]
    e.add_field(name="👥 Member Auto Role",value=f"{status(settings.get('auto_member_enabled', 0))} • {len(member_roles)} role(s) selected",inline=False)
    e.add_field(name="🤖 Bot Auto Role",value=f"{status(settings.get('auto_bot_enabled', 0))} • {len(bot_roles)} role(s) selected",inline=False)
    e.set_footer(text="Private admin controls • CUTIE ♡")
    return e


def configured_auto_roles(guild, settings, kind):
    """Return only roles that still exist and are assignable by CUTIE."""
    role_key = "auto_member_role_ids" if kind == "member" else "auto_bot_role_ids"
    raw_ids = str(settings.get(role_key) or "").split(",")
    me = guild.me if guild else None
    roles = []
    invalid_count = 0
    for raw_id in raw_ids:
        raw_id = raw_id.strip()
        if not raw_id:
            continue
        role = guild.get_role(int(raw_id)) if raw_id.isdigit() else None
        if role is None or role.is_default() or role.managed or me is None or role >= me.top_role:
            invalid_count += 1
            continue
        roles.append(role)
    return roles, invalid_count


def section_embed(guild, settings, section):
    colors={"welcome":0xF4A7C7,"goodbye":0xB9A7F4,"banner":0xA7D8F4,"auto_member":0xBFE8D0,"auto_bot":0xB8E3F5}
    titles={"welcome":"🌷 Welcome Setup","goodbye":"👋 Goodbye Studio","banner":"🖼️ Banner Studio","auto_member":"👥 Member Roles Studio","auto_bot":"🤖 Bot Role Studio"}
    e=discord.Embed(title=f"🎀 CUTIE • {titles[section]}",
        description="A cozy little setup space for your server 🌸\nChanges save automatically, so just pick a setting and make CUTIE yours! 💗",
        color=discord.Color(colors[section]))
    if section=="welcome":
        ch=guild.get_channel(settings["channel_id"]) if settings["channel_id"] else None
        e.add_field(name="🌷 Welcome messages",value=f"{status(settings['enabled'])}  •  {ch.mention if ch else 'Choose your welcome channel'}",inline=False)
        e.add_field(name="💌 Your welcome card",value=f"**{discord.utils.escape_markdown(settings.get('title') or 'Welcome!')}**\n{discord.utils.escape_markdown((settings.get('message') or '')[:250])}",inline=False)
        e.add_field(name="🎨 Card color",value=f"Current: `#{settings.get('color',0xF4A7C7):06X}`\nUse `/hex set` to open the private cute color palette 💗",inline=False)
    elif section=="goodbye":
        ch=guild.get_channel(settings["goodbye_channel_id"]) if settings["goodbye_channel_id"] else None
        e.add_field(name="🌙 Goodbye status",value=f"{status(settings['goodbye_enabled'])}  •  {ch.mention if ch else 'Choose a channel'}",inline=False)
        e.add_field(name="💌 Goodbye message",value=f"**{discord.utils.escape_markdown(settings.get('goodbye_title') or 'A member said goodbye')}**\n{discord.utils.escape_markdown((settings.get('goodbye_message') or '')[:250])}",inline=False)
        e.add_field(name="🎨 Card color",value=f"Current: `#{settings.get('goodbye_color',settings.get('color',0xF4A7C7)):06X}`\nUse `/hex set` to open the private cute color palette 💗",inline=False)
        e.add_field(name="🏷️ Goodbye tags",value="`{user}` `{mention}` `{username}` `{display_name}` `{member}` `{member_id}`\n`{server}` `{server_name}` `{count}` `{member_count}`\n`{joined_at}` `{created_at}` `{account_created}` `{server_created}`",inline=False)
    elif section=="banner":
        e.add_field(name="🖼️ Card image",value="🩷 Custom banner uploaded" if settings.get("image_path") else "🤍 No banner yet — member avatar is shown",inline=False)
        e.add_field(name="📤 Upload",value="Tap **Upload banner** and choose an image directly from your phone or files (PNG, JPG, JPEG, WEBP or GIF; max 8 MB). It saves automatically 💗",inline=False)
        e.add_field(name="🧹 Remove",value="Tap **Remove banner** to return to the avatar-only card.",inline=False)
    elif section in ("auto_member", "auto_bot"):
        key = "auto_member_role_ids" if section == "auto_member" else "auto_bot_role_ids"
        enabled_key = "auto_member_enabled" if section == "auto_member" else "auto_bot_enabled"
        kind = "member" if section == "auto_member" else "bot"
        roles, invalid_count = configured_auto_roles(guild, settings, kind)
        label = "Member" if kind == "member" else "Bot"
        e.add_field(name=f"✨ {label} Auto Role", value=f"{status(settings.get(enabled_key, 0))} • {len(roles)} valid role(s) configured", inline=False)
        e.add_field(name="🏷️ Selected roles", value="\n".join(r.mention for r in roles)[:1000] or "No valid roles selected yet — use Select Roles below.", inline=False)
        if invalid_count:
            e.add_field(name="⚠️ Roles needing attention", value=f"{invalid_count} saved role(s) are missing or no longer assignable. Re-select roles to update the list.", inline=False)
        e.add_field(name="⚙️ How it works", value=f"New {'human members' if kind == 'member' else 'bot accounts'} joining this server will receive the selected roles automatically. CUTIE needs **Manage Roles**, and its top role must be above the selected roles.", inline=False)
    e.set_footer(text="Made with love for your community • CUTIE ♡")
    return e


class MessageModal(discord.ui.Modal):
    def __init__(self, guild_id, current, section):
        super().__init__(title="💌 Edit welcome message" if section=="welcome" else "🌙 Edit goodbye message")
        self.guild_id=guild_id; self.section=section
        key="title" if section=="welcome" else "goodbye_title"
        msg="message" if section=="welcome" else "goodbye_message"
        foot="footer" if section=="welcome" else "goodbye_footer"
        self.title_input=discord.ui.TextInput(label="Card title",max_length=256,default=current.get(key,""))
        self.message_input=discord.ui.TextInput(label="Message • use {tags}",style=discord.TextStyle.paragraph,max_length=1000,default=current.get(msg,""),placeholder="A little message to make every new member feel at home 🌷")
        self.footer_input=discord.ui.TextInput(label="Footer (optional)",max_length=200,required=False,default=current.get(foot,""))
        self.add_item(self.title_input); self.add_item(self.message_input); self.add_item(self.footer_input)
        self.keys=(key,msg,foot)
    async def on_submit(self, interaction):
        s=await get_settings(self.guild_id)
        for k,v in zip(self.keys,(self.title_input.value,self.message_input.value,self.footer_input.value)):
            s[k]=str(v).strip()
        await save_settings(self.guild_id,s)
        await send_success(interaction,"Message Saved!","Your lovely card text is updated and ready 🌷",0xF4A7C7,"🌷  ✧  💌  ✧  🌷")


class ColorModal(discord.ui.Modal,title="🎨 Card color"):
    hex_color=discord.ui.TextInput(label="HEX color (example: #F4A7C7)",max_length=7,min_length=6)
    def __init__(self,guild_id,current,section="welcome"):
        super().__init__(); self.guild_id=guild_id; self.key="goodbye_color" if section=="goodbye" else "color"; self.hex_color.default=f"#{current.get(self.key,current['color']):06X}"
    async def on_submit(self,interaction):
        raw=str(self.hex_color.value).strip().lstrip("#")
        try:
            if len(raw)!=6 or any(c not in "0123456789abcdefABCDEF" for c in raw): raise ValueError
            color=int(raw,16)
        except ValueError:
            return await interaction.response.send_message("Use a valid HEX color, e.g. #F4A7C7 🎨",ephemeral=True)
        s=await get_settings(self.guild_id); s[self.key]=color; await save_settings(self.guild_id,s)
        # Do not replace the ephemeral palette message with a full setup panel.
        # On mobile that creates a second panel and can make the controls look truncated.
        # Keep the original setup panel untouched and confirm the HEX save privately.
        label="Welcome" if self.key=="color" else "Goodbye"
        await send_success(interaction,f"{label} Color Updated!",f"Your new pastel shade is saved: **#{color:06X}** 🎨\nOpen /setup → {label} Setup → Refresh to preview it.",0xCDB7F6,"🎨  ◌  🩷  ◌  💜")


class BasePanel(discord.ui.View):
    def __init__(self,guild_id,section):
        super().__init__(timeout=600); self.guild_id=guild_id; self.section=section
    async def interaction_check(self,i):
        if i.guild_id!=self.guild_id or not i.user.guild_permissions.manage_guild:
            await i.response.send_message("Manage Server permission is needed for these controls 💗",ephemeral=True); return False
        return True
    @discord.ui.button(label="Home",emoji="🏠",style=discord.ButtonStyle.secondary,row=4)
    async def back(self,i,b):
        s=await get_settings(self.guild_id); await i.response.edit_message(embed=home_embed(i.guild,s),view=HomePanel(self.guild_id))
    @discord.ui.button(label="Refresh",emoji="🔄",style=discord.ButtonStyle.secondary,row=4)
    async def refresh(self,i,b):
        b.disabled=True
        b.label="Refreshing..."
        loading=discord.Embed(
            title="💗 Just a little refresh...",
            description="🔄  Loading the latest settings\n🌸  Please wait a moment!",
            color=discord.Color(0xECA9D2),
        )
        await i.response.edit_message(embed=loading,view=self)
        try:
            s=await get_settings(self.guild_id)
            # Re-enable the button BEFORE sending the refreshed view to Discord.
            # Otherwise Discord receives a view where Refresh is still disabled.
            b.disabled=False
            b.label="Refresh"
            await i.message.edit(embed=section_embed(i.guild,s,self.section),view=self)
            await i.followup.send("✨ Refreshed successfully! Your CUTIE panel is all fresh and ready 💗",ephemeral=True)
        except Exception:
            # Restore the button and show a clear error instead of leaving
            # users staring at a permanent loading panel.
            b.disabled=False
            b.label="Refresh"
            error_embed=discord.Embed(
                title="🌷 Refresh could not finish",
                description="Please try Refresh again in a moment. Your saved settings were not changed by this action 💗",
                color=discord.Color(0xF4A6A6),
            )
            try:
                await i.message.edit(embed=error_embed,view=self)
            except discord.HTTPException:
                # The original interaction/message may have expired or become
                # inaccessible; keep the callback from crashing noisily.
                pass


class ColorStudioPanel(discord.ui.View):
    def __init__(self,guild_id):
        super().__init__(timeout=300); self.guild_id=guild_id; self.section="welcome"
        self.add_item(ColorTargetSelect())

    async def set_preset(self,i,color,name):
        s=await get_settings(self.guild_id); key="goodbye_color" if self.section=="goodbye" else "color"
        s[key]=color; await save_settings(self.guild_id,s)
        label="Goodbye" if self.section=="goodbye" else "Welcome"
        await send_success(i,f"{name} Color Applied!",f"Your **{label}** card is now shade #{color:06X} 🎨\nOpen /setup → {label} Setup → Refresh to see it.",0xCDB7F6,"🎨  ◌  🩷  ◌  💜")

    @discord.ui.button(label="Rose",emoji="🌹",style=discord.ButtonStyle.secondary,row=0)
    async def rose(self,i,b): await self.set_preset(i,0xF7B7D2,"Rose")
    @discord.ui.button(label="Lilac",emoji="🦋",style=discord.ButtonStyle.secondary,row=0)
    async def lilac(self,i,b): await self.set_preset(i,0xCDB7F6,"Lilac")
    @discord.ui.button(label="Peach",emoji="🍑",style=discord.ButtonStyle.secondary,row=0)
    async def peach(self,i,b): await self.set_preset(i,0xFFD2B8,"Peach")
    @discord.ui.button(label="Mint",emoji="🐸",style=discord.ButtonStyle.secondary,row=0)
    async def mint(self,i,b): await self.set_preset(i,0xBFE8D0,"Mint")
    @discord.ui.button(label="Sky",emoji="🐦",style=discord.ButtonStyle.secondary,row=1)
    async def sky(self,i,b): await self.set_preset(i,0xB8E3F5,"Sky")
    @discord.ui.button(label="Vanilla",emoji="🐰",style=discord.ButtonStyle.secondary,row=1)
    async def vanilla(self,i,b): await self.set_preset(i,0xF5E6CC,"Vanilla")
    @discord.ui.button(label="Lavender",emoji="💜",style=discord.ButtonStyle.secondary,row=1)
    async def lavender(self,i,b): await self.set_preset(i,0xDCC6F2,"Lavender")
    @discord.ui.button(label="Butter",emoji="🧈",style=discord.ButtonStyle.secondary,row=1)
    async def butter(self,i,b): await self.set_preset(i,0xF9E7A8,"Butter")
    @discord.ui.button(label="Aqua",emoji="🐬",style=discord.ButtonStyle.secondary,row=2)
    async def aqua(self,i,b): await self.set_preset(i,0xB7E7E8,"Aqua")
    @discord.ui.button(label="Cherry",emoji="🍒",style=discord.ButtonStyle.secondary,row=2)
    async def cherry(self,i,b): await self.set_preset(i,0xF4A6A6,"Cherry")
    @discord.ui.button(label="Sakura",emoji="🌸",style=discord.ButtonStyle.secondary,row=2)
    async def sakura(self,i,b): await self.set_preset(i,0xF8C8DC,"Sakura")
    @discord.ui.button(label="Cloud",emoji="☁️",style=discord.ButtonStyle.secondary,row=2)
    async def cloud(self,i,b): await self.set_preset(i,0xDCE6F2,"Cloud")
    @discord.ui.button(label="Custom HEX",emoji="🖌️",style=discord.ButtonStyle.primary,row=4)
    async def custom(self,i,b): await i.response.send_modal(ColorModal(self.guild_id,await get_settings(self.guild_id),self.section))


class ColorTargetSelect(discord.ui.Select):
    def __init__(self):
        super().__init__(placeholder="🎨 Select what you want to recolor",min_values=1,max_values=1,row=3,
            options=[
                discord.SelectOption(label="Welcome card",value="welcome",emoji="🌷",description="Set the welcome embed/card accent color"),
                discord.SelectOption(label="Goodbye card",value="goodbye",emoji="👋",description="Set the goodbye embed/card accent color"),
            ])
    async def callback(self,i):
        view=self.view
        view.section=self.values[0]
        name="Welcome" if view.section=="welcome" else "Goodbye"
        await i.response.send_message(f"Color Studio target set to **{name} card** 🎨",ephemeral=True)

class WelcomePanel(BasePanel):
    def __init__(self,guild_id): super().__init__(guild_id,"welcome")
    @discord.ui.button(label="Welcome",emoji="🌷",style=discord.ButtonStyle.success,row=0)
    async def toggle(self,i,b):
        s=await get_settings(self.guild_id); s["enabled"]=0 if s["enabled"] else 1; await save_settings(self.guild_id,s)
        await i.response.edit_message(embed=section_embed(i.guild,await get_settings(self.guild_id),"welcome"),view=self)
    @discord.ui.button(label="Channel",emoji="📍",style=discord.ButtonStyle.primary,row=0)
    async def channel(self,i,b): await i.response.send_message("Choose the channel for welcome messages 🌷",view=ChannelPicker(self.guild_id,"welcome"),ephemeral=True)
    @discord.ui.button(label="Edit Text",emoji="💌",style=discord.ButtonStyle.secondary,row=1)
    async def message(self,i,b): await i.response.send_modal(MessageModal(self.guild_id,await get_settings(self.guild_id),"welcome"))
    @discord.ui.button(label="Test",emoji="💗",style=discord.ButtonStyle.primary,row=2)
    async def test(self,i,b):
        if i.guild is None:
            return await i.response.send_message("This preview can only be used inside a server 🌷",ephemeral=True)
        s=await get_settings(self.guild_id)
        ch=i.guild.get_channel(s["channel_id"]) if s["channel_id"] else None
        if not isinstance(ch,discord.TextChannel):
            return await i.response.send_message("Choose a welcome channel first 🌷",ephemeral=True)
        member=i.user if isinstance(i.user,discord.Member) else i.guild.get_member(i.user.id)
        if member is None:
            try:
                member=await i.guild.fetch_member(i.user.id)
            except discord.HTTPException:
                return await i.response.send_message("CUTIE couldn't fetch your server member profile. Please try again 🌷",ephemeral=True)
        await i.response.defer(ephemeral=True,thinking=True)
        image_file=None
        try:
            embed,image_file,_=await build_welcome(member)
            await ch.send(embed=embed,file=image_file,allowed_mentions=discord.AllowedMentions(users=True,roles=False,everyone=False))
        except discord.HTTPException:
            logging.getLogger("cutie.panel").exception("Welcome test card send failed: guild=%s channel=%s",i.guild_id,ch.id)
            return await i.followup.send("CUTIE couldn't send the welcome test card. Check View Channel, Send Messages, Embed Links and Attach Files permissions 💗",ephemeral=True)
        except Exception:
            logging.getLogger("cutie.panel").exception("Welcome test preview failed for guild %s",i.guild_id)
            return await i.followup.send("Welcome preview failed unexpectedly. Please check the host console and try again 💗",ephemeral=True)
        finally:
            if image_file:
                image_file.close()
        await send_followup_success(i,"Welcome Preview Sent!","Your test welcome card has landed in the selected channel 🌷",0xF4A7C7,"🌷  ✧  💌  ✧  🌷")


class GoodbyePanel(BasePanel):
    def __init__(self,guild_id): super().__init__(guild_id,"goodbye")
    @discord.ui.button(label="Goodbye",emoji="👋",style=discord.ButtonStyle.success,row=0)
    async def toggle(self,i,b):
        s=await get_settings(self.guild_id); s["goodbye_enabled"]=0 if s["goodbye_enabled"] else 1
        if s["goodbye_enabled"] and not s["goodbye_channel_id"]: s["goodbye_channel_id"]=s["channel_id"]
        await save_settings(self.guild_id,s); await i.response.edit_message(embed=section_embed(i.guild,await get_settings(self.guild_id),"goodbye"),view=self)
    @discord.ui.button(label="Channel",emoji="📨",style=discord.ButtonStyle.primary,row=0)
    async def channel(self,i,b): await i.response.send_message("Choose where goodbye messages should appear 💌",view=ChannelPicker(self.guild_id,"goodbye"),ephemeral=True)
    @discord.ui.button(label="Edit Text",emoji="💌",style=discord.ButtonStyle.secondary,row=1)
    async def message(self,i,b): await i.response.send_modal(MessageModal(self.guild_id,await get_settings(self.guild_id),"goodbye"))
    @discord.ui.button(label="Test",emoji="💗",style=discord.ButtonStyle.primary,row=2)
    async def test(self,i,b):
        if i.guild is None:
            return await i.response.send_message("This preview can only be used inside a server 🌷",ephemeral=True)
        s=await get_settings(self.guild_id)
        channel_id=s.get("goodbye_channel_id") or s.get("channel_id")
        ch=i.guild.get_channel(channel_id) if channel_id else None
        if not isinstance(ch,discord.TextChannel):
            return await i.response.send_message("Choose a goodbye channel first 💌",ephemeral=True)
        member=i.user if isinstance(i.user,discord.Member) else i.guild.get_member(i.user.id)
        if member is None:
            try:
                member=await i.guild.fetch_member(i.user.id)
            except discord.HTTPException:
                return await i.response.send_message("CUTIE couldn't fetch your server member profile. Please try again 🌷",ephemeral=True)
        e=discord.Embed(
            title=s.get("goodbye_title") or "A member said goodbye 👋",
            description=format_message(s.get("goodbye_message") or "We will miss you, {user}! Take care 💗",member),
            color=discord.Color(s.get("goodbye_color",s["color"])),
        )
        e.set_thumbnail(url=member.display_avatar.url)
        if s.get("goodbye_footer"):
            e.set_footer(text=format_message(s["goodbye_footer"],member))
        await i.response.defer(ephemeral=True,thinking=True)
        try:
            await ch.send(embed=e,allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            logging.getLogger("cutie.panel").exception("Goodbye test card send failed: guild=%s channel=%s",i.guild_id,ch.id)
            return await i.followup.send("CUTIE couldn't send the goodbye test card. Check View Channel, Send Messages and Embed Links permissions 💗",ephemeral=True)
        except Exception:
            logging.getLogger("cutie.panel").exception("Goodbye test preview failed for guild %s",i.guild_id)
            return await i.followup.send("Goodbye preview failed unexpectedly. Please check the host console and try again 💗",ephemeral=True)
        await send_followup_success(i,"Goodbye Preview Sent!","Your test goodbye card has arrived in the selected channel 🌙",0xB9A7F4,"🌙  ✧  👋  ✧  🌙")


class BannerUploadModal(discord.ui.Modal, title="🖼️ Upload your banner"):
    def __init__(self, guild_id, user_id):
        super().__init__(timeout=120)
        self.guild_id = guild_id
        self.user_id = user_id
        self.image_upload = discord.ui.FileUpload(required=True, min_values=1, max_values=1)
        self.add_item(discord.ui.Label(
            text="Choose your banner image",
            description="Select one image from your phone or files. PNG, JPG, JPEG, WEBP or GIF • max 8 MB.",
            component=self.image_upload,
        ))

    async def on_submit(self, interaction):
        if interaction.guild_id != self.guild_id or interaction.user.id != self.user_id:
            return await interaction.response.send_message("This upload panel belongs to another user or server 💗", ephemeral=True)
        if not interaction.user.guild_permissions.manage_guild:
            return await interaction.response.send_message("Manage Server permission is needed to upload a banner 💗", ephemeral=True)
        files = self.image_upload.values
        if not files:
            return await interaction.response.send_message("Please choose an image first 🖼️", ephemeral=True)
        attachment = files[0]
        extension = "." + attachment.filename.rsplit(".", 1)[-1].lower() if "." in attachment.filename else ""
        if extension not in ALLOWED_IMAGE_EXTENSIONS or not (attachment.content_type or "").startswith("image/"):
            return await interaction.response.send_message("Please choose a PNG, JPG, JPEG, WEBP or GIF image 🖼️", ephemeral=True)
        if attachment.size > MAX_IMAGE_BYTES:
            return await interaction.response.send_message("Your banner must be 8 MB or smaller 💗", ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            IMAGE_DIR.mkdir(parents=True, exist_ok=True)
            path = IMAGE_DIR / f"{self.guild_id}{extension}"
            await attachment.save(path)
            settings = await get_settings(self.guild_id)
            settings["image_path"] = str(path)
            await save_settings(self.guild_id, settings)
            await send_followup_success(interaction,"Banner Uploaded!","Your new banner is safely saved 🖼️\nOpen /setup → Banner Studio → Refresh to preview it.",0xA7D8F4,"🖼️  ◌  🎀  ◌  ✨")
        except Exception:
            import logging
            logging.getLogger("cutie").exception("Banner modal upload failed for guild %s", self.guild_id)
            await interaction.followup.send("Could not save your banner. Check host storage/logs and try again 💗", ephemeral=True)


class BannerPanel(BasePanel):
    def __init__(self,guild_id): super().__init__(guild_id,"banner")
    @discord.ui.button(label="Upload",emoji="📤",style=discord.ButtonStyle.primary,row=0)
    async def upload(self,i,b):
        await i.response.send_modal(BannerUploadModal(i.guild_id, i.user.id))
    @discord.ui.button(label="Remove",emoji="🧹",style=discord.ButtonStyle.secondary,row=0)
    async def remove(self,i,b):
        s=await get_settings(self.guild_id); path=s.get("image_path")
        if path:
            try: Path(path).unlink(missing_ok=True)
            except OSError: return await i.response.send_message("Couldn't remove image from host storage. Check host logs.",ephemeral=True)
        s["image_path"]=None; await save_settings(self.guild_id,s)
        await i.response.edit_message(embed=section_embed(i.guild,await get_settings(self.guild_id),"banner"),view=self)
        await send_followup_success(i,"Banner Removed!","Your avatar-style card is restored 🌷",0xA7D8F4,"🧹  ◌  🖼️  ◌  🌷")


class AutoRoleSelect(discord.ui.RoleSelect):
    def __init__(self, kind):
        super().__init__(placeholder="🏷️ Select auto roles (up to 25)", min_values=0, max_values=25, row=0)
        self.kind = kind
    async def callback(self, i):
        key = "auto_member_role_ids" if self.kind == "member" else "auto_bot_role_ids"
        settings = await get_settings(i.guild_id)
        selected = [r for r in self.values if not r.is_default() and not r.managed]
        me = i.guild.me if i.guild else None
        if me is None or not me.guild_permissions.manage_roles:
            return await i.response.send_message("CUTIE needs Manage Roles permission to configure Auto Role 💗", ephemeral=True)
        if any(r >= me.top_role for r in selected):
            return await i.response.send_message("Move CUTIE’s bot role above every selected role, then select them again 🌷", ephemeral=True)
        settings[key] = ",".join(str(r.id) for r in selected)
        enabled_key = "auto_member_enabled" if self.kind == "member" else "auto_bot_enabled"
        if not selected:
            settings[enabled_key] = 0
        await save_settings(i.guild_id, settings)
        label = "Member" if self.kind == "member" else "Bot"
        result = ("Role list cleared and Auto Role switched off." if not selected
                  else f"{len(selected)} role(s) will be assigned to new {'members' if self.kind == 'member' else 'bots'} 💗")
        # Refresh the studio itself so its role count/status never stays stale.
        await i.response.edit_message(embed=section_embed(i.guild, await get_settings(i.guild_id), self.view.section), view=self.view)
        await send_followup_success(i, f"{label} Auto Roles Saved!", result, 0xBFE8D0, "🏷️  ◌  🌷  ◌  💚")


class AutoRolePanel(BasePanel):
    def __init__(self, guild_id, kind):
        section = "auto_member" if kind == "member" else "auto_bot"
        super().__init__(guild_id, section)
        self.kind = kind
        self.add_item(AutoRoleSelect(kind))
    @discord.ui.button(label="Enable / Disable", emoji="⚙️", style=discord.ButtonStyle.success, row=1)
    async def toggle(self, i, b):
        settings = await get_settings(self.guild_id)
        key = "auto_member_enabled" if self.kind == "member" else "auto_bot_enabled"
        role_key = "auto_member_role_ids" if self.kind == "member" else "auto_bot_role_ids"
        roles, invalid_count = configured_auto_roles(i.guild, settings, self.kind)
        if not i.guild.me or not i.guild.me.guild_permissions.manage_roles:
            return await i.response.send_message("CUTIE needs Manage Roles permission before Auto Role can be enabled 💗", ephemeral=True)
        if not roles:
            settings[key] = 0
            settings[role_key] = ""
            await save_settings(self.guild_id, settings)
            return await i.response.send_message("No valid assignable roles remain. Please select roles again, then enable Auto Role 🌷", ephemeral=True)
        # Discard stale role IDs before toggling so the saved status matches what can actually be assigned.
        settings[role_key] = ",".join(str(role.id) for role in roles)
        settings[key] = 0 if settings.get(key) else 1
        await save_settings(self.guild_id, settings)
        await i.response.edit_message(embed=section_embed(i.guild, await get_settings(self.guild_id), self.section), view=self)
    @discord.ui.button(label="Clear Roles", emoji="🧹", style=discord.ButtonStyle.secondary, row=1)
    async def clear_roles(self, i, b):
        settings = await get_settings(self.guild_id)
        key = "auto_member_role_ids" if self.kind == "member" else "auto_bot_role_ids"
        enabled_key = "auto_member_enabled" if self.kind == "member" else "auto_bot_enabled"
        settings[key] = ""; settings[enabled_key] = 0
        await save_settings(self.guild_id, settings)
        await i.response.edit_message(embed=section_embed(i.guild, await get_settings(self.guild_id), self.section), view=self)
        await send_followup_success(i, "Auto Roles Cleared", "Role list cleared and feature switched off 💗", 0xF4A6A6, "🧹  ◌  🌷  ◌  ✨")


class HomePanel(discord.ui.View):
    def __init__(self,guild_id): super().__init__(timeout=600); self.guild_id=guild_id
    async def interaction_check(self,i):
        if i.guild_id!=self.guild_id or not i.user.guild_permissions.manage_guild:
            await i.response.send_message("Manage Server permission is needed 💗",ephemeral=True); return False
        return True
    @discord.ui.button(label="Welcome",emoji="🌷",style=discord.ButtonStyle.primary,row=0)
    async def welcome(self,i,b): await i.response.edit_message(embed=section_embed(i.guild,await get_settings(self.guild_id),"welcome"),view=WelcomePanel(self.guild_id))
    @discord.ui.button(label="Goodbye",emoji="👋",style=discord.ButtonStyle.secondary,row=1)
    async def goodbye(self,i,b): await i.response.edit_message(embed=section_embed(i.guild,await get_settings(self.guild_id),"goodbye"),view=GoodbyePanel(self.guild_id))
    @discord.ui.button(label="Banner",emoji="🖼️",style=discord.ButtonStyle.secondary,row=2)
    async def banner(self,i,b): await i.response.edit_message(embed=section_embed(i.guild,await get_settings(self.guild_id),"banner"),view=BannerPanel(self.guild_id))
    @discord.ui.button(label="Member Roles Studio",emoji="👥",style=discord.ButtonStyle.primary,row=3)
    async def member_auto_roles(self,i,b): await i.response.edit_message(embed=section_embed(i.guild,await get_settings(self.guild_id),"auto_member"),view=AutoRolePanel(self.guild_id,"member"))
    @discord.ui.button(label="Bot Role Studio",emoji="🤖",style=discord.ButtonStyle.secondary,row=3)
    async def bot_auto_roles(self,i,b): await i.response.edit_message(embed=section_embed(i.guild,await get_settings(self.guild_id),"auto_bot"),view=AutoRolePanel(self.guild_id,"bot"))
    @discord.ui.button(label="Refresh",emoji="🔄",style=discord.ButtonStyle.secondary,row=4)
    async def refresh(self,i,b):
        b.disabled=True
        b.label="Refreshing..."
        loading=discord.Embed(
            title="💗 Just a little refresh...",
            description="🔄  Loading the latest settings\n🌸  Please wait a moment!",
            color=discord.Color(0xECA9D2),
        )
        await i.response.edit_message(embed=loading,view=self)
        try:
            s=await get_settings(self.guild_id)
            # Re-enable the button BEFORE sending the refreshed view to Discord.
            # Otherwise Discord receives a view where Refresh is still disabled.
            b.disabled=False
            b.label="Refresh"
            await i.message.edit(embed=home_embed(i.guild,s),view=self)
            await i.followup.send("✨ Refreshed successfully! Your CUTIE panel is all fresh and ready 💗",ephemeral=True)
        except discord.NotFound:
            # Ephemeral setup panels can become unavailable if their message is
            # deleted/expired. Do not let the View callback crash noisily.
            b.disabled=False
            b.label="Refresh"
            try:
                await i.followup.send(
                    "This setup panel message is no longer available. Please run /setup again to open a fresh panel 💗",
                    ephemeral=True,
                )
            except discord.HTTPException:
                pass
        except discord.HTTPException:
            # Keep the callback quiet and explain the transient Discord API issue.
            b.disabled=False
            b.label="Refresh"
            try:
                await i.followup.send(
                    "Discord couldn't refresh this panel right now. Please run /setup again or retry in a moment 💗",
                    ephemeral=True,
                )
            except discord.HTTPException:
                pass
        except Exception:
            b.disabled=False
            b.label="Refresh"
            logging.getLogger("cutie.panel").exception("Home panel refresh failed for guild %s", self.guild_id)
            try:
                await i.followup.send("Refresh failed unexpectedly. Please run /setup again; your saved settings are unchanged 💗", ephemeral=True)
            except discord.HTTPException:
                pass


class ChannelPicker(discord.ui.View):
    def __init__(self,guild_id,target):
        super().__init__(timeout=120); self.guild_id=guild_id; self.target=target; self.add_item(ChannelSelect(guild_id,target))


class ChannelSelect(discord.ui.ChannelSelect):
    def __init__(self,guild_id,target):
        super().__init__(channel_types=[discord.ChannelType.text],placeholder="Choose a text channel 🌷")
        self.guild_id=guild_id; self.target=target
    async def callback(self,i):
        if i.guild_id!=self.guild_id or not i.user.guild_permissions.manage_guild:
            return await i.response.send_message("Manage Server permission is required 💗",ephemeral=True)
        s=await get_settings(self.guild_id); ch=self.values[0]
        if self.target=="goodbye": s["goodbye_channel_id"]=ch.id; label="Goodbye"
        else:
            s["channel_id"]=ch.id; label="Welcome"
            if not s["goodbye_channel_id"]: s["goodbye_channel_id"]=ch.id
        await save_settings(self.guild_id,s); await send_success(i,f"{label} Channel Set!",f"Messages will use {ch.mention} from now on 📍",0xBFE8D0,"📍  ◌  🌷  ◌  💚")
