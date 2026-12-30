"""ONIX private dashboard. Retains the permission checks of each original command."""
import logging
import re
import discord
from discord import app_commands

LOG = logging.getLogger(__name__)
SECTIONS = {
    "mod": ("الإشراف والعقوبات", "warn warnings remove-warning clearwarns history timeout unmute kick ban nickname move deafen undeafen evidence-time evidence-warn evidence-ban evidence-kick"),
    "application-panel": ("التقديمات", "application-panel application-add-type application-remove-type application-set-questions application-set-role application-description application-list applications-open review-team"),
    "protection": ("الحماية", "automod anti-links anti-invite badword-add badword-list filter-config exceptions set-mod-role"),
    "logs": ("السجلات والدلائل", "logs-setup extra-logs evidence-setup set-logs remove-logs ticket-log"),
    "welcome": ("الترحيب والعداد", "set-welcome welcome-style welcome-test welcome-remove member-count-setup member-count-remove autorole"),
    "verification": ("التحقق", "verification-setup gate verification-panel verification-question-add verification-question-list verification-question-remove verify-preview"),
    "roles": ("الرتب", "addrole removerole createrole roleall rolelist autorole reaction-role set-mod-role"),
    "channel": ("إدارة الرومات", "lock unlock hide unhide slowmode clear channelinfo"),
    "autoreply": ("الردود التلقائية", "autoreply-add autoreply-remove replies reply-scope"),
    "economy": ("الاقتصاد والمتجر", "shop-manage daily-amount set-balance transactions shop inventory balance pay daily"),
    "publish": ("الإعلانات والبانلات", "dm announce say embed rules panel general-panel reset-panels suggestion-setup poll giveaway giveaway-reroll"),
    "tickets": ("التذاكر", "ticket-panel ticket-log"),
    "info": ("المعلومات والأعضاء", "stats serverinfo botinfo channelinfo ping uptime avatar userinfo afk afk-list afk-status afk-remove suggest"),
}
FAST = set("ban kick timeout unmute warn clear warnings afk suggest poll ping avatar userinfo serverinfo stats balance pay shop daily inventory giveaway".split())
ALIASES = {"logs-setup":"تعديل سجلات الرسائل والأعضاء والإدارة والأوامر","set-logs":"سجل الدخول والخروج والحظر الإضافي",
           "remove-logs":"إيقاف السجل الإضافي","autoreply-add":"إضافة أو تعديل رد",
           "application-set-role":"رتبة القبول الاحتياطية","application-panel":"نشر بانل التقديم","welcome-test":"معاينة الترحيب هنا",
           "automod":"حماية السبام والتكرار","verification-setup":"إعداد رتب وروم التحقق","verification-panel":"إعادة نشر بانل التحقق",
           "reset-panels":"إزالة أزرار رسالة واحدة للبوت","ticket-panel":"إدارة بانلات التذاكر","ticket-log":"سجلات التذاكر"}
LABELS = dict(pair.split("=",1) for pair in (
    "member=العضو|role=الرتبة|channel=الروم|reason=السبب|amount=العدد أو المبلغ|duration=المدة مثل 30m أو 2h|name=الاسم|"
    "title=العنوان|description=الوصف|message=الرسالة|text=النص|image=رابط الصورة|color=اللون HEX|word=الكلمة|"
    "show_count=إظهار العدد|show_user=منشن العضو|question=السؤال|answer=الإجابة|question_type=نوع السؤال|options=خيارات يفصل بينها الرمز \\u007c|"
    "message_logs=سجل الرسائل|member_logs=سجل الأعضاء|moderation_logs=سجل الإدارة|command_logs=سجل الأوامر|results_channel=روم النتائج|"
    "verified_role=رتبة الموثق|unverified_role=رتبة غير الموثق|trigger=الكلمة المحفزة|response=الرد|status=الحالة|enabled=تفعيل|"
    "app_type=نوع التقديم|number=الرقم|buttons=عدد الأزرار|button_name=اسم الزر|button_emoji=رمز الزر|button_description=نص الزر|"
    "seconds=عدد الثواني|prize=الجائزة|winners=عدد الفائزين|message_id=الرسالة|item=المنتج|price=السعر|suggestion=الاقتراح|"
    "repeat=عدد التكرارات|limit=حد الرسائل|window=المدة بالثواني|minutes=دقائق العقوبة|massmention=منع منشن الجميع|mention=منع منشن 5 أعضاء|"
    "avatar=إظهار صورة العضو|escalate=زيادة العقوبة تدريجياً|image_url=رابط الصورة|support_role=رتبة الدعم|category=القسم|name_format=صيغة الاسم"
).split("|"))
LABELS["upload"]="ملف صورة من الجهاز"
LABELS.update({f"q{k}": f"السؤال {k}" for k in range(1,6)})
LABELS["options"]="الخيارات مفصولة بعلامة |"
LABELS.update(ticket_id="معرّف نوع التذكرة مثل ticket_1", hours="عدد ساعات الخمول", mode="وضع التذكرة",
              level="الأولوية", note="الملاحظة", suggestion="نص الاقتراح")
CONFIRM=set("ban kick roleall clear clearwarns remove-warning set-balance gate reset-panels verification-setup application-remove-type verification-question-remove welcome-remove member-count-remove remove-logs giveaway-reroll".split())


async def report_error(i, error):
    err = getattr(error, "original", error)
    if isinstance(err, app_commands.CheckFailure):
        msg = "صلاحياتك لا تسمح بهذا الإجراء."
    elif isinstance(err, discord.Forbidden):
        msg = "راجع صلاحيات البوت في الروم وترتيب رتبته."
    elif isinstance(err, discord.NotFound):
        msg = "تعذّر العثور على الروم أو الرسالة أو العضو. أعد الاختيار."
    elif isinstance(err, discord.HTTPException):
        msg = "تعذر تنفيذ الطلب في ديسكورد. راجع طول النص والرابط والإيموجي والصلاحيات."
    elif isinstance(err, (ValueError, OverflowError)):
        msg = "راجع القيم المدخلة وصيغة الأرقام والمدة."
    else:
        msg = "تعذر إكمال العملية. راجع سجل البوت قبل المحاولة مجدداً."
    LOG.error("ONIX interaction failed: %s",type(err).__name__,exc_info=(type(err),err,err.__traceback__))
    try:
        send = i.followup.send if i.response.is_done() else i.response.send_message
        await send(msg, ephemeral=True)
    except discord.HTTPException:
        LOG.warning("Interaction expired")


async def allowed(i, cmd):
    if not i.guild or not isinstance(i.user, discord.Member):
        return False
    if cmd.name in ("ticket-panel","ticket-log") and not i.user.guild_permissions.administrator:
        return False
    try:
        return await cmd._check_can_run(i)
    except app_commands.CheckFailure:
        return False


def display(value):
    if isinstance(value, app_commands.Choice):
        return value.name
    if isinstance(value, bool):
        return "مفعّل" if value else "متوقف"
    return str(getattr(value,"mention",value))[:85]


EVIDENCE = {"evidence-time":"تايم", "evidence-warn":"تحذير", "evidence-ban":"باند", "evidence-kick":"طرد"}

class EvidenceForm(discord.ui.Modal):
    def __init__(self, i, cmd, image=None, guard=None, member=None, duration=None):
        super().__init__(title="حفظ دليل • " + EVIDENCE[cmd.name], timeout=600)
        self.owner, self.guild_id = i.user.id, i.guild.id
        self.cmd, self.image, self.guard, self.member = cmd, image, guard, member
        def add(text, item):
            self.add_item(discord.ui.Label(text=text, component=item))
            return item
        if not member:
            self.target = add("العضو", discord.ui.UserSelect(placeholder="اختر صاحب المخالفة"))
        self.reason = add("سبب المخالفة", discord.ui.TextInput(style=discord.TextStyle.paragraph,max_length=1000))
        self.duration = None
        if cmd.name=="evidence-time":
            self.duration = add("مدة التايم", discord.ui.TextInput(required=False, max_length=80, default=duration,placeholder="مثلاً ساعة"))
        self.upload = add("استبدال الصورة المرفقة" if image else "صورة الدليل من المعرض", discord.ui.FileUpload(required=False,min_values=0,max_values=1))
        self.link = add("أو رابط مباشر للصورة", discord.ui.TextInput(required=False,max_length=2048,placeholder="https://…"))

    async def on_submit(self, i):
        if (not i.guild or self.guild_id!=i.guild.id or self.owner!=i.user.id
                or not await allowed(i,self.cmd) or (self.guard and not self.guard(i))):
            return await i.response.send_message("تغيّرت الصلاحيات. أعد فتح الأمر.",ephemeral=True)
        member = self.member or next(iter(self.target.values), None)
        if not isinstance(member,discord.Member):
            return await i.response.send_message("اختر عضوًا من السيرفر.",ephemeral=True)
        args=dict(member=member,reason=self.reason.value.strip(),image=next(iter(self.upload.values),None),
                  image_url=self.link.value.strip() or None)
        if not args["reason"]:
            return await i.response.send_message("اكتب سبب المخالفة.",ephemeral=True)
        if not args["image"] and not args["image_url"]:
            args["image"]=self.image
        if self.duration:
            args["duration"]=self.duration.value.strip() or "غير محدد"
        await self.cmd.callback(i,**args)

    async def on_error(self,i,error):
        await report_error(i,error)

class Fields(discord.ui.Modal):
    def __init__(self, view, fields):
        super().__init__(title="إدخال البيانات", timeout=600)
        self.menu, self.fields, self.command = view, {}, view.cmd
        for p in fields:
            default = view.values.get(p.name, None if p.required else p.default)
            size = {"title":240,"name":100,"button_name":80,"button_emoji":60,"description":1500,
                    "image":1500,"reason":450,"trigger":100,"item":100,"question":256,
                    "color":10,"duration":50,"options":480}.get(p.name,45 if p.name in ("q1","q2","q3","q4","q5") else 1400)
            field = discord.ui.TextInput(label=LABELS.get(p.name,p.name)[:45],required=p.required,
                   max_length=size, default=None if default is None else str(default)[:size],
                   style=discord.TextStyle.paragraph if p.name in ("message","text","description","response","reason") else discord.TextStyle.short)
            self.fields[p.name]=(p,field)
            self.add_item(field)

    async def on_submit(self, i):
        if not await self.menu.interaction_check(i):
            return
        if self.command is not self.menu.cmd or self.menu.confirm or self.menu.is_finished():
            return await i.response.send_message("تغيّر الاختيار. افتح النموذج من جديد.",ephemeral=True)
        values = {}
        for name,(p,field) in self.fields.items():
            value = field.value.strip()
            if p.required and not value:
                return await i.response.send_message("أكمل الحقول المطلوبة.",ephemeral=True)
            if value and p.type.name=="integer":
                if not re.fullmatch(r"-?\d{1,15}",value):
                    return await i.response.send_message("أدخل عدداً صحيحاً.",ephemeral=True)
                value = int(value)
                if (p.min_value is not None and value < p.min_value) or (p.max_value is not None and value > p.max_value):
                    return await i.response.send_message("الرقم خارج المجال المسموح.",ephemeral=True)
            if name=="image" and value and not re.fullmatch(r"https?://\S+",value):
                return await i.response.send_message("اختر رابط صورة مباشر.",ephemeral=True)
            values[name] = value if field.value.strip() else p.default
        self.menu.values.update(values)
        await self.menu.draw(i)

    async def on_error(self,i,error):
        await report_error(i,error)


class Menu(discord.ui.View):
    def __init__(self, i, registry, section=None, image=None, help_only=False):
        super().__init__(timeout=600)
        self.origin = i
        self.uid, self.gid = i.user.id, i.guild.id
        self.reg, self.section, self.image = registry, section, image
        self.cmd = None
        self.help_only = help_only
        self.values = {}
        self.busy = False
        self.confirm = False
        self.page = 0

    async def interaction_check(self,i):
        if i.guild and i.guild.id==self.gid and i.user.id==self.uid and not self.busy:
            return True
        await i.response.send_message("اللوحة مخصصة لمن فتحها أو قيد التنفيذ.",ephemeral=True)
        return False

    async def on_error(self,i,error,item):
        await report_error(i,error)

    def button(self,label,callback,style=discord.ButtonStyle.secondary,disabled=False):
        b=discord.ui.Button(label=label,style=style,disabled=disabled,row=4)
        b.callback=callback
        self.add_item(b)

    def select(self, text, options, callback, row=0):
        s=discord.ui.Select(placeholder=text[:100],options=options,row=row)
        async def submit(i):
            await callback(i,s.values[0])
        s.callback=submit
        self.add_item(s)

    async def draw(self,i,first=False):
        self.clear_items()
        title="ONIX • "+("دليل الأوامر" if self.help_only else "لوحة التحكم")
        e=discord.Embed(title=title,color=discord.Color.blurple())
        if self.section is None and self.cmd is None:
            options=[]
            for key,(label,_) in SECTIONS.items():
                if key=="tickets" or await self.reg.available(i,key):
                    options.append(discord.SelectOption(label=label,value=key))
            if i.user.guild_permissions.administrator:
                options.append(discord.SelectOption(label="فحص إعدادات البوت",value="check"))
            e.description="اختر القسم المطلوب. تظهر لك الوظائف المتاحة لصلاحياتك فقط."
            if self.help_only:
                quick=[f"/{c.name}" for c in self.reg.bot.tree.get_commands() if c.name in FAST and await allowed(i,c)]
                e.add_field(name="اختصارات",value=" • ".join(quick) or "—",inline=False)
            self.select("اختر القسم",options,self.section_selected)
        elif self.section=="check":
            e.title="فحص إعدادات ONIX"
            e.description=self.reg.health(i) if i.user.guild_permissions.administrator else "للإدارة فقط."
            self.button("رجوع",self.back)
        elif not self.cmd:
            commands=await self.reg.available(i,self.section)
            e.title=SECTIONS[self.section][0]
            e.description=self.reg.summary(i,self.section)
            if commands:
                opts=[discord.SelectOption(label=ALIASES.get(c.name,c.description)[:100],value=c.name,
                                          description=("/"+c.name if c.name in FAST else c.name)) for c in commands]
                self.select("اختر الوظيفة",opts,self.action_selected)
            else:
                e.description="لا تملك صلاحية استخدام وظائف هذا القسم."
            if self.section in ("logs","mod"):
                e.description="لحفظ دليل اختر نوع المخالفة، ثم اختر العضو وأرفق الصورة. حفظ الدليل لا ينفّذ العقوبة."
                if self.section=="logs":
                    e.description+="\nلتحديد الروم الخاص استخدم /evidence-setup."
                    for name,label in EVIDENCE.items():
                        if await allowed(i,self.reg.actions[name]):
                            async def save(it,n=name):
                                await self.action_selected(it,n)
                            self.button("دليل "+label,save,discord.ButtonStyle.primary)
            if self.section=="mod":
                directory=self.reg.bot.tree.get_command("shortcuts")
                if directory:
                    self.button("دليل الاختصارات",directory.callback,discord.ButtonStyle.primary)
            if self.section=="tickets":
                e.description="استخدم أوامر التذاكر داخل روم التذكرة حسب صلاحياتك."
                for group in ("ticket","ticket-admin"):
                    if group=="ticket-admin" and not i.user.guild_permissions.administrator:
                        continue
                    e.add_field(name="/"+group,value=" • ".join(c.name for c in self.reg.bot.tree.get_command(group).commands),inline=False)
            self.button("رجوع",self.back)
        else:
            await self.form(i,e)
        if first:
            await i.response.send_message(embed=e,view=self,ephemeral=True)
        else:
            await i.response.edit_message(embed=e,view=self)

    async def section_selected(self,i,key):
        self.section=key
        await self.draw(i)

    async def action_selected(self,i,name):
        cmd=self.reg.actions[name]
        if not await allowed(i,cmd):
            return await i.response.send_message("لا تملك الصلاحية.",ephemeral=True)
        if name in EVIDENCE:
            return await i.response.send_modal(EvidenceForm(i,cmd,self.image))
        if name in ("shop-manage","shop","inventory"):
            return await cmd.callback(i,**({"image":self.image} if name=="shop-manage" else {}))
        if name in ("ticket-panel","ticket-log"):
            return await cmd.callback(i,**({"image":self.image} if name=="ticket-panel" else {}))
        self.cmd=cmd
        self.values={}
        self.page=0
        self.confirm=False
        if name=="welcome-style" and self.image:
            self.values["upload"]=self.image
        elif self.image and any(p.name=="image" for p in cmd.parameters):
            self.values["image"]=self.image if any(p.type.name=="attachment" for p in cmd.parameters) else self.image.url
        await self.draw(i)

    async def back(self,i):
        if self.confirm:
            self.confirm=False
        elif self.cmd:
            self.cmd=None
            self.values={}
            self.page=0
        else:
            self.section=None
        await self.draw(i)

    def parts(self):
        menus,fields=[],[]
        for p in self.cmd.parameters:
            if p.type.name=="attachment":
                continue
            if (p.choices or p.type.name in ("channel","role","user","boolean") or p.name in ("app_type","message_id")
                    or (self.cmd.name=="application-remove-type" and p.name=="name")):
                menus.append(p)
            else:
                fields.append(p)
        return menus,fields

    async def form(self,i,e):
        cmd=self.cmd
        e.title=ALIASES.get(cmd.name,cmd.description)
        menus,fields=self.parts()
        missing=[p for p in cmd.parameters if p.required and p.name not in self.values]
        e.description="راجع اختيارك ثم اضغط تنفيذ." if not missing else "أكمل الخيارات المطلوبة المميزة بنجمة."
        if cmd.name=="reset-panels":
            e.description="تُزال أزرار رسالة واحدة فقط من هذا الروم. لن تُحذف الرسالة."
        if self.confirm:
            e.description="تأكد من البيانات ثم اضغط تأكيد للتنفيذ."
        if cmd.name=="set-welcome":
            e.description+="\nيمكنك استخدام {user} و {username} و {server} و {count}."
        if cmd.name=="remove-warning":
            e.description+="\nالرقم 1 هو أحدث تحذير. راجع السجل قبل التأكيد."
        for p in cmd.parameters:
            value=self.values.get(p.name,None if p.required else p.default)
            e.add_field(name=LABELS.get(p.name,p.name)+(" *" if p.required else ""),
                        value=display(value) if value is not None else "—",inline=True)
        if not self.confirm:
            for n,p in enumerate(menus[self.page*4:self.page*4+4]):
                await self.param_menu(i,p,n)
            for start in range(0,len(fields),5):
                async def edit(it, batch=fields[start:start+5]):
                    await it.response.send_modal(Fields(self,batch))
                self.button("إدخال البيانات" if start==0 else "تكملة البيانات",edit,discord.ButtonStyle.primary)
            if len(menus)>4:
                async def next_page(it):
                    self.page=1-self.page
                    await self.draw(it)
                self.button("خيارات أخرى",next_page)
        self.button("رجوع",self.back)
        self.button("تأكيد" if self.confirm else "تنفيذ",self.execute,
                    discord.ButtonStyle.danger if self.confirm else discord.ButtonStyle.success,bool(missing))

    async def param_menu(self,i,p,row):
        text=LABELS.get(p.name,p.name)+(" *" if p.required else "")
        if p.choices:
            opts=[(c.name, c if p.name in ("buttons","question_type","level","mode") else c.value) for c in p.choices]
        elif p.type.name=="boolean":
            opts=[("نعم",True),("لا",False)]
        elif p.name=="message_id":
            opts=await self.reg.messages(i,self.cmd.name)
        elif p.type.name=="string":
            data=self.reg.types.get(str(self.gid),[])
            names=list(data) if isinstance(data,dict) else [x["name"] for x in data]
            opts=[(x,x) for x in names]
        else:
            kw={"placeholder":text,"row":row}
            if p.type.name=="role":
                sel=discord.ui.RoleSelect(**kw)
            elif p.type.name=="user":
                sel=discord.ui.UserSelect(**kw)
            else:
                sel=discord.ui.ChannelSelect(channel_types=p.channel_types,**kw)
            async def accept(it):
                target=sel.values[0]
                if p.type.name=="channel":
                    target=it.guild.get_channel(target.id)
                elif p.type.name=="user" and not isinstance(target,discord.Member):
                    target=it.guild.get_member(target.id)
                if not target:
                    return await it.response.send_message("لم أجد هذا الخيار في السيرفر.",ephemeral=True)
                self.values[p.name]=target
                await self.draw(it)
            sel.callback=accept
            self.add_item(sel)
            return
        if not opts:
            self.add_item(discord.ui.Select(placeholder="لا توجد خيارات متاحة هنا",disabled=True,
                          options=[discord.SelectOption(label="فارغ")],row=row))
            return
        async def accept_choice(it,key):
            self.values[p.name]=opts[int(key)][1]
            await self.draw(it)
        self.select(text,[discord.SelectOption(label=str(title)[:100],value=str(k)) for k,(title,_) in enumerate(opts[:25])],accept_choice,row)

    async def execute(self,i):
        cmd=self.cmd
        if not cmd or not await allowed(i,cmd):
            return await i.response.send_message("راجع صلاحياتك وأعد فتح اللوحة.",ephemeral=True)
        if any(p.required and p.name not in self.values for p in cmd.parameters):
            return await i.response.send_message("أكمل الحقول المطلوبة.",ephemeral=True)
        if cmd.name in CONFIRM and not self.confirm:
            self.confirm=True
            return await self.draw(i)
        self.busy=True
        try:
            await cmd.callback(i,**self.values)
            self.confirm=False
            self.cmd=None
            self.values={}
            self.page=0
            if i.message:
                try:
                    self.clear_items()
                    options=await self.reg.available(i,self.section)
                    if options:
                        self.select("اختر وظيفة أخرى",[discord.SelectOption(label=ALIASES.get(c.name,c.description)[:100],value=c.name) for c in options],self.action_selected)
                    self.button("رجوع",self.back)
                    await self.origin.edit_original_response(embed=discord.Embed(title=SECTIONS[self.section][0],description="راجع رد البوت أو اختر وظيفة أخرى."),view=self)
                except discord.HTTPException:
                    pass
        finally:
            self.busy=False



class Registry:
    def __init__(self,bot,extra,cfg,types,setting,draws):
        self.draws = draws
        self.bot,self.cfg,self.types,self.setting=bot,cfg,types,setting
        self.actions={c.name:c for c in bot.tree.get_commands()}
        self.actions.update(extra)

    async def available(self,i,key):
        return [self.actions[n] for n in SECTIONS[key][1].split() if await allowed(i,self.actions[n])]

    def summary(self,i,key):
        data=self.cfg(i.guild.id)
        if key=="economy" and i.user.guild_permissions.administrator:
            return "اختر إدارة المنتجات وطلبات الخدمات. لرفع صورة منتج أرفق image عند فتح /economy."
        if key=="economy" and not i.user.guild_permissions.administrator:
            return "اختر المتجر، مشترياتك أو عمليات رصيدك."
        if key=="autoreply" and i.user.guild_permissions.administrator:
            return ("الردود مفعلة" if data.get("reply_enabled",True) else "الردود متوقفة") + " • استخدم الكلمة نفسها لتعديل الرد."
        if key=="protection":
            enabled="مفعلة" if self.setting(i.guild.id,"automod_enabled") else "متوقفة"
            return f"حماية السبام {enabled} • حد التكرار {data.get('repeat',3)} • مدة العقوبة {data.get('minutes',5)} دقيقة"
        if key=="logs":
            lines=["اترك الرومات التي لا تريد تغييرها فارغة. استخدم رومات خاصة بالإدارة."]
            if i.user.guild_permissions.administrator:
                for kind in ("message","member","mod","command"):
                    cid=self.setting(i.guild.id,f"log_{kind}_channel_id")
                    lines.append(LABELS[{"mod":"moderation"}.get(kind,kind)+"_logs"]+" • "+(f"<#{cid}>" if cid else "غير محدد"))
            return "\n".join(lines)
        if key=="tickets":
            return "إعدادات التذاكر ومجموعات الأوامر المتاحة."
        if key=="welcome":
            return "متغيرات الرسالة • {user} • {username} • {server} • {count}"
        if key=="mod":
            return "اختر الإجراء والعضو. لإرفاق دليل اختر image عند فتح اللوحة."
        if key=="application-panel":
            return "أنشئ نوعاً، اختر روم نتائج خاصاً، ثم انشر البانل وحدد رتبة المراجعين."
        if key=="verification":
            return "إعداد التحقق يضبط روم التحقق فقط. اختر الرومات المراد تقييدها بشكل منفصل."
        return "اختر إجراءً من القائمة. راجع البيانات قبل التنفيذ."

    def health(self,i):
        perms=i.guild.me.guild_permissions
        lines=["صلاحيات البوت العامة"]
        for key,label in (("manage_channels","إدارة الرومات"),("manage_roles","إدارة الرتب"),
                          ("manage_messages","إدارة الرسائل"),("moderate_members","التايم أوت"),
                          ("attach_files","الملفات"),("embed_links","الرسائل المضمنة"),("read_message_history","قراءة السجل")):
            lines.append(("✅ " if getattr(perms,key) else "❌ ")+label)
        for key,label in (("message","الرسائل"),("member","الأعضاء"),("mod","الإدارة"),("command","الأوامر")):
            channel=i.guild.get_channel(self.setting(i.guild.id,f"log_{key}_channel_id"))
            lines.append(f"سجل {label} • "+(channel.mention if channel else "غير محدد"))
        lines.append("قد تختلف صلاحيات كل روم عن الصلاحيات العامة.")
        return "\n".join(lines)

    async def messages(self,i,name):
        if name=="giveaway-reroll":
            return self.draws(i.guild.id)
        return [(f"{msg.id} • "+(msg.content or (msg.embeds[0].title if msg.embeds else None) or "بانل"),str(msg.id))
                async for msg in i.channel.history(limit=100) if msg.author==self.bot.user and msg.components][:25]


async def confirm_fast(i,bot,name,values):
    section="channel" if name=="clear" else "mod"
    menu=Menu(i,bot.onix_registry,section)
    menu.cmd=menu.reg.actions[name]
    menu.values=values
    menu.confirm=True
    await menu.draw(i,True)


def install(bot,extra,cfg,types,setting,draws):
    reg=Registry(bot,extra,cfg,types,setting,draws)
    retained=FAST|{"ticket","ticket-admin","ticket-panel","ticket-log"}
    covered={n for _,names in SECTIONS.values() for n in names.split()}
    missing=set(reg.actions)-retained-covered-{"help","mute"}
    if missing:
        raise RuntimeError(f"Unmapped commands: {missing}")
    for c in list(bot.tree.get_commands()):
        if c.name not in retained:
            bot.tree.remove_command(c.name)
        else:
            c.guild_only=True
    extra["inventory"].guild_only = True
    bot.tree.add_command(extra["inventory"])

    def entry(name,section,description):
        @app_commands.command(name=name,description=description)
        @app_commands.guild_only()
        @app_commands.describe(image="صورة اختيارية للمتجر أو الترحيب أو البانل أو الدليل")
        async def open_menu(interaction:discord.Interaction,image:discord.Attachment=None):
            if image and not (image.content_type or "").startswith("image/"):
                return await interaction.response.send_message("اختر ملف صورة.",ephemeral=True)
            await Menu(interaction,reg,section,image,help_only=name=="help").draw(interaction,True)
        bot.tree.add_command(open_menu)
    entry("dashboard",None,"لوحة تحكم ONIX")
    entry("help",None,"عرض الوظائف حسب صلاحياتك")
    for section,(label,_) in SECTIONS.items():
        if section not in ("tickets","info"):
            entry(section,section,label)
    bot.onix_registry=reg

