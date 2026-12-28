"""ONIX guild store. All amounts are server points in the existing SQLite database."""
import asyncio
import io
import logging
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from urllib.parse import urlsplit

import discord

LOG = logging.getLogger(__name__)
KINDS = {"item": "منتج عادي", "role": "رتبة دائمة", "timed": "رتبة مؤقتة", "service": "خدمة من الإدارة"}
STATES = {"pending": "بانتظار الإدارة", "delivering": "جارٍ التسليم", "done": "تم التسليم",
          "refunded": "أُعيد الرصيد", "expired": "انتهت المدة"}
PAGE = 8


class StoreError(Exception):
    pass


def number(value, limit, minimum=0):
    if not str(value).strip().isdecimal() or not minimum <= int(value) <= limit:
        raise StoreError(f"أدخل عدداً صحيحاً من {minimum} إلى {limit}.")
    return int(value)


def validate_image(url):
    if not url:
        return
    try:
        parts = urlsplit(url)
        if (parts.scheme in ("https", "http") and parts.hostname and not parts.username
                and len(url) <= 1500 and not any(x.isspace() for x in url)):
            return
    except ValueError:
        pass
    raise StoreError("استخدم رابط صورة مباشر يبدأ بـ https://")


async def image_bytes(upload, guild):
    if upload.size > min(guild.filesize_limit, 8 * 1024 * 1024):
        raise StoreError("حجم الصورة يتجاوز 8 ميغابايت أو حد السيرفر.")
    data = await upload.read()
    for ext, prefix in (("png", b"\x89PNG\r\n\x1a\n"), ("jpg", b"\xff\xd8\xff"),
                        ("gif", b"GIF87a"), ("gif", b"GIF89a"), ("webp", b"RIFF")):
        if data.startswith(prefix) and (ext != "webp" or data[8:12] == b"WEBP"):
            return ext, data
    raise StoreError("اختر صورة PNG أو JPG أو GIF أو WebP.")


class Store:
    def __init__(self, connect, config, safe_role, can_manage):
        self.connect, self.safe_role, self.can_manage = connect, safe_role, can_manage
        self.task = None
        self.inflight = set()
        self.role_claims = set()
        with self.write() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS store_products(
                id INTEGER PRIMARY KEY AUTOINCREMENT, guild INTEGER NOT NULL, item TEXT NOT NULL,
                title TEXT NOT NULL, description TEXT DEFAULT '', category TEXT DEFAULT 'عام',
                kind TEXT DEFAULT 'item', role INTEGER, hours INTEGER DEFAULT 24, stock INTEGER,
                cap INTEGER, url TEXT DEFAULT '', revision INTEGER DEFAULT 1, UNIQUE(guild,item))""")
            c.execute("""CREATE TABLE IF NOT EXISTS store_images(
                product INTEGER PRIMARY KEY, ext TEXT NOT NULL, data BLOB NOT NULL)""")
            c.execute("""CREATE TABLE IF NOT EXISTS store_orders(
                id INTEGER PRIMARY KEY AUTOINCREMENT, token TEXT UNIQUE, guild INTEGER, buyer INTEGER,
                product INTEGER, item TEXT, title TEXT, price INTEGER, kind TEXT, role INTEGER,
                state TEXT, created INTEGER, expires INTEGER, reviewer INTEGER)""")
            c.execute("CREATE INDEX IF NOT EXISTS store_queue ON store_orders(guild,state,expires)")
            c.execute("CREATE INDEX IF NOT EXISTS store_buyer ON store_orders(guild,buyer,id)")
            old = c.execute("""SELECT s.* FROM shop s LEFT JOIN store_products p
                ON p.guild=s.guild_id AND p.item=s.item WHERE p.id IS NULL""").fetchall()
            for row in old:
                role = config(row["guild_id"]).get("rewards", {}).get(row["item"])
                c.execute("INSERT INTO store_products(guild,item,title,kind,role) VALUES(?,?,?,?,?)",
                          (row["guild_id"], row["item"], row["item"], "role" if role else "item", role))

    @contextmanager
    def write(self):
        with closing(self.connect()) as c, c:
            c.execute("BEGIN IMMEDIATE")
            yield c

    def rows(self, sql, *args):
        with closing(self.connect()) as c:
            return [dict(row) for row in c.execute(sql, args)]

    def balance(self, gid, uid):
        rows = self.rows("SELECT balance FROM economy WHERE guild_id=? AND user_id=?", gid, uid)
        return rows[0]["balance"] if rows else 0

    def products(self, gid):
        return self.rows("""SELECT p.*,s.price FROM store_products p
            JOIN shop s ON p.guild=s.guild_id AND p.item=s.item WHERE p.guild=?
            ORDER BY s.price,p.id""", gid)

    def get(self, gid, pid):
        rows = self.rows("""SELECT p.*,s.price FROM store_products p
            JOIN shop s ON p.guild=s.guild_id AND p.item=s.item WHERE p.guild=? AND p.id=?""",gid,pid)
        if not rows:
            raise StoreError("المنتج لم يعد موجوداً. افتح المتجر من جديد.")
        return rows[0]

    def save(self, gid, draft, picture=None):
        title = draft["title"].strip()
        if not 1 <= len(title) <= 100 or draft["kind"] not in KINDS:
            raise StoreError("اكتب اسماً للمنتج بحد أقصى 100 حرف.")
        category = draft.get("category","").strip() or "عام"
        if len(category)>45 or len(draft.get("description",""))>1000:
            raise StoreError("اختصر اسم التصنيف أو وصف المنتج.")
        price = number(draft["price"],10**12)
        stock = None if draft.get("stock") is None else number(draft["stock"],10**9)
        cap = None if draft.get("cap") is None else number(draft["cap"],10**9,1)
        kind = draft["kind"]
        role = draft.get("role") if kind in ("role","timed") else None
        if kind in ("role","timed") and not role:
            raise StoreError("اختر رتبة للمنتج.")
        hours = number(draft.get("hours",24),87600,1)
        url = draft.get("url","")
        validate_image(url)
        pid = draft.get("id")
        with self.write() as c:
            if c.execute("SELECT id FROM store_products WHERE guild=? AND title=? AND id<>?",
                         (gid,title,pid or -1)).fetchone():
                raise StoreError("الاسم مستخدم. اختر اسماً آخر.")
            if not pid:
                # A stable key keeps old receipts and limits intact across renames.
                item = title
                if c.execute("""SELECT 1 FROM inventory WHERE guild_id=? AND item=?
                        UNION SELECT 1 FROM shop WHERE guild_id=? AND item=?""",(gid,item,gid,item)).fetchone():
                    item = "product-"+uuid.uuid4().hex
                pid = c.execute("INSERT INTO store_products(guild,item,title) VALUES(?,?,?)",
                                (gid,item,title)).lastrowid
                c.execute("INSERT INTO shop(guild_id,item,price) VALUES(?,?,?)",(gid,item,price))
            else:
                current = c.execute("SELECT * FROM store_products WHERE guild=? AND id=?", (gid,pid)).fetchone()
                if not current or current["revision"]!=draft["revision"]:
                    raise StoreError("تغيّر المنتج أو مخزونه. أعد فتحه قبل التعديل.")
                c.execute("UPDATE shop SET price=? WHERE guild_id=? AND item=?",(price,gid,current["item"]))
            c.execute("""UPDATE store_products SET title=?,description=?,category=?,kind=?,role=?,
                       hours=?,stock=?,cap=?,url=?,revision=revision+1 WHERE id=? AND guild=?""",
                      (title,draft.get("description",""),category,kind,role,hours,stock,cap,url,pid,gid))
            if picture is not None or url:
                c.execute("DELETE FROM store_images WHERE product=?",(pid,))
            if picture:
                c.execute("INSERT INTO store_images VALUES(?,?,?)",(pid,*picture))
        return pid

    def delete(self,gid,pid,revision):
        with self.write() as c:
            row = c.execute("SELECT item FROM store_products WHERE guild=? AND id=? AND revision=?",
                            (gid,pid,revision)).fetchone()
            if not row:
                raise StoreError("تغيّر المنتج. افتح القائمة مجدداً.")
            if c.execute("SELECT 1 FROM store_orders WHERE product=? AND state IN ('pending','delivering')",(pid,)).fetchone():
                raise StoreError("أنه الطلبات المعلّقة على هذا المنتج أولاً.")
            c.execute("DELETE FROM store_images WHERE product=?",(pid,))
            c.execute("DELETE FROM shop WHERE guild_id=? AND item=?",(gid,row["item"]))
            c.execute("DELETE FROM store_products WHERE id=?",(pid,))

    def reserve(self, p, uid, token):
        gid, pid, price = p["guild"], p["id"], p["price"]
        now = int(time.time())
        with self.write() as c:
            if c.execute("SELECT 1 FROM store_orders WHERE token=?",(token,)).fetchone():
                raise StoreError("تمت معالجة هذا الطلب مسبقاً. راجع مشترياتك.")
            row = c.execute("""SELECT p.*,s.price FROM store_products p JOIN shop s
                ON p.guild=s.guild_id AND p.item=s.item WHERE p.guild=? AND p.id=?""",(gid,pid)).fetchone()
            if not row or row["revision"]!=p["revision"] or row["price"]!=price:
                raise StoreError("تغيّر السعر أو المخزون. أعد اختيار المنتج قبل التأكيد.")
            if price < 0 or row["stock"] == 0:
                raise StoreError("المنتج غير متاح.")
            owned = c.execute("SELECT amount FROM inventory WHERE guild_id=? AND user_id=? AND item=?",
                              (gid,uid,row["item"])).fetchone()
            if row["cap"] and owned and owned["amount"]>=row["cap"]:
                raise StoreError("وصلت لحد الشراء لهذا المنتج.")
            if row["role"] and c.execute("""SELECT 1 FROM store_orders WHERE guild=? AND buyer=? AND role=?
                    AND (state='delivering' OR (kind='timed' AND state='done'))""",(gid,uid,row["role"])).fetchone():
                raise StoreError("لديك طلب أو اشتراك نشط لهذه الرتبة.")
            c.execute("INSERT OR IGNORE INTO economy(guild_id,user_id,balance,last_daily) VALUES(?,?,0,0)",(gid,uid))
            if not c.execute("UPDATE economy SET balance=balance-? WHERE guild_id=? AND user_id=? AND balance>=?",
                             (price,gid,uid,price)).rowcount:
                raise StoreError("رصيدك غير كافٍ.")
            if row["stock"] is not None:
                c.execute("UPDATE store_products SET stock=stock-1,revision=revision+1 WHERE id=?",(pid,))
            c.execute("""INSERT INTO inventory(guild_id,user_id,item,amount) VALUES(?,?,?,1)
                ON CONFLICT(guild_id,user_id,item) DO UPDATE SET amount=amount+1""",(gid,uid,row["item"]))
            state = {"item":"done","service":"pending"}.get(row["kind"],"delivering")
            expires = now+row["hours"]*3600 if row["kind"]=="timed" else None
            oid = c.execute("""INSERT INTO store_orders(token,guild,buyer,product,item,title,price,
                kind,role,state,created,expires) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (token,gid,uid,pid,row["item"],row["title"],price,row["kind"],row["role"],state,now,expires)).lastrowid
            self.audit(c,gid,uid,uid,"شراء",f"#{oid} • {row['title']} • {price}")
            return oid

    @staticmethod
    def audit(c,gid,uid,actor,action,reason):
        c.execute("""INSERT INTO moderation_history(guild_id,user_id,moderator_id,action,reason,created_at)
                     VALUES(?,?,?,?,?,?)""",(gid,uid,actor,action,reason,int(time.time())))

    def settle(self,gid,oid,old,new,actor=None):
        if (old,new) not in {("pending","done"),("pending","refunded"),("delivering","done"),
                              ("delivering","refunded"),("done","expired")}:
            raise StoreError("حالة غير صالحة.")
        with self.write() as c:
            row=c.execute("SELECT * FROM store_orders WHERE guild=? AND id=? AND state=?",(gid,oid,old)).fetchone()
            if not row:
                raise StoreError("تمت معالجة الطلب مسبقاً.")
            if new=="refunded":
                c.execute("UPDATE economy SET balance=balance+? WHERE guild_id=? AND user_id=?",
                          (row["price"],gid,row["buyer"]))
                c.execute("UPDATE inventory SET amount=MAX(0,amount-1) WHERE guild_id=? AND user_id=? AND item=?",
                          (gid,row["buyer"],row["item"]))
                c.execute("""UPDATE store_products SET stock=stock+1,revision=revision+1
                           WHERE id=? AND stock IS NOT NULL""",(row["product"],))
            c.execute("UPDATE store_orders SET state=?,reviewer=? WHERE id=?",(new,actor,oid))
            self.audit(c,gid,row["buyer"],actor or row["buyer"],"استرداد" if new=="refunded" else "تسليم",
                       f"#{oid} • {row['title']} • {STATES[new]}")

    async def purchase(self,i,p,token):
        if i.guild.id != p["guild"]:
            raise StoreError("المنتج من سيرفر مختلف.")
        key = (i.guild.id, i.user.id, p.get("role"))
        if p.get("role") and key in self.role_claims:
            raise StoreError("يجري تسليم هذه الرتبة بالفعل.")
        if p.get("role"):
            self.role_claims.add(key)
        try:
            return await self._checkout(i,p,token)
        finally:
            self.role_claims.discard(key)

    async def _checkout(self,i,p,token):
        role = None
        if p["kind"] in ("role","timed"):
            role = i.guild.get_role(p["role"])
            if not role or not self.safe_role(role):
                raise StoreError("الرتبة غير متاحة للتسليم.")
            if role in i.user.roles:
                raise StoreError("تملك هذه الرتبة بالفعل.")
            if self.rows("""SELECT 1 FROM store_orders WHERE guild=? AND buyer=? AND role=?
                         AND state='done' LIMIT 1""",i.guild.id,i.user.id,role.id):
                member = await i.guild.fetch_member(i.user.id)
                if role in member.roles:
                    raise StoreError("تملك هذه الرتبة بالفعل.")
        oid=self.reserve(p,i.user.id,token)
        if role:
            self.inflight.add(oid)
            try:
                try:
                    await i.user.add_roles(role,reason=f"ONIX Store #{oid}")
                except discord.HTTPException:
                    self.settle(i.guild.id,oid,"delivering","refunded")
                    raise StoreError("تعذر تسليم الرتبة. أعدنا الرصيد والكمية.")
                self.settle(i.guild.id,oid,"delivering","done")
            finally:
                self.inflight.discard(oid)
        return oid

    async def reconcile(self,bot):
        rows=self.rows("""SELECT * FROM store_orders WHERE state='delivering'
                    OR (state='done' AND kind='timed' AND expires<=?)""",int(time.time()))
        for r in rows:
            if r["id"] in self.inflight:
                continue
            g=bot.get_guild(r["guild"])
            if not g or g.unavailable:
                continue
            try:
                role=g.get_role(r["role"])
                try:
                    member=await g.fetch_member(r["buyer"]) if role else None
                except discord.NotFound:
                    member=None
                has_role=bool(member and role in member.roles)
                if r["state"]=="delivering":
                    self.settle(g.id,r["id"],"delivering","done" if has_role else "refunded")
                else:
                    if has_role:
                        await member.remove_roles(role,reason=f"ONIX Store expiry #{r['id']}")
                    self.settle(g.id,r["id"],"done","expired")
            except (discord.HTTPException,StoreError):
                LOG.exception("Store reconciliation will retry order %s",r["id"])

    def install(self,bot):
        async def watch():
            while not bot.is_closed():
                await bot.wait_until_ready()
                try:
                    await self.reconcile(bot)
                except sqlite3.Error:
                    LOG.exception("Store recovery failed")
                await asyncio.sleep(60)

        @bot.listen("on_ready")
        async def store_ready():
            if self.task is None or self.task.done():
                self.task=asyncio.create_task(watch())



async def notice(i, text):
    send = i.followup.send if i.response.is_done() else i.response.send_message
    await send(text, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


def quantity(value):
    return "بلا حد" if value is None else str(value)


class Screen(discord.ui.View):
    def __init__(self,store,i,admin=False,upload=None):
        super().__init__(timeout=600)
        self.store,self.uid,self.gid=store,i.user.id,i.guild.id
        self.admin,self.upload=admin,upload

    async def interaction_check(self,i):
        if (i.guild and i.guild.id==self.gid and i.user.id==self.uid
                and (not self.admin or i.user.guild_permissions.administrator)):
            return True
        await notice(i,"ليس لديك صلاحية استخدام هذه اللوحة.")
        return False

    async def on_error(self,i,error,item):
        if isinstance(error,StoreError):
            return await notice(i,str(error))
        LOG.exception("Store control failed",exc_info=error)
        await notice(i,"تعذر تنفيذ الطلب. راجع مشترياتك قبل إعادة المحاولة.")

    def btn(self,label,callback,row=3,style=discord.ButtonStyle.secondary,disabled=False):
        b=discord.ui.Button(label=label,style=style,row=row,disabled=disabled)
        b.callback=callback
        self.add_item(b)

    def options(self,label,entries,callback,row=0):
        s=discord.ui.Select(placeholder=label,row=row,options=[
            discord.SelectOption(label=str(title)[:100],value=str(value),description=str(desc)[:100] or None)
            for title,value,desc in entries])
        async def selected(i):
            await callback(i,s.values[0])
        s.callback=selected
        self.add_item(s)

    def page(self, rows, requested, callback, card):
        pages=max(1,(len(rows)+PAGE-1)//PAGE)
        index=min(max(0,requested),pages-1)
        if pages>1:
            self.btn("السابق",lambda i: callback(i,index-1),2,disabled=index==0)
            self.btn("التالي",lambda i: callback(i,index+1),2,disabled=index==pages-1)
        card.set_footer(text=f"ONIX • صفحة {index+1} من {pages}")
        return rows[index*PAGE:(index+1)*PAGE]

    async def show(self,i,card,first=False,file=None):
        if first:
            await i.response.send_message(embed=card,view=self,ephemeral=True)
        else:
            kwargs=dict(embed=card,view=self,attachments=[file] if file else [])
            if i.response.is_done():
                await i.edit_original_response(**kwargs)
            else:
                await i.response.edit_message(**kwargs)

    def next(self,i):
        return Screen(self.store,i,self.admin,self.upload)

    async def catalog(self,i,page=0,category=None,first=False):
        products=self.store.products(self.gid)
        categories=sorted(set(p["category"] for p in products))
        if category not in categories:
            category=None
        items=[p for p in products if not category or p["category"]==category]
        available=sum(p["stock"]!=0 for p in items)
        if self.admin:
            count=self.store.rows("SELECT count(*) AS n FROM store_orders WHERE guild=? AND state='pending'",self.gid)[0]["n"]
            title="إدارة المتجر"
            text=f"{len(items)} منتج • {count} طلب خدمة بانتظار المراجعة\nاختر منتجاً لتعديله أو حذفه."
        else:
            title="ONIX • المتجر"
            text=f"رصيدك **{self.store.balance(self.gid,self.uid):,}** عملة • **{available}** منتج متاح"
        if category:
            text+=f"\nالتصنيف • {category}"
        card=discord.Embed(title=title,description=text,color=0x5355D9)
        rows=self.page(items,page,lambda a,n:self.next(a).catalog(a,n,category),card)
        if rows:
            for p in rows:
                status="نفدت الكمية" if p["stock"]==0 else f"{p['price']:,} عملة"
                card.add_field(name=p["title"][:100], value=f"{KINDS[p['kind']]} • {status} • {p['category']}",inline=False)
            async def select(a,value):
                await self.next(a).detail(a,int(value),page,category)
            self.options("اختر المنتج",[(p["title"],p["id"],f"{p['price']:,} • {p['category']}") for p in rows],select)
        else:
            card.description+="\nالمتجر فارغ حالياً."
        if len(categories)>1:
            self.btn("التصنيفات",lambda a:self.next(a).categories(a))
        if category:
            self.btn("كل المنتجات",lambda a:self.next(a).catalog(a))
        if self.admin:
            async def create(a):
                editor=Editor(self.store,a,self.upload)
                await a.response.send_modal(EditForm(editor,False))
            self.btn("إضافة منتج",create,4,discord.ButtonStyle.success)
            self.btn("طلبات الخدمات",lambda a:self.next(a).orders(a),4)
        else:
            self.btn("مشترياتي",lambda a:self.next(a).inventory(a),4,discord.ButtonStyle.primary)
        await self.show(i,card,first)

    async def categories(self,i,page=0):
        cats=sorted(set(p["category"] for p in self.store.products(self.gid)))
        card=discord.Embed(title="تصنيفات المتجر",color=0x5355D9)
        rows=self.page(cats,page,lambda a,n:self.next(a).categories(a,n),card)
        if rows:
            self.options("اختر تصنيفاً",[(c,c,"") for c in rows],lambda a,v:self.next(a).catalog(a,0,v))
        self.btn("كل المنتجات",lambda a:self.next(a).catalog(a))
        await self.show(i,card)

    async def detail(self,i,pid,page=0,category=None,confirm=False,expected=None):
        p=self.store.get(self.gid,pid)
        if expected is not None and expected!=p["revision"]:
            raise StoreError("تغيّر المنتج. ارجع للمتجر واختره من جديد.")
        balance=self.store.balance(self.gid,self.uid)
        left=balance-p["price"]
        card=discord.Embed(title=("تأكيد شراء • " if confirm else "")+p["title"][:100],
                           description=p["description"] or KINDS[p["kind"]],color=0x5355D9)
        kind=KINDS[p["kind"]]
        if p["role"]:
            kind+=f" • <@&{p['role']}>"
        if p["kind"]=="timed":
            kind+=f" • {p['hours']} ساعة"
        card.add_field(name="التسليم",value=kind,inline=False)
        card.add_field(name="السعر",value=f"{p['price']:,} عملة")
        card.add_field(name="المتبقي بالمخزون",value=quantity(p["stock"]))
        card.add_field(name="حد الشراء لكل عضو",value=quantity(p["cap"]))
        owned=self.store.rows("SELECT amount FROM inventory WHERE guild_id=? AND user_id=? AND item=?",
                              self.gid,self.uid,p["item"])
        reached=bool(p["cap"] and owned and owned[0]["amount"]>=p["cap"])
        owned_role=bool(p["role"] and i.guild.get_role(p["role"]) in i.user.roles)
        if p["cap"] and not self.admin:
            card.add_field(name="المتاح لك",value=str(max(0,p["cap"]-(owned[0]["amount"] if owned else 0))))
        if p["kind"]=="service":
            card.add_field(name="طلب خدمة",value="يُخصم السعر عند التأكيد ويُرسل الطلب إلى قائمة الإدارة. يمكنك متابعة الحالة من مشترياتي.",inline=False)
        if not self.admin:
            card.add_field(name="رصيدك",value=f"{balance:,}")
            card.add_field(name="بعد الشراء",value=f"{left:,}" if left>=0 else f"ينقصك {-left:,}")
        file=None
        if p["url"]:
            card.set_image(url=p["url"])
        else:
            photos=self.store.rows("SELECT ext,data FROM store_images WHERE product=?",pid)
            if photos:
                filename="product."+photos[0]["ext"]
                file=discord.File(io.BytesIO(photos[0]["data"]),filename=filename)
                card.set_image(url="attachment://"+filename)
        back=lambda a:self.next(a).catalog(a,page,category)
        if self.admin:
            async def edit(a):
                await Editor(self.store,a,self.upload,p).render(a)
            async def remove(a):
                view=self.next(a)
                async def yes(b):
                    self.store.delete(self.gid,pid,p["revision"])
                    await self.next(b).catalog(b)
                view.btn("تأكيد الحذف",yes,style=discord.ButtonStyle.danger)
                view.btn("إلغاء",back)
                await view.show(a,discord.Embed(title="حذف المنتج؟",description=p["title"][:100]))
            self.btn("تعديل",edit,style=discord.ButtonStyle.primary)
            self.btn("حذف",remove,style=discord.ButtonStyle.danger)
        elif confirm:
            token=uuid.uuid4().hex
            async def checkout(a):
                await a.response.defer()
                try:
                    oid=await self.store.purchase(a,p,token)
                except StoreError as exc:
                    return await notice(a,str(exc))
                receipt=self.next(a)
                receipt.btn("مشترياتي",lambda b:self.next(b).inventory(b))
                receipt.btn("المتجر",back)
                title="تم إرسال طلب الخدمة" if p["kind"]=="service" else "تم الشراء"
                await receipt.show(a,discord.Embed(title=title, color=0x169B77,
                    description=f"طلب #{oid} • {p['title']}\nالسعر {p['price']:,} • رصيدك الآن {self.store.balance(self.gid,self.uid):,}"))
            self.btn("تأكيد الشراء",checkout,style=discord.ButtonStyle.success)
        else:
            reason=("نفدت الكمية" if p["stock"]==0 else "تملك الرتبة" if owned_role else
                    "بلغت الحد" if reached else "رصيد غير كافٍ" if left<0 else "")
            can=not reason
            self.btn(reason or "شراء",
                     lambda a:self.next(a).detail(a,pid,page,category,True,p["revision"]),
                     style=discord.ButtonStyle.success,disabled=not can)
        self.btn("إلغاء" if confirm else "رجوع",back)
        await self.show(i,card,file=file)

    async def inventory(self,i,page=0,first=False):
        rows=self.store.rows("""SELECT v.amount,COALESCE(p.title,
             (SELECT o.title FROM store_orders o WHERE o.guild=v.guild_id AND o.buyer=v.user_id
             AND o.item=v.item ORDER BY o.id DESC LIMIT 1),v.item) AS title
             FROM inventory v LEFT JOIN store_products p ON p.guild=v.guild_id AND p.item=v.item
             WHERE v.guild_id=? AND v.user_id=? AND amount>0 ORDER BY title""",self.gid,self.uid)
        card=discord.Embed(title="مشترياتي • الكميات المشتراة",color=0x5355D9)
        current=self.page(rows,page,lambda a,n:self.next(a).inventory(a,n),card)
        card.description="\n".join(f"{r['title'][:100]} × {r['amount']}" for r in current) or "لا توجد مشتريات."
        self.btn("سجل الطلبات",lambda a:self.next(a).orders(a))
        self.btn("المتجر",lambda a:self.next(a).catalog(a))
        await self.show(i,card,first)

    async def orders(self,i,page=0):
        if self.admin:
            rows=self.store.rows("SELECT * FROM store_orders WHERE guild=? AND state='pending' ORDER BY id",self.gid)
        else:
            rows=self.store.rows("SELECT * FROM store_orders WHERE guild=? AND buyer=? ORDER BY id DESC",self.gid,self.uid)
        card=discord.Embed(title="طلبات الخدمات" if self.admin else "سجل الطلبات",color=0x5355D9)
        current=self.page(rows,page,lambda a,n:self.next(a).orders(a,n),card)
        if not current:
            card.description="لا توجد طلبات هنا."
        for r in current:
            who=f"<@{r['buyer']}> • " if self.admin else ""
            expiry=f" • تنتهي <t:{r['expires']}:R>" if r["expires"] and r["state"]=="done" else ""
            card.add_field(name=f"#{r['id']} • {r['title'][:100]}",
                value=f"{who}{r['price']:,} عملة • {STATES[r['state']]} • <t:{r['created']}:d>{expiry}",inline=False)
        if self.admin and current:
            async def review(a,key):
                order=next(r for r in current if r["id"]==int(key))
                view=self.next(a)
                async def settle(b,new):
                    self.store.settle(self.gid,order["id"],"pending",new,self.uid)
                    await self.next(b).orders(b,page)
                view.btn("تأكيد إنجاز الخدمة",lambda b:settle(b,"done"),style=discord.ButtonStyle.success)
                view.btn("رفض وردّ الرصيد",lambda b:settle(b,"refunded"),style=discord.ButtonStyle.danger)
                view.btn("رجوع",lambda b:self.next(b).orders(b,page))
                await view.show(a,discord.Embed(title=f"طلب #{key} • {order['title'][:100]}",
                    description=f"<@{order['buyer']}> • {order['price']:,} عملة\nأكّد فقط بعد تسليم الخدمة."))
            self.options("اختر طلباً للمراجعة",[(f"#{r['id']} • {r['title']}",r["id"],"") for r in current],review)
        self.btn("رجوع",lambda a:self.next(a).catalog(a) if self.admin else self.next(a).inventory(a))
        await self.show(i,card)



class EditForm(discord.ui.Modal):
    def __init__(self,editor,details):
        super().__init__(title="تفاصيل العرض" if details else "بيانات المنتج",timeout=600)
        self.editor,self.details=editor,details
        self.fields={}
        d=editor.draft
        specs=[("category","التصنيف",45),("url","رابط صورة مباشر، اختياري",1500),
               ("hours","مدة الرتبة المؤقتة بالساعات",5)] if details else [
               ("title","اسم المنتج",100),("price","السعر بعملات البوت",13),
               ("description","وصف المنتج",1000),("stock","الكمية المتبقية، فارغ لغير محدود",10),
               ("cap","الحد لكل عضو، فارغ لغير محدود",10)]
        for key,label,size in specs:
            value=d.get(key)
            field=discord.ui.TextInput(label=label,default=str(value)[:size] if value is not None else None,
                required=key in ("title","price"),max_length=size,
                style=discord.TextStyle.paragraph if key=="description" else discord.TextStyle.short)
            self.fields[key]=field
            self.add_item(field)

    async def on_submit(self,i):
        if not await self.editor.interaction_check(i):
            return
        values={key:x.value.strip() for key,x in self.fields.items()}
        try:
            if self.details:
                validate_image(values["url"])
                values["hours"]=number(values["hours"] or 24,87600,1)
                values["category"]=values["category"] or "عام"
                if values["url"]:
                    self.editor.picture=False
            else:
                values["price"]=number(values["price"],10**12)
                for key in ("stock","cap"):
                    values[key]=number(values[key],10**9,int(key=="cap")) if values[key] else None
                if not values["title"]:
                    raise StoreError("اكتب اسماً للمنتج.")
        except StoreError as exc:
            return await notice(i,str(exc))
        self.editor.draft.update(values)
        await self.editor.render(i)

    async def on_error(self,i,error):
        await self.editor.on_error(i,error,None)


class Editor(Screen):
    def __init__(self,store,i,upload,product=None):
        super().__init__(store,i,True,upload)
        self.draft=dict(product) if product else dict(kind="item",category="عام",hours=24,url="")
        self.picture=None
        self.existing=bool(product and store.rows("SELECT ext FROM store_images WHERE product=?",product["id"]))
        self.saved=False

    async def render(self,i):
        self.clear_items()
        d=self.draft
        card=discord.Embed(title="تعديل المنتج" if d.get("id") else "منتج جديد",color=0x5355D9,
            description=f"**{d['title']}** • {d['price']:,} عملة\n{d.get('description','')}")
        card.add_field(name="التصنيف",value=d["category"])
        card.add_field(name="المخزون",value=quantity(d["stock"]))
        card.add_field(name="الحد للعضو",value=quantity(d["cap"]))
        kind=KINDS[d["kind"]]
        if d["kind"] in ("role","timed"):
            kind+=f" • <@&{d['role']}>" if d.get("role") else " • اختر رتبة"
            if d["kind"]=="timed":
                kind+=f" • {d['hours']} ساعة"
        card.add_field(name="طريقة التسليم",value=kind,inline=False)
        photo="رابط" if d.get("url") else ("ملف" if self.picture or self.existing and self.picture is None else "بدون صورة")
        card.add_field(name="الصورة",value=photo,inline=False)
        card.set_footer(text="للرفع من الجهاز أرفق image عند فتح /economy ثم اختر استخدام المرفق.")
        async def change(a,value):
            d["kind"]=value
            if value not in ("role","timed"):
                d["role"]=None
            await self.render(a)
        self.options("طريقة التسليم",[(v,k,"") for k,v in KINDS.items()],change)
        if d["kind"] in ("role","timed"):
            select=discord.ui.RoleSelect(placeholder="اختر الرتبة",row=1)
            async def assign(a):
                role=select.values[0]
                if not self.store.safe_role(role) or not self.store.can_manage(a,role):
                    raise StoreError("اختر رتبة عادية أدنى من رتبتك ورتبة البوت.")
                d["role"]=role.id
                await self.render(a)
            select.callback=assign
            self.add_item(select)
        async def attach(a):
            await a.response.defer()
            self.picture=await image_bytes(self.upload,a.guild)
            d["url"]=""
            await self.render(a)
        async def remove(a):
            self.picture=False
            d["url"]=""
            await self.render(a)
        self.btn("الاسم والسعر والكمية",lambda a:a.response.send_modal(EditForm(self,False)),2)
        self.btn("التصنيف والرابط والمدة",lambda a:a.response.send_modal(EditForm(self,True)),2)
        if self.upload:
            self.btn("استخدام المرفق",attach)
        if photo!="بدون صورة":
            self.btn("إزالة الصورة",remove)
        self.btn("حفظ المنتج",self.save_product,4,discord.ButtonStyle.success)
        self.btn("إلغاء",lambda a:self.next(a).catalog(a),4)
        await self.show(i,card)

    async def save_product(self,i):
        if self.saved:
            return await notice(i,"تم حفظ المنتج مسبقاً.")
        if self.draft["kind"] in ("role","timed"):
            role=i.guild.get_role(self.draft.get("role"))
            if not role or not self.store.safe_role(role) or not self.store.can_manage(i,role):
                raise StoreError("اختر رتبة متاحة للتوزيع.")
        pid=self.store.save(self.gid,self.draft,self.picture)
        self.saved=True
        await self.next(i).detail(i,pid)

