"""Whitelisted settings understood by both the dashboard and the bot."""
import base64
import re

LOGS = ("message", "member", "mod", "command")
FIELDS = {
    "welcome": {"enabled":bool, "channel":str, "message":str, "avatar":bool,
                "show_user":bool, "show_count":bool, "color":str},
    "protection": {"anti_links":bool,"anti_invite":bool,"spam":bool,"limit":int,"window":int},
    "logs": {k:str for k in LOGS},
    "poster": {"jpeg":str},
}

def validate_control(section, value, meta):
    fields = FIELDS.get(section)
    if not fields or not isinstance(value,dict) or set(value)!=set(fields):
        raise ValueError("إعدادات غير مكتملة")
    if any(type(value[k]) is not t for k,t in fields.items()):
        raise ValueError("تحقق من نوع القيم")
    if section=="welcome":
        if value["channel"] and value["channel"] not in meta["sendable"]:
            raise ValueError("البوت لا يستطيع إرسال الترحيب في هذه القناة")
        if value["enabled"] and not value["channel"]:
            raise ValueError("اختر روم الترحيب")
        if not re.fullmatch("#[0-9a-fA-F]{6}",value["color"]) or not 1<=len(value["message"].strip())<=1800:
            raise ValueError("راجع اللون ونص الترحيب")
    if section=="logs" and any(v and v not in meta["private"] for v in value.values()):
        raise ValueError("يجب اختيار رومات خاصة يستطيع البوت الكتابة فيها")
    if section=="protection" and not (2<=value["limit"]<=20 and 3<=value["window"]<=30):
        raise ValueError("اختر ٢–٢٠ رسالة ضمن ٣–٣٠ ثانية")
    if section=="poster" and value["jpeg"]:
        if len(value["jpeg"])>350000 or not base64.b64decode(value["jpeg"],validate=True).startswith(b"\xff\xd8\xff"):
            raise ValueError("صورة الترحيب غير صالحة")
