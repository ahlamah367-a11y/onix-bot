"""Discord.py dispatch tests using fresh bot instances and temporary storage."""
import json
import os
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch


class Restart(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.script = Path("mega_bot_upgraded-1.py").resolve()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(tmp.name)
        env = patch.dict(os.environ, MEGA_DB_FILE="test.db")
        env.start()
        self.addCleanup(env.stop)
        if self.script.with_name("onix_tickets.py").exists():
            import onix_tickets as tickets
            state = patch.multiple(tickets, _root=Path("ticket_data"), _stores={})
            state.start()
            self.addCleanup(state.stop)

    async def restart(self):
        bot = runpy.run_path(str(self.script))["bot"]
        await bot.setup_hook()
        self.assertTrue(all(v.is_persistent() for v in bot.persistent_views))
        # Inspect discord.py 2.5.2's actual message-scoped dispatch table.
        return bot._connection._view_store._views

    async def test_old_messages(self):
        Path("applications_data.json").write_text(json.dumps({"42": [
            None, dict(id=11, user_id=22, status="pending"),
            dict(id=12, user_id=23, status="pending", message_id="88"),
            dict(id=13, user_id=24, status="accepted", message_id=89)
        ]}))
        Path("panels.json").write_text(json.dumps([
            dict(type="reaction_role", message_id="72", role_id=10),
            dict(type="reaction_role", message_id=73, role_id=20),
            dict(type="application", guild_id=42, message_id=74)
        ]))
        Path("general_panels.json").write_text(json.dumps([
            dict(id="old", buttons=[dict(id="1")]),
            dict(button_name="info", button_description="test", message_id=75)
        ]))
        with self.assertLogs(level="ERROR"):
            views = await self.restart()
        self.assertIn((2, "mega_verification_start"), views[None])
        self.assertIn((2, "app_accept:11:22"), views[None])
        self.assertIn((2, "app_reject:12:23"), views[88])
        self.assertNotIn(89, views)
        for key, role in [(72, 10), (73, 20)]:
            self.assertEqual(views[key][2, "take_role_btn"].view.role_id, role)
        self.assertIn((3, "application_select_42"), views[74])
        self.assertIn((2, "general_panel_info"), views[75])
        self.assertIn((2, "general_panel:old:1"), views[None])

    async def test_new_panel_round_trip(self):
        m = runpy.run_path(str(self.script))
        modal = m["GeneralButtonModal"](dict(title="title", description="text", buttons=[]), 1, 1)
        for field in modal.children:
            field._value = "test"
        modal.button_emoji._value = ""
        i = MagicMock(id=42, response=AsyncMock(), followup=AsyncMock())
        i.guild.id, i.channel.id = 1, 2
        i.channel.send = AsyncMock(return_value=MagicMock(id=99))
        await modal.on_submit(i)
        cid = i.channel.send.await_args.kwargs["view"].children[0].custom_id
        views = await self.restart()
        self.assertNotIn((2, cid), views[None])
        await views[99][2, cid].callback(i)
        i.response.send_message.assert_awaited_once()

    async def test_tickets(self):
        if self.script.with_name("onix_tickets.py").exists():
            root = Path("ticket_data")
            root.mkdir()
            for guild in (41, 42):
                (root / f"{guild}.json").write_text(json.dumps({"panels": {
                    "bad": {"message_id": "oops"}, "shared": {"message_id": guild+100}
                }}))
            with self.assertLogs(level="ERROR"):
                views = await self.restart()
            for mid in (141, 142):
                self.assertIn((3, "ticket_select_shared"), views[mid])
            self.assertIn((2, "claim_button_secure"), views[None])
        else:
            views = await self.restart()
            for cid in ("mega_ticket_open", "mega_ticket_claim", "mega_ticket_reopen"):
                self.assertIn((2, cid), views[None])
