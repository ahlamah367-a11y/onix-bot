"""Shared schema used on both sides of the dashboard connection."""
import re
import unicodedata

# Display name, suggested keyword, arguments, required Discord permission.
import json
from pathlib import Path

COMMANDS = json.loads(Path(__file__).with_name("alias_catalog.json").read_text(encoding="utf-8"))
SCOPES = ("allow_roles", "deny_roles", "allow_channels", "deny_channels")

def keyword(word):
    return unicodedata.normalize("NFKC", word).casefold()

def validate(rules, guild=None):
    if not isinstance(rules, dict) or rules.keys() - COMMANDS.keys():
        raise ValueError("أمر غير معروف.")
    seen = set()
    for name, rule in rules.items():
        if not isinstance(rule, dict) or set(rule) != {*SCOPES, "enabled", "delete", "cooldown", "words"}:
            raise ValueError("بيانات الأمر ناقصة.")
        if any(type(rule[k]) is not bool for k in ("enabled", "delete")):
            raise ValueError("حالة غير صالحة.")
        if type(rule["cooldown"]) is not int or not 0 <= rule["cooldown"] <= 3600:
            raise ValueError("الانتظار من صفر إلى 3600 ثانية.")
        words = rule["words"]
        if not isinstance(words, list) or len(words) > 10:
            raise ValueError("الحد الأقصى عشر كلمات للأمر.")
        for word in words:
            if not isinstance(word, str) or not re.fullmatch(r"[^\W\d_][\w-]{0,31}", word):
                raise ValueError("اختر كلمة واحدة تبدأ بحرف وبدون مسافات أو رموز.")
            key = keyword(word)
            if key in seen:
                raise ValueError("الكلمة «"+word+"» مستخدمة مسبقاً.")
            seen.add(key)
        for k in SCOPES:
            ids = rule[k]
            if not isinstance(ids, list) or len(ids)>500 or not all(isinstance(s,str) and re.fullmatch("[0-9]{1,20}",s) for s in ids):
                raise ValueError("اختيار غير صالح.")
            if guild and not set(ids).issubset(guild[k.split("_")[1]]):
                raise ValueError("تغيّرت الرتب أو الرومات. حدّث الصفحة وراجع الاختيارات.")
        for kind in ("roles","channels"):
            if set(rule["allow_"+kind]) & set(rule["deny_"+kind]):
                raise ValueError("لا يمكن السماح والمنع لنفس الاختيار.")
    return rules
