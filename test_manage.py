import os
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
import discord
import onix_tickets as tickets
from control_schema import validate_control


class Management(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cwd=Path.cwd()
        self.addCleanup(os.chdir,cwd)
        os.chdir(tmp.name)
        self.enterContext(patch.object(tickets,"_stores",{}))
        self.enterContext(patch.object(tickets,"_root",Path(tmp.name)/"tickets"))
        self.r=runpy.run_path(str(cwd/"mega_bot_upgraded-1.py"))
        self.ctl=self.r["shortcuts"].control
        self.g=MagicMock(id=42,member_count=10)
        g=self.g
        tickets.bind(g)
        g.me.id=11
        g.default_role.permissions.administrator=False
        role=MagicMock(id=2,managed=False)
        role.name="staff"
        role.is_default.return_value=False
        g.roles=[role]
        g.get_role.return_value=role
        self.ch=ch=MagicMock(spec=discord.TextChannel,id=1,type=discord.ChannelType.text)
        ch.send=AsyncMock(return_value=MagicMock(id=701))
        ch.permissions_for.side_effect=lambda m:discord.Permissions.none() if m==g.default_role else discord.Permissions.all()
        g.text_channels=[ch]
        g.get_channel.return_value=ch
        self.actor=MagicMock(spec=discord.Member,id=12,bot=False)
        self.actor.guild_permissions=discord.Permissions.all()
        g.fetch_member=AsyncMock(return_value=self.actor)
        self.seq=0

    async def execute(self,action,args,ok=True):
        self.seq+=1
        meta=self.ctl.describe(self.g)
        val={"action":action,"args":args}
        validate_control("manage",val,meta)
        job=dict(id=str(self.seq),actor="12",section="manage",before=meta["config"]["manage"],value=val)
        self.ctl.apply(self.g,job)
        await self.ctl.running["42"]
        receipt=self.ctl.receipts["42"]
        self.assertEqual(receipt["ok"],ok,receipt)
        return receipt["notice"]

    async def test_reply_and_scope(self):
        await self.execute("autoreply-add",dict(trigger="hello",response="hi"))
        self.assertIn("hi",await self.execute("replies",{}))
        await self.execute("autoreply-remove",dict(trigger="hello"))
        self.assertNotIn("hi",await self.execute("replies",{}))
        self.actor.guild_permissions=discord.Permissions.none()
        await self.execute("autoreply-add",dict(trigger="a",response="b"),False)
        with self.assertRaises(ValueError):
            validate_control("manage",dict(action="unknown",args={}),self.ctl.describe(self.g))

    async def test_product_and_publish(self):
        await self.execute("product",dict(title="Kit",price="250",kind="item",category="Shop"))
        self.assertEqual(self.r["store"].products(42)[0]["price"],250)
        await self.execute("announce",dict(title="Test",description="OK",channel="1"))
        self.assertEqual(self.ch.send.await_args.kwargs["embed"].title,"Test")
        await self.execute("ticketLogs",{"close":"1","open":"1"})
        self.assertEqual(tickets.db()["log_channels"]["close"],1)

    async def test_link_detach(self):
        defaults=self.ctl.describe(self.g)["actions"]["type"]["records"][""]
        await self.execute("type",dict(defaults,name="Support",staff_roles=["2"],max_tickets="2",blocked_roles=["2"]))
        self.assertTrue(tickets.opening_error(MagicMock(roles=self.g.roles),"ticket_1"))
        value=dict(key="",title="Support",description="Open",channel="1",types=["ticket_1"],newType="",role="",mode="remove",jpeg="",url="")
        await tickets.publish_web_panel(self.g,value,"first")
        self.ctl.cache.clear()
        msg=MagicMock(id=701,embeds=[self.ch.send.await_args.kwargs["embed"]])
        msg.edit=AsyncMock(return_value=msg)
        self.ch.fetch_message=AsyncMock(return_value=msg)
        value.update(key="panel_first",mode="keep",role="2",newType="Orders")
        validate_control("tickets",value,self.ctl.describe(self.g))
        await tickets.publish_web_panel(self.g,value,"second")
        self.assertEqual(tickets.db()["panels"]["panel_first"]["tickets"],["ticket_1","ticket_2"])
        value.update(types=["ticket_2"],newType="",role="")
        await tickets.publish_web_panel(self.g,value,"third")
        self.assertIn("ticket_1",tickets.db()["tickets"])
        self.assertEqual(tickets.db()["panels"]["panel_first"]["tickets"],["ticket_2"])
        self.ch.send.assert_awaited_once()

    async def test_real_command_forms(self):
        import base64,io
        from PIL import Image
        buf=io.BytesIO()
        Image.new("RGB",(64,64)).save(buf,"JPEG")
        raw=base64.b64encode(buf.getvalue()).decode()
        await self.execute("multi",dict(_room="1",title="Panel",description="Test",label1="Info",text1="Details",_upload=raw))
        self.assertEqual(self.ch.send.await_args.kwargs["embed"].image.url,"attachment://onix.jpg")
        await self.execute("application-panel",dict(channel="1",results_channel="1",title="Apply",description="Apply",_upload=raw))
        self.assertEqual(self.ch.send.await_args.kwargs["embed"].title,"Apply")
        self.assertIn("تم",await self.execute("filter-config",dict(massmention="1",mention="1",repeat="3",minutes="2",escalate="1")))
        self.assertEqual(self.r["filter_settings"](42)["minutes"],2)
        result=await self.execute("channelinfo",dict(_room="1"))
        self.assertIn("ID",result)

    async def test_general_settings_and_role_scope(self):
        role=self.g.roles[0]
        role.permissions=discord.Permissions.none()
        role.guild=self.g
        role.__lt__.return_value=True
        self.g.me.guild_permissions=discord.Permissions.all()
        prefs=dict(language="en",color="#ffbb22",people=["2"],bots=[])
        await self.execute("basics",prefs)
        self.assertEqual(self.r["general_settings"](42),prefs)
        self.assertEqual(self.r["general_settings"](43)["people"],[])
        member=MagicMock(guild=self.g,roles=[],bot=True,add_roles=AsyncMock())
        await self.r["assign_join_roles"](member)
        member.add_roles.assert_not_awaited()
        member.bot=False
        await self.r["assign_join_roles"](member)
        member.add_roles.assert_awaited_once()
        role.permissions.administrator=True
        self.ctl.cache.clear()
        await self.execute("basics",dict(prefs,bots=["2"]),False)
        await self.r["assign_join_roles"](member)
        member.add_roles.assert_awaited_once()
        self.assertEqual(self.r["general_settings"](42),prefs)

    async def test_community(self):
        import onix_community as c
        await self.execute("divider",dict(enabled="1"),False)
        await self.execute("divider",dict(enabled="1",room="1",line="━━"))
        await self.execute("react",dict(enabled="1",room="1",emoji="🔥"))
        await self.execute("levels",dict(enabled="1"))
        msg=MagicMock(guild=self.g,channel=self.ch,author=self.actor,add_reaction=AsyncMock())
        await c.message(self.r,msg)
        msg.add_reaction.assert_awaited_once_with("🔥")
        self.assertEqual(self.ch.send.await_args.args[0],"━━")
        self.g.get_member.return_value=None
        self.assertIn("10 نقطة",await self.execute("ranking",{}))
        self.assertIsNone(c.award(self.r["mega_db"],42,12,1))
        self.assertEqual(c.award(self.r["mega_db"],43,12,1),10)
        self.assertEqual(c.award(self.r["mega_db"],43,12,61),20)
        await self.execute("react",dict(enabled="0"))
        await c.message(self.r,msg)
        msg.add_reaction.assert_awaited_once()

    async def test_voice_lifecycle(self):
        import onix_community as c
        lobby=MagicMock(spec=discord.VoiceChannel,id=15)
        lobby.name="Join"
        lobby.permissions_for.return_value=discord.Permissions.all()
        self.g.voice_channels=[lobby]
        room=MagicMock(spec=discord.VoiceChannel,id=16,members=[self.actor],delete=AsyncMock())
        self.g.create_voice_channel=AsyncMock(return_value=room)
        self.g.get_channel.side_effect={15:lobby,16:room}.get
        self.actor.voice.channel=lobby
        self.actor.move_to=AsyncMock()
        await self.execute("rooms",dict(enabled="1",lobby="15"))
        await c.voice(self.r,self.g,self.actor,lobby)
        self.actor.move_to.assert_awaited_once_with(room)
        await c.cleanup(self.r["mega_db"],self.g)
        room.delete.assert_not_awaited()
        room.members=[]
        await c.voice(self.r,self.g,self.actor,None,room)
        room.delete.assert_awaited_once()
        lobby.delete.assert_not_called()
