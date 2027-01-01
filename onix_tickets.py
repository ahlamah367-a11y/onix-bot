"""ONIX ticket module adapted from ticket_bot_render.py."""
import asyncio
import html
import io
import json
import logging
import os
import re
from contextvars import ContextVar
from datetime import datetime, timedelta
from pathlib import Path

import discord
from discord import app_commands

log = logging.getLogger(__name__)
_guild_id = ContextVar("ticket_guild")
_stores = {}
_root = Path(os.getenv("ONIX_TICKET_DIR", "ticket_data"))


def preferences(gid):
    return {"color":"#51f3d0","language":"ar"}

def panel_color():
    return discord.Color(int(preferences(_guild_id.get())["color"][1:],16))

def bind(guild):
    if guild is None:
        return False
    _guild_id.set(guild.id)
    return True


class GuildGroup(app_commands.Group):
    async def interaction_check(self, interaction):
        return bind(interaction.guild)


class GuildView(discord.ui.View):
    async def interaction_check(self, interaction):
        return bind(interaction.guild)


class GuildModal(discord.ui.Modal):
    async def interaction_check(self, interaction):
        return bind(interaction.guild)


tickets = GuildGroup(name="ticket", description="إدارة التذاكر والإحصائيات", guild_only=True)
admin = GuildGroup(name="ticket-admin", description="إعداد الأنواع والبانلات والنسخ الاحتياطية", guild_only=True)



def default_ticket():

    return {
        "name": "تذكرة جديدة",
        "description": "اضغط لفتح التذكرة",
        "panel_description": "اضغط لفتح التذكرة",
        "emoji": "🎫",
        "name_format": "{name}-{count}",
        "color": "blue",
        "welcome_message": "أهلاً {user} 👋\nسيتم الرد عليك قريباً.",
        "ticket_image": None,
        "image": None,
        "open_category": None,
        "close_category": None,
        "staff_roles": [],
        "staff_mention_role": None,
        "blocked_roles": [],
        "blocked_role": None,
        "open_logs": None,
        "close_logs": None,
        "rating_room": None,
        "claim": True,
        "private_mode": False,
        "rating": True,
        "transcript": True,
        "ask_reason": False,
        "max_tickets": 1,
        "prevent_same_type": True,
        "counter": 0,
        "opened": 0,
        "closed": 0,
        "ratings": [],
        "priority": "normal",
        "auto_close": False,
        "auto_close_time": 24,
        "notes": [],
        "added_members": [],
        "last_activity": None,
        "ticket_controls": {
            "close": True,
            "rename": True,
            "add_member": True,
            "remove_member": True,
            "move": True,
            "priority": True,
            "info": True,
            "add_note": True,
            "notes": True
        }
    }



def default_database():

    return {
        "tickets": {},
        "panel": {
            "title": "🎫 نظام التذاكر",
            "description": "اختر نوع التذكرة من القائمة بالأسفل",
            "image": None,
            "channel": None,
            "message_id": None
        },
        "panels": {},
        "open_tickets": {},
        "closed_today": 0,
        "stats": {
            "total_opened": 0,
            "total_closed": 0,
            "tickets_today": 0,
            "daily_opened": {},
            "daily_closed": {},
            "ratings": [],
            "staff": {},
            "logs": [],
            "permissions": {
                "managers": [],
                "setup_admins": []
            }
        },
        "auto_setup": {},
        "log_channels": {"open": None, "claim": None, "close": None, "rating": None, "note": None, "admin": None}
    }



def path(backup=False):
    return _root / f"{_guild_id.get()}{'.backup' if backup else ''}.json"


def write_atomic(target, data):
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(target)


def db():
    gid = _guild_id.get()
    if gid not in _stores:
        _stores[gid] = load_database()
    return _stores[gid]


def save_database():
    write_atomic(path(), db())


def load_database(backup=False):
    target = path(backup)
    database = default_database()
    if target.exists():
        database.update(json.loads(target.read_text(encoding="utf-8")))
    elif backup:
        raise FileNotFoundError(target)
    database = normalize_ticket_database(database)
    write_atomic(path(), database)
    return database


def normalize_ticket_database(database):
    if "panels" not in database:
        database["panels"] = {}

    if "log_channels" not in database:
        database["log_channels"] = {"open": None, "claim": None, "close": None, "rating": None, "note": None, "admin": None}
    else:
        for _log_key in ("open", "claim", "close", "rating", "note", "admin"):
            if _log_key not in database["log_channels"]:
                database["log_channels"][_log_key] = None
        database["log_channels"].pop("ticket", None)

    for panel_id, panel in database["panels"].items():
        if "tickets" not in panel:
            panel["tickets"] = []

    # دعم الإعداد الجديد للتذاكر القديمة
    for ticket_type, ticket_settings in database["tickets"].items():
        if "name_format" not in ticket_settings or ticket_settings.get("name_format") == "{emoji}・{count}":
            ticket_settings["name_format"] = "{name}-{count}"
        if "counter" not in ticket_settings:
            ticket_settings["counter"] = 0
        if "private_mode" not in ticket_settings:
            ticket_settings["private_mode"] = False
        if "staff_mention_role" not in ticket_settings:
            ticket_settings["staff_mention_role"] = None
        default_controls = default_ticket()["ticket_controls"]
        ticket_settings.setdefault("ticket_controls", {})
        for _control_name, _control_default in default_controls.items():
            ticket_settings["ticket_controls"].setdefault(_control_name, _control_default)

    # عداد دائم لمعرفات أنواع التذاكر (ticket_1, ticket_2...)
    database.setdefault("meta", {})
    _existing_type_numbers = []
    for _tid in database.get("tickets", {}):
        _m = re.fullmatch(r"ticket_(\d+)", str(_tid))
        if _m:
            _existing_type_numbers.append(int(_m.group(1)))
    if database["meta"].get("ticket_type_counter") is None:
        database["meta"]["ticket_type_counter"] = max(_existing_type_numbers, default=0)
    else:
        database["meta"]["ticket_type_counter"] = max(
            int(database["meta"].get("ticket_type_counter", 0)),
            max(_existing_type_numbers, default=0)
        )

    return database

def make_embed(title, description, color=discord.Color.blue()):

    embed = discord.Embed(
        title=title,
        description=description,
        color=color,
        timestamp=datetime.now()
    )

    embed.set_footer(
        text="🎫 Professional Ticket System"
    )

    return embed



async def send_ticket_log(
    guild,
    log_type,
    title,
    description="",
    color=discord.Color.blue(),
    fields=None,
    file_path=None
):
    """إرسال اللوق إلى الروم المخصص لنوع الحدث."""
    log_id = db().get("log_channels", {}).get(log_type)
    if not log_id:
        return

    log = guild.get_channel(log_id)
    if not log or (log_type in {"note", "close"} and log.permissions_for(guild.default_role).view_channel):
        return

    embed = discord.Embed(
        title=title,
        description=description,
        color=color,
        timestamp=datetime.now()
    )

    if fields:
        for name, value, inline in fields:
            embed.add_field(
                name=name,
                value=str(value)[:1024],
                inline=inline
            )

    embed.set_footer(text=f"🎫 Ticket Logs • {log_type.upper()}")

    try:
        if file_path:
            await log.send(
                embed=embed,
                file=file_path
            )
        else:
            await log.send(embed=embed)
        return True
    except Exception as e:
        print(f"Ticket {log_type} log error: {e}")


async def log_ticket_action(
    interaction,
    action,
    details="",
    color=discord.Color.blue(),
    log_type="admin"
):
    """إجراءات الإدارة تذهب دائماً إلى روم لوق الإدارة."""
    ticket = get_ticket_from_channel(interaction.channel.id)
    if not ticket:
        return

    settings = db()["tickets"].get(ticket.get("type"))

    await send_ticket_log(
        interaction.guild,
        log_type,
        f"📝 {action}",
        fields=[
            ("🎫 صاحب التذكرة", f"<@{ticket.get('owner')}>", False),
            (
                "🎟️ النوع",
                settings.get("name", "غير معروف") if settings else "غير معروف",
                True
            ),
            ("👤 الإداري", interaction.user.mention, True),
            ("📌 التفاصيل", details or "—", False),
            (
                "📅 الوقت",
                f"<t:{int(datetime.now().timestamp())}:F>",
                False
            ),
        ],
        color=color
    )


def is_manager(user):
    if user.guild_permissions.administrator:
        return True
    return user.id in db()["stats"]["permissions"]["managers"]



def create_ticket_id():
    # عداد دائم محفوظ داخل قاعدة البيانات حتى لا تتكرر أرقام أنواع التذاكر بعد إعادة التشغيل/الحذف.
    meta = db().setdefault("meta", {})
    number = int(meta.get("ticket_type_counter", 0)) + 1
    meta["ticket_type_counter"] = number
    save_database()
    return f"ticket_{number}"



def get_ticket(ticket_id):

    return db()["tickets"].get(ticket_id)



def get_ticket_from_channel(channel_id):

    return db()["open_tickets"].get(str(channel_id))



async def apply_private_ticket_permissions(channel, ticket):
    """الوضع الخاص: التذكرة تظهر لصاحبها + الإداري الذي استلمها فقط."""
    settings = db().get("tickets", {}).get(ticket.get("type"), {})
    if not ticket.get("claimed") or not settings.get("private_mode"):
        return

    overwrites = {channel.guild.default_role: discord.PermissionOverwrite(view_channel=False)}
    owner_id = ticket.get("owner")
    claimed_id = ticket.get("claimed")

    owner = channel.guild.get_member(int(owner_id)) if owner_id else None
    if owner:
        overwrites[owner] = discord.PermissionOverwrite(
            view_channel=True, send_messages=True, read_message_history=True
        )

    claimer = channel.guild.get_member(int(claimed_id)) if claimed_id else None
    if claimer:
        overwrites[claimer] = discord.PermissionOverwrite(
            view_channel=True, send_messages=True, read_message_history=True
        )

    overwrites[channel.guild.me] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
    try:
        await channel.edit(overwrites=overwrites)
    except Exception as e:
        print(f"Private ticket permission error: {e}")


def check_staff(interaction):
    ticket = get_ticket_from_channel(interaction.channel.id)
    if not ticket:
        return False
    settings = db()["tickets"].get(ticket["type"])
    if not settings:
        return False

    # في الوضع الخاص: الإدارة العادية لا تستطيع دخول التذكرة إلا إذا كانت هي المستلمة.
    # صلاحية Administrator للإغلاق تُعالج بشكل منفصل داخل زر الإغلاق.
    if settings.get("private_mode") and ticket.get("claimed"):
        return interaction.user.id == ticket.get("claimed")

    staff_roles = settings.get("staff_roles", [])
    if is_manager(interaction.user):
        return True
    user_roles = [role.id for role in interaction.user.roles]
    return any(role_id in user_roles for role_id in staff_roles)


print("✅ الأجزاء الأساسية وقواعد البيانات جاهزة")


# ==================================
# إنشاء أنواع التذاكر والأوامر الإدارية (مع حماية المشرفين)
# ==================================

@admin.command(name="reload-data",
    description="إعادة تحميل قاعدة البيانات"
)
async def reload_data(interaction: discord.Interaction):

    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message(
            "❌ للمشرفين فقط",
            ephemeral=True
        )
        return

    _stores[_guild_id.get()] = load_database()

    await interaction.response.send_message(
        "✅ تم تحديث البيانات",
        ephemeral=True
    )



@admin.command(name="backup-tickets",
    description="عمل نسخة احتياطية"
)
async def backup_tickets(interaction: discord.Interaction):

    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message(
            "❌ للمشرفين فقط",
            ephemeral=True
        )
        return


    write_atomic(path(True), db())
    filename = str(path(True))
    await interaction.response.send_message(
        "✅ تم إنشاء نسخة احتياطية",
        file=discord.File(filename),
        ephemeral=True
    )



def merge_ticket_types(current, incoming):
    """Update matching types by name, never import history or overwrite unrelated IDs."""
    from copy import deepcopy
    result = deepcopy(current)
    types = result["tickets"]
    counter = result["meta"]["ticket_type_counter"]
    matched, added, seen = set(), [], set()
    for item in incoming["tickets"].values():
        name = item["name"].strip().casefold()
        keys = [k for k, t in types.items() if t["name"].strip().casefold() == name]
        if not name or name in seen or len(keys) > 1:
            raise ValueError("Ambiguous ticket name")
        seen.add(name)
        if keys:
            key = keys[0]
            matched.add(key)
        else:
            counter += 1
            key = f"ticket_{counter}"
            types[key] = default_ticket()
            added.append(key)
        for field in default_ticket():
            if field in item and field not in ("counter", "opened", "closed", "last_activity", "ratings", "notes", "added_members"):
                types[key][field] = deepcopy(item[field])
    result["meta"]["ticket_type_counter"] = counter
    # Link new choices only if the existing group identifies a single matching panel.
    targets = [p for p in result["panels"].values() if matched and set(p["tickets"]) == matched]
    if len(targets) == 1 and len(targets[0]["tickets"]) + len(added) <= 24:
        targets[0]["tickets"].extend(added)
    return result


@admin.command(name="restore-backup", description="استرجاع نسخة أو دمج أنواع التذاكر أو استبدال البيانات")
@app_commands.describe(file="ملف النسخة الاحتياطية لهذا السيرفر", mode="طريقة تطبيق الملف",
                       confirm="اختر نعم فقط لتأكيد استبدال كل البيانات الحالية")
@app_commands.choices(mode=[
    app_commands.Choice(name="دمج الأنواع وحفظ التكتات والعدّادات", value="merge"),
    app_commands.Choice(name="استبدال كل البيانات بالنسخة", value="replace"),
])
async def restore_backup(interaction: discord.Interaction, file: discord.Attachment = None,
                         mode: str = "safe", confirm: bool = False):
    guild = interaction.guild
    if not guild or not interaction.user.guild_permissions.administrator:
        return await interaction.response.send_message("❌ للمشرفين فقط", ephemeral=True)

    bind(guild)
    if mode == "replace" and not confirm:
        return await interaction.response.send_message(
            "الاستبدال يمسح إعدادات وسجلات التكتات الحالية ويستبدلها بالملف. للتأكيد اختر confirm: True أو استخدم الدمج.",
            ephemeral=True)
    if file and (not re.fullmatch(rf"{guild.id}\.backup(?:[ _]?\(\d+\))?\.json", file.filename)
                 or file.size > 16 * 1024 * 1024):
        return await interaction.response.send_message(
            f"ارفع الملف الأصلي باسم {path(True).name} حتى 16 ميغابايت.", ephemeral=True)
    if not file and not path(True).exists():
        return await interaction.response.send_message(
            "اختر ملف النسخة الاحتياطية من جهازك في خانة file.", ephemeral=True)

    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        raw = await file.read() if file else path(True).read_bytes()
        restored = parse_ticket_backup(raw)
    except (ValueError, KeyError, TypeError, AttributeError, OSError, discord.HTTPException, RecursionError):
        return await interaction.followup.send("تعذّر قراءة نسخة التكتات. اختر ملف JSON الأصلي.", ephemeral=True)

    current = db()
    before = json.dumps(current, ensure_ascii=False)
    occupied = any(current[k] for k in ("tickets", "panels", "open_tickets")) or current != normalize_ticket_database(default_database())
    merging = occupied and mode == "merge"
    if occupied and mode not in ("merge", "replace"):
        return await interaction.followup.send("اختر mode ثم دمج الأنواع لحفظ التكتات أو استبدال كل البيانات مع تأكيد.", ephemeral=True)
    if merging:
        try:
            restored = merge_ticket_types(current, restored)
        except (ValueError, KeyError, TypeError, AttributeError):
            return await interaction.followup.send("لم يتم الدمج. تحقق من أسماء الأنواع وتكرارها.", ephemeral=True)
    if occupied and mode == "replace":
        await interaction.followup.send("نسخة من بياناتك قبل الاستبدال. احتفظ بها.",
            file=discord.File(io.BytesIO(before.encode()), filename=path(True).name), ephemeral=True)

    # Check panel ownership before attaching persistent views to existing messages.
    views = []
    skipped = 0
    for key, panel in restored["panels"].items():
        if not panel.get("message_id"):
            continue
        channel = guild.get_channel(int(panel["channel"]))
        try:
            if not channel or not hasattr(channel, "fetch_message"):
                skipped += 1
                continue
            message = await channel.fetch_message(int(panel["message_id"]))
            if message.author.id != interaction.client.user.id or not any(
                getattr(item, "custom_id", None) == f"ticket_select_{key}"
                for row in message.components for item in getattr(row, "children", ())
            ):
                skipped += 1
                continue
            views.append((key, message))
        except discord.HTTPException:
            skipped += 1

    if db() is not current or json.dumps(current, ensure_ascii=False) != before:
        return await interaction.followup.send("تغيرت بيانات التكتات أثناء القراءة. أعد المحاولة.", ephemeral=True)
    try:
        if occupied:
            write_atomic(path(True), current)
        _stores[guild.id] = restored
        registered = [(TicketPanel(key), message) for key, message in views]
        write_atomic(path(), restored)
    except Exception:
        _stores[guild.id] = current
        log.exception("Ticket restore failed for %s", guild.id)
        return await interaction.followup.send("تعذّر حفظ النسخة. تم إبقاء البيانات السابقة.", ephemeral=True)
    failed = 0
    for view, message in registered:
        interaction.client.add_view(view, message_id=message.id)
        if merging:
            try:
                await deliver_ticket_panel(message.edit, view)
            except discord.HTTPException:
                failed += 1
    action = "تم دمج الأنواع وحفظ العدّادات والتكتات" if merging else "تم استرجاع التكتات"
    await interaction.followup.send(
        f"✅ {action}. عدد الأنواع {len(restored['tickets'])}. ربط {len(registered)} بانل. تعذر ربط {skipped} وتحديث {failed}.",
        ephemeral=True)


def parse_ticket_backup(raw):
    data = json.loads(raw)
    if not isinstance(data, dict) or not all(isinstance(data.get(k), dict) for k in
            ("tickets", "panels", "open_tickets", "stats", "auto_setup", "log_channels")):
        raise ValueError("Invalid ticket backup")
    for key, ticket in data["tickets"].items():
        if not isinstance(ticket.get("name"), str) or not 1 <= len(key) <= 100:
            raise ValueError("Invalid ticket type")
    for key, panel in data["panels"].items():
        if len(key) > 86 or not isinstance(panel.get("tickets"), list):
            raise ValueError("Invalid panel")
        if panel.get("message_id") and not all(str(panel.get(k)).isdecimal() and len(str(panel[k])) <= 20
                                               for k in ("channel", "message_id")):
            raise ValueError("Invalid message reference")
    for cid, row in data["open_tickets"].items():
        if not cid.isdecimal() or not isinstance(row.get("type"), str):
            raise ValueError("Invalid ticket channel")
    return normalize_ticket_database(data)


@admin.command(name="add-manager",
    description="إضافة مدير لنظام التذاكر"
)
@app_commands.describe(
    member="العضو"
)
async def add_manager(
    interaction: discord.Interaction,
    member: discord.Member
):

    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message(
            "❌ للمشرفين فقط",
            ephemeral=True
        )
        return

    db()["stats"]["permissions"]["managers"].append(
        member.id
    )

    save_database()

    db()["stats"]["logs"].append({
        "user": str(interaction.user.id),
        "action": f"أضاف المدير {member.id}",
        "time": str(datetime.now())
    })

    await interaction.response.send_message(
        embed=make_embed(
            "👑 تم إضافة مدير",
            f"{member.mention} أصبح مدير نظام التذاكر.",
            discord.Color.green()
        )
    )



@admin.command(name="auto-setup",
    description="إعداد نظام التذاكر تلقائياً"
)
async def ticket_auto_setup(
    interaction: discord.Interaction
):

    if not is_manager(interaction.user):
        await interaction.response.send_message(
            "❌ لا تملك صلاحية",
            ephemeral=True
        )
        return

    guild = interaction.guild

    await interaction.response.defer(ephemeral=True, thinking=True)
    config = db()["auto_setup"]
    for key, label in (("open_category", "🎫 التذاكر المفتوحة"), ("close_category", "🔒 التذاكر المغلقة")):
        if not guild.get_channel(config.get(key)):
            config[key] = (await guild.create_category(label)).id
            save_database()
    channel = guild.get_channel(config.get("logs"))
    if not channel:
        channel = await guild.create_text_channel("ticket-logs", overwrites={
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, attach_files=True),
            interaction.user: discord.PermissionOverwrite(view_channel=True)
        })
        config["logs"] = channel.id
    for kind, cid in db()["log_channels"].items():
        if not cid:
            db()["log_channels"][kind] = channel.id
    save_database()
    await interaction.followup.send("تم إعداد الأقسام والسجلات. استخدم /ticket-panel لإنشاء البانل.", ephemeral=True)


@admin.command(name="system-info",
    description="معلومات النظام"
)
async def ticket_system_info(
    interaction: discord.Interaction
):

    embed = make_embed(
        "🤖 حالة النظام",
        ""
    )

    embed.add_field(
        name="🎫 أنواع التذاكر",
        value=str(len(db()["tickets"]))
    )

    embed.add_field(
        name="📂 التذاكر المفتوحة",
        value=str(len(db()["open_tickets"]))
    )

    embed.add_field(
        name="👑 المدراء",
        value=str(len(db()["stats"]["permissions"]["managers"]))
    )

    await interaction.response.send_message(
        embed=embed
    )



@admin.command(name="dashboard",
    description="لوحة إحصائيات التذاكر"
)
async def dashboard(interaction: discord.Interaction):

    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message(
            "❌ للمشرفين فقط",
            ephemeral=True
        )
        return

    stats = db()["stats"]

    embed = discord.Embed(
        title="📊 لوحة التحكم",
        color=discord.Color.gold()
    )

    embed.add_field(
        name="🎫 إجمالي الفتح",
        value=str(stats["total_opened"])
    )

    embed.add_field(
        name="🔒 إجمالي الإغلاق",
        value=str(stats["total_closed"])
    )

    embed.add_field(
        name="👑 عدد الإداريين",
        value=str(len(stats["staff"]))
    )

    embed.set_footer(
        text="Ticket System Professional"
    )

    await interaction.response.send_message(
        embed=embed
    )



PANEL_OPS = {
    "quick": "إنشاء نوع تذكرة مع بانل جديد",
    "extend": "إنشاء نوع جديد داخل بانل موجود",
    "create": "إنشاء نوع تذكرة فقط",
    "panel": "إنشاء بانل فقط",
    "link": "ربط نوع ببانل",
    "unlink": "فصل نوع عن بانل",
    "type-settings": "⚙️ إعدادات نوع التذكرة",
    "controls": "🔘 التحكم بأزرار التذكرة",
    "types": "عرض أنواع التذاكر",
    "panels": "عرض البانلات",
    "contents": "عرض أنواع بانل",
    "copy": "نسخ نوع تذكرة",
    "rename": "تغيير اسم نوع",
    "delete": "حذف نوع تذكرة",
    "drop": "حذف بانل",
}
IMAGE_TYPES = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}


def panel_access(interaction, owner, guild_id):
    return (bind(interaction.guild) and interaction.guild.id == guild_id
            and interaction.user.id == owner and interaction.user.guild_permissions.administrator)


class PanelForm(GuildModal):
    def __init__(self, menu, action, key=None):
        super().__init__(title=PANEL_OPS[action], timeout=600)
        self.menu, self.action, self.key = menu, action, key
        self.fields = {}

        def field(key, label, size, default=None, long=False):
            item = discord.ui.TextInput(label=label, max_length=size, default=default,
                                        style=discord.TextStyle.paragraph if long else discord.TextStyle.short)
            self.fields[key] = item
            self.add_item(item)

        if action == "rename":
            field("new_name", "الاسم الجديد", 100, get_ticket(key)["name"][:100])
        if action in ("quick", "extend", "create"):
            field("name", "اسم نوع التذكرة", 100)
            field("description", "وصف النوع في القائمة", 100)
            if action != "create":
                field("emoji", "الإيموجي", 80, "🎫")
        if action in ("quick", "panel"):
            field("panel_title", "عنوان البانل", 256, "🎫 نظام التذاكر")
            field("panel_description", "وصف البانل", 4000, "اختر نوع التذكرة من القائمة بالأسفل", True)

    async def on_submit(self, interaction):
        m = self.menu
        if not panel_access(interaction, m.owner, m.guild_id):
            return await interaction.response.send_message("اللوحة للإدارة فقط.", ephemeral=True)
        args = {k: item.value.strip() for k, item in self.fields.items()}
        if not all(args.values()):
            return await interaction.response.send_message("املأ الحقول المطلوبة.", ephemeral=True)
        if self.action == "rename":
            return await ticket_rename_type(interaction, self.key, args["new_name"])
        if self.action == "create":
            return await ticket_create(interaction, **args, name_format=m.format)
        if self.action == "panel":
            return await add_ticket_panel(interaction, args["panel_title"], args["panel_description"],
                                          m.url, m.image)
        await ticket_quick_setup(interaction, **args, panel_id=self.key, name_format=m.format,
                                 panel_image=m.image, image_url=m.url, support_role=m.role, category=m.category)


class PanelPhoto(GuildModal):
    def __init__(self, menu, key=None):
        super().__init__(title="تغيير صورة البانل" if key else "صورة البانل الجديد", timeout=600)
        self.menu, self.key = menu, key
        self.original = db()["panels"][key].get("message_id") if key else None
        self.file = discord.ui.FileUpload(required=False, min_values=0, max_values=1)
        self.link = discord.ui.TextInput(required=False, max_length=2048, placeholder="https://…")
        self.add_item(discord.ui.Label(text="اختر صورة من المعرض", component=self.file))
        self.add_item(discord.ui.Label(text="أو الصق رابط صورة مباشر", component=self.link))

    async def on_submit(self, i):
        if not await self.menu.interaction_check(i):
            return
        photo = next(iter(self.file.values), None)
        url = self.link.value.strip() or None
        if bool(photo) == bool(url):
            return await i.response.send_message("اختر صورة واحدة من المعرض أو أدخل رابطًا فقط.", ephemeral=True)
        if photo and (photo.content_type not in IMAGE_TYPES or photo.size > i.guild.filesize_limit):
            return await i.response.send_message("اختر PNG أو JPG أو GIF أو WebP ضمن حد السيرفر.", ephemeral=True)
        if url and not re.fullmatch(r"https?://[^/\s?#]+/[^\s]+", url):
            return await i.response.send_message("تأكد من رابط الصورة المباشر.", ephemeral=True)
        if not self.key:
            self.menu.image, self.menu.url = photo, url
            return await i.response.edit_message(embed=self.menu.summary(), view=self.menu)
        panel = db()["panels"].get(self.key)
        if not panel or panel.get("message_id") != self.original:
            return await i.response.send_message("تغيّر البانل، أعد الاختيار.", ephemeral=True)
        await i.response.defer(ephemeral=True, thinking=True)
        channel = i.guild.get_channel(panel["channel"])
        if not channel:
            return await i.followup.send("لم أجد روم البانل.", ephemeral=True)
        try:
            msg = await channel.fetch_message(self.original)
            embed = msg.embeds[0].copy() if msg.embeds else discord.Embed(title=panel["title"],description=panel["description"])
            files = []
            if photo:
                filename = "panel." + IMAGE_TYPES[photo.content_type]
                files.append(await photo.to_file(filename=filename))
                url = "attachment://" + filename
            embed.set_image(url=url)
            if db()["panels"].get(self.key) is not panel:
                return await i.followup.send("تغير البانل، أعد الاختيار.", ephemeral=True)
            result = await msg.edit(embed=embed, attachments=files)
        except discord.HTTPException:
            return await i.followup.send("تعذّر تحديث الصورة. تأكد من صلاحيات الروم ووجود رسالة البانل.", ephemeral=True)
        panel["image"] = result.attachments[0].url if photo and result.attachments else url
        panel["revision"] = str(i.id)
        save_database()
        await i.followup.send(f"تم تغيير الصورة في [نفس البانل]({result.jump_url}).", ephemeral=True)


class PanelMenu(GuildView):
    def __init__(self, interaction, image, url, role, category, name_format):
        super().__init__(timeout=600)
        self.owner, self.guild_id = interaction.user.id, interaction.guild.id
        self.image, self.url, self.role, self.category, self.format = image, url, role, category, name_format

    async def interaction_check(self, interaction):
        if panel_access(interaction, self.owner, self.guild_id):
            return True
        await interaction.response.send_message("اللوحة مخصصة للإداري الذي فتحها.", ephemeral=True)
        return False

    @discord.ui.select(placeholder="اختر العملية", options=[
        discord.SelectOption(label=label, value=key) for key, label in PANEL_OPS.items()
    ])
    async def choose(self, interaction, select):
        action = select.values[0]
        if action in ("quick", "create", "panel"):
            return await interaction.response.send_modal(PanelForm(self, action))
        await self.pick(interaction, action)

    def summary(self):
        e = make_embed("🎫 إدارة التذاكر والبانلات",
                       "للنشر هنا اختر صورة إذا حبيت، ثم اضغط «إنشاء سريع».\nلتعديل بانل منشور اضغط «تغيير صورة بانل» واختر البانل.")
        if self.image or self.url:
            e.set_image(url=self.image.url if self.image else self.url)
            e.set_footer(text="معاينة صورة البانل الجديد")
        return e

    @discord.ui.button(label="إنشاء سريع", style=discord.ButtonStyle.success, row=1)
    async def quick(self, i, button):
        await i.response.send_modal(PanelForm(self, "quick"))

    @discord.ui.button(label="صورة من المعرض أو رابط", style=discord.ButtonStyle.primary, row=1)
    async def picture(self, i, button):
        await i.response.send_modal(PanelPhoto(self))

    @discord.ui.button(label="تغيير صورة بانل", row=2)
    async def replace_picture(self, i, button):
        await self.pick(i, "photo")

    @discord.ui.button(label="إعدادات التكت", row=2)
    async def settings(self, i, button):
        await self.pick(i, "type-settings")

    @discord.ui.button(label="لوقات التكت", row=2)
    async def logs(self, i, button):
        await ticket_log.callback(i)

    async def pick(self, interaction, action, panel_id=None, page=0, edit=False):
        is_panel = action in ("photo", "panels", "extend", "link", "unlink", "contents", "drop") and not panel_id
        data = db()["panels" if is_panel else "tickets"]
        if panel_id:
            panel = db()["panels"].get(panel_id)
            if not panel:
                return await interaction.response.send_message("البانل غير موجود.", ephemeral=True)
            data = {k: v for k, v in data.items() if (k in panel["tickets"]) == (action == "unlink")}
        if not data:
            return await interaction.response.send_message("لا توجد خيارات متاحة لهذه العملية.", ephemeral=True)
        listing = action in ("types", "panels")
        size = 8 if listing else 25
        pages = (len(data) + size - 1) // size
        page = min(max(0, page), pages - 1)
        items = list(data.items())[page*size:(page+1)*size]
        view = GuildView(timeout=600)
        view.interaction_check = self.interaction_check
        embed = make_embed("تغيير صورة بانل" if action=="photo" else PANEL_OPS[action], f"صفحة {page + 1} من {pages}")
        if listing:
            for key, item in items:
                text = item.get("description", "")[:350] or "—"
                if is_panel:
                    text += f"\n[فتح البانل](https://discord.com/channels/{self.guild_id}/{item['channel']}/{item['message_id']})"
                embed.add_field(name=f"{key} • {item['title' if is_panel else 'name']}"[:256],
                                value=text, inline=False)
        else:
            select = discord.ui.Select(placeholder="اختر البانل" if is_panel else "اختر نوع التذكرة",
                options=[discord.SelectOption(label=v["title" if is_panel else "name"][:100] or k,
                                              value=k, description=k) for k, v in items])
            async def selected(i):
                key = select.values[0]
                if key not in db()["panels" if is_panel else "tickets"]:
                    return await i.response.send_message("الخيار لم يعد موجوداً.", ephemeral=True)
                if action == "photo":
                    return await i.response.send_modal(PanelPhoto(self, key))
                if action in ("link", "unlink"):
                    if not panel_id:
                        return await self.pick(i, action, key, edit=True)
                    handler = panel_add_ticket if action == "link" else panel_remove_ticket
                    return await handler(i, panel_id, key)
                if action in ("type-settings", "controls"):
                    if not await self.interaction_check(i):
                        return
                    settings = action == "type-settings"
                    editor = TicketSettingsView(key) if settings else ControlEditor(key)
                    editor.interaction_check = self.interaction_check
                    text = f"🎫 {get_ticket(key)['name']}"
                    if not settings:
                        text += "\nاضغط الزر لتبديل حالته وحفظها فوراً. الأخضر ظاهر والرمادي مخفي."
                    embed = discord.Embed(title=PANEL_OPS[action], description=text, color=discord.Color.gold())
                    return await i.response.send_message(embed=embed, view=editor, ephemeral=True)
                if action in ("extend", "rename"):
                    return await i.response.send_modal(PanelForm(self, action, key))
                if action in ("drop", "delete"):
                    return await self.confirm(i, action, key)
                handler = ticket_copy if action == "copy" else panel_tickets
                await handler(i, key)
            select.callback = selected
            view.add_item(select)
        for label, target in (("السابق", page-1), ("التالي", page+1)):
            if 0 <= target < pages:
                button = discord.ui.Button(label=label, row=1)
                async def navigate(i, target=target):
                    await self.pick(i, action, panel_id, target, True)
                button.callback = navigate
                view.add_item(button)
        kwargs = dict(embed=embed, view=view if view.children else None)
        if edit:
            return await interaction.response.edit_message(**kwargs)
        await interaction.response.send_message(**kwargs, ephemeral=True)

    async def confirm(self, interaction, action, key):
        data = db()["panels" if action == "drop" else "tickets"]
        original = data[key]
        view = GuildView(timeout=60)
        view.interaction_check = self.interaction_check
        button = discord.ui.Button(label="تأكيد الحذف", style=discord.ButtonStyle.danger)
        async def delete(i):
            if db()["panels" if action == "drop" else "tickets"].get(key) is not original:
                return await i.response.send_message("تغيرت البيانات. أعد الاختيار.", ephemeral=True)
            view.stop()
            await (delete_ticket_panel if action == "drop" else ticket_delete)(i, key)
        button.callback = delete
        view.add_item(button)
        await interaction.response.edit_message(
            content=f"تأكيد حذف {original.get('title') or original.get('name')} ({key})؟",
            embed=None, view=view, allowed_mentions=discord.AllowedMentions.none())


@app_commands.command(name="ticket-panel", description="إدارة أنواع التذاكر والبانلات وربطها")
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
@app_commands.describe(image="صورة البانل من الجهاز", image_url="رابط مباشر لصورة البانل بدلاً من الملف",
                       support_role="رتبة الدعم للإعداد السريع", category="قسم فتح التذاكر للإعداد السريع",
                       name_format="صيغة اسم روم التذكرة")
async def panel_command(interaction: discord.Interaction, image: discord.Attachment = None,
                        image_url: str = None, support_role: discord.Role = None,
                        category: discord.CategoryChannel = None, name_format: str = "{name}-{count}"):
    if not bind(interaction.guild) or not interaction.user.guild_permissions.administrator:
        return await interaction.response.send_message("هذه اللوحة للإدارة فقط.", ephemeral=True)
    if image and image_url:
        return await interaction.response.send_message("اختر ملفاً أو رابطاً واحداً.", ephemeral=True)
    if image and (image.content_type not in IMAGE_TYPES or image.size > interaction.guild.filesize_limit):
        return await interaction.response.send_message("اختر صورة PNG أو JPG أو GIF أو WebP ضمن حد السيرفر.", ephemeral=True)
    if image_url and (len(image_url) > 2048 or not re.fullmatch(r"https?://[^/\s?#]+/[^\s]+", image_url)):
        return await interaction.response.send_message("أدخل رابط صورة مباشر يبدأ بـ https://", ephemeral=True)
    menu = PanelMenu(interaction, image, image_url, support_role, category, name_format)
    embed = menu.summary()
    await interaction.response.send_message(embed=embed, view=menu, ephemeral=True)


async def publish_panel(interaction, panel_id, attachment=None):
    panel = db()["panels"][panel_id]
    embed = discord.Embed(title=panel["title"], description=panel["description"], color=panel_color())
    kwargs = {}
    if attachment:
        filename = "panel." + IMAGE_TYPES[attachment.content_type]
        kwargs["image"] = (await attachment.read(), filename, False)
        embed.set_image(url="attachment://" + filename)
    elif panel.get("image"):
        embed.set_image(url=panel["image"])
    message = await deliver_ticket_panel(interaction.channel.send, TicketPanel(panel_id), embed=embed, **kwargs)
    panel["message_id"] = message.id
    if attachment and message.attachments:
        panel["image"] = message.attachments[0].url
    save_database()
    return message



async def ticket_create(
    interaction: discord.Interaction,
    name: str,
    description: str,
    name_format: str = "{name}-{count}"
):
    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("❌ هذا الأمر مخصص للمشرفين فقط", ephemeral=True)
        return

    ticket_id = create_ticket_id()

    db()["tickets"][ticket_id] = default_ticket()
    db()["tickets"][ticket_id]["name"] = name
    db()["tickets"][ticket_id]["description"] = description
    db()["tickets"][ticket_id]["panel_description"] = description
    db()["tickets"][ticket_id]["name_format"] = name_format.strip() or "{emoji}・{count}"

    save_database()

    await interaction.response.send_message(
        f"✅ تم إنشاء نوع تذكرة جديد\n🎫 الاسم: {name}\n🆔 المعرف: `{ticket_id}`",
        ephemeral=True
    )



async def ticket_delete(
    interaction: discord.Interaction,
    ticket_id: str
):
    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("❌ هذا الأمر مخصص للمشرفين فقط", ephemeral=True)
        return

    if ticket_id not in db()["tickets"]:
        await interaction.response.send_message("❌ هذا النوع غير موجود", ephemeral=True)
        return

    if any(t["type"] == ticket_id for t in db()["open_tickets"].values()):
        return await interaction.response.send_message("توجد قنوات مرتبطة بهذا النوع.", ephemeral=True)
    await interaction.response.defer(ephemeral=True, thinking=True)
    del db()["tickets"][ticket_id]
    failed = []
    for panel_id, panel in list(db().get("panels", {}).items()):
        if ticket_id in panel.get("tickets", []):
            panel["tickets"].remove(ticket_id)
            if not await refresh_panel_message(interaction.guild, panel_id):
                failed.append(panel_id)
    save_database()
    notice = "✅ تم حذف نوع التذكرة"
    if failed:
        notice += "، وتعذر تحديث بعض البانلات " + ", ".join(failed)[:1200]
    await interaction.followup.send(notice, ephemeral=True)


async def ticket_copy(
    interaction: discord.Interaction,
    ticket_id: str
):
    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("❌ هذا الأمر مخصص للمشرفين فقط", ephemeral=True)
        return

    original_ticket = get_ticket(ticket_id)
    if not original_ticket:
        await interaction.response.send_message("❌ التذكرة المراد نسخها غير موجودة", ephemeral=True)
        return

    new_id = create_ticket_id()
    copied_data = json.loads(json.dumps(original_ticket))
    copied_data["name"] = f"{copied_data['name']} (نسخة)"
    copied_data["counter"] = 0
    copied_data["opened"] = 0
    copied_data["closed"] = 0
    copied_data["ratings"] = []

    db()["tickets"][new_id] = copied_data
    save_database()

    await interaction.response.send_message(f"✅ تم نسخ التذكرة بنجاح!\n🆔 المعرف الجديد: `{new_id}`", ephemeral=True)



async def ticket_rename_type(
    interaction: discord.Interaction,
    ticket_id: str,
    new_name: str
):
    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("❌ هذا الأمر مخصص للمشرفين فقط", ephemeral=True)
        return

    ticket = get_ticket(ticket_id)

    if not ticket:
        await interaction.response.send_message("❌ التذكرة غير موجودة", ephemeral=True)
        return

    ticket["name"] = new_name
    save_database()
    await interaction.response.defer(ephemeral=True, thinking=True)
    failed = []
    for pid, panel in list(db()["panels"].items()):
        if ticket_id in panel["tickets"] and not await refresh_panel_message(interaction.guild, pid):
            failed.append(pid)
    notice = "تم تغيير الاسم."
    if failed:
        notice += " تعذر تحديث بعض البانلات: " + ", ".join(failed)[:1200]
    await interaction.followup.send(notice, ephemeral=True)


# ==================================
# إعدادات البانل والمودال (البانلات المتعددة)
# ==================================

async def add_ticket_panel(
    interaction: discord.Interaction,
    title: str,
    description: str,
    image: str = None,
    attachment: discord.Attachment = None
):
    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message(
            "❌ هذا الأمر للمشرفين فقط",
            ephemeral=True
        )
        return

    await interaction.response.defer(ephemeral=True, thinking=True)

    panel_number = 1
    while f"panel_{panel_number}" in db()["panels"]:
        panel_number += 1

    panel_id = f"panel_{panel_number}"

    db()["panels"][panel_id] = {
        "title": title,
        "description": description,
        "image": image,
        "channel": interaction.channel.id,
        "message_id": None,
        "created_by": interaction.user.id,
        "created_at": str(datetime.now()),
        "tickets": []
    }

    try:
        message = await publish_panel(interaction, panel_id, attachment)
    except (discord.HTTPException, ValueError, OSError):
        db()["panels"].pop(panel_id, None)
        save_database()
        return await interaction.followup.send("تعذر نشر البانل. تحقق من الصورة وصلاحيات الروم.", ephemeral=True)

    await send_ticket_log(interaction.guild, "admin", "🖥️ إنشاء بانل", fields=[
        ("🖥️ البانل", panel_id, True), ("👤 بواسطة", interaction.user.mention, True),
        ("📌 الروم", interaction.channel.mention, True), ("🏷️ العنوان", title, False)
    ], color=discord.Color.green())

    await interaction.followup.send(
        embed=make_embed(
            "✅ تم إنشاء البانل",
            f"تم إنشاء البانل بنجاح.\n\n"
            f"🆔 **المعرف:** `{panel_id}`\n"
            f"📌 **البانل:** {message.jump_url}\n\n"
            f"🎫 حالياً لا توجد تذاكر داخل هذا البانل.\n"
            f"استخدم `/ticket-panel` لإضافة تذكرة إليه.",
            discord.Color.green()
        ),
        ephemeral=True
    )



async def delete_ticket_panel(
    interaction: discord.Interaction,
    panel_id: str
):
    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message(
            "❌ هذا الأمر للمشرفين فقط",
            ephemeral=True
        )
        return

    panel = db()["panels"].get(panel_id)

    if not panel:
        await interaction.response.send_message(
            "❌ لم يتم العثور على هذا البانل",
            ephemeral=True
        )
        return

    await interaction.response.defer(ephemeral=True, thinking=True)
    channel = interaction.guild.get_channel(panel.get("channel"))
    if channel and panel.get("message_id"):
        try:
            message = await channel.fetch_message(panel["message_id"])
            await message.delete()
        except discord.NotFound:
            pass
        except discord.HTTPException:
            return await interaction.followup.send("تعذر حذف الرسالة. تحقق من صلاحيات الروم.", ephemeral=True)

    del db()["panels"][panel_id]
    save_database()
    await send_ticket_log(interaction.guild, "admin", "🗑️ حذف بانل", fields=[
        ("🖥️ البانل", panel_id, True), ("👤 بواسطة", interaction.user.mention, True)
    ], color=discord.Color.red())

    await interaction.followup.send(
        f"✅ تم حذف البانل `{panel_id}` بنجاح",
        ephemeral=True
    )


# ==================================
# ربط التذاكر بالبانلات
# ==================================

async def refresh_panel_message(guild, panel_id):
    panel = db()["panels"].get(panel_id)
    if not panel:
        return False

    channel = guild.get_channel(panel.get("channel"))
    if not channel:
        return False

    try:
        message = await channel.fetch_message(panel.get("message_id"))
        await deliver_ticket_panel(message.edit, TicketPanel(panel_id))
        return True
    except Exception as e:
        print(f"Panel refresh error: {e}")
        return False


async def panel_add_ticket(
    interaction: discord.Interaction,
    panel_id: str,
    ticket_id: str
):
    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message(
            "❌ هذا الأمر للمشرفين فقط.",
            ephemeral=True
        )
        return

    panel = db()["panels"].get(panel_id)
    if not panel:
        await interaction.response.send_message(
            f"❌ البانل `{panel_id}` غير موجود.",
            ephemeral=True
        )
        return

    ticket = db()["tickets"].get(ticket_id)
    if not ticket:
        await interaction.response.send_message(
            f"❌ نوع التذكرة `{ticket_id}` غير موجود.",
            ephemeral=True
        )
        return

    if ticket_id in panel.get("tickets", []):
        await interaction.response.send_message(
            f"⚠️ التذكرة **{ticket['name']}** موجودة بالفعل داخل `{panel_id}`.",
            ephemeral=True
        )
        return

    panel.setdefault("tickets", [])
    if len(panel["tickets"]) >= 24:
        return await interaction.response.send_message("البانل ممتلئ.", ephemeral=True)
    await interaction.response.defer(ephemeral=True, thinking=True)
    panel["tickets"].append(ticket_id)
    save_database()
    await send_ticket_log(interaction.guild, "admin", "➕ إضافة نوع تذكرة إلى بانل", fields=[
        ("🖥️ البانل", panel_id, True), ("🎫 التذكرة", ticket["name"], True),
        ("👤 بواسطة", interaction.user.mention, True)
    ], color=discord.Color.green())

    updated = await refresh_panel_message(interaction.guild, panel_id)

    await interaction.followup.send(
        embed=make_embed(
            "✅ تمت إضافة التذكرة",
            f"🎫 **التذكرة:** {ticket['name']}\n"
            f"🆔 **المعرف:** `{ticket_id}`\n\n"
            f"🖥️ **البانل:** `{panel_id}`\n\n"
            f"{'🔄 تم تحديث البانل مباشرة.' if updated else '⚠️ تمت الإضافة لكن تعذر تحديث رسالة البانل.'}",
            discord.Color.green()
        ),
        ephemeral=True
    )


async def panel_remove_ticket(
    interaction: discord.Interaction,
    panel_id: str,
    ticket_id: str
):
    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message(
            "❌ هذا الأمر للمشرفين فقط.",
            ephemeral=True
        )
        return

    panel = db()["panels"].get(panel_id)
    if not panel:
        await interaction.response.send_message(
            f"❌ البانل `{panel_id}` غير موجود.",
            ephemeral=True
        )
        return

    if ticket_id not in panel.get("tickets", []):
        await interaction.response.send_message(
            "❌ هذه التذكرة غير موجودة داخل هذا البانل.",
            ephemeral=True
        )
        return

    await interaction.response.defer(ephemeral=True, thinking=True)
    panel["tickets"].remove(ticket_id)
    save_database()
    await send_ticket_log(interaction.guild, "admin", "➖ إزالة نوع تذكرة من بانل", fields=[
        ("🖥️ البانل", panel_id, True), ("🎫 التذكرة", ticket_id, True),
        ("👤 بواسطة", interaction.user.mention, True)
    ], color=discord.Color.red())

    updated = await refresh_panel_message(interaction.guild, panel_id)
    ticket = db()["tickets"].get(ticket_id)
    ticket_name = ticket["name"] if ticket else ticket_id

    await interaction.followup.send(
        embed=make_embed(
            "✅ تمت إزالة التذكرة",
            f"🎫 **التذكرة:** {ticket_name}\n"
            f"🆔 **المعرف:** `{ticket_id}`\n"
            f"🖥️ **البانل:** `{panel_id}`\n\n"
            f"{'🔄 تم تحديث البانل.' if updated else '⚠️ تمت الإزالة لكن تعذر تحديث البانل.'}",
            discord.Color.green()
        ),
        ephemeral=True
    )


async def panel_tickets(
    interaction: discord.Interaction,
    panel_id: str
):
    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message(
            "❌ هذا الأمر للمشرفين فقط.",
            ephemeral=True
        )
        return

    panel = db()["panels"].get(panel_id)
    if not panel:
        await interaction.response.send_message(
            f"❌ البانل `{panel_id}` غير موجود.",
            ephemeral=True
        )
        return

    ticket_ids = panel.get("tickets", [])
    if not ticket_ids:
        await interaction.response.send_message(
            f"📭 البانل `{panel_id}` لا يحتوي على أي تذاكر.",
            ephemeral=True
        )
        return

    embed = discord.Embed(
        title=f"🎫 تذاكر {panel_id}",
        color=discord.Color.blue()
    )

    text = ""
    for ticket_id in ticket_ids:
        ticket = db()["tickets"].get(ticket_id)
        if ticket:
            text += (
                f"{ticket.get('emoji', '🎫')} "
                f"**{ticket['name']}**\n"
                f"🆔 `{ticket_id}`\n\n"
            )

    if not text:
        text = "❌ لا توجد تذاكر صالحة."

    embed.description = text[:4096]
    await interaction.response.send_message(embed=embed, ephemeral=True)


# ==================================
# القوائم والبانل الموحد
# ==================================

def panel_option_emoji(value):
    """Keep Discord mentions and Unicode. Reject placeholders and plain text."""
    value = value.strip() if isinstance(value, str) else ""
    if re.fullmatch(r"<a?:[a-zA-Z0-9_]{1,32}:[0-9]{15,20}>", value):
        return value
    if re.fullmatch(r"[0-9#*]\ufe0f?\u20e3", value):
        return value
    if not value or len(value) > 32 or re.search(r"[\x00-\x7f\s]", value):
        return "🎫"
    if not re.search(r"[\u00a9\u00ae\u203c-\u3299\U0001f000-\U0001faff]", value):
        return "🎫"
    return value


async def deliver_ticket_panel(send, view, *, image=None, **kwargs):
    """Retry a rejected component payload once, without changing stored settings."""
    def payload():
        if image is None:
            return kwargs
        data, filename, editing = image
        upload = discord.File(io.BytesIO(data), filename=filename)
        return dict(kwargs, attachments=[upload]) if editing else dict(kwargs, file=upload)

    try:
        return await send(view=view, **payload())
    except discord.HTTPException as exc:
        if exc.code != 50035:
            raise
        indices = re.findall(r"options\.(\d+)\.emoji\b", exc.text or "")
        options = view.children[0].options
        bad = {int(i) for i in indices if int(i) < len(options) - 1}
        if not bad:
            raise
        for index in bad:
            options[index].emoji = "🎫"
        log.warning("Replaced rejected ticket emoji in panel %s, options %s", view.panel_id, sorted(bad))
    return await send(view=view, **payload())


class TicketSelect(discord.ui.Select):

    def __init__(self, panel_id):
        self.panel_id = panel_id
        panel = db()["panels"].get(panel_id)
        options = []

        if panel:
            panel_tickets = panel.get("tickets", [])
            for ticket_id in panel_tickets[:24]:
                data = db()["tickets"].get(ticket_id)
                if not data:
                    continue

                options.append(
                    discord.SelectOption(
                        label=data["name"][:100],
                        value=ticket_id,
                        description=data.get(
                            "panel_description",
                            data.get("description", "فتح تذكرة")
                        )[:100],
                        emoji=panel_option_emoji(data.get("emoji"))
                    )
                )

        if not options:
            options.append(
                discord.SelectOption(
                    label="لا توجد تذاكر",
                    value="none",
                    description="لا توجد تذاكر مضافة لهذا البانل",
                    emoji="❌"
                )
            )

        options.append(
            discord.SelectOption(
                label="تحديث القائمة",
                value="refresh_menu",
                description="إعادة تحميل أنواع التذاكر",
                emoji="🔄"
            )
        )

        super().__init__(
            placeholder="🎫 Choose a ticket type" if preferences(_guild_id.get())["language"]=="en" else "🎫 اختر نوع التذكرة",
            options=options,
            custom_id=f"ticket_select_{panel_id}"
        )

    async def callback(self, interaction: discord.Interaction):
        ticket_type = self.values[0]

        if ticket_type == "refresh_menu":
            await interaction.response.defer()
            await deliver_ticket_panel(interaction.edit_original_response, TicketPanel(self.panel_id))
            return

        if ticket_type == "none":
            await interaction.response.send_message(
                "❌ لا توجد تذاكر مضافة لهذا البانل حالياً.",
                ephemeral=True
            )
            return

        user_id = interaction.user.id
        ticket_settings = db()["tickets"].get(ticket_type)

        if not ticket_settings:
            await interaction.response.send_message(
                "❌ نوع التذكرة لم يعد موجوداً.",
                ephemeral=True
            )
            return

        denied=opening_error(interaction.user,ticket_type)
        if denied:
            return await interaction.response.send_message(denied,ephemeral=True)

        if ticket_settings.get("ask_reason"):
            await interaction.response.send_modal(
                TicketFormModal(ticket_type, self.panel_id)
            )
            return

        await create_ticket(
            interaction,
            ticket_type,
            None,
            self.panel_id
        )



# ==================================
# View البانل
# ==================================

class TicketPanel(GuildView):

    def __init__(self, panel_id):
        super().__init__(timeout=None)
        self.panel_id = panel_id
        self.add_item(
            TicketSelect(panel_id)
        )


# ==================================
# نظام نماذج التذاكر (Ticket Forms)
# ==================================

class TicketFormModal(GuildModal):

    def __init__(self, ticket_type, panel_id=None):
        super().__init__(title="معلومات فتح التذكرة")
        self.ticket_type = ticket_type
        self.panel_id = panel_id

        self.question1 = discord.ui.TextInput(
            label="ماذا تريد؟",
            placeholder="اكتب طلبك بالتفصيل",
            required=True,
            max_length=300
        )

        self.question2 = discord.ui.TextInput(
            label="التفاصيل الإضافية",
            placeholder="اكتب أي معلومات تساعد الإدارة",
            required=False,
            max_length=300
        )

        self.add_item(self.question1)
        self.add_item(self.question2)


    async def on_submit(self, interaction: discord.Interaction):

        reason = (
            f"📜 الطلب:\n{self.question1.value}\n\n"
            f"📌 التفاصيل:\n{self.question2.value}"
        )

        await create_ticket(
            interaction,
            self.ticket_type,
            reason,
            self.panel_id
        )



@admin.command(name="form",
    description="تفعيل نموذج أسئلة لنوع تذكرة"
)
@app_commands.describe(
    ticket_id="معرف نوع التذكرة"
)
async def ticket_form(
    interaction: discord.Interaction,
    ticket_id: str
):

    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message(
            "❌ هذا الأمر للمشرفين فقط",
            ephemeral=True
        )
        return


    if ticket_id not in db()["tickets"]:
        await interaction.response.send_message(
            "❌ نوع التذكرة غير موجود",
            ephemeral=True
        )
        return


    db()["tickets"][ticket_id]["ask_reason"] = True

    save_database()


    await interaction.response.send_message(
        embed=make_embed(
            "✅ تم تفعيل النموذج",
            f"تم تفعيل أسئلة الفتح لنوع التذكرة:\n🎫 {db()['tickets'][ticket_id]['name']}",
            discord.Color.green()
        ),
        ephemeral=True
    )


# ==================================
# نظام فتح التذاكر والترانسكريبت
# ==================================

async def create_transcript(channel):
    messages = []
    async for message in channel.history(limit=None, oldest_first=True):
        timestamp = message.created_at.strftime("%Y-%m-%d %H:%M:%S")
        author = f"{message.author.name}#{message.author.discriminator}" if message.author.discriminator != "0" else message.author.name
        avatar = message.author.display_avatar.url
        content = message.content or ""
        
        embeds_html = ""
        for embed in message.embeds:
            embeds_html += f"""
            <div style="background-color: #2f3136; border-left: 4px solid #7289da; padding: 10px; margin-top: 5px; border-radius: 4px;">
                <b style="color: #ffffff;">{html.escape(embed.title or '')}</b>
                <p style="color: #dcddde; white-space: pre-wrap;">{html.escape(embed.description or '')}</p>
            </div>
            """

        attachments_html = ""
        for att in message.attachments:
            attachments_html += f'<br><a href="{html.escape(att.url)}" target="_blank" style="color: #00b0f4;">📎 {html.escape(att.filename)}</a>'

        messages.append(f"""
        <div style="display: flex; margin-bottom: 15px; font-family: Arial, sans-serif;">
            <img src="{html.escape(avatar)}" style="width: 40px; height: 40px; border-radius: 50%; margin-right: 15px;">
            <div>
                <div><b>{html.escape(author)}</b> <span style="font-size: 11px; color: #72767d; margin-left: 5px;">{timestamp}</span></div>
                <div style="color: #dcddde; white-space: pre-wrap; margin-top: 2px;">{html.escape(content)}</div>
                {embeds_html}
                {attachments_html}
            </div>
        </div>
        """)

    html_content = f"""
    <html>
    <head>
        <meta charset="utf-8">
        <title>Transcript - {html.escape(channel.name)}</title>
    </head>
    <body style="background-color: #36393f; color: #dcddde; padding: 20px;">
        <h2 style="color: #ffffff; border-bottom: 1px solid #4f545c; padding-bottom: 10px;">📜 سجل التذكرة: {html.escape(channel.name)}</h2>
        {"".join(messages)}
    </body>
    </html>
    """

    return discord.File(io.BytesIO(html_content.encode("utf-8")), filename=f"transcript-{channel.id}.html")


async def send_open_log(interaction, channel, ticket):
    settings = db()["tickets"].get(ticket["type"])
    if not settings:
        return
    def fmt(value):
        try: return f"<t:{int(datetime.fromisoformat(value).timestamp())}:F>"
        except Exception: return value or "غير معروف"
    await send_ticket_log(interaction.guild, "open", "🎫 فتح تذكرة", fields=[
        ("👤 صاحب التذكرة", f"<@{ticket['owner']}>", True),
        ("🎟️ النوع", settings.get("name", "غير معروف"), True),
        ("📌 الروم", channel.mention, True),
        ("🖥️ البانل", ticket.get("panel_id", "غير محدد"), True),
        ("📅 وقت الفتح", fmt(ticket.get("created")), True),
        ("👑 المستلم", f"<@{ticket['claimed']}>" if ticket.get("claimed") else "لم يتم الاستلام بعد", True),
        ("📜 سبب الفتح", ticket.get("reason") or "بدون سبب", False),
    ], color=discord.Color.green())


async def send_claim_log(interaction, channel, ticket):
    settings = db()["tickets"].get(ticket.get("type"))
    def fmt(value):
        try: return f"<t:{int(datetime.fromisoformat(value).timestamp())}:F>"
        except Exception: return value or "غير معروف"
    await send_ticket_log(interaction.guild, "claim", "👑 استلام تذكرة", fields=[
        ("👤 صاحب التذكرة", f"<@{ticket.get('owner')}>", True),
        ("🎟️ النوع", settings.get("name", "غير معروف") if settings else "غير معروف", True),
        ("👑 المستلم", interaction.user.mention, True),
        ("📌 الروم", channel.mention, True),
        ("📅 وقت الاستلام", fmt(ticket.get("claimed_at")), True),
        ("⏱️ وقت الفتح", fmt(ticket.get("created")), True),
    ], color=discord.Color.gold())


async def send_close_log(interaction, channel, transcript=None, close_reason=None):
    ticket = db()["open_tickets"].get(str(channel.id))
    if not ticket:
        return
    settings = db()["tickets"].get(ticket["type"])
    def fmt(value):
        try: return f"<t:{int(datetime.fromisoformat(value).timestamp())}:F>"
        except Exception: return value or "غير معروف"
    notes = "\n".join(f"• <@{n.get('staff')}> — {n.get('note','')}" for n in ticket.get("notes", [])) or "لا توجد ملاحظات"
    return await send_ticket_log(interaction.guild, "close", "🔒 إغلاق تذكرة", fields=[
        ("👤 صاحب التذكرة", f"<@{ticket.get('owner')}>", True),
        ("🎟️ النوع", settings.get("name", "غير معروف") if settings else "غير معروف", True),
        ("📌 الروم", f"#{channel.name}", True),
        ("👑 المستلم", f"<@{ticket['claimed']}>" if ticket.get("claimed") else "لا يوجد", True),
        ("🔒 أغلقها", f"<@{ticket.get('closed_by')}>" if ticket.get("closed_by") else interaction.user.mention, True),
        ("📅 وقت الفتح", fmt(ticket.get("created")), True),
        ("👑 وقت الاستلام", fmt(ticket.get("claimed_at")), True),
        ("🔒 وقت الإغلاق", fmt(ticket.get("closed_at")), True),
        ("📝 سبب الإغلاق", close_reason or "لم يتم تحديد سبب", False),
        ("📑 الملاحظات", notes, False),
    ], color=discord.Color.red(), file_path=transcript)


def normalize_ticket_emoji(value):
    """تحويل الإيموجي المخصص إلى اسم آمن عند استخدامه داخل اسم الروم."""
    value = str(value or "").strip()
    match = re.fullmatch(r"<a?:([^:>]+):\d+>", value)
    if match:
        return match.group(1)
    if re.fullmatch(r"a?emoji_\d+", value, flags=re.IGNORECASE):
        return ""
    return value


def sanitize_ticket_channel_name(name, fallback="ticket"):
    """تنظيف اسم الروم ومنع ظهور aemoji_ID أو صيغ Discord غير الصالحة."""
    name = str(name or "").strip()
    name = re.sub(r"<a?:([^:>]+):\d+>", lambda m: m.group(1), name)
    name = re.sub(r"\s+", "-", name)
    name = re.sub(r"-{2,}", "-", name)
    name = name.replace("@", "").replace("#", "")
    name = name.strip("- ")
    return (name or fallback)[:100]


_opening = set()


def opening_error(user,ticket_type):
    settings=db()["tickets"].get(ticket_type)
    if not settings:
        return "هذا النوع غير موجود."
    if set(settings.get("blocked_roles",[])).intersection(r.id for r in user.roles):
        return "إحدى رتبك ممنوعة من فتح هذا النوع."
    rows=[t for t in db()["open_tickets"].values() if t.get("owner")==user.id and not t.get("closed")]
    if len(rows)>=int(settings.get("max_tickets") or 1):
        return "وصلت إلى حد التذاكر المفتوحة."
    if settings.get("prevent_same_type",True) and any(t.get("type")==ticket_type for t in rows):
        return "لديك تذكرة مفتوحة من هذا النوع."


async def create_ticket(interaction, ticket_type, reason=None, panel_id=None):
    key = (interaction.guild.id, interaction.user.id)
    denied=opening_error(interaction.user,ticket_type)
    if key in _opening or denied:
        return await interaction.response.send_message(denied or "تذكرتك قيد الإنشاء.",ephemeral=True)
    if ticket_type not in db()["panels"].get(panel_id, {}).get("tickets", []):
        return await interaction.response.send_message("لم يعد هذا الخيار متاحاً.", ephemeral=True)
    _opening.add(key)
    try:
        await interaction.response.defer(ephemeral=True, thinking=True)
        await _open_channel(interaction, ticket_type, reason, panel_id)
    except discord.HTTPException:
        log.exception("Ticket creation or notification failed")
        saved = next((cid for cid, item in db()["open_tickets"].items()
                      if item["owner"] == key[1] and not item.get("closed")), None)
        message = f"تم فتح <#{saved}> لكن تعذر إرسال بعض الرسائل." if saved else "تعذر إنشاء التذكرة، راجع صلاحيات البوت."
        await interaction.followup.send(message, ephemeral=True)
    finally:
        _opening.discard(key)


async def _open_channel(interaction, ticket_type, reason, panel_id):
    settings = db()["tickets"].get(ticket_type)
    if not settings:
        if not interaction.response.is_done():
            await interaction.response.send_message("❌ نوع التذكرة غير موجود", ephemeral=True)
        return

    category_id = settings.get("open_category")
    category = interaction.guild.get_channel(category_id) if category_id else None

    # عداد مستقل لكل نوع تذكرة، ويتم حفظه في قاعدة البيانات
    settings["counter"] = int(settings.get("counter", 0)) + 1
    number = settings["counter"]

    # استبدال المتغيرات داخل صيغة اسم الروم
    name_format = settings.get("name_format", "{emoji}・{count}")
    replacements = {
        "{count}": str(number),
        "{emoji}": normalize_ticket_emoji(settings.get("emoji", "🎫")) or "ticket",
        "{name}": str(settings.get("name", "ticket")),
        "{user}": str(interaction.user.name),
        "{userid}": str(interaction.user.id),
        "{id}": str(number),
    }
    channel_name = name_format
    for placeholder, value in replacements.items():
        channel_name = channel_name.replace(placeholder, value)

    # Discord يفرض حداً أقصى لطول اسم الروم
    channel_name = sanitize_ticket_channel_name(channel_name, fallback=f"ticket-{number}")
    if not channel_name:
        channel_name = f"{settings.get('emoji', '🎫')}・{number}"

    overwrites = {
        interaction.guild.default_role: discord.PermissionOverwrite(view_channel=False),
        interaction.user: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
    }

    overwrites[interaction.guild.me] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
    for role_id in settings.get("staff_roles", []):
        role = interaction.guild.get_role(role_id)
        if role and not role.is_default():
            overwrites[role] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)

    channel = await interaction.guild.create_text_channel(
        name=channel_name,
        category=category,
        overwrites=overwrites
    )

    db()["open_tickets"][str(channel.id)] = {
        "owner": interaction.user.id,
        "user": str(interaction.user.id),
        "type": ticket_type,
        "created": str(datetime.now()),
        "claimed": None,
        "reason": reason,
        "panel_id": panel_id,
        "closed": False,
        "closed_by": None,
        "closed_at": None,
        "claimed_at": None,
        "rating": None,
        "rating_reason": None,
        "priority": "normal",
        "last_activity": str(datetime.now()),
        "added_members": []
    }

    db()["stats"]["total_opened"] += 1
    settings["opened"] += 1
    save_database()

    colors = {
        "blue": discord.Color.blue(),
        "red": discord.Color.red(),
        "green": discord.Color.green(),
        "gold": discord.Color.gold()
    }
    embed_color = colors.get(settings.get("color"), discord.Color.blue())

    welcome_text = settings.get("welcome_message", "أهلاً {user} 👋\nسيتم الرد عليك قريباً.")
    staff_role_id = settings.get("staff_mention_role")
    staff_role = interaction.guild.get_role(int(staff_role_id)) if staff_role_id else None
    staff_mention = staff_role.mention if staff_role else ""
    welcome_text = welcome_text.replace("{user}", interaction.user.mention).replace("{staff}", staff_mention)
    embed = discord.Embed(
        title=f"{settings['emoji']} {settings['name']}",
        description=welcome_text,
        color=embed_color
    )

    embed.add_field(name="👤 صاحب التذكرة", value=interaction.user.mention, inline=False)
    embed.add_field(name="🔢 رقم التذكرة", value=f"#{number}", inline=False)

    if reason:
        embed.add_field(name="📜 السبب", value=reason, inline=False)

    if settings.get("ticket_image") or settings.get("image"):
        embed.set_image(url=settings.get("ticket_image") or settings.get("image"))

    embed.set_footer(text="نظام التذاكر الاحترافي")

    await channel.send(
        content=staff_mention or None,
        embed=embed,
        view=TicketButtons(settings.get("claim",True)),
        allowed_mentions=discord.AllowedMentions(roles=True, users=True, everyone=False, replied_user=False)
    )
    await send_open_log(interaction, channel, db()["open_tickets"][str(channel.id)])

    message="Ticket opened" if preferences(interaction.guild.id)["language"]=="en" else "تم فتح التذكرة"
    await interaction.followup.send(f"✅ {message} {channel.mention}", ephemeral=True)


# ==================================
# أزرار وأدوات داخل التذكرة
# ==================================

class TicketButtons(GuildView):

    def __init__(self,claim=True):
        super().__init__(timeout=None)
        if not claim:
            self.remove_item(self.claim)

    @discord.ui.button(
        label="Claim",
        emoji="👑",
        style=discord.ButtonStyle.blurple,
        custom_id="claim_button_secure"
    )
    async def claim(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not check_staff(interaction):
            await interaction.response.send_message("❌ ليس لديك صلاحية لاستلام التذكرة", ephemeral=True)
            return

        ticket = db()["open_tickets"].get(str(interaction.channel.id))
        if not ticket:
            await interaction.response.send_message("❌ التذكرة غير موجودة", ephemeral=True)
            return

        if not db()["tickets"].get(ticket["type"],{}).get("claim",True):
            return await interaction.response.send_message("الاستلام معطّل لهذا النوع.",ephemeral=True)
        if ticket.get("closed") or ticket.get("claimed"):
            await interaction.response.send_message("⚠️ هذه التذكرة تم استلامها مسبقاً", ephemeral=True)
            return

        ticket["claimed"] = interaction.user.id
        ticket["claimed_at"] = str(datetime.now())
        staff = str(interaction.user.id)
        if staff not in db()["stats"]["staff"]:
            db()["stats"]["staff"][staff] = {"claimed": 0, "closed": 0}
        db()["stats"]["staff"][staff]["claimed"] += 1
        db()["stats"]["logs"].append({
            "user": str(interaction.user.id),
            "action": "استلم التذكرة",
            "time": str(datetime.now())
        })
        save_database()
        if db()["tickets"].get(ticket.get("type"), {}).get("private_mode"):
            await apply_private_ticket_permissions(interaction.channel, ticket)
        await send_claim_log(interaction, interaction.channel, ticket)

        await interaction.channel.send(embed=make_embed(
            "👑 تم استلام التذكرة",
            f"الإداري المسؤول الآن:\n{interaction.user.mention}",
            discord.Color.gold()
        ))
        await interaction.response.send_message("👑 تم استلام التذكرة بنجاح", ephemeral=True)

    @discord.ui.button(label="إغلاق", style=discord.ButtonStyle.danger, custom_id="onix_owner_close")
    async def close(self, interaction, button):
        await close_ticket.callback(interaction)

    @discord.ui.button(
        label="Ticket Settings",
        emoji="⚙️",
        style=discord.ButtonStyle.gray,
        custom_id="ticket_settings_button_secure"
    )
    async def settings(self, interaction: discord.Interaction, button: discord.ui.Button):
        ticket = db()["open_tickets"].get(str(interaction.channel.id))
        if not ticket:
            await interaction.response.send_message("❌ هذا الروم ليس تذكرة", ephemeral=True)
            return
        if not check_staff(interaction):
            await interaction.response.send_message("❌ لا تملك صلاحية إدارة هذه التذكرة", ephemeral=True)
            return
        await interaction.response.send_message(
            embed=build_ticket_settings_embed(ticket),
            view=TicketManagementView(str(interaction.channel.id)),
            ephemeral=True
        )


# ==================================
# نظام التقييم والإغلاق
# ==================================

async def finish_close(interaction, ticket):
    channel = interaction.channel
    try:
        if db()["log_channels"].get("close"):
            transcript = await create_transcript(channel) if db()["tickets"].get(ticket["type"],{}).get("transcript",True) else None
            if not await send_close_log(interaction, channel, transcript, ticket["close_reason"]):
                raise RuntimeError("Transcript delivery failed")
        await channel.delete(reason="Ticket closed")
    except (discord.HTTPException, RuntimeError):
        log.exception("Ticket retained after close failure")
        ticket.update(closed=False, closed_at=None, closed_by=None)
        save_database()
        await interaction.followup.send("تعذر حفظ السجل أو حذف القناة. بقيت مفتوحة، راجع صلاحيات البوت.", ephemeral=True)


class AdminCloseReasonModal(GuildModal):
    def __init__(self, ticket_channel_id):
        super().__init__(title="سبب إغلاق التذكرة")
        self.ticket_channel_id = ticket_channel_id
        self.reason = discord.ui.TextInput(
            label="سبب الإغلاق",
            placeholder="اكتب سبب إغلاق التذكرة...",
            required=True, min_length=2, max_length=1000,
            style=discord.TextStyle.paragraph
        )
        self.add_item(self.reason)

    async def on_submit(self, interaction: discord.Interaction):
        if not check_staff(interaction):
            await interaction.response.send_message("❌ لا تملك صلاحية إغلاق التذكرة.", ephemeral=True)
            return

        channel = interaction.channel
        channel_id = str(channel.id)
        ticket = db()["open_tickets"].get(channel_id)
        if not ticket:
            await interaction.response.send_message("❌ التذكرة غير موجودة.", ephemeral=True)
            return
        if ticket.get("closed"):
            await interaction.response.send_message("⚠️ التذكرة مغلقة بالفعل.", ephemeral=True)
            return

        reason = self.reason.value.strip()
        ticket["closed"] = True
        ticket["closed_by"] = interaction.user.id
        ticket["closed_at"] = str(datetime.now())
        ticket["close_reason"] = reason

        staff = str(interaction.user.id)
        if staff not in db()["stats"]["staff"]:
            db()["stats"]["staff"][staff] = {"claimed": 0, "closed": 0}
        db()["stats"]["staff"][staff]["closed"] += 1
        db()["stats"]["logs"].append({
            "user": str(interaction.user.id),
            "action": f"أغلق التذكرة: {reason}",
            "time": str(datetime.now())
        })
        save_database()

        await interaction.response.send_message("جارٍ إغلاق التذكرة.", ephemeral=True)
        await finish_close(interaction, ticket)


class CloseRatingReasonModal(GuildModal):
    def __init__(self, ticket_channel_id, stars):
        super().__init__(title="سبب التقييم المنخفض")
        self.ticket_channel_id = ticket_channel_id
        self.stars = stars
        self.reason = discord.ui.TextInput(
            label="سبب التقييم",
            placeholder="اكتب سبب إعطائك أقل من 5 نجوم...",
            required=True, min_length=3, max_length=1000,
            style=discord.TextStyle.paragraph
        )
        self.add_item(self.reason)

    async def on_submit(self, interaction: discord.Interaction):
        if not self.reason.value.strip():
            await interaction.response.send_message("❌ يجب كتابة سبب التقييم.", ephemeral=True)
            return
        await RatingView(self.ticket_channel_id).finalize_rating(
            interaction, self.stars, self.reason.value.strip()
        )


class RatingView(GuildView):
    def __init__(self, ticket_channel_id):
        super().__init__(timeout=None)
        self.ticket_channel_id = ticket_channel_id

    async def start_rating(self, interaction, stars):
        ticket = db()["open_tickets"].get(str(self.ticket_channel_id))
        if not ticket:
            await interaction.response.send_message("❌ التذكرة غير موجودة.", ephemeral=True)
            return
        is_owner = interaction.user.id == ticket.get("owner")
        if not is_owner:
            await interaction.response.send_message("❌ لا تملك صلاحية تقييم هذه التذكرة.", ephemeral=True)
            return
        if stars < 5:
            await interaction.response.send_modal(CloseRatingReasonModal(self.ticket_channel_id, stars))
        else:
            await self.finalize_rating(interaction, stars)

    async def finalize_rating(self, interaction, stars, rating_reason=None):
        ticket = db()["open_tickets"].get(str(self.ticket_channel_id))
        if (not ticket or ticket.get("closed") or ticket.get("rating")
                or ticket["owner"] != interaction.user.id or interaction.channel.id != self.ticket_channel_id):
            return await interaction.response.send_message("هذا التقييم غير متاح.", ephemeral=True)
        ticket["closed"] = True
        ticket_settings = db()["tickets"].get(ticket["type"])
        if ticket_settings:
            ticket_settings["ratings"].append({
                "user": str(interaction.user.id),
                "stars": stars,
                "staff": ticket.get("claimed"),
                "reason": rating_reason,
                "time": str(datetime.now())
            })

        ticket["rating"] = stars
        ticket["rating_reason"] = rating_reason
        ticket["close_reason"] = "إغلاق بعد إتمام التقييم"
        if not ticket.get("closed_by"):
            ticket["closed_by"] = interaction.user.id
        if not ticket.get("closed_at"):
            ticket["closed_at"] = str(datetime.now())

        save_database()
        await interaction.response.send_message("تم حفظ تقييمك، جارٍ إغلاق التذكرة.", ephemeral=True)
        await send_rating_log(interaction, stars, ticket, rating_reason)

        channel = interaction.channel
        close_cat_id = ticket_settings.get("close_category") if ticket_settings else None
        if close_cat_id:
            close_category = interaction.guild.get_channel(close_cat_id)
            if close_category:
                try:
                    await channel.edit(category=close_category)
                except Exception:
                    pass

        await finish_close(interaction, ticket)

    @discord.ui.button(label="⭐", style=discord.ButtonStyle.gray, custom_id="rating_1_sec")
    async def one(self, interaction, button):
        await self.start_rating(interaction, 1)

    @discord.ui.button(label="⭐⭐", style=discord.ButtonStyle.gray, custom_id="rating_2_sec")
    async def two(self, interaction, button):
        await self.start_rating(interaction, 2)

    @discord.ui.button(label="⭐⭐⭐", style=discord.ButtonStyle.blurple, custom_id="rating_3_sec")
    async def three(self, interaction, button):
        await self.start_rating(interaction, 3)

    @discord.ui.button(label="⭐⭐⭐⭐", style=discord.ButtonStyle.blurple, custom_id="rating_4_sec")
    async def four(self, interaction, button):
        await self.start_rating(interaction, 4)

    @discord.ui.button(label="⭐⭐⭐⭐⭐", style=discord.ButtonStyle.green, custom_id="rating_5_sec")
    async def five(self, interaction, button):
        await self.start_rating(interaction, 5)


async def send_rating_log(interaction, stars, ticket, rating_reason=None):
    staff = ticket.get("claimed")
    await send_ticket_log(interaction.guild, "rating", "⭐ تقييم تذكرة", fields=[
        ("👤 صاحب التذكرة", f"<@{ticket.get('owner')}>", True),
        ("👑 الإداري المستلم", f"<@{staff}>" if staff else "لا يوجد", True),
        ("⭐ التقييم", f"{stars}/5", True),
        ("📝 السبب", rating_reason or "لا يوجد — التقييم 5/5", False),
    ], color=discord.Color.gold())


# ==================================
# أوامر الإدارة داخل التذكرة
# ==================================

LOG_LABELS = {
    "open": "فتح التذاكر", "claim": "الاستلام", "close": "الإغلاق وملف المحادثة",
    "rating": "التقييمات", "note": "الملاحظات", "admin": "إجراءات الإدارة",
}


class TicketLogPanel(GuildView):
    def __init__(self, interaction):
        super().__init__(timeout=600)
        self.owner_id = interaction.user.id
        self.guild_id = interaction.guild.id
        self.kinds = ()
        self.target = None

    async def interaction_check(self, interaction):
        if (interaction.guild and interaction.guild.id == self.guild_id
                and interaction.user.id == self.owner_id
                and interaction.user.guild_permissions.administrator):
            return bind(interaction.guild)
        await interaction.response.send_message("هذه اللوحة خاصة بالإداري الذي فتحها.", ephemeral=True)
        return False

    def summary(self, guild, notice=""):
        embed = make_embed("ONIX • سجلات التذاكر",
                           "اختر نوعاً أو أكثر، ثم حدد الروم واضغط حفظ. يمكنك تكرار الخطوات لباقي الرومات.")
        for kind, label in LOG_LABELS.items():
            cid = db()["log_channels"].get(kind)
            ch = guild.get_channel(cid) if cid else None
            value = ch.mention if ch else ("الروم غير موجود" if cid else "غير محدد")
            embed.add_field(name=label, value=value, inline=True)
        if self.kinds or self.target:
            labels = "، ".join(LOG_LABELS[k] for k in self.kinds) or "اختر نوع السجل"
            target = f"<#{self.target}>" if self.target else "اختر الروم"
            embed.add_field(name="قبل الحفظ", value=f"{labels} ← {target}", inline=False)
        embed.set_footer(text=notice or "اللوحة متاحة لمدة 10 دقائق • اختر رومات خاصة بالإدارة")
        return embed

    async def refresh(self, interaction, notice=""):
        self.save.disabled = not (self.kinds and self.target)
        await interaction.response.edit_message(embed=self.summary(interaction.guild, notice), view=self)

    @discord.ui.select(placeholder="١ • اختر سجلاً أو أكثر", min_values=1, max_values=6,
                       options=[discord.SelectOption(label=v, value=k) for k, v in LOG_LABELS.items()], row=0)
    async def kinds_menu(self, interaction, select):
        self.kinds = tuple(select.values)
        await self.refresh(interaction)

    @discord.ui.select(cls=discord.ui.ChannelSelect, channel_types=[discord.ChannelType.text],
                       placeholder="٢ • اختر روم السجلات", row=1)
    async def room_menu(self, interaction, select):
        self.target = select.values[0].id
        await self.refresh(interaction)

    @discord.ui.button(label="حفظ", style=discord.ButtonStyle.success, disabled=True, row=2)
    async def save(self, interaction, button):
        guild = interaction.guild
        channel = guild.get_channel(self.target) if self.target else None
        if not self.kinds or not isinstance(channel, discord.TextChannel):
            return await self.refresh(interaction, "حدد نوع السجل واختر روماً نصياً موجوداً.")
        if channel.permissions_for(guild.default_role).view_channel:
            return await self.refresh(interaction, "هذا الروم ظاهر للجميع. اختر روماً خاصاً بالإدارة.")
        perms = channel.permissions_for(guild.me)
        if not (perms.view_channel and perms.send_messages and perms.embed_links):
            return await self.refresh(interaction, "يحتاج البوت لرؤية الروم وإرسال الرسائل والروابط المضمّنة.")
        if "close" in self.kinds and not perms.attach_files:
            return await self.refresh(interaction, "يحتاج البوت لصلاحية إرفاق الملفات لإرسال سجل الإغلاق.")
        config = db()["log_channels"]
        previous = config.copy()
        config.update(dict.fromkeys(self.kinds, channel.id))
        try:
            save_database()
        except OSError:
            config.update(previous)
            log.exception("Ticket log settings could not be saved")
            return await self.refresh(interaction, "تعذّر حفظ التعديل. بقيت الإعدادات السابقة.")
        count = len(self.kinds)
        self.kinds, self.target = (), None
        await self.refresh(interaction, f"تم حفظ {count} من السجلات في #{channel.name}")


@app_commands.command(name="ticket-log", description="فتح لوحة إعداد رومات سجلات التذاكر")
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
async def ticket_log(interaction: discord.Interaction):
    if not bind(interaction.guild) or not interaction.user.guild_permissions.administrator:
        return await interaction.response.send_message("هذه اللوحة للإدارة فقط.", ephemeral=True)
    panel = TicketLogPanel(interaction)
    await interaction.response.send_message(embed=panel.summary(interaction.guild), view=panel, ephemeral=True)


@tickets.command(name="claim", description="استلام التذكرة")
async def claim_ticket(interaction: discord.Interaction):
    if not check_staff(interaction):
        await interaction.response.send_message("❌ ليس لديك صلاحية لاستلام التذكرة", ephemeral=True)
        return

    ticket = get_ticket_from_channel(interaction.channel.id)
    if not ticket:
        await interaction.response.send_message("❌ التذكرة غير موجودة", ephemeral=True)
        return

    if not db()["tickets"].get(ticket["type"],{}).get("claim",True):
        return await interaction.response.send_message("الاستلام معطّل لهذا النوع.",ephemeral=True)
    if ticket.get("closed") or ticket.get("claimed"):
        await interaction.response.send_message("⚠️ هذه التذكرة تم استلامها مسبقاً", ephemeral=True)
        return

    ticket["claimed"] = interaction.user.id
    ticket["claimed_at"] = str(datetime.now())
    
    staff = str(interaction.user.id)
    if staff not in db()["stats"]["staff"]:
        db()["stats"]["staff"][staff] = {"claimed": 0, "closed": 0}
    db()["stats"]["staff"][staff]["claimed"] += 1

    db()["stats"]["logs"].append({
        "user": str(interaction.user.id),
        "action": "استلم التذكرة",
        "time": str(datetime.now())
    })

    save_database()
    if db()["tickets"].get(ticket.get("type"), {}).get("private_mode"):
        await apply_private_ticket_permissions(interaction.channel, ticket)
    await send_claim_log(interaction, interaction.channel, ticket)
    
    embed = make_embed(
        "👑 تم استلام التذكرة",
        f"الإداري المسؤول الآن:\n{interaction.user.mention}",
        discord.Color.gold()
    )
    await interaction.channel.send(embed=embed)
    await interaction.response.send_message("👑 تم استلام التذكرة", ephemeral=True)



@tickets.command(name="close", description="إغلاق التذكرة من الإدارة مع سبب")
async def close_ticket(interaction: discord.Interaction):
    row = get_ticket_from_channel(interaction.channel.id)
    if row and row["owner"] == interaction.user.id and not row.get("closed"):
        if not db()["tickets"].get(row["type"],{}).get("rating",True):
            view=GuildView(timeout=60)
            button=discord.ui.Button(label="تأكيد إغلاق التذكرة",style=discord.ButtonStyle.danger)
            async def confirm(i):
                current=get_ticket_from_channel(i.channel.id)
                if current is not row or row.get("closed") or i.user.id!=row["owner"]:
                    return await i.response.send_message("الطلب غير متاح.",ephemeral=True)
                row.update(closed=True,closed_by=i.user.id,closed_at=str(datetime.now()),close_reason="إغلاق من صاحب التذكرة")
                save_database()
                await i.response.send_message("جاري الإغلاق.",ephemeral=True)
                await finish_close(i,row)
            button.callback=confirm
            view.add_item(button)
            return await interaction.response.send_message("سيتم حذف الروم بعد الإغلاق.",view=view,ephemeral=True)
        return await interaction.response.send_message("قيّم الخدمة لإغلاق تذكرتك", view=RatingView(interaction.channel.id), ephemeral=True)
    if not check_staff(interaction):
        await interaction.response.send_message("❌ لا تملك صلاحية إغلاق التذكرة.", ephemeral=True)
        return

    ticket = get_ticket_from_channel(interaction.channel.id)
    if not ticket:
        await interaction.response.send_message("❌ التذكرة غير موجودة.", ephemeral=True)
        return
    if ticket.get("closed"):
        await interaction.response.send_message("⚠️ التذكرة مغلقة بالفعل.", ephemeral=True)
        return

    await interaction.response.send_modal(AdminCloseReasonModal(interaction.channel.id))

@tickets.command(name="rename", description="تغيير اسم التذكرة")
@app_commands.describe(name="الاسم الجديد")
async def rename_ticket(interaction: discord.Interaction, name: str):
    if not check_staff(interaction):
        await interaction.response.send_message("❌ لا تملك صلاحية", ephemeral=True)
        return

    await interaction.channel.edit(name=name)
    await log_ticket_action(interaction, "تغيير اسم التذكرة", f"الاسم الجديد: `{name}`", discord.Color.blue())
    db()["stats"]["logs"].append({
        "user": str(interaction.user.id),
        "action": f"غير اسم التذكرة إلى {name}",
        "time": str(datetime.now())
    })
    save_database()
    await interaction.response.send_message("✅ تم تغيير الاسم")



@tickets.command(name="priority", description="تحديد أولوية التذكرة")
@app_commands.choices(
    level=[
        app_commands.Choice(name="عادي", value="normal"),
        app_commands.Choice(name="مهم", value="important"),
        app_commands.Choice(name="عاجل", value="urgent")
    ]
)
async def priority_ticket(interaction: discord.Interaction, level: app_commands.Choice[str]):
    if not check_staff(interaction):
        await interaction.response.send_message("❌ لا تملك صلاحية", ephemeral=True)
        return

    ticket = get_ticket_from_channel(interaction.channel.id)
    ticket["priority"] = level.value
    ticket["last_activity"] = str(datetime.now())
    save_database()
    await log_ticket_action(interaction, "تغيير أولوية", f"الأولوية الجديدة: **{level.name}**", discord.Color.orange())
    await interaction.response.send_message(f"📌 تم تغيير الأولوية إلى: {level.name}")



@tickets.command(name="add", description="إضافة عضو للتذكرة")
async def ticket_add(interaction: discord.Interaction, member: discord.Member):
    if not check_staff(interaction):
        await interaction.response.send_message("❌ لا تملك صلاحية", ephemeral=True)
        return

    await interaction.channel.set_permissions(member, view_channel=True, send_messages=True)
    ticket = get_ticket_from_channel(interaction.channel.id)
    if ticket:
        ticket.setdefault("added_members", []).append(member.id)
        save_database()
    await log_ticket_action(interaction, "إضافة عضو", f"تمت إضافة {member.mention}", discord.Color.green())
    await interaction.response.send_message(f"✅ تمت إضافة {member.mention}")



@tickets.command(name="remove", description="إزالة عضو من التذكرة")
async def ticket_remove(interaction: discord.Interaction, member: discord.Member):
    if not check_staff(interaction):
        await interaction.response.send_message("❌ لا تملك صلاحية", ephemeral=True)
        return

    if member.id in {interaction.guild.me.id, get_ticket_from_channel(interaction.channel.id)["owner"]}:
        return await interaction.response.send_message("لا يمكن إزالة صاحب التذكرة أو البوت.", ephemeral=True)
    await interaction.channel.set_permissions(member, overwrite=None)
    ticket = get_ticket_from_channel(interaction.channel.id)
    if ticket:
        ticket.setdefault("added_members", [])
        if member.id in ticket["added_members"]:
            ticket["added_members"].remove(member.id)
        save_database()
    await log_ticket_action(interaction, "إزالة عضو", f"تمت إزالة {member.mention}", discord.Color.red())
    await interaction.response.send_message(f"✅ تمت إزالة {member.mention}")



async def set_member_writes(channel, enabled):
    ticket = get_ticket_from_channel(channel.id)
    for uid in {ticket["owner"], *ticket.get("added_members", [])}:
        member = channel.guild.get_member(int(uid))
        if member:
            overwrite = channel.overwrites_for(member)
            overwrite.send_messages = enabled
            await channel.set_permissions(member, overwrite=overwrite)


@tickets.command(name="lock", description="قفل الكتابة في التذكرة")
async def lock_ticket(interaction: discord.Interaction):
    if not check_staff(interaction):
        await interaction.response.send_message("❌ لا تملك صلاحية", ephemeral=True)
        return

    await set_member_writes(interaction.channel, False)
    await log_ticket_action(interaction, "قفل التذكرة", "تم منع إرسال الرسائل", discord.Color.red())
    await interaction.response.send_message("🔒 تم قفل التذكرة")



@tickets.command(name="unlock", description="فتح الكتابة في التذكرة")
async def unlock_ticket(interaction: discord.Interaction):
    if not check_staff(interaction):
        await interaction.response.send_message("❌ لا تملك صلاحية", ephemeral=True)
        return

    await set_member_writes(interaction.channel, True)
    await log_ticket_action(interaction, "فتح الكتابة", "تم السماح بإرسال الرسائل", discord.Color.green())
    await interaction.response.send_message("🔓 تم فتح التذكرة")



@tickets.command(name="reopen", description="إعادة فتح التذكرة")
async def reopen_ticket(interaction: discord.Interaction):
    if not check_staff(interaction):
        await interaction.response.send_message("❌ لا تملك صلاحية", ephemeral=True)
        return

    row = get_ticket_from_channel(interaction.channel.id)
    if not row.get("closed") or not row.get("counted"):
        return await interaction.response.send_message("التذكرة ليست مؤرشفة.", ephemeral=True)
    owner=interaction.guild.get_member(row["owner"])
    if owner and opening_error(owner,row["type"]):
        return await interaction.response.send_message("راجع حد التذاكر ورتب صاحبها.",ephemeral=True)
    await interaction.channel.set_permissions(interaction.guild.default_role, view_channel=False)
    await set_member_writes(interaction.channel, True)
    ticket = get_ticket_from_channel(interaction.channel.id)
    if ticket:
        ticket.update(closed=False, counted=False, last_activity=str(datetime.now()), closed_at=None)
        ticket["reopened_at"] = str(datetime.now())
        save_database()
    await log_ticket_action(interaction, "إعادة فتح التذكرة", "تمت إعادة التذكرة للحالة المفتوحة", discord.Color.green())
    await interaction.response.send_message("🔄 تم إعادة فتح التذكرة")



@tickets.command(name="move", description="نقل التذكرة")
@app_commands.describe(category="اختر الكاتجوري الجديد")
async def move_ticket(interaction: discord.Interaction, category: discord.CategoryChannel):
    if not check_staff(interaction):
        await interaction.response.send_message("❌ لا تملك صلاحية", ephemeral=True)
        return

    new_category = category
    old_category = interaction.channel.category.name if interaction.channel.category else "بدون كاتجوري"
    await interaction.channel.edit(category=new_category)
    await log_ticket_action(interaction, "نقل التذكرة", f"من: **{old_category}** إلى: **{new_category.name}**", discord.Color.blue())
    await interaction.response.send_message("🚚 تم نقل التذكرة")



@tickets.command(name="auto-move",
    description="نقل التذكرة تلقائياً إلى كاتجوري"
)
@app_commands.describe(
    category="اختر الكاتجوري"
)
async def auto_move(
    interaction: discord.Interaction,
    category: discord.CategoryChannel
):
    if not check_staff(interaction):
        await interaction.response.send_message(
            "❌ لا تملك صلاحية",
            ephemeral=True
        )
        return

    new_category = category
    old_category = interaction.channel.category.name if interaction.channel.category else "بدون كاتجوري"
    await interaction.channel.edit(
        category=new_category
    )
    await log_ticket_action(interaction, "نقل تلقائي", f"من: **{old_category}** إلى: **{new_category.name}**", discord.Color.blue())

    embed = discord.Embed(
        title="🚚 تم نقل التذكرة",
        description=f"تم نقل التذكرة إلى:\n{new_category.name}",
        color=discord.Color.blue()
    )

    await interaction.response.send_message(
        embed=embed
    )



@tickets.command(name="info",
    description="عرض معلومات التذكرة الحالية"
)
async def ticket_info(interaction: discord.Interaction):

    ticket = get_ticket_from_channel(interaction.channel.id)

    if not ticket:
        await interaction.response.send_message(
            "❌ هذا الروم ليس تذكرة",
            ephemeral=True
        )
        return

    settings = db()["tickets"].get(ticket["type"])

    embed = discord.Embed(
        title="🎫 معلومات التذكرة",
        color=discord.Color.blue()
    )

    embed.add_field(
        name="👤 صاحب التذكرة",
        value=f"<@{ticket['owner']}>",
        inline=False
    )

    embed.add_field(
        name="📌 النوع",
        value=settings["name"] if settings else "غير معروف",
        inline=False
    )

    embed.add_field(
        name="👑 المستلم",
        value=f"<@{ticket['claimed']}>" if ticket["claimed"] else "لا يوجد",
        inline=False
    )

    embed.add_field(
        name="📌 الأولوية",
        value=ticket.get("priority","normal"),
        inline=False
    )

    embed.add_field(
        name="📅 التاريخ",
        value=ticket.get("created","غير معروف"),
        inline=False
    )

    await interaction.response.send_message(
        embed=embed,
        ephemeral=True
    )



@tickets.command(name="note",
    description="إضافة ملاحظة للتذكرة"
)
@app_commands.describe(
    note="الملاحظة"
)
async def ticket_note(
    interaction: discord.Interaction,
    note: str
):

    if not check_staff(interaction):
        await interaction.response.send_message(
            "❌ ليس لديك صلاحية",
            ephemeral=True
        )
        return

    ticket = get_ticket_from_channel(interaction.channel.id)

    if not ticket:
        await interaction.response.send_message(
            "❌ ليست تذكرة",
            ephemeral=True
        )
        return

    ticket.setdefault("notes", [])

    ticket["notes"].append({
        "staff": interaction.user.id,
        "note": note,
        "time": str(datetime.now())
    })

    save_database()
    await log_ticket_action(interaction, "إضافة ملاحظة", f"📝 {note}", discord.Color.gold(), "note")

    await interaction.response.send_message(
        "✅ تم حفظ الملاحظة",
        ephemeral=True
    )



@tickets.command(name="notes",
    description="عرض ملاحظات التذكرة"
)
async def ticket_notes(interaction: discord.Interaction):

    ticket = get_ticket_from_channel(interaction.channel.id)

    if not ticket:
        await interaction.response.send_message(
            "❌ ليست تذكرة",
            ephemeral=True
        )
        return

    notes = ticket.get("notes", [])

    if not notes:
        await interaction.response.send_message(
            "📑 لا يوجد ملاحظات",
            ephemeral=True
        )
        return

    text = ""

    for n in notes:
        text += f"👤 <@{n['staff']}> : {n['note']}\n"

    embed = discord.Embed(
        title="📜 ملاحظات التذكرة",
        description=text,
        color=discord.Color.gold()
    )

    await interaction.response.send_message(
        embed=embed,
        ephemeral=True
    )



# ==================================
# أدوات Ticket Settings داخل التذكرة
# ==================================

TICKET_CONTROL_LABELS = {
    "close": ("Close Ticket", "🔒"),
    "rename": ("Rename Ticket", "✏️"),
    "add_member": ("Add Member", "➕"),
    "remove_member": ("Remove Member", "➖"),
    "move": ("Move Ticket", "🚚"),
    "priority": ("Priority", "📌"),
    "info": ("Ticket Info", "ℹ️"),
    "add_note": ("Add Note", "📝"),
    "notes": ("Ticket Notes", "📑")
}


def get_ticket_controls(ticket):
    settings = db().get("tickets", {}).get(ticket.get("type"), {})
    controls = settings.get("ticket_controls", {})
    defaults = default_ticket()["ticket_controls"]
    return {key: bool(controls.get(key, default)) for key, default in defaults.items()}


def build_ticket_settings_embed(ticket):
    controls = get_ticket_controls(ticket)
    enabled = [f"{emoji} {label}" for key, (label, emoji) in TICKET_CONTROL_LABELS.items() if controls.get(key)]
    description = "\n".join(enabled) if enabled else "لا توجد خيارات مفعلة حالياً."
    return discord.Embed(
        title="⚙️ Ticket Settings",
        description=f"اختر الإجراء الذي تريد تنفيذه:\n\n{description}",
        color=discord.Color.blurple()
    )


class TicketActionModal(GuildModal):
    def __init__(self, channel_id, action):
        titles = {
            "rename": "Rename Ticket",
            "add_member": "Add Member",
            "remove_member": "Remove Member",
            "move": "Move Ticket",
            "add_note": "Add Note"
        }
        super().__init__(title=titles.get(action, "Ticket Settings"))
        self.channel_id = str(channel_id)
        self.action = action
        prompts = {
            "rename": ("New name", "Enter the new ticket channel name."),
            "add_member": ("Member ID", "Enter the member ID."),
            "remove_member": ("Member ID", "Enter the member ID."),
            "move": ("Category ID", "Enter the new category ID."),
            "add_note": ("Note", "Write the note.")
        }
        label, placeholder = prompts[action]
        self.value = discord.ui.TextInput(
            label=label, placeholder=placeholder, required=True, max_length=1000,
            style=discord.TextStyle.paragraph if action == "add_note" else discord.TextStyle.short
        )
        self.add_item(self.value)

    async def on_submit(self, interaction: discord.Interaction):
        ticket = db().get("open_tickets", {}).get(self.channel_id)
        if not ticket:
            await interaction.response.send_message("❌ التذكرة غير موجودة", ephemeral=True)
            return
        if not check_staff(interaction):
            await interaction.response.send_message("❌ لا تملك صلاحية", ephemeral=True)
            return
        controls = get_ticket_controls(ticket)
        if not controls.get(self.action):
            await interaction.response.send_message("❌ هذا الخيار غير مفعل في إعدادات التذكرة", ephemeral=True)
            return

        value = self.value.value.strip()
        try:
            if self.action == "rename":
                await interaction.channel.edit(name=sanitize_ticket_channel_name(value, fallback="ticket"))
                await log_ticket_action(interaction, "تغيير اسم التذكرة", f"الاسم الجديد: `{value}`", discord.Color.blue())
                await interaction.response.send_message("✅ تم تغيير اسم التذكرة", ephemeral=True)
            elif self.action in {"add_member", "remove_member"}:
                member_id = int(re.search(r"\d+", value).group())
                member = interaction.guild.get_member(member_id)
                if not member:
                    raise ValueError
                if self.action == "add_member":
                    await interaction.channel.set_permissions(member, view_channel=True, send_messages=True, read_message_history=True)
                    ticket.setdefault("added_members", [])
                    if member.id not in ticket["added_members"]:
                        ticket["added_members"].append(member.id)
                    await interaction.response.send_message(f"✅ تمت إضافة {member.mention}", ephemeral=True)
                else:
                    if member.id in {interaction.guild.me.id, get_ticket_from_channel(interaction.channel.id)["owner"]}:
                        return await interaction.response.send_message("لا يمكن إزالة صاحب التذكرة أو البوت.", ephemeral=True)
                    await interaction.channel.set_permissions(member, overwrite=None)
                    ticket.setdefault("added_members", [])
                    ticket["added_members"] = [m for m in ticket["added_members"] if m != member.id]
                    await interaction.response.send_message(f"✅ تمت إزالة {member.mention}", ephemeral=True)
                save_database()
            elif self.action == "move":
                category_id = int(re.search(r"\d+", value).group())
                category = interaction.guild.get_channel(category_id)
                if not category or not isinstance(category, discord.CategoryChannel):
                    raise ValueError
                await interaction.channel.edit(category=category)
                await log_ticket_action(interaction, "نقل التذكرة", f"إلى: **{category.name}**", discord.Color.blue())
                await interaction.response.send_message(f"🚚 تم نقل التذكرة إلى **{category.name}**", ephemeral=True)
            elif self.action == "add_note":
                ticket.setdefault("notes", [])
                ticket["notes"].append({"staff": interaction.user.id, "note": value, "time": str(datetime.now())})
                save_database()
                await log_ticket_action(interaction, "إضافة ملاحظة", f"📝 {value}", discord.Color.gold())
                await interaction.response.send_message("✅ تم حفظ الملاحظة", ephemeral=True)
        except (ValueError, AttributeError):
            await interaction.response.send_message("❌ القيمة غير صحيحة", ephemeral=True)


class TicketManagementView(GuildView):
    def __init__(self, channel_id):
        super().__init__(timeout=180)
        self.channel_id = str(channel_id)
        ticket = db().get("open_tickets", {}).get(self.channel_id)
        controls = get_ticket_controls(ticket) if ticket else {}
        for key, (label, emoji) in TICKET_CONTROL_LABELS.items():
            if not controls.get(key):
                continue
            button = discord.ui.Button(
                label=label, emoji=emoji, style=discord.ButtonStyle.secondary,
                custom_id=f"ticket_action_{key}_{self.channel_id}"[:100]
            )
            button.callback = self._callback_for(key)
            self.add_item(button)

    def _callback_for(self, action):
        async def callback(interaction: discord.Interaction):
            ticket = db().get("open_tickets", {}).get(self.channel_id)
            if not ticket:
                await interaction.response.send_message("❌ التذكرة غير موجودة", ephemeral=True)
                return
            if not check_staff(interaction):
                await interaction.response.send_message("❌ لا تملك صلاحية", ephemeral=True)
                return
            if not get_ticket_controls(ticket).get(action):
                await interaction.response.send_message("❌ هذا الخيار غير مفعل", ephemeral=True)
                return

            if action == "close":
                if ticket.get("closed"):
                    await interaction.response.send_message("⚠️ التذكرة مغلقة بالفعل", ephemeral=True)
                    return
                await interaction.response.send_modal(AdminCloseReasonModal(interaction.channel.id))
            elif action in {"rename", "add_member", "remove_member", "move", "add_note"}:
                await interaction.response.send_modal(TicketActionModal(self.channel_id, action))
            elif action == "priority":
                await interaction.response.send_message("📌 اختر الأولوية من الأمر `/ticket priority` داخل التذكرة.", ephemeral=True)
            elif action == "info":
                settings = db()["tickets"].get(ticket["type"])
                embed = discord.Embed(title="🎫 معلومات التذكرة", color=discord.Color.blue())
                embed.add_field(name="👤 صاحب التذكرة", value=f"<@{ticket['owner']}>", inline=False)
                embed.add_field(name="📌 النوع", value=settings.get("name", "غير معروف") if settings else "غير معروف", inline=False)
                embed.add_field(name="👑 المستلم", value=f"<@{ticket['claimed']}>" if ticket.get("claimed") else "لا يوجد", inline=False)
                embed.add_field(name="📌 الأولوية", value=ticket.get("priority", "normal"), inline=False)
                await interaction.response.send_message(embed=embed, ephemeral=True)
            elif action == "notes":
                notes = ticket.get("notes", [])
                if not notes:
                    await interaction.response.send_message("📑 لا توجد ملاحظات", ephemeral=True)
                    return
                text_value = "\n".join(f"👤 <@{n.get('staff')}> : {n.get('note','')}" for n in notes)
                await interaction.response.send_message(embed=discord.Embed(title="📜 ملاحظات التذكرة", description=text_value, color=discord.Color.gold()), ephemeral=True)
        return callback


# ==================================
# إحصائيات استلام التذاكر
# ==================================

def parse_stats_duration(value):
    """تحويل مدة مثل 30s / 15m / 2h / 7d / 1w / 1mo / 1y إلى ثوانٍ.
    يدعم أيضاً المدد المركبة مثل 1d12h30m.
    """
    if not value:
        return None

    value = str(value).strip().lower().replace(" ", "")
    if value in {"all", "كل", "الكل", "0"}:
        return None

    pattern = re.compile(r"(\d+(?:\.\d+)?)(mo|y|w|d|h|m|s)")
    matches = list(pattern.finditer(value))
    if not matches or "".join(m.group(0) for m in matches) != value:
        raise ValueError("صيغة المدة غير صحيحة")

    units = {
        "s": 1,
        "m": 60,
        "h": 60 * 60,
        "d": 24 * 60 * 60,
        "w": 7 * 24 * 60 * 60,
        "mo": 30 * 24 * 60 * 60,
        "y": 365 * 24 * 60 * 60,
    }
    return sum(float(m.group(1)) * units[m.group(2)] for m in matches)


def get_claim_count(user_id, duration=None):
    """إحصاء الاستلام من سجل اللوق المحفوظ.
    بدون مدة: يرجع إجمالي الاستلام، بما فيه البيانات القديمة.
    مع مدة: يعتمد على أوقات الاستلام المحفوظة في stats.logs.
    """
    user_id = str(user_id)
    if duration is None:
        staff = db().get("stats", {}).get("staff", {}).get(user_id, {})
        return int(staff.get("claimed", 0))

    cutoff = datetime.now() - timedelta(seconds=duration)
    count = 0
    for log in db().get("stats", {}).get("logs", []):
        if str(log.get("user")) != user_id or log.get("action") != "استلم التذكرة":
            continue
        try:
            log_time = datetime.fromisoformat(str(log.get("time")))
            if log_time >= cutoff:
                count += 1
        except (ValueError, TypeError):
            continue
    return count


def get_all_claim_counts(duration=None):
    """إرجاع أعداد الاستلام مرتبة تنازلياً."""
    counts = {}
    stats = db().get("stats", {})
    staff_stats = stats.get("staff", {})

    if duration is None:
        for user_id, data in staff_stats.items():
            claimed = int(data.get("claimed", 0))
            if claimed > 0:
                counts[str(user_id)] = claimed
        return counts

    cutoff = datetime.now() - timedelta(seconds=duration)
    for log in stats.get("logs", []):
        if log.get("action") != "استلم التذكرة":
            continue
        try:
            log_time = datetime.fromisoformat(str(log.get("time")))
            if log_time < cutoff:
                continue
        except (ValueError, TypeError):
            continue
        user_id = str(log.get("user"))
        counts[user_id] = counts.get(user_id, 0) + 1

    return counts


def format_stats_duration(value):
    if not value:
        return "كل الوقت"
    return str(value).strip()


def can_use_claim_stats(interaction):
    """صلاحية إحصائيات الاستلام بدون اشتراط أن يكون الأمر داخل تذكرة."""
    user = interaction.user
    if user.guild_permissions.administrator or is_manager(user):
        return True
    user_role_ids = {role.id for role in getattr(user, "roles", [])}
    for settings in db().get("tickets", {}).values():
        if user_role_ids.intersection(set(settings.get("staff_roles", []))):
            return True
    return False


class TopClaimersView(GuildView):
    def __init__(self, guild, duration=None, page=0):
        super().__init__(timeout=180)
        self.guild = guild
        self.duration = duration
        self.page = page
        self.refresh_button()

    def refresh_button(self):
        self.clear_items()
        counts = get_all_claim_counts(self.duration)
        ordered = sorted(counts.items(), key=lambda item: (-item[1], int(item[0])))
        start = self.page * 10
        has_more = start + 10 < len(ordered)

        if self.page > 0:
            back = discord.ui.Button(label="Back", style=discord.ButtonStyle.secondary, custom_id=f"top_claimers_back_{self.page}")
            back.callback = self.go_back
            self.add_item(back)

        if has_more:
            more = discord.ui.Button(label="More", style=discord.ButtonStyle.secondary, custom_id=f"top_claimers_more_{self.page}")
            more.callback = self.go_more
            self.add_item(more)

    async def go_more(self, interaction: discord.Interaction):
        self.page += 1
        self.refresh_button()
        await interaction.response.edit_message(embed=build_top_claimers_embed(self.guild, self.duration, self.page), view=self)

    async def go_back(self, interaction: discord.Interaction):
        self.page = max(0, self.page - 1)
        self.refresh_button()
        await interaction.response.edit_message(embed=build_top_claimers_embed(self.guild, self.duration, self.page), view=self)


def build_top_claimers_embed(guild, duration=None, page=0):
    counts = get_all_claim_counts(duration)
    ordered = sorted(counts.items(), key=lambda item: (-item[1], int(item[0])))
    start = page * 10
    page_items = ordered[start:start + 10]

    lines = []
    for index, (user_id, count) in enumerate(page_items, start=start + 1):
        member = guild.get_member(int(user_id))
        name = member.mention if member else f"<@{user_id}>"
        lines.append(f"**{index}**  {name} — `{count}` تذكرة")

    if not lines:
        description = "لا توجد تذاكر مستلمة ضمن هذه المدة."
    else:
        description = "\n".join(lines)

    embed = discord.Embed(
        title="توب مستلمين التذاكر",
        description=description,
        color=discord.Color.blurple()
    )
    embed.add_field(name="المدة", value=format_stats_duration(duration), inline=False)
    embed.set_footer(text=f"الصفحة {page + 1} • إجمالي المستلمين: {len(ordered)}")
    return embed


@tickets.command(name="claimer-count", description="Show how many tickets a staff member has claimed")
@app_commands.describe(
    member="الإداري المطلوب معرفة عدد التذاكر التي استلمها",
    duration="اختياري: 1s أو 1m أو 1h أو 1d أو 1w أو 1mo أو 1y"
)
async def claimed_count(interaction: discord.Interaction, member: discord.Member, duration: str = None):
    if not can_use_claim_stats(interaction):
        await interaction.response.send_message("❌ لا تملك صلاحية استخدام إحصائيات الاستلام", ephemeral=True)
        return


    try:
        seconds = parse_stats_duration(duration)
    except ValueError:
        await interaction.response.send_message(
            "❌ صيغة المدة غير صحيحة. أمثلة: `1s` `10m` `2h` `7d` `1w` `1mo` `1y` أو `1d12h`.",
            ephemeral=True
        )
        return

    count = get_claim_count(member.id, seconds)
    period = format_stats_duration(duration)
    embed = discord.Embed(
        title="عدد التذاكر المستلمة",
        description=f"{member.mention} استلم **{count}** تذكرة.",
        color=discord.Color.blurple()
    )
    embed.add_field(name="المدة", value=period, inline=False)
    await interaction.response.send_message(embed=embed)


@tickets.command(name="top-claimers", description="Show the top ticket claimers")
@app_commands.describe(duration="اختياري: 1s أو 1m أو 1h أو 1d أو 1w أو 1mo أو 1y")
async def top_claimers(interaction: discord.Interaction, duration: str = None):
    if not can_use_claim_stats(interaction):
        await interaction.response.send_message("❌ لا تملك صلاحية استخدام إحصائيات الاستلام", ephemeral=True)
        return


    try:
        seconds = parse_stats_duration(duration)
    except ValueError:
        await interaction.response.send_message(
            "❌ صيغة المدة غير صحيحة. أمثلة: `1s` `10m` `2h` `7d` `1w` `1mo` `1y` أو `1d12h`.",
            ephemeral=True
        )
        return

    view = TopClaimersView(interaction.guild, seconds)
    await interaction.response.send_message(
        embed=build_top_claimers_embed(interaction.guild, seconds),
        view=view
    )


@tickets.command(name="stats", description="إحصائيات التذاكر")
async def ticket_stats(interaction: discord.Interaction):
    if not can_use_claim_stats(interaction):
        await interaction.response.send_message("❌ لا تملك صلاحية", ephemeral=True)
        return

    opened = sum(not t.get("closed") for t in db()["open_tickets"].values())
    closed = db()["stats"]["total_closed"]

    embed = discord.Embed(title="📊 إحصائيات التذاكر", color=discord.Color.blue())
    embed.add_field(name="🎫 المفتوحة", value=str(opened))
    embed.add_field(name="🔒 المغلقة", value=str(closed))
    await interaction.response.send_message(embed=embed)


# ==================================
# إعدادات التذكرة المخصصة
# ==================================

class TicketSettingsModal(GuildModal):
    def __init__(self, ticket_id, option):
        titles = {"welcome": "تعديل رسالة الترحيب", "staff_mention": "منشن الإدارة"}
        super().__init__(title=titles.get(option, "تعديل إعداد التذكرة"))
        self.ticket_id = ticket_id
        self.option = option
        self.value = discord.ui.TextInput(
            label="رسالة الترحيب" if option == "welcome" else "القيمة الجديدة",
            placeholder=("اكتب الرسالة ويمكنك استخدام عدة أسطر" if option == "welcome" else "أدخل ID الرتبة أو منشنها مثل <@&123456789>"),
            required=True,
            max_length=4000,
            style=discord.TextStyle.paragraph
        )
        self.add_item(self.value)

    async def on_submit(self, interaction: discord.Interaction):
        if not interaction.user.guild_permissions.administrator:
            return await interaction.response.send_message("للمشرفين فقط", ephemeral=True)
        ticket = get_ticket(self.ticket_id)
        if ticket is None:
            return await interaction.response.send_message("نوع التذكرة لم يعد موجوداً.", ephemeral=True)
        value = self.value.value.strip()
        if not value:
            return await interaction.response.send_message("أدخل قيمة غير فارغة.", ephemeral=True)
        try:
            if self.option == "name": ticket["name"] = value
            elif self.option == "description":
                ticket["description"] = value; ticket["panel_description"] = value
            elif self.option == "emoji": ticket["emoji"] = value
            elif self.option == "color": ticket["color"] = value
            elif self.option == "welcome": ticket["welcome_message"] = self.value.value
            elif self.option == "image": ticket["ticket_image"] = value; ticket["image"] = value
            elif self.option == "open_category": ticket["open_category"] = int(value)
            elif self.option == "close_category": ticket["close_category"] = int(value)
            elif self.option == "staff_role":
                role_id = int(re.search(r"\d+", value).group()); ticket.setdefault("staff_roles", [])
                if role_id != interaction.guild.id and role_id not in ticket["staff_roles"]: ticket["staff_roles"].append(role_id)
            elif self.option == "remove_staff_role":
                role_id = int(re.search(r"\d+", value).group())
                if role_id in ticket.get("staff_roles", []): ticket["staff_roles"].remove(role_id)
            elif self.option == "staff_mention":
                role_id = int(re.search(r"\d+", value).group())
                if not interaction.guild.get_role(role_id): raise ValueError
                ticket["staff_mention_role"] = role_id
            elif self.option == "remove_staff_mention": ticket["staff_mention_role"] = None
            save_database()
            if self.option in {"name", "emoji", "description"}:
                await interaction.response.defer(ephemeral=True, thinking=True)
                failed = []
                for pid, panel in list(db()["panels"].items()):
                    if self.ticket_id in panel["tickets"] and not await refresh_panel_message(interaction.guild, pid):
                        failed.append(pid)
                notice = "تم حفظ التعديل."
                if failed:
                    notice += " تعذر تحديث البانلات التالية " + ", ".join(failed)[:1200]
                return await interaction.followup.send(notice, ephemeral=True)
            await interaction.response.send_message("✅ تم حفظ التعديل بنجاح", ephemeral=True)
        except (ValueError, AttributeError):
            await interaction.response.send_message("❌ القيمة غير صحيحة. تأكد من ID/منشن الرتبة.", ephemeral=True)


class TicketSettingsView(GuildView):
    def __init__(self, ticket_id):
        super().__init__(timeout=600)
        self.ticket_id = ticket_id

    @discord.ui.select(
        placeholder="اختر إعداد للتعديل",
        options=[
            discord.SelectOption(label="اسم التذكرة", value="name", emoji="🏷️"),
            discord.SelectOption(label="وصف البانل", value="description", emoji="📜"),
            discord.SelectOption(label="إيموجي التذكرة", value="emoji", emoji="😀"),
            discord.SelectOption(label="لون التذكرة", value="color", emoji="🎨"),
            discord.SelectOption(label="رسالة الترحيب متعددة الأسطر", value="welcome", emoji="👋"),
            discord.SelectOption(label="صورة داخل التذكرة", value="image", emoji="🖼️"),
            discord.SelectOption(label="كاتجوري الفتح", value="open_category", emoji="📂"),
            discord.SelectOption(label="كاتجوري الإغلاق", value="close_category", emoji="🔒"),
            discord.SelectOption(label="إضافة رتبة إدارة", value="staff_role", emoji="🛡️"),
            discord.SelectOption(label="إزالة رتبة إدارة", value="remove_staff_role", emoji="❌"),
            discord.SelectOption(label="منشن الإدارة عند فتح التذكرة", value="staff_mention", emoji="📢"),
            discord.SelectOption(label="إزالة منشن الإدارة", value="remove_staff_mention", emoji="🔕")
        ]
    )
    async def select_callback(self, interaction: discord.Interaction, select: discord.ui.Select):
        await interaction.response.send_modal(TicketSettingsModal(self.ticket_id, select.values[0]))


@admin.command(name="mode", description="تفعيل الوضع الخاص أو الجماعي لنوع تذكرة")
@app_commands.describe(
    ticket_id="معرف نوع التذكرة مثل ticket_1",
    mode="اختر الخاص أو الجماعي"
)
@app_commands.choices(
    mode=[
        app_commands.Choice(name="🔒 خاص - صاحب التذكرة + الإداري المستلم", value="private"),
        app_commands.Choice(name="👥 جماعي - كل الإدارة المسموح لها", value="group"),
    ]
)
async def ticket_mode(
    interaction: discord.Interaction,
    ticket_id: str,
    mode: app_commands.Choice[str]
):
    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("❌ هذا الأمر للمشرفين فقط", ephemeral=True)
        return

    settings = db().get("tickets", {}).get(ticket_id)
    if not settings:
        await interaction.response.send_message("❌ نوع التذكرة غير موجود. مثال: `ticket_1`", ephemeral=True)
        return

    settings["private_mode"] = mode.value == "private"
    save_database()

    # تطبيق الإعداد فوراً على كل التذاكر المفتوحة من نفس النوع.
    for channel_id, ticket in list(db().get("open_tickets", {}).items()):
        if ticket.get("type") != ticket_id:
            continue
        channel = interaction.guild.get_channel(int(channel_id))
        if not channel:
            continue
        if settings["private_mode"]:
            await apply_private_ticket_permissions(channel, ticket)
        else:
            # إعادة صلاحيات الرتب المعتادة للتذكرة.
            overwrites = {
                interaction.guild.default_role: discord.PermissionOverwrite(view_channel=False),
                interaction.guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
            }
            owner = interaction.guild.get_member(int(ticket.get("owner"))) if ticket.get("owner") else None
            if owner:
                overwrites[owner] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
            for role_id in settings.get("staff_roles", []):
                role = interaction.guild.get_role(role_id)
                if role and not role.is_default():
                    overwrites[role] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
            try:
                await channel.edit(overwrites=overwrites)
            except Exception as e:
                print(f"Group ticket permission error: {e}")

    label = "🔒 الخاص" if settings["private_mode"] else "👥 الجماعي"
    await interaction.response.send_message(
        f"✅ تم ضبط `{ticket_id}` على **{label}**.\n"
        "في الخاص: التذكرة تظهر لصاحبها وللإداري المستلم فقط، ويمكن لصاحب صلاحية Administrator إغلاقها عند الحاجة.",
        ephemeral=True
    )


async def ticket_quick_setup(
    interaction: discord.Interaction,
    name: str,
    description: str,
    emoji: str = "🎫",
    panel_id: str = None,
    panel_title: str = "🎫 نظام التذاكر",
    panel_description: str = "اختر نوع التذكرة من القائمة بالأسفل",
    name_format: str = "{name}-{count}",
    panel_image: discord.Attachment = None,
    image_url: str = None,
    support_role: discord.Role = None,
    category: discord.CategoryChannel = None
):
    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("❌ هذا الأمر للمشرفين فقط", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True, thinking=True)

    ticket_id = create_ticket_id()
    ticket_data = default_ticket()
    if support_role and support_role.is_default():
        return await interaction.followup.send("اختر رتبة دعم غير everyone", ephemeral=True)
    ticket_data["staff_roles"] = [support_role.id] if support_role else []
    ticket_data["open_category"] = category.id if category else db()["auto_setup"].get("open_category")
    ticket_data["close_category"] = db()["auto_setup"].get("close_category")
    ticket_data["name"] = name.strip() or "تذكرة جديدة"
    ticket_data["description"] = description.strip() or "اضغط لفتح التذكرة"
    ticket_data["panel_description"] = ticket_data["description"]
    ticket_data["emoji"] = emoji.strip() or "🎫"
    ticket_data["name_format"] = name_format.strip() or "{name}-{count}"
    db()["tickets"][ticket_id] = ticket_data

    created_panel = False
    if panel_id:
        panel = db().get("panels", {}).get(panel_id)
        if not panel:
            await interaction.followup.send(f"❌ البانل `{panel_id}` غير موجود.", ephemeral=True)
            del db()["tickets"][ticket_id]
            return
    else:
        panel_number = 1
        while f"panel_{panel_number}" in db().get("panels", {}):
            panel_number += 1
        panel_id = f"panel_{panel_number}"
        panel = {
            "title": panel_title.strip() or "🎫 نظام التذاكر",
            "description": panel_description.strip() or "اختر نوع التذكرة من القائمة بالأسفل",
            "image": image_url,
            "channel": interaction.channel.id,
            "message_id": None,
            "created_by": interaction.user.id,
            "created_at": str(datetime.now()),
            "tickets": []
        }
        db().setdefault("panels", {})[panel_id] = panel
        created_panel = True

    panel.setdefault("tickets", [])
    if len(panel["tickets"]) >= 24:
        del db()["tickets"][ticket_id]
        return await interaction.followup.send("البانل ممتلئ.", ephemeral=True)
    if ticket_id not in panel["tickets"]:
        panel["tickets"].append(ticket_id)

    if created_panel:
        try:
            await publish_panel(interaction, panel_id, panel_image)
        except (discord.HTTPException, ValueError, OSError):
            db()["panels"].pop(panel_id, None)
            db()["tickets"].pop(ticket_id, None)
            save_database()
            return await interaction.followup.send("تعذر نشر البانل. تحقق من الصورة والإيموجي وصلاحيات الروم.", ephemeral=True)
    else:
        if not await refresh_panel_message(interaction.guild, panel_id):
            panel["tickets"].remove(ticket_id)
            db()["tickets"].pop(ticket_id, None)
            save_database()
            return await interaction.followup.send("تعذر تحديث البانل. تحقق من الرسالة وصلاحيات البوت.", ephemeral=True)
        save_database()

    await send_ticket_log(
        interaction.guild,
        "admin",
        "⚡ إعداد تذكرة سريع",
        fields=[
            ("🎫 التذكرة", f"{ticket_data['emoji']} {ticket_data['name']}", True),
            ("🆔 المعرف", ticket_id, True),
            ("🖥️ البانل", panel_id, True),
            ("👤 بواسطة", interaction.user.mention, True)
        ],
        color=discord.Color.green()
    )

    await interaction.followup.send(
        embed=make_embed(
            "⚡ تم الإعداد بسرعة",
            f"🎫 **التذكرة:** {ticket_data['emoji']} {ticket_data['name']}\n"
            f"🆔 **المعرف:** `{ticket_id}`\n"
            f"🖥️ **البانل:** `{panel_id}`\n"
            f"📍 **الروم:** {interaction.channel.mention}\n\n"
            f"📝 صيغة الاسم: `{ticket_data['name_format']}`\n"
            "تم إنشاء النوع وربطه بالبانل وتحديث القائمة تلقائياً.",
            discord.Color.green()
        ),
        ephemeral=True
    )


class ControlEditor(GuildView):
    """Edit visibility for one ticket type without changing the staff action view."""
    def __init__(self, ticket_id):
        super().__init__(timeout=600)
        self.ticket_id = ticket_id
        for index, (key, (label, emoji)) in enumerate(TICKET_CONTROL_LABELS.items()):
            button = discord.ui.Button(label=label, emoji=emoji, row=index // 3)
            async def toggle(interaction, key=key):
                await self.toggle_control(interaction, key)
            button.callback = toggle
            self.add_item(button)
        self.refresh()

    def refresh(self):
        flags = get_ticket_controls({"type": self.ticket_id})
        for key, button in zip(TICKET_CONTROL_LABELS, self.children):
            button.style = discord.ButtonStyle.success if flags[key] else discord.ButtonStyle.secondary

    async def toggle_control(self, interaction, key):
        if not bind(interaction.guild) or not interaction.user.guild_permissions.administrator:
            return await interaction.response.send_message("هذه اللوحة للإدارة فقط.", ephemeral=True)
        ticket = get_ticket(self.ticket_id)
        if ticket is None:
            return await interaction.response.send_message("نوع التذكرة لم يعد موجوداً.", ephemeral=True)
        flags = ticket.setdefault("ticket_controls", {})
        before = flags.copy()
        flags[key] = not get_ticket_controls({"type": self.ticket_id})[key]
        try:
            save_database()
        except OSError:
            ticket["ticket_controls"] = before
            log.exception("Failed to save ticket controls")
            return await interaction.response.send_message("تعذر الحفظ. بقيت الإعدادات السابقة.", ephemeral=True)
        self.refresh()
        await interaction.response.edit_message(view=self)


# ==================================
# نظام الحماية و Anti-Spam والخلفيات
# ==================================

@admin.command(name="inactivity", description="الإغلاق بعد آخر نشاط، صفر لتعطيل الإغلاق التلقائي")
async def inactivity(interaction: discord.Interaction, ticket_id: str, hours: app_commands.Range[int, 0, 720]):
    if not interaction.user.guild_permissions.administrator:
        return await interaction.response.send_message("للمشرفين فقط", ephemeral=True)
    settings = get_ticket(ticket_id)
    if not settings:
        return await interaction.response.send_message("نوع التذكرة غير موجود", ephemeral=True)
    settings.update(auto_close=bool(hours), auto_close_time=hours)
    save_database()
    await interaction.response.send_message(f"مدة الخمول بالساعات: {hours}", ephemeral=True)


@ticket_form.autocomplete("ticket_id")
@ticket_mode.autocomplete("ticket_id")
@inactivity.autocomplete("ticket_id")
async def type_suggestions(interaction: discord.Interaction, current: str):
    if not bind(interaction.guild) or not interaction.user.guild_permissions.administrator:
        return []
    return [app_commands.Choice(name=f"{name} • {key}"[:100],value=key)
            for key, item in db()["tickets"].items()
            for name in [item.get("name",key)]
            if current.casefold() in f"{key} {name}".casefold()][:25]


async def close_inactive(guild):
    for cid, row in list(db()["open_tickets"].items()):
        settings = get_ticket(row["type"])
        if not settings or not settings.get("auto_close") or row.get("closed"):
            continue
        channel = guild.get_channel(int(cid))
        if not channel:
            continue
        last = datetime.fromisoformat(row.get("last_activity") or row["created"])
        if datetime.now() - last < timedelta(hours=settings.get("auto_close_time", 24)):
            continue
        try:
            await set_member_writes(channel, False)
            row.update(closed=True, counted=True, closed_at=str(datetime.now()), close_reason="خمول")
            db()["stats"]["total_closed"] += 1
            save_database()
            await channel.send("أُغلقت التذكرة لعدم النشاط. يستطيع الدعم إعادة فتحها عبر /ticket reopen.")
        except discord.HTTPException:
            log.exception("Cannot archive ticket %s", cid)


def register_ticket_views(bot):
    bot.add_view(TicketButtons())
    # Guild cache is empty in setup_hook. Ignore manual backup files.
    for source in _root.glob("*.json"):
        if not source.stem.isdecimal():
            continue
        token = _guild_id.set(int(source.stem))
        try:
            for panel_id, panel in db()["panels"].items():
                try:
                    if panel.get("message_id"):
                        bot.add_view(TicketPanel(panel_id), message_id=int(panel["message_id"]))
                except Exception:
                    log.exception("Cannot restore panel %s in %s", panel_id, source.name)
        except Exception:
            log.exception("Cannot read ticket panels in %s", source.name)
        finally:
            _guild_id.reset(token)


def install(bot):
    for command in (tickets, admin, ticket_log, panel_command):
        bot.tree.add_command(command)

    @bot.listen("on_message")
    async def ticket_activity(message):
        if message.author.bot or not bind(message.guild):
            return
        row = get_ticket_from_channel(message.channel.id)
        if row and not row.get("closed"):
            row["last_activity"] = str(datetime.now())
            save_database()

    @bot.listen("on_guild_channel_delete")
    async def ticket_deleted(channel):
        bind(channel.guild)
        row = db()["open_tickets"].pop(str(channel.id), None)
        if row:
            if not row.get("counted"):
                db()["stats"]["total_closed"] += 1
            save_database()

    async def maintenance():
        cycle = 0
        while not bot.is_closed():
            await bot.wait_until_ready()
            for guild in bot.guilds:
                try:
                    bind(guild)
                    if (cycle or not path(True).exists()) and cycle % 12 == 0 and db()["tickets"]:
                        write_atomic(path(True), db())
                    await close_inactive(guild)
                except Exception:
                    log.exception("Ticket maintenance failed for %s", guild.id)
            cycle += 1
            await asyncio.sleep(300)

    @bot.listen("on_ready")
    async def restore_tickets():
        if getattr(bot, "_ticket_task", None) and not bot._ticket_task.done():
            return
        bot._ticket_task = asyncio.create_task(maintenance())



async def publish_web_panel(guild, value, job_id):
    """Render a pending panel without committing it before Discord accepts it."""
    import base64
    from PIL import Image
    if _guild_id.get()!=guild.id:
        raise ValueError("Wrong guild")
    data=db()
    channel=guild.get_channel(int(value["channel"]))
    key=value["key"] or "panel_"+job_id
    original=data["panels"].get(key)
    if original and original.get("revision")==job_id:
        return
    if value["key"] and (not original or original["channel"]!=channel.id):
        raise ValueError("Panel unavailable")
    old=dict(original or {})
    msg=await channel.fetch_message(old["message_id"]) if original else None
    if data["panels"].get(key)!= (old if original else None):
        raise ValueError("Panel changed")
    panel=dict(old or dict(channel=channel.id,created_by=guild.me.id,created_at=str(datetime.now())),
               title=value["title"].strip(),description=value["description"].strip(),
               tickets=value["types"][:],revision=job_id)
    embed=discord.Embed(title=panel["title"],description=panel["description"],color=panel_color())
    kwargs={}
    mode=value["mode"]
    if mode=="keep":
        if msg.embeds and msg.embeds[0].image.url:
            embed.set_image(url=msg.embeds[0].image.url)
        elif old.get("image"):
            embed.set_image(url=old["image"])
    else:
        panel["image"]=value["url"] or None
        if msg:
            kwargs["attachments"]=[]
        if mode=="url":
            embed.set_image(url=value["url"])
        if mode=="upload":
            if not channel.permissions_for(guild.me).attach_files:
                raise ValueError("Cannot attach files")
            buf=io.BytesIO()
            with Image.open(io.BytesIO(base64.b64decode(value["jpeg"],validate=True)),formats=["JPEG"]) as pic:
                if max(pic.size)>1920:
                    raise ValueError("Image too large")
                pic.save(buf,"JPEG",quality=92)
            kwargs["image"] = (buf.getvalue(), "panel.jpg", bool(msg))
            embed.set_image(url="attachment://panel.jpg")
    new_type=None
    if value["newType"]:
        role=guild.get_role(int(value["role"]))
        if not role or role.is_default() or role.managed:
            raise ValueError("Select a support role")
        tid=create_ticket_id()
        new_type=default_ticket()
        new_type.update(name=value["newType"].strip(),staff_roles=[role.id],
            open_category=data["auto_setup"].get("open_category"),close_category=data["auto_setup"].get("close_category"))
        panel["tickets"].append(tid)
        data["tickets"][tid]=new_type
    data["panels"][key]=panel
    try:
        view=TicketPanel(key)
    finally:
        if original:
            data["panels"][key]=original
        else:
            del data["panels"][key]
        if new_type:
            del data["tickets"][tid]
    send=msg.edit if msg else channel.send
    sent=await deliver_ticket_panel(send,view,embed=embed,allowed_mentions=discord.AllowedMentions.none(),**kwargs)
    panel["message_id"]=sent.id
    if mode=="upload" and sent.attachments:
        panel["image"]=sent.attachments[0].url
    if new_type:
        data["tickets"][tid]=new_type
    data["panels"][key]=panel
    save_database()
