"""Store integration and transaction tests. No Discord login."""
import asyncio
import os
import runpy
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord
from onix_store import Store, Screen, StoreError, Editor, image_bytes
import onix_dashboard


class Shop(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        with patch.dict(os.environ,MEGA_DB_FILE=cls.temp.name+"/demo.db"):
            cls.m=runpy.run_path("mega_bot_upgraded-1.py")
        cls.store=cls.m["store"]
        cls.counter=100

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        type(self).counter+=1
        self.gid=self.counter
        self.i=self.interaction()
        self.wallet(10,100)

    def interaction(self,uid=10,admin=True):
        i=MagicMock()
        i.guild.id=self.gid
        i.guild.unavailable=False
        i.guild.filesize_limit=1000000
        i.user=MagicMock(spec=discord.Member,id=uid)
        i.user.roles=[]
        i.user.guild_permissions=i.permissions=discord.Permissions.all() if admin else discord.Permissions.none()
        i.response=AsyncMock()
        i.response.is_done=MagicMock(return_value=False)
        i.followup=AsyncMock()
        i.edit_original_response=AsyncMock()
        return i

    def wallet(self,who,value):
        with self.store.write() as c:
            c.execute("INSERT OR REPLACE INTO economy VALUES(?,?,?,0)",(self.gid,who,value))

    def item(self,**kwargs):
        data={"title":"Tea","kind":"item","price":20}
        data.update(kwargs)
        return self.store.get(self.gid,self.store.save(self.gid,data))

    def view(self):
        return self.i.response.edit_message.await_args.kwargs["view"]

    async def click(self,view,label):
        await next(b for b in view.children if getattr(b,"label",None)==label).callback(self.i)

    async def choose(self,view,value):
        select=next(s for s in view.children if isinstance(s,discord.ui.Select))
        select._values=[str(value)]
        await select.callback(self.i)

    async def test_purchase_flow(self):
        p=self.item()
        self.assertIsNone(self.m["bot"].tree.get_command("buy"))
        await self.m["shop"].callback(self.i)
        kwargs=self.i.response.send_message.await_args.kwargs
        self.assertTrue(kwargs["ephemeral"])
        self.assertFalse(await kwargs["view"].interaction_check(self.interaction(11)))
        await self.choose(kwargs["view"],p["id"])
        detail=self.view()
        await self.click(detail,"شراء")
        confirm=self.view()
        self.assertEqual(self.store.balance(self.gid,10),100)
        await self.click(confirm,"إلغاء")
        self.assertEqual(self.store.balance(self.gid,10),100)
        await self.click(detail,"شراء")
        confirm=self.view()
        await self.click(confirm,"تأكيد الشراء")
        await self.click(confirm,"تأكيد الشراء")
        self.assertEqual(self.store.balance(self.gid,10),80)
        await self.click(self.view(),"مشترياتي")
        await self.click(self.view(),"سجل الطلبات")
        self.assertIn("تم التسليم",self.i.response.edit_message.await_args.kwargs["embed"].fields[0].value)

    async def test_stale_price(self):
        p=self.item()
        self.store.save(self.gid,dict(p,price=30))
        with self.assertRaises(StoreError):
            await self.store.purchase(self.i,p,"price")
        self.assertEqual(self.store.balance(self.gid,10),100)

    async def test_stock_race(self):
        p=self.item(stock=1)
        self.wallet(11,100)
        results=await asyncio.gather(self.store.purchase(self.i,p,"stock1"),
            self.store.purchase(self.interaction(11),p,"stock2"),return_exceptions=True)
        self.assertEqual(sum(isinstance(x,StoreError) for x in results),1)
        self.assertEqual(self.store.balance(self.gid,10)+self.store.balance(self.gid,11),180)
        self.assertEqual(self.store.get(self.gid,p["id"])["stock"],0)

    async def test_limits_and_balance(self):
        p=self.item(cap=1)
        await self.store.purchase(self.i,p,"cap1")
        with self.assertRaises(StoreError):
            await self.store.purchase(self.i,p,"cap2")
        with self.assertRaises(StoreError):
            await self.store.purchase(self.i,self.item(title="High",price=81),"expensive")
        self.assertEqual(self.store.balance(self.gid,10),80)
        with self.assertRaises(StoreError):
            self.store.get(self.gid+1,p["id"])

    async def test_service_refund(self):
        p=self.item(kind="service",stock=1,cap=1)
        oid=await self.store.purchase(self.i,p,"service")
        with self.assertRaises(StoreError):
            self.store.settle(self.gid+1,oid,"pending","refunded",88)
        await Screen(self.store,self.i,True).orders(self.i)
        await self.choose(self.view(),oid)
        await self.click(self.view(),"رفض وردّ الرصيد")
        with self.assertRaises(StoreError):
            self.store.settle(self.gid,oid,"pending","refunded",88)
        self.assertEqual(self.store.balance(self.gid,10),100)
        p=self.store.get(self.gid,p["id"])
        self.assertEqual(p["stock"],1)
        oid=await self.store.purchase(self.i,p,"service2")
        self.store.settle(self.gid,oid,"pending","done",88)
        self.assertEqual(self.store.balance(self.gid,10),80)

    async def test_legacy_and_rename(self):
        with self.store.write() as c:
            c.execute("INSERT INTO shop VALUES(?,?,?)",(self.gid,"legacy",5))
            c.execute("INSERT INTO inventory VALUES(?,?,?,?)",(self.gid,10,"legacy",2))
        for _ in range(2):
            new=Store(self.m["mega_db"],lambda gid:{"rewards":{"legacy":400}},None,None)
        self.assertEqual(len(new.products(self.gid)),1)
        p=new.products(self.gid)[0]
        self.assertEqual((p["role"],p["price"]),(400,5))
        new.save(self.gid,dict(p,title="New",cap=2))
        await Screen(new,self.i).inventory(self.i)
        self.assertIn("New × 2",self.i.response.edit_message.await_args.kwargs["embed"].description)

    async def test_role_expiry_after_restart(self):
        p=self.item(kind="timed",role=700,hours=1)
        role=self.i.guild.get_role.return_value
        role.id=700
        self.i.user.add_roles=AsyncMock()
        with patch.object(self.store,"safe_role",return_value=True):
            oid=await self.store.purchase(self.i,p,"timed")
        self.i.user.add_roles.assert_awaited_once()
        with self.store.write() as c:
            c.execute("UPDATE store_orders SET expires=? WHERE id=?",(int(time.time())-1,oid))
        new=Store(self.m["mega_db"],lambda gid:{},None,None)
        bot=MagicMock()
        bot.get_guild.return_value=self.i.guild
        self.i.guild.fetch_member=AsyncMock(return_value=self.i.user)
        self.i.user.roles=[role]
        self.i.user.remove_roles=AsyncMock()
        await new.reconcile(bot)
        await new.reconcile(bot)
        self.i.user.remove_roles.assert_awaited_once()
        self.assertEqual(new.rows("SELECT state FROM store_orders WHERE id=?",oid)[0]["state"],"expired")

    async def test_missing_role_and_owned(self):
        p=self.item(kind="role",role=700)
        self.i.guild.get_role.return_value=None
        with self.assertRaises(StoreError):
            await self.store.purchase(self.i,p,"missing")
        role=MagicMock()
        self.i.guild.get_role.return_value=role
        self.i.user.roles=[role]
        with patch.object(self.store,"safe_role",return_value=True),self.assertRaises(StoreError):
            await self.store.purchase(self.i,p,"owned")
        self.assertEqual(self.store.balance(self.gid,10),100)

    async def test_pages(self):
        for n in range(31):
            self.item(title=f"Product {n}",category=f"Group {n}")
        await Screen(self.store,self.i).catalog(self.i)
        await self.click(self.view(),"التالي")
        self.assertIn("2 من 4",self.i.response.edit_message.await_args.kwargs["embed"].footer.text)
        await self.click(self.view(),"التصنيفات")
        await self.choose(self.view(),"Group 10")
        self.assertEqual(len(self.view().children[0].options),1)

    async def test_admin_flow(self):
        menu=onix_dashboard.Menu(self.i,self.m["bot"].onix_registry,"economy")
        await menu.action_selected(self.i,"shop-manage")
        home=self.i.response.send_message.await_args.kwargs["view"]
        self.assertFalse(await home.interaction_check(self.interaction(admin=False)))
        await self.click(home,"إضافة منتج")
        form=self.i.response.send_modal.await_args.args[0]
        form.fields["title"]._value="Badge"
        form.fields["price"]._value="10"
        await form.on_submit(self.i)
        editor=self.view()
        self.assertIsInstance(editor,Editor)
        await self.choose(editor,"service")
        await self.click(editor,"حفظ المنتج")
        self.assertEqual(self.store.products(self.gid)[0]["kind"],"service")
        await self.click(self.view(),"حذف")
        await self.click(self.view(),"تأكيد الحذف")
        self.assertFalse(self.store.products(self.gid))

    async def test_photos_and_validation(self):
        upload=MagicMock(size=18,read=AsyncMock(return_value=b"\x89PNG\r\n\x1a\nmore"))
        picture=await image_bytes(upload,self.i.guild)
        p=self.item()
        self.store.save(self.gid,p,picture)
        await Screen(self.store,self.i).detail(self.i,p["id"])
        kw=self.i.response.edit_message.await_args.kwargs
        self.assertEqual(kw["embed"].image.url,"attachment://product.png")
        kw["attachments"][0].close()
        fresh=self.store.get(self.gid,p["id"])
        self.store.save(self.gid,dict(fresh,url="https://example.com/image.jpg"))
        await Screen(self.store,self.i).detail(self.i,p["id"])
        self.assertEqual(self.i.response.edit_message.await_args.kwargs["embed"].image.url,"https://example.com/image.jpg")
        with self.assertRaises(StoreError):
            self.item(title="Bad",url="file:///example")
        with self.assertRaises(StoreError):
            self.item(title="Negative",price=-1)


    async def test_unfinished_delivery_recovery(self):
        p=self.item(kind="role",role=16,stock=1)
        oid=self.store.reserve(p,10,"interrupted")
        new=Store(self.m["mega_db"],lambda gid:{},None,None)
        self.i.guild.get_role.return_value=None
        bot=MagicMock()
        bot.get_guild.return_value=self.i.guild
        await new.reconcile(bot)
        await new.reconcile(bot)
        self.assertEqual(new.balance(self.gid,10),100)
        self.assertEqual(new.get(self.gid,p["id"])["stock"],1)
        self.assertEqual(new.rows("SELECT state FROM store_orders WHERE id=?",oid)[0]["state"],"refunded")

    async def test_permanent_role_and_duplicate(self):
        p=self.item(kind="role",role=555)
        role=self.i.guild.get_role.return_value
        role.id=555
        self.i.user.add_roles=AsyncMock()
        self.i.guild.fetch_member=AsyncMock(return_value=MagicMock(roles=[role]))
        with patch.object(self.store,"safe_role",return_value=True):
            await self.store.purchase(self.i,p,"permanent1")
            with self.assertRaises(StoreError):
                await self.store.purchase(self.i,p,"permanent2")
        self.i.user.add_roles.assert_awaited_once()
        self.assertEqual(self.store.balance(self.gid,10),80)

    async def test_creation_and_oversell_after_edit(self):
        p=self.item(stock=2)
        await self.store.purchase(self.i,p,"rev")
        with self.assertRaises(StoreError):
            self.store.save(self.gid,dict(p,price=1))
        self.assertEqual(self.store.get(self.gid,p["id"])["stock"],1)
        for i in [self.i,self.interaction(admin=False)]:
            await self.m["manage_shop"].callback(i)
            kwargs=i.response.send_message.await_args.kwargs
            self.assertEqual("view" in kwargs,i.user.guild_permissions.administrator)

