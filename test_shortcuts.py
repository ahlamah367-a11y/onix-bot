import os
import runpy
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock, patch
import discord
from alias_rules import COMMANDS, validate
from onix_aliases import resolve, permitted, parse, launch, DIRECT

def rule(word):
    return dict(words=[word],enabled=True,delete=False,cooldown=0,allow_channels=[],deny_channels=[],allow_roles=[],deny_roles=[])

class TestShortcuts(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.old=Path.cwd()
        cls.tmp=tempfile.TemporaryDirectory()
        os.chdir(cls.tmp.name)
        cls.bot=runpy.run_path(str(Path(__file__).resolve().with_name("mega_bot_upgraded-1.py")))["bot"]
        from onix_aliases import Aliases
        cls.a=Aliases(cls.bot)

    @classmethod
    def tearDownClass(cls):
        os.chdir(cls.old)
        cls.tmp.cleanup()

    def setUp(self):
        self.m=m=MagicMock()
        m.guild.id=100
        self.a.bot=NS(guilds=[m.guild],tree=self.bot.tree,onix_registry=self.bot.onix_registry)
        m.guild.me.id=11
        m.guild.owner_id=22
        m.author=MagicMock(spec=discord.Member,id=22,roles=[NS(id=55)],bot=False)
        m.author.guild_permissions=discord.Permissions.all()
        m.guild.default_role=MagicMock()
        m.channel=MagicMock(spec=discord.TextChannel,id=3)
        m.channel.permissions_for.return_value=discord.Permissions.all()
        m.channel.overwrites_for.return_value=discord.PermissionOverwrite()
        m.channel.send=AsyncMock()
        m.channel.set_permissions=AsyncMock()
        m.attachments=[]
        m.webhook_id=None
        m.guild.get_member.return_value=MagicMock(spec=discord.Member,id=44)
        self.a.cooldowns={}
        self.a.update({"100":[1,{"lock":rule("قفل"),"warn":rule("تحذير")}]})

    def test_map(self):
        slash={c.qualified_name for c in self.bot.tree.walk_commands() if isinstance(c,discord.app_commands.Command)}
        self.assertEqual(len(slash),64)
        self.assertIn("shortcuts",slash)
        self.assertTrue((slash-{"shortcuts"})<=COMMANDS.keys())
        for name in COMMANDS:
            with self.subTest(name=name):
                self.assertIsInstance(resolve(self.bot,name),discord.app_commands.Command)
    def test_duplicate(self):
        with self.assertRaises(ValueError):
            validate({"lock":rule("LOCK"),"warn":rule("lock")})
        with self.assertRaises(ValueError):
            validate({"lock":rule("بدون مسافات")})
    def test_scopes(self):
        m=self.m
        for k,v in [("deny_channels",["3"]),("allow_channels",["4"]),("deny_roles",["55"]),("allow_roles",["56"]),("enabled",False)]:
            self.assertFalse(permitted("lock",dict(rule("قفل"),**{k:v}),m.author,m.channel))
    async def test_member_without_slash(self):
        m=self.m
        m.guild.owner_id=77
        member=discord.Permissions(view_channel=True,send_messages=True)
        m.author.guild_permissions=member
        m.channel.permissions_for.side_effect=lambda user: member if user is m.author else discord.Permissions.all()
        self.a.update({"100":[1,{"avatar":rule("افتار"),"balance":rule("رصيد")}]})
        m.author.display_avatar.url="https://example.com/avatar.png"
        m.guild.get_member.return_value.display_avatar.url="https://example.com/other.png"
        for text in ("افتار","افتار <@44>","رصيد"):
            m.content=text
            self.assertTrue(await self.a.handle(m))
            self.assertIn("embed",m.channel.send.await_args.kwargs)
        for name in ("ping","stats","shop","daily","help"):
            self.assertTrue(permitted(name,rule("كلمة"),m.author,m.channel))
        for name in ("ban","kick","warn","clear","lock","mod","ticket-admin auto-setup"):
            self.assertFalse(permitted(name,rule("كلمة"),m.author,m.channel))

    async def test_public_restrictions_and_bot_embed(self):
        m=self.m
        m.content="افتار"
        for k,v,expected in [("deny_channels",["3"],"الروم"),("allow_roles",["99"],"رتبك"),
                             ("deny_roles",["55"],"رتبك"),("allow_channels",["9"],"الروم")]:
            self.a.cooldowns={}
            self.a.update({"100":[1,{"avatar":dict(rule("افتار"),**{k:v})}]})
            await self.a.handle(m)
            self.assertIn(expected,m.channel.send.await_args.args[0])
            self.assertEqual(m.channel.send.await_args.kwargs["delete_after"],10)
        self.a.cooldowns={}
        self.a.update({"100":[2,{"avatar":rule("افتار")}]})
        m.channel.permissions_for.side_effect=lambda user: discord.Permissions(send_messages=True) if user is m.guild.me else discord.Permissions.all()
        await self.a.handle(m)
        self.assertIn("Embed Links",m.channel.send.await_args.args[0])

    async def test_word(self):
        m=self.m
        for m.content in ("قفل الشات","لا قفل","تحذير الكل","تحذير <@44>"):
            self.assertFalse(await self.a.handle(m))
        m.content="قفل"
        m.channel.permissions_for.return_value=discord.Permissions.text()
        self.assertTrue(await self.a.handle(m))
        m.channel.set_permissions.assert_not_awaited()
        self.assertIn("صلاحية",m.channel.send.await_args.args[0])
        m.channel.permissions_for.return_value=discord.Permissions.all()
        self.assertTrue(await self.a.handle(m))
        m.channel.set_permissions.assert_awaited_once()
        self.assertIn("تم قفل الشات",m.channel.send.await_args.args[0])
        self.assertIs(m.channel.send.await_args.kwargs["reference"],m.to_reference.return_value)
        self.a.update({"100":[2,{"unlock":rule("فتح")}]})
        self.assertFalse(await self.a.handle(m))
        m.content="فتح"
        self.assertTrue(await self.a.handle(m))
        self.assertEqual(2,m.channel.set_permissions.await_count)
        self.assertIn("تم فتح الشات",m.channel.send.await_args.args[0])
    async def test_warning(self):
        m=self.m
        m.content="تحذير <@44> سبام"
        self.assertEqual(parse(m,"warn","<@44> سبام")["reason"],"سبام")
        self.assertTrue(await self.a.handle(m))
        m.channel.send.assert_awaited_once()
    async def test_all_launchers(self):
        for name in COMMANDS:
            if name in DIRECT|{"ban","kick","clear"}:
                continue
            with self.subTest(name=name):
                cmd=resolve(self.bot,name)
                i=MagicMock()
                i.user=self.m.author
                i.guild=self.m.guild
                i.permissions=discord.Permissions.all()
                i.response.send_message=AsyncMock()
                i.response.send_modal=AsyncMock()
                with patch.object(cmd,"_callback",AsyncMock()) as cb:
                    await launch(self.a,i,name,'اختبار',self.m)
                    if name.startswith("menu:evidence-") and name!="menu:evidence-setup":
                        self.assertIs(i.response.send_modal.await_args.args[0].cmd,cmd)
                        continue
                    if not cb.called:
                        view=i.response.send_message.await_args.kwargs["view"]
                        self.assertIs(view.cmd,cmd)
                        card=i.response.send_message.await_args.kwargs["embed"]
                        self.assertNotEqual(card.title,"ONIX • لوحة التحكم")
                        self.assertTrue(any(getattr(child,"label",None)=="تنفيذ" for child in view.children))
                        self.assertLessEqual(len(view.children),25)
    async def test_direct_afk(self):
        m=self.m
        m.author.display_avatar.url="https://example.com/avatar.png"
        self.a.update({"100":[1,{"afk":rule("afk")}]})
        state=resolve(self.bot,"afk").callback.__globals__
        for content,reason in [("Afk","غير متوفر"),("AFK مشغول شوي","مشغول شوي")]:
            m.content=content
            state["remove_user_afk"]("100","22")
            m.channel.send.reset_mock()
            self.assertTrue(await self.a.handle(m))
            sent=m.channel.send.await_args.kwargs
            self.assertNotIn("view",sent)
            self.assertIn("تم تفعيل",sent["embed"].title)
            self.assertEqual(state["get_user_afk"]("100","22")["reason"],reason)
        m.content="رجعت"
        m.mentions=[]
        m.reply=AsyncMock()
        await state["handle_afk_message"](m)
        self.assertFalse(state["get_user_afk"]("100","22"))

    async def test_clear_direct(self):
        m=self.m
        self.a.update({"100":[3,{"clear":rule("م")}]})
        for n in (1,50,100):
            m.content=f"م {n}"
            m.channel.purge.reset_mock()
            self.assertTrue(await self.a.handle(m))
            m.channel.purge.assert_awaited_once_with(limit=n,before=m)
        self.assertEqual(m.channel.send.await_count,3)
        for reply in m.channel.send.await_args_list:
            self.assertNotIn("view",reply.kwargs)
            self.assertNotIn("embed",reply.kwargs)
            self.assertIs(reply.kwargs["reference"],m.to_reference.return_value)
        m.channel.purge.reset_mock()
        for m.content in ("م","م 0","م 101","م -2","م 1 50"):
            self.assertFalse(await self.a.handle(m))
        m.channel.purge.assert_not_called()
        m.content="م 50"
        m.channel.permissions_for.return_value=discord.Permissions(view_channel=True,send_messages=True,use_application_commands=True)
        await self.a.handle(m)
        m.channel.purge.assert_not_called()

    async def test_direct_moderation(self):
        m=self.m
        target=m.guild.get_member.return_value
        for name,word in (("ban","حظر"),("kick","طرد")):
            self.a.update({"100":[3,{name:rule(word)}]})
            m.content=word+" <@44> اختبار"
            with patch.dict(resolve(self.bot,name).callback.__globals__,{"send_log":AsyncMock()}):
                self.assertTrue(await self.a.handle(m))
                getattr(target,name).assert_awaited_once_with(reason="اختبار")
                self.assertNotIn("view",m.channel.send.await_args.kwargs)
                target.id=m.author.id
                await self.a.handle(m)
                getattr(target,name).assert_awaited_once()
                target.id=44

    async def test_launcher_rechecks_access(self):
        m=self.m
        m.content="متجر"
        self.a.update({"100":[3,{"shop":rule("متجر")}]})
        await self.a.handle(m)
        view=m.channel.send.await_args.kwargs["view"]
        self.a.update({"100":[4,{}]})
        i=MagicMock(guild=m.guild,user=m.author,channel=m.channel)
        i.response.edit_message=AsyncMock()
        await view.execute.callback(i)
        i.response.edit_message.assert_awaited_once()

    async def test_custom_usage(self):
        m=self.m
        for key in ("ban","kick","warn","timeout","unmute"):
            self.a.update({"100":[3,{key:dict(rule("خختفو"),cooldown=60)}]})
            m.content="خختفو"
            with patch.object(resolve(self.bot,key),"_callback",AsyncMock()) as cb:
                self.assertTrue(await self.a.handle(m))
                reply=m.channel.send.await_args.kwargs
                self.assertIn("خختفو",reply["embed"].fields[0].value)
                self.assertNotIn("view",reply)
                self.assertFalse(reply["mention_author"])
                cb.assert_not_awaited()
                self.assertNotIn((100,22,key),self.a.cooldowns)

    async def test_moderation_directory_button(self):
        import onix_dashboard
        m=self.m
        i=MagicMock(guild=m.guild,user=m.author,channel=m.channel,permissions=discord.Permissions.all())
        i.response.send_message=AsyncMock()
        menu=onix_dashboard.Menu(i,self.bot.onix_registry,"mod")
        await menu.draw(i,True)
        button=next(item for item in menu.children if getattr(item,"label",None)=="دليل الاختصارات")
        i.response.send_message.reset_mock()
        await button.callback(i)
        self.assertTrue(i.response.send_message.await_args.kwargs["ephemeral"])

    async def test_directory(self):
        from onix_aliases import Directory
        m=self.m
        i=MagicMock(guild=m.guild,user=m.author,channel=m.channel,permissions=discord.Permissions.all())
        i.response.send_message=AsyncMock()
        i.response.edit_message=AsyncMock()
        self.a.update({"100":[3,{"ban":dict(rule("حظر"),words=["حظر","خختفو"]),
            "clear":rule("م"),"lock":dict(rule("ق"),words=["ق"+str(n) for n in range(9)]),
            "kick":dict(rule("مخفي"),deny_roles=["55"]),"warn":dict(rule("معطل"),enabled=False)}]})
        view=Directory(self.a,22)
        await view.render(i,True)
        msg=i.response.send_message.await_args.kwargs
        self.assertTrue(msg["ephemeral"])
        self.assertIn("خختفو @عضو",msg["embed"].description)
        self.assertIn("م عدد",msg["embed"].description)
        await view.next_page.callback(i)
        body=i.response.edit_message.await_args.kwargs["embed"].description
        self.assertIn("ق8",body)
        self.assertNotIn("مخفي",body)
        self.assertNotIn("معطل",body)
        self.a.last-=40
        await view.previous.callback(i)
        self.assertIn("مزامنة",i.response.edit_message.await_args.kwargs["embed"].description)

    async def test_cooldown(self):
        m=self.m
        m.content="افتار"
        self.a.update({"100":[3,{"avatar":dict(rule("افتار"),cooldown=10)}]})
        m.author.display_avatar.url="https://example.com/image.png"
        await self.a.handle(m)
        await self.a.handle(m)
        self.assertEqual(2,m.channel.send.await_count)
        self.assertIn("مهلة",m.channel.send.await_args.args[0])
        self.a.last-=40
        self.assertFalse(await self.a.handle(m))


    async def test_dashboard_migration(self):
        from onix_aliases import DASHBOARD,LEGACY
        a=type(self.a)(self.a.bot)
        a.bot.user=NS(id=99)
        a.url=DASHBOARD
        a.migrate=True
        a.last=0
        a.backup=None
        a.payload=lambda: {"bot":"99","guilds":{"100":{}}}
        previous={"100":[3,{"avatar":rule("افتار")}]}
        new={"100":[4,{"avatar":rule("صورة")}]}
        with tempfile.TemporaryDirectory() as tmp, patch("onix_aliases.Path.home",return_value=Path(tmp)),patch.object(a,"request",new_callable=AsyncMock) as send:
            send.side_effect=[previous,previous,new,{"100":[0,{}]},new]
            await a.sync(None)
            self.assertEqual(send.await_args_list[0].args[1],LEGACY)
            self.assertEqual(send.await_args_list[1].args[1],DASHBOARD)
            self.assertEqual(send.await_args_list[1].args[2]["restore"],previous)
            self.assertTrue((Path(tmp)/".onix/99-shortcuts.before-move.json").exists())
            await a.sync(None)
            await a.sync(None)
            self.assertEqual(send.await_args.args[2]["restore"],new)
            self.assertEqual(a.lookup(100,"صورة")[0],"avatar")
            self.assertEqual(sum(call.args[1]==LEGACY for call in send.await_args_list),1)
