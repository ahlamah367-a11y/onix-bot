import logging
import os
import json
import asyncio
import onix_community as community
import random
import time
import re
import threading
import sqlite3
import io
from pathlib import Path
from contextlib import closing
import onix_dashboard as dashboard_ui
import onix_store
import onix_aliases
from datetime import datetime, timedelta, timezone
from flask import Flask

import discord
from discord.ext import commands
from discord import app_commands

if __name__ == "__main__" and os.getenv("ONIX_DATA_DIR"):
    storage = Path(os.environ["ONIX_DATA_DIR"]).expanduser().resolve()
    storage.mkdir(parents=True, exist_ok=True)
    os.chdir(storage)

app = Flask(__name__)

@app.route('/')
def home():
    return {"service":"ONIX", "discord_ready":bot.is_ready()}, 200


@app.route("/health")
def health():
    ready = bot.is_ready()
    return {"discord_ready":ready}, 200 if ready else 503

def run_flask():
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)

# تشغيل السيرفر في خلفية البوت

# ---------------------------------------------

# ==================================
# إعداد البوت
# ==================================

intents = discord.Intents.default()
intents.guilds = True
intents.members = True
intents.message_content = True
intents.guild_messages = True
intents.reactions = True
intents.voice_states = True

bot = commands.Bot(
    command_prefix="!",
    intents=intents,
    help_command=None
)

# ==================================
# الملفات وقواعد البيانات
# ==================================

WELCOME_CONFIG_FILE = "welcome_config.json"
LOGS_CONFIG_FILE = "logs_config.json"
MOD_CONFIG_FILE = "mod_roles.json"
WARNINGS_FILE = "warnings.json"
CONFIG_FILE = "config.json"
ERROR_LOG_FILE = "error_logs.json"
PROTECTION_FILE = "protection_config.json"
SUGGESTIONS_FILE = "suggestions.json"
SUGGESTION_CONFIG_FILE = "suggestion_config.json"
AFK_FILE = "afk.json"
REACTION_ROLES_FILE = "reaction_roles.json"
ANTI_CONFIG_FILE = "anti_config.json"
BAD_WORDS_FILE = "bad_words.json"
PANELS_FILE = "panels.json"
MEMBER_COUNT_FILE = "member_count.json"

# ملفات نظام التقديمات
APPLICATIONS_FILE = "applications_data.json"
APPLICATION_CONFIG_FILE = "applications_config.json"
APPLICATION_TYPES_FILE = "application_types.json"
APPLICATION_QUESTIONS_FILE = "application_questions.json"
APPLICATION_DECISIONS_FILE = "application_decisions.json"
APPLICATION_COOLDOWN_FILE = "application_cooldowns.json"

# ملف نظام البانلات العامة
GENERAL_PANELS_FILE = "general_panels.json"

# ==================================
# دوال التحميل والحفظ العامة
# ==================================

def load_json(filename, default=None):
    if default is None:
        default = {}
    if os.path.exists(filename):
        with open(filename, "r", encoding="utf-8") as f:
            return json.load(f)
    return default


def save_json(filename, data):
    tmp = filename + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, filename)


# ==================================
# أدوات المدد الزمنية والتحقق
# ==================================

def parse_duration(value: str) -> int:
    """تحويل مدد مثل 1s و1m و1h و1d و2h30m إلى ثوانٍ."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("اكتب مدة مثل 30s أو 5m أو 2h أو 1d أو 1d12h30m.")
    raw = value.strip().lower().replace(" ", "")
    parts = re.findall(r"(\d+)(s|m|h|d|w)", raw)
    if not parts or "".join(number + unit for number, unit in parts) != raw:
        raise ValueError("صيغة المدة غير صحيحة. استخدم s للثواني وm للدقائق وh للساعات وd للأيام وw للأسابيع.")
    multipliers = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
    total = sum(int(number) * multipliers[unit] for number, unit in parts)
    if total <= 0:
        raise ValueError("يجب أن تكون المدة أكبر من صفر.")
    return total


def get_verification_config():
    return load_json("verification_config.json", {})


def save_verification_config(data):
    save_json("verification_config.json", data)

def save_error(error):
    logs = load_json(ERROR_LOG_FILE, [])
    logs = logs[-499:]
    logs.append({
        "time": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        "error": str(error)
    })
    save_json(ERROR_LOG_FILE, logs)

def parse_hex_color(hex_str, default_color=discord.Color.blurple()):
    if not hex_str:
        return default_color
    hex_str = hex_str.strip().lstrip('#').replace('0x', '')
    try:
        return discord.Color(int(hex_str, 16))
    except ValueError:
        return default_color

welcome_config = load_json(WELCOME_CONFIG_FILE, {})
mod_roles = load_json(MOD_CONFIG_FILE, {})
protection_config = load_json(PROTECTION_FILE, {})
suggestions = load_json(SUGGESTIONS_FILE, {})
suggestion_config = load_json(SUGGESTION_CONFIG_FILE, {})
afk_users = load_json(AFK_FILE, {})
reaction_roles = load_json(REACTION_ROLES_FILE, {})
anti_config = load_json(ANTI_CONFIG_FILE, {})
bad_words = load_json(BAD_WORDS_FILE, [])
persistent_panels = load_json(PANELS_FILE, [])

applications_data = load_json(APPLICATIONS_FILE, {})
application_config = load_json(APPLICATION_CONFIG_FILE, {})
application_types = load_json(APPLICATION_TYPES_FILE, {})
application_questions = load_json(APPLICATION_QUESTIONS_FILE, {})
application_decisions = load_json(APPLICATION_DECISIONS_FILE, {})
application_cooldowns = load_json(APPLICATION_COOLDOWN_FILE, {})

general_panels = load_json(GENERAL_PANELS_FILE, [])

def save_general_panels():
    save_json(GENERAL_PANELS_FILE, general_panels)

def save_persistent():
    save_json(PANELS_FILE, persistent_panels)

def save_application_types():
    save_json(APPLICATION_TYPES_FILE, application_types)

def save_all_applications():
    save_json(APPLICATIONS_FILE, applications_data)
    save_json(APPLICATION_CONFIG_FILE, application_config)
    save_json(APPLICATION_TYPES_FILE, application_types)
    save_json(APPLICATION_QUESTIONS_FILE, application_questions)
    save_json(APPLICATION_DECISIONS_FILE, application_decisions)
    save_json(APPLICATION_COOLDOWN_FILE, application_cooldowns)

def save_member_count(data):
    save_json(MEMBER_COUNT_FILE, data)

def load_member_count():
    return load_json(MEMBER_COUNT_FILE, {})

def save_suggestions_config():
    save_json(SUGGESTION_CONFIG_FILE, suggestion_config)

# ==================================
# نظام AFK المتكامل
# ==================================

def save_afk():
    save_json(AFK_FILE, afk_users)

def format_afk_duration(seconds: float):
    seconds = int(seconds)
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)

    parts = []
    if days: parts.append(f"{days} يوم")
    if hours: parts.append(f"{hours} ساعة")
    if minutes: parts.append(f"{minutes} دقيقة")
    if seconds and not parts: parts.append(f"{seconds} ثانية")

    return " و".join(parts) if parts else "أقل من ثانية"

def get_guild_afk(guild_id):
    guild_id = str(guild_id)
    if guild_id not in afk_users:
        afk_users[guild_id] = {}
    return afk_users[guild_id]

def get_user_afk(guild_id, user_id):
    guild_data = get_guild_afk(guild_id)
    return guild_data.get(str(user_id))

def remove_user_afk(guild_id, user_id):
    guild_id = str(guild_id)
    user_id = str(user_id)
    if guild_id not in afk_users:
        return None
    data = afk_users[guild_id].pop(user_id, None)
    if not afk_users[guild_id]:
        afk_users.pop(guild_id, None)
    if data:
        save_afk()
    return data

async def handle_afk_message(message):
    if not message.guild or message.author.bot:
        return

    guild_id = str(message.guild.id)
    author_id = str(message.author.id)

    own_afk = get_user_afk(guild_id, author_id)
    if own_afk:
        removed = remove_user_afk(guild_id, author_id)
        if removed:
            started = removed.get("started_at", time.time())
            duration = max(0, time.time() - float(started))
            embed = discord.Embed(
                title="👋 أهلًا بعودتك!",
                description=(
                    f"{message.author.mention} رجعت من وضع **AFK**.\n\n"
                    f"⏱️ **مدة الغياب:** `{format_afk_duration(duration)}`"
                ),
                color=discord.Color.green(),
                timestamp=datetime.now(timezone.utc)
            )
            embed.set_thumbnail(url=message.author.display_avatar.url)
            embed.set_footer(text="تم إلغاء حالة AFK تلقائيًا")
            try:
                await message.channel.send(embed=embed, delete_after=8)
            except Exception:
                pass

    notified = set()
    for member in message.mentions:
        if member.bot or member.id in notified:
            continue
        notified.add(member.id)
        data = get_user_afk(guild_id, member.id)
        if not data:
            continue

        reason = data.get("reason", "لم يتم تحديد سبب")
        started = data.get("started_at", time.time())
        duration = max(0, time.time() - float(started))

        embed = discord.Embed(
            title="💤 هذا العضو في وضع AFK",
            description=(
                f"👤 **العضو:** {member.mention}\n"
                f"💬 **السبب:** {reason}\n"
                f"⏱️ **منذ:** `{format_afk_duration(duration)}`"
            ),
            color=discord.Color.orange(),
            timestamp=datetime.now(timezone.utc)
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.set_footer(text="قد يكون العضو غير متواجد حاليًا")
        try:
            await message.channel.send(embed=embed, delete_after=10)
        except Exception:
            pass

@bot.tree.command(name="afk", description="تفعيل وضع AFK")
@app_commands.describe(reason="سبب الغياب - اختياري")
async def afk(interaction: discord.Interaction, reason: str = "غير متوفر"):
    guild_id = str(interaction.guild.id)
    user_id = str(interaction.user.id)
    guild_data = get_guild_afk(guild_id)

    if user_id in guild_data:
        old_data = guild_data[user_id]
        old_reason = old_data.get("reason", "غير متوفر")
        embed = discord.Embed(
            title="💤 أنت بالفعل AFK",
            description=(
                f"أنت حاليًا في وضع **AFK**.\n\n"
                f"💬 **السبب الحالي:** {old_reason}\n\n"
                f"يمكنك فقط إرسال رسالة في الشات للعودة تلقائيًا."
            ),
            color=discord.Color.orange()
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)
        return

    now = time.time()
    guild_data[user_id] = {
        "reason": reason,
        "started_at": now,
        "started_at_text": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    }
    save_afk()

    embed = discord.Embed(
        title="💤 تم تفعيل وضع AFK",
        description=(
            f"👤 **العضو:** {interaction.user.mention}\n\n"
            f"💬 **السبب:** {reason}\n"
            f"🕐 **وقت التفعيل:** <t:{int(now)}:F>\n"
            f"⏱️ **منذ:** <t:{int(now)}:R>\n\n"
            f"📌 سيتم إلغاء AFK تلقائيًا عند إرسال رسالة."
        ),
        color=discord.Color.blurple(),
        timestamp=datetime.now(timezone.utc)
    )
    embed.set_thumbnail(url=interaction.user.display_avatar.url)
    embed.set_footer(text=f"AFK • {interaction.guild.name}")
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="afk-status", description="عرض حالة AFK لعضو")
@app_commands.describe(member="العضو المراد فحص حالته")
async def afk_status(interaction: discord.Interaction, member: discord.Member = None):
    member = member or interaction.user
    data = get_user_afk(interaction.guild.id, member.id)

    if not data:
        embed = discord.Embed(
            title="🟢 العضو غير AFK",
            description=f"{member.mention} ليس في وضع **AFK** حاليًا.",
            color=discord.Color.green()
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        await interaction.response.send_message(embed=embed, ephemeral=True)
        return

    started = float(data.get("started_at", time.time()))
    duration = max(0, time.time() - started)
    reason = data.get("reason", "غير متوفر")

    embed = discord.Embed(
        title="💤 حالة AFK",
        description=f"{member.mention} حاليًا في وضع **AFK**.",
        color=discord.Color.orange()
    )
    embed.add_field(name="💬 السبب", value=reason, inline=False)
    embed.add_field(name="⏱️ مدة الغياب", value=format_afk_duration(duration), inline=True)
    embed.add_field(name="🕐 بدأ AFK", value=f"<t:{int(started)}:R>", inline=True)
    embed.add_field(name="📅 الوقت", value=f"<t:{int(started)}:F>", inline=False)
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.set_footer(text="نظام AFK")
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="afk-list", description="عرض جميع الأعضاء الموجودين في وضع AFK")
async def afk_list(interaction: discord.Interaction):
    guild_data = get_guild_afk(interaction.guild.id)
    if not guild_data:
        embed = discord.Embed(
            title="💤 قائمة AFK",
            description="لا يوجد أي عضو في وضع AFK حاليًا.",
            color=discord.Color.green()
        )
        await interaction.response.send_message(embed=embed)
        return

    lines = []
    for user_id, data in list(guild_data.items()):
        member = interaction.guild.get_member(int(user_id))
        if not member:
            continue

        started = float(data.get("started_at", time.time()))
        duration = max(0, time.time() - started)
        reason = data.get("reason", "غير متوفر")
        lines.append(f"👤 {member.mention}\n💬 `{reason}` • ⏱️ `{format_afk_duration(duration)}`")

    if not lines:
        embed = discord.Embed(
            title="💤 قائمة AFK",
            description="لا يوجد أي عضو في وضع AFK حاليًا.",
            color=discord.Color.green()
        )
        await interaction.response.send_message(embed=embed)
        return

    text = "\n\n".join(lines[:20])
    if len(lines) > 20:
        text += f"\n\n📌 وهناك `{len(lines) - 20}` عضو آخر."

    embed = discord.Embed(
        title="💤 أعضاء AFK",
        description=text,
        color=discord.Color.orange(),
        timestamp=datetime.now(timezone.utc)
    )
    embed.set_footer(text=f"إجمالي AFK: {len(lines)}")
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="afk-remove", description="إزالة AFK عن عضو يدويًا")
@app_commands.describe(member="العضو المراد إزالة AFK عنه")
@app_commands.checks.has_permissions(manage_messages=True)
async def afk_remove(interaction: discord.Interaction, member: discord.Member):
    data = get_user_afk(interaction.guild.id, member.id)
    if not data:
        embed = discord.Embed(
            title="⚠️ العضو ليس AFK",
            description=f"{member.mention} ليس في وضع AFK حاليًا.",
            color=discord.Color.orange()
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)
        return

    started = float(data.get("started_at", time.time()))
    duration = max(0, time.time() - started)
    remove_user_afk(interaction.guild.id, member.id)

    embed = discord.Embed(
        title="✅ تم إزالة AFK",
        description=(
            f"👤 **العضو:** {member.mention}\n"
            f"⏱️ **مدة AFK:** `{format_afk_duration(duration)}`\n"
            f"👮 **بواسطة:** {interaction.user.mention}"
        ),
        color=discord.Color.green(),
        timestamp=datetime.now(timezone.utc)
    )
    await interaction.response.send_message(embed=embed)

# ==================================
# نظام البانلات العامة الديناميكية (المطورة)
# ==================================

STYLE_MAP = {
    "أزرق": discord.ButtonStyle.primary,
    "blue": discord.ButtonStyle.primary,
    "primary": discord.ButtonStyle.primary,
    "رمادي": discord.ButtonStyle.secondary,
    "grey": discord.ButtonStyle.secondary,
    "gray": discord.ButtonStyle.secondary,
    "secondary": discord.ButtonStyle.secondary,
    "أخضر": discord.ButtonStyle.success,
    "green": discord.ButtonStyle.success,
    "success": discord.ButtonStyle.success,
    "أحمر": discord.ButtonStyle.danger,
    "red": discord.ButtonStyle.danger,
    "danger": discord.ButtonStyle.danger,
}

class GeneralPanelButton(discord.ui.Button):
    def __init__(self, panel_id, button_data):
        self.panel_id = panel_id
        self.button_data = button_data

        label = button_data.get("name", "زر")
        emoji = button_data.get("emoji")
        style_key = str(button_data.get("style", "secondary")).lower()
        style = STYLE_MAP.get(style_key, discord.ButtonStyle.secondary)

        super().__init__(
            label=label[:80],
            emoji=emoji if emoji else None,
            style=style,
            custom_id=f"general_panel:{panel_id}:{button_data.get('id')}"
        )

    async def callback(self, interaction: discord.Interaction):
        data = general_panels
        panel = next((p for p in data if isinstance(p, dict) and p.get("id") == self.panel_id), None)

        if not panel:
            await interaction.response.send_message("❌ هذا البانل لم يعد موجودًا.", ephemeral=True)
            return

        button = next((b for b in panel.get("buttons", []) if b.get("id") == self.button_data.get("id")), None)

        if not button:
            await interaction.response.send_message("❌ هذا الزر لم يعد موجودًا.", ephemeral=True)
            return

        embed_color = parse_hex_color(panel.get("color"), discord.Color.blurple())
        embed = discord.Embed(
            title=button.get("title", "بدون عنوان"),
            description=button.get("description", "بدون وصف"),
            color=embed_color,
            timestamp=datetime.now(timezone.utc)
        )

        image_url = button.get("image")
        if image_url:
            embed.set_image(url=image_url)

        for field in button.get("fields", []):
            name = field.get("name")
            value = field.get("value")
            if name and value:
                embed.add_field(name=name, value=value, inline=field.get("inline", False))

        await interaction.response.send_message(embed=embed, ephemeral=True)


class GeneralPanelView(discord.ui.View):
    def __init__(self, panel):
        super().__init__(timeout=None)
        panel_id = panel.get("id")
        for button_data in panel.get("buttons", []):
            self.add_item(GeneralPanelButton(panel_id, button_data))


class OpenNextModalView(discord.ui.View):
    def __init__(self, panel_data, current_button, total_buttons):
        super().__init__(timeout=180)
        self.panel_data = panel_data
        self.current_button = current_button
        self.total_buttons = total_buttons

    @discord.ui.button(label="⚙️ متابعة إعداد الأزرار", style=discord.ButtonStyle.primary)
    async def open_modal_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(
            GeneralButtonModal(self.panel_data, self.current_button, self.total_buttons)
        )
        self.stop()


class GeneralButtonModal(discord.ui.Modal):
    def __init__(self, panel_data, button_number, total_buttons):
        super().__init__(title=f"إعداد الزر {button_number}/{total_buttons}")
        self.panel_data = panel_data
        self.button_number = button_number
        self.total_buttons = total_buttons

        self.button_name = discord.ui.TextInput(label="اسم الزر", placeholder="مثال: شرح الرتب", max_length=80)
        self.button_emoji = discord.ui.TextInput(label="إيموجي الزر", placeholder="مثال: 📋", required=False, max_length=100)
        self.button_style = discord.ui.TextInput(
            label="لون الزر",
            placeholder="أزرق / رمادي / أخضر / أحمر (الافتراضي: رمادي)",
            required=False,
            max_length=20
        )
        self.embed_title = discord.ui.TextInput(label="عنوان الـ Embed عند الضغط", placeholder="مثال: شرح الرتب", max_length=256)
        self.embed_description = discord.ui.TextInput(
            label="وصف الـ Embed + رابط الصورة اختيارياً",
            placeholder="اكتب وصف الرسالة التي تظهر عند النقر...",
            style=discord.TextStyle.paragraph,
            max_length=4000
        )

        self.add_item(self.button_name)
        self.add_item(self.button_emoji)
        self.add_item(self.button_style)
        self.add_item(self.embed_title)
        self.add_item(self.embed_description)

    async def on_submit(self, interaction: discord.Interaction):
        # البحث عن رابط صورة داخل الوصف تلقائيًا إذا وُجد
        desc_text = self.embed_description.value
        button_image = None
        urls = re.findall(r'https?://\S+\.(?:png|jpg|jpeg|gif|webp)', desc_text, re.IGNORECASE)
        if urls:
            button_image = urls[0]

        button_data = {
            "id": str(interaction.id),
            "name": self.button_name.value,
            "emoji": self.button_emoji.value or None,
            "style": self.button_style.value or "secondary",
            "title": self.embed_title.value,
            "description": desc_text,
            "image": button_image,
            "fields": []
        }

        self.panel_data["buttons"].append(button_data)

        if len(self.panel_data["buttons"]) < self.total_buttons:
            next_number = len(self.panel_data["buttons"]) + 1
            await interaction.response.send_message(
                f"✅ تم حفظ بيانات الزر {self.button_number}. اضغط للبدء في الزر {next_number}:",
                view=OpenNextModalView(self.panel_data, next_number, self.total_buttons),
                ephemeral=True
            )
            return

        panel_id = str(interaction.id)
        self.panel_data["id"] = panel_id
        self.panel_data["created_at"] = time.time()


        view = GeneralPanelView(self.panel_data)
        panel_color = parse_hex_color(self.panel_data.get("color"), discord.Color.blurple())

        embed = discord.Embed(
            title=self.panel_data["title"],
            description=self.panel_data["description"],
            color=panel_color
        )
        if self.panel_data.get("image"):
            embed.set_image(url=self.panel_data["image"])

        await interaction.response.defer(ephemeral=True)
        message = await interaction.channel.send(embed=embed, view=view)
        self.panel_data.update(guild_id=interaction.guild.id, channel_id=interaction.channel.id, message_id=message.id)
        general_panels.append(self.panel_data)
        save_general_panels()
        await interaction.followup.send("✅ تم إنشاء البانل بنجاح!", ephemeral=True)


class GeneralPanelModal(discord.ui.Modal):
    def __init__(self, button_count):
        super().__init__(title="إنشاء بانل عام")
        self.button_count = button_count

        self.panel_title = discord.ui.TextInput(label="عنوان البانل", placeholder="مثال: معلومات السيرفر", max_length=256)
        self.panel_description = discord.ui.TextInput(
            label="وصف البانل",
            placeholder="اكتب وصف البانل هنا...",
            style=discord.TextStyle.paragraph,
            max_length=4000
        )
        self.panel_color = discord.ui.TextInput(
            label="لون البانل (Hex Code)",
            placeholder="مثال: #3498db أو ff0000 (اختياري)",
            required=False,
            max_length=10
        )
        self.panel_image = discord.ui.TextInput(
            label="رابط صورة البانل (Image URL)",
            placeholder="https://example.com/image.png (اختياري)",
            required=False,
            max_length=500
        )

        self.add_item(self.panel_title)
        self.add_item(self.panel_description)
        self.add_item(self.panel_color)
        self.add_item(self.panel_image)

    async def on_submit(self, interaction: discord.Interaction):
        panel_data = {
            "id": None,
            "title": self.panel_title.value,
            "description": self.panel_description.value,
            "color": self.panel_color.value or None,
            "image": self.panel_image.value or None,
            "buttons": []
        }
        await interaction.response.send_message(
            "✅ تم حفظ تفاصيل البانل! اضغط الزر أدناه للبدء بتعيين إعدادات الأزرار:",
            view=OpenNextModalView(panel_data, 1, self.button_count),
            ephemeral=True
        )


@bot.tree.command(name="general-panel", description="إنشاء بانل عام بأزرار قابلة للتخصيص والألوان والصور")
@app_commands.describe(buttons="عدد الأزرار التي تريدها من 1 إلى 5")
@app_commands.choices(
    buttons=[
        app_commands.Choice(name="1 زر", value=1),
        app_commands.Choice(name="2 أزرار", value=2),
        app_commands.Choice(name="3 أزرار", value=3),
        app_commands.Choice(name="4 أزرار", value=4),
        app_commands.Choice(name="5 أزرار", value=5)
    ]
)
@app_commands.checks.has_permissions(administrator=True)
async def general_panel(interaction: discord.Interaction, buttons: app_commands.Choice[int]):
    await interaction.response.send_modal(GeneralPanelModal(buttons.value))


# ==================================
# البانل السريع (Single-Button Panel)
# ==================================

class LegacyGeneralPanelView(discord.ui.View):
    def __init__(self, button_name, button_emoji, button_description, color=None):
        super().__init__(timeout=None)

        button = discord.ui.Button(
            label=button_name,
            emoji=button_emoji,
            style=discord.ButtonStyle.primary,
            custom_id=f"general_panel_{button_name[:30]}"
        )
        button.callback = self.button_callback
        self.add_item(button)

        self.button_label = button_name
        self.button_description = button_description
        self.color = parse_hex_color(color, discord.Color.blurple())

    async def button_callback(self, interaction: discord.Interaction):
        embed = discord.Embed(
            title=self.button_label,
            description=self.button_description,
            color=self.color
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(name="panel", description="إنشاء بانل عام سريع مع تحديد الألوان والصورة")
@app_commands.describe(
    channel="الروم المراد الإرسال إليه",
    description="وصف البانل",
    button_name="اسم الزر",
    button_emoji="إيموجي الزر",
    button_description="الوصف الظاهر بعد الضغط على الزر",
    image="رابط صورة البانل - اختياري",
    color="كود اللون Hex - اختياري (مثال: #ff0000)"
)
@app_commands.checks.has_permissions(administrator=True)
async def panel(
    interaction: discord.Interaction,
    channel: discord.TextChannel,
    description: str,
    button_name: str,
    button_emoji: str,
    button_description: str,
    image: str = None,
    color: str = None
):
    embed_color = parse_hex_color(color, brand_color(interaction.guild.id))
    embed = discord.Embed(title="📌 Panel", description=description, color=embed_color)
    if image:
        embed.set_image(url=image)

    view = LegacyGeneralPanelView(button_name, button_emoji, button_description, color)
    msg = await channel.send(embed=embed, view=view)

    general_panels.append({
        "guild_id": interaction.guild.id,
        "channel_id": channel.id,
        "message_id": msg.id,
        "button_name": button_name,
        "button_emoji": button_emoji,
        "button_description": button_description,
        "color": color
    })

    save_general_panels()
    await interaction.response.send_message("✅ تم إنشاء البانل وحفظه بنجاح", ephemeral=True)

# ==================================
# نظام السجلات (Logs System)
# ==================================

async def send_log(guild, title, description, color):
    config = load_json(LOGS_CONFIG_FILE, {})
    log_channel_id = config.get(str(guild.id))
    if log_channel_id:
        channel = guild.get_channel(log_channel_id)
        if channel and not channel.permissions_for(guild.default_role).view_channel:
            embed = discord.Embed(title=title, description=description, color=color, timestamp=datetime.now(timezone.utc))
            try:
                await channel.send(embed=embed)
            except Exception:
                pass

@bot.tree.command(name="set-logs", description="تحديد روم السجلات (Logs)")
@app_commands.describe(channel="روم السجلات")
@app_commands.checks.has_permissions(administrator=True)
async def set_logs(interaction: discord.Interaction, channel: discord.TextChannel):
    if channel.permissions_for(interaction.guild.default_role).view_channel:
        return await interaction.response.send_message("اختر قناة خاصة بالإدارة.", ephemeral=True)
    config = load_json(LOGS_CONFIG_FILE, {})
    config[str(interaction.guild.id)] = channel.id
    save_json(LOGS_CONFIG_FILE, config)
    await interaction.response.send_message(f"✅ تم ضبط روم السجلات بنجاح في {channel.mention}", ephemeral=True)

@bot.tree.command(name="remove-logs", description="إلغاء وتفريغ إعداد روم السجلات")
@app_commands.checks.has_permissions(administrator=True)
async def remove_logs(interaction: discord.Interaction):
    config = load_json(LOGS_CONFIG_FILE, {})
    gid = str(interaction.guild.id)
    if gid in config:
        del config[gid]
        save_json(LOGS_CONFIG_FILE, config)
        await interaction.response.send_message("❌ تم إلغاء روم السجلات بنجاح.", ephemeral=True)
    else:
        await interaction.response.send_message("⚠️ روم السجلات غير مفعل أساساً.", ephemeral=True)

# ==================================
# نظام الترحيب والعداد
# ==================================

@bot.tree.command(name="set-welcome", description="تعداد وتخصيص رسالة الترحيب وأعضاء السيرفر")
@app_commands.describe(
    channel="روم الترحيب",
    message="نص رسالة الترحيب (يمكن استخدام المتغيرات)",
    show_user="هل تريد منشن العضو؟",
    show_count="هل تريد إظهار العدد؟"
)
@app_commands.choices(
    show_user=[
        app_commands.Choice(name="نعم", value="yes"),
        app_commands.Choice(name="لا", value="no")
    ],
    show_count=[
        app_commands.Choice(name="نعم", value="yes"),
        app_commands.Choice(name="لا", value="no")
    ]
)
@app_commands.checks.has_permissions(administrator=True)
async def set_welcome(
    interaction: discord.Interaction,
    channel: discord.TextChannel,
    message: str,
    show_user: str,
    show_count: str
):
    guild_id = str(interaction.guild.id)
    welcome_config[guild_id] = {
        **welcome_config.get(guild_id, {}),
        "channel_id": channel.id,
        "message": message,
        "show_user": (show_user == "yes"),
        "show_count": (show_count == "yes")
    }
    save_json(WELCOME_CONFIG_FILE, welcome_config)
    await interaction.response.send_message(f"✅ تم حفظ إعدادات الترحيب بنجاح في روم {channel.mention}!", ephemeral=True)

@bot.tree.command(name="welcome-test", description="تجربة رسالة الترحيب")
@app_commands.checks.has_permissions(administrator=True)
async def welcome_test(interaction: discord.Interaction):
    guild_id = str(interaction.guild.id)
    if guild_id not in welcome_config:
        await interaction.response.send_message("❌ لم يتم إعداد الترحيب بعد.", ephemeral=True)
        return
    data = welcome_config[guild_id]
    channel = interaction.guild.get_channel(data.get("channel_id"))
    if not channel:
        await interaction.response.send_message("❌ روم الترحيب غير موجود.", ephemeral=True)
        return
    await interaction.response.send_message(**welcome_payload(data, interaction.user), ephemeral=True)


def welcome_payload(data, member):
    card = welcome_card(data,member)
    payload = {"embed":card}
    ext=data.get("file_ext")
    if ext in ("png","jpg","gif","webp"):
        path=Path("welcome_images") / f"{member.guild.id}.{ext}"
        if path.is_file():
            payload["file"]=discord.File(io.BytesIO(path.read_bytes()), filename=f"welcome.{ext}")
            card.set_image(url=f"attachment://welcome.{ext}")
    return payload


def welcome_card(data, member):
    raw = data.get("message", "أهلاً بك {user} في السيرفر!")
    text = raw.replace("{count}",str(member.guild.member_count) if data.get("show_count", True) else "")
    text = text.replace("{user}",member.mention if data.get("show_user", True) else member.name)
    text = text.replace("{username}",member.name).replace("{server}",member.guild.name)
    embed = discord.Embed(title="👋 عضو جديد!",description=text[:4096],color=parse_hex_color(data.get("color",""),discord.Color.green()), timestamp=datetime.now(timezone.utc))
    if data.get("avatar", True):
        embed.set_thumbnail(url=member.display_avatar.url)
    if data.get("image"):
        embed.set_image(url=data["image"])
    return embed


@bot.tree.command(name="welcome-remove", description="حذف إعداد الترحيب")
@app_commands.checks.has_permissions(administrator=True)
async def welcome_remove(interaction: discord.Interaction):
    guild_id = str(interaction.guild.id)
    if guild_id in welcome_config:
        del welcome_config[guild_id]
        save_json(WELCOME_CONFIG_FILE, welcome_config)
        await interaction.response.send_message("✅ تم حذف نظام الترحيب.", ephemeral=True)
    else:
        await interaction.response.send_message("❌ نظام الترحيب غير مفعل.", ephemeral=True)

@bot.tree.command(name="member-count-setup", description="إعداد عداد الأعضاء")
@app_commands.checks.has_permissions(administrator=True)
async def member_count_setup(interaction: discord.Interaction, channel: discord.VoiceChannel, name: str = "👥 الأعضاء: {count}"):
    data = load_member_count()
    data[str(interaction.guild.id)] = {"channel_id": channel.id, "name": name}
    save_member_count(data)
    count = interaction.guild.member_count
    await channel.edit(name=name.replace("{count}", str(count)))
    await interaction.response.send_message(f"✅ تم إعداد عداد الأعضاء الحالي: `{count}`", ephemeral=True)

@bot.tree.command(name="member-count-remove", description="حذف عداد الأعضاء")
@app_commands.checks.has_permissions(administrator=True)
async def member_count_remove(interaction: discord.Interaction):
    data = load_member_count()
    guild_id = str(interaction.guild.id)
    if guild_id in data:
        del data[guild_id]
        save_member_count(data)
        await interaction.response.send_message("✅ تم حذف عداد الأعضاء.", ephemeral=True)
    else:
        await interaction.response.send_message("❌ لا يوجد عداد أعضاء مفعل.", ephemeral=True)

async def update_member_count(guild):
    data = load_member_count()
    guild_id = str(guild.id)
    if guild_id not in data:
        return
    channel = guild.get_channel(data[guild_id]["channel_id"])
    if channel:
        try:
            await channel.edit(name=data[guild_id]["name"].replace("{count}", str(guild.member_count)))
        except Exception:
            pass

# ==================================
# التحقق من الصلاحيات والأحداث الأساسية
# ==================================

def ordinary_role(role):
    return (role and not role.is_default() and not role.managed
            and role.id != mod_roles.get(str(role.guild.id))
            and role.id != application_config.get(str(role.guild.id),{}).get("review_role")
            and not any(getattr(role.permissions, key) for key in
                        ("administrator", "manage_guild", "manage_roles", "manage_channels", "ban_members",
                         "kick_members", "moderate_members", "manage_webhooks", "manage_messages"))
            and role < role.guild.me.top_role)


def role_allowed(i, role):
    return (role and not role.managed and not role.is_default() and role < i.guild.me.top_role
            and (i.user.id == i.guild.owner_id or role < i.user.top_role))


def has_mod_permission(member):
    if member.guild_permissions.administrator or member.guild_permissions.manage_messages:
        return True
    role_id = mod_roles.get(str(member.guild.id))
    if role_id and role_id != member.guild.id:
        role = member.guild.get_role(role_id)
        if role and role in member.roles:
            return True
    return False

def general_settings(gid):
    cfg=load_json(CONFIG_FILE,{}).get(str(gid),{})
    previous=cfg.get("autorole_id")
    return dict(language=cfg.get("language","ar"),color=cfg.get("embed_color","#51f3d0"),
                people=[str(x) for x in cfg.get("autoroles",[previous] if previous else [])],
                bots=[str(x) for x in cfg.get("bot_autoroles",[])])

def brand_color(gid):
    return parse_hex_color(general_settings(gid)["color"])

async def assign_join_roles(member):
    current=general_settings(member.guild.id)
    verification=get_verification_config().get(str(member.guild.id),{})
    protected={str(verification.get(k)) for k in ("verified_role_id","unverified_role_id")}
    roles=[]
    for rid in current["bots" if member.bot else "people"]:
        role=member.guild.get_role(int(rid))
        if rid not in protected and ordinary_role(role) and role not in member.roles:
            roles.append(role)
    if roles:
        await member.add_roles(*roles,reason="ONIX • automatic roles")

@bot.event
async def on_member_join(member):
    guild = member.guild
    guild_id = str(guild.id)

    # أعضاء جدد: إعطاؤهم رتبة غير موثّق حتى إتمام التحقق.
    verification_data = get_verification_config().get(guild_id, {})
    unverified_role = guild.get_role(int(verification_data.get("unverified_role_id", 0))) if verification_data.get("unverified_role_id") else None
    if not member.bot and ordinary_role(unverified_role):
        try:
            await member.add_roles(unverified_role, reason="بانتظار إتمام التحقق")
        except Exception as exc:
            save_error(f"Verification role assignment failed: {exc}")

    if guild_id in welcome_config and welcome_config[guild_id].get("enabled", True):
        data = welcome_config[guild_id]
        channel = guild.get_channel(data.get("channel_id"))
        if channel:
            show_user = data.get("show_user", True)
            payload = welcome_payload(data, member)

            try:
                await channel.send(content=member.mention if show_user else None, **payload)
            except Exception:
                pass

    if member.bot or not verification_data.get("unverified_role_id"):
        try:
            await assign_join_roles(member)
        except discord.HTTPException:
            logging.warning("Could not assign join roles in %s",guild_id)

    english=general_settings(guild_id)["language"]=="en"
    await update_member_count(guild)
    await send_log(guild, "📥 Member joined" if english else "📥 دخول عضو", f"{member.mention} (`{member.id}`)", brand_color(guild_id))

@bot.event
async def on_member_remove(member):
    guild_id = str(member.guild.id)
    user_id = str(member.id)

    if guild_id in afk_users:
        if user_id in afk_users[guild_id]:
            del afk_users[guild_id][user_id]
            if not afk_users[guild_id]:
                del afk_users[guild_id]
            save_afk()

    await update_member_count(member.guild)

    await send_log(
        member.guild,
        "📤 خروج عضو",
        f"العضو: {member.mention} (`{member.id}`)",
        discord.Color.dark_red()
    )

# ==================================
# فحص الحماية المتقدم (Anti Check)
# ==================================

def filter_settings(gid):
    cfg = anti_config.setdefault(str(gid), {})
    cfg.setdefault("words", list(bad_words))
    return cfg


async def anti_check(message):
    if not message.guild or message.author.bot or has_mod_permission(message.author):
        return False
    gid = message.guild.id
    cfg = filter_settings(gid)
    if message.channel.id in cfg.get("channels", []) or any(r.id in cfg.get("roles", []) for r in message.author.roles):
        return False
    rules = protection_config.get(str(gid), {})
    auto = bool(mega_setting(gid,"automod_enabled",0))
    content = message.content.lower().strip()
    invite = "discord.gg/" in content or "discord.com/invite/" in content
    links = rules.get("anti_links", rules.get("links", auto))
    invites = rules.get("anti_invite", rules.get("invites", links))
    reason = None
    if cfg.get("massmention") and message.mention_everyone:
        reason = "منشن جماعي"
    elif cfg.get("mention") and len(message.mentions) >= 5:
        reason = "منشن متكرر"
    elif cfg.get("badwords") and any(w and w in content for w in cfg["words"]):
        reason = "كلمة محظورة"
    elif invite and invites:
        reason = "دعوة محظورة"
    elif links and any(_MEGA_URL_RE.search(x) and "discord.gg/" not in x and "discord.com/invite/" not in x for x in content.split()):
        reason = "رابط محظور"
    if reason:
        return await mega_apply_automod(message, reason)
    if auto:
        return await spam_check(message)
    return False


@bot.event
async def on_message(message):
    if message.author.bot or not message.guild:
        return

    if await anti_check(message):
        return

    if await shortcuts.handle(message):
        return

    await mega_message_listener(message)
    await handle_afk_message(message)

    await bot.process_commands(message)
    await community.message(globals(),message)

@bot.listen("on_voice_state_update")
async def temporary_rooms(member,before,after):
    if before.channel!=after.channel:
        await community.voice(globals(),member.guild,member,after.channel,before.channel)

@bot.listen("on_ready")
async def restore_temporary_rooms():
    for server in bot.guilds:
        if not server.unavailable:
            await community.voice(globals(),server)

# ==================================
# نظام التقديمات المتطور
# ==================================

def has_application(guild_id, user_id):
    for app in applications_data.get(str(guild_id), []):
        if app["user_id"] == user_id and app["status"] == "pending":
            return True
    return False

def applications_open(gid, name):
    types = application_types.get(gid, [])
    valid = name in types if isinstance(types, dict) else any(x.get("name") == name and x.get("enabled", True) for x in types)
    return valid and application_config.get(gid, {}).get("enabled", True)


class ApplicationSelectView(discord.ui.View):
    def __init__(self, guild_id):
        super().__init__(timeout=None)
        self.guild_id = str(guild_id)

        types = application_types.get(self.guild_id, [])

        if isinstance(types, dict):
            options = []
            for name, data in types.items():
                description = data.get("description", "بدون وصف") if isinstance(data, dict) else "بدون وصف"
                options.append(discord.SelectOption(label=str(name)[:100], description=str(description)[:100], value=str(name)))
        else:
            options = []
            for app_type in types:
                if not isinstance(app_type, dict) or not app_type.get("enabled", True):
                    continue
                name = app_type.get("name", "تقديم")
                description = app_type.get("description", "بدون وصف")
                options.append(discord.SelectOption(label=str(name)[:100], description=str(description)[:100], value=str(name)))

        options = options[:25]
        if not options:
            options.append(discord.SelectOption(label="لا توجد أنواع تقديم", description="لم تتم إضافة أي نوع تقديم بعد", value="none"))

        select = discord.ui.Select(
            placeholder="📋 اختر نوع التقديم",
            options=options,
            custom_id=f"application_select_{self.guild_id}"
        )
        select.callback = self.select_callback
        self.add_item(select)

    async def select_callback(self, interaction: discord.Interaction):
        if not applications_open(self.guild_id, interaction.data["values"][0]):
            return await interaction.response.send_message("التقديم مغلق أو النوع لم يعد موجوداً.", ephemeral=True)
        selected_type = interaction.data["values"][0]

        if selected_type == "none":
            await interaction.response.send_message("❌ لا توجد أنواع تقديم متاحة حاليًا.", ephemeral=True)
            return

        if has_application(interaction.guild.id, interaction.user.id):
            await interaction.response.send_message("❌ لديك تقديم قيد المراجعة بالفعل.", ephemeral=True)
            return

        await interaction.response.send_modal(ApplyModal(interaction.guild.id, selected_type))


class ApplyModal(discord.ui.Modal):
    def __init__(self, guild_id, app_type):
        super().__init__(title=f"تقديم {app_type}")
        self.guild_id = str(guild_id)
        self.app_type = app_type

        type_questions = application_questions.get(self.guild_id, {}).get(
            app_type, ["اسمك؟", "عمرك؟", "خبرتك؟", "لماذا تريد الانضمام؟", "أي معلومات إضافية؟"]
        )

        self.inputs = []
        for q in type_questions[:5]:
            if q and q != "اختياري":
                item = discord.ui.TextInput(label=str(q)[:45], style=discord.TextStyle.paragraph, required=False)
                self.inputs.append(item)
                self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction):
        gid = str(interaction.guild.id)

        if has_application(interaction.guild.id, interaction.user.id):
            await interaction.response.send_message("❌ لديك تقديم قيد المراجعة بالفعل.", ephemeral=True)
            return

        if not applications_open(gid, self.app_type):
            return await interaction.response.send_message("التقديم مغلق.", ephemeral=True)
        config = application_config.get(gid, {})
        result_channel = interaction.guild.get_channel(config.get("results_channel"))
        if not result_channel or result_channel.permissions_for(interaction.guild.default_role).view_channel:
            return await interaction.response.send_message("اطلب من الإدارة ضبط روم خاص للنتائج.", ephemeral=True)
        app_id = interaction.id
        answers = [item.value or "لم يكتب" for item in self.inputs]

        if gid not in applications_data:
            applications_data[gid] = []

        applications_data[gid].append({
            "id": app_id,
            "user_id": interaction.user.id,
            "type": self.app_type,
            "answers": answers,
            "status": "pending",
            "time": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
        })

        save_all_applications()

        config = application_config.get(gid, {})
        result_channel_id = config.get("results_channel") or config.get("channel")
        result_channel = interaction.guild.get_channel(result_channel_id) if result_channel_id else None

        if result_channel:
            embed = discord.Embed(title="📩 تقديم جديد", color=discord.Color.blue(), timestamp=datetime.now(timezone.utc))
            embed.add_field(name="👤 العضو", value=interaction.user.mention, inline=False)
            embed.add_field(name="📌 النوع", value=self.app_type, inline=False)

            type_questions = application_questions.get(gid, {}).get(
                self.app_type, ["السؤال 1", "السؤال 2", "السؤال 3", "السؤال 4", "السؤال 5"]
            )

            for i, answer in enumerate(answers):
                q_name = type_questions[i] if i < len(type_questions) else f"السؤال {i + 1}"
                embed.add_field(name=str(q_name)[:256], value=str(answer)[:1024], inline=False)

            embed.add_field(name="📌 الحالة", value="🟡 **قيد المراجعة**", inline=False)
            record = next(x for x in applications_data[gid] if x["id"] == app_id)
            try:
                result = await result_channel.send(embed=embed, view=ApplicationControlView(interaction.user.id, app_id))
            except discord.HTTPException:
                applications_data[gid].remove(record)
                save_all_applications()
                return await interaction.response.send_message("تعذر إرسال الطلب إلى الإدارة. حاول لاحقاً.",ephemeral=True)
            record["message_id"] = result.id
            save_all_applications()

        await interaction.response.send_message("✅ تم إرسال التقديم بنجاح.", ephemeral=True)


class ApplicationControlView(discord.ui.View):
    def __init__(self, user_id: int = 0, app_id: int = 0):
        super().__init__(timeout=None)
        self.user_id = user_id
        self.app_id = app_id

        if app_id and user_id:
            self.accept_btn.custom_id = f"app_accept:{app_id}:{user_id}"
            self.reject_btn.custom_id = f"app_reject:{app_id}:{user_id}"

    async def interaction_check(self, interaction):
        role = application_config.get(str(interaction.guild.id), {}).get("review_role")
        if self.user_id == interaction.user.id and interaction.user.id != interaction.guild.owner_id:
            return await self.deny(interaction)
        if interaction.user.guild_permissions.administrator or (role and role != interaction.guild.id and interaction.user.get_role(role)):
            return True
        return await self.deny(interaction)

    async def deny(self, interaction):
        await interaction.response.send_message("قرار التقديم مخصص لمراجع آخر من فريق الإدارة.", ephemeral=True)
        return False

    @discord.ui.button(label="قبول", emoji="✅", style=discord.ButtonStyle.green, custom_id="app_accept_default")
    async def accept_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        parts = button.custom_id.split(":")
        if len(parts) == 3:
            app_id = int(parts[1])
            user_id = int(parts[2])
        else:
            app_id = self.app_id
            user_id = self.user_id

        gid = str(interaction.guild.id)
        application = next((app for app in applications_data.get(gid, []) if app.get("id") == app_id and app.get("user_id") == user_id), None)

        if not application:
            await interaction.response.send_message("❌ لم يتم العثور على التقديم.", ephemeral=True)
            return

        if application.get("status") != "pending":
            await interaction.response.send_message("⚠️ تم اتخاذ قرار بشأن هذا التقديم مسبقًا.", ephemeral=True)
            return

        application["status"] = "accepted"
        role_notice = ""
        application["decision_by"] = interaction.user.id
        application["decision_time"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
        save_all_applications()
        await interaction.response.defer(ephemeral=True,thinking=True)

        member = interaction.guild.get_member(user_id)
        app_type = application.get("type")

        if member:
            types = application_types.get(gid, [])
            if isinstance(types, dict):
                types = [{"name": name, **(data if isinstance(data, dict) else {})} for name, data in types.items()]

            for app_type_data in types:
                if not isinstance(app_type_data, dict) or app_type_data.get("name") != app_type:
                    continue
                role_id = app_type_data.get("role_id") or application_config.get(gid, {}).get("accepted_role")
                if role_id:
                    role = interaction.guild.get_role(role_id)
                    if ordinary_role(role):
                        try:
                            await member.add_roles(role, reason="قبول التقديم")
                        except Exception as e:
                            role_notice = " تعذر تسليم الرتبة. راجع ترتيب الرتب."
                            save_error(e)
                    else:
                        role_notice = " تعذر تسليم الرتبة لأنها غير متاحة أو إدارية."
                break

            try:
                await member.send(f"🎉 تم قبول تقديمك!\n📋 نوع التقديم: `{app_type}`")
            except Exception:
                pass

        if interaction.message and interaction.message.embeds:
            embed = interaction.message.embeds[0]
            embed.color = discord.Color.green()
            status_text = f"🟢 **مقبول**\n👮 بواسطة: {interaction.user.mention}\n🕐 الوقت: {application['decision_time']}"

            found = False
            for i, field in enumerate(embed.fields):
                if field.name == "📌 الحالة":
                    embed.set_field_at(i, name="📌 الحالة", value=status_text, inline=False)
                    found = True
                    break

            if not found:
                embed.add_field(name="📌 الحالة", value=status_text, inline=False)

            for item in self.children:
                item.disabled = True

            await interaction.message.edit(embed=embed, view=self)

        await interaction.followup.send("✅ تم قبول التقديم وتحديث البانل." + role_notice, ephemeral=True)

    @discord.ui.button(label="رفض", emoji="❌", style=discord.ButtonStyle.red, custom_id="app_reject_default")
    async def reject_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        parts = button.custom_id.split(":")
        if len(parts) == 3:
            app_id = int(parts[1])
            user_id = int(parts[2])
        else:
            app_id = self.app_id
            user_id = self.user_id

        gid = str(interaction.guild.id)
        application = next((app for app in applications_data.get(gid, []) if app.get("id") == app_id and app.get("user_id") == user_id), None)

        if not application:
            await interaction.response.send_message("❌ لم يتم العثور على التقديم.", ephemeral=True)
            return

        if application.get("status") != "pending":
            await interaction.response.send_message("⚠️ تم اتخاذ قرار بشأن هذا التقديم مسبقًا.", ephemeral=True)
            return

        application["status"] = "rejected"
        application["decision_by"] = interaction.user.id
        application["decision_time"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
        save_all_applications()
        await interaction.response.defer(ephemeral=True,thinking=True)

        member = interaction.guild.get_member(user_id)
        if member:
            try:
                await member.send(f"❌ تم رفض تقديمك.\n📋 نوع التقديم: `{application.get('type')}`")
            except Exception:
                pass

        if interaction.message and interaction.message.embeds:
            embed = interaction.message.embeds[0]
            embed.color = discord.Color.red()
            status_text = f"🔴 **مرفوض**\n👮 بواسطة: {interaction.user.mention}\n🕐 الوقت: {application['decision_time']}"

            found = False
            for i, field in enumerate(embed.fields):
                if field.name == "📌 الحالة":
                    embed.set_field_at(i, name="📌 الحالة", value=status_text, inline=False)
                    found = True
                    break

            if not found:
                embed.add_field(name="📌 الحالة", value=status_text, inline=False)

            for item in self.children:
                item.disabled = True

            await interaction.message.edit(embed=embed, view=self)

        await interaction.followup.send("❌ تم رفض التقديم وتحديث البانل.", ephemeral=True)

# ================================
# أوامر نظام التقديمات (Slash Commands)
# ================================

@bot.tree.command(name="application-panel", description="إنشاء بانل تقديم متطور")
@app_commands.checks.has_permissions(administrator=True)
async def application_panel(
    interaction: discord.Interaction,
    channel: discord.TextChannel,
    results_channel: discord.TextChannel,
    title: str,
    description: str,
    image: str = None
):
    if results_channel.permissions_for(interaction.guild.default_role).view_channel:
        return await interaction.response.send_message("اختر روم نتائج خاصاً بالمراجعين.", ephemeral=True)
    gid = str(interaction.guild.id)
    config = application_config.get(gid, {})
    config.update({
        "channel": channel.id,
        "results_channel": results_channel.id,
        "title": title,
        "description": description,
        "image": image
    })
    application_config[gid] = config
    save_all_applications()

    embed = discord.Embed(title=title, description=description, color=brand_color(interaction.guild.id))
    if image:
        embed.set_image(url=image)

    msg = await channel.send(embed=embed, view=ApplicationSelectView(interaction.guild.id))

    persistent_panels.append({
        "type": "application",
        "guild_id": interaction.guild.id,
        "channel_id": channel.id,
        "message_id": msg.id
    })
    save_persistent()

    await interaction.response.send_message("✅ تم إنشاء بانل التقديم بنجاح.", ephemeral=True)

@bot.tree.command(name="application-add-type", description="إضافة نوع تقديم مع رتبة خاصة وتحديث البانل تلقائياً")
@app_commands.checks.has_permissions(administrator=True)
async def application_add_type(interaction: discord.Interaction, name: str, role: discord.Role, description: str = "بدون وصف"):
    if len(name)>35 or len(application_types.get(str(interaction.guild.id), []))>=25:
        return await interaction.response.send_message("الحد 25 نوعاً، والاسم حتى 35 حرفاً.", ephemeral=True)
    if not ordinary_role(role) or not role_allowed(interaction, role):
        return await interaction.response.send_message("اختر رتبة عادية أدنى من رتبتك ورتبة البوت.", ephemeral=True)
    gid = str(interaction.guild.id)
    if gid not in application_types:
        application_types[gid] = []

    if isinstance(application_types[gid], dict):
        converted_list = []
        for k, v in application_types[gid].items():
            desc = v.get("description", "بدون وصف") if isinstance(v, dict) else "بدون وصف"
            r_id = v.get("role_id") if isinstance(v, dict) else None
            converted_list.append({"name": k, "description": desc, "role_id": r_id, "enabled": True})
        application_types[gid] = converted_list

    for app_type in application_types[gid]:
        if app_type["name"] == name:
            await interaction.response.send_message("❌ هذا النوع موجود مسبقاً.", ephemeral=True)
            return

    application_types[gid].append({
        "name": name,
        "description": description,
        "role_id": role.id,
        "enabled": True
    })
    save_application_types()

    await refresh_applications(interaction, "تمت إضافة النوع.")


async def refresh_applications(interaction, notice):
    await interaction.response.defer(ephemeral=True,thinking=True)
    gid=str(interaction.guild.id)
    updated=0
    failed=0
    for panel in list(persistent_panels):
        if panel.get("type") != "application" or str(panel.get("guild_id")) != gid:
            continue
        channel=interaction.guild.get_channel(panel["channel_id"])
        if not channel:
            failed+=1
            continue
        try:
            msg=await channel.fetch_message(panel["message_id"])
            args={"view":ApplicationSelectView(gid)}
            if msg.embeds:
                card=msg.embeds[0]
                card.description=application_config.get(gid,{}).get("description") or card.description
                args["embed"]=card
            await msg.edit(**args)
            updated+=1
        except discord.HTTPException:
            failed+=1
    await interaction.followup.send(f"{notice} تحديث البانلات • نجح {updated} • تعذر {failed}",ephemeral=True)


@bot.tree.command(name="application-remove-type", description="حذف نوع تقديم")
@app_commands.checks.has_permissions(administrator=True)
async def application_remove_type(interaction: discord.Interaction, name: str):
    gid = str(interaction.guild.id)
    types = application_types.get(gid, [])

    if isinstance(types, dict):
        if name in types:
            del types[name]
            save_all_applications()
            await refresh_applications(interaction, "تم حذف النوع.")
            return
    elif isinstance(types, list):
        for i, t in enumerate(types):
            if isinstance(t, dict) and t.get("name") == name:
                types.pop(i)
                save_all_applications()
                await refresh_applications(interaction, "تم حذف النوع.")
                return

    await interaction.response.send_message("❌ النوع غير موجود.", ephemeral=True)

@bot.tree.command(name="application-set-questions", description="تحديد أسئلة نوع تقديم")
@app_commands.checks.has_permissions(administrator=True)
async def application_set_questions(
    interaction: discord.Interaction,
    app_type: str,
    q1: str,
    q2: str,
    q3: str,
    q4: str = "اختياري",
    q5: str = "اختياري"
):
    gid = str(interaction.guild.id)
    if gid not in application_questions:
        application_questions[gid] = {}

    application_questions[gid][app_type] = [q1, q2, q3, q4, q5]
    save_all_applications()
    await interaction.response.send_message("✅ تم حفظ الأسئلة.", ephemeral=True)

@bot.tree.command(name="application-set-role", description="تحديد رتبة المقبولين العامة في التقديمات")
@app_commands.checks.has_permissions(administrator=True)
async def application_set_role(interaction: discord.Interaction, role: discord.Role):
    if not ordinary_role(role) or not role_allowed(interaction, role):
        return await interaction.response.send_message("اختر رتبة عادية أدنى من رتبتك ورتبة البوت.", ephemeral=True)
    gid = str(interaction.guild.id)
    if gid not in application_config:
        application_config[gid] = {}
    application_config[gid]["accepted_role"] = role.id
    save_all_applications()
    await interaction.response.send_message(f"✅ سيتم إعطاء رتبة {role.mention} للمقبولين تلقائياً (عام)", ephemeral=True)

@bot.tree.command(name="application-description", description="تعديل وصف بانل التقديم")
@app_commands.checks.has_permissions(administrator=True)
async def application_description(interaction: discord.Interaction, description: str):
    gid = str(interaction.guild.id)
    application_config.setdefault(gid, {})
    application_config[gid]["description"] = description
    save_all_applications()
    await refresh_applications(interaction, "تم تعديل الوصف.")

@bot.tree.command(name="application-list", description="عرض التقديمات الحالية")
@app_commands.checks.has_permissions(administrator=True)
async def application_list(interaction: discord.Interaction):
    apps = applications_data.get(str(interaction.guild.id), [])
    if not apps:
        await interaction.response.send_message("❌ لا يوجد تقديمات حالية", ephemeral=True)
        return
    embed = discord.Embed(title="📝 قائمة التقديمات", color=discord.Color.blue())
    for app in apps[:10]:
        embed.add_field(name=f"#{app['id']} - {app['type']}", value=f"👤 <@{app['user_id']}>\n📌 الحالة: {app['status']}", inline=False)
    await interaction.response.send_message(embed=embed, ephemeral=True)

@bot.tree.command(name="reset-panels", description="إزالة أزرار رسالة واحدة للبوت في هذا الروم")
@app_commands.checks.has_permissions(administrator=True)
async def reset_panels(interaction: discord.Interaction, message_id: str):
    if not message_id.isdecimal():
        return await interaction.response.send_message("اختر رسالة البانل.", ephemeral=True)
    msg = await interaction.channel.fetch_message(int(message_id))
    if msg.author != bot.user or not msg.components or msg.guild.id != interaction.guild.id:
        return await interaction.response.send_message("هذه ليست لوحة للبوت في هذا السيرفر.", ephemeral=True)
    await msg.edit(view=None)
    for panels, save in ((persistent_panels, save_persistent), (general_panels, save_general_panels)):
        panels[:] = [p for p in panels if not isinstance(p, dict) or str(p.get("message_id")) != message_id]
        save()
    await interaction.response.send_message("تمت إزالة الأزرار من الرسالة المحددة فقط.", ephemeral=True)


# ==================================
# Reaction Roles System
# ==================================

class ReactionRoleView(discord.ui.View):
    def __init__(self, role_id: int):
        super().__init__(timeout=None)
        self.role_id = role_id

    @discord.ui.button(label="✅ أخذ الرتبة", style=discord.ButtonStyle.green, custom_id="take_role_btn")
    async def take_role(self, interaction: discord.Interaction, button: discord.ui.Button):
        role = interaction.guild.get_role(self.role_id)
        if not ordinary_role(role):
            await interaction.response.send_message("❌ الرتبة غير متاحة", ephemeral=True)
            return

        if role in interaction.user.roles:
            await interaction.response.send_message("⚠️ أنت تملك هذه الرتبة بالفعل", ephemeral=True)
            return

        try:
            await interaction.user.add_roles(role)
            await interaction.response.send_message(f"✅ تم إعطاؤك رتبة {role.mention}", ephemeral=True)
        except Exception:
            await interaction.response.send_message("❌ ليس لدي صلاحيات لإعطائك هذه الرتبة", ephemeral=True)

    @discord.ui.button(label="❌ إزالة الرتبة", style=discord.ButtonStyle.red, custom_id="remove_role_btn")
    async def remove_role(self, interaction: discord.Interaction, button: discord.ui.Button):
        role = interaction.guild.get_role(self.role_id)
        if not ordinary_role(role):
            await interaction.response.send_message("❌ الرتبة غير متاحة", ephemeral=True)
            return

        if role not in interaction.user.roles:
            await interaction.response.send_message("⚠️ أنت لا تملك هذه الرتبة", ephemeral=True)
            return

        try:
            await interaction.user.remove_roles(role)
            await interaction.response.send_message(f"❌ تم إزالة رتبة {role.mention}", ephemeral=True)
        except Exception:
            await interaction.response.send_message("❌ ليس لدي صلاحيات لإزالة هذه الرتبة", ephemeral=True)

    @discord.ui.button(label="👥 عرض الأعضاء", style=discord.ButtonStyle.blurple, custom_id="show_role_members_btn")
    async def show_members(self, interaction: discord.Interaction, button: discord.ui.Button):
        role = interaction.guild.get_role(self.role_id)
        if not ordinary_role(role):
            await interaction.response.send_message("❌ الرتبة غير متاحة", ephemeral=True)
            return

        members = role.members
        if not members:
            text = "لا يوجد أحد يملك هذه الرتبة."
        else:
            text = "\n".join([f"• {member.mention}" for member in members[:50]])
            if len(members) > 50:
                text += f"\n\nو {len(members) - 50} أعضاء آخرين..."

        embed = discord.Embed(title=f"👥 أعضاء رتبة {role.name}", description=text, color=discord.Color.blue())
        await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(name="reaction-role", description="إنشاء بانل أخذ/إزالة رتبة عبر الأزرار")
@app_commands.describe(
    channel="الروم المراد إرسال البانل إليه",
    role="الرتبة المراد إعطاؤها للعضو",
    title="عنوان الرسالة (Embed)",
    description="وصف الرسالة (Embed)"
)
@app_commands.checks.has_permissions(administrator=True)
async def reaction_role(interaction: discord.Interaction, channel: discord.TextChannel, role: discord.Role, title: str, description: str):
    if not ordinary_role(role):
        return await interaction.response.send_message("لا يمكن توزيع رتبة بصلاحيات إدارية تلقائياً.", ephemeral=True)
    if not role_allowed(interaction, role):
        return await interaction.response.send_message("اختر رتبة عادية أدنى من رتبتك ورتبة البوت.", ephemeral=True)
    embed = discord.Embed(title=title, description=description, color=brand_color(interaction.guild.id))
    view = ReactionRoleView(role.id)
    msg = await channel.send(embed=embed, view=view)

    persistent_panels.append({
        "type": "reaction_role",
        "guild_id": interaction.guild.id,
        "channel_id": channel.id,
        "message_id": msg.id,
        "role_id": role.id
    })
    save_persistent()

    await interaction.response.send_message(f"✅ تم إنشاء بانل الرتبة بنجاح في {channel.mention} لرتبة {role.mention}", ephemeral=True)

# ==================================
# أوامر الإدارة والعقوبات (Moderation)
# ==================================

@bot.tree.command(name="ban", description="حظر عضو")
@app_commands.checks.has_permissions(ban_members=True)
async def ban(interaction: discord.Interaction, member: discord.Member, reason: str = "لا يوجد سبب"):
    if interaction.type == discord.InteractionType.application_command:
        return await dashboard_ui.confirm_fast(interaction,bot,"ban",dict(member=member,reason=reason))
    if member.id in (interaction.guild.owner_id, interaction.guild.me.id, interaction.user.id) or (
        interaction.user.id != interaction.guild.owner_id and member.top_role >= interaction.user.top_role):
        return await interaction.response.send_message("لا يمكنك تنفيذ هذا الإجراء على هذا العضو. تحقق من ترتيب الرتب.", ephemeral=True)
    try:
        await member.ban(reason=reason)
        record_event(interaction,"حظر",member,reason)
        await interaction.response.send_message(f"🔨 تم حظر {member.mention}")
        await send_log(interaction.guild, "🔨 Ban", f"العضو: {member.mention}\nالسبب: {reason}", discord.Color.red())
    except Exception:
        await interaction.response.send_message("❌ لا أمتلك الصلاحيات الكافية لحظر هذا العضو.", ephemeral=True)

@bot.tree.command(name="kick", description="طرد عضو")
@app_commands.checks.has_permissions(kick_members=True)
async def kick(interaction: discord.Interaction, member: discord.Member, reason: str = "لا يوجد سبب"):
    if interaction.type == discord.InteractionType.application_command:
        return await dashboard_ui.confirm_fast(interaction,bot,"kick",dict(member=member,reason=reason))
    if member.id in (interaction.guild.owner_id, interaction.guild.me.id, interaction.user.id) or (
        interaction.user.id != interaction.guild.owner_id and member.top_role >= interaction.user.top_role):
        return await interaction.response.send_message("لا يمكنك تنفيذ هذا الإجراء على هذا العضو. تحقق من ترتيب الرتب.", ephemeral=True)
    try:
        await member.kick(reason=reason)
        record_event(interaction,"طرد",member,reason)
        await interaction.response.send_message(f"👢 تم طرد {member.mention}")
    except Exception:
        await interaction.response.send_message("❌ لا أمتلك الصلاحيات الكافية لطرد هذا العضو.", ephemeral=True)

# ==================================
# نظام التحقق من الأعضاء الجدد
# ==================================

class VerificationAnswerModal(discord.ui.Modal, title="إجابة التحقق"):
    answer = discord.ui.TextInput(label="اكتب إجابتك", placeholder="اكتب الرقم أو الإجابة الصحيحة", max_length=80)

    def __init__(self, guild_id: int, user_id: int, question: str, correct_answer: str):
        super().__init__(timeout=180)
        self.guild_id = guild_id
        self.user_id = user_id
        self.question = question
        self.correct_answer = str(correct_answer).strip().casefold()

    async def on_submit(self, interaction: discord.Interaction):
        if interaction.user.id != self.user_id or not interaction.guild:
            return await interaction.response.send_message("هذا التحدي ليس مخصصًا لك.", ephemeral=True)
        if str(self.answer.value).strip().casefold() != self.correct_answer:
            return await interaction.response.send_message("❌ إجابة غير صحيحة. ارجع إلى روم التحقق واضغط الزر للحصول على تحدٍ جديد.", ephemeral=True)
        await complete_verification(interaction)


async def complete_verification(interaction: discord.Interaction):
    guild_id = str(interaction.guild.id)
    config = get_verification_config().get(guild_id, {})
    verified_role = interaction.guild.get_role(int(config.get("verified_role_id", 0))) if config.get("verified_role_id") else None
    unverified_role = interaction.guild.get_role(int(config.get("unverified_role_id", 0))) if config.get("unverified_role_id") else None
    if not verified_role:
        return await interaction.response.send_message("❌ رتبة الموثّقين غير مضبوطة. اطلب من الإدارة تنفيذ `/verification`.", ephemeral=True)
    try:
        if not ordinary_role(verified_role):
            return await interaction.response.send_message("راجع صلاحيات رتبة التحقق.", ephemeral=True)
        if verified_role not in interaction.user.roles:
            await interaction.user.add_roles(verified_role, reason="اجتياز التحقق")
        if unverified_role and unverified_role in interaction.user.roles:
            await interaction.user.remove_roles(unverified_role, reason="اجتياز التحقق")
        await assign_join_roles(interaction.user)

    except discord.Forbidden:
        return await interaction.response.send_message("❌ البوت لا يستطيع تعديل الرتب. ارفع رتبة البوت فوق رتب التحقق.", ephemeral=True)
    await interaction.response.send_message(embed=discord.Embed(title="✅ تم التحقق بنجاح", description="أهلًا بك! تم فتح قنوات السيرفر لك.", color=discord.Color.green()), ephemeral=True)


class VerificationChoiceView(discord.ui.View):
    def __init__(self, guild_id: int, user_id: int, question: str, options: list, correct_answer: str):
        super().__init__(timeout=180)
        self.guild_id = guild_id
        self.user_id = user_id
        self.question = question
        self.correct_answer = str(correct_answer).strip().casefold()
        for index, option in enumerate(options):
            button = discord.ui.Button(label=str(option)[:80], style=discord.ButtonStyle.primary, custom_id=f"verify_choice_{user_id}_{index}")
            async def callback(interaction: discord.Interaction, chosen=str(option)):
                if interaction.user.id != self.user_id:
                    return await interaction.response.send_message("هذا التحدي مخصص لعضو آخر.", ephemeral=True)
                if chosen.strip().casefold() != self.correct_answer:
                    return await interaction.response.send_message("❌ ليست الإجابة الصحيحة. اضغط زر التحقق للحصول على تحدٍ جديد.", ephemeral=True)
                await complete_verification(interaction)
            button.callback = callback
            self.add_item(button)


class VerificationPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="ابدأ التحقق", style=discord.ButtonStyle.success, emoji="🔐", custom_id="mega_verification_start")
    async def start_verification(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return await interaction.response.send_message("استخدم هذا الزر داخل السيرفر.", ephemeral=True)
        config = get_verification_config().get(str(interaction.guild.id), {})
        unverified_id = config.get("unverified_role_id")
        verified_id = config.get("verified_role_id")
        if not unverified_id or not verified_id:
            return await interaction.response.send_message("❌ نظام التحقق غير مضبوط بعد. اطلب من الإدارة إعداد `/verification`.", ephemeral=True)
        verified_role = interaction.guild.get_role(int(verified_id))
        if verified_role and verified_role in interaction.user.roles:
            return await interaction.response.send_message("✅ أنت موثّق بالفعل.", ephemeral=True)

        # يمكن للإدارة إضافة أسئلتها الخاصة؛ ونحتفظ أيضًا بالتحديات العشوائية الافتراضية.
        custom_questions = config.get("questions", [])
        use_custom = bool(custom_questions)
        if use_custom:
            item = random.choice(custom_questions)
            challenge_type = item.get("type", "choice")
            question = str(item.get("question", "")).strip()
            answer = str(item.get("answer", "")).strip()
            if challenge_type == "math":
                modal = VerificationAnswerModal(interaction.guild.id, interaction.user.id, question, answer)
                modal.title = (f"تحقق: {question}")[:45]
                return await interaction.response.send_modal(modal)
            options = list(item.get("options", []))
            random.shuffle(options)
            title = "🔗 تحدي التوصيل" if challenge_type == "matching" else "🧩 تحدي الاختيار"
            embed = discord.Embed(title=title, description=question, color=discord.Color.blurple())
            return await interaction.response.send_message(embed=embed, view=VerificationChoiceView(interaction.guild.id, interaction.user.id, question, options, answer), ephemeral=True)

        challenge_type = random.choice(["math", "choice", "matching"])
        if challenge_type == "math":
            a = random.randint(12, 99)
            b = random.randint(11, 99)
            operation = random.choice(["+", "-"])
            if operation == "-" and b > a:
                a, b = b, a
            answer = a + b if operation == "+" else a - b
            modal = VerificationAnswerModal(interaction.guild.id, interaction.user.id, f"{a} {operation} {b}", str(answer))
            modal.title = f"تحقق حسابي: {a} {operation} {b}"
            return await interaction.response.send_modal(modal)

        if challenge_type == "choice":
            questions = [
                ("أيٌّ من هذه الأرقام زوجي؟", "24", ["13", "24", "35", "41"]),
                ("كم عدد أيام الأسبوع؟", "7", ["5", "6", "7", "8"]),
                ("أي كلمة مكتوبة بشكل صحيح؟", "Discord", ["DiscorD?", "Discord", "Discrod", "Disccord"]),
                ("ما ناتج 9 × 8؟", "72", ["64", "70", "72", "81"]),
                ("أيٌّ من التالي فاكهة؟", "تفاح", ["كرسي", "تفاح", "قلم", "باب"]),
            ]
            question, answer, options = random.choice(questions)
            random.shuffle(options)
            embed = discord.Embed(title="🧩 تحدي الاختيار", description=question, color=discord.Color.blurple())
            return await interaction.response.send_message(embed=embed, view=VerificationChoiceView(interaction.guild.id, interaction.user.id, question, options, answer), ephemeral=True)

        pairs = [("قطة", "تموء"), ("كلب", "ينبح"), ("سمكة", "تسبح"), ("طائر", "يطير"), ("نحلة", "العسل")]
        left, right = random.choice(pairs)
        choices = [right] + [v for k, v in pairs if k != left]
        random.shuffle(choices)
        embed = discord.Embed(title="🔗 تحدي التوصيل", description=f"اختر ما يناسب **{left}** من الخيارات التالية:", color=discord.Color.blurple())
        await interaction.response.send_message(embed=embed, view=VerificationChoiceView(interaction.guild.id, interaction.user.id, f"{left} -> ?", choices, right), ephemeral=True)


@bot.tree.command(name="verification-setup", description="إعداد نظام التحقق ورتب الأعضاء والقنوات")
@app_commands.checks.has_permissions(administrator=True)
@app_commands.describe(channel="روم التحقق", verified_role="الرتبة التي يحصل عليها العضو بعد النجاح", unverified_role="رتبة العضو قبل التحقق")
async def verification_setup(interaction: discord.Interaction, channel: discord.TextChannel, verified_role: discord.Role, unverified_role: discord.Role):
    if verified_role == unverified_role or interaction.guild.default_role in (verified_role, unverified_role):
        return await interaction.response.send_message("❌ اختر رتبتين مختلفتين، ولا تستخدم رتبة @everyone.", ephemeral=True)
    if bot.user and (verified_role >= interaction.guild.me.top_role or unverified_role >= interaction.guild.me.top_role):
        return await interaction.response.send_message("❌ ارفع رتبة البوت فوق رتب الموثّقين وغير الموثّقين.", ephemeral=True)
    data = get_verification_config()
    if not ordinary_role(verified_role) or not ordinary_role(unverified_role):
        return await interaction.response.send_message("اختر رتب تحقق عادية دون صلاحيات إدارية.", ephemeral=True)
    await interaction.response.defer(ephemeral=True, thinking=True)
    overwrite = channel.overwrites_for(unverified_role)
    overwrite.view_channel, overwrite.send_messages, overwrite.add_reactions = True, False, False
    await channel.set_permissions(unverified_role, overwrite=overwrite)
    data.setdefault(str(interaction.guild.id), {}).update(channel_id=channel.id, verified_role_id=verified_role.id, unverified_role_id=unverified_role.id)
    save_verification_config(data)

    embed = discord.Embed(title="🔐 التحقق من العضوية", description="اضغط الزر أدناه وأكمل التحدي العشوائي. بعد الإجابة الصحيحة ستُفتح لك قنوات السيرفر.", color=brand_color(interaction.guild.id))
    embed.set_footer(text="تحديات حسابية واختيار من متعدد وتوصيل")
    panel_message = await channel.send(embed=embed, view=VerificationPanelView())
    data = get_verification_config()
    data[str(interaction.guild.id)]["panel_message_id"] = panel_message.id
    save_verification_config(data)
    await interaction.followup.send(f"✅ تم إعداد التحقق وإرسال اللوحة إلى {channel.mention}.\n**تنبيه:** ضبطنا روم التحقق فقط. استخدم خيار تقييد روم محدد من /verification لحماية الرومات العامة.", ephemeral=True)


@bot.tree.command(name="verification-panel", description="إرسال لوحة التحقق مرة أخرى")
@app_commands.checks.has_permissions(administrator=True)
async def verification_panel(interaction: discord.Interaction, channel: discord.TextChannel = None):
    config = get_verification_config().get(str(interaction.guild.id), {})
    target = channel or interaction.guild.get_channel(int(config.get("channel_id", 0))) if config.get("channel_id") else channel
    if not target:
        return await interaction.response.send_message("❌ حدد رومًا أو نفّذ `/verification` أولًا.", ephemeral=True)
    embed = discord.Embed(title="🔐 التحقق من العضوية", description="اضغط الزر أدناه وأكمل التحدي العشوائي. بعد الإجابة الصحيحة ستُفتح لك قنوات السيرفر.", color=brand_color(interaction.guild.id))
    embed.set_footer(text="تحديات حسابية واختيار من متعدد وتوصيل")
    message = await target.send(embed=embed, view=VerificationPanelView())
    await interaction.response.send_message(f"✅ تم إرسال لوحة التحقق إلى {target.mention}.", ephemeral=True)
    if str(interaction.guild.id) in get_verification_config():
        all_data = get_verification_config()
        all_data[str(interaction.guild.id)]["panel_message_id"] = message.id
        save_verification_config(all_data)


@bot.tree.command(name="verification-question-add", description="إضافة سؤال مخصص لنظام التحقق")
@app_commands.checks.has_permissions(administrator=True)
@app_commands.choices(question_type=[
    app_commands.Choice(name="حسابي (إجابة نصية)", value="math"),
    app_commands.Choice(name="اختيار من متعدد", value="choice"),
    app_commands.Choice(name="توصيل/مطابقة", value="matching"),
])
@app_commands.describe(question_type="نوع السؤال", question="نص السؤال أو المسألة مثل 100 + 75", answer="الإجابة الصحيحة", options="الخيارات مفصولة بعلامة |، مطلوب للاختيار والتوصيل")
async def verification_question_add(interaction: discord.Interaction, question_type: app_commands.Choice[str], question: str, answer: str, options: str = ""):
    if not interaction.guild:
        return await interaction.response.send_message("هذا الأمر يعمل داخل السيرفر فقط.", ephemeral=True)
    kind = question_type.value
    choices = [part.strip() for part in options.split("|") if part.strip()]
    if kind in ("choice", "matching"):
        if len(choices) < 2:
            return await interaction.response.send_message("❌ اكتب خيارين على الأقل وافصل بينها بعلامة | مثل: نعم | لا | ربما", ephemeral=True)
        if len(choices) > 20:
            return await interaction.response.send_message("❌ الحد الأقصى 20 خيارًا للسؤال الواحد.", ephemeral=True)
        if answer.strip().casefold() not in [choice.casefold() for choice in choices]:
            return await interaction.response.send_message("❌ لازم تكون الإجابة الصحيحة واحدة من الخيارات المكتوبة.", ephemeral=True)
    config_data = get_verification_config()
    guild_key = str(interaction.guild.id)
    guild_config = config_data.setdefault(guild_key, {})
    questions = guild_config.setdefault("questions", [])
    questions.append({"type": kind, "question": question.strip(), "answer": answer.strip(), "options": choices})
    save_verification_config(config_data)
    await interaction.response.send_message(embed=discord.Embed(
        title="✅ تمت إضافة سؤال التحقق",
        description=f"**النوع:** {question_type.name}\n**السؤال:** {question.strip()}\n**عدد الأسئلة المخصصة:** {len(questions)}",
        color=discord.Color.green()
    ), ephemeral=True)


@bot.tree.command(name="verification-question-list", description="عرض الأسئلة المخصصة لنظام التحقق")
@app_commands.checks.has_permissions(administrator=True)
async def verification_question_list(interaction: discord.Interaction):
    config = get_verification_config().get(str(interaction.guild.id), {})
    questions = config.get("questions", [])
    if not questions:
        return await interaction.response.send_message("ما أضفت أسئلة مخصصة بعد. استخدم `/verification`.", ephemeral=True)
    lines = []
    for index, item in enumerate(questions[:20], start=1):
        kind = {"math": "حسابي", "choice": "اختيار", "matching": "توصيل"}.get(item.get("type"), "سؤال")
        lines.append(f"**{index}. [{kind}]** {item.get('question', 'بدون نص')}\nالإجابة: ||{item.get('answer', '')}||")
    if len(questions) > 20:
        lines.append(f"… وهناك {len(questions) - 20} سؤالًا إضافيًا.")
    embed = discord.Embed(title="📚 أسئلة التحقق المخصصة", description="\n\n".join(lines), color=discord.Color.blurple())
    embed.set_footer(text=f"الإجمالي: {len(questions)} • للحذف استخدم رقم السؤال في /verification")
    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(name="verification-question-remove", description="حذف سؤال مخصص حسب رقمه")
@app_commands.checks.has_permissions(administrator=True)
@app_commands.describe(number="رقم السؤال الظاهر في قائمة الأسئلة")
async def verification_question_remove(interaction: discord.Interaction, number: app_commands.Range[int, 1, 1000]):
    data = get_verification_config()
    guild_config = data.get(str(interaction.guild.id), {})
    questions = guild_config.get("questions", [])
    if not 1 <= number <= len(questions):
        return await interaction.response.send_message(f"❌ ما فيه سؤال بهذا الرقم. عدد الأسئلة الحالي: {len(questions)}.", ephemeral=True)
    removed = questions.pop(number - 1)
    guild_config["questions"] = questions
    data[str(interaction.guild.id)] = guild_config
    save_verification_config(data)
    await interaction.response.send_message(embed=discord.Embed(
        title="🗑️ تم حذف السؤال",
        description=f"**السؤال:** {removed.get('question', 'بدون نص')}\n**المتبقي:** {len(questions)}",
        color=discord.Color.orange()
    ), ephemeral=True)


@bot.tree.command(name="mute", description="كتم عضو لمدة مثل 30s أو 5m أو 2h أو 1d")
@app_commands.checks.has_permissions(moderate_members=True)
async def mute(interaction: discord.Interaction, member: discord.Member, duration: str, reason: str = "لا يوجد سبب"):
    if member.id in (interaction.guild.owner_id, interaction.guild.me.id, interaction.user.id) or (
        interaction.user.id != interaction.guild.owner_id and member.top_role >= interaction.user.top_role):
        return await interaction.response.send_message("لا يمكنك تنفيذ هذا الإجراء على هذا العضو. تحقق من ترتيب الرتب.", ephemeral=True)
    try:
        seconds = parse_duration(duration)
    except ValueError as exc:
        return await interaction.response.send_message(f"❌ {exc}", ephemeral=True)
    try:
        await member.timeout(timedelta(seconds=seconds), reason=reason)
        record_event(interaction,"تايم أوت",member,reason)
        await interaction.response.send_message(embed=discord.Embed(
            title="🔇 تم كتم العضو",
            description=f"👤 **العضو:** {member.mention}\n⏱️ **المدة:** `{duration}`\n📝 **السبب:** {reason}\n👮 **بواسطة:** {interaction.user.mention}",
            color=discord.Color.orange(), timestamp=datetime.now(timezone.utc)
        ))
    except Exception:
        await interaction.response.send_message("❌ فشل الكتم. تأكد من صلاحيات البوت وترتيب الرتب وأن المدة ضمن حد ديسكورد.", ephemeral=True)

@bot.tree.command(name="unmute", description="فك كتم عضو")
@app_commands.checks.has_permissions(moderate_members=True)
async def unmute(interaction: discord.Interaction, member: discord.Member):
    if member.id in (interaction.guild.owner_id, interaction.guild.me.id, interaction.user.id) or (
        interaction.user.id != interaction.guild.owner_id and member.top_role >= interaction.user.top_role):
        return await interaction.response.send_message("لا يمكنك تنفيذ هذا الإجراء على هذا العضو. تحقق من ترتيب الرتب.", ephemeral=True)
    try:
        await member.timeout(None, reason="فك الكتم")
        await interaction.response.send_message(f"🔊 تم فك الكتم عن {member.mention}")
    except Exception:
        await interaction.response.send_message("❌ لا أمتلك الصلاحيات الكافية لفك كتم هذا العضو.", ephemeral=True)

@bot.tree.command(name="warn", description="تحذير عضو مع تسجيل السبب")
@app_commands.checks.has_permissions(manage_messages=True)
async def warn(interaction: discord.Interaction, member: discord.Member, reason: str):
    if member.id in (interaction.guild.owner_id, interaction.guild.me.id, interaction.user.id) or (
        interaction.user.id != interaction.guild.owner_id and member.top_role >= interaction.user.top_role):
        return await interaction.response.send_message("لا يمكنك تنفيذ هذا الإجراء على هذا العضو. تحقق من ترتيب الرتب.", ephemeral=True)
    warnings = load_json(WARNINGS_FILE, {})
    gid, uid = str(interaction.guild.id), str(member.id)
    warnings.setdefault(gid, {}).setdefault(uid, []).append({
        "reason": reason,
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "moderator_id": interaction.user.id,
        "moderator_name": str(interaction.user)
    })
    save_json(WARNINGS_FILE, warnings)
    record_event(interaction,"تحذير",member,reason)
    total = len(warnings[gid][uid])
    embed = discord.Embed(
        title="⚠️ تم تحذير عضو",
        description=f"👤 **العضو:** {member.mention}\n📝 **السبب:** {reason}\n👮 **بواسطة:** {interaction.user.mention}\n🔢 **إجمالي تحذيراته:** `{total}`",
        color=discord.Color.orange(), timestamp=datetime.now(timezone.utc)
    )
    embed.set_thumbnail(url=member.display_avatar.url)
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="clear", description="مسح الرسائل")
@app_commands.checks.has_permissions(manage_messages=True)
async def clear(interaction: discord.Interaction, amount: int):
    if interaction.type == discord.InteractionType.application_command:
        return await dashboard_ui.confirm_fast(interaction,bot,"clear",dict(amount=amount))
    if not 1 <= amount <= 100:
        return await interaction.response.send_message("اختر عدداً من 1 إلى 100.", ephemeral=True)
    await interaction.response.defer(ephemeral=True,thinking=True)
    deleted = await interaction.channel.purge(limit=amount)
    await interaction.followup.send(f"✅ تم حذف {len(deleted)} رسالة.", ephemeral=True)

# ==================================
# الإدارة المتقدمة
# ==================================

START_TIME = datetime.now(timezone.utc)

@bot.tree.command(name="move", description="نقل عضو إلى روم صوتي")
@app_commands.checks.has_permissions(move_members=True)
async def move(interaction: discord.Interaction, member: discord.Member, channel: discord.VoiceChannel):
    if member.voice:
        try:
            await member.move_to(channel)
            await interaction.response.send_message(f"✅ تم نقل {member.mention} إلى {channel.mention}")
        except Exception:
            await interaction.response.send_message("❌ لا يملك البوت الصلاحيات لنقل العضو.", ephemeral=True)
    else:
        await interaction.response.send_message("❌ العضو ليس في روم صوتي.", ephemeral=True)

@bot.tree.command(name="deafen", description="تغميض صوت عضو")
@app_commands.checks.has_permissions(deafen_members=True)
async def deafen(interaction: discord.Interaction, member: discord.Member):
    try:
        await member.edit(deafen=True)
        await interaction.response.send_message(f"🔇 تم تغميض {member.mention}")
    except Exception:
        await interaction.response.send_message("❌ لا أملك صلاحية تغميض العضو.", ephemeral=True)

@bot.tree.command(name="undeafen", description="إلغاء تغميض صوت عضو")
@app_commands.checks.has_permissions(deafen_members=True)
async def undeafen(interaction: discord.Interaction, member: discord.Member):
    try:
        await member.edit(deafen=False)
        await interaction.response.send_message(f"🔊 تم إلغاء تغميض {member.mention}")
    except Exception:
        await interaction.response.send_message("❌ لا أملك صلاحية إلغاء تغميض العضو.", ephemeral=True)

@bot.tree.command(name="timeout", description="إعطاء تايم اوت بمدة مثل 30s أو 5m أو 2h أو 1d")
@app_commands.checks.has_permissions(moderate_members=True)
async def timeout(interaction: discord.Interaction, member: discord.Member, duration: str, reason: str = "لا يوجد سبب"):
    if member.id in (interaction.guild.owner_id, interaction.guild.me.id, interaction.user.id) or (
        interaction.user.id != interaction.guild.owner_id and member.top_role >= interaction.user.top_role):
        return await interaction.response.send_message("لا يمكنك تنفيذ هذا الإجراء على هذا العضو. تحقق من ترتيب الرتب.", ephemeral=True)
    try:
        seconds = parse_duration(duration)
    except ValueError as exc:
        return await interaction.response.send_message(f"❌ {exc}", ephemeral=True)
    try:
        await member.timeout(timedelta(seconds=seconds), reason=reason)
        record_event(interaction,"تايم أوت",member,reason)
        await interaction.response.send_message(embed=discord.Embed(
            title="⏳ تم إعطاء تايم اوت",
            description=f"👤 **العضو:** {member.mention}\n⏱️ **المدة:** `{duration}`\n📝 **السبب:** {reason}\n👮 **بواسطة:** {interaction.user.mention}",
            color=discord.Color.orange(), timestamp=datetime.now(timezone.utc)
        ))
    except Exception:
        await interaction.response.send_message("❌ فشل إعطاء تايم اوت. تأكد من الصلاحيات وترتيب الرتب وحد ديسكورد للمدة.", ephemeral=True)

@bot.tree.command(name="rolelist", description="عرض رتب السيرفر")
async def rolelist(interaction: discord.Interaction):
    roles = interaction.guild.roles[1:]
    text = "\n".join([f"{r.mention}" for r in roles[:50]])
    embed = discord.Embed(title="📋 رتب السيرفر", description=text or "لا توجد رتب.")
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="channelinfo", description="معلومات الروم الحالي")
async def channelinfo(interaction: discord.Interaction):
    channel = interaction.channel
    embed = discord.Embed(title="📢 معلومات الروم")
    embed.add_field(name="الاسم", value=channel.name)
    embed.add_field(name="ID", value=channel.id)
    embed.add_field(name="النوع", value=str(channel.type))
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="botinfo", description="معلومات البوت")
async def botinfo(interaction: discord.Interaction):
    embed = discord.Embed(title="🤖 معلومات البوت")
    embed.add_field(name="الاسم", value=bot.user.name)
    embed.add_field(name="السيرفرات", value=len(bot.guilds))
    embed.add_field(name="الأعضاء", value=sum(g.member_count for g in bot.guilds))
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="uptime", description="مدة تشغيل البوت")
async def uptime(interaction: discord.Interaction):
    delta = datetime.now(timezone.utc) - START_TIME
    await interaction.response.send_message(f"⏱️ البوت يعمل منذ: `{delta}`")

@bot.tree.command(name="stats", description="إحصائيات السيرفر")
async def stats(interaction: discord.Interaction):
    guild = interaction.guild
    embed = discord.Embed(title="📊 إحصائيات السيرفر")
    embed.add_field(name="الأعضاء", value=guild.member_count)
    embed.add_field(name="الرومات", value=len(guild.channels))
    embed.add_field(name="الرتب", value=len(guild.roles))
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="autorole", description="تحديد رتبة تلقائية")
@app_commands.checks.has_permissions(administrator=True)
async def autorole(interaction: discord.Interaction, role: discord.Role):
    if not ordinary_role(role):
        return await interaction.response.send_message("لا يمكن توزيع رتبة بصلاحيات إدارية تلقائياً.", ephemeral=True)
    if not role_allowed(interaction, role):
        return await interaction.response.send_message("اختر رتبة عادية أدنى من رتبتك ورتبة البوت.", ephemeral=True)
    config = load_json(CONFIG_FILE, {})
    gid = str(interaction.guild.id)
    if gid not in config: config[gid] = {}
    config[gid]["autorole_id"] = role.id
    config[gid]["autoroles"] = [role.id]
    save_json(CONFIG_FILE, config)
    await interaction.response.send_message(f"✅ تم تحديد الرتبة التلقائية {role.mention}")

@bot.tree.command(name="set-mod-role", description="تحديد رتبة الإدارة")
@app_commands.checks.has_permissions(administrator=True)
async def set_mod_role(interaction: discord.Interaction, role: discord.Role):
    if not role_allowed(interaction, role):
        return await interaction.response.send_message("اختر رتبة إدارة صالحة.", ephemeral=True)
    mod_roles[str(interaction.guild.id)] = role.id
    save_json(MOD_CONFIG_FILE, mod_roles)
    await interaction.response.send_message(f"✅ تم تحديد رتبة الإدارة: {role.mention}")

@bot.tree.command(name="rules", description="إرسال القوانين")
@app_commands.checks.has_permissions(administrator=True)
async def rules(interaction: discord.Interaction, text: str):
    embed = discord.Embed(title="📜 القوانين", description=text, color=brand_color(interaction.guild.id))
    await interaction.channel.send(embed=embed)
    await interaction.response.send_message("✅ تم إرسال القوانين", ephemeral=True)

@bot.tree.command(name="poll", description="إنشاء تصويت")
async def poll(interaction: discord.Interaction, question: str):
    embed = discord.Embed(title="📊 تصويت", description=question,color=brand_color(interaction.guild.id))
    msg = await interaction.channel.send(embed=embed)
    await msg.add_reaction("✅")
    await msg.add_reaction("❌")
    await interaction.response.send_message("✅ تم إنشاء التصويت", ephemeral=True)

@bot.tree.command(name="nickname", description="تغيير اسم عضو")
@app_commands.checks.has_permissions(manage_nicknames=True)
async def nickname(interaction: discord.Interaction, member: discord.Member, name: str):
    if member.id in (interaction.guild.owner_id, interaction.guild.me.id, interaction.user.id) or (
        interaction.user.id != interaction.guild.owner_id and member.top_role >= interaction.user.top_role):
        return await interaction.response.send_message("لا يمكنك تنفيذ هذا الإجراء على هذا العضو. تحقق من ترتيب الرتب.", ephemeral=True)
    try:
        await member.edit(nick=name)
        await interaction.response.send_message(f"✅ تم تغيير اسم {member.mention} إلى `{name}`")
    except Exception:
        await interaction.response.send_message("❌ لا أستطيع تغيير الاسم", ephemeral=True)

@bot.tree.command(name="addrole", description="إعطاء رتبة لعضو")
@app_commands.checks.has_permissions(manage_roles=True)
async def addrole(interaction: discord.Interaction, member: discord.Member, role: discord.Role):
    if not role_allowed(interaction, role):
        return await interaction.response.send_message("اختر رتبة عادية أدنى من رتبتك ورتبة البوت.", ephemeral=True)
    if member.id in (interaction.guild.owner_id, interaction.guild.me.id, interaction.user.id) or (
        interaction.user.id != interaction.guild.owner_id and member.top_role >= interaction.user.top_role):
        return await interaction.response.send_message("لا يمكنك تنفيذ هذا الإجراء على هذا العضو. تحقق من ترتيب الرتب.", ephemeral=True)
    try:
        await member.add_roles(role)
        await interaction.response.send_message(f"✅ تم إعطاء {member.mention} رتبة {role.mention}")
    except Exception:
        await interaction.response.send_message("❌ لا أستطيع إعطاء هذه الرتبة", ephemeral=True)

@bot.tree.command(name="removerole", description="إزالة رتبة من عضو")
@app_commands.checks.has_permissions(manage_roles=True)
async def removerole(interaction: discord.Interaction, member: discord.Member, role: discord.Role):
    if not role_allowed(interaction, role):
        return await interaction.response.send_message("اختر رتبة عادية أدنى من رتبتك ورتبة البوت.", ephemeral=True)
    if member.id in (interaction.guild.owner_id, interaction.guild.me.id, interaction.user.id) or (
        interaction.user.id != interaction.guild.owner_id and member.top_role >= interaction.user.top_role):
        return await interaction.response.send_message("لا يمكنك تنفيذ هذا الإجراء على هذا العضو. تحقق من ترتيب الرتب.", ephemeral=True)
    try:
        await member.remove_roles(role)
        await interaction.response.send_message(f"❌ تم إزالة رتبة {role.mention} من {member.mention}")
    except Exception:
        await interaction.response.send_message("❌ لا أستطيع إزالة هذه الرتبة", ephemeral=True)

@bot.tree.command(name="createrole", description="إنشاء رتبة جديدة")
@app_commands.checks.has_permissions(manage_roles=True)
async def createrole(interaction: discord.Interaction, name: str):
    try:
        role = await interaction.guild.create_role(name=name)
        await interaction.response.send_message(f"✅ تم إنشاء الرتبة {role.mention}")
    except Exception:
        await interaction.response.send_message("❌ فشل إنشاء الرتبة.", ephemeral=True)

@bot.tree.command(name="roleall", description="إعطاء رتبة لكل أعضاء السيرفر")
@app_commands.checks.has_permissions(administrator=True)
async def roleall(interaction: discord.Interaction, role: discord.Role):
    if not ordinary_role(role):
        return await interaction.response.send_message("لا يمكن توزيع رتبة بصلاحيات إدارية تلقائياً.", ephemeral=True)
    if not role_allowed(interaction, role):
        return await interaction.response.send_message("اختر رتبة عادية أدنى من رتبتك ورتبة البوت.", ephemeral=True)
    await interaction.response.defer(ephemeral=True,thinking=True)
    count = 0
    for member in interaction.guild.members:
        if not member.bot:
            try:
                await member.add_roles(role)
                count += 1
            except Exception:
                pass
    await interaction.followup.send(f"✅ تم إعطاء الرتبة {role.mention} لـ {count} عضو")

@bot.tree.command(name="dm", description="إرسال رسالة خاصة لعضو")
@app_commands.checks.has_permissions(administrator=True)
async def dm(interaction: discord.Interaction, member: discord.Member, message: str):
    try:
        await member.send(message)
        await interaction.response.send_message("✅ تم إرسال الرسالة", ephemeral=True)
    except Exception:
        await interaction.response.send_message("❌ لا يمكن إرسال رسالة لهذا العضو", ephemeral=True)

@bot.tree.command(name="announce", description="إرسال إعلان Embed")
@app_commands.checks.has_permissions(administrator=True)
async def announce(interaction: discord.Interaction, channel: discord.TextChannel, title: str, description: str):
    embed = discord.Embed(title=title, description=description, color=brand_color(interaction.guild.id), timestamp=datetime.now(timezone.utc))
    embed.set_footer(text=f"إعلان بواسطة {interaction.user}")
    await channel.send(embed=embed)
    await interaction.response.send_message("✅ تم إرسال الإعلان", ephemeral=True)

@bot.tree.command(name="warnings", description="عرض تحذيرات السيرفر أو تحذيرات عضو محدد")
@app_commands.describe(member="اتركه فارغًا لعرض التحذيرات العامة")
@app_commands.checks.has_permissions(manage_messages=True)
async def warnings_command(interaction: discord.Interaction, member: discord.Member = None):
    warnings = load_json(WARNINGS_FILE, {})
    gid = str(interaction.guild.id)
    guild_warnings = warnings.get(gid, {})
    if member is not None:
        member_warnings = guild_warnings.get(str(member.id), [])
        embed = discord.Embed(
            title="⚠️ سجل تحذيرات العضو",
            description=f"👤 **العضو:** {member.mention}\n🔢 **عدد التحذيرات:** `{len(member_warnings)}`",
            color=discord.Color.orange(), timestamp=datetime.now(timezone.utc)
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        if not member_warnings:
            embed.add_field(name="الحالة", value="✅ لا توجد تحذيرات مسجلة.", inline=False)
        else:
            for i, warning in enumerate(member_warnings[-10:][::-1], 1):
                reason = warning.get("reason", "لا يوجد سبب") if isinstance(warning, dict) else str(warning)
                date = warning.get("date", "غير معروف") if isinstance(warning, dict) else "غير معروف"
                moderator_id = warning.get("moderator_id") if isinstance(warning, dict) else None
                moderator = f"<@{moderator_id}>" if moderator_id else warning.get("moderator_name", "غير معروف") if isinstance(warning, dict) else "غير معروف"
                embed.add_field(name=f"التحذير #{i}", value=f"📝 **السبب:** {str(reason)[:150]}\n📅 **التاريخ:** `{date}`\n👮 **بواسطة:** {moderator}", inline=False)
            if len(member_warnings) > 10:
                embed.set_footer(text=f"تم عرض آخر 10 تحذيرًا من أصل {len(member_warnings)}")
        return await interaction.response.send_message(embed=embed, ephemeral=True)

    lines = []
    total = 0
    for user_id, entries in guild_warnings.items():
        if not isinstance(entries, list):
            continue
        total += len(entries)
        target = interaction.guild.get_member(int(user_id))
        mention = target.mention if target else f"<@{user_id}>"
        for warning in entries:
            reason = warning.get("reason", "لا يوجد سبب") if isinstance(warning, dict) else str(warning)
            date = warning.get("date", "غير معروف") if isinstance(warning, dict) else "غير معروف"
            lines.append((date, f"👤 {mention} — 📝 {str(reason)[:150]} — 📅 `{date}`"))
    lines.sort(key=lambda item: item[0], reverse=True)
    embed = discord.Embed(title="⚠️ سجل التحذيرات العام", color=discord.Color.orange(), timestamp=datetime.now(timezone.utc))
    embed.description = "\n".join(line for _, line in lines[:15]) if lines else "✅ لا توجد تحذيرات مسجلة في هذا السيرفر."
    embed.set_footer(text=f"إجمالي التحذيرات المسجلة: {total} • المعروض: {min(total, 15)}")
    await interaction.response.send_message(embed=embed, ephemeral=True)

@bot.tree.command(name="clearwarns", description="مسح تحذيرات عضو")
@app_commands.checks.has_permissions(administrator=True)
async def clearwarns(interaction: discord.Interaction, member: discord.Member):
    warnings = load_json(WARNINGS_FILE, {})
    gid = str(interaction.guild.id)
    if gid in warnings and str(member.id) in warnings[gid]:
        del warnings[gid][str(member.id)]
        save_json(WARNINGS_FILE, warnings)
    await interaction.response.send_message("✅ تم مسح التحذيرات")

# ==================================
# إدارة الرومات (Channels)
# ==================================

async def channel_switch(i, permission, disable):
    channel = i.channel
    if not isinstance(channel, discord.TextChannel):
        return await i.response.send_message("استخدم هذا الخيار في روم نصي.", ephemeral=True)
    posting = permission == "send_messages"
    role = i.guild.default_role
    overrides = channel.overwrites_for(role)
    key = f"{i.guild.id}:{channel.id}:{permission}"
    saved = load_json("channel_states.json")
    if disable:
        if key in saved:
            return await i.response.send_message("الشات مقفول مسبقًا." if posting else "الروم مخفي مسبقًا.", ephemeral=True)
        old = getattr(overrides, permission)
        setattr(overrides, permission, False)
    else:
        if key not in saved:
            return await i.response.send_message("لا توجد حالة سابقة محفوظة لهذا الروم. راجع الصلاحيات يدوياً.", ephemeral=True)
        setattr(overrides, permission, saved[key])
    await channel.set_permissions(role, overwrite=None if overrides.is_empty() else overrides)
    saved = load_json("channel_states.json")
    if disable:
        saved[key] = old
    else:
        saved.pop(key, None)
    save_json("channel_states.json", saved)
    if posting:
        result = "🔒 تم قفل الشات." if disable else "🔓 تم فتح الشات."
        if not disable and overrides.send_messages is False:
            result = "رجعت الصلاحيات السابقة، والشات كان مقفول من قبل."
    else:
        result = "تم إخفاء الروم." if disable else "تمت استعادة إعدادات ظهور الروم."
    await i.response.send_message(result, ephemeral=True)


@bot.tree.command(name="lock", description="قفل الروم")
@app_commands.checks.has_permissions(manage_channels=True)
async def lock(interaction: discord.Interaction):
    await channel_switch(interaction, "send_messages", True)

@bot.tree.command(name="unlock", description="فتح الروم")
@app_commands.checks.has_permissions(manage_channels=True)
async def unlock(interaction: discord.Interaction):
    await channel_switch(interaction, "send_messages", False)

@bot.tree.command(name="slowmode", description="تحديد سرعة الرسائل")
@app_commands.checks.has_permissions(manage_channels=True)
async def slowmode(interaction: discord.Interaction, seconds: int):
    if not 0 <= seconds <= 21600:
        return await interaction.response.send_message("اختر مدة بين 0 و21600 ثانية.", ephemeral=True)
    await interaction.channel.edit(slowmode_delay=seconds)
    await interaction.response.send_message(f"🐌 تم تعيين Slowmode إلى {seconds} ثانية.")

@bot.tree.command(name="hide", description="إخفاء الروم")
@app_commands.checks.has_permissions(manage_channels=True)
async def hide(interaction: discord.Interaction):
    await channel_switch(interaction, "view_channel", True)

@bot.tree.command(name="unhide", description="إظهار الروم")
@app_commands.checks.has_permissions(manage_channels=True)
async def unhide(interaction: discord.Interaction):
    await channel_switch(interaction, "view_channel", False)

# ==================================
# نظام الاقتراحات (Suggestions)
# ==================================

@bot.tree.command(name="suggestion-setup", description="إعداد روم الاقتراحات")
@app_commands.checks.has_permissions(administrator=True)
async def suggestion_setup(interaction: discord.Interaction, channel: discord.TextChannel):
    suggestion_config[str(interaction.guild.id)] = channel.id
    save_suggestions_config()
    await interaction.response.send_message(f"✅ تم تعيين روم الاقتراحات {channel.mention}", ephemeral=True)

@bot.tree.command(name="suggest", description="إرسال اقتراح")
async def suggest(interaction: discord.Interaction, suggestion: str):
    channel_id = suggestion_config.get(str(interaction.guild.id))
    if not channel_id:
        await interaction.response.send_message("❌ لم يتم إعداد روم الاقتراحات", ephemeral=True)
        return
    channel = interaction.guild.get_channel(channel_id)
    if not channel:
        await interaction.response.send_message("❌ الروم غير موجود", ephemeral=True)
        return

    embed = discord.Embed(title="💡 اقتراح جديد", description=suggestion, color=discord.Color.blue(), timestamp=datetime.now(timezone.utc))
    embed.set_author(name=interaction.user.name, icon_url=interaction.user.display_avatar.url)

    msg = await channel.send(embed=embed)
    await msg.add_reaction("✅")
    await msg.add_reaction("❌")
    await interaction.response.send_message("✅ تم إرسال اقتراحك", ephemeral=True)

# ==================================
# أوامر الحماية (Anti System)
# ==================================

@bot.tree.command(name="anti-links", description="منع الروابط")
@app_commands.checks.has_permissions(administrator=True)
async def anti_links(interaction: discord.Interaction, status: bool):
    gid = str(interaction.guild.id)
    if gid not in protection_config: protection_config[gid] = {}
    protection_config[gid]["anti_links"] = status
    save_json(PROTECTION_FILE, protection_config)
    await interaction.response.send_message(f"🔗 منع الروابط: {'مفعل ✅' if status else 'متوقف ❌'}", ephemeral=True)

@bot.tree.command(name="anti-invite", description="منع دعوات السيرفرات")
@app_commands.checks.has_permissions(administrator=True)
async def anti_invite(interaction: discord.Interaction, status: bool):
    gid = str(interaction.guild.id)
    if gid not in protection_config: protection_config[gid] = {}
    protection_config[gid]["anti_invite"] = status
    save_json(PROTECTION_FILE, protection_config)
    await interaction.response.send_message(f"🚫 منع الدعوات: {'مفعل ✅' if status else 'متوقف ❌'}", ephemeral=True)

@bot.tree.command(name="badword-add", description="إضافة كلمة ممنوعة")
@app_commands.checks.has_permissions(administrator=True)
async def badword_add(interaction: discord.Interaction, word: str):
    cfg = filter_settings(interaction.guild.id)
    word = word.strip().lower()
    if not word:
        return await interaction.response.send_message("أدخل كلمة.", ephemeral=True)
    if word not in cfg["words"]:
        cfg["words"].append(word)
    cfg["badwords"] = True
    save_json(ANTI_CONFIG_FILE, anti_config)

    await interaction.response.send_message(f"✅ تمت إضافة الكلمة `{word}`", ephemeral=True)

# ==================================
# أوامر المعلومات (Information)
# ==================================

@bot.tree.command(name="avatar", description="عرض صورة العضو")
async def avatar(interaction: discord.Interaction, member: discord.Member = None):
    member = member or interaction.user
    embed = discord.Embed(title=f"🖼️ صورة {member.name}", color=discord.Color.blue())
    embed.set_image(url=member.display_avatar.url)
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="userinfo", description="عرض معلومات العضو")
async def userinfo(interaction: discord.Interaction, member: discord.Member = None):
    member = member or interaction.user
    embed = discord.Embed(title=f"👤 معلومات {member}", color=discord.Color.blurple())
    embed.add_field(name="🆔 ID", value=member.id, inline=False)
    embed.add_field(name="📅 دخل السيرفر", value=member.joined_at.strftime("%Y-%m-%d") if member.joined_at else "غير معروف", inline=False)
    embed.add_field(name="🎭 الرتب", value=" ".join([r.mention for r in member.roles[1:]]) or "لا يوجد", inline=False)
    embed.set_thumbnail(url=member.display_avatar.url)
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="serverinfo", description="عرض معلومات السيرفر")
async def serverinfo(interaction: discord.Interaction):
    guild = interaction.guild
    embed = discord.Embed(title=f"🏠 معلومات {guild.name}", color=discord.Color.green())
    embed.add_field(name="👥 الأعضاء", value=guild.member_count)
    embed.add_field(name="📁 الرومات", value=len(guild.channels))
    embed.add_field(name="🎭 الرتب", value=len(guild.roles))
    embed.set_thumbnail(url=guild.icon.url if guild.icon else None)
    await interaction.response.send_message(embed=embed)

# ==================================
# أوامر الرسائل (Say & Embed)
# ==================================

@bot.tree.command(name="say", description="جعل البوت يرسل رسالة")
@app_commands.checks.has_permissions(administrator=True)
async def say(interaction: discord.Interaction, message: str):
    await interaction.response.send_message("✅ تم الإرسال", ephemeral=True)
    await interaction.channel.send(message)

@bot.tree.command(name="embed", description="إرسال رسالة Embed من البوت")
@app_commands.checks.has_permissions(administrator=True)
async def embed_command(interaction: discord.Interaction, title: str, description: str):
    embed = discord.Embed(title=title, description=description, color=brand_color(interaction.guild.id), timestamp=datetime.now(timezone.utc))
    await interaction.response.send_message("✅ تم إرسال الـ Embed", ephemeral=True)
    await interaction.channel.send(embed=embed)

# ==================================
# أوامر المساعدة (Help)
# ==================================

@bot.tree.command(name="ping", description="سرعة استجابة البوت")
async def ping(interaction: discord.Interaction):
    latency = round(bot.latency * 1000)
    await interaction.response.send_message(f"🏓 Pong! `{latency}ms`")

def register_panel(view, record, *, legacy=False):
    # Older dynamic panels and reviews have unique custom IDs but no message ID.
    raw = record.get("message_id")
    if raw is None and legacy:
        bot.add_view(view)
        return
    message_id = int(raw)
    if message_id <= 0:
        raise ValueError("Invalid panel message ID")
    bot.add_view(view, message_id=message_id)


@bot.event
async def setup_hook():
    # Register once before gateway traffic, including interactions before READY.
    bot.add_view(VerificationPanelView())
    onix_tickets.register_ticket_views(bot)

    for gid, records in applications_data.items():
        if not isinstance(records, list):
            continue
        for record in records:
            try:
                if record.get("status") == "pending":
                    view = ApplicationControlView(int(record["user_id"]), int(record["id"]))
                    register_panel(view, record, legacy=True)
            except Exception:
                logging.exception("Cannot restore application in guild %s", gid)

    for item in persistent_panels:
        try:
            if item.get("type") == "application":
                register_panel(ApplicationSelectView(item["guild_id"]), item)
            elif item.get("type") == "reaction_role":
                register_panel(ReactionRoleView(int(item["role_id"])), item)
        except Exception:
            logging.exception("Cannot restore application or role panel")

    for item in general_panels:
        try:
            if "button_name" in item:
                register_panel(LegacyGeneralPanelView(
                    item["button_name"], item.get("button_emoji"),
                    item["button_description"], item.get("color")
                ), item)
            elif item.get("id") and item.get("buttons"):
                register_panel(GeneralPanelView(item), item, legacy=True)
        except Exception:
            logging.exception("Cannot restore general panel")


@bot.event
async def on_ready():
    print(f"🤖 Bot Online: {bot.user}")
    shortcuts.start()
    if not getattr(bot, "giveaway_task", None) or bot.giveaway_task.done():
        bot.giveaway_task = asyncio.create_task(restore_draws())

    # المزامنة مع سيرفرات الديسكورد
    if getattr(bot, "commands_synced", False):
        return
    try:
        await bot.tree.sync()
        bot.commands_synced = True
        print("✅ Synced Slash Commands successfully.")
    except Exception as e:
        print(f"Sync error: {e}")

# معالجة أخطاء الصلاحيات العامة لأوامر Slash
@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    await dashboard_ui.report_error(interaction, error)



# ============================================================
# 🚀 ONIX MEGA EXTENSION — SQLite / Logs / Economy
# ============================================================

MEGA_DB = os.getenv("MEGA_DB_FILE", "mega_bot.db")
_mega_db_lock = threading.Lock()

def mega_db():
    con = sqlite3.connect(MEGA_DB, timeout=30)
    con.row_factory = sqlite3.Row
    return con

def mega_init_db():
    with _mega_db_lock:
        con = mega_db()
        cur = con.cursor()
        cur.executescript("""
        CREATE TABLE IF NOT EXISTS guild_settings (
            guild_id INTEGER PRIMARY KEY,
            log_message_channel_id INTEGER,
            log_member_channel_id INTEGER,
            log_mod_channel_id INTEGER,
            log_command_channel_id INTEGER,
            automod_enabled INTEGER DEFAULT 0,
            spam_limit INTEGER DEFAULT 5,
            spam_window INTEGER DEFAULT 8
        );
        CREATE TABLE IF NOT EXISTS autoreplies (
            guild_id INTEGER,
            trigger TEXT,
            response TEXT,
            PRIMARY KEY(guild_id, trigger)
        );
        CREATE TABLE IF NOT EXISTS economy (
            guild_id INTEGER,
            user_id INTEGER,
            balance INTEGER DEFAULT 0,
            last_daily INTEGER DEFAULT 0,
            PRIMARY KEY(guild_id, user_id)
        );
        CREATE TABLE IF NOT EXISTS shop (
            guild_id INTEGER,
            item TEXT,
            price INTEGER,
            PRIMARY KEY(guild_id, item)
        );
        CREATE TABLE IF NOT EXISTS inventory (
            guild_id INTEGER,
            user_id INTEGER,
            item TEXT,
            amount INTEGER DEFAULT 0,
            PRIMARY KEY(guild_id, user_id, item)
        );
        CREATE TABLE IF NOT EXISTS giveaways (
            message_id INTEGER PRIMARY KEY,
            guild_id INTEGER,
            channel_id INTEGER,
            prize TEXT,
            winners INTEGER,
            end_at INTEGER,
            host_id INTEGER,
            ended INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS moderation_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER,
            user_id INTEGER,
            moderator_id INTEGER,
            action TEXT,
            reason TEXT,
            created_at INTEGER
        );
        CREATE TABLE IF NOT EXISTS automod_violations (
            guild_id INTEGER,
            user_id INTEGER,
            violations INTEGER DEFAULT 0,
            last_violation INTEGER DEFAULT 0,
            PRIMARY KEY(guild_id, user_id)
        );
        """)
        con.commit()
        con.close()

mega_init_db()

# إضافة أعمدة جديدة تلقائيًا لقواعد البيانات القديمة بدون حذف بياناتها.
def mega_migrate_schema():
    con = mega_db()
    existing = {row[1] for row in con.execute("PRAGMA table_info(guild_settings)").fetchall()}
    additions = {
        "evidence_channel_id": "INTEGER",
    }
    for name, typ in additions.items():
        if name not in existing:
            con.execute(f"ALTER TABLE guild_settings ADD COLUMN {name} {typ}")
    con.commit()
    con.close()

mega_migrate_schema()

def mega_setting(guild_id, key, default=None):
    con = mega_db()
    row = con.execute("SELECT * FROM guild_settings WHERE guild_id=?", (guild_id,)).fetchone()
    con.close()
    return row[key] if row and key in row.keys() and row[key] is not None else default

def mega_set_settings(guild_id, **values):
    con = mega_db()
    con.execute("INSERT OR IGNORE INTO guild_settings(guild_id) VALUES(?)", (guild_id,))
    for key, value in values.items():
        con.execute(f"UPDATE guild_settings SET {key}=? WHERE guild_id=?", (value, guild_id))
    con.commit()
    con.close()

def mega_embed(title, description="", color=discord.Color.blurple(), image=None, thumbnail=None):
    e = discord.Embed(title=title, description=description, color=color,
                      timestamp=datetime.now(timezone.utc))
    if image:
        e.set_image(url=image)
    if thumbnail:
        e.set_thumbnail(url=thumbnail)
    return e

async def mega_log(guild, kind, title, description, color=discord.Color.blurple(), channel_override=None):
    if channel_override is not None:
        channel = channel_override
    else:
        key = {
            "message": "log_message_channel_id",
            "member": "log_member_channel_id",
            "mod": "log_mod_channel_id",
            "command": "log_command_channel_id",
        }.get(kind)
        if not key:
            return
        cid = mega_setting(guild.id, key)
        channel = guild.get_channel(cid) if cid else None
    if channel and not channel.permissions_for(guild.default_role).view_channel:
        try:
            await channel.send(embed=mega_embed(title, description, color))
        except Exception:
            pass


@bot.tree.command(name="logs-setup", description="إعداد لوقات مستقلة للرسائل والأعضاء والإدارة والأوامر")
@app_commands.checks.has_permissions(administrator=True)
async def mega_logs_setup(
    interaction: discord.Interaction,
    message_logs: discord.TextChannel = None,
    member_logs: discord.TextChannel = None,
    moderation_logs: discord.TextChannel = None,
    command_logs: discord.TextChannel = None
):
    supplied = {"message": message_logs, "member": member_logs, "mod": moderation_logs, "command": command_logs}
    updates = {f"log_{k}_channel_id": c.id for k,c in supplied.items() if c}
    if any(c and c.permissions_for(interaction.guild.default_role).view_channel for c in supplied.values()):
        return await interaction.response.send_message("اختر قنوات خاصة بالإدارة للسجلات.", ephemeral=True)
    if updates:
        mega_set_settings(interaction.guild.id, **updates)
    message_logs, member_logs, moderation_logs, command_logs = [
        interaction.guild.get_channel(mega_setting(interaction.guild.id, f"log_{k}_channel_id")) for k in supplied]


    e = mega_embed("📚 تم إعداد اللوقات",
                   "تم حفظ إعدادات اللوقات بشكل مستقل لكل سيرفر.")
    for name, ch in [
        ("📝 الرسائل", message_logs), ("👥 الأعضاء", member_logs),
        ("🛡️ الإدارة", moderation_logs),
        ("⚡ الأوامر", command_logs)
    ]:
        e.add_field(name=name, value=ch.mention if ch else "غير مفعل", inline=True)
    await interaction.response.send_message(embed=e, ephemeral=True)

@bot.listen("on_message_delete")
async def mega_message_delete(message):
    if message.guild and not message.author.bot:
        content = message.content[:1500] or "رسالة بدون نص / تحتوي مرفقات فقط"
        await mega_log(message.guild, "message", "🗑️ حذف رسالة",
                        f"👤 **العضو:** {message.author.mention}\n📢 **الروم:** {message.channel.mention}\n💬 **المحتوى:** {content}",
                        discord.Color.red())

@bot.listen("on_message_edit")
async def mega_message_edit(before, after):
    if before.guild and not before.author.bot and before.content != after.content:
        e = mega_embed("✏️ تعديل رسالة",
                        f"👤 **العضو:** {before.author.mention}\n📢 **الروم:** {before.channel.mention}\n\n"
                        f"**قبل:** {before.content[:700] or 'فارغ'}\n"
                        f"**بعد:** {after.content[:700] or 'فارغ'}",
                        discord.Color.orange())
        cid = mega_setting(before.guild.id, "log_message_channel_id")
        ch = before.guild.get_channel(cid) if cid else None
        if ch and not ch.permissions_for(before.guild.default_role).view_channel:
            try: await ch.send(embed=e)
            except Exception: pass

@bot.listen("on_member_join")
async def mega_member_join(member):
    await mega_log(member.guild, "member", "📥 دخول عضو",
                    f"👤 {member.mention}\n🆔 `{member.id}`\n👥 العدد: `{member.guild.member_count}`",
                    discord.Color.green())

@bot.listen("on_member_remove")
async def mega_member_leave(member):
    await mega_log(member.guild, "member", "📤 خروج عضو",
                    f"👤 **{member}**\n🆔 `{member.id}`",
                    discord.Color.dark_red())

@bot.listen("on_interaction")
async def mega_command_log(interaction):
    if interaction.guild and interaction.type == discord.InteractionType.application_command:
        try:
            name = interaction.data.get("name", "unknown")
            await mega_log(interaction.guild, "command", "⚡ استخدام أمر",
                            f"👤 {interaction.user.mention}\n🔧 `/{name}`\n📢 {interaction.channel.mention}",
                            discord.Color.blurple())
        except Exception:
            pass

@bot.tree.command(name="evidence-setup", description="تحديد روم دلائل الإدارة")
@app_commands.checks.has_permissions(administrator=True)
async def evidence_setup(interaction: discord.Interaction, channel: discord.TextChannel):
    if channel.permissions_for(interaction.guild.default_role).view_channel:
        return await interaction.response.send_message("اختر قناة خاصة بالإدارة.", ephemeral=True)
    mega_set_settings(interaction.guild.id, evidence_channel_id=channel.id)
    await interaction.response.send_message(
        embed=mega_embed("📁 تم إعداد دلائل الإدارة", f"كل أدلة الإدارة الجديدة ستظهر في {channel.mention}.", discord.Color.green()),
        ephemeral=True
    )

# ------------------------- AUTO REPLIES + AUTOMOD -------------------------

@bot.tree.command(name="autoreply-add", description="إضافة رد تلقائي")
@app_commands.checks.has_permissions(administrator=True)
async def autoreply_add(interaction: discord.Interaction, trigger: str, response: str):
    con=mega_db(); con.execute("INSERT OR REPLACE INTO autoreplies VALUES(?,?,?)",(interaction.guild.id,trigger.lower(),response)); con.commit(); con.close()
    await interaction.response.send_message(embed=mega_embed("🤖 تمت إضافة الرد التلقائي", f"🔑 `{trigger}`\n💬 {response}", discord.Color.green()), ephemeral=True)

@bot.tree.command(name="autoreply-remove", description="حذف رد تلقائي")
@app_commands.checks.has_permissions(administrator=True)
async def autoreply_remove(interaction: discord.Interaction, trigger: str):
    con=mega_db(); con.execute("DELETE FROM autoreplies WHERE guild_id=? AND trigger=?",(interaction.guild.id,trigger.lower())); con.commit(); con.close()
    await interaction.response.send_message("🗑️ تم حذف رد تلقائي.", ephemeral=True)

@bot.tree.command(name="automod", description="إعداد حماية السبام والروابط والتكرار مع ميوت متدرج")
@app_commands.checks.has_permissions(administrator=True)
async def automod(interaction: discord.Interaction, enabled: bool=True, limit: int=5, window: int=8):
    limit=max(2,min(limit,20)); window=max(3,min(window,30))
    mega_set_settings(interaction.guild.id, automod_enabled=int(enabled), spam_limit=limit, spam_window=window)
    await interaction.response.send_message(embed=mega_embed(
        "🛡️ إعداد AutoMod",
        f"الحالة: {'🟢 مفعّل' if enabled else '🔴 متوقف'}\n"
        f"📨 السبام: `{limit}` رسائل خلال `{window}` ثوانٍ\n"
        "🔗 إعدادات الروابط والدعوات مستقلة\n"
        "⏱️ راجع مدة العقوبة من لوحة الحماية.",
        discord.Color.green() if enabled else discord.Color.red()), ephemeral=True)

_mega_spam_cache = {}
_mega_repeat_cache = {}
_MEGA_URL_RE = re.compile(r"(?:https?://|www\.|discord\.gg/|discord\.com/invite/|t\.me/|bit\.ly/|tinyurl\.com/)", re.I)

def mega_timeout_minutes(violations: int) -> int:
    # 5, 10, 20, 40... capped at Discord's 28-day timeout limit.
    return min(5 * (2 ** max(0, violations - 1)), 40320)

def mega_record_violation(guild_id: int, user_id: int) -> int:
    con=mega_db()
    now=int(time.time())
    con.execute("INSERT OR IGNORE INTO automod_violations(guild_id,user_id,violations,last_violation) VALUES(?,?,0,0)",(guild_id,user_id))
    con.execute("UPDATE automod_violations SET violations=violations+1,last_violation=? WHERE guild_id=? AND user_id=?",(now,guild_id,user_id))
    row=con.execute("SELECT violations FROM automod_violations WHERE guild_id=? AND user_id=?",(guild_id,user_id)).fetchone()
    con.commit(); con.close()
    return int(row["violations"]) if row else 1

async def mega_apply_automod(message, reason: str):
    if not message.guild or message.author.bot or has_mod_permission(message.author):
        return False
    violations=mega_record_violation(message.guild.id,message.author.id)
    cfg = filter_settings(message.guild.id)
    base = cfg.get("minutes", 5)
    minutes = min(40320, base * (2 ** min(14, violations-1) if cfg.get("escalate", True) else 1))
    try: await message.delete()
    except Exception: pass
    try:
        if minutes:
            await message.author.timeout(timedelta(minutes=minutes), reason=f"AutoMod: {reason}")
    except Exception:
        return True
    await message.channel.send(embed=mega_embed(
        "🛡️ AutoMod",
        f"👤 {message.author.mention}\n"
        f"⚠️ السبب: **{reason}**\n"
        f"🔢 المخالفة رقم: `{violations}`\n"
        f"⏱️ الميوت: `{minutes} دقيقة`",
        discord.Color.red(), thumbnail=message.author.display_avatar.url), delete_after=10)
    await mega_log(message.guild,"mod","🛡️ AutoMod",
                    f"👤 {message.author.mention}\n⚠️ {reason}\n🔢 المخالفة: `{violations}`\n⏱️ الميوت: `{minutes} دقيقة`",discord.Color.red())
    return True

async def mega_message_listener(message):
    if not message.guild or message.author.bot:
        return
    gid=message.guild.id

    cfg = filter_settings(gid)
    if not cfg.get("reply_enabled", True) or (cfg.get("reply_channel") and cfg["reply_channel"] != message.channel.id):
        return
    if cfg.get("reply_role") and not message.author.get_role(cfg["reply_role"]):
        return
    con=mega_db(); rows=con.execute("SELECT trigger,response FROM autoreplies WHERE guild_id=?",(gid,)).fetchall(); con.close()
    content=message.content.lower().strip()
    for row in rows:
        if row["trigger"] and row["trigger"] in content:
            try: await message.channel.send(row["response"], allowed_mentions=discord.AllowedMentions.none())
            except Exception: pass
            break

async def spam_check(message):
    gid,uid = message.guild.id,message.author.id

    now=time.time(); key=(gid,uid)
    bucket=_mega_spam_cache.setdefault(key,[])
    window=int(mega_setting(gid,"spam_window",8))
    bucket[:]=[t for t in bucket if now-t <= window]
    bucket.append(now)
    if len(bucket)>=int(mega_setting(gid,"spam_limit",5)):
        _mega_spam_cache[key]=[]
        return await mega_apply_automod(message,"سبام سريع")

    rep=_mega_repeat_cache.get(key)
    if rep and rep["content"]==message.content and now-rep["time"]<10:
        rep["count"]+=1
    else:
        _mega_repeat_cache[key]={"content":message.content,"time":now,"count":1}
    rep=_mega_repeat_cache[key]
    if message.content and rep["count"]>=filter_settings(gid).get("repeat",3):
        rep["count"]=0
        return await mega_apply_automod(message,"تكرار نفس الرسالة")
    return False

# ------------------------- ECONOMY -------------------------

def economy_row(gid, uid):
    con=mega_db()
    con.execute("INSERT OR IGNORE INTO economy(guild_id,user_id,balance,last_daily) VALUES(?,?,0,0)",(gid,uid))
    con.commit()
    row=con.execute("SELECT * FROM economy WHERE guild_id=? AND user_id=?",(gid,uid)).fetchone()
    con.close()
    return row

@bot.tree.command(name="balance", description="عرض رصيدك أو رصيد عضو")
async def balance(interaction: discord.Interaction, member: discord.Member = None):
    member=member or interaction.user
    row=economy_row(interaction.guild.id,member.id)
    e=mega_embed("💰 الرصيد",f"👤 {member.mention}\n💵 **{row['balance']:,}** عملة",discord.Color.gold(),thumbnail=member.display_avatar.url)
    await interaction.response.send_message(embed=e)

@bot.tree.command(name="daily", description="استلام المكافأة اليومية")
async def daily(interaction: discord.Interaction):
    gid,uid=interaction.guild.id,interaction.user.id
    row=economy_row(gid,uid); now=int(time.time())
    if now-row["last_daily"]<86400:
        remain=86400-(now-row["last_daily"])
        return await interaction.response.send_message(f"⏳ عد بعد `{remain//3600}س {(remain%3600)//60}د`.",ephemeral=True)
    amount=filter_settings(gid).get("daily") or random.randint(100,300)
    con=mega_db(); con.execute("UPDATE economy SET balance=balance+?,last_daily=? WHERE guild_id=? AND user_id=?",(amount,now,gid,uid)); con.commit(); con.close()
    await interaction.response.send_message(embed=mega_embed("🎁 المكافأة اليومية",f"ربحت **{amount:,}** عملة 💰",discord.Color.gold()))

@bot.tree.command(name="pay", description="تحويل عملات إلى عضو")
async def pay(interaction: discord.Interaction, member: discord.Member, amount: int):
    if member.bot or member.id==interaction.user.id or not 1<=amount<=10**12:
        return await interaction.response.send_message("❌ اختر عضوًا صالحًا ومبلغًا أكبر من صفر.",ephemeral=True)
    sender=economy_row(interaction.guild.id,interaction.user.id)
    if sender["balance"]<amount:
        return await interaction.response.send_message("❌ رصيدك غير كافٍ.",ephemeral=True)
    economy_row(interaction.guild.id,member.id)
    con=mega_db()
    con.execute("UPDATE economy SET balance=balance-? WHERE guild_id=? AND user_id=?",(amount,interaction.guild.id,interaction.user.id))
    con.execute("UPDATE economy SET balance=balance+? WHERE guild_id=? AND user_id=?",(amount,interaction.guild.id,member.id))
    con.commit(); con.close()
    record_event(interaction,"تحويل",member,str(amount))
    await interaction.response.send_message(embed=mega_embed("💸 تم التحويل",f"{interaction.user.mention} ➜ {member.mention}\n💰 المبلغ: **{amount:,}**",discord.Color.green()))

def shop_safe_role(role):
    if not ordinary_role(role):
        return False
    verification=get_verification_config().get(str(role.guild.id),{})
    if role.id in (verification.get("verified_role_id"),verification.get("unverified_role_id")):
        return False
    onix_tickets.bind(role.guild)
    return not any(role.id in setting.get("staff_roles",[]) for setting in onix_tickets.db()["tickets"].values())


@bot.tree.command(name="shop", description="تصفح المتجر واشترِ بعملات السيرفر")
async def shop(interaction: discord.Interaction):
    await onix_store.Screen(store,interaction).catalog(interaction,first=True)


# ------------------------- ADMIN EVIDENCE -------------------------

def evidence_channel(guild):
    cid=mega_setting(guild.id,"evidence_channel_id")
    return guild.get_channel(cid) if cid else None

async def send_admin_evidence(interaction, action_name, member, reason, image=None, duration=None, image_url=None):
    channel=evidence_channel(interaction.guild)
    reply=interaction.response.send_message
    if not channel or channel.permissions_for(interaction.guild.default_role).view_channel:
        return await reply("حدّد روم دلائل خاص من الموقع أو عبر /logs ثم تحديد روم دلائل الإدارة.", ephemeral=True)
    if not reason.strip() or len(reason)>1000 or len(duration or "")>80:
        return await reply("اكتب سببًا حتى 1000 حرف ومدة حتى 80 حرفًا.",ephemeral=True)
    if image and image_url:
        return await reply("اختر ملفًا أو رابطًا فقط.",ephemeral=True)
    if image_url and (len(image_url)>2048 or not re.fullmatch(r"https?://[^/\s?#]+/[^\s]+",image_url)):
        return await reply("أدخل رابط صورة مباشر.",ephemeral=True)
    if image and (image.content_type not in onix_tickets.IMAGE_TYPES or image.size>interaction.guild.filesize_limit):
        return await reply("اختر صورة PNG أو JPG أو GIF أو WebP ضمن حد السيرفر.",ephemeral=True)
    await interaction.response.defer(ephemeral=True,thinking=True)
    e=mega_embed("📁 دليل إداري • "+action_name,color=discord.Color.blurple())
    e.set_thumbnail(url=member.display_avatar.url)
    e.add_field(name="العضو",value=f"{member.mention}\n`{member.id}`")
    e.add_field(name="الإداري",value=f"{interaction.user.mention}\n`{interaction.user.id}`")
    if duration:
        e.add_field(name="المدة",value=duration)
    e.add_field(name="السبب",value=reason.strip(),inline=False)
    e.set_footer(text="ONIX • توثيق فقط")
    kwargs={}
    try:
        if image:
            filename="evidence."+onix_tickets.IMAGE_TYPES[image.content_type]
            kwargs["file"]=await image.to_file(filename=filename)
            image_url="attachment://"+filename
        if image_url:
            e.set_image(url=image_url)
        if channel.permissions_for(interaction.guild.default_role).view_channel or evidence_channel(interaction.guild)!=channel:
            return await interaction.followup.send("تغير روم الدلائل، أعد المحاولة.",ephemeral=True)
        sent=await channel.send(embed=e,allowed_mentions=discord.AllowedMentions.none(),**kwargs)
    except discord.HTTPException:
        return await interaction.followup.send("تعذّر حفظ الدليل. راجع الصورة وصلاحيات إرسال الملفات في روم الدلائل.",ephemeral=True)
    await interaction.followup.send(f"تم حفظ [الدليل]({sent.jump_url}) في {channel.mention} دون تنفيذ عقوبة.",ephemeral=True)

@bot.tree.command(name="evidence-time", description="حفظ دليل تايم على عضو")
@app_commands.checks.has_permissions(moderate_members=True)
async def evidence_time(interaction: discord.Interaction, member: discord.Member, reason: str, duration: str="غير محدد", image: discord.Attachment=None, image_url: str=None):
    await send_admin_evidence(interaction,"TIME / تايم",member,reason,image,duration,image_url=image_url)

@bot.tree.command(name="evidence-warn", description="حفظ دليل تحذير على عضو")
@app_commands.checks.has_permissions(manage_messages=True)
async def evidence_warn(interaction: discord.Interaction, member: discord.Member, reason: str, image: discord.Attachment=None, image_url: str=None):
    await send_admin_evidence(interaction,"WARN / تحذير",member,reason,image,image_url=image_url)

@bot.tree.command(name="evidence-ban", description="حفظ دليل باند على عضو")
@app_commands.checks.has_permissions(ban_members=True)
async def evidence_ban(interaction: discord.Interaction, member: discord.Member, reason: str, image: discord.Attachment=None, image_url: str=None):
    await send_admin_evidence(interaction,"BAN / باند",member,reason,image,image_url=image_url)

@bot.tree.command(name="evidence-kick", description="حفظ دليل كيك على عضو")
@app_commands.checks.has_permissions(kick_members=True)
async def evidence_kick(interaction: discord.Interaction, member: discord.Member, reason: str, image: discord.Attachment=None, image_url: str=None):
    await send_admin_evidence(interaction,"KICK / كيك",member,reason,image,image_url=image_url)



# ------------------------- GIVEAWAYS -------------------------

async def restore_draws():
    while not bot.is_closed():
        await bot.wait_until_ready()
        try:
            with closing(mega_db()) as con:
                due = con.execute("SELECT message_id FROM giveaways WHERE ended=0 AND end_at<=?",(int(time.time()),)).fetchall()
            for row in due:
                await mega_finish_giveaway(row["message_id"])
        except Exception as exc:
            save_error(exc)
        await asyncio.sleep(10)


async def mega_finish_giveaway(message_id):
    con=mega_db(); row=con.execute("SELECT * FROM giveaways WHERE message_id=?",(message_id,)).fetchone(); con.close()
    if not row or row["ended"] or row["end_at"] > time.time(): return
    channel=bot.get_channel(row["channel_id"])
    if not channel: return
    try: msg=await channel.fetch_message(message_id)
    except discord.NotFound:
        with closing(mega_db()) as con,con:
            con.execute("UPDATE giveaways SET ended=1 WHERE message_id=?",(message_id,))
        return
    except discord.HTTPException: return
    reaction=discord.utils.get(msg.reactions,emoji="🎉")
    users=[]
    if reaction:
        try: users=[u async for u in reaction.users() if not u.bot]
        except discord.HTTPException: return
    winners=random.sample(users,min(row["winners"],len(users))) if users else []
    text=", ".join(u.mention for u in winners) if winners else "لا يوجد فائزون."
    e=mega_embed("🎉 انتهى القيف أواي",f"🎁 الجائزة: **{row['prize']}**\n🏆 الفائزون: {text}",discord.Color.gold())
    try: await msg.edit(embed=e)
    except discord.HTTPException: return
    con=mega_db(); con.execute("UPDATE giveaways SET ended=1 WHERE message_id=?",(message_id,)); con.commit(); con.close()
    await mega_log(channel.guild,"command","🎉 انتهاء Giveaway",f"🎁 {row['prize']}\n🏆 {text}",discord.Color.gold())

@bot.tree.command(name="giveaway", description="إنشاء قيف أواي بمدة مثل 30s أو 5m أو 2h أو 1d")
@app_commands.checks.has_permissions(manage_guild=True)
async def giveaway(interaction: discord.Interaction, prize: str, duration: str, winners: int=1, image: str=None):
    try:
        duration_seconds = parse_duration(duration)
    except ValueError as exc:
        return await interaction.response.send_message(f"❌ {exc}", ephemeral=True)
    if duration_seconds > 31536000 or len(prize)>500:
        return await interaction.response.send_message("الحد سنة واحدة و500 حرف للجائزة.",ephemeral=True)
    if winners<=0 or winners>20:
        return await interaction.response.send_message("❌ عدد الفائزين يجب أن يكون بين 1 و20.",ephemeral=True)
    end=int(time.time())+duration_seconds
    e=mega_embed("🎉 GIVEAWAY",f"🎁 **الجائزة:** {prize}\n⏳ **ينتهي:** <t:{end}:R>\n🏆 **عدد الفائزين:** `{winners}`\n\nاضغط 🎉 للدخول!",discord.Color.gold(),image=image)
    e.set_footer(text=f"بدأ بواسطة {interaction.user}")
    await interaction.response.defer(ephemeral=True,thinking=True)
    msg=await interaction.channel.send(embed=e)
    try:
        await msg.add_reaction("🎉")
    except discord.HTTPException:
        await msg.edit(embed=mega_embed("تعذر بدء الفعالية","صلاحية إضافة التفاعلات غير متاحة."))
        return await interaction.followup.send("راجع صلاحية إضافة التفاعلات.",ephemeral=True)
    con=mega_db(); con.execute("INSERT OR REPLACE INTO giveaways VALUES(?,?,?,?,?,?,?,0)",
                               (msg.id,interaction.guild.id,interaction.channel.id,prize,winners,end,interaction.user.id)); con.commit(); con.close()
    await interaction.followup.send("تم إنشاء الفعالية.",ephemeral=True)


@bot.tree.command(name="giveaway-reroll", description="إعادة سحب قيف أواي منتهي")
@app_commands.checks.has_permissions(manage_guild=True)
async def giveaway_reroll(interaction: discord.Interaction, message_id: str):
    try: mid=int(message_id)
    except: return await interaction.response.send_message("❌ Message ID غير صحيح.",ephemeral=True)
    con=mega_db(); row=con.execute("SELECT * FROM giveaways WHERE message_id=?",(mid,)).fetchone(); con.close()
    if not row or row["guild_id"] != interaction.guild.id or not row["ended"]: return await interaction.response.send_message("❌ اختر قيف أواي منتهياً في هذا السيرفر.",ephemeral=True)
    ch=interaction.guild.get_channel(row["channel_id"])
    if not ch: return await interaction.response.send_message("❌ الروم غير موجود.",ephemeral=True)
    try: msg=await ch.fetch_message(mid)
    except: return await interaction.response.send_message("❌ الرسالة غير موجودة.",ephemeral=True)
    reaction=discord.utils.get(msg.reactions,emoji="🎉"); users=[]
    if reaction:
        try: users=[u async for u in reaction.users() if not u.bot]
        except: pass
    winners=random.sample(users,min(row["winners"],len(users))) if users else []
    text=", ".join(u.mention for u in winners) if winners else "لا يوجد فائز جديد."
    await interaction.response.send_message(embed=mega_embed("🔄 إعادة السحب",f"🎁 {row['prize']}\n🏆 {text}",discord.Color.gold()))

# ------------------------- BAN / KICK AUDIT LOG HELPERS -------------------------

@bot.listen("on_member_ban")
async def mega_member_ban(guild, user):
    await mega_log(guild,"mod","🔨 حظر عضو",f"👤 {user.mention if hasattr(user,'mention') else user}\n🆔 `{user.id}`",discord.Color.red())

@bot.listen("on_member_unban")
async def mega_member_unban(guild, user):
    await mega_log(guild,"mod","🔓 فك حظر عضو",f"👤 {user}\n🆔 `{user.id}`",discord.Color.green())

# إعادة إضافة الـ Views بعد إعادة تشغيل البوت

extra_commands = {}


def extra(name, description, permission="administrator"):
    def register(func):
        if permission:
            func = app_commands.checks.has_permissions(**{permission: True})(func)
        command = app_commands.command(name=name, description=description)(func)
        extra_commands[name] = command
        return command
    return register


async def private(i, text):
    await i.response.send_message(text[:1950], ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


def record_event(i, action, member, reason):
    with closing(mega_db()) as con, con:
        con.execute("INSERT INTO moderation_history(guild_id,user_id,moderator_id,action,reason,created_at) VALUES(?,?,?,?,?,?)",
                    (i.guild.id, member.id, i.user.id, action, reason, int(time.time())))


@extra("review-team","اختيار رتبة مراجعة التقديمات")
async def review_team(i: discord.Interaction, role: discord.Role):
    if not role_allowed(i,role):
        return await private(i,"اختر رتبة مخصصة للمراجعين.")
    application_config.setdefault(str(i.guild.id),{})["review_role"] = role.id
    save_all_applications()
    await private(i,f"رتبة المراجعة {role.mention}، تأكد من وصولها لروم النتائج.")


@extra("applications-open","فتح أو إغلاق استقبال الطلبات")
async def applications_toggle(i: discord.Interaction, enabled: bool):
    application_config.setdefault(str(i.guild.id),{})["enabled"] = enabled
    save_all_applications()
    await private(i, "التقديم مفتوح." if enabled else "التقديم مغلق.")


@extra("gate","تقييد روم عام واحد للموثقين")
async def gate(i: discord.Interaction, channel: discord.TextChannel):
    settings = get_verification_config().get(str(i.guild.id),{})
    role = i.guild.get_role(settings.get("verified_role_id"))
    if not ordinary_role(role) or channel.id == settings.get("channel_id") or not channel.permissions_for(i.guild.default_role).view_channel:
        return await private(i,"اختر روماً عاماً غير روم التحقق بعد إعداد الرتب.")
    await i.response.defer(ephemeral=True,thinking=True)
    for target, allow in [(role,True),(i.guild.default_role,False)]:
        ow = channel.overwrites_for(target)
        ow.view_channel = allow
        await channel.set_permissions(target,overwrite=ow)
    await i.followup.send("تم التقييد. راجع استثناءات الرتب الأخرى في الروم.",ephemeral=True)


@extra("verify-preview","معاينة أسئلة التحقق دون تغيير الرتب")
async def verification_preview(i: discord.Interaction):
    qs = get_verification_config().get(str(i.guild.id),{}).get("questions",[])
    await private(i,random.choice(qs)["question"] if qs else "مثال لسؤال افتراضي • 12 + 19")


@extra("welcome-style","تخصيص الترحيب وتفعيله أو إيقافه")
async def welcome_style(i: discord.Interaction, enabled: bool, avatar: bool=True, color: str=None, image: str=None, upload: discord.Attachment=None):
    data = welcome_config.get(str(i.guild.id))
    if not data:
        return await private(i,"حدد روم الترحيب أولاً.")
    if image and upload:
        return await private(i,"اختر رابطاً أو ملفاً واحداً.")
    if color and not re.fullmatch(r"#?[a-fA-F0-9]{6}",color):
        return await private(i,"مثال للون #5577FF")
    if upload:
        ext = {"image/png":"png","image/jpeg":"jpg","image/webp":"webp","image/gif":"gif"}.get(upload.content_type)
        if not ext or upload.size > i.guild.filesize_limit:
            return await private(i,"اختر صورة صالحة ضمن حجم ملفات السيرفر.")
        target = Path("welcome_images") / f"{i.guild.id}.{ext}"
        target.parent.mkdir(exist_ok=True)
        raw = await upload.read()
        target.write_bytes(raw)
        data["file_ext"]=ext
        data.pop("image",None)
    if image:
        data.pop("file_ext",None)
    data.update(enabled=enabled,avatar=avatar)
    if color:
        data["color"]=color
    if image:
        data["image"]=image
    save_json(WELCOME_CONFIG_FILE,welcome_config)
    await private(i,"تم حفظ الترحيب. استخدم المعاينة لمراجعته.")


@extra("remove-warning","حذف تحذير واحد برقم السجل","manage_messages")
async def remove_warning(i: discord.Interaction, member: discord.Member, number: int):
    data = load_json(WARNINGS_FILE,{})
    rows = data.get(str(i.guild.id),{}).get(str(member.id),[])
    if not 1 <= number <= len(rows):
        return await private(i,"رقم غير موجود. رقم 1 هو أحدث تحذير.")
    rows.pop(-number)
    save_json(WARNINGS_FILE,data)
    record_event(i,"حذف تحذير",member,str(number))
    await private(i,f"تم الحذف. المتبقي {len(rows)}.")


@extra("history","سجل إجراءات العضو","manage_messages")
async def history(i: discord.Interaction, member: discord.Member):
    with closing(mega_db()) as con:
        rows=con.execute("SELECT * FROM moderation_history WHERE guild_id=? AND user_id=? AND action NOT IN ('شراء','تحويل','رصيد','تسليم','استرداد') ORDER BY id DESC LIMIT 20",(i.guild.id,member.id))
        text="\n".join(f"<t:{r['created_at']}:d> • {r['action']} • {r['reason'][:80]} • <@{r['moderator_id']}>" for r in rows)
    await private(i,text or "لا توجد إجراءات مسجلة.")


@extra("filter-config","المنشن والتكرار والعقوبة بالدقائق، صفر للحذف فقط")
async def filter_config(i: discord.Interaction, massmention: bool, mention: bool, repeat: int, minutes: int, escalate: bool):
    if not 2 <= repeat <= 30 or not 0 <= minutes <= 40320:
        return await private(i,"اختر تكراراً بين 2 و30 ومدة بين 0 و40320 دقيقة.")
    filter_settings(i.guild.id).update(massmention=massmention,mention=mention,repeat=repeat,minutes=minutes,escalate=escalate)
    save_json(ANTI_CONFIG_FILE,anti_config)
    await private(i,"تم الحفظ. فعّل مكافحة السبام لتطبيق حد التكرار.")


@extra("exceptions","إضافة أو إزالة استثناء روم أو رتبة")
async def exceptions(i: discord.Interaction, enabled: bool, channel: discord.TextChannel=None, role: discord.Role=None):
    cfg = filter_settings(i.guild.id)
    for key, target in (("channels",channel),("roles",role)):
        ids = cfg.setdefault(key,[])
        if target and enabled and target.id not in ids and target.id != i.guild.id:
            ids.append(target.id)
        elif target and not enabled and target.id in ids:
            ids.remove(target.id)
    save_json(ANTI_CONFIG_FILE,anti_config)
    await private(i,"الاستثناءات الحالية\n"+" ".join(f"<#{n}>" for n in cfg["channels"])+" "+" ".join(f"<@&{n}>" for n in cfg["roles"]))


@extra("badword-list","عرض الكلمات الممنوعة أو حذف كلمة محددة")
async def word_list(i: discord.Interaction, word: str=None):
    words=filter_settings(i.guild.id)["words"]
    if word and word.strip().lower() in words:
        words.remove(word.strip().lower())
        save_json(ANTI_CONFIG_FILE,anti_config)
    await private(i,"، ".join(words) or "القائمة فارغة.")


@extra("reply-scope","تفعيل الردود وتحديد النطاق، الفارغ للجميع")
async def reply_scope(i: discord.Interaction, enabled:bool, channel:discord.TextChannel=None, role:discord.Role=None):
    filter_settings(i.guild.id).update(reply_enabled=enabled,reply_channel=channel.id if channel else None,reply_role=role.id if role else None)
    save_json(ANTI_CONFIG_FILE,anti_config)
    await private(i,"تم حفظ نطاق الردود.")


@extra("replies","عرض الردود التلقائية")
async def replies(i:discord.Interaction):
    with closing(mega_db()) as con:
        text="\n".join(f"{r[0]} ← {r[1][:80]}" for r in con.execute("SELECT trigger,response FROM autoreplies WHERE guild_id=?",(i.guild.id,)))
    await private(i,text or "لا توجد ردود.")


@extra("inventory","مشترياتي وسجل الطلبات",None)
async def inventory(i:discord.Interaction):
    await onix_store.Screen(store,i).inventory(i,first=True)


@extra("shop-manage","إدارة المنتجات وطلبات الخدمات")
async def manage_shop(i:discord.Interaction, image:discord.Attachment=None):
    if not i.user.guild_permissions.administrator:
        return await private(i,"هذه اللوحة لإدارة السيرفر.")
    await onix_store.Screen(store,i,admin=True,upload=image).catalog(i,first=True)


@extra("set-balance","ضبط رصيد عضو")
async def set_balance(i:discord.Interaction,member:discord.Member,amount:int):
    if not 0<=amount<=10**12:
        return await private(i,"الرصيد خارج النطاق.")
    row = economy_row(i.guild.id,member.id)
    with closing(mega_db()) as con, con:
        con.execute("UPDATE economy SET balance=? WHERE guild_id=? AND user_id=?",(amount,i.guild.id,member.id))
    record_event(i,"رصيد",member,f"{row['balance']} → {amount}")
    await private(i,f"الرصيد الجديد {amount}")


@extra("daily-amount","المكافأة اليومية، صفر للعودة للوضع العشوائي")
async def daily_amount(i:discord.Interaction,amount:int):
    if not 0<=amount<=10**9:
        return await private(i,"قيمة غير صالحة.")
    filter_settings(i.guild.id)["daily"]=amount
    save_json(ANTI_CONFIG_FILE,anti_config)
    await private(i,"تم ضبط المكافأة.")


@extra("transactions","آخر معاملات المتجر والتحويلات")
async def transactions(i:discord.Interaction):
    with closing(mega_db()) as con:
        rows=con.execute("SELECT * FROM moderation_history WHERE guild_id=? AND action IN ('شراء','تحويل','رصيد','تسليم','استرداد') ORDER BY id DESC LIMIT 20",(i.guild.id,))
        text="\n".join(f"{r['action']} • <@{r['moderator_id']}> → <@{r['user_id']}> • {r['reason'][:70]}" for r in rows)
    await private(i,text or "لا توجد معاملات.")


@extra("extra-logs","سجلات الصوت والرتب والرومات")
async def extra_logs(i:discord.Interaction,channel:discord.TextChannel,enabled:bool):
    if channel.permissions_for(i.guild.default_role).view_channel:
        return await private(i,"اختر روم إدارة خاصاً.")
    filter_settings(i.guild.id)["extra_logs"]=channel.id if enabled else None
    save_json(ANTI_CONFIG_FILE,anti_config)
    await private(i,"تم تحديث السجلات الإضافية.")


async def server_event(guild,title,content):
    target=guild.get_channel(filter_settings(guild.id).get("extra_logs"))
    if target and not target.permissions_for(guild.default_role).view_channel:
        await mega_log(guild,"mod",title,content,channel_override=target)


@bot.listen("on_voice_state_update")
async def log_voice(member,before,after):
    if before.channel!=after.channel:
        await server_event(member.guild,"الصوت",f"{member.mention} • {before.channel} → {after.channel}")


@bot.listen("on_member_update")
async def log_roles(before,after):
    if before.roles!=after.roles:
        await server_event(after.guild,"تغيير الرتب",after.mention+" • "+" ".join(r.mention for r in set(before.roles)^set(after.roles)))


@bot.listen("on_guild_channel_create")
async def log_created(ch):
    await server_event(ch.guild,"إنشاء روم",ch.name)


@bot.listen("on_guild_channel_delete")
async def log_removed(ch):
    await server_event(ch.guild,"حذف روم",ch.name)


@bot.listen("on_guild_channel_update")
async def log_changed(before,after):
    if before.name!=after.name or before.overwrites!=after.overwrites:
        await server_event(after.guild,"تعديل روم",f"{before.name} → {after.name}")


def finished_draws(gid):
    with closing(mega_db()) as con:
        return [(f"{r['prize']} • {r['message_id']}",str(r["message_id"])) for r in con.execute("SELECT prize,message_id FROM giveaways WHERE guild_id=? AND ended=1 ORDER BY end_at DESC LIMIT 25",(gid,))]


import onix_tickets
onix_tickets.preferences=general_settings
onix_tickets.install(bot)
store = onix_store.Store(mega_db,filter_settings,shop_safe_role,role_allowed)
store.install(bot)
dashboard_ui.install(bot, extra_commands, filter_settings, application_types, mega_setting, finished_draws)
shortcuts = onix_aliases.Aliases(bot)
onix_aliases.install_directory(bot, shortcuts)
from onix_control import Control
shortcuts.control = Control(globals())


def matching_emojis(guild, query):
    needle = (query or "").strip().strip(":").casefold()
    return sorted(
        (e for e in guild.emojis if e.name and (needle in e.name.casefold() or needle == str(e.id))),
        key=lambda e: (e.name.casefold(), e.id),
    )


@bot.tree.command(name="emojis", description="عرض أكواد إيموجيات السيرفر الثابتة والمتحركة للنسخ")
@app_commands.guild_only()
@app_commands.describe(name="اختياري، اختر إيموجي أو اكتب جزءاً من اسمه أو رقمه")
async def server_emoji_codes(interaction: discord.Interaction, name: str = ""):
    matches = matching_emojis(interaction.guild, name)
    send = interaction.response.send_message
    if not matches:
        return await send("ما لقيت إيموجي بهذا الاسم أو الرقم." if name else
                          "ما في إيموجيات مخصصة مرفوعة على هذا السيرفر.", ephemeral=True)
    if len(matches) == 1:
        # Plain code block so that mobile copy retains the angle brackets.
        return await send(f"```\n{matches[0]}\n```", ephemeral=True)

    lines = [f"{e}  `{e}`" for e in matches]
    header = f"**أكواد الإيموجيات • {len(matches)}**\nللنسخ الفردي اختر الإيموجي من خانة `name`.\n"
    if len(matches) <= 15 and len(header) + len("\n".join(lines)) <= 2000:
        return await send(header + "\n".join(lines), ephemeral=True)
    codes = "\n".join(str(e) for e in matches)
    attachment = discord.File(io.BytesIO(codes.encode("utf-8")), filename="emojis.txt")
    await send(header + "كل الأكواد بالملف، كل إيموجي بسطر.", file=attachment, ephemeral=True)


@server_emoji_codes.autocomplete("name")
async def suggest_server_emoji(interaction: discord.Interaction, current: str):
    if not interaction.guild:
        return []
    return [
        app_commands.Choice(name=f"{e.name} • {'متحرك' if e.animated else 'ثابت'} • {e.id}", value=str(e.id))
        for e in matching_emojis(interaction.guild, current)[:25]
    ]


if __name__ == "__main__":
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise SystemExit("DISCORD_TOKEN is missing")
    threading.Thread(target=run_flask, daemon=True).start()
    bot.run(token)
