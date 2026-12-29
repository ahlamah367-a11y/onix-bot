"""Guild-scoped dashboard settings. Reuse the bot's authenticated sync request."""
import base64
import hashlib
import onix_manage
import json
import asyncio
import io
import logging
import time
from pathlib import Path
from contextlib import closing
from control_schema import LOGS, validate_control

log=logging.getLogger(__name__)


class Control:
    def __init__(self, runtime):
        self.r=runtime
        self.cache={}
        self.receipts={}
        self.running={}

    def snapshot(self,guild,force=False):
        gid=str(guild.id)
        now=time.monotonic()
        if not force and gid in self.cache and now-self.cache[gid][0]<25:
            return self.cache[gid][1]
        r=self.r
        welcome=r["welcome_config"].get(gid,{})
        rules=r["protection_config"].get(gid,{})
        with closing(r["mega_db"]()) as con:
            row=con.execute("SELECT * FROM guild_settings WHERE guild_id=?",(guild.id,)).fetchone()
        settings=dict(row) if row else {}
        spam=bool(settings.get("automod_enabled"))
        links=rules.get("anti_links",rules.get("links",spam))
        sendable=[]
        private=[]
        for channel in guild.text_channels:
            perms=channel.permissions_for(guild.me)
            if perms.view_channel and perms.send_messages and perms.embed_links:
                sendable.append(str(channel.id))
                if not channel.permissions_for(guild.default_role).view_channel:
                    private.append(str(channel.id))
        config=dict(
            welcome=dict(channel=str(welcome.get("channel_id") or ""),
                enabled=bool(welcome and welcome.get("enabled",True)),
                message=welcome.get("message") or "أهلاً {user} في {server}!",
                color="#"+str(welcome.get("color") or "51f3d0").lstrip("#"),
                **{k:bool(welcome.get(k,True)) for k in ("avatar","show_count","show_user")}),
            protection=dict(spam=spam,anti_links=bool(links),
                anti_invite=bool(rules.get("anti_invite",rules.get("invites",links))),
                limit=settings.get("spam_limit",5),window=settings.get("spam_window",8)),
            logs={k:str(settings.get(f"log_{k}_channel_id") or "") for k in LOGS},
            poster=dict(active=bool(welcome.get("file_ext")),version=welcome.get("poster_version","")))
        config["evidence"]={"channel":str(settings.get("evidence_channel_id") or "")}
        result=dict(config=config,private=private,sendable=sendable,members=guild.member_count,
                    admins=[role.name for role in guild.roles if role.permissions.administrator][:40],
                    public=sum(c.permissions_for(guild.default_role).view_channel for c in guild.text_channels),
                    everyone_admin=guild.default_role.permissions.administrator)
        tickets=r["onix_tickets"]
        token=tickets._guild_id.set(guild.id)
        try:
            db=tickets.db()
            stats=db["stats"]
            result["panels"]={k:dict(title=v["title"],description=v["description"],channel=str(v["channel"]),
                message=str(v["message_id"]),types=v["tickets"][:],image=bool(v.get("image")),
                revision=v.get("revision","")) for k,v in db["panels"].items() if v.get("message_id")}
            result["ticketTypes"]={k:v["name"] for k,v in db["tickets"].items()}
            result["supportRoles"]=[str(role.id) for role in guild.roles if not role.is_default() and not role.managed]
            config["tickets"]=hashlib.sha256(json.dumps([result["panels"],result["ticketTypes"]],sort_keys=True).encode()).hexdigest()
            result["tickets"]=dict(open=sum(not t.get("closed") for t in db["open_tickets"].values()),
                closed=stats.get("total_closed",0),panels=len(db["panels"]),types=len(db["tickets"]))
            staff=[]
            for uid,counts in stats.get("staff",{}).items():
                member=guild.get_member(int(uid)) if uid.isdecimal() else None
                staff.append([member.display_name if member else uid,counts.get("claimed",0),counts.get("closed",0)])
            result["staff"]=sorted(staff,key=lambda v:v[1],reverse=True)[:20]
            onix_manage.manifest(r,guild,db,result)
        except Exception:
            log.exception("Ticket or settings snapshot unavailable")
        finally:
            tickets._guild_id.reset(token)
        self.cache[gid]=(now,result)
        return result

    def describe(self,guild):
        try:
            return dict(self.snapshot(guild),receipt=self.receipts.get(str(guild.id)))
        except Exception:
            log.exception("Dashboard telemetry unavailable")
            return None

    def apply(self,guild,job):
        gid=str(guild.id)
        if gid in self.running or not job or self.receipts.get(gid,{}).get("id")==job.get("id"):
            return
        try:
            section=job["section"]
            value=job["value"]
            meta=self.snapshot(guild,True)
            validate_control(section,value,meta)
            if job["before"]!=meta["config"][section]:
                raise ValueError("تم تعديل الإعداد من ديسكورد")
            if section in ("tickets","manage"):
                self.running[gid]=asyncio.create_task(self.publish(guild,job))
                return
            self.write(guild,section,value,job["id"])
            ok=True
        except Exception as exc:
            log.warning("Dashboard change rejected for %s (%s)",gid,type(exc).__name__)
            ok=False
        self.cache.pop(gid,None)
        self.receipts[gid]={"id":job["id"],"ok":ok}

    def write(self,guild,section,value,job_id):
        gid=str(guild.id)
        r=self.r
        if section=="evidence":
            r["mega_set_settings"](guild.id,evidence_channel_id=int(value["channel"] or 0) or None)
            return
        if section=="logs":
            r["mega_set_settings"](guild.id,**{f"log_{k}_channel_id":int(v) if v else None for k,v in value.items()})
            return
        if section=="protection":
            config=r["protection_config"]
            updated=dict(config.get(gid,{}),anti_links=value["anti_links"],anti_invite=value["anti_invite"])
            r["mega_set_settings"](guild.id,automod_enabled=int(value["spam"]),spam_limit=value["limit"],spam_window=value["window"])
            path=r["PROTECTION_FILE"]
        else:
            config=r["welcome_config"]
            updated=dict(config.get(gid,{}))
            path=r["WELCOME_CONFIG_FILE"]
            if section=="poster":
                if value["jpeg"]:
                    from PIL import Image
                    with Image.open(io.BytesIO(base64.b64decode(value["jpeg"])),formats=["JPEG"]) as image:
                        if image.size!=(960,360):
                            raise ValueError("Invalid dimensions")
                        dest=Path("welcome_images")/f"{gid}.jpg"
                        dest.parent.mkdir(exist_ok=True)
                        image.save(dest.with_suffix(".tmp"),"JPEG",quality=90)
                        dest.with_suffix(".tmp").replace(dest)
                    updated["file_ext"]="jpg"
                else:
                    updated.pop("file_ext",None)
                updated["poster_version"]=job_id
                updated.setdefault("enabled",bool(updated.get("channel_id")))
            else:
                updated.update(value)
                updated["channel_id"]=int(updated.pop("channel") or 0)
        r["save_json"](path,{**config,gid:updated})
        config[gid]=updated

    async def publish(self,guild,job):
        gid=str(guild.id)
        tickets=self.r["onix_tickets"]
        token=tickets._guild_id.set(guild.id)
        ok=False
        notice=""
        section=job["section"]
        try:
            meta=self.snapshot(guild,True)
            validate_control(section,job["value"],meta)
            if job["before"]!=meta["config"][section]:
                raise ValueError("stale panel")
            if section=="manage":
                notice=await onix_manage.run(self.r,guild,job,meta)
            else:
                await tickets.publish_web_panel(guild,job["value"],job["id"])
            ok=True
        except (onix_manage.Refused,onix_manage.store.StoreError) as err:
            notice=str(err)
        except Exception as err:
            log.warning("Control job failed for %s (%s)",gid,type(err).__name__)
            notice="تعذّر التنفيذ. راجع الروم والرتب وصلاحيات البوت ثم حدّث البيانات."
        finally:
            tickets._guild_id.reset(token)
            self.running.pop(gid,None)
            self.cache.pop(gid,None)
            self.receipts[gid]={"id":job["id"],"ok":ok}
            if notice:
                self.receipts[gid]["notice"]=notice[:3500]
