"""Receive per-server message shortcuts. Slash commands remain unchanged."""
import asyncio
import logging
import json
import tempfile
from pathlib import Path
import os
import re
import time
from types import SimpleNamespace
from urllib.parse import urlsplit
import aiohttp
import discord
import onix_dashboard as dashboard
import onix_tickets

DIRECT = {"afk","lock","unlock","warn","timeout","unmute","avatar","balance","stats","ping","serverinfo","userinfo"}
# Only member-facing shortcuts may run without Use Application Commands.
PUBLIC = {
    "avatar","balance","ping","stats","serverinfo","userinfo","afk","daily","pay",
    "shop","inventory","help","suggest","poll","menu:afk-list","menu:afk-status",
    "menu:botinfo","menu:uptime","menu:channelinfo","menu:rolelist",
}
TEXT = DIRECT | {"ban","kick","clear"}

def resolve(bot,name):
    if name.startswith("menu:") or name in ("lock","unlock"):
        return bot.onix_registry.actions[name.removeprefix("menu:")]
    root,_,sub=name.partition(" ")
    cmd=bot.tree.get_command(root)
    return cmd.get_command(sub) if sub else cmd

class ShortcutForm(dashboard.Menu):
    """Single-command form. Recheck alias restrictions at submission."""
    async def back(self,i):
        if self.confirm:
            self.confirm=False
            return await self.draw(i)
        self.stop()
        await i.response.edit_message(content="أُلغي الأمر.",embed=None,view=None)

    async def execute(self,i):
        name,rule=self.engine.lookup(i.guild.id,self.word)
        if (name!=self.action or not permitted(name,rule,i.user,i.channel)
                or not await dashboard.allowed(i,self.cmd)):
            return await i.response.send_message("تغيّرت الصلاحيات أو الإعدادات.",ephemeral=True)
        if any(p.required and p.name not in self.values for p in self.cmd.parameters):
            return await i.response.send_message("أكمل البيانات المطلوبة.",ephemeral=True)
        if self.cmd.name in dashboard.CONFIRM | {"pay","add-manager","auto-setup"} and not self.confirm:
            self.confirm=True
            return await self.draw(i)
        self.busy=True
        self.stop()
        onix_tickets.bind(i.guild)
        await self.cmd.callback(i,**self.values)
        try:
            await self.origin.delete_original_response()
        except discord.HTTPException:
            pass

async def launch(engine,i,name,word,message):
    cmd=resolve(engine.bot,name)
    onix_tickets.bind(i.guild)
    if not await dashboard.allowed(i,cmd):
        return await i.response.send_message("لا تملك صلاحية هذا الأمر.",ephemeral=True)
    values={}
    if message.attachments:
        for param in cmd.parameters:
            if param.type.name=="attachment":
                values[param.name]=message.attachments[0]
    if cmd.name in dashboard.EVIDENCE:
        def guard(it):
            current,rule=engine.lookup(it.guild.id,word)
            return current==name and permitted(name,rule,it.user,it.channel)
        return await i.response.send_modal(dashboard.EvidenceForm(i,cmd,values.get("image"),guard))
    if not any(p.type.name!="attachment" for p in cmd.parameters):
        return await cmd.callback(i,**values)
    view=ShortcutForm(i,engine.bot.onix_registry)
    view.cmd,view.engine,view.action,view.word,view.values=cmd,engine,name,word,values
    await view.draw(i,True)
from alias_rules import COMMANDS, keyword, validate

LOG = logging.getLogger(__name__)

def metadata(guild, applied):
    def asset(key,size):
        value=getattr(guild,key,None)
        return str(value.with_size(size)) if isinstance(value,discord.Asset) else None
    return dict(name=guild.name,applied=applied,icon=asset("icon",128),banner=asset("banner",512),
        roles={str(r.id):r.name for r in guild.roles if r.id!=guild.id},
        channels={str(c.id):c.name for c in guild.text_channels})

def parse(message, name, args):
    if name=="afk":
        return ({"reason":args} if args else {}) if len(args)<=400 and "\n" not in args else None
    if name not in TEXT or name in ("lock","unlock","stats","ping","serverinfo"):
        return {} if not args else None
    if name=="clear":
        return {"amount":int(args)} if re.fullmatch(r"[0-9]{1,3}",args) and 1<=int(args)<=100 else None
    if not args and name in ("avatar","balance","userinfo"):
        return {}
    match=re.fullmatch(r"<@!?(\d{1,20})>(?:\s+(.{1,400}))?",args)
    if not match:
        return None
    member=message.guild.get_member(int(match[1]))
    reason=match[2] or ""
    if not member:
        return None
    result={"member":member}
    if name in ("avatar","balance","userinfo","unmute"):
        return None if reason else result
    if name=="timeout":
        duration,_,reason=reason.partition(" ")
        if not re.fullmatch("[0-9]{1,7}[smhd]",duration):
            return None
        result["duration"]=duration
    if name=="warn" and not reason:
        return None
    if reason:
        result["reason"]=reason
    return result

def blocked_reason(name,rule,member,channel):
    roles={str(r.id) for r in member.roles}
    cid=str(channel.id)
    if not rule["enabled"]:
        return "هذا الاختصار معطّل."
    if cid in rule["deny_channels"] or (rule["allow_channels"] and cid not in rule["allow_channels"]):
        return "هذا الاختصار غير متاح في هذا الروم."
    if roles.intersection(rule["deny_roles"]) or (rule["allow_roles"] and not roles.intersection(rule["allow_roles"])):
        return "إعدادات الاختصار لا تسمح لرتبك باستخدامه."
    permissions=channel.permissions_for(member)
    if not (permissions.send_messages and permissions.view_channel):
        return "تحتاج صلاحية مشاهدة الروم وإرسال الرسائل."
    perm=COMMANDS[name][3]
    if perm and not getattr(permissions,perm):
        return "تحتاج صلاحية "+perm+" لتنفيذ هذا الأمر."
    if name not in PUBLIC and not permissions.use_application_commands:
        return "هذا الاختصار يتطلب صلاحية استخدام أوامر التطبيقات في الروم."
    return None

def permitted(name,rule,member,channel):
    return blocked_reason(name,rule,member,channel) is None

class Reply:
    def __init__(self,channel):
        self.channel=channel

    async def send_message(self,content=None,*,ephemeral=False,**kwargs):
        return await self.channel.send(content,allowed_mentions=discord.AllowedMentions.none(),
            delete_after=10 if ephemeral else None,**kwargs)

class Confirmation(discord.ui.View):
    def __init__(self,engine,message,name,params,word):
        super().__init__(timeout=40)
        self.engine,self.original,self.name,self.params,self.word=engine,message,name,params,word
        self.used=False

    async def interaction_check(self,i):
        if i.user.id!=self.original.author.id or i.channel.id!=self.original.channel.id or self.used:
            await i.response.send_message("هذا الزر مخصص لصاحب الطلب.",ephemeral=True)
            return False
        return True

    @discord.ui.button(label="إلغاء",style=discord.ButtonStyle.secondary)
    async def cancel(self,i,button):
        self.used=True
        self.stop()
        await i.response.edit_message(content="أُلغي الطلب.",view=None)

    @discord.ui.button(label="متابعة",style=discord.ButtonStyle.primary)
    async def execute(self,i,button):
        if self.used:
            return
        self.used=True
        self.stop()
        name,rule=self.engine.lookup(i.guild.id,self.word)
        if name!=self.name or not permitted(name,rule,i.user,i.channel):
            return await i.response.edit_message(content="تغيّرت الصلاحيات أو الإعدادات. أرسل الأمر من جديد.",view=None)
        if "member" in self.params:
            self.params["member"]=i.guild.get_member(self.params["member"].id)
            if not self.params["member"]:
                return await i.response.edit_message(content="العضو غير متاح.",view=None)
        cmd=resolve(self.engine.bot,name)
        if not await dashboard.allowed(i,cmd):
            return await i.response.send_message("صلاحيات غير كافية.",ephemeral=True)
        try:
            if name=="clear":
                await i.response.defer(ephemeral=True,thinking=True)
                deleted=await i.channel.purge(limit=self.params["amount"],before=self.original)
                await i.followup.send(f"تم حذف {len(deleted)} رسالة.",ephemeral=True)
            elif name in ("ban","kick"):
                await cmd.callback(i,**self.params)
            else:
                await launch(self.engine,i,name,self.word,self.original)
        finally:
            try:
                await i.message.delete()
            except discord.HTTPException:
                pass

    async def on_error(self,i,error,item):
        await dashboard.report_error(i,error)

    async def on_timeout(self):
        try:
            await self.prompt.delete()
        except discord.HTTPException:
            pass

DASHBOARD="https://onix-bot-web.onrender.com"
LEGACY="https://ox-store-ptsr.onrender.com"

def persist(path,settings):
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile("w",encoding="utf-8",dir=path.parent,delete=False) as out:
        json.dump(settings,out,ensure_ascii=False)
    os.replace(out.name,path)

class Aliases:
    def __init__(self,bot):
        self.bot=bot
        self.control=None
        self.task=None
        self.tables={}
        self.cooldowns={}
        self.url=os.getenv("ONIX_URL",DASHBOARD).rstrip("/")
        self.key=os.getenv("ONIX_SYNC_KEY","")
        self.last=0
        self.backup=None
        self.migrate=os.getenv("ONIX_IMPORT_ONCE")=="1" and self.url==DASHBOARD

    def start(self):
        if not self.key:
            return
        if len(self.key)<32 or not (urlsplit(self.url).scheme=="https" or self.url=="http://127.0.0.1:8787"):
            LOG.warning("ONIX shortcut configuration invalid")
            return
        if self.task is None or self.task.done():
            self.task=asyncio.create_task(self.loop())

    def payload(self):
        result={"bot":str(self.bot.user.id),"guilds":{
            str(g.id):metadata(g,self.tables.get(g.id,(-1,))[0]) for g in self.bot.guilds}}

        if self.control:
            result["control"]={str(g.id):self.control.describe(g) for g in self.bot.guilds}
        return result

    def update(self,data):
        tables={}
        for guild in self.bot.guilds:
            key=str(guild.id)
            if key not in data:
                continue
            version,rules=data[key]
            validate(rules)
            tables[guild.id]=(version,{keyword(w):(name,r) for name,r in rules.items()
                if r["enabled"] for w in r["words"]})
        self.tables=tables
        self.last=time.monotonic()
        self.cooldowns={k:v for k,v in self.cooldowns.items() if v>self.last}

    async def request(self,http,url,payload):
        async with http.post(url+"/api/sync",json=payload,allow_redirects=False,
                headers={"Authorization":"Bearer "+self.key}) as response:
            if response.status!=200:
                raise ValueError(f"sync rejected ({response.status})")
            reply=await response.json()
            if self.control and url==self.url:
                for guild in self.bot.guilds:
                    self.control.apply(guild,reply.get("jobs",{}).get(str(guild.id)))
            result=reply["settings"]
            for gid in payload["guilds"]:
                version,rules=result[gid]
                if type(version) is not int or version<0:
                    raise ValueError("Invalid version")
                validate(rules)
            return result

    async def sync(self,http):
        payload=self.payload()
        if self.url!=DASHBOARD:
            self.update(await self.request(http,self.url,payload))
            return
        path=Path.home()/".onix"/(payload["bot"]+"-shortcuts.json")
        if self.backup is None:
            self.backup=json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if self.migrate:
            previous=await self.request(http,LEGACY,payload)
            available={gid:v for gid,v in previous.items() if v[0]>0}
            if available:
                persist(path.with_suffix(".before-move.json"),available)
                for gid,v in available.items():
                    self.backup.setdefault(gid,v)
                persist(path,self.backup)
            self.migrate=False
            print("ONIX • سيرفرات لها إعدادات سابقة:",len(available),flush=True)
        if not self.last or set(self.tables)!=set(g.id for g in self.bot.guilds):
            payload["restore"]={k:v for k,v in self.backup.items() if k in payload["guilds"]}
        data=await self.request(http,DASHBOARD,payload)
        if any(v[0]==0 and k in self.backup for k,v in data.items()):
            payload["restore"]={k:self.backup[k] for k,v in data.items() if v[0]==0 and k in self.backup}
            data=await self.request(http,DASHBOARD,payload)
            if any(data[k][0]==0 for k in payload["restore"]):
                raise ValueError("Restore not acknowledged")
        updated={**self.backup,**{k:v for k,v in data.items() if v[0]>0}}
        if updated!=self.backup:
            persist(path,updated)
            self.backup=updated
        if not self.last:
            print("ONIX • تم الاتصال بالموقع الجديد. عدد السيرفرات:",len(data),flush=True)
        self.update(data)

    async def loop(self):
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as http:
            while not self.bot.is_closed():
                try:
                    if self.bot.is_ready():
                        await self.sync(http)
                except (aiohttp.ClientError,asyncio.TimeoutError,ValueError,TypeError,KeyError,OSError) as err:
                    LOG.warning("ONIX dashboard unavailable (%s)",type(err).__name__)
                await asyncio.sleep(5)

    def lookup(self,gid,word):
        if time.monotonic()-self.last>30:
            return None,None
        return self.tables.get(gid,(0,{}))[1].get(word,(None,None))

    async def explain(self,m,reason):
        key=(m.guild.id,m.author.id,"notice")
        now=time.monotonic()
        if self.cooldowns.get(key,0)<=now:
            self.cooldowns[key]=now+6
            try:
                await m.channel.send(f"{m.author.mention} {reason}",delete_after=10,
                    allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException:
                LOG.warning("Cannot send shortcut notice in channel %s",m.channel.id)
        return True

    async def handle(self,m):
        if not self.tables or not m.guild or m.author.bot or m.webhook_id or not isinstance(m.channel,discord.TextChannel):
            return False
        parts=m.content.strip().split(maxsplit=1)
        if not parts:
            return False
        word=keyword(parts[0])
        name,rule=self.lookup(m.guild.id,word)
        if not name:
            return False
        params=parse(m,name,parts[1] if len(parts)>1 else "")
        if params is None:
            return False
        reason=blocked_reason(name,rule,m.author,m.channel)
        if reason:
            return await self.explain(m,reason)
        bot_perms=m.channel.permissions_for(m.guild.me)
        if not bot_perms.send_messages:
            LOG.warning("ONIX lacks send_messages in channel %s",m.channel.id)
            return True
        if name in {"avatar","balance","afk","userinfo","stats","serverinfo"} and not bot_perms.embed_links:
            return await self.explain(m,"البوت يحتاج صلاحية Embed Links لعرض النتيجة في هذا الروم.")
        context=SimpleNamespace(guild=m.guild,user=m.author,channel=m.channel,
            permissions=m.channel.permissions_for(m.author),response=Reply(m.channel),
            type=discord.InteractionType.component)
        cmd=resolve(self.bot,name)
        if not await dashboard.allowed(context,cmd):
            return await self.explain(m,"صلاحياتك لا تسمح بتنفيذ هذا الأمر.")
        key=(m.guild.id,m.author.id,name)
        now=time.monotonic()
        if self.cooldowns.get(key,0)>now:
            return await self.explain(m,"انتظر حتى تنتهي مهلة الاختصار.")
        self.cooldowns[key]=now+rule["cooldown"]
        try:
            if rule["delete"] and not m.attachments and m.channel.permissions_for(m.guild.me).manage_messages:
                try:
                    await m.delete()
                except discord.HTTPException:
                    pass
            if name not in DIRECT:
                view=Confirmation(self,m,name,params,word)
                if name=="shop":
                    text="افتح المتجر في لوحة خاصة بك."
                elif name=="clear":
                    text=f'تأكيد مسح آخر {params["amount"]} رسالة قبل الأمر؟'
                elif name not in ("ban","kick"):
                    text="متابعة • "+COMMANDS[name][0]
                else:
                    text=f'تأكيد {COMMANDS[name][0]} {params["member"].mention}؟'
                view.prompt=await m.channel.send(text,view=view,allowed_mentions=discord.AllowedMentions.none())
                return True
            await cmd.callback(context,**params)
        except (discord.HTTPException,discord.app_commands.CheckFailure):
            LOG.warning("Shortcut %s failed in guild %s",name,m.guild.id)
        return True
