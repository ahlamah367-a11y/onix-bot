"""Offline checks with discord.py. No token or network required."""
import asyncio
import os
import runpy
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import onix_tickets as t


class Integration(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(t, "_root", Path(tmp.name)))
        self.enterContext(patch.object(t, "_stores", {}))
        self.enterContext(patch.dict(os.environ, MEGA_DB_FILE=str(Path(tmp.name) / "test.db")))
        self.guild = g = MagicMock(id=42)
        self.i = i = MagicMock(guild=g)
        i.response = AsyncMock()
        i.followup = AsyncMock()
        i.user.id = 12
        i.user.name = "user"
        i.user.mention = "<@12>"
        i.user.guild_permissions.administrator = True
        i.channel.id = 55
        i.channel.send = AsyncMock(return_value=MagicMock(id=66))
        self.channel = ch = MagicMock(id=99, guild=g, mention="<#99>")
        ch.name = "help"
        ch.send = AsyncMock()
        ch.delete = AsyncMock()
        ch.overwrites_for.return_value = discord.PermissionOverwrite()
        ch.set_permissions = AsyncMock()
        g.create_text_channel = AsyncMock(return_value=ch)
        g.get_channel.return_value = ch
        self.role = MagicMock(id=10)
        self.role.is_default.return_value = False
        g.get_role.return_value = self.role

    async def open_ticket(self):
        i = self.i
        self.assertTrue(t.bind(i.guild))
        await t.ticket_quick_setup(i, "Support", "Help", support_role=self.role)
        self.assertTrue(t.TicketPanel("panel_1").is_persistent())
        i.user.guild_permissions.administrator = False
        await asyncio.gather(*(t.create_ticket(i, "ticket_1", panel_id="panel_1") for _ in range(2)))
        self.guild.create_text_channel.assert_awaited_once()
        perms = self.guild.create_text_channel.await_args.kwargs["overwrites"]
        self.assertFalse(perms[self.guild.default_role].view_channel)
        self.assertTrue(perms[self.role].view_channel)
        i.channel = self.channel
        return t.get_ticket_from_channel(99)

    async def test_commands(self):
        bot = runpy.run_path("mega_bot_upgraded-1.py")["bot"]
        self.assertEqual(len(bot.tree.get_commands()), 39)
        self.assertIsNotNone(bot.tree.get_command("shortcuts"))
        for command in bot.tree.get_commands():
            command.to_dict(bot.tree)
        self.assertIsNone(bot.tree.get_command("ticket-setup"))
        self.assertIn("move", bot.onix_registry.actions)
        self.assertTrue(t.tickets.get_command("move"))
        self.assertTrue(t.TicketButtons().is_persistent())
        self.assertEqual(len(t.RatingView(99).children), 5)

    async def test_claim_and_archive(self):
        row = await self.open_ticket()
        i = self.i
        await t.claim_ticket.callback(i)
        self.assertIsNone(row["claimed"])
        i.user.id = 20
        i.user.roles = [self.role]
        await t.claim_ticket.callback(i)
        self.assertEqual(row["claimed"], 20)
        t.get_ticket("ticket_1").update(auto_close=True, auto_close_time=1)
        row["created"] = str(datetime.now() - timedelta(days=2))
        await t.close_inactive(self.guild)
        self.assertFalse(row["closed"])
        row["last_activity"] = row["created"]
        await t.close_inactive(self.guild)
        self.assertTrue(row["closed"])
        self.channel.delete.assert_not_awaited()
        await t.reopen_ticket.callback(i)
        self.assertFalse(row["closed"])
        self.channel.set_permissions.assert_any_await(self.guild.default_role, view_channel=False)

    async def test_rating(self):
        row = await self.open_ticket()
        await t.close_ticket.callback(self.i)
        self.assertIsInstance(self.i.response.send_message.await_args.kwargs["view"], t.RatingView)
        await t.RatingView(99).finalize_rating(self.i, 5)
        self.assertEqual(row["rating"], 5)
        self.channel.delete.assert_awaited_once()

    async def test_isolation(self):
        await self.open_ticket()
        t._stores.clear()
        async def read(guild):
            await t.TicketButtons().interaction_check(MagicMock(guild=guild))
            await asyncio.sleep(0)
            return bool(t.get_ticket_from_channel(99))
        self.assertEqual(await asyncio.gather(read(self.guild), read(MagicMock(id=43))), [True, False])

    async def test_transcript(self):
        async def history(**kwargs):
            yield MagicMock(content="<script>bad()</script>", created_at=datetime.now(),
                            author=MagicMock(display_avatar=MagicMock(url="https://example.com")))
        self.channel.history = history
        transcript = await t.create_transcript(self.channel)
        self.assertIn(b"&lt;script&gt;", transcript.fp.read())
        transcript.close()


    async def panel(self):
        await t.ticket_log.callback(self.i)
        kwargs = self.i.response.send_message.await_args.kwargs
        self.assertTrue(kwargs["ephemeral"])
        panel = kwargs["view"]
        self.assertTrue(await panel.interaction_check(self.i))
        room = MagicMock(spec=discord.TextChannel, id=99)
        room.name = "logs"
        room.mention = "<#99>"
        self.guild.get_channel.return_value = room
        self.everyone = discord.Permissions.none()
        self.bot_perms = discord.Permissions.all()
        room.permissions_for.side_effect = lambda target: self.bot_perms if target is self.guild.me else self.everyone
        return panel

    async def test_log_panel(self):
        panel = await self.panel()
        self.assertEqual(t.ticket_log.parameters, [])
        self.assertEqual(len(panel.to_components()), 3)
        self.assertTrue(panel.save.disabled)
        t.db()["log_channels"]["claim"] = 45
        await t.TicketLogPanel.kinds_menu(panel, self.i, MagicMock(values=["open", "close"]))
        await t.TicketLogPanel.room_menu(panel, self.i, MagicMock(values=[MagicMock(id=99)]))
        self.assertFalse(panel.save.disabled)
        self.assertIsNone(t.db()["log_channels"]["open"])
        await panel.save.callback(self.i)
        t._stores.clear()
        settings = t.db()["log_channels"]
        self.assertEqual([settings[k] for k in ("open", "close", "claim")], [99, 99, 45])
        self.assertTrue(panel.save.disabled)
        panel.kinds, panel.target = tuple(t.LOG_LABELS), 99
        await panel.save.callback(self.i)
        self.assertEqual(set(settings.values()), {99})

    async def test_log_restrictions(self):
        panel = await self.panel()
        self.i.user.id = 777
        self.assertFalse(await panel.interaction_check(self.i))
        self.i.user.id = 12
        self.i.user.guild_permissions.administrator = False
        self.assertFalse(await panel.interaction_check(self.i))
        self.i.user.guild_permissions.administrator = True
        panel.kinds, panel.target = ("close", "open"), 99
        self.everyone.view_channel = True
        await panel.save.callback(self.i)
        self.assertIsNone(t.db()["log_channels"]["open"])
        self.everyone.view_channel = False
        self.bot_perms.attach_files = False
        await panel.save.callback(self.i)
        self.assertIsNone(t.db()["log_channels"]["close"])
        self.assertIsNone(t.db()["log_channels"]["open"])

    async def admin_menu(self, **kwargs):
        await t.panel_command.callback(self.i, **kwargs)
        return self.i.response.send_message.await_args.kwargs["view"]

    async def test_admin_forms(self):
        menu = await self.admin_menu(image_url="https://example.com/onix.png")
        self.assertTrue(await menu.interaction_check(self.i))
        self.assertEqual(len(menu.to_components()[0]["components"][0]["options"]), 15)
        await t.PanelMenu.choose(menu, self.i, MagicMock(values=["quick"]))
        form = self.i.response.send_modal.await_args.args[0]
        self.assertEqual(len(form.to_components()), 5)
        for key, field in form.fields.items():
            field._value = field.default or key
        await form.on_submit(self.i)
        kwargs = self.i.channel.send.await_args.kwargs
        self.assertEqual(kwargs["embed"].image.url, "https://example.com/onix.png")
        self.assertIsInstance(kwargs["view"], t.TicketPanel)
        self.assertEqual(t.db()["panels"]["panel_1"]["tickets"], ["ticket_1"])
        for action in ("types", "panels", "contents", "unlink", "extend", "drop", "rename", "copy", "delete"):
            await menu.pick(self.i, action)
        self.i.user.guild_permissions.administrator = False
        self.assertFalse(await menu.interaction_check(self.i))
        await form.on_submit(self.i)
        self.assertEqual(len(t.db()["panels"]), 1)

    async def test_gallery(self):
        image = MagicMock(content_type="image/png", size=2500, to_file=AsyncMock())
        self.guild.filesize_limit = 100000
        self.i.channel.send.return_value.attachments = [MagicMock(url="https://example.com/new.png")]
        menu = await self.admin_menu(image=image)
        for action in ("panel", "quick"):
            form = t.PanelForm(menu, action)
            for key, field in form.fields.items():
                field._value = field.default or key
            await form.on_submit(self.i)
            kwargs = self.i.channel.send.await_args.kwargs
            self.assertEqual(kwargs["embed"].image.url, "attachment://panel.png")
            self.assertIs(kwargs["file"], image.to_file.return_value)
        t._stores.clear()
        self.assertEqual(t.db()["panels"]["panel_2"]["message_id"], 66)
        self.assertEqual(t.db()["panels"]["panel_1"]["image"], "https://example.com/new.png")

    async def test_link_and_unlink(self):
        menu = await self.admin_menu()
        await t.ticket_create(self.i, "Support", "Help")
        await t.add_ticket_panel(self.i, "Panel", "Description")
        self.channel.fetch_message = AsyncMock(return_value=AsyncMock())
        for action in ("link", "unlink"):
            await menu.pick(self.i, action, "panel_1")
            picker = self.i.response.send_message.await_args.kwargs["view"]
            picker.children[0]._values = ["ticket_1"]
            await picker.children[0].callback(self.i)
            self.assertEqual(bool(t.db()["panels"]["panel_1"]["tickets"]), action == "link")
        self.assertEqual(self.channel.fetch_message.await_count, 2)

    async def test_image_validation_and_failure(self):
        await t.panel_command.callback(self.i, image_url="javascript:bad")
        self.assertNotIn("view", self.i.response.send_message.await_args.kwargs)
        await t.panel_command.callback(self.i, image_url="https://example.com/file", image=MagicMock())
        self.assertNotIn("view", self.i.response.send_message.await_args.kwargs)
        self.i.channel.send.side_effect = discord.Forbidden(MagicMock(status=403), "missing permissions")
        await t.ticket_quick_setup(self.i, "Support", "Help")
        self.assertFalse(t.db()["panels"])
        self.assertFalse(t.db()["tickets"])

    async def test_admin_lifecycle(self):
        menu = await self.admin_menu()
        await t.ticket_quick_setup(self.i, "Original", "Help")
        self.channel.fetch_message = AsyncMock(return_value=AsyncMock())
        await t.ticket_copy(self.i, "ticket_1")
        await t.ticket_rename_type(self.i, "ticket_2", "Copy")
        self.assertEqual(t.get_ticket("ticket_2")["name"], "Copy")
        await t.panel_tickets(self.i, "panel_1")
        await menu.confirm(self.i, "delete", "ticket_1")
        view = self.i.response.edit_message.await_args.kwargs["view"]
        await view.children[0].callback(self.i)
        self.assertFalse(t.db()["panels"]["panel_1"]["tickets"])
        await menu.confirm(self.i, "drop", "panel_1")
        view = self.i.response.edit_message.await_args.kwargs["view"]
        await view.children[0].callback(self.i)
        self.assertFalse(t.db()["panels"])
        self.assertEqual(list(t.db()["tickets"]), ["ticket_2"])

    async def editor(self, action):
        menu = await self.admin_menu()
        await t.ticket_create(self.i, "Support", "Help")
        await t.ticket_create(self.i, "Orders", "Orders")
        await menu.pick(self.i, action)
        select = self.i.response.send_message.await_args.kwargs["view"].children[0]
        self.assertEqual(select.options[0].label, "Support")
        select._values = ["ticket_1"]
        await select.callback(self.i)
        kwargs = self.i.response.send_message.await_args.kwargs
        self.assertTrue(kwargs["ephemeral"])
        return kwargs["view"]

    async def test_control_editor(self):
        view = await self.editor("controls")
        self.assertIsNone(t.admin.get_command("settings"))
        self.assertIsNone(t.admin.get_command("type-settings"))
        self.assertEqual(len(view.children), 9)
        self.assertEqual(len(view.to_components()), 3)
        for button in view.children:
            await button.callback(self.i)
        t._stores.clear()
        self.assertFalse(any(t.get_ticket_controls({"type":"ticket_1"}).values()))
        self.assertTrue(all(t.get_ticket_controls({"type":"ticket_2"}).values()))
        t.db()["open_tickets"]["99"] = {"type":"ticket_1"}
        self.assertFalse(t.TicketManagementView(99).children)
        await view.children[0].callback(self.i)
        self.assertEqual(t.TicketManagementView(99).children[0].label, "Close Ticket")
        with patch.object(t, "save_database", side_effect=OSError()), self.assertLogs(t.log):
            await view.children[0].callback(self.i)
        self.assertTrue(t.get_ticket("ticket_1")["ticket_controls"]["close"])
        self.i.user.guild_permissions.administrator = False
        self.assertFalse(await view.interaction_check(self.i))

    async def test_type_editor(self):
        view = await self.editor("type-settings")
        self.assertIsInstance(view, t.TicketSettingsView)
        select = view.children[0]
        select._values = ["name"]
        await select.callback(self.i)
        form = self.i.response.send_modal.await_args.args[0]
        form.value._value = "New name"
        await form.on_submit(self.i)
        self.assertEqual(t.get_ticket("ticket_1")["name"], "New name")
        self.assertEqual(t.get_ticket("ticket_2")["name"], "Orders")
        del t.db()["tickets"]["ticket_1"]
        await form.on_submit(self.i)
        self.assertIn("لم يعد", self.i.response.send_message.await_args.args[0])

    async def test_photo_and_web_publish(self):
        import io,base64
        from PIL import Image
        menu=await self.admin_menu()
        dialog=t.PanelPhoto(menu)
        self.assertEqual(len(dialog.to_components()),2)
        dialog.link._value="https://example.com/image.jpg"
        await dialog.on_submit(self.i)
        self.assertEqual(menu.url,dialog.link.value)
        self.role.managed=False
        self.guild.me.id=123
        ch=self.channel
        ch.send.return_value=MagicMock(id=42,attachments=[MagicMock(url="https://example.com/a.jpg")])
        buf=io.BytesIO()
        Image.new("RGB",(300,100)).save(buf,"JPEG")
        value=dict(key="",channel="99",types=[],title="الدعم",description="اختر",mode="upload",
            jpeg=base64.b64encode(buf.getvalue()).decode(),newType="help",role="10",url="")
        await t.publish_web_panel(self.guild,value,"abc")
        self.assertEqual(ch.send.await_args.kwargs["embed"].image.url,"attachment://panel.jpg")
        self.assertEqual(t.db()["tickets"]["ticket_1"]["staff_roles"],[10])
        msg=MagicMock(id=42,embeds=[ch.send.await_args.kwargs["embed"]])
        msg.edit=AsyncMock(return_value=msg)
        ch.fetch_message=AsyncMock(return_value=msg)
        value.update(key="panel_abc",mode="url",url=menu.url,jpeg="",newType="",types=["ticket_1"])
        await t.publish_web_panel(self.guild,value,"def")
        self.assertEqual(msg.edit.await_args.kwargs["embed"].image.url,menu.url)
        self.assertEqual(msg.edit.await_args.kwargs["attachments"],[])
        self.assertEqual(t.db()["panels"]["panel_abc"]["message_id"],42)
        self.assertEqual(ch.send.await_count,1)
        msg.edit.side_effect=RuntimeError()
        with self.assertRaises(RuntimeError):
            await t.publish_web_panel(self.guild,dict(value,title="changed"),"ghi")
        self.assertEqual(t.db()["panels"]["panel_abc"]["title"],"الدعم")

    async def test_dashboard_to_ticket_receipt(self):
        r=runpy.run_path("mega_bot_upgraded-1.py")
        ctl=r["shortcuts"].control
        g=self.guild
        g.member_count=10
        g.me.id=11
        self.role.managed=False
        self.role.name="staff"
        g.roles=[self.role]
        self.channel.send.return_value=MagicMock(id=701)
        g.text_channels=[self.channel]
        desc=ctl.describe(g)
        v=dict(key="",title="تجربة",description="بانل",types=[],role="10",channel="99",mode="url",
            url="https://example.com/p.jpg",jpeg="",newType="help")
        j=dict(id="xyz",value=v,before=desc["config"]["tickets"],section="tickets")
        ctl.apply(g,j)
        ctl.apply(g,j)
        await ctl.running["42"]
        result=ctl.describe(g)
        self.assertEqual(result["receipt"],dict(id="xyz",ok=True))
        self.assertEqual(result["panels"]["panel_xyz"]["message"],"701")
        self.channel.send.assert_awaited_once()
