"""Admin site actions. Resolve only listed ONIX operations in the current guild."""
import base64
import hashlib
import io
import json
import re
import time
from contextlib import closing
from types import SimpleNamespace
import discord
from PIL import Image
import onix_community as community
import onix_dashboard as ui
import onix_store as store
import onix_tickets as tickets

GROUPS={
 "التقديمات":"application-add-type application-set-questions application-panel application-description application-set-role review-team applications-open application-list application-remove-type",
 "التحقق":"verification-setup verification-panel verification-question-add verification-question-list verification-question-remove verify-preview gate",
 "الردود التلقائية":"autoreply-add replies autoreply-remove reply-scope",
 "الرتب والأعضاء":"autorole set-mod-role reaction-role addrole removerole createrole rolelist nickname move deafen undeafen member-count-setup member-count-remove",
 "الحماية المتقدمة":"filter-config exceptions badword-add badword-list",
 "الإشراف":"warn warnings remove-warning clearwarns history timeout unmute kick ban",
 "حفظ دليل":"evidence-warn evidence-ban evidence-kick evidence-time",
 "إدارة الرومات":"lock unlock hide unhide slowmode clear channelinfo",
 "النشر والبانلات":"announce embed rules panel dm say poll suggestion-setup giveaway giveaway-reroll reset-panels",
 "السجلات والترحيب":"extra-logs set-logs remove-logs welcome-style welcome-test welcome-remove",
 "الرصيد والمعاملات":"daily-amount set-balance balance transactions",
 "معلومات السيرفر":"serverinfo botinfo stats ping uptime userinfo avatar afk-list afk-status afk-remove",
}
TARGET=set("lock unlock hide unhide slowmode clear channelinfo embed rules say poll giveaway reset-panels".split())
FLAGS={"claim":"استلام","rating":"تقييم","transcript":"نسخة المحادثة","ask_reason":"نموذج الفتح","private_mode":"الوضع الخاص","prevent_same_type":"منع تكرار النوع"}
BUTTONS=dict(close="إغلاق",rename="تسمية",add_member="إضافة عضو",remove_member="إزالة عضو",move="نقل",priority="الأولوية",info="المعلومات",add_note="إضافة ملاحظة",notes="الملاحظات")
SWITCH={"1":"نعم","0":"لا"}
def field(k,label,kind="string",required=True,options=None,limit=1900):
    return dict(key=k,label=label,kind=kind,required=required,options=options,limit=limit)

def command(r,name):
    if name.startswith("ticket/"):
        return tickets.tickets.get_command(name.split("/")[1])
    return r["bot"].onix_registry.actions[name]

def manifest(r,guild,db,result):
    actions={}
    gid=str(guild.id)
    def add(key,group,title,fields,records=None):
        actions[key]=dict(position=len(actions),group=group,title=title,fields=fields)
        if records is not None:
            actions[key]["records"]=records
    general=r["general_settings"](guild.id)
    verification=r["get_verification_config"]().get(gid,{})
    reserved={str(verification.get(k)) for k in ("verified_role_id","unverified_role_id")}
    result["joinRoles"]=[str(role.id) for role in guild.roles if str(role.id) not in reserved and r["ordinary_role"](role)]
    result["afterVerify"]=bool(verification.get("unverified_role_id"))
    result["canAssign"]=bool(guild.me.guild_permissions.manage_roles)
    add("basics","الإعدادات العامة","حفظ الإعدادات العامة",[
        field("language","لغة إشعارات الدخول والتذاكر","select",True,{"ar":"العربية","en":"English"}),
        field("color","لون الرسائل",limit=7),field("people","رتب المستخدمين","roles",False),
        field("bots","رتب البوتات","roles",False)],{"":general})
    types=result["ticketTypes"]
    type_fields=[field("name","اسم النوع",limit=100),field("description","وصف القائمة",limit=100),
        field("emoji","الرمز",limit=80),field("welcome_message","النص داخل التذكرة","long"),
        field("ticket_image","رابط الصورة داخل التذكرة","url",False),
        field("name_format","صيغة اسم الروم",limit=80),field("staff_roles","رتب الدعم","roles",False),
        field("staff_mention_role","رتبة التنبيه","role",False),field("blocked_roles","الرتب الممنوعة","roles",False),
        field("open_category","قسم الفتح","category",False),field("close_category","قسم الإغلاق","category",False),
        field("max_tickets","أقصى عدد للتذاكر","integer"),field("hours","ساعات الخمول للإغلاق • صفر للتعطيل","integer")]
    type_fields.extend(field(k,v,"boolean",options=SWITCH) for k,v in FLAGS.items())
    type_fields.extend(field("btn_"+k,"زر "+v,"boolean",options=SWITCH) for k,v in BUTTONS.items())
    def profile(t):
        values={}
        for p in type_fields:
            k=p["key"]
            x=t.get(k)
            if k.startswith("btn_"): x=t.get("ticket_controls",{}).get(k[4:],True)
            if k=="hours": x=t.get("auto_close_time",24) if t.get("auto_close") else 0
            if p["kind"]=="roles": values[k]=list(map(str,x or []))
            elif p["kind"]=="boolean": values[k]=str(int(bool(x)))
            else: values[k]=str(x if x is not None else "")
        return values
    records={k:profile(t) for k,t in db["tickets"].items()}
    records[""]=profile(tickets.default_ticket())
    add("type","إعدادات التذاكر","إنشاء أو تعديل نوع وأزراره",[field("id","النوع • فارغ لإنشاء نوع","select",False,types)]+type_fields,records)
    add("copy","إعدادات التذاكر","نسخ نوع تذكرة",[field("id","النوع","select",True,types)])
    add("ticketLogs","إعدادات التذاكر","رومات سجلات التذاكر",[field(k,l,"private",False) for k,l in tickets.LOG_LABELS.items()],
        {"":{k:str(v or "") for k,v in db["log_channels"].items()}})
    open_rooms={str(k):("مغلقة" if v.get("closed") else "مفتوحة")+" · "+str(getattr(guild.get_channel(int(k)),"name",k))
                for k,v in db["open_tickets"].items() if str(k).isdigit() and guild.get_channel(int(k))}
    apps=r["application_types"].get(gid,[])
    app_names={k:k for k in (apps if isinstance(apps,dict) else [x["name"] for x in apps])}
    groups=dict(GROUPS)
    groups["متابعة التذاكر"]=" ".join("ticket/"+c.name for c in tickets.tickets.commands)
    for group,names in groups.items():
        for name in names.split():
            c=command(r,name)
            fields=[]
            if name in TARGET:
                fields.append(field("_room","الروم المستهدف","target"))
            if name.startswith("ticket/") and c.name not in ("stats","top-claimers","claimer-count"):
                fields.append(field("_room","التذكرة","target",True,open_rooms))
            if name=="ticket/close":
                fields.append(field("reason","سبب الإغلاق",limit=1000))
            for p in c.parameters:
                k=p.name
                kind=p.type.name
                opts=None
                if p.choices:
                    opts={str(x.value):x.name for x in p.choices}
                    kind="select"
                elif kind=="channel":
                    if discord.ChannelType.voice in p.channel_types: kind="voice"
                    elif discord.ChannelType.category in p.channel_types: kind="category"
                    elif k=="results_channel" or name in ("extra-logs","set-logs"): kind="private"
                elif kind=="user": kind="member"
                elif kind=="boolean": opts=SWITCH
                elif kind=="attachment": kind="upload"
                elif k in ("description","reason","text","message","response","note"): kind="long"
                elif k in ("image","image_url"): kind="url"
                elif k=="app_type" or (name=="application-remove-type" and k=="name"):
                    opts=app_names
                    kind="select"
                label="صورة من المعرض" if kind=="upload" else ui.LABELS.get(k,k)
                limit=1500000 if kind=="upload" else {"title":256,"button_name":80,"reason":1000,"description":3500}.get(k,1900)
                fields.append(field(k,label,kind,p.required,opts,limit))
            if name in ("application-panel","panel","announce","reaction-role","embed","giveaway"):
                fields.append(field("_upload","صورة من المعرض","upload",False,limit=1500000))
            add(name,group,ui.ALIASES.get(name,c.description),fields)
    add("deleteType","إعدادات التذاكر","حذف نوع غير مستخدم في تذاكر",[field("id","النوع","select",True,types)])
    add("deletePanel","إعدادات التذاكر","حذف رسالة بانل دون حذف الأنواع",[field("id","البانل","select",True,{k:v["title"]+" · "+v["channel"] for k,v in result["panels"].items()})])
    add("setupTickets","إعدادات التذاكر","إنشاء أقسام الفتح والإغلاق وروم السجلات تلقائيًا",[])
    add("manager","إعدادات التذاكر","إدارة مديري التذاكر",[field("member","آيدي العضو","member"),field("status","الإجراء","select",True,{"add":"إضافة مدير","remove":"إزالة مدير"})])
    multi=[field("_room","روم النشر","target"),field("title","عنوان البانل",limit=256),field("description","الوصف","long"),
        field("color","اللون HEX","string",False),field("image","رابط الصورة","url",False),field("_upload","أو صورة من المعرض","upload",False,limit=1500000)]
    for n in range(1,6):
        multi.extend([field(f"label{n}",f"اسم الزر {n}","string",n==1,limit=80),field(f"text{n}",f"رد الزر {n}","long",n==1)])
    add("multi","النشر والبانلات","بانل تفاعلي • حتى خمسة أزرار",multi)
    products=r["store"].products(guild.id)
    ids={str(p["id"]):p["title"] for p in products}
    product_fields=[field("title","اسم المنتج",limit=100),field("category","التصنيف",limit=45),field("description","الوصف","long",False,limit=1000),
        field("kind","النوع","select",True,store.KINDS),field("price","السعر بالنقاط","integer"),
        field("role","رتبة المنتج","role",False),field("hours","مدة الرتبة بالساعات","integer",False),
        field("stock","المخزون • فارغ بلا حد","integer",False),field("cap","الحد لكل عضو","integer",False),
        field("url","رابط الصورة","url",False),field("upload","أو صورة من المعرض","upload",False,limit=1500000)]
    products_data={str(p["id"]):{k:str(p[k]) if p[k]!=None else "" for k in [f["key"] for f in product_fields[:-1]]+["revision"]} for p in products}
    add("product","إدارة المتجر","إضافة أو تعديل منتج",[field("id","المنتج • فارغ لإضافة منتج","select",False,ids)]+product_fields,products_data)
    add("dropProduct","إدارة المتجر","حذف منتج",[field("id","المنتج","select",True,ids)])
    orders={str(o["id"]):f'#{o["id"]} · {o["title"]} · {o["buyer"]}' for o in r["store"].rows("SELECT * FROM store_orders WHERE guild=? AND state='pending' ORDER BY id",guild.id)}
    add("order","إدارة المتجر","معالجة طلب خدمة",[field("id","الطلب","select",True,orders),field("state","القرار","select",True,{"done":"تأكيد التسليم","refunded":"رد النقاط"})])
    result["categories"]={str(c.id):c.name for c in guild.categories}
    result["voices"]={str(c.id):c.name for c in guild.voice_channels}
    cfg=r["filter_settings"](guild.id)
    application=r["application_config"].get(gid,{})
    verification=r["get_verification_config"]().get(gid,{})
    def preset(operation,**values):
        actions[operation]["records"]={"":{k:str(int(v) if type(v)==bool else v) for k,v in values.items() if v is not None}}
    preset("filter-config",massmention=cfg.get("massmention",False),mention=cfg.get("mention",False),
           repeat=cfg.get("repeat",3),minutes=cfg.get("minutes",5),escalate=cfg.get("escalate",True))
    preset("reply-scope",enabled=cfg.get("reply_enabled",True),channel=cfg.get("reply_channel"),role=cfg.get("reply_role"))
    preset("daily-amount",amount=cfg.get("daily",0))
    preset("extra-logs",enabled=bool(cfg.get("extra_logs")),channel=cfg.get("extra_logs"))
    preset("applications-open",enabled=application.get("enabled",True))
    preset("review-team",role=application.get("review_role"))
    preset("application-set-role",role=application.get("accepted_role"))
    preset("application-description",description=application.get("description"))
    preset("application-panel",**{k:application.get(k) for k in ("title","description","channel","results_channel","image")})
    preset("verification-setup",channel=verification.get("channel_id"),verified_role=verification.get("verified_role_id"),
           unverified_role=verification.get("unverified_role_id"))
    preset("set-mod-role",role=r["mod_roles"].get(gid))
    preset("suggestion-setup",channel=r["suggestion_config"].get(gid))
    preset("autorole",role=r["load_json"](r["CONFIG_FILE"],{}).get(gid,{}).get("autorole_id"))
    preset("member-count-setup",channel=r["load_member_count"]().get(gid,{}).get("channel_id"),
           name=r["load_member_count"]().get(gid,{}).get("name","👥 الأعضاء: {count}"))
    actions["application-set-questions"]["records"]={k:{f"q{idx+1}":val for idx,val in enumerate(v)}
        for k,v in r["application_questions"].get(gid,{}).items() if isinstance(v,list)}
    community.describe(add,field,r["load_json"](community.FILE,{}).get(gid,{}))
    result["actions"]=actions
    result["config"]["manage"]=hashlib.sha256(json.dumps(actions,sort_keys=True).encode()).hexdigest()

class Refused(ValueError):
    pass

class Output:
    """Return private command feedback to the requesting dashboard session."""
    def __init__(self):
        self.lines=[]
    async def defer(self,**kwargs):
        pass
    def is_done(self):
        return bool(self.lines)
    async def send_message(self,content=None,embed=None,**kwargs):
        if content:
            self.lines.append(str(content))
        if embed:
            self.lines.extend(filter(None,[embed.title,embed.description]))
            self.lines.extend(f"{f.name} • {f.value}" for f in embed.fields)
            if embed.image.url:
                self.lines.append(embed.image.url)
        if kwargs.get("file"):
            kwargs["file"].close()
        if not self.lines:
            raise Refused("هذا التفاعل يتطلب ديسكورد")
    send=send_message
    def result(self):
        if not self.lines:
            raise Refused("لم يصل رد للأمر")
        return "\n".join(self.lines)[:3500]

def photo(value):
    raw=base64.b64decode(value,validate=True)
    buf=io.BytesIO()
    with Image.open(io.BytesIO(raw),formats=["JPEG"]) as image:
        if max(image.size)>1920:
            raise Refused("الصورة كبيرة")
        image.save(buf,"JPEG",quality=90)
    return buf.getvalue()

class Upload:
    content_type="image/jpeg"
    def __init__(self,value):
        self.data=photo(value)
        self.size=len(self.data)
    async def read(self):
        return self.data
    async def to_file(self,filename):
        return discord.File(io.BytesIO(self.data),filename=filename)

async def edit_type(i,key,a):
    db=tickets.db()
    if key=="ticketLogs":
        for v in a.values():
            if v:
                ch=i.guild.get_channel(int(v))
                if not ch or ch.permissions_for(i.guild.default_role).view_channel:
                    raise Refused("اختر رومًا خاصًا")
        db["log_channels"]={k:int(a.get(k) or 0) or None for k in tickets.LOG_LABELS}
        tickets.save_database()
        return "تم حفظ رومات التكتات"
    if key=="copy":
        await tickets.ticket_copy(i,a["id"])
        return i.response.result()
    tid=a.get("id")
    target=db["tickets"][tid] if tid else tickets.default_ticket()
    edits={k:a[k].strip() for k in ("name","description","emoji","welcome_message","name_format")}
    if not all(edits.values()):
        raise Refused("أكمل حقول نوع التذكرة")
    edits.update(panel_description=edits["description"],ticket_image=a.get("ticket_image") or None,image=a.get("ticket_image") or None)
    if edits["image"] and not re.fullmatch(r"https://\S+",edits["image"]):
        raise Refused("أدخل رابط صورة مباشر")
    for k in ("staff_roles","blocked_roles"):
        edits[k]=list(map(int,a.get(k) or []))
    for k in ("open_category","close_category","staff_mention_role"):
        edits[k]=int(a.get(k) or 0) or None
    limit,hours=int(a["max_tickets"]),int(a["hours"])
    if not 1<=limit<=100 or not 0<=hours<=8760:
        raise Refused("الحد من 1 إلى 100 والخمول من 0 إلى 8760 ساعة")
    edits.update(max_tickets=limit,auto_close=bool(hours),auto_close_time=hours,
        ticket_controls={k:a["btn_"+k]=="1" for k in BUTTONS})
    edits.update({k:a[k]=="1" for k in FLAGS})
    if not tid:
        tid=tickets.create_ticket_id()
        db["tickets"][tid]=target
    target.update(edits)
    tickets.save_database()
    failed=[]
    for pid,p in list(db["panels"].items()):
        if tid in p["tickets"] and not await tickets.refresh_panel_message(i.guild,pid):
            failed.append(p["title"])
    return "تم حفظ النوع "+target["name"]+(" • تعذر تحديث "+", ".join(failed) if failed else "")

def shop_action(r,i,key,a,spec):
    shop=r["store"]
    gid=i.guild.id
    pid=int(a.get("id") or 0)
    if key=="order":
        shop.settle(gid,pid,"pending",a["state"],i.user.id)
        return "تم تحديث الطلب"
    if key=="dropProduct":
        shop.delete(gid,pid,shop.get(gid,pid)["revision"])
        return "تم حذف المنتج"
    draft=dict(a,id=pid,stock=a.get("stock") or None,cap=a.get("cap") or None,hours=a.get("hours") or 24)
    if pid:
        draft["revision"]=int(spec["records"][str(pid)]["revision"])
    if a["kind"] in ("role","timed"):
        role=i.guild.get_role(int(a.get("role") or 0))
        if not role or not shop.safe_role(role) or not shop.can_manage(i,role):
            raise Refused("اختر رتبة عادية أدنى من رتبتك ورتبة البوت")
        draft["role"]=role.id
    if a.get("upload") and a.get("url"):
        raise Refused("اختر ملفًا أو رابطًا فقط")
    pic=("jpg",photo(a["upload"])) if a.get("upload") else None
    shop.save(gid,draft,pic)
    return "تم حفظ المنتج"

def image_target(channel,a):
    if not a.get("_upload"):
        return channel
    if a.get("image"):
        raise Refused("اختر صورة أو رابطًا فقط")
    picture=photo(a["_upload"])
    async def send(*args,**kwargs):
        kwargs["embed"].set_image(url="attachment://onix.jpg")
        kwargs["file"]=discord.File(io.BytesIO(picture),filename="onix.jpg")
        return await channel.send(*args,**kwargs)
    return SimpleNamespace(id=channel.id,mention=channel.mention,send=send)

async def run(r,guild,job,meta):
    name=job["value"]["action"]
    a=job["value"]["args"]
    spec=meta["actions"][name]
    actor=await guild.fetch_member(int(job["actor"]))
    if actor.bot or not actor.guild_permissions.administrator:
        raise Refused("تحتاج صلاحية مسؤول في هذا السيرفر")
    for p in spec["fields"]:
        v=a.get(p["key"])
        if not v: continue
        choices={"private":meta["private"],"role":meta["supportRoles"],"category":meta["categories"],
                 "voice":meta["voices"],"channel":meta["sendable"],"target":meta["sendable"]}
        if p["kind"] in choices and v not in choices[p["kind"]]:
            raise Refused("راجع صلاحيات البوت والروم والرتبة")
    channel=guild.get_channel(int(a.get("_room") or 0))
    if a.get("_room") and not isinstance(channel,discord.TextChannel):
        raise Refused("الروم غير متاح")
    out=Output()
    i=SimpleNamespace(guild=guild,guild_id=guild.id,user=actor,channel=channel,channel_id=getattr(channel,"id",None),
        client=r["bot"],response=out,followup=out,permissions=actor.guild_permissions,
        app_permissions=guild.me.guild_permissions,type=discord.InteractionType.component,message=None)
    with closing(r["mega_db"]()) as con,con:
        con.execute("CREATE TABLE IF NOT EXISTS web_runs (token TEXT PRIMARY KEY, guild TEXT, actor TEXT, action TEXT, created INTEGER)")
        if not con.execute("INSERT OR IGNORE INTO web_runs VALUES(?,?,?,?,?)",(job["id"],str(guild.id),str(actor.id),name,int(time.time()))).rowcount:
            raise Refused("تم استلام الطلب مسبقًا، راجع النتيجة قبل التكرار")
    if name in community.KEYS or name=="ranking":
        return community.apply(r,guild,name,a,Refused)
    if name=="basics":
        if not re.fullmatch(r"#[a-fA-F0-9]{6}",a["color"]):
            raise Refused("لون غير صالح")
        people,bots=(list(dict.fromkeys(a.get(k,[]))) for k in ("people","bots"))
        previous=spec["records"][""]
        if not meta["canAssign"] and (people or bots) and (people!=previous["people"] or bots!=previous["bots"]):
            raise Refused("يحتاج البوت صلاحية إدارة الرتب")
        for rid in people+bots:
            role=guild.get_role(int(rid))
            if rid not in meta["joinRoles"] or not r["ordinary_role"](role) or not r["role_allowed"](i,role):
                raise Refused("اختر رتبًا عادية أدنى من رتبتك ورتبة أونكس")
        config=r["load_json"](r["CONFIG_FILE"],{})
        config.setdefault(str(guild.id),{}).update(autoroles=list(map(int,people)),bot_autoroles=list(map(int,bots)),
            autorole_id=int(people[0]) if people else None,embed_color=a["color"],language=a["language"])
        r["save_json"](r["CONFIG_FILE"],config)
        return "تم حفظ الإعدادات العامة"
    if name in ("type","copy","ticketLogs"):
        return await edit_type(i,name,a)
    if name in ("product","dropProduct","order"):
        return shop_action(r,i,name,a,spec)
    if name in ("deleteType","deletePanel","setupTickets"):
        if name=="deleteType":
            await tickets.ticket_delete(i,a["id"])
        elif name=="deletePanel":
            await tickets.delete_ticket_panel(i,a["id"])
        else:
            await tickets.ticket_auto_setup.callback(i)
        return out.result()
    if name=="manager":
        uid=int(a["member"])
        managers=tickets.db()["stats"]["permissions"]["managers"]
        if a["status"]=="add":
            member=await guild.fetch_member(uid)
            if member.bot: raise Refused("اختر عضوًا")
            if uid not in managers: managers.append(uid)
        else:
            managers[:]=[v for v in managers if v!=uid]
        tickets.save_database()
        return "تم تحديث مديري التذاكر"
    if name=="multi":
        buttons=[]
        for n in range(1,6):
            label,text=a.get(f"label{n}"),a.get(f"text{n}")
            if not label and not text: continue
            if not label or not text: raise Refused("أكمل اسم الزر وردّه")
            buttons.append(dict(id=str(n),name=label,title=label,description=text,style="primary"))
        panel=dict(id=job["id"],guild_id=guild.id,channel_id=channel.id,title=a["title"],description=a["description"],
            color=a.get("color"),image=a.get("image"),buttons=buttons,created_at=time.time())
        embed=discord.Embed(title=a["title"],description=a["description"],color=r["parse_hex_color"](a.get("color"),r["brand_color"](guild.id)))
        if a.get("image"): embed.set_image(url=a["image"])
        msg=await image_target(channel,a).send(embed=embed,view=r["GeneralPanelView"](panel))
        panel["message_id"]=msg.id
        r["general_panels"].append(panel)
        r["save_general_panels"]()
        return "تم نشر البانل"
    cmd=command(r,name)
    if not await ui.allowed(i,cmd):
        raise Refused("صلاحيات غير كافية للأمر")
    if name=="ticket/close":
        if len(a["reason"].strip())<2: raise Refused("أدخل سبب الإغلاق")
        modal=tickets.AdminCloseReasonModal(channel.id)
        modal.reason._value=a["reason"]
        await modal.on_submit(i)
        return out.result()
    kwargs={}
    for p in cmd.parameters:
        v=a.get(p.name)
        if v in ("",None): continue
        if p.choices:
            v=next(x for x in p.choices if str(x.value)==v)
            if p.name not in ("question_type","mode","level","buttons"): v=v.value
        elif p.type.name=="channel":
            v=guild.get_channel(int(v))
            if not v or (p.channel_types and v.type not in p.channel_types):
                raise Refused("نوع الروم غير صحيح")
        elif p.type.name=="role":
            v=guild.get_role(int(v))
            if not v or not r["role_allowed"](i,v):
                raise Refused("راجع ترتيب الرتب")
        elif p.type.name=="user":
            v=await guild.fetch_member(int(v))
            if name in ("ban","kick","warn","timeout","unmute","move","nickname","addrole","removerole","deafen","undeafen"):
                if v.id in (actor.id,guild.me.id,guild.owner_id) or (actor.id!=guild.owner_id and v.top_role>=actor.top_role):
                    raise Refused("لا يمكن تنفيذ الإجراء على هذا العضو")
        elif p.type.name=="integer": v=int(v)
        elif p.type.name=="boolean": v=v=="1"
        elif p.type.name=="attachment": v=Upload(v)
        kwargs[p.name]=v
    if a.get("_upload"):
        if "channel" in kwargs:
            kwargs["channel"]=image_target(kwargs["channel"],a)
        else:
            i.channel=image_target(channel,a)
    if name=="say":
        await channel.send(kwargs["message"],allowed_mentions=discord.AllowedMentions.none())
        return "تم إرسال الرسالة دون تنبيهات"
    await cmd.callback(i,**kwargs)
    return out.result()
