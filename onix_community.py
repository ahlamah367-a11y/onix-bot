"""Per-server optional community features controlled by the ONIX site."""
import asyncio
import logging
import time
from contextlib import closing
import discord

log=logging.getLogger(__name__)
FILE="community.json"
KEYS={"divider","react","rooms","levels"}
DEFAULTS={"divider":{"line":"━━━━━━━━━━━━━━━━━━"},"react":{"emoji":"👍"},"rooms":{},"levels":{}}

def describe(add,field,config):
    def item(key,group,title,*fields):
        saved={"enabled":"0",**DEFAULTS[key],**config.get(key,{})}
        add(key,group,title,[field("enabled","الحالة","select",True,{"0":"متوقف","1":"مفعّل"}),*fields],{"":saved})
    item("divider","الخط التلقائي","حفظ الفاصل بين الرسائل",field("room","روم الفاصل","channel",False),
         field("line","نص الفاصل أو رابط صورته",required=False,limit=350))
    item("react","التفاعل التلقائي","حفظ التفاعل على الرسائل الجديدة",field("room","روم التفاعل","channel",False),
         field("emoji","الإيموجي","select",False,{e:e for e in "👍 ❤️ 🔥 ✅ 😂 ⭐ 🎉 👀 💜 👎".split()}))
    item("rooms","الرومات المؤقتة","إنشاء روم عند الدخول وحذفه عند خلوّه",field("lobby","روم الدخول الصوتي","voice",False))
    item("levels","نظام المستويات","حفظ نظام المستويات",field("room","روم تهنئة المستوى (اختياري)","channel",False))
    add("ranking","نظام المستويات","عرض أعلى 10 أعضاء",[])

def prepare(con):
    con.execute("CREATE TABLE IF NOT EXISTS community_xp(gid INTEGER, uid INTEGER, points INTEGER, last INTEGER, PRIMARY KEY(gid,uid))")
    con.execute("CREATE TABLE IF NOT EXISTS community_rooms(gid INTEGER, cid INTEGER PRIMARY KEY, owner INTEGER)")

def apply(r,guild,key,args,refused):
    gid=str(guild.id)
    if key=="ranking":
        with closing(r["mega_db"]()) as con,con:
            prepare(con)
            rows=con.execute("SELECT uid,points FROM community_xp WHERE gid=? ORDER BY points DESC,uid LIMIT 10",(guild.id,))
            return "\n".join(f"{i}. {discord.utils.escape_markdown(m.display_name) if (m:=guild.get_member(u)) else u} • المستوى {p//100} • {p} نقطة" for i,(u,p) in enumerate(rows,1)) or "لم تُسجل نقاط بعد"
    cfg={**DEFAULTS[key],**args}
    if cfg["enabled"]=="1":
        if key in ("react","divider") and not cfg.get("room"):
            raise refused("اختر روم الرسائل")
        if key=="react":
            if not cfg.get("emoji"):raise refused("اختر إيموجي")
            perms=guild.get_channel(int(cfg["room"])).permissions_for(guild.me)
            if not (perms.add_reactions and perms.read_message_history):raise refused("فعّل إضافة التفاعلات وقراءة سجل الرسائل للبوت")
        if key=="divider" and not cfg.get("line","").strip():raise refused("اكتب الفاصل")
        if key=="rooms":
            lobby=guild.get_channel(int(cfg.get("lobby") or 0))
            if not isinstance(lobby,discord.VoiceChannel):raise refused("اختر روم الدخول الصوتي")
            perms=lobby.permissions_for(guild.me)
            if not (perms.manage_channels and perms.move_members and perms.connect and perms.view_channel):
                raise refused("يحتاج أونكس إدارة الرومات ونقل الأعضاء والاتصال بالروم")
            with closing(r["mega_db"]()) as con,con:
                prepare(con)
                if con.execute("SELECT 1 FROM community_rooms WHERE cid=?",(lobby.id,)).fetchone():
                    raise refused("اختر رومًا دائمًا للدخول")
    raw=r["load_json"](FILE,{})
    raw.setdefault(gid,{})[key]=cfg
    r["save_json"](FILE,raw)
    return "تم حفظ الإعدادات"

def award(db,gid,uid,now):
    with closing(db()) as con,con:
        prepare(con)
        cur=con.execute("""INSERT INTO community_xp VALUES(?,?,10,?)
        ON CONFLICT(gid,uid) DO UPDATE SET points=points+10,last=excluded.last
        WHERE community_xp.last<=excluded.last-60""",(gid,uid,now))
        if cur.rowcount:
            return con.execute("SELECT points FROM community_xp WHERE gid=? AND uid=?",(gid,uid)).fetchone()[0]

async def message(r,msg):
    gid=msg.guild.id
    cfg=r["load_json"](FILE,{}).get(str(gid),{})
    for key in ("react","divider","levels"):
        v=cfg.get(key,{})
        if v.get("enabled")!="1":continue
        if key!="levels" and v.get("room")!=str(msg.channel.id):continue
        try:
            if key=="react":await msg.add_reaction(v["emoji"])
            elif key=="divider":await msg.channel.send(v["line"],allowed_mentions=discord.AllowedMentions.none())
            else:
                points=award(r["mega_db"],gid,msg.author.id,int(time.time()))
                if points and points%100==0 and v.get("room"):
                    ch=msg.guild.get_channel(int(v["room"]))
                    if ch:await ch.send(f"🏆 {msg.author.mention} وصلت للمستوى {points//100}!",allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            log.warning("Community action %s failed for guild %s",key,gid)

_locks={}
async def cleanup(db,guild,only=None):
    with closing(db()) as con,con:
        prepare(con)
        ids=[x[0] for x in con.execute("SELECT cid FROM community_rooms WHERE gid=?",(guild.id,))]
    for cid in ids:
        if only is not None and cid!=only:continue
        ch=guild.get_channel(cid)
        if ch:
            if not isinstance(ch,discord.VoiceChannel) or ch.members:continue
            try:await ch.delete(reason="ONIX • empty temporary channel")
            except discord.NotFound:pass
            except discord.HTTPException:continue
        with closing(db()) as con,con:
            con.execute("DELETE FROM community_rooms WHERE cid=?",(cid,))

async def voice(r,guild,member=None,dest=None,previous=None):
    async with _locks.setdefault(guild.id,asyncio.Lock()):
        db=r["mega_db"]
        if member is None or previous:
            await cleanup(db,guild,previous.id if previous else None)
        if not member or member.bot or not dest or not member.voice or member.voice.channel!=dest:return
        cfg=r["load_json"](FILE,{}).get(str(guild.id),{}).get("rooms",{})
        if cfg.get("enabled")!="1" or str(dest.id)!=cfg.get("lobby"):return
        with closing(db()) as con,con:
            prepare(con)
            row=con.execute("SELECT cid FROM community_rooms WHERE gid=? AND owner=?",(guild.id,member.id)).fetchone()
        room=guild.get_channel(row[0]) if row else None
        if not room:
            room=await guild.create_voice_channel(name=("🔊 "+member.display_name)[:100],category=dest.category,
                overwrites=dest.overwrites,user_limit=dest.user_limit,reason="ONIX • temporary voice")
            with closing(db()) as con,con:
                con.execute("INSERT INTO community_rooms VALUES(?,?,?)",(guild.id,room.id,member.id))
        try:
            if member.voice and member.voice.channel==dest:await member.move_to(room)
            else:await cleanup(db,guild,room.id)
        except discord.HTTPException:
            await cleanup(db,guild,room.id)
            raise
