import tempfile
import runpy
import os
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
import discord
import onix_dashboard as ui


class Dashboard(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.base=Path.cwd()
        with patch.dict(os.environ,MEGA_DB_FILE=cls.tmp.name+"/test.db"):
            cls.modules=runpy.run_path("mega_bot_upgraded-1.py")
        cls.bot=cls.modules["bot"]
        cls.reg=cls.bot.onix_registry

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        os.chdir(self.tmp.name)
        self.addCleanup(os.chdir,self.base)
        i=self.i=MagicMock()
        i.guild.id=42
        i.user=MagicMock(spec=discord.Member,id=12)
        i.user.guild_permissions=i.permissions=discord.Permissions.all()
        i.user.roles=[]
        i.user.bot=False
        i.response=AsyncMock()
        i.response.is_done=MagicMock(return_value=False)
        i.followup=AsyncMock()
        i.edit_original_response=AsyncMock()
        i.channel.history=MagicMock()
        i.channel.history.return_value.__aiter__.return_value=[]
        i.guild.get_channel.return_value=None

    async def test_forms(self):
        i=self.i
        def validate(view):
            rows=view.to_components()
            self.assertLessEqual(len(rows),5)
            for row in rows:
                for c in row["components"]:
                    if "options" in c:
                        self.assertTrue(1<=len(c["options"])<=25)
        menu=ui.Menu(i,self.reg)
        await menu.draw(i,True)
        validate(menu)
        for key in ui.SECTIONS:
            menu=ui.Menu(i,self.reg,key)
            await menu.draw(i,True)
            validate(menu)
            for cmd in await self.reg.available(i,key):
                if cmd.name.startswith("ticket") or cmd.name in ("shop","inventory","shop-manage"):
                    continue
                with self.subTest(command=cmd.name):
                    await menu.action_selected(i,cmd.name)
                    if cmd.name in ui.EVIDENCE:
                        modal=i.response.send_modal.await_args.args[0]
                        self.assertLessEqual(len(modal.to_components()),5)
                        continue
                    validate(menu)
                    menus,fields=menu.parts()
                    if fields:
                        for n in range(0,len(fields),5):
                            ui.Fields(menu,fields[n:n+5]).to_components()
                    if len(menus)>4:
                        menu.page=1
                        await menu.draw(i)
                        validate(menu)

    async def test_access(self):
        i=self.i
        i.user.guild_permissions=i.permissions=discord.Permissions.none()
        self.assertFalse(await ui.allowed(i,self.reg.actions["warnings"]))
        self.assertFalse(await self.reg.available(i,"application-panel"))
        self.assertFalse(await self.modules["ApplicationControlView"](1,2).interaction_check(i))
        self.assertTrue(await ui.allowed(i,self.reg.actions["balance"]))
        menu=ui.Menu(i,self.reg,"mod")
        menu.cmd=self.reg.actions["ban"]
        await menu.execute(i)
        self.assertFalse(menu.confirm)

    async def test_logs(self):
        m=self.modules
        await m["mega_logs_setup"].callback(self.i,message_logs=None)
        m["mega_set_settings"](42,log_member_channel_id=13)
        ch=MagicMock(id=80)
        ch.permissions_for.return_value=discord.Permissions.none()
        await m["mega_logs_setup"].callback(self.i,message_logs=ch)
        self.assertEqual(m["mega_setting"](42,"log_member_channel_id"),13)
        self.assertEqual(m["mega_setting"](42,"log_message_channel_id"),80)

    async def test_filters(self):
        i=self.i
        msg=MagicMock(guild=i.guild,author=i.user,content="https://example.com")
        i.user.guild_permissions=discord.Permissions.none()
        i.user.timeout=AsyncMock()
        msg.delete=AsyncMock()
        msg.channel.send=AsyncMock()
        await self.modules["anti_links"].callback(i,True)
        await self.modules["automod"].callback(i,True)
        await self.modules["on_message"](msg)
        msg.delete.assert_awaited_once()
        i.user.timeout.assert_awaited_once()
        self.assertNotIn(self.modules["mega_message_listener"],self.bot.extra_events.get("on_message",[]))
        msg.content="sample"
        await self.modules["badword_add"].callback(i,"sample")
        self.assertTrue(await self.modules["anti_check"](msg))
        self.assertNotIn("sample",self.modules["filter_settings"](74)["words"])

    async def test_reset(self):
        i=self.i
        msg=MagicMock(id=55,guild=i.guild,author=self.bot.user,components=[1])
        msg.edit=AsyncMock()
        i.channel.fetch_message=AsyncMock(return_value=msg)
        await self.modules["reset_panels"].callback(i,"55")
        msg.edit.assert_awaited_once_with(view=None)
        i.channel.history.assert_not_called()

    async def test_access_restore(self):
        i=self.i
        i.channel=MagicMock(spec=discord.TextChannel,id=22)
        ov=discord.PermissionOverwrite(view_channel=False)
        i.channel.overwrites_for.return_value=ov
        await self.modules["lock"].callback(i)
        self.assertFalse(ov.send_messages)
        self.assertFalse(ov.view_channel)
        await self.modules["unlock"].callback(i)
        self.assertIsNone(ov.send_messages)
        self.assertFalse(ov.view_channel)

    async def test_inventory(self):
        i=self.i
        await self.modules["set_balance"].callback(i,i.user,100)
        store=self.modules["store"]
        pid=store.save(42,dict(title="tea",price=25,kind="item"))
        await store.purchase(i,store.get(42,pid),"tea-1")
        await self.modules["inventory"].callback(i)
        self.assertIn("tea × 1",i.response.send_message.await_args.kwargs["embed"].description)
        self.assertEqual(self.modules["economy_row"](42,12)["balance"],75)


    async def test_confirmation(self):
        i=self.i
        i.type=discord.InteractionType.application_command
        i.channel.purge=AsyncMock(return_value=[1,2])
        await self.reg.actions["clear"].callback(i,2)
        i.channel.purge.assert_not_awaited()
        menu=i.response.send_message.await_args.kwargs["view"]
        self.assertTrue(menu.confirm)
        i.type=discord.InteractionType.component
        await menu.execute(i)
        i.channel.purge.assert_awaited_once_with(limit=2)
        self.assertIsNone(menu.cmd)

    async def test_reply_via_form(self):
        i=self.i
        menu=ui.Menu(i,self.reg,"autoreply")
        await menu.action_selected(i,"autoreply-add")
        form=ui.Fields(menu,menu.parts()[1])
        form.fields["trigger"][1]._value="faq"
        form.fields["response"][1]._value="help"
        await form.on_submit(i)
        await menu.execute(i)
        await self.modules["replies"].callback(i)
        self.assertIn("faq",i.response.send_message.await_args.args[0])

    async def test_review_and_restart(self):
        i=self.i
        m=self.modules
        m["applications_data"]["42"]=[dict(user_id=500,id=111,status="pending",message_id=888,type="support")]
        with patch.object(self.bot,"add_view") as add, patch.object(self.bot.tree,"sync",new=AsyncMock()), patch.object(self.bot,"giveaway_task",MagicMock(done=lambda:False),create=True):
            await self.bot.setup_hook()
        self.assertTrue(any(x.kwargs.get("message_id")==888 and x.args[0].accept_btn.custom_id=="app_accept:111:500" for x in add.call_args_list))
        view=m["ApplicationControlView"](500,111)
        i.message.embeds=[]
        i.guild.get_member.return_value=None
        self.assertTrue(await view.interaction_check(i))
        await view.reject_btn.callback(i)
        self.assertEqual(m["applications_data"]["42"][0]["status"],"rejected")
        i.followup.send.assert_awaited_once()

    async def test_welcome(self):
        i=self.i
        i.user.guild=i.guild
        i.user.name="Ita"
        i.guild.name="ONIX"
        i.guild.member_count=101
        i.guild.filesize_limit=100000
        await self.modules["set_welcome"].callback(i,self.channel_for_welcome(),"Hello {count}","no","yes")
        upload=MagicMock(content_type="image/png",size=5,read=AsyncMock(return_value=b"image"))
        await self.modules["welcome_style"].callback(i,True,upload=upload)
        data=self.modules["welcome_config"]["42"]
        payload=self.modules["welcome_payload"](data,i.user)
        self.assertEqual(payload["embed"].description,"Hello 101")
        self.assertEqual(payload["embed"].image.url,"attachment://welcome.png")
        payload["file"].close()

    def channel_for_welcome(self):
        return MagicMock(id=18,mention="<#18>")

    async def test_role_refund(self):
        i=self.i
        m=self.modules
        await m["set_balance"].callback(i,i.user,100)
        store=m["store"]
        pid=store.save(42,dict(title="badge",price=50,kind="role",role=44,stock=1))
        i.guild.get_role.return_value=MagicMock(id=44)
        i.user.add_roles=AsyncMock(side_effect=discord.Forbidden(MagicMock(status=403),"Denied"))
        from onix_store import StoreError
        with patch.object(store,"safe_role",return_value=True),self.assertRaises(StoreError):
            await store.purchase(i,store.get(42,pid),"badge-1")
        self.assertEqual(store.get(42,pid)["stock"],1)
        self.assertEqual(m["economy_row"](42,12)["balance"],100)
        i.user.add_roles.assert_awaited_once()

    async def test_panel_autocomplete(self):
        import onix_tickets as tickets
        with patch.object(tickets,"_stores",{42:{"tickets":{"ticket_1":{"name":"الدعم"}}}}):
            options=await tickets.type_suggestions(self.i,"دعم")
            self.assertEqual(options[0].value,"ticket_1")
            self.i.user.guild_permissions=discord.Permissions.none()
            self.assertFalse(await tickets.type_suggestions(self.i,"دعم"))

    async def test_health(self):
        i=self.i
        with patch.object(self.bot,"is_ready",return_value=False):
            self.assertEqual(self.modules["app"].test_client().get("/").status_code,200)
            self.assertEqual(self.modules["app"].test_client().get("/health").status_code,503)
        menu=ui.Menu(i,self.reg,"check")
        await menu.draw(i,True)
        self.assertIn("صلاحيات", i.response.send_message.await_args.kwargs["embed"].description)


    async def test_evidence_from_gallery(self):
        i=self.i
        ch=MagicMock(id=22)
        ch.permissions_for.return_value.view_channel=False
        ch.send=AsyncMock()
        i.guild.get_channel.return_value=ch
        self.modules["mega_set_settings"](42,evidence_channel_id=22)
        menu=ui.Menu(i,self.reg,"logs")
        await menu.draw(i,True)
        self.assertEqual(len(menu.to_components()[-1]["components"]),5)
        await menu.action_selected(i,"evidence-ban")
        form=i.response.send_modal.await_args.args[0]
        member=MagicMock(spec=discord.Member,id=55)
        member.display_avatar.url="https://example.com/a.jpg"
        form.target._values=[member]
        form.reason._value="دليل"
        i.guild.filesize_limit=100000
        form.upload._values=[MagicMock(size=123,content_type="image/png",to_file=AsyncMock())]
        await form.on_submit(i)
        self.assertEqual(ch.send.await_args.kwargs["embed"].image.url,"attachment://evidence.png")
        ch.permissions_for.return_value.view_channel=True
        await form.on_submit(i)
        self.assertEqual(ch.send.await_count,1)
