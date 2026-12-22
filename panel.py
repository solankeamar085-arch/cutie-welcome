import discord
from pathlib import Path

from database import get_settings, save_settings
from welcome import build_welcome, format_message
from uploads import request_banner_upload


def status(value):
    return "🟢 **ON**" if value else "⚪ **OFF**"


def home_embed(guild, settings):
    e=discord.Embed(title="🎀 CUTIE • Control Center",
        description="A little setup magic for your server ✨\nChoose a section below to manage it separately.",
        color=discord.Color(0xECA9D2))
    e.add_field(name="🌷 Welcome",value=f"{status(settings['enabled'])}  •  {guild.get_channel(settings['channel_id']).mention if settings['channel_id'] and guild.get_channel(settings['channel_id']) else 'Channel not set'}",inline=False)
    e.add_field(name="👋 Goodbye",value=f"{status(settings['goodbye_enabled'])}  •  {guild.get_channel(settings['goodbye_channel_id']).mention if settings['goodbye_channel_id'] and guild.get_channel(settings['goodbye_channel_id']) else 'Channel not set'}",inline=False)
    e.add_field(name="🖼️ Banner",value="🩷 Custom image added" if settings.get("image_path") else "🤍 Member avatar card",inline=False)
    e.set_footer(text="Private admin controls • CUTIE ♡")
    return e


def section_embed(guild, settings, section):
    colors={"welcome":0xF4A7C7,"goodbye":0xB9A7F4,"banner":0xA7D8F4}
    titles={"welcome":"🌷 Welcome Studio","goodbye":"👋 Goodbye Studio","banner":"🖼️ Banner Studio"}
    e=discord.Embed(title=f"🎀 CUTIE • {titles[section]}",
        description="Your settings save automatically 💗\nUse the buttons below to customize this section.",
        color=discord.Color(colors[section]))
    if section=="welcome":
        ch=guild.get_channel(settings["channel_id"]) if settings["channel_id"] else None
        e.add_field(name="✨ Welcome status",value=f"{status(settings['enabled'])}  •  {ch.mention if ch else 'Choose a channel'}",inline=False)
        e.add_field(name="💌 Card preview text",value=f"**{discord.utils.escape_markdown(settings.get('title') or 'Welcome!')}**\n{discord.utils.escape_markdown((settings.get('message') or '')[:250])}",inline=False)
        e.add_field(name="🏷️ Welcome tags",value="`{user}` `{mention}` `{username}` `{display_name}` `{member}`\n`{server}` `{server_name}` `{count}` `{member_count}`\n`{member_id}` `{joined_at}` `{created_at}` `{account_created}` `{server_created}`",inline=False)
    elif section=="goodbye":
        ch=guild.get_channel(settings["goodbye_channel_id"]) if settings["goodbye_channel_id"] else None
        e.add_field(name="🌙 Goodbye status",value=f"{status(settings['goodbye_enabled'])}  •  {ch.mention if ch else 'Choose a channel'}",inline=False)
        e.add_field(name="💌 Goodbye message",value=f"**{discord.utils.escape_markdown(settings.get('goodbye_title') or 'A member said goodbye')}**\n{discord.utils.escape_markdown((settings.get('goodbye_message') or '')[:250])}",inline=False)
        e.add_field(name="🏷️ Goodbye tags",value="`{user}` `{mention}` `{username}` `{display_name}` `{member}` `{member_id}`\n`{server}` `{server_name}` `{count}` `{member_count}`\n`{joined_at}` `{created_at}` `{account_created}` `{server_created}`",inline=False)
    else:
        e.add_field(name="🖼️ Card image",value="🩷 Custom banner uploaded" if settings.get("image_path") else "🤍 No banner yet — member avatar is shown",inline=False)
        e.add_field(name="📤 Upload",value="Tap **Upload banner** below, then send the actual PNG, JPG, JPEG, WEBP or GIF image in this channel (max 8 MB). No URL needed.",inline=False)
        e.add_field(name="🧹 Remove",value="Tap **Remove banner** to return to the avatar-only card.",inline=False)
    e.set_footer(text="Cute, clean & easy • CUTIE ♡")
    return e


class MessageModal(discord.ui.Modal):
    def __init__(self, guild_id, current, section):
        super().__init__(title="💌 Edit welcome message" if section=="welcome" else "🌙 Edit goodbye message")
        self.guild_id=guild_id; self.section=section
        key="title" if section=="welcome" else "goodbye_title"
        msg="message" if section=="welcome" else "goodbye_message"
        foot="footer" if section=="welcome" else "goodbye_footer"
        self.title_input=discord.ui.TextInput(label="Card title",max_length=256,default=current.get(key,""))
        self.message_input=discord.ui.TextInput(label="Message • use {tags}",style=discord.TextStyle.paragraph,max_length=1000,default=current.get(msg,""),placeholder="Hello {user}! Welcome to {server} 🎀")
        self.footer_input=discord.ui.TextInput(label="Footer (optional)",max_length=200,required=False,default=current.get(foot,""))
        self.add_item(self.title_input); self.add_item(self.message_input); self.add_item(self.footer_input)
        self.keys=(key,msg,foot)
    async def on_submit(self, interaction):
        s=await get_settings(self.guild_id)
        for k,v in zip(self.keys,(self.title_input.value,self.message_input.value,self.footer_input.value)):
            s[k]=str(v).strip()
        await save_settings(self.guild_id,s)
        await interaction.response.send_message("Message saved beautifully 💗",ephemeral=True)


class ColorModal(discord.ui.Modal,title="🎨 Card color"):
    hex_color=discord.ui.TextInput(label="HEX color (example: #F4A7C7)",max_length=7,min_length=6)
    def __init__(self,guild_id,current):
        super().__init__(); self.guild_id=guild_id; self.hex_color.default=f"#{current['color']:06X}"
    async def on_submit(self,interaction):
        raw=str(self.hex_color.value).strip().lstrip("#")
        try:
            if len(raw)!=6 or any(c not in "0123456789abcdefABCDEF" for c in raw): raise ValueError
            color=int(raw,16)
        except ValueError:
            return await interaction.response.send_message("Use a valid HEX color, e.g. #F4A7C7 🎨",ephemeral=True)
        s=await get_settings(self.guild_id); s["color"]=color; await save_settings(self.guild_id,s)
        await interaction.response.send_message("Card color saved 🎨",ephemeral=True)


class BasePanel(discord.ui.View):
    def __init__(self,guild_id,section):
        super().__init__(timeout=600); self.guild_id=guild_id; self.section=section
    async def interaction_check(self,i):
        if i.guild_id!=self.guild_id or not i.user.guild_permissions.manage_guild:
            await i.response.send_message("Manage Server permission is needed for these controls 💗",ephemeral=True); return False
        return True
    @discord.ui.button(label="Back to Control Center",emoji="🏠",style=discord.ButtonStyle.secondary,row=4)
    async def back(self,i,b):
        s=await get_settings(self.guild_id); await i.response.edit_message(embed=home_embed(i.guild,s),view=HomePanel(self.guild_id))
    @discord.ui.button(label="Refresh",emoji="🔄",style=discord.ButtonStyle.secondary,row=4)
    async def refresh(self,i,b):
        s=await get_settings(self.guild_id); await i.response.edit_message(embed=section_embed(i.guild,s,self.section),view=self)


class WelcomePanel(BasePanel):
    def __init__(self,guild_id): super().__init__(guild_id,"welcome")
    @discord.ui.button(label="Welcome ON / OFF",emoji="🌷",style=discord.ButtonStyle.success,row=0)
    async def toggle(self,i,b):
        s=await get_settings(self.guild_id); s["enabled"]=0 if s["enabled"] else 1; await save_settings(self.guild_id,s)
        await i.response.edit_message(embed=section_embed(i.guild,await get_settings(self.guild_id),"welcome"),view=self)
    @discord.ui.button(label="Choose channel",emoji="📍",style=discord.ButtonStyle.primary,row=0)
    async def channel(self,i,b): await i.response.send_message("Choose the channel for welcome messages 🌷",view=ChannelPicker(self.guild_id,"welcome"),ephemeral=True)
    @discord.ui.button(label="Edit message",emoji="💌",style=discord.ButtonStyle.secondary,row=1)
    async def message(self,i,b): await i.response.send_modal(MessageModal(self.guild_id,await get_settings(self.guild_id),"welcome"))
    @discord.ui.button(label="Card color",emoji="🎨",style=discord.ButtonStyle.secondary,row=1)
    async def color(self,i,b): await i.response.send_modal(ColorModal(self.guild_id,await get_settings(self.guild_id)))
    @discord.ui.button(label="Test welcome",emoji="💗",style=discord.ButtonStyle.primary,row=2)
    async def test(self,i,b):
        s=await get_settings(self.guild_id); ch=i.guild.get_channel(s["channel_id"]) if s["channel_id"] else None
        if not isinstance(ch,discord.TextChannel): return await i.response.send_message("Choose a welcome channel first 🌷",ephemeral=True)
        await i.response.defer(ephemeral=True,thinking=True); e,f,_=await build_welcome(i.user)
        try: await ch.send(embed=e,file=f,allowed_mentions=discord.AllowedMentions(users=True,roles=False,everyone=False))
        finally:
            if f: f.close()
        await i.followup.send("Test welcome card sent 💗",ephemeral=True)


class GoodbyePanel(BasePanel):
    def __init__(self,guild_id): super().__init__(guild_id,"goodbye")
    @discord.ui.button(label="Goodbye ON / OFF",emoji="👋",style=discord.ButtonStyle.success,row=0)
    async def toggle(self,i,b):
        s=await get_settings(self.guild_id); s["goodbye_enabled"]=0 if s["goodbye_enabled"] else 1
        if s["goodbye_enabled"] and not s["goodbye_channel_id"]: s["goodbye_channel_id"]=s["channel_id"]
        await save_settings(self.guild_id,s); await i.response.edit_message(embed=section_embed(i.guild,await get_settings(self.guild_id),"goodbye"),view=self)
    @discord.ui.button(label="Choose channel",emoji="📨",style=discord.ButtonStyle.primary,row=0)
    async def channel(self,i,b): await i.response.send_message("Choose where goodbye messages should appear 💌",view=ChannelPicker(self.guild_id,"goodbye"),ephemeral=True)
    @discord.ui.button(label="Edit message",emoji="💌",style=discord.ButtonStyle.secondary,row=1)
    async def message(self,i,b): await i.response.send_modal(MessageModal(self.guild_id,await get_settings(self.guild_id),"goodbye"))
    @discord.ui.button(label="Card color",emoji="🎨",style=discord.ButtonStyle.secondary,row=1)
    async def color(self,i,b): await i.response.send_modal(ColorModal(self.guild_id,await get_settings(self.guild_id)))


class BannerPanel(BasePanel):
    def __init__(self,guild_id): super().__init__(guild_id,"banner")
    @discord.ui.button(label="Upload banner",emoji="📤",style=discord.ButtonStyle.primary,row=0)
    async def upload(self,i,b):
        request_banner_upload(i.guild_id,i.user.id)
        await i.response.send_message("Upload mode ready for 5 minutes 💗 Send the actual image file as an attachment in this channel (PNG, JPG, JPEG, WEBP or GIF; max 8 MB). I will save it automatically 🖼️",ephemeral=True)
    @discord.ui.button(label="Remove banner",emoji="🧹",style=discord.ButtonStyle.secondary,row=0)
    async def remove(self,i,b):
        s=await get_settings(self.guild_id); path=s.get("image_path")
        if path:
            try: Path(path).unlink(missing_ok=True)
            except OSError: return await i.response.send_message("Couldn't remove image from host storage. Check host logs.",ephemeral=True)
        s["image_path"]=None; await save_settings(self.guild_id,s)
        await i.response.edit_message(embed=section_embed(i.guild,await get_settings(self.guild_id),"banner"),view=self)
        await i.followup.send("Banner removed! Avatar card restored 🌷",ephemeral=True)


class HomePanel(discord.ui.View):
    def __init__(self,guild_id): super().__init__(timeout=600); self.guild_id=guild_id
    async def interaction_check(self,i):
        if i.guild_id!=self.guild_id or not i.user.guild_permissions.manage_guild:
            await i.response.send_message("Manage Server permission is needed 💗",ephemeral=True); return False
        return True
    @discord.ui.button(label="Welcome Studio",emoji="🌷",style=discord.ButtonStyle.primary,row=0)
    async def welcome(self,i,b): await i.response.edit_message(embed=section_embed(i.guild,await get_settings(self.guild_id),"welcome"),view=WelcomePanel(self.guild_id))
    @discord.ui.button(label="Goodbye Studio",emoji="👋",style=discord.ButtonStyle.secondary,row=0)
    async def goodbye(self,i,b): await i.response.edit_message(embed=section_embed(i.guild,await get_settings(self.guild_id),"goodbye"),view=GoodbyePanel(self.guild_id))
    @discord.ui.button(label="Banner Studio",emoji="🖼️",style=discord.ButtonStyle.secondary,row=1)
    async def banner(self,i,b): await i.response.edit_message(embed=section_embed(i.guild,await get_settings(self.guild_id),"banner"),view=BannerPanel(self.guild_id))
    @discord.ui.button(label="Refresh overview",emoji="🔄",style=discord.ButtonStyle.secondary,row=1)
    async def refresh(self,i,b): await i.response.edit_message(embed=home_embed(i.guild,await get_settings(self.guild_id)),view=self)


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
        await save_settings(self.guild_id,s); await i.response.send_message(f"{label} channel saved to {ch.mention} 💗",ephemeral=True)
