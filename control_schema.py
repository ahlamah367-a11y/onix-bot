"""Whitelisted settings understood by both the dashboard and the bot."""
import base64
import re

LOGS = ("message", "member", "mod", "command")
FIELDS = {
    "manage":dict(action=str,args=dict),
    "tickets": dict(key=str,title=str,description=str,channel=str,types=list,newType=str,role=str,mode=str,jpeg=str,url=str),
    "evidence": {"channel":str},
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
    if section=="manage":
        action=meta.get("actions",{}).get(value["action"])
        if not action or "manage" not in meta["config"]:
            raise ValueError("هذه الوظيفة غير متاحة")
        args=value["args"]
        allowed={p["key"] for p in action["fields"]}
        if set(args)-allowed or any(p["required"] and args.get(p["key"]) in (None,"",[]) for p in action["fields"]):
            raise ValueError("أكمل الحقول المطلوبة")
        for p in action["fields"]:
            v=args.get(p["key"])
            if v is None or v=="": continue
            if p["kind"]=="roles":
                if not isinstance(v,list) or any(x not in meta["supportRoles"] for x in v): raise ValueError("راجع الرتب")
            elif not isinstance(v,str) or len(v)>p.get("limit",1900) or (p.get("options") is not None and v not in p["options"]):
                raise ValueError("راجع حقل "+p["label"])
            elif p["kind"] in ("member","role","channel","voice","private","category","target") and not re.fullmatch("[0-9]{1,20}",v):
                raise ValueError("راجع الروم أو العضو أو الرتبة")
            elif p["kind"]=="integer" and not re.fullmatch("-?[0-9]{1,15}",v):
                raise ValueError("أدخل رقمًا صحيحًا")
        return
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
    if section=="evidence" and value["channel"] and value["channel"] not in meta["private"]:
        raise ValueError("اختر روم دلائل خاصًا")
    if section=="tickets":
        key=value["key"]
        panels=meta.get("panels",{})
        if "tickets" not in meta["config"] or (key and key not in panels):
            raise ValueError("حدّث بيانات التذاكر")
        if value["channel"] not in meta["sendable"] or (key and panels[key]["channel"]!=value["channel"]):
            raise ValueError("اختر روم نشر متاحًا")
        if not 1<=len(value["title"].strip())<=256 or not 1<=len(value["description"].strip())<=4000:
            raise ValueError("أدخل عنوان البانل ووصفه")
        types=value["types"]
        if any(type(k)!=str or k not in meta["ticketTypes"] for k in types) or len(set(types))!=len(types) or len(types)>24:
            raise ValueError("راجع أنواع التذاكر")
        if value["newType"]:
            if len(types)>=24 or not 1<=len(value["newType"].strip())<=100 or value["role"] not in meta["supportRoles"]:
                raise ValueError("اكتب اسم النوع الجديد واختر رتبة الدعم")
        elif not types and not key:
            raise ValueError("اختر نوعًا أو أنشئ نوعًا جديدًا")
        mode=value["mode"]
        if mode not in ("keep","remove","url","upload") or (not key and mode=="keep"):
            raise ValueError("اختر مصدر الصورة")
        if mode=="url" and (len(value["url"])>2048 or not re.fullmatch(r"https://[^/\s?#]+/[^\s]+",value["url"])):
            raise ValueError("أدخل رابط صورة مباشر يبدأ بـ https://")
        if (mode!="upload" and value["jpeg"]) or (mode!="url" and value["url"]):
            raise ValueError("اختر مصدر صورة واحدًا")
        if mode=="upload" and (len(value["jpeg"])>1500000 or not base64.b64decode(value["jpeg"],validate=True).startswith(b"\xff\xd8\xff")):
            raise ValueError("اختر صورة أصغر أو استخدم رابطًا")
