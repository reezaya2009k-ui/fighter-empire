#!/usr/bin/env python3
"""امپراتوری فایتر | Fighter Empire — Telegram text-and-button strategy game.

Long-polling bot. All interaction is Persian text + inline buttons, like Ocean
but deeper: economy, buildings, army, multi-stage war, commanders, alliances,
battle pass, missions, live events, market and auction, leaderboards,
achievements, shield and revenge, spying and sabotage, research.
State persists in state.json beside this file. The bot token is never read
here; telegram_api uses the registered credential surrogate.
"""
from __future__ import annotations

import base64
import copy
import json
import math
import os
import random
import re
import secrets
import sys
import time
import traceback
from datetime import date

sys.path.insert(0, "/home/hatch/workspace/custom-connectors/custom.telegram-bot/bin")
from telegram_api import call as api

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)
from constants import GAME_PROTOCOL, GAME_PROTOCOL_VERSION, MILITARY_UNLOCK_LEVEL
STATE_PATH = os.path.join(BASE, "state.json")
OWNER_GOLD = 50_000_000_000
OWNER_LEVEL = 40
# Locked owner/admin: only this Telegram user id is the game owner.
# The 50B gold / level-40 start and admin commands belong to this id
# alone, even if state.json is wiped or another player starts first.
OWNER_ID = 0

def is_owner(p_or_uid) -> bool:
    uid = p_or_uid.get("id") if isinstance(p_or_uid, dict) else p_or_uid
    return int(uid or 0) == OWNER_ID

def safe_text(v, limit=40) -> str:
    """Strip HTML/control chars from user-controlled names (messages use
    parse_mode=HTML, so a name like <b>x</b> must never inject markup)."""
    t = re.sub(r"[<>\x00-\x1f\x7f]", "", str(v or "")).strip()
    return t[:limit]

def _int(v, default=None):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return default

# Per-user rate limit: max 25 actions / 10s (messages + callbacks).
_RATE = {}
def rate_ok(uid) -> bool:
    now = time.time()
    hits = [t for t in _RATE.get(uid, []) if now - t < 10]
    if len(hits) >= 25:
        _RATE[uid] = hits
        return False
    hits.append(now)
    _RATE[uid] = hits
    if len(_RATE) > 5000:
        _RATE.clear()
    return True

# Military/air force unlock: ground army, air force, missiles, air defense
# and every military attack are usable only from this level up. Units a
# lower-level player already owns are kept, just locked for use/new buys.
MILITARY_LEVEL = 25

def military_unlocked(p: dict) -> bool:
    return is_owner(p) or int(p.get("level", 1)) >= MILITARY_LEVEL

def military_lock_text(p: dict) -> str:
    return (f"🔒 نیروی نظامی و هوایی از لول {MILITARY_LEVEL} باز می‌شود؛ "
            f"لول فعلی تو {int(p.get('level', 1))} است.")

def military_lock_screen(p: dict, back: str = "menu"):
    """Popup + message shown when a locked player tries military actions."""
    set_alert(p, military_lock_text(p))
    text = (f"🔒 <b>نیروی نظامی و هوایی قفل است</b>\n{header(p)}\n\n"
            f"{military_lock_text(p)}\n"
            "اول شهر و اقتصادت را بزرگ کن و لول بگیر؛ یگان‌هایی که از قبل داری حذف نمی‌شوند، "
            "فقط تا لول ۲۵ نمی‌توانی ازشان استفاده کنی یا یگان تازه بخری. 🏰")
    return text, kb([[("🏰 شهر و اقتصاد", "cat:city"), ("👤 پروفایل", "profile")],
                     [("🔙 برگشت", back)], BACK])
BOT_ID = None
BOT_USERNAME = "FighterEmpireBot"
MINIAPP_URL = "https://muse.ai/s/mynyp-mprtwry-fytr-xaxu7ckzxtxecxexo/5SxHA94nRwIb7zxQ_UVnVvp1QRtfFJZuF_WdF0SBOZA"
# After Cloudflare hosting, deploy.sh writes the pages.dev/workers.dev URL
# to miniapp_url.txt next to this file; it overrides the Muse link above
# (which carries the white hosting banner the user wants gone).
_miniapp_url_file = os.path.join(BASE, "miniapp_url.txt")
if os.path.exists(_miniapp_url_file):
    _u = open(_miniapp_url_file, encoding="utf-8").read().strip()
    if _u.startswith("https://"):
        MINIAPP_URL = _u

# ---------------------------------------------------------------- static data
DYNASTIES = [
    ("achaemenid", "👑 هخامنشی"),
    ("parthian", "🏹 اشکانی"),
    ("sasanian", "🔥 ساسانی"),
    ("safavid", "🕌 صفویه"),
    ("afsharid", "⚔️ افشاریه"),
    ("zand", "🌿 زندیه"),
    ("qajar", "🦁 قاجاریه"),
    ("pahlavi", "☀️ پهلوی"),
    ("world", "🌍 فرماندهان جهانی"),
]
COMMANDERS = {
    "cyrus": {"name": "👑 کوروش بزرگ", "dyn": "achaemenid", "dyn_name": "هخامنشی", "title": "بنیان‌گذار امپراتوری", "desc": "درآمد طلا +۳۰٪، روحیه ارتش +۱۰٪", "gold": 1.3, "atk": 1.1, "def": 1.0, "special": "فرمان شاهنشاهی: یک مرحله نبرد را بدون تلفات می‌برد", "price": 0, "lvl": 1},
    "cambyses": {"name": "👑 کمبوجیه دوم", "dyn": "achaemenid", "dyn_name": "هخامنشی", "title": "فاتح مصر", "desc": "حمله +۲۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.28, "def": 1.0, "special": "یورش شاهانه: قدرت حمله در نبرد بعدی جهش می‌کند", "price": 12000000, "lvl": 8},
    "darius": {"name": "👑 داریوش بزرگ", "dyn": "achaemenid", "dyn_name": "هخامنشی", "title": "شاهنشاه سازنده", "desc": "درآمد طلا +۳۵٪، حمله +۱۰٪، دفاع +۱۵٪", "gold": 1.35, "atk": 1.1, "def": 1.15, "special": "خزانهٔ هخامنشی: منابع عظیم به خزانه می‌ریزد", "price": 50000000, "lvl": 20},
    "xerxes": {"name": "👑 خشایارشا", "dyn": "achaemenid", "dyn_name": "هخامنشی", "title": "شاهنشاه لشکرکشی به یونان", "desc": "حمله +۲۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.28, "def": 1.0, "special": "یورش شاهانه: قدرت حمله در نبرد بعدی جهش می‌کند", "price": 12000000, "lvl": 8},
    "artaxerxes1": {"name": "👑 اردشیر یکم", "dyn": "achaemenid", "dyn_name": "هخامنشی", "title": "شاهنشاه درازدست", "desc": "حمله +۱۵٪، دفاع +۱۵٪، درآمد طلا +۱۲٪", "gold": 1.12, "atk": 1.15, "def": 1.15, "special": "فرمان شاهانه: حمله، دفاع و درآمد هم‌زمان بالا می‌رود", "price": 12000000, "lvl": 8},
    "darius2": {"name": "👑 داریوش دوم", "dyn": "achaemenid", "dyn_name": "هخامنشی", "title": "شاهنشاه هخامنشی", "desc": "دفاع +۲٪، درآمد طلا +۱۵٪", "gold": 1.15, "atk": 1.0, "def": 1.02, "special": "خزانهٔ شاهانه: منابع عظیم به خزانهٔ امپراتوری می‌ریزد", "price": 2000000, "lvl": 1},
    "artaxerxes2": {"name": "👑 اردشیر دوم", "dyn": "achaemenid", "dyn_name": "هخامنشی", "title": "شاهنشاه هخامنشی", "desc": "حمله +۱۵٪، دفاع +۱۵٪، درآمد طلا +۱۲٪", "gold": 1.12, "atk": 1.15, "def": 1.15, "special": "فرمان شاهانه: حمله، دفاع و درآمد هم‌زمان بالا می‌رود", "price": 12000000, "lvl": 8},
    "artaxerxes3": {"name": "👑 اردشیر سوم", "dyn": "achaemenid", "dyn_name": "هخامنشی", "title": "احیاگر قدرت هخامنشی", "desc": "حمله +۲۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.28, "def": 1.0, "special": "یورش شاهانه: قدرت حمله در نبرد بعدی جهش می‌کند", "price": 12000000, "lvl": 8},
    "arses": {"name": "👑 ارسس", "dyn": "achaemenid", "dyn_name": "هخامنشی", "title": "شاهنشاه هخامنشی", "desc": "حمله +۲٪، دفاع +۱۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.02, "def": 1.18, "special": "دیوار شاهانه: تلفات نبرد بعدی نصف و سپر شهر فعال می‌شود", "price": 2000000, "lvl": 1},
    "darius3": {"name": "👑 داریوش سوم", "dyn": "achaemenid", "dyn_name": "هخامنشی", "title": "آخرین شاهنشاه هخامنشی", "desc": "حمله +۲٪، دفاع +۱۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.02, "def": 1.18, "special": "دیوار شاهانه: تلفات نبرد بعدی نصف و سپر شهر فعال می‌شود", "price": 2000000, "lvl": 1},
    "arsaces1": {"name": "🏹 ارشک یکم", "dyn": "parthian", "dyn_name": "اشکانی", "title": "بنیان‌گذار اشکانیان", "desc": "حمله +۴۰٪، دفاع +۲٪، درآمد طلا +۵٪", "gold": 1.05, "atk": 1.4, "def": 1.02, "special": "یورش شاهانه: قدرت حمله در نبرد بعدی جهش می‌کند", "price": 50000000, "lvl": 20},
    "tiridates1": {"name": "🏹 تیرداد یکم", "dyn": "parthian", "dyn_name": "اشکانی", "title": "شاه اشکانی", "desc": "حمله +۲٪، دفاع +۱۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.02, "def": 1.18, "special": "دیوار شاهانه: تلفات نبرد بعدی نصف و سپر شهر فعال می‌شود", "price": 2000000, "lvl": 1},
    "phraates1": {"name": "🏹 فرهاد یکم", "dyn": "parthian", "dyn_name": "اشکانی", "title": "شاه اشکانی", "desc": "حمله +۱۸٪، دفاع -۲٪", "gold": 1.0, "atk": 1.18, "def": 0.98, "special": "یورش شاهانه: قدرت حمله در نبرد بعدی جهش می‌کند", "price": 2000000, "lvl": 1},
    "mithridates1": {"name": "🏹 مهرداد یکم", "dyn": "parthian", "dyn_name": "اشکانی", "title": "بنیان‌گذار امپراتوری اشکانی", "desc": "حمله +۴۰٪، دفاع +۲٪، درآمد طلا +۵٪", "gold": 1.05, "atk": 1.4, "def": 1.02, "special": "یورش شاهانه: قدرت حمله در نبرد بعدی جهش می‌کند", "price": 50000000, "lvl": 20},
    "phraates2": {"name": "🏹 فرهاد دوم", "dyn": "parthian", "dyn_name": "اشکانی", "title": "شاه اشکانی", "desc": "حمله +۱۸٪، دفاع -۲٪", "gold": 1.0, "atk": 1.18, "def": 0.98, "special": "یورش شاهانه: قدرت حمله در نبرد بعدی جهش می‌کند", "price": 2000000, "lvl": 1},
    "artabanus2": {"name": "🏹 اردوان دوم", "dyn": "parthian", "dyn_name": "اشکانی", "title": "شاه اشکانی", "desc": "حمله +۵٪، دفاع +۲۸٪، درآمد طلا +۵٪", "gold": 1.05, "atk": 1.05, "def": 1.28, "special": "دیوار شاهانه: تلفات نبرد بعدی نصف و سپر شهر فعال می‌شود", "price": 12000000, "lvl": 8},
    "mithridates2": {"name": "🏹 مهرداد دوم", "dyn": "parthian", "dyn_name": "اشکانی", "title": "شاهنشاه اشکانی", "desc": "حمله +۲۵٪، دفاع +۲۵٪، درآمد طلا +۲۰٪", "gold": 1.2, "atk": 1.25, "def": 1.25, "special": "فرمان شاهانه: حمله، دفاع و درآمد هم‌زمان بالا می‌رود", "price": 50000000, "lvl": 20},
    "gotarzes1": {"name": "🏹 گودرز یکم", "dyn": "parthian", "dyn_name": "اشکانی", "title": "شاه اشکانی", "desc": "حمله +۸٪، دفاع +۸٪، درآمد طلا +۶٪", "gold": 1.06, "atk": 1.08, "def": 1.08, "special": "فرمان شاهانه: حمله، دفاع و درآمد هم‌زمان بالا می‌رود", "price": 2000000, "lvl": 1},
    "orodes2": {"name": "🏹 ارد دوم", "dyn": "parthian", "dyn_name": "اشکانی", "title": "پیروز نبرد حران", "desc": "حمله +۲۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.28, "def": 1.0, "special": "یورش شاهانه: قدرت حمله در نبرد بعدی جهش می‌کند", "price": 12000000, "lvl": 8},
    "phraates4": {"name": "🏹 فرهاد چهارم", "dyn": "parthian", "dyn_name": "اشکانی", "title": "شاه اشکانی", "desc": "حمله +۵٪، دفاع +۲۸٪، درآمد طلا +۵٪", "gold": 1.05, "atk": 1.05, "def": 1.28, "special": "دیوار شاهانه: تلفات نبرد بعدی نصف و سپر شهر فعال می‌شود", "price": 12000000, "lvl": 8},
    "artabanus3": {"name": "🏹 اردوان سوم", "dyn": "parthian", "dyn_name": "اشکانی", "title": "شاه اشکانی", "desc": "حمله +۱۵٪، دفاع +۱۵٪، درآمد طلا +۱۲٪", "gold": 1.12, "atk": 1.15, "def": 1.15, "special": "فرمان شاهانه: حمله، دفاع و درآمد هم‌زمان بالا می‌رود", "price": 12000000, "lvl": 8},
    "vologases1": {"name": "🏹 بلاش یکم", "dyn": "parthian", "dyn_name": "اشکانی", "title": "شاه اشکانی", "desc": "حمله +۱۵٪، دفاع +۱۵٪، درآمد طلا +۱۲٪", "gold": 1.12, "atk": 1.15, "def": 1.15, "special": "فرمان شاهانه: حمله، دفاع و درآمد هم‌زمان بالا می‌رود", "price": 12000000, "lvl": 8},
    "khosrow_parth": {"name": "🏹 خسرو اشکانی", "dyn": "parthian", "dyn_name": "اشکانی", "title": "شاه اشکانی", "desc": "دفاع +۲٪، درآمد طلا +۱۵٪", "gold": 1.15, "atk": 1.0, "def": 1.02, "special": "خزانهٔ شاهانه: منابع عظیم به خزانهٔ امپراتوری می‌ریزد", "price": 2000000, "lvl": 1},
    "vologases4": {"name": "🏹 بلاش چهارم", "dyn": "parthian", "dyn_name": "اشکانی", "title": "شاه اشکانی", "desc": "حمله +۲٪، دفاع +۱۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.02, "def": 1.18, "special": "دیوار شاهانه: تلفات نبرد بعدی نصف و سپر شهر فعال می‌شود", "price": 2000000, "lvl": 1},
    "artabanus4": {"name": "🏹 اردوان چهارم", "dyn": "parthian", "dyn_name": "اشکانی", "title": "آخرین شاه اشکانی", "desc": "حمله +۲٪، دفاع +۱۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.02, "def": 1.18, "special": "دیوار شاهانه: تلفات نبرد بعدی نصف و سپر شهر فعال می‌شود", "price": 2000000, "lvl": 1},
    "ardashir1": {"name": "🔥 اردشیر بابکان", "dyn": "sasanian", "dyn_name": "ساسانی", "title": "بنیان‌گذار ساسانیان", "desc": "حمله +۴۰٪، دفاع +۲٪، درآمد طلا +۵٪", "gold": 1.05, "atk": 1.4, "def": 1.02, "special": "یورش شاهانه: قدرت حمله در نبرد بعدی جهش می‌کند", "price": 50000000, "lvl": 20},
    "shapur1": {"name": "🔥 شاپور یکم", "dyn": "sasanian", "dyn_name": "ساسانی", "title": "اسیرکنندهٔ امپراتور روم", "desc": "حمله +۴۰٪، دفاع +۲٪، درآمد طلا +۵٪", "gold": 1.05, "atk": 1.4, "def": 1.02, "special": "یورش شاهانه: قدرت حمله در نبرد بعدی جهش می‌کند", "price": 50000000, "lvl": 20},
    "hormizd1": {"name": "🔥 هرمز یکم", "dyn": "sasanian", "dyn_name": "ساسانی", "title": "شاهنشاه ساسانی", "desc": "حمله +۸٪، دفاع +۸٪، درآمد طلا +۶٪", "gold": 1.06, "atk": 1.08, "def": 1.08, "special": "فرمان شاهانه: حمله، دفاع و درآمد هم‌زمان بالا می‌رود", "price": 2000000, "lvl": 1},
    "bahram1": {"name": "🔥 بهرام یکم", "dyn": "sasanian", "dyn_name": "ساسانی", "title": "شاهنشاه ساسانی", "desc": "حمله +۲٪، دفاع +۱۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.02, "def": 1.18, "special": "دیوار شاهانه: تلفات نبرد بعدی نصف و سپر شهر فعال می‌شود", "price": 2000000, "lvl": 1},
    "narseh": {"name": "🔥 نرسی", "dyn": "sasanian", "dyn_name": "ساسانی", "title": "شاهنشاه ساسانی", "desc": "حمله +۱۵٪، دفاع +۱۵٪، درآمد طلا +۱۲٪", "gold": 1.12, "atk": 1.15, "def": 1.15, "special": "فرمان شاهانه: حمله، دفاع و درآمد هم‌زمان بالا می‌رود", "price": 12000000, "lvl": 8},
    "hormizd2": {"name": "🔥 هرمز دوم", "dyn": "sasanian", "dyn_name": "ساسانی", "title": "شاهنشاه ساسانی", "desc": "حمله +۲٪، دفاع +۱۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.02, "def": 1.18, "special": "دیوار شاهانه: تلفات نبرد بعدی نصف و سپر شهر فعال می‌شود", "price": 2000000, "lvl": 1},
    "shapur2": {"name": "🔥 شاپور دوم", "dyn": "sasanian", "dyn_name": "ساسانی", "title": "شاهنشاه بزرگ ساسانی", "desc": "حمله +۴۰٪، دفاع +۲٪، درآمد طلا +۵٪", "gold": 1.05, "atk": 1.4, "def": 1.02, "special": "یورش شاهانه: قدرت حمله در نبرد بعدی جهش می‌کند", "price": 50000000, "lvl": 20},
    "ardashir2": {"name": "🔥 اردشیر دوم", "dyn": "sasanian", "dyn_name": "ساسانی", "title": "شاهنشاه ساسانی", "desc": "حمله +۸٪، دفاع +۸٪، درآمد طلا +۶٪", "gold": 1.06, "atk": 1.08, "def": 1.08, "special": "فرمان شاهانه: حمله، دفاع و درآمد هم‌زمان بالا می‌رود", "price": 2000000, "lvl": 1},
    "shapur3": {"name": "🔥 شاپور سوم", "dyn": "sasanian", "dyn_name": "ساسانی", "title": "شاهنشاه ساسانی", "desc": "دفاع +۲٪، درآمد طلا +۱۵٪", "gold": 1.15, "atk": 1.0, "def": 1.02, "special": "خزانهٔ شاهانه: منابع عظیم به خزانهٔ امپراتوری می‌ریزد", "price": 2000000, "lvl": 1},
    "bahram4": {"name": "🔥 بهرام چهارم", "dyn": "sasanian", "dyn_name": "ساسانی", "title": "شاهنشاه ساسانی", "desc": "حمله +۲٪، دفاع +۱۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.02, "def": 1.18, "special": "دیوار شاهانه: تلفات نبرد بعدی نصف و سپر شهر فعال می‌شود", "price": 2000000, "lvl": 1},
    "yazdegerd1": {"name": "🔥 یزدگرد یکم", "dyn": "sasanian", "dyn_name": "ساسانی", "title": "شاهنشاه صلح‌جو", "desc": "حمله +۵٪، دفاع +۵٪، درآمد طلا +۲۵٪", "gold": 1.25, "atk": 1.05, "def": 1.05, "special": "خزانهٔ شاهانه: منابع عظیم به خزانهٔ امپراتوری می‌ریزد", "price": 12000000, "lvl": 8},
    "bahram_gur": {"name": "🔥 بهرام گور", "dyn": "sasanian", "dyn_name": "ساسانی", "title": "شاهنشاه شکارچی", "desc": "حمله +۲۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.28, "def": 1.0, "special": "یورش شاهانه: قدرت حمله در نبرد بعدی جهش می‌کند", "price": 12000000, "lvl": 8},
    "yazdegerd2": {"name": "🔥 یزدگرد دوم", "dyn": "sasanian", "dyn_name": "ساسانی", "title": "شاهنشاه ساسانی", "desc": "حمله +۲٪، دفاع +۱۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.02, "def": 1.18, "special": "دیوار شاهانه: تلفات نبرد بعدی نصف و سپر شهر فعال می‌شود", "price": 2000000, "lvl": 1},
    "peroz1": {"name": "🔥 پیروز یکم", "dyn": "sasanian", "dyn_name": "ساسانی", "title": "شاهنشاه ساسانی", "desc": "حمله +۱۸٪، دفاع -۲٪", "gold": 1.0, "atk": 1.18, "def": 0.98, "special": "یورش شاهانه: قدرت حمله در نبرد بعدی جهش می‌کند", "price": 2000000, "lvl": 1},
    "balash": {"name": "🔥 بلاش ساسانی", "dyn": "sasanian", "dyn_name": "ساسانی", "title": "شاهنشاه ساسانی", "desc": "دفاع +۲٪، درآمد طلا +۱۵٪", "gold": 1.15, "atk": 1.0, "def": 1.02, "special": "خزانهٔ شاهانه: منابع عظیم به خزانهٔ امپراتوری می‌ریزد", "price": 2000000, "lvl": 1},
    "kavad1": {"name": "🔥 قباد یکم", "dyn": "sasanian", "dyn_name": "ساسانی", "title": "شاهنشاه اصلاح‌گر", "desc": "حمله +۵٪، دفاع +۵٪، درآمد طلا +۲۵٪", "gold": 1.25, "atk": 1.05, "def": 1.05, "special": "خزانهٔ شاهانه: منابع عظیم به خزانهٔ امپراتوری می‌ریزد", "price": 12000000, "lvl": 8},
    "khosrow1": {"name": "🔥 خسرو انوشیروان", "dyn": "sasanian", "dyn_name": "ساسانی", "title": "شاهنشاه دادگر", "desc": "حمله +۲۵٪، دفاع +۲۵٪، درآمد طلا +۲۰٪", "gold": 1.2, "atk": 1.25, "def": 1.25, "special": "فرمان شاهانه: حمله، دفاع و درآمد هم‌زمان بالا می‌رود", "price": 50000000, "lvl": 20},
    "hormizd4": {"name": "🔥 هرمز چهارم", "dyn": "sasanian", "dyn_name": "ساسانی", "title": "شاهنشاه ساسانی", "desc": "حمله +۲٪، دفاع +۱۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.02, "def": 1.18, "special": "دیوار شاهانه: تلفات نبرد بعدی نصف و سپر شهر فعال می‌شود", "price": 2000000, "lvl": 1},
    "khosrow2": {"name": "🔥 خسرو پرویز", "dyn": "sasanian", "dyn_name": "ساسانی", "title": "شاهنشاه پرشکوه", "desc": "حمله +۱۰٪، دفاع +۱۰٪، درآمد طلا +۳۸٪", "gold": 1.38, "atk": 1.1, "def": 1.1, "special": "خزانهٔ شاهانه: منابع عظیم به خزانهٔ امپراتوری می‌ریزد", "price": 50000000, "lvl": 20},
    "kavad2": {"name": "🔥 قباد دوم", "dyn": "sasanian", "dyn_name": "ساسانی", "title": "شاهنشاه ساسانی", "desc": "حمله +۸٪، دفاع +۸٪، درآمد طلا +۶٪", "gold": 1.06, "atk": 1.08, "def": 1.08, "special": "فرمان شاهانه: حمله، دفاع و درآمد هم‌زمان بالا می‌رود", "price": 2000000, "lvl": 1},
    "ardashir3": {"name": "🔥 اردشیر سوم", "dyn": "sasanian", "dyn_name": "ساسانی", "title": "شاهنشاه ساسانی", "desc": "حمله +۲٪، دفاع +۱۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.02, "def": 1.18, "special": "دیوار شاهانه: تلفات نبرد بعدی نصف و سپر شهر فعال می‌شود", "price": 2000000, "lvl": 1},
    "yazdegerd3": {"name": "🔥 یزدگرد سوم", "dyn": "sasanian", "dyn_name": "ساسانی", "title": "آخرین شاهنشاه ساسانی", "desc": "حمله +۲٪، دفاع +۱۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.02, "def": 1.18, "special": "دیوار شاهانه: تلفات نبرد بعدی نصف و سپر شهر فعال می‌شود", "price": 2000000, "lvl": 1},
    "ismail1": {"name": "🕌 شاه اسماعیل یکم", "dyn": "safavid", "dyn_name": "صفویه", "title": "بنیان‌گذار صفویه", "desc": "حمله +۴۰٪، دفاع +۲٪، درآمد طلا +۵٪", "gold": 1.05, "atk": 1.4, "def": 1.02, "special": "یورش شاهانه: قدرت حمله در نبرد بعدی جهش می‌کند", "price": 50000000, "lvl": 20},
    "tahmasp1": {"name": "🕌 شاه تهماسب یکم", "dyn": "safavid", "dyn_name": "صفویه", "title": "نگهبان ایران صفوی", "desc": "حمله +۵٪، دفاع +۲۸٪، درآمد طلا +۵٪", "gold": 1.05, "atk": 1.05, "def": 1.28, "special": "دیوار شاهانه: تلفات نبرد بعدی نصف و سپر شهر فعال می‌شود", "price": 12000000, "lvl": 8},
    "ismail2": {"name": "🕌 شاه اسماعیل دوم", "dyn": "safavid", "dyn_name": "صفویه", "title": "شاه صفوی", "desc": "حمله +۱۸٪، دفاع -۲٪", "gold": 1.0, "atk": 1.18, "def": 0.98, "special": "یورش شاهانه: قدرت حمله در نبرد بعدی جهش می‌کند", "price": 2000000, "lvl": 1},
    "mohammad_khodabanda": {"name": "🕌 محمد خدابنده", "dyn": "safavid", "dyn_name": "صفویه", "title": "شاه صفوی", "desc": "دفاع +۲٪، درآمد طلا +۱۵٪", "gold": 1.15, "atk": 1.0, "def": 1.02, "special": "خزانهٔ شاهانه: منابع عظیم به خزانهٔ امپراتوری می‌ریزد", "price": 2000000, "lvl": 1},
    "abbas": {"name": "🕌 شاه عباس بزرگ", "dyn": "safavid", "dyn_name": "صفویه", "title": "سازندهٔ سپاه مدرن", "desc": "حمله +۲۰٪، دفاع +۲۵٪، درآمد طلا +۱۵٪", "gold": 1.15, "atk": 1.2, "def": 1.25, "special": "سپر اصفهان: تلفات نبرد نصف و سپر شهر فعال می‌شود", "price": 50000000, "lvl": 20},
    "safi": {"name": "🕌 شاه صفی", "dyn": "safavid", "dyn_name": "صفویه", "title": "شاه صفوی", "desc": "حمله +۲٪، دفاع +۱۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.02, "def": 1.18, "special": "دیوار شاهانه: تلفات نبرد بعدی نصف و سپر شهر فعال می‌شود", "price": 2000000, "lvl": 1},
    "abbas2": {"name": "🕌 شاه عباس دوم", "dyn": "safavid", "dyn_name": "صفویه", "title": "شاه صفوی", "desc": "حمله +۱۵٪، دفاع +۱۵٪، درآمد طلا +۱۲٪", "gold": 1.12, "atk": 1.15, "def": 1.15, "special": "فرمان شاهانه: حمله، دفاع و درآمد هم‌زمان بالا می‌رود", "price": 12000000, "lvl": 8},
    "suleiman_saf": {"name": "🕌 شاه سلیمان صفوی", "dyn": "safavid", "dyn_name": "صفویه", "title": "شاه صفوی", "desc": "دفاع +۲٪، درآمد طلا +۱۵٪", "gold": 1.15, "atk": 1.0, "def": 1.02, "special": "خزانهٔ شاهانه: منابع عظیم به خزانهٔ امپراتوری می‌ریزد", "price": 2000000, "lvl": 1},
    "sultan_husayn": {"name": "🕌 سلطان حسین", "dyn": "safavid", "dyn_name": "صفویه", "title": "شاه صفوی", "desc": "دفاع +۲٪، درآمد طلا +۱۵٪", "gold": 1.15, "atk": 1.0, "def": 1.02, "special": "خزانهٔ شاهانه: منابع عظیم به خزانهٔ امپراتوری می‌ریزد", "price": 2000000, "lvl": 1},
    "tahmasp2": {"name": "🕌 شاه تهماسب دوم", "dyn": "safavid", "dyn_name": "صفویه", "title": "شاه صفوی", "desc": "حمله +۲٪، دفاع +۱۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.02, "def": 1.18, "special": "دیوار شاهانه: تلفات نبرد بعدی نصف و سپر شهر فعال می‌شود", "price": 2000000, "lvl": 1},
    "abbas3": {"name": "🕌 شاه عباس سوم", "dyn": "safavid", "dyn_name": "صفویه", "title": "آخرین شاه صفوی", "desc": "حمله +۲٪، دفاع +۱۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.02, "def": 1.18, "special": "دیوار شاهانه: تلفات نبرد بعدی نصف و سپر شهر فعال می‌شود", "price": 2000000, "lvl": 1},
    "nader": {"name": "⚔️ نادرشاه افشار", "dyn": "afsharid", "dyn_name": "افشاریه", "title": "فاتح دهلی", "desc": "حمله +۳۵٪، غنیمت +۲۰٪", "gold": 1.0, "atk": 1.35, "def": 0.95, "special": "یورش افشاری: خسارت مرحله اول دو برابر", "price": 0, "lvl": 1},
    "adel_shah": {"name": "⚔️ عادل‌شاه افشار", "dyn": "afsharid", "dyn_name": "افشاریه", "title": "شاه افشاری", "desc": "حمله +۸٪، دفاع +۸٪، درآمد طلا +۶٪", "gold": 1.06, "atk": 1.08, "def": 1.08, "special": "فرمان شاهانه: حمله، دفاع و درآمد هم‌زمان بالا می‌رود", "price": 2000000, "lvl": 1},
    "ebrahim_shah": {"name": "⚔️ ابراهیم‌شاه افشار", "dyn": "afsharid", "dyn_name": "افشاریه", "title": "شاه افشاری", "desc": "حمله +۱۸٪، دفاع -۲٪", "gold": 1.0, "atk": 1.18, "def": 0.98, "special": "یورش شاهانه: قدرت حمله در نبرد بعدی جهش می‌کند", "price": 2000000, "lvl": 1},
    "shahrokh": {"name": "⚔️ شاهرخ افشار", "dyn": "afsharid", "dyn_name": "افشاریه", "title": "شاه افشاری", "desc": "حمله +۲٪، دفاع +۱۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.02, "def": 1.18, "special": "دیوار شاهانه: تلفات نبرد بعدی نصف و سپر شهر فعال می‌شود", "price": 2000000, "lvl": 1},
    "karim_khan": {"name": "🌿 کریم‌خان زند", "dyn": "zand", "dyn_name": "زندیه", "title": "وکیل‌الرعایا", "desc": "حمله +۱۰٪، دفاع +۱۰٪، درآمد طلا +۳۸٪", "gold": 1.38, "atk": 1.1, "def": 1.1, "special": "خزانهٔ شاهانه: منابع عظیم به خزانهٔ امپراتوری می‌ریزد", "price": 50000000, "lvl": 20},
    "abolfath_khan": {"name": "🌿 ابوالفتح‌خان زند", "dyn": "zand", "dyn_name": "زندیه", "title": "شاه زند", "desc": "حمله +۸٪، دفاع +۸٪، درآمد طلا +۶٪", "gold": 1.06, "atk": 1.08, "def": 1.08, "special": "فرمان شاهانه: حمله، دفاع و درآمد هم‌زمان بالا می‌رود", "price": 2000000, "lvl": 1},
    "mohammad_ali_khan": {"name": "🌿 محمدعلی‌خان زند", "dyn": "zand", "dyn_name": "زندیه", "title": "شاه زند", "desc": "دفاع +۲٪، درآمد طلا +۱۵٪", "gold": 1.15, "atk": 1.0, "def": 1.02, "special": "خزانهٔ شاهانه: منابع عظیم به خزانهٔ امپراتوری می‌ریزد", "price": 2000000, "lvl": 1},
    "sadegh_khan": {"name": "🌿 صادق‌خان زند", "dyn": "zand", "dyn_name": "زندیه", "title": "شاه زند", "desc": "حمله +۲٪، دفاع +۱۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.02, "def": 1.18, "special": "دیوار شاهانه: تلفات نبرد بعدی نصف و سپر شهر فعال می‌شود", "price": 2000000, "lvl": 1},
    "alimorad_khan": {"name": "🌿 علیمرادخان زند", "dyn": "zand", "dyn_name": "زندیه", "title": "شاه زند", "desc": "حمله +۲۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.28, "def": 1.0, "special": "یورش شاهانه: قدرت حمله در نبرد بعدی جهش می‌کند", "price": 12000000, "lvl": 8},
    "jafar_khan": {"name": "🌿 جعفرخان زند", "dyn": "zand", "dyn_name": "زندیه", "title": "شاه زند", "desc": "حمله +۸٪، دفاع +۸٪، درآمد طلا +۶٪", "gold": 1.06, "atk": 1.08, "def": 1.08, "special": "فرمان شاهانه: حمله، دفاع و درآمد هم‌زمان بالا می‌رود", "price": 2000000, "lvl": 1},
    "lotfali_khan": {"name": "🌿 لطفعلی‌خان زند", "dyn": "zand", "dyn_name": "زندیه", "title": "آخرین شاه زند", "desc": "حمله +۲۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.28, "def": 1.0, "special": "یورش شاهانه: قدرت حمله در نبرد بعدی جهش می‌کند", "price": 12000000, "lvl": 8},
    "agha_mohammad": {"name": "🦁 آقامحمدخان قاجار", "dyn": "qajar", "dyn_name": "قاجاریه", "title": "بنیان‌گذار قاجاریه", "desc": "حمله +۴۰٪، دفاع +۲٪، درآمد طلا +۵٪", "gold": 1.05, "atk": 1.4, "def": 1.02, "special": "یورش شاهانه: قدرت حمله در نبرد بعدی جهش می‌کند", "price": 50000000, "lvl": 20},
    "fathali": {"name": "🦁 فتحعلی‌شاه", "dyn": "qajar", "dyn_name": "قاجاریه", "title": "شاه قاجار", "desc": "حمله +۵٪، دفاع +۵٪، درآمد طلا +۲۵٪", "gold": 1.25, "atk": 1.05, "def": 1.05, "special": "خزانهٔ شاهانه: منابع عظیم به خزانهٔ امپراتوری می‌ریزد", "price": 12000000, "lvl": 8},
    "mohammad_shah_q": {"name": "🦁 محمدشاه قاجار", "dyn": "qajar", "dyn_name": "قاجاریه", "title": "شاه قاجار", "desc": "حمله +۸٪، دفاع +۸٪، درآمد طلا +۶٪", "gold": 1.06, "atk": 1.08, "def": 1.08, "special": "فرمان شاهانه: حمله، دفاع و درآمد هم‌زمان بالا می‌رود", "price": 2000000, "lvl": 1},
    "naser": {"name": "🦁 ناصرالدین‌شاه", "dyn": "qajar", "dyn_name": "قاجاریه", "title": "شاه صاحبقران", "desc": "حمله +۱۰٪، دفاع +۱۰٪، درآمد طلا +۳۸٪", "gold": 1.38, "atk": 1.1, "def": 1.1, "special": "خزانهٔ شاهانه: منابع عظیم به خزانهٔ امپراتوری می‌ریزد", "price": 50000000, "lvl": 20},
    "mozaffar": {"name": "🦁 مظفرالدین‌شاه", "dyn": "qajar", "dyn_name": "قاجاریه", "title": "شاه مشروطه", "desc": "حمله +۵٪، دفاع +۵٪، درآمد طلا +۲۵٪", "gold": 1.25, "atk": 1.05, "def": 1.05, "special": "خزانهٔ شاهانه: منابع عظیم به خزانهٔ امپراتوری می‌ریزد", "price": 12000000, "lvl": 8},
    "mohammad_ali_q": {"name": "🦁 محمدعلی‌شاه", "dyn": "qajar", "dyn_name": "قاجاریه", "title": "شاه قاجار", "desc": "حمله +۲٪، دفاع +۱۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.02, "def": 1.18, "special": "دیوار شاهانه: تلفات نبرد بعدی نصف و سپر شهر فعال می‌شود", "price": 2000000, "lvl": 1},
    "ahmad_shah": {"name": "🦁 احمدشاه قاجار", "dyn": "qajar", "dyn_name": "قاجاریه", "title": "آخرین شاه قاجار", "desc": "حمله +۲٪، دفاع +۱۸٪، درآمد طلا +۲٪", "gold": 1.02, "atk": 1.02, "def": 1.18, "special": "دیوار شاهانه: تلفات نبرد بعدی نصف و سپر شهر فعال می‌شود", "price": 2000000, "lvl": 1},
    "reza_shah": {"name": "☀️ رضاشاه پهلوی", "dyn": "pahlavi", "dyn_name": "پهلوی", "title": "بنیان‌گذار پهلوی", "desc": "حمله +۲۵٪، دفاع +۲۵٪، درآمد طلا +۲۰٪", "gold": 1.2, "atk": 1.25, "def": 1.25, "special": "فرمان شاهانه: حمله، دفاع و درآمد هم‌زمان بالا می‌رود", "price": 50000000, "lvl": 20},
    "mohammad_reza": {"name": "☀️ محمدرضاشاه پهلوی", "dyn": "pahlavi", "dyn_name": "پهلوی", "title": "شاهنشاه آریامهر", "desc": "حمله +۱۰٪، دفاع +۱۰٪، درآمد طلا +۳۸٪", "gold": 1.38, "atk": 1.1, "def": 1.1, "special": "خزانهٔ شاهانه: منابع عظیم به خزانهٔ امپراتوری می‌ریزد", "price": 50000000, "lvl": 20},
    "napoleon": {"name": "🌍 ناپلئون", "dyn": "world", "dyn_name": "فرماندهان جهانی", "title": "امپراتور فرانسه", "desc": "حمله +۲۰٪، دفاع +۲۰٪", "gold": 1.05, "atk": 1.2, "def": 1.2, "special": "توپخانه سلطنتی: پدافند دشمن را خاموش می‌کند", "price": 0, "lvl": 1},
    "alex": {"name": "🌍 اسکندر", "dyn": "world", "dyn_name": "فرماندهان جهانی", "title": "فاتح شرق", "desc": "تجربه +۵۰٪، سرعت تصرف بالا", "gold": 1.0, "atk": 1.15, "def": 1.0, "special": "فتح سریع: شهر تصرف‌شده بلافاصله درآمد می‌دهد", "price": 0, "lvl": 1},
    "genghis": {"name": "🌍 چنگیزخان", "dyn": "world", "dyn_name": "فرماندهان جهانی", "title": "خان مغول", "desc": "حمله +۴۵٪، دفاع -۱۰٪", "gold": 0.95, "atk": 1.45, "def": 0.9, "special": "موج مغول: تلفات دشمن +۵۰٪", "price": 0, "lvl": 1},
    "saladin": {"name": "🌍 صلاح‌الدین", "dyn": "world", "dyn_name": "فرماندهان جهانی", "title": "فاتح قدس", "desc": "دفاع +۴۰٪، سپر ارزان‌تر", "gold": 1.1, "atk": 1.0, "def": 1.4, "special": "دیوار ایمان: یک حمله دشمن را کامل دفع می‌کند", "price": 0, "lvl": 1},
}
FREE_COMMANDERS = [k for k, c in COMMANDERS.items() if not c["price"]]
BUILDINGS = {
    "farm":     {"name": "🌾 مزرعه", "res": "food", "base": 400, "prod": 120},
    "mine":     {"name": "⛏ معدن آهن", "res": "iron", "base": 600, "prod": 90},
    "oil":      {"name": "🛢 پالایشگاه نفت", "res": "oil", "base": 1500, "prod": 55},
    "market_b": {"name": "🏪 بازار بزرگ", "res": "gold", "base": 1000, "prod": 200},
    "barracks": {"name": "🏕 سربازخانه", "res": None, "base": 800, "prod": 0},
    "factory":  {"name": "🏭 کارخانه تسلیحات", "res": None, "base": 2500, "prod": 0},
    "airdef":   {"name": "🚀 پدافند هوایی", "res": None, "base": 3000, "prod": 0},
    "wall":     {"name": "🧱 دیوار دفاعی", "res": None, "base": 1200, "prod": 0},
    "lab":      {"name": "🔬 آزمایشگاه تحقیق", "res": None, "base": 4000, "prod": 0},
    "bank":     {"name": "🏦 بانک مرکزی", "res": "gold", "base": 8000, "prod": 500},
}
UNITS = {
    "infantry": {"name": "🪖 پیاده‌نظام", "atk": 10, "def": 8, "cost": {"gold": 100, "food": 50}},
    "tank":     {"name": "🛡 تانک", "atk": 60, "def": 55, "cost": {"gold": 800, "iron": 120, "oil": 40}},
    "drone":    {"name": "🛸 پهپاد", "atk": 45, "def": 10, "cost": {"gold": 600, "iron": 60}},
    "jet":      {"name": "✈️ جنگنده", "atk": 150, "def": 60, "cost": {"gold": 3000, "iron": 200, "oil": 150}},
    "missile":  {"name": "🚀 موشک بالستیک", "atk": 400, "def": 0, "cost": {"gold": 6000, "iron": 300, "oil": 200}},
    "sam":      {"name": "🎯 پدافند ضد B-2", "atk": 20, "def": 220, "cost": {"gold": 4000, "iron": 250}},
    # جنگنده‌ها
    "f14":  {"name": "🛩 F-14 تامکت", "atk": 320, "def": 140, "cat": "fighter", "cost": {"gold": 9000, "iron": 400, "oil": 300}},
    "f15":  {"name": "🛩 F-15 ایگل", "atk": 420, "def": 180, "cat": "fighter", "cost": {"gold": 14000, "iron": 550, "oil": 400}},
    "f16":  {"name": "🛩 F-16 فالکون", "atk": 360, "def": 150, "cat": "fighter", "cost": {"gold": 11000, "iron": 450, "oil": 350}},
    "f35":  {"name": "🛩 F-35 لایتنینگ", "atk": 650, "def": 300, "cat": "fighter", "cost": {"gold": 30000, "iron": 900, "oil": 600}},
    "su35": {"name": "🛩 سوخو-35", "atk": 520, "def": 230, "cat": "fighter", "cost": {"gold": 20000, "iron": 700, "oil": 500}},
    "mig29":{"name": "🛩 میگ-29", "atk": 300, "def": 130, "cat": "fighter", "cost": {"gold": 8000, "iron": 380, "oil": 280}},
    # بمب‌افکن‌ها
    "b2":   {"name": "🦇 B-2 اسپیریت", "atk": 1500, "def": 200, "cat": "bomber", "cost": {"gold": 90000, "iron": 2000, "oil": 1500}},
    "b52":  {"name": "✈️ B-52 استراتوفورترس", "atk": 1100, "def": 150, "cat": "bomber", "cost": {"gold": 60000, "iron": 1600, "oil": 1800}},
    "tu160":{"name": "🦢 توپولف-160", "atk": 1300, "def": 180, "cat": "bomber", "cost": {"gold": 75000, "iron": 1800, "oil": 1600}},
    # موشک‌ها
    "cruise":   {"name": "🚀 موشک کروز", "atk": 700, "def": 0, "cat": "missile_t", "cost": {"gold": 12000, "iron": 500, "oil": 300}},
    "hypersonic":{"name": "⚡ موشک هایپرسونیک", "atk": 1600, "def": 0, "cat": "missile_t", "cost": {"gold": 45000, "iron": 1200, "oil": 700}},
    "antiship": {"name": "🚢 موشک ضدکشتی", "atk": 800, "def": 50, "cat": "missile_t", "cost": {"gold": 15000, "iron": 600, "oil": 350}},
    # پدافندها
    "iron_dome":{"name": "🛡 گنبد آهنین", "atk": 60, "def": 600, "cat": "airdef_t", "cost": {"gold": 25000, "iron": 1000}},
    "patriot":  {"name": "🎯 پاتریوت", "atk": 80, "def": 800, "cat": "airdef_t", "cost": {"gold": 35000, "iron": 1300}},
    "s400":     {"name": "🚀 S-400 تریومف", "atk": 100, "def": 1000, "cat": "airdef_t", "cost": {"gold": 50000, "iron": 1600}},
    "bavar373": {"name": "🇮🇷 باور-373", "atk": 90, "def": 900, "cat": "airdef_t", "cost": {"gold": 40000, "iron": 1400}},
    "tor":      {"name": "🎯 تور-M1", "atk": 50, "def": 450, "cat": "airdef_t", "cost": {"gold": 18000, "iron": 800}},
}
AIR_CATS = {"fighter": "🛩 جنگنده‌ها", "bomber": "🦇 بمب‌افکن‌ها",
            "missile_t": "🚀 موشک‌ها", "airdef_t": "🛡 پدافندها"}
RESEARCH = {
    "eco":   {"name": "📈 اقتصاد پیشرفته", "desc": "تولید همه منابع +۱۰٪ در هر سطح", "base": 5000},
    "mil":   {"name": "⚙️ فناوری نظامی", "desc": "قدرت حمله ارتش +۸٪ در هر سطح", "base": 6000},
    "armor": {"name": "🛡 زره کامپوزیتی", "desc": "دفاع ارتش +۸٪ در هر سطح", "base": 6000},
    "spy_t": {"name": "🕵 شبکه اطلاعاتی", "desc": "شانس جاسوسی و خرابکاری +۱۰٪ در هر سطح", "base": 4500},
    "med":   {"name": "🏥 پزشکی رزمی", "desc": "تلفات نبرد -۷٪ در هر سطح", "base": 5000},
}
NPC_CITIES = [
    ("روستای چاه‌بهار", 1, 800), ("بندر خرمشهر", 2, 2500), ("شهرک صنعتی ساوه", 3, 6000),
    ("قلعه الموت", 4, 14000), ("پایگاه هوایی دزفول", 5, 30000), ("جزیره کیش", 6, 65000),
    ("شهر زیرزمینی موشکی", 7, 140000), ("پایتخت سایه‌ها", 8, 300000),
    ("امپراتوری شن", 9, 650000), ("دژ کیومرث", 10, 1500000),
]
ALLIANCES = ["🦁 شیران پارس", "⚔️ تیغ خراسان", "🌊 موج خلیج", "🔥 آتش آذربایجان", "🏔 عقاب‌های البرز"]
NPC_PLAYERS = [
    ("سردار رستم", 38, 9_800_000_000), ("ملکه آناهیتا", 35, 7_400_000_000),
    ("ژنرال سورنا", 33, 5_900_000_000), ("شاهین تهران", 30, 4_200_000_000),
    ("کیومرث کون‌نژاد 🍑", 28, 3_100_000_000), ("دختر دریا", 25, 1_900_000_000),
    ("گرگ صحرا", 22, 1_100_000_000), ("امیرکبیر دوم", 19, 640_000_000),
]
ACHIEVEMENTS = [
    ("first_win", "🏅 اولین پیروزی", "اولین نبرد را ببر", 5000),
    ("conquer3", "🏰 فاتح سه شهر", "۳ شهر تصرف کن", 50000),
    ("rich", "💰 میلیاردر", "موجودی طلا به ۱ میلیارد برسد", 100000),
    ("army1k", "🎖 ارتش هزارنفره", "قدرت ارتش به ۱۰٬۰۰۰ برسد", 80000),
    ("spy_ok", "🕵 جاسوس حرفه‌ای", "۵ عملیات جاسوسی موفق", 60000),
    ("level10", "⭐ سطح ۱۰", "به لول ۱۰ برس", 40000),
    ("ally", "🤝 متحد", "عضو یک اتحاد شو", 10000),
    ("auction_win", "🔨 برنده حراج", "یک حراج را ببر", 70000),
]
EVENTS = [
    ("🛢 چاه نفت جدید کشف شد!", "oil", 4000), ("🌧 باران رحمت! محصول دو برابر شد", "food", 6000),
    ("📈 بورس ترکید!", "gold", 25000), ("⛏ رگه طلای آهن پیدا شد", "iron", 3000),
    ("🎉 جشن ملی! جمعیت شهر زیاد شد", "pop", 800), ("💸 تحریم بانکی! بخشی از طلا سوخت", "gold", -8000),
    ("🌪 طوفان شن به انبار غذا زد", "food", -3000),
]
TERROR_GROUPS = {
    "sepah":   {"name": "☠️ سپاه پاسداران", "price": 5_000_000, "power": 90, "risk": 0.35, "loot": 12_000_000,
                "desc": "حمله نیابتی سنگین"},
    "daesh":   {"name": "☠️ داعش", "price": 2_000_000, "power": 60, "risk": 0.50, "loot": 7_000_000,
                "desc": "ارزان و پرریسک"},
    "qaeda":   {"name": "☠️ القاعده", "price": 3_500_000, "power": 75, "risk": 0.45, "loot": 9_500_000,
                "desc": "مخفی و دقیق"},
}
SPY_GROUPS = {
    "mossad": {"name": "🕵 موساد", "price": 4_000_000, "chance": 0.85, "loot": 8_000_000,
               "desc": "بهترین جاسوس‌ها"},
    "cia":    {"name": "🕵 سیا (CIA)", "price": 3_000_000, "chance": 0.75, "loot": 6_000_000,
               "desc": "شنود و سرقت منابع"},
    "mi6":    {"name": "🕵 ام‌آی۶ (MI6)", "price": 2_500_000, "chance": 0.70, "loot": 5_000_000,
               "desc": "جاسوسی کلاسیک"},
}
ASSETS = {
    "steel":  {"name": "🏭 سهام فولاد فایتر", "base": 850},
    "petro":  {"name": "🧪 سهام پتروشیمی خلیج", "base": 2400},
    "auto":   {"name": "🚗 سهام خودروسازی سایپا‌موتور", "base": 320},
    "bank_s": {"name": "🏦 سهام بانک امپراتوری", "base": 1100},
    "coin":   {"name": "₿ فایترکوین (رمزارز)", "base": 45000},
    "dollar": {"name": "💵 دلار", "base": 92000},
    "gold_w": {"name": "🥇 طلای جهانی (انس)", "base": 2650},
    "brent":  {"name": "🛢 نفت برنت", "base": 78},
}
RES_FA = {"gold": "🪙 طلا", "food": "🌾 غذا", "iron": "⛏ آهن", "oil": "🛢 نفت", "pop": "👥 جمعیت", "gem": "💎 الماس"}

# ---------------------------------------------------------------- state
def load_state() -> dict:
    """Load state; a corrupt/half-written file falls back to the backup
    copy instead of crashing the bot or wiping progress."""
    for candidate in (STATE_PATH, STATE_PATH + ".bak"):
        try:
            if os.path.exists(candidate):
                with open(candidate, encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict) and isinstance(data.get("players"), dict):
                    data.setdefault("owner_id", OWNER_ID)
                    data.setdefault("offset", 0)
                    return data
        except Exception:
            print("state load failed for", os.path.basename(candidate), flush=True)
    return {"players": {}, "owner_id": OWNER_ID, "offset": 0, "auction": None, "season": 1}

STATE = load_state()
_LAST_PLAYERS = copy.deepcopy(STATE.get("players", {}))

def save() -> None:
    """Persist state; bump each changed player's sync_v (mini-app version)."""
    global _LAST_PLAYERS
    for uid, pl in STATE.get("players", {}).items():
        pl.setdefault("sync_v", 0)
        prev = _LAST_PLAYERS.get(uid)
        if prev is not None:
            cur = {k: v for k, v in pl.items() if k != "sync_v"}
            old = {k: v for k, v in prev.items() if k != "sync_v"}
            if cur != old:
                pl["sync_v"] = int(pl.get("sync_v", 0)) + 1
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(STATE, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    if os.path.exists(STATE_PATH):
        try:
            with open(STATE_PATH, "rb") as src, open(STATE_PATH + ".bak", "wb") as dst:
                dst.write(src.read())
        except Exception:
            pass
    os.replace(tmp, STATE_PATH)
    _LAST_PLAYERS = copy.deepcopy(STATE.get("players", {}))

def pop_target(p: dict) -> int:
    """Population a city of this size should have: level, workers, jobs,
    businesses, buildings, hospital and territory all attract people."""
    jobs = sum((p.get("jobs") or {}).values())
    props = sum((p.get("props") or {}).values())
    houses_pop = sum(HOUSES[k]["pop"] * int((p.get("houses") or {}).get(k, 0))
                     for k in HOUSES)
    bcount = sum((p.get("building_count") or {}).values())
    blevels = sum((p.get("buildings") or {}).values())
    return int(2000 + int(p.get("level", 1)) * 1000
               + int(p.get("workers", 0)) * 80 + jobs * 500 + props * 1000
               + bcount * 2000 + blevels * 500
               + int(p.get("hospital", 0)) * 3000
               + houses_pop
               + len(p.get("territory") or []) * 10000)

def effective_happiness(p: dict) -> int:
    bonus = sum(HOUSES[k]["happy"] * int((p.get("houses") or {}).get(k, 0))
                for k in HOUSES)
    return max(0, min(100, int(round(float(p.get("happiness", 70))
                                     + min(15.0, bonus)))))

def pop_growth_per_hour(p: dict) -> float:
    target = pop_target(p)
    pop = int(p.get("pop", 0))
    happy_factor = 0.3 + effective_happiness(p) / 100
    if pop < target:
        return max(5.0, (target - pop) * 0.03) * happy_factor
    return max(5.0, target * 0.0005) * happy_factor

def update_population(p: dict) -> None:
    """One-time migration for old cities stuck at the 3,000 starting pop,
    then steady growth toward pop_target scaled by happiness."""
    now = time.time()
    p.setdefault("pop", 3000)
    if not p.get("pop_migrated"):
        p["pop"] = max(int(p["pop"]), pop_target(p))
        p["pop_migrated"] = True
        p["pop_last"] = now
        return
    last = float(p.get("pop_last") or now)
    hours = min(24 * 7.0, max(0.0, (now - last) / 3600))
    p["pop_last"] = now
    if hours <= 0:
        return
    gained = pop_growth_per_hour(p) * hours
    target = pop_target(p)
    if p["pop"] < target:
        p["pop"] = int(min(target, p["pop"] + gained))
    else:
        p["pop"] = int(p["pop"] + gained)

def new_player(uid: int, name: str) -> dict:
    owner = is_owner(uid)
    STATE["owner_id"] = OWNER_ID
    p = {
        "id": uid, "name": name, "username": None, "city": "شهر من", "commander": None,
        "workers": 1000 if owner else 10, "worker_level": 1,
        "transfers_sent": 0, "transfers_received": 0,
        "gold_sent": 0, "gold_received": 0,
        "level": OWNER_LEVEL if owner else 1, "xp": 0,
        "gold": OWNER_GOLD if owner else 5_000_000,
        "food": 500000, "iron": 200000, "oil": 80000, "pop": 3000, "gem": 50 if owner else 10,
        "buildings": {k: (5 if owner else 1 if k in ("farm", "market_b") else 0) for k in BUILDINGS},
        "army": {k: (500 if owner and k == "infantry" else 50 if owner and k == "tank" else 0) for k in UNITS},
        "research": {k: 0 for k in RESEARCH},
        "territory": [], "alliance": None, "shield_until": 0,
        "wins": 0, "losses": 0, "spy_ok": 0, "revenge": [],
        "achievements": [], "bp_points": 0, "bp_claimed": [],
        "missions": {}, "mission_day": "", "mission_week": "",
        "building_count": {k: (1 if (5 if owner else 1 if k in ("farm", "market_b") else 0) else 0) for k in BUILDINGS},
        "loan": None, "bank_balance": 0, "portfolio": {}, "fund": 0, "fund_since": 0,
        "insurance_until": 0, "happiness": 70, "education": 0, "hospital": 0, "police": 0,
        "terror_ops": 0, "agency_ops": 0, "real_cd": {}, "jobs": {}, "sync_v": 0,
        "houses": {}, "houses_last_collect": time.time(),
        "last_collect": time.time(), "jobs_last_collect": time.time(),
        "props_last_collect": time.time(), "created": time.time(),
        "pop_migrated": True, "pop_last": time.time(),
    }
    p["pop"] = pop_target(p)
    STATE["players"][str(uid)] = p
    save()
    return p

def ensure_fields(p: dict) -> dict:
    """Migrate older player records in place; never resets progress."""
    STATE["owner_id"] = OWNER_ID
    owner = is_owner(p)
    if owner:
        p["level"] = max(int(p.get("level", OWNER_LEVEL)), OWNER_LEVEL)
    p.setdefault("username", None)
    p.setdefault("workers", 1000 if owner else 10)
    p.setdefault("worker_level", 1)
    p.setdefault("transfers_sent", 0)
    p.setdefault("transfers_received", 0)
    p.setdefault("gold_sent", 0)
    p.setdefault("gold_received", 0)
    if "building_count" not in p:
        p["building_count"] = {k: (1 if p["buildings"].get(k, 0) > 0 else 0) for k in BUILDINGS}
    for k in BUILDINGS:
        p["building_count"].setdefault(k, 1 if p["buildings"].get(k, 0) > 0 else 0)
        p["buildings"].setdefault(k, 0)
    p.setdefault("loan", None)
    p.setdefault("bank_balance", 0)
    p.setdefault("portfolio", {})
    p.setdefault("fund", 0)
    p.setdefault("fund_since", 0)
    p.setdefault("insurance_until", 0)
    p.setdefault("happiness", 70)
    p.setdefault("education", 0)
    p.setdefault("hospital", 0)
    p.setdefault("police", 0)
    p.setdefault("terror_ops", 0)
    p.setdefault("agency_ops", 0)
    p.setdefault("shadow_cd", 0)
    owned = p.get("commanders_owned")
    if not isinstance(owned, list):
        owned = list(FREE_COMMANDERS)
    owned = [k for k in owned if k in COMMANDERS]
    for k in FREE_COMMANDERS:
        if k not in owned:
            owned.append(k)
    if p.get("commander") in COMMANDERS and p["commander"] not in owned:
        owned.append(p["commander"])
    p["commanders_owned"] = owned
    p.setdefault("real_cd", {})
    p.setdefault("sync_v", 0)
    p.setdefault("jobs_last_collect", p.get("last_collect", time.time()))
    p.setdefault("props_last_collect", p.get("last_collect", time.time()))
    p.setdefault("jobs", {})
    for k in JOBS:
        p["jobs"].setdefault(k, 0)
    for k in UNITS:
        p["army"].setdefault(k, 0)
    p.setdefault("unit_level", {})
    for k in UNITS:
        p["unit_level"].setdefault(k, 1)
    p.setdefault("pvp_cd", 0)
    p.setdefault("ai_day", "")
    p.setdefault("ai_count", 0)
    p.setdefault("ai_last", 0)
    p.setdefault("props", {})
    for k in PROPS:
        p["props"].setdefault(k, 0)
    p.setdefault("houses", {})
    for k in HOUSES:
        p["houses"].setdefault(k, 0)
    p.setdefault("houses_last_collect", p.get("last_collect", time.time()))
    p.setdefault("daily_event_day", "")
    sync_items(p)
    update_population(p)
    return p

def player(uid: int, name: str = "بازیکن", username: str | None = None) -> dict:
    p = STATE["players"].get(str(uid)) or new_player(uid, safe_text(name) or "بازیکن")
    ensure_fields(p)
    if username:
        p["username"] = re.sub(r"[^A-Za-z0-9_]", "", username)[:32].lower() or None
    if name and name != "بازیکن":
        p["name"] = safe_text(name) or p.get("name") or "بازیکن"
    p["name"] = safe_text(p.get("name")) or "بازیکن"
    p["city"] = safe_text(p.get("city")) or "شهر من"
    return p

def find_player_by_username(username: str) -> dict | None:
    username = username.lstrip("@").lower()
    for p in STATE["players"].values():
        if (p.get("username") or "").lower() == username:
            return ensure_fields(p)
    return None

def coins(n: float) -> str:
    t = fmt(n)
    return t if ("میلیون" in t or "میلیارد" in t) else t + "س"

def exact(n: float) -> str:
    """Exact amount with thousand separators; never rounded to میلیون."""
    return f"{int(round(n)):,}"

def fmt(n: float) -> str:
    n = int(n)
    if abs(n) >= 1_000_000_000:
        return f"{n/1e9:,.2f} میلیارد".replace(".00", "")
    if abs(n) >= 1_000_000:
        return f"{n/1e6:,.1f} میلیون".replace(".0", "")
    return f"{n:,}"

def power(p: dict, kind: str = "atk") -> float:
    ensure_fields(p)
    base = sum(UNITS[u][kind] * c * (1 + 0.15 * (p["unit_level"].get(u, 1) - 1)) for u, c in p["army"].items() if u in UNITS)
    cmd = COMMANDERS.get(p["commander"] or "", {})
    mult = cmd.get(kind, 1.0)
    if kind == "atk":
        mult *= 1 + 0.08 * p["research"]["mil"]
    else:
        ensure_fields(p)
        mult *= (1 + 0.08 * p["research"]["armor"]
                 + 0.05 * p["buildings"]["wall"] * max(1, p["building_count"]["wall"])
                 + 0.04 * p["buildings"]["airdef"] * max(1, p["building_count"]["airdef"]))
    return base * mult

def production(p: dict) -> dict:
    cmd = COMMANDERS.get(p["commander"] or "", {})
    out = {}
    ensure_fields(p)
    for key, b in BUILDINGS.items():
        lvl = p["buildings"][key]
        count = p["building_count"].get(key, 0)
        if b["res"] and lvl and count:
            rate = b["prod"] * lvl * count * (1 + 0.10 * p["research"]["eco"]) * (1 + 0.02 * p["education"])
            if b["res"] == "gold":
                rate *= cmd.get("gold", 1.0)
            out[b["res"]] = out.get(b["res"], 0) + rate
    out["gold"] = out.get("gold", 0) + 300000 + 200000 * len(p["territory"])
    # Workers: each worker produces resources every hour; worker level boosts it.
    ensure_fields(p)
    wf = p["workers"] * (1 + 0.25 * (p["worker_level"] - 1))
    out["gold"] = out.get("gold", 0) + 20000 * wf
    out["food"] = out.get("food", 0) + 30000 * wf
    out["iron"] = out.get("iron", 0) + 10000 * wf
    out["oil"] = out.get("oil", 0) + 2000 * wf
    # Job/property coin income is NOT part of general collection: it
    # accrues separately and is paid exactly by the withdraw buttons,
    # so the amount on the button always equals the amount credited.
    return out  # per hour

WORKER_HIRE_COST = 200000  # gold per worker

# Jobs: hire cost per person, hourly output per person, happiness per 100 people.
JOBS = {
    "farmer":     {"name": "🌾 کشاورز", "cost": 4000, "out": {"food": 6}, "happy": 0.2, "desc": "غذای شهر را تأمین می‌کند"},
    "miner":      {"name": "⛏ معدنچی", "cost": 5000, "out": {"iron": 3}, "happy": -0.1, "desc": "آهن برای ارتش و ساختمان"},
    "oil_eng":    {"name": "🛢 مهندس نفت", "cost": 12000, "out": {"oil": 1.2, "gold": 4}, "happy": 0, "desc": "نفت و درآمد صادراتی"},
    "factory_w":  {"name": "🏭 کارگر کارخانه", "cost": 6000, "out": {"iron": 1.5, "gold": 5}, "happy": -0.1, "desc": "تولید صنعتی و تسلیحات"},
    "doctor":     {"name": "🏥 پزشک", "cost": 20000, "out": {"gold": 6}, "happy": 1.0, "desc": "سلامت و رضایت مردم"},
    "teacher":    {"name": "🎓 معلم", "cost": 10000, "out": {"gold": 4}, "happy": 0.8, "desc": "آموزش و آینده شهر"},
    "police_j":   {"name": "👮 پلیس", "cost": 9000, "out": {"gold": 3}, "happy": 0.5, "desc": "امنیت خیابان‌ها"},
    "programmer": {"name": "💻 برنامه‌نویس", "cost": 30000, "out": {"gold": 25}, "happy": 0.3, "desc": "اقتصاد دیجیتال، درآمد بالا"},
    "pilot":      {"name": "✈️ خلبان", "cost": 25000, "out": {"gold": 15, "oil": -0.2}, "happy": 0.2, "desc": "حمل‌ونقل هوایی و گردشگری"},
    "sailor":     {"name": "⚓ ملوان", "cost": 11000, "out": {"gold": 10, "food": 2}, "happy": 0.1, "desc": "تجارت دریایی و ماهیگیری"},
    "merchant":   {"name": "🏪 تاجر", "cost": 15000, "out": {"gold": 18}, "happy": 0.2, "desc": "بازار و تجارت بین‌شهری"},
    "artist":     {"name": "🎨 هنرمند", "cost": 8000, "out": {"gold": 8}, "happy": 1.2, "desc": "فرهنگ، گردشگری و رضایت"},
    "cook":       {"name": "👨‍🍳 آشپز", "cost": 7000, "out": {"gold": 9, "food": 2}, "happy": 0.6, "desc": "غذای خوشمزه، مشتری بیشتر"},
    "driver":     {"name": "🚗 راننده", "cost": 6500, "out": {"gold": 8}, "happy": 0.1, "desc": "حمل‌ونقل شهر"},
    "welder":     {"name": "🧑‍🏭 جوشکار", "cost": 7500, "out": {"iron": 2, "gold": 6}, "happy": 0, "desc": "ساخت‌وساز و تعمیرات"},
    "engineer":   {"name": "🧑‍💻 مهندس", "cost": 18000, "out": {"gold": 16, "iron": 1}, "happy": 0.4, "desc": "پروژه‌های بزرگ شهری"},
    "robot":      {"name": "🤖 ربات کارگر", "cost": 60000, "out": {"gold": 40, "iron": 4}, "happy": -0.2, "desc": "بدون خواب و غذا کار می‌کند"},
    "elon":       {"name": "🚀 ایلان ماسک", "cost": 500000, "out": {"gold": 400}, "happy": 0.5, "desc": "موشک، ماشین برقی و توییت جنجالی"},
    "brain_surgeon": {"name": "🧠 جراح مغز", "cost": 80000, "out": {"gold": 70}, "happy": 1.0, "desc": "گران‌ترین دست‌های شهر"},
    "influencer": {"name": "📱 اینفلوئنسر", "cost": 25000, "out": {"gold": 22}, "happy": 0.7, "desc": "تبلیغ و فالوئر"},
    "streamer":   {"name": "🎮 استریمر", "cost": 20000, "out": {"gold": 18}, "happy": 0.8, "desc": "لایو بازی و دونیت"},
}

# Ocean-style properties: gold income per hour each, price scales with count.
PROPS = {
    "supermarket": {"name": "🏪 سوپرمارکت", "price": 50000, "income": 120},
    "restaurant":  {"name": "🍽 رستوران", "price": 90000, "income": 220},
    "bakery":      {"name": "🥖 نانوایی", "price": 30000, "income": 70},
    "flour_farm":  {"name": "🌾 مزرعه آرد", "price": 45000, "income": 100},
    "factory_p":   {"name": "🏭 کارخونه", "price": 250000, "income": 650},
    "iron_mine":   {"name": "⛏ معدن آهن", "price": 180000, "income": 450},
    "falafel":     {"name": "🧆 فلافلی", "price": 20000, "income": 45},
    "akbar":       {"name": "🍗 اکبر جوجه", "price": 120000, "income": 300},
    "cafe":        {"name": "☕ کافه فایتر", "price": 70000, "income": 170},
    "hotel":       {"name": "🏨 هتل امپراتوری", "price": 600000, "income": 1600},
    "mall":        {"name": "🛍 پاساژ بزرگ", "price": 1500000, "income": 4200},
    "tower":       {"name": "🏙 برج فایتر", "price": 5000000, "income": 15000},
}

JOB_CAP = 25
PROP_CAP = 20
HOUSE_CAP = 30
# Housing: homes/villas grow population + happiness and pay hourly tax/rent.
HOUSES = {
    "home":      {"name": "🏠 خانه", "price": 800_000, "income": 180_000, "pop": 1200, "happy": 0.5, "cap": 30},
    "apartment": {"name": "🏢 آپارتمان", "price": 3_000_000, "income": 620_000, "pop": 5000, "happy": 0.8, "cap": 25},
    "villa":     {"name": "🏡 ویلا", "price": 15_000_000, "income": 2_800_000, "pop": 2500, "happy": 2.0, "cap": 20},
    "res_tower": {"name": "🌆 برج مسکونی", "price": 60_000_000, "income": 10_000_000, "pop": 25000, "happy": 1.5, "cap": 15},
}
for _j in JOBS.values(): _j.setdefault("cap", JOB_CAP)
for _pr in PROPS.values(): _pr.setdefault("cap", PROP_CAP)
# Economy scale (user request): every price and income above 100,000.
for _j in JOBS.values():
    _j["cost"] *= 100
    _j["out"] = {r: v * 40000 for r, v in _j["out"].items()}
for _pr in PROPS.values():
    _pr["price"] *= 20
    _pr["income"] *= 3000
for _b in BUILDINGS.values():
    _b["base"] *= 500
    _b["prod"] *= 1000
for _u in UNITS.values():
    if "gold" in _u["cost"]:
        _u["cost"]["gold"] *= 2000
PENDING_ALERT = {}
def set_alert(p, text): PENDING_ALERT[p["id"]] = text

def _new_item_id(p):
    p["item_seq"] = int(p.get("item_seq", 3915500)) + 1
    return p["item_seq"]

def sync_items(p):
    """Ensure job_items/prop_items mirror counts; migrate old data in place."""
    p.setdefault("item_seq", 3915500)
    for field, counts, defs in (("job_items", p["jobs"], JOBS), ("prop_items", p["props"], PROPS),
                                ("house_items", p["houses"], HOUSES)):
        items = p.setdefault(field, {})
        for k in defs:
            lst = items.setdefault(k, [])
            lst[:] = [it for it in lst if isinstance(it, dict) and "id" in it]
            n = int(counts.get(k, 0))
            while len(lst) < n:
                lst.append({"id": _new_item_id(p), "lvl": 1})
            del lst[n:]
            for it in lst:
                it["lvl"] = max(1, min(50, int(it.get("lvl", 1))))
    return p

def item_defs(kind):
    return {"job": JOBS, "prop": PROPS, "house": HOUSES}[kind]

def item_counts(p, kind):
    return p[{"job": "jobs", "prop": "props", "house": "houses"}[kind]]

def item_price(p, kind, k) -> int:
    ensure_fields(p)
    if kind == "job":
        return job_price(p, k)
    d = item_defs(kind)[k]
    return int(d["price"] * (1.18 ** item_counts(p, kind).get(k, 0)))

def house_price(p, k) -> int:
    return item_price(p, "house", k)

def item_income(kind, k, lvl):
    base = job_income(k) if kind == "job" else item_defs(kind)[k]["income"]
    return int(base * (1 + 0.25 * (lvl - 1)))

def screen_item_detail(p, kind, k):
    ensure_fields(p)
    d = item_defs(kind)[k]
    counts = item_counts(p, kind)
    items = p[f"{kind}_items"][k]
    n, cap = int(counts.get(k, 0)), d["cap"]
    price = item_price(p, kind, k)
    total_inc = item_total_income(p, kind, k)
    per_inc = item_income(kind, k, 1)
    lines = [f"<b>{d['name']}</b>", f"💰 قیمت خرید بعدی: $ {price:,}",
             f"📦 ظرفیت: {n}/{cap}",
             f"📈 درآمد کل ساعتی: +{exact(total_inc)} سکه", ""]
    if items:
        lines += [f"• #{it['id']} — لول {it['lvl']} | +{exact(item_income(kind,k,it['lvl']))} سکه"
                  for it in items]
    else:
        lines.append("هنوز نمونه‌ای نداری؛ اولین رو بخر 👇")
    rows = []
    if n >= cap:
        rows.append([("🏁 ظرفیت این مورد کامله", f"cap_full:{kind}:{k}")])
    else:
        verb = "استخدام" if kind == "job" else "خرید"
        rows.append([(f"🛒 {verb} — $ {price:,}", f"{kind}_buy_new:{k}")])
        _mc, _mt = max_affordable(p, kind, k)
        rows.append([(f"🔥 مکس — تا {_mc} تا با $ {_mt:,}" if _mc else "🔥 مکس",
                      f"max_buy:{kind}:{k}")])
    if items:
        weakest = min(items, key=lambda it: it["lvl"])
        up = int(price * 0.8 * weakest["lvl"])
        rows.append([(f"⬆️ ارتقای #{weakest['id']} به لول {weakest['lvl']+1} — $ {up:,}",
                      f"item_up:{kind}:{k}")])
    back = {"job": "jobs", "prop": "props", "house": "houses"}[kind]
    if kind == "house":
        lines += ["", f"👥 جمعیت هر عدد: +{exact(d['pop'])} نفر | 😊 رضایت: +{d['happy']}"]
    rows.append([("🔙 برگشت", back), ("🏠 خانه", "menu")])
    return "\n".join(lines), kb(rows)

def job_price(p, k) -> int:
    ensure_fields(p)
    return int(JOBS[k]["cost"] * (1.15 ** p["jobs"].get(k, 0)))

def job_income(k) -> int:
    weights = {"gold": 1, "food": 1, "iron": 2, "oil": 5}
    return int(sum(v * weights.get(r, 1) for r, v in JOBS[k]["out"].items()))

def prop_price(p, k) -> int:
    ensure_fields(p)
    return int(PROPS[k]["price"] * (1.18 ** p["props"].get(k, 0)))

def max_affordable(p, kind, k):
    """(count,total_cost): most instances buyable now, escalating price
    per purchase, capped by capacity and by the player's gold."""
    ensure_fields(p)
    d = item_defs(kind)[k]
    owned = int(item_counts(p, kind).get(k, 0))
    base = d["cost"] if kind == "job" else d["price"]
    rate = 1.15 if kind == "job" else 1.18
    count, total = 0, 0
    while owned + count < d["cap"]:
        price = int(base * (rate ** (owned + count)))
        if total + price > p["gold"]:
            break
        total += price; count += 1
    return count, total

def buy_max(p, kind, k):
    """Buy as many as gold allows (all the way to capacity if rich).
    Returns (bought, paid). Sets the result popup either way."""
    ensure_fields(p)
    settle_income(p, kind)
    d = item_defs(kind)[k]
    owned = int(item_counts(p, kind).get(k, 0))
    if owned >= d["cap"]:
        set_alert(p, "🏁 ظرفیت این مورد کامله؛ الان امکان خرید نیست.")
        return 0, 0
    count, total = max_affordable(p, kind, k)
    if count == 0:
        price = item_price(p, kind, k)
        set_alert(p, f"الان امکان خرید نیست. پول کمه؛ حتی یکی {d['name']} $ {price:,} می‌خواد و $ {int(p['gold']):,} داری.")
        return 0, 0
    p["gold"] -= total
    if kind == "job":
        p["workers"] += count
    item_counts(p, kind)[k] += count
    sync_items(p)
    now = owned + count
    set_alert(p, f"🔥 مکس انجام شد! {count} تا {d['name']} خریده شد؛ "
                 f"$ {total:,} پرداخت شد، موجودی $ {int(p['gold']):,} ماند؛ ظرفیت {now}/{d['cap']}.")
    add_xp(p, 10 + count)
    return count, total

def item_total_income(p, kind, k) -> int:
    """Exact hourly coin income of every owned instance, levels included."""
    ensure_fields(p)
    items = p[f"{kind}_items"][k]
    return sum(item_income(kind, k, it["lvl"]) for it in items)

def hourly_income(p, kind) -> int:
    return sum(item_total_income(p, kind, k) for k in item_defs(kind))

def accrued_income(p, kind, now=None) -> int:
    """Exact withdrawable coins: hourly total x elapsed hours (cap 24h)."""
    ensure_fields(p)
    now = time.time() if now is None else now
    last = float(p.get(f"{kind}s_last_collect") or p.get("last_collect") or now)
    hours = min(24.0, max(0.0, (now - last) / 3600))
    return int(hourly_income(p, kind) * hours)

def settle_income(p, kind, now=None) -> int:
    """Credit accrued job/property coins and restart that accrual clock.
    Called before any count/level change so new items never earn
    retroactively and the button amount always matches the credit."""
    now = time.time() if now is None else now
    amount = accrued_income(p, kind, now)
    p["gold"] += amount
    p[f"{kind}s_last_collect"] = now
    return amount

def pending_income(p) -> int:
    return (accrued_income(p, "job") + accrued_income(p, "prop")
            + accrued_income(p, "house"))

def total_hourly_income(p) -> int:
    return int(production(p).get("gold", 0) + hourly_income(p, "job")
               + hourly_income(p, "prop") + hourly_income(p, "house"))

def worker_upgrade_cost(p: dict) -> int:
    return int(2_000_000 * (2 ** (p["worker_level"] - 1)))

def add_xp(p: dict, amount: int) -> str:
    p["xp"] += amount
    msgs = []
    while p["xp"] >= p["level"] * 100:
        p["xp"] -= p["level"] * 100
        p["level"] += 1
        p["gem"] += 5
        msgs.append(f"🎉 لول آپ! رسیدی به لول {p['level']} و ۵ الماس گرفتی 💎")
    return "\n".join(msgs)

def check_achievements(p: dict) -> str:
    got = []
    conds = {
        "first_win": p["wins"] >= 1, "conquer3": len(p["territory"]) >= 3,
        "rich": p["gold"] >= 1_000_000_000, "army1k": power(p) >= 10000,
        "spy_ok": p["spy_ok"] >= 5, "level10": p["level"] >= 10,
        "ally": bool(p["alliance"]),
    }
    for key, title, _desc, reward in ACHIEVEMENTS:
        if key in conds and conds[key] and key not in p["achievements"]:
            p["achievements"].append(key)
            p["gold"] += reward
            got.append(f"🏆 دستاورد جدید: {title} (+{fmt(reward)} طلا)")
    return "\n".join(got)

def mission_bump(p: dict, key: str, n: int = 1) -> None:
    today = date.today().isoformat()
    week = date.today().strftime("%Y-W%V")
    if p["mission_day"] != today:
        p["mission_day"] = today
        p["missions"] = {k: v for k, v in p["missions"].items() if k.startswith("w_")}
    if p["mission_week"] != week:
        p["mission_week"] = week
        p["missions"] = {k: v for k, v in p["missions"].items() if not k.startswith("w_")}
    p["missions"][key] = p["missions"].get(key, 0) + n
    p["bp_points"] += 10 * n


# ---------------------------------------------------------------- bulk buy/upgrade
# «خرید گروهی» / «ارتقای گروهی»: fair round-robin across a whole category
# with the money/resources on hand. Always preview -> confirm (one-time
# token, 10 min) -> exact popup. Simulation runs on copies first, so a
# confirm can never half-apply or overspend, and double-taps are no-ops.
BULK_CATS = {
    "job": "👷 کارگرها و مشاغل", "prop": "🏘 املاک و کسب‌وکارها",
    "house": "🏠 مسکن (خانه و ویلا)", "building": "🏗 ساختمان‌ها",
    "ground": "🪖 تجهیزات زمینی", "fighter": "🛩 جنگنده‌ها",
    "bomber": "🦇 بمب‌افکن‌ها", "missile": "🚀 موشک‌ها",
    "airdef": "🛡 پدافندها", "army": "⚔️ همه تجهیزات نظامی",
}
BULK_MILITARY = ("ground", "fighter", "bomber", "missile", "airdef", "army")
BULK_BUY_CAP = 1000       # units/buildings per bulk operation
BULK_UP_CAP = 200         # upgrades per bulk operation

def _bulk_unit_keys(cat):
    if cat == "ground":
        return [k for k, u in UNITS.items() if not u.get("cat")]
    if cat == "army":
        return list(UNITS)
    want = {"fighter": "fighter", "bomber": "bomber",
            "missile": "missile_t", "airdef": "airdef_t"}[cat]
    return [k for k, u in UNITS.items() if u.get("cat") == want]

def _property_cost_at(k, count) -> int:
    return int(BUILDINGS[k]["base"] * 10 * (1.6 ** max(0, count - 1))
               * (1 if count else 0.5))

def bulk_plan(p, mode, cat, settle=True):
    """Simulate a bulk buy/upgrade on copies. Returns plan dict (no mutation
    of the player except settling accrued income for item categories)."""
    ensure_fields(p)
    if settle and cat in ("job", "prop", "house"):
        settle_income(p, cat)
    gold = int(p["gold"])
    res = {r: int(p.get(r, 0)) for r in ("food", "iron", "oil")}
    agg = {}          # key -> {"n": int, "cost": int}
    total = 0
    res_cost = {r: 0 for r in res}
    ops = 0

    def note(k, cost):
        nonlocal total, ops
        a = agg.setdefault(k, {"n": 0, "cost": 0})
        a["n"] += 1; a["cost"] += cost; total += cost; ops += 1

    if mode == "buy" and cat in ("job", "prop", "house"):
        defs = item_defs(cat)
        counts = {k: int(item_counts(p, cat).get(k, 0)) for k in defs}
        while True:
            cands = []
            for k, d in defs.items():
                if counts[k] >= d["cap"]:
                    continue
                base = d["cost"] if cat == "job" else d["price"]
                rate = 1.15 if cat == "job" else 1.18
                price = int(base * (rate ** counts[k]))
                if total + price <= gold:
                    cands.append((counts[k], price, k))
            if not cands:
                break
            cands.sort()
            _c, price, k = cands[0]
            counts[k] += 1; note(k, price)
    elif mode == "buy" and cat == "building":
        counts = {k: int(p["building_count"].get(k, 0)) for k in BUILDINGS}
        while ops < 100:
            cands = []
            for k in BUILDINGS:
                price = _property_cost_at(k, counts[k])
                if total + price <= gold:
                    cands.append((counts[k], price, k))
            if not cands:
                break
            cands.sort()
            _c, price, k = cands[0]
            counts[k] += 1; note(k, price)
    elif mode == "buy":  # military units
        keys = _bulk_unit_keys(cat)
        counts = {k: int(p["army"].get(k, 0)) for k in keys}
        has_factory = p["building_count"].get("factory", 0) > 0
        while ops < BULK_BUY_CAP:
            cands = []
            for k in keys:
                if k in ("tank", "drone", "jet", "missile", "sam") and not has_factory:
                    continue
                cost = UNITS[k]["cost"]
                if total + cost.get("gold", 0) > gold:
                    continue
                if any(res_cost[r] + c > res[r] for r, c in cost.items() if r in res):
                    continue
                cands.append((counts[k], cost.get("gold", 0), k))
            if not cands:
                break
            cands.sort()
            _c, _g, k = cands[0]
            for r, c in UNITS[k]["cost"].items():
                if r in res:
                    res_cost[r] += c
            counts[k] += 1; note(k, UNITS[k]["cost"].get("gold", 0))
    elif mode == "up" and cat in ("job", "prop", "house"):
        defs = item_defs(cat)
        levels = {k: [it["lvl"] for it in p[f"{cat}_items"][k]] for k in defs}
        counts = {k: int(item_counts(p, cat).get(k, 0)) for k in defs}
        while ops < BULK_UP_CAP:
            cands = []
            for k in defs:
                if not levels[k]:
                    continue
                weak = min(levels[k])
                if weak >= 50:
                    continue
                base = defs[k]["cost"] if cat == "job" else defs[k]["price"]
                rate = 1.15 if cat == "job" else 1.18
                price = int(base * (rate ** counts[k]))
                cost = int(price * 0.8 * weak)
                if total + cost <= gold:
                    cands.append((weak, cost, k))
            if not cands:
                break
            cands.sort()
            weak, cost, k = cands[0]
            levels[k][levels[k].index(weak)] = weak + 1
            note(k, cost)
    elif mode == "up" and cat == "building":
        levels = {k: int(p["buildings"].get(k, 0)) for k in BUILDINGS}
        while ops < BULK_UP_CAP:
            cands = []
            for k in BUILDINGS:
                if p["building_count"].get(k, 0) <= 0 or levels[k] >= 25:
                    continue
                cost = int(BUILDINGS[k]["base"] * (1.8 ** levels[k]))
                if total + cost <= gold:
                    cands.append((levels[k], cost, k))
            if not cands:
                break
            cands.sort()
            _l, cost, k = cands[0]
            levels[k] += 1; note(k, cost)
    elif mode == "up":  # military unit levels
        keys = _bulk_unit_keys(cat)
        levels = {k: int(p["unit_level"].get(k, 1)) for k in keys}
        while ops < BULK_UP_CAP:
            cands = []
            for k in keys:
                if p["army"].get(k, 0) <= 0 or levels[k] >= 50:
                    continue
                cost = int(UNITS[k]["cost"]["gold"] * 20 * (2 ** (levels[k] - 1)))
                if total + cost <= gold:
                    cands.append((levels[k], cost, k))
            if not cands:
                break
            cands.sort()
            _l, cost, k = cands[0]
            levels[k] += 1; note(k, cost)
    return {"mode": mode, "cat": cat, "agg": agg, "total": total,
            "res_cost": res_cost, "ops": ops, "gold_before": gold,
            "gold_after": gold - total, "created": time.time()}

def _bulk_name(cat, k):
    if cat in ("job", "prop", "house"):
        return item_defs(cat)[k]["name"]
    if cat == "building":
        return BUILDINGS[k]["name"]
    return UNITS[k]["name"]

def bulk_preview_text(p, plan):
    verb = "خرید گروهی" if plan["mode"] == "buy" else "ارتقای گروهی"
    lines = [f"🧺 <b>{verb} — {BULK_CATS[plan['cat']]}</b>", header(p), ""]
    if not plan["ops"]:
        lines.append("با پول و منابع فعلی چیزی برای این عملیات نمی‌شود خرید/ارتقا داد؛ "
                     "اول درآمدت را برداشت کن یا پول جمع کن 💰")
        return "\n".join(lines)
    lines.append("پیش‌نمایش (هنوز چیزی کم نشده):")
    for k, a in sorted(plan["agg"].items(), key=lambda kv: -kv[1]["n"]):
        lines.append(f"• {_bulk_name(plan['cat'], k)} ×{a['n']} — $ {exact(a['cost'])}")
    lines += ["", f"🧾 جمع: {plan['ops']} مورد | هزینه $ {exact(plan['total'])}"]
    extra = [f"{RES_FA[r]} {exact(c)}" for r, c in plan["res_cost"].items() if c]
    if extra:
        lines.append("📦 منابع لازم: " + " + ".join(extra))
    lines.append(f"💵 موجودی بعدش: $ {exact(plan['gold_after'])}")
    if plan["cat"] in BULK_MILITARY and plan["mode"] == "buy":
        lines.append(f"ℹ️ سقف هر عملیات گروهی {BULK_BUY_CAP} یگان است.")
    return "\n".join(lines)

def screen_bulk(p, mode):
    ensure_fields(p)
    verb = "خرید گروهی" if mode == "buy" else "ارتقای گروهی"
    locked = not military_unlocked(p)
    rows = []
    for cat, label in BULK_CATS.items():
        lock = "🔒 " if locked and cat in BULK_MILITARY else ""
        rows.append([(f"{lock}{verb} {label}", f"bulk_preview:{mode}:{cat}")])
    rows.append(BACK)
    text = (f"🧺 <b>{verb}</b>\n{header(p)}\n\n"
            "با پول موجود، منصفانه بین همه موارد پخش می‌شود؛ اول پیش‌نمایش را "
            "می‌بینی و فقط با تأیید تو اجرا می‌شود ✅"
            + (f"\n{military_lock_text(p)}" if locked else ""))
    return text, kb(rows)

def screen_bulk_preview(p, mode, cat):
    ensure_fields(p)
    if cat not in BULK_CATS or mode not in ("buy", "up"):
        return screen_bulk(p, "buy")
    if cat in BULK_MILITARY and not military_unlocked(p):
        set_alert(p, military_lock_text(p))
        return screen_bulk(p, mode)
    plan = bulk_plan(p, mode, cat)
    if not plan["ops"]:
        set_alert(p, "الان امکان خرید نیست. پول یا منابع برای این عملیات گروهی کافی نیست.")
        return bulk_preview_text(p, plan), kb([[("🧺 عملیات گروهی", f"bulk_{mode}")], BACK])
    token = secrets.token_hex(6)
    p["bulk_pending"] = {token: plan}
    rows = [[("✅ تأیید و اجرا", f"bulk_confirm:{token}"),
             ("❌ لغو", f"bulk_cancel:{token}")],
            [("🧺 عملیات گروهی", f"bulk_{mode}")], BACK]
    return bulk_preview_text(p, plan), kb(rows)

def bulk_confirm(p, token):
    ensure_fields(p)
    pending = p.get("bulk_pending") or {}
    plan = pending.pop(token, None)   # one-time: double-tap is a no-op
    p["bulk_pending"] = pending
    if not plan:
        set_alert(p, "این پیش‌نمایش دیگر معتبر نیست؛ دوباره عملیات گروهی را بزن.")
        return screen_bulk(p, "buy")
    if time.time() - float(plan.get("created") or 0) > 600:
        set_alert(p, "پیش‌نمایش منقضی شد؛ دوباره عملیات گروهی را بزن.")
        return screen_bulk(p, plan["mode"])
    if plan["cat"] in BULK_MILITARY and not military_unlocked(p):
        set_alert(p, military_lock_text(p))
        return screen_bulk(p, plan["mode"])
    # Re-simulate on current state; apply only if it still matches exactly.
    fresh = bulk_plan(p, plan["mode"], plan["cat"], settle=False)
    if fresh["agg"] != plan["agg"] or fresh["total"] != plan["total"] \
            or fresh["res_cost"] != plan["res_cost"]:
        set_alert(p, "وضعیتت عوض شده؛ پیش‌نمایش تازه را ببین و دوباره تأیید کن.")
        return screen_bulk_preview(p, plan["mode"], plan["cat"])
    mode, cat = plan["mode"], plan["cat"]
    p["gold"] -= plan["total"]
    for r, c in plan["res_cost"].items():
        if c:
            p[r] -= c
    if mode == "buy" and cat in ("job", "prop", "house"):
        for k, a in plan["agg"].items():
            item_counts(p, cat)[k] += a["n"]
            if cat == "job":
                p["workers"] += a["n"]
        sync_items(p)
    elif mode == "buy" and cat == "building":
        for k, a in plan["agg"].items():
            p["building_count"][k] += a["n"]
            if p["buildings"][k] == 0:
                p["buildings"][k] = 1
    elif mode == "buy":
        for k, a in plan["agg"].items():
            p["army"][k] += a["n"]
        mission_bump(p, "train", plan["ops"])
    elif mode == "up" and cat in ("job", "prop", "house"):
        for k, a in plan["agg"].items():
            items = p[f"{cat}_items"][k]
            for _ in range(a["n"]):
                weakest = min(items, key=lambda it: it["lvl"])
                weakest["lvl"] += 1
    elif mode == "up" and cat == "building":
        for k, a in plan["agg"].items():
            p["buildings"][k] += a["n"]
    elif mode == "up":
        for k, a in plan["agg"].items():
            p["unit_level"][k] = int(p["unit_level"].get(k, 1)) + a["n"]
    if cat == "building":
        mission_bump(p, "w_build", plan["ops"])
    add_xp(p, 10 + min(200, plan["ops"]))
    verb = "خرید گروهی" if mode == "buy" else "ارتقای گروهی"
    top = "، ".join(f"{_bulk_name(cat, k)} ×{a['n']}"
                    for k, a in sorted(plan["agg"].items(),
                                       key=lambda kv: -kv[1]["n"])[:6])
    set_alert(p, f"✅ {verb} انجام شد! {plan['ops']} مورد: {top} | "
                 f"$ {exact(plan['total'])} پرداخت شد، موجودی $ {exact(p['gold'])} ماند.")
    return bulk_preview_text(p, plan) + "\n\n✅ <b>اجرا شد!</b>", \
        kb([[("🧺 عملیات گروهی دیگر", f"bulk_{mode}")], BACK])

def bulk_cat_from_text(rest: str) -> str | None:
    words = [("کارگر", "job"), ("مشاغل", "job"), ("شغل", "job"),
             ("املاک", "prop"), ("کسب وکار", "prop"), ("کسب‌وکار", "prop"),
             ("مسکن", "house"), ("خانه", "house"), ("ویلا", "house"),
             ("ساختمان", "building"), ("جنگنده", "fighter"),
             ("بمب افکن", "bomber"), ("بمب‌افکن", "bomber"),
             ("موشک", "missile"), ("پدافند", "airdef"),
             ("زمینی", "ground"), ("ارتش", "army"), ("نظامی", "army"),
             ("تجهیزات", "army")]
    for w, cat in words:
        if w in rest:
            return cat
    return None

# ---------------------------------------------------------------- daily live event
DAILY_EVENTS = [
    ("world_war", "🌍 جنگ جهانی", "ائتلاف دشمن به مرزهای امپراتوری رسیده؛ ارتش را آماده کن!"),
    ("black_market", "🕶 بازار سیاه", "تاجر سایه با منابع ارزان آمده؛ فقط امروز!"),
    ("enemy_attack", "🚨 حمله دشمن هوشمند", "دشمن با تاکتیک تازه به شهر نزدیک می‌شود!"),
    ("limited_reward", "🎁 جایزه محدود", "خزانه شاهنشاهی امروز جایزه ویژه می‌دهد!"),
]

def daily_event(p):
    idx = date.today().toordinal() % len(DAILY_EVENTS)
    key, title, desc = DAILY_EVENTS[idx]
    claimed = p.get("daily_event_day") == date.today().isoformat()
    return key, title, desc, claimed

def screen_daily(p):
    ensure_fields(p)
    _key, title, desc, claimed = daily_event(p)
    lines = [f"🔴 <b>رویداد زنده روزانه: {title}</b>", header(p), "", desc]
    if claimed:
        lines.append("\n✅ رویداد امروز را گرفته‌ای؛ فردا رویداد تازه می‌آید.")
        rows = [[("🎲 رویداد تصادفی", "event")], BACK]
    else:
        lines.append("\nجایزه و نتیجه بلافاصله بعد از شرکت مشخص می‌شود 🎁")
        rows = [[("🔴 شرکت در رویداد امروز", "daily_claim")], BACK]
    return "\n".join(lines), kb(rows)

def do_daily_claim(p):
    ensure_fields(p)
    key, title, _desc, claimed = daily_event(p)
    if claimed:
        set_alert(p, "رویداد امروز را قبلاً گرفته‌ای؛ فردا دوباره بیا.")
        return screen_daily(p)
    if key == "black_market" and int(p["gold"]) < 1_000_000:
        set_alert(p, "الان امکان خرید نیست. بازار سیاه ۱٬۰۰۰٬۰۰۰ طلا می‌خواهد.")
        return screen_daily(p)
    p["daily_event_day"] = date.today().isoformat()  # claim first: no double-dip
    lvl = int(p["level"])
    if key == "limited_reward":
        gold = 2_000_000 + lvl * 500_000
        p["gold"] += gold; p["gem"] += 20
        text = f"🎁 <b>{title}</b>\n+{exact(gold)} طلا و +۲۰ الماس گرفتی! 🎉"
    elif key == "black_market":
        p["gold"] -= 1_000_000
        p["iron"] += 200_000; p["oil"] += 100_000; p["food"] += 300_000; p["gem"] += 10
        text = (f"🕶 <b>{title}</b>\nبا ۱٬۰۰۰٬۰۰۰ طلا خریدی: +۲۰۰٬۰۰۰ آهن، "
                "+۱۰۰٬۰۰۰ نفت، +۳۰۰٬۰۰۰ غذا و +۱۰ الماس 😎")
    elif not military_unlocked(p):
        gold = 1_000_000 + lvl * 200_000
        p["gold"] += gold
        text = (f"{title}\n🔒 نیروی نظامی از لول ۲۵ باز می‌شود؛ پدافند شهر حمله را "
                f"دفع کرد و +{exact(gold)} طلا غنیمت گرفتی 🛡")
    else:
        loot = 3_000_000 + lvl * 1_000_000
        enemy = max(1000.0, power(p) * (0.75 if key == "enemy_attack" else 0.9))
        battle_text, _win = battle(p, title, enemy, loot)
        text = battle_text
    set_alert(p, f"🔴 رویداد روزانه انجام شد: {title}")
    add_xp(p, 40)
    return text, kb([[("🔴 رویداد روزانه", "daily")], BACK])

# ---------------------------------------------------------------- next step / goal / guide
def goal_info(p):
    """(goal label, percent 0-100) for the always-visible next goal."""
    ensure_fields(p)
    if not p.get("commander"):
        return "انتخاب فرمانده", 5
    if jobs_total(p) == 0:
        return "استخدام اولین کارگر", 15
    if sum(p["houses"].values()) == 0:
        return "ساختن اولین خانه/ویلا", 35
    if int(p["level"]) < MILITARY_LEVEL:
        return f"لول {MILITARY_LEVEL} و باز شدن نیروی هوایی", \
            int(int(p["level"]) / MILITARY_LEVEL * 100)
    if power(p) < 50_000:
        return "قدرت ارتش ۵۰٬۰۰۰", int(min(99, power(p) / 500))
    if len(p["territory"]) < len(NPC_CITIES):
        return f"فتح همه {len(NPC_CITIES)} شهر", \
            int(len(p["territory"]) / len(NPC_CITIES) * 100)
    return "امپراتوری کامل 👑", 100

def goal_bar(p) -> str:
    label, pct = goal_info(p)
    filled = max(0, min(10, round(pct / 10)))
    return f"🎯 هدف بعدی: {label}\n{'█' * filled}{'░' * (10 - filled)} {pct}٪"

def next_step(p):
    """(button label, action, reason) — the single best next move."""
    ensure_fields(p)
    if not p.get("commander"):
        return "👑 فرمانده انتخاب کن", "commanders", "بدون فرمانده بازی شروع نمی‌شود."
    if jobs_total(p) == 0:
        return "👷 اولین کارگر را استخدام کن", "jobs", "کارگر یعنی درآمد ساعتی از همین حالا."
    pend = pending_income(p)
    if pend >= 100_000:
        return f"💰 برداشت درآمد: {exact(pend)} سکه", "withdraw", \
            "درآمدت آماده برداشت است؛ روی دکمه بزن تا به موجودیت اضافه شود."
    if sum(p["houses"].values()) == 0:
        return "🏠 خانه و ویلا بساز", "houses", "مسکن جمعیت و رضایت و مالیات شهر را بالا می‌برد."
    if int(p["level"]) < MILITARY_LEVEL:
        return "💼 درآمدت را بزرگ کن تا لول ۲۵", "jobs", \
            f"لول فعلی {p['level']} است؛ نیروی نظامی و هوایی از لول ۲۵ باز می‌شود."
    if power(p) < 50_000:
        return "🧺 خرید گروهی تجهیزات نظامی", "bulk_preview:buy:army", \
            "ارتشت هنوز برای جنگ‌های بزرگ کم است."
    if len(p["territory"]) < len(NPC_CITIES):
        return "⚔️ شهر بعدی را فتح کن", "war", "ارتشت آماده است؛ غنیمت و قلمرو منتظر توست."
    return "🎲 رویداد زنده امروز", "daily", "همه‌چیز آماده است؛ جایزه امروز را بگیر."

def screen_guide(p):
    ensure_fields(p)
    steps = [
        ("فرمانده انتخاب کن", bool(p.get("commander")), "commanders"),
        ("کارگر استخدام کن (مشاغل)", jobs_total(p) > 0, "jobs"),
        ("درآمد کارگرها را برداشت کن", pending_income(p) >= 100_000
         or jobs_total(p) > 0, "withdraw"),
        ("خانه/ویلا بساز تا جمعیت رشد کند", sum(p["houses"].values()) > 0, "houses"),
        ("املاک بخر و درآمد ساعتی را بالا ببر", sum(p["props"].values()) > 0, "props"),
        (f"به لول {MILITARY_LEVEL} برس تا نیروی هوایی باز شود",
         int(p["level"]) >= MILITARY_LEVEL, "jobs"),
        ("ارتش و نیروی هوایی بساز", power(p) >= 50_000, "army"),
        ("شهر فتح کن و قلمرو را بزرگ کن", len(p["territory"]) > 0, "war"),
    ]
    lines = ["🧭 <b>راهنمای شروع قدم‌به‌قدم</b>", header(p), "", goal_bar(p), ""]
    rows = []
    for i, (label, done, act) in enumerate(steps, 1):
        lines.append(f"{'✅' if done else '⬜'} قدم {i}: {label}")
        if not done and len(rows) < 3:
            rows.append([(f"▶️ قدم {i}: {label}", act)])
    label, act, reason = next_step(p)
    lines += ["", f"👉 <b>الان چیکار کنم؟</b> {reason}"]
    rows.insert(0, [(f"👉 {label}", act)])
    rows.append(BACK)
    return "\n".join(lines), kb(rows)

def screen_houses(p, page=0):
    ensure_fields(p)
    lines = ["🏠 <b>مسکن شهر: خانه، آپارتمان، ویلا</b>", header(p), "",
             f"👥 جمعیت شهر: <b>{exact(p['pop'])} نفر</b> | 😊 رضایت: {effective_happiness(p)}٪",
             f"📈 درآمد کل ساعتی مسکن: <b>+{exact(hourly_income(p, 'house'))} سکه</b>"]
    rows = []
    for k, d in HOUSES.items():
        n = p["houses"].get(k, 0)
        rows.append([(f"{d['name']} — +{exact(item_total_income(p, 'house', k))}/"
                      f"{exact(house_price(p, k))}س (×{n})", f"house_buy_new:{k}")])
    rows.append([("🧺 خرید گروهی مسکن", "bulk_preview:buy:house"),
                 ("⬆️ ارتقای گروهی مسکن", "bulk_preview:up:house")])
    rows.append([(f"💰 برداشت درآمد مسکن ({exact(accrued_income(p, 'house'))} سکه)",
                  "withdraw_houses")])
    rows.append([("🏰 شهر من", "city"), ("🏗 ساختمان‌ها", "build")])
    rows.append(BACK)
    return "\n".join(lines), kb(rows)

# ---------------------------------------------------------------- UI helpers
DANGER_ACTIONS = ("cap_full", "withdraw", "war", "attack", "revenge", "sabotage", "alliance_war", "spy_do",
                  "terror", "agency", "tfc", "alliance_leave", "sell", "loan_take")
SUCCESS_ACTIONS = ("collect", "mission_claim", "bp_claim", "tf:", "hire", "alliance_help")

def btn_style(text: str, data: str) -> str:
    """Blue (primary) for main/economic, red (danger) for war/risk, green for rewards."""
    act = data.split(":")[0]
    if act.startswith("withdraw") or act in ("collect", "bulk_confirm",
                                             "daily_claim", "next_step"):
        return "success"
    if data.startswith(DANGER_ACTIONS) or act in DANGER_ACTIONS:
        return "danger"
    if any(w in text for w in ("حمله", "جنگ", "انتقام", "خرابکاری", "تروریست", "لغو")):
        return "danger"
    if data.startswith(SUCCESS_ACTIONS) or act in SUCCESS_ACTIONS:
        return "success"
    return "primary"

def kb(rows: list[list[tuple[str, str]]]) -> dict:
    return {"inline_keyboard": [[{"text": t, "callback_data": d, "style": btn_style(t, d)}
                                  for t, d in row] for row in rows]}

PAGE_SIZE = 8

def paginate(rows, page, prefix):
    """Slice a long button list; returns (page_rows, nav_row_or_None)."""
    pages = max(1, (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(0, min(int(page or 0), pages - 1))
    chunk = rows[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]
    if pages <= 1:
        return chunk, None
    nav = []
    if page > 0:
        nav.append(("⬅️ قبلی", f"{prefix}:{page - 1}"))
    nav.append((f"صفحه {page + 1} از {pages}", f"{prefix}:{page}"))
    if page < pages - 1:
        nav.append(("بعدی ➡️", f"{prefix}:{page + 1}"))
    return chunk, nav

def strip_styles(markup: dict | None) -> dict | None:
    if not markup:
        return markup
    return {"inline_keyboard": [[{k: v for k, v in btn.items() if k != "style"}
                                  for btn in row] for row in markup.get("inline_keyboard", [])]}

BACK = [("🔙 برگشت", "menu"), ("🏠 خانه", "menu")]

def header(p: dict) -> str:
    crown = " 👑 مالک بازی" if is_owner(p) else ""
    cmd = COMMANDERS[p["commander"]]["name"] if p["commander"] else "انتخاب نشده"
    shield = " 🛡 سپر فعال" if p["shield_until"] > time.time() else ""
    ensure_fields(p)
    debt = f" | 🏦 بدهی {fmt(loan_due(p))}" if p.get("loan") else ""
    props = sum(p["building_count"].values())
    return (f"🏰 <b>{p['city']}</b>{crown}{shield}\n"
            f"⭐ لول {p['level']} | فرمانده: {cmd} | 😊 رضایت {effective_happiness(p)}٪{debt}\n"
            f"🪙 {exact(p['gold'])} | 🌾 {exact(p['food'])} | ⛏ {exact(p['iron'])} | 🛢 {exact(p['oil'])} | 💎 {exact(p['gem'])}\n"
            f"⚔️ حمله {exact(power(p))} | 🛡 دفاع {exact(power(p,'def'))} | 🏴 قلمرو {len(p['territory'])} شهر | "
            f"🏘 {props} ملک | 👥 جمعیت {exact(p['pop'])} نفر | 👷 {exact(p['workers'])} کارگر لول {p['worker_level']}")

def main_menu(p: dict) -> tuple[str, dict]:
    ensure_fields(p)
    locked = not military_unlocked(p)
    label, act, reason = next_step(p)
    _k, daily_title, _d, daily_claimed = daily_event(p)
    text = (f"👑 <b>امپراتوری فایتر | Fighter Empire</b>\n{header(p)}\n\n"
            f"💵 پول: $ {exact(int(p['gold']) + int(p.get('bank_balance', 0)))} | "
            f"📈 درآمد ساعتی: +{exact(total_hourly_income(p))} | "
            f"⚔️ قدرت: {exact(power(p))} | 👥 جمعیت: {exact(p['pop'])}\n"
            f"{goal_bar(p)}\n"
            f"👉 {reason}\n"
            + (f"{military_lock_text(p)}\n" if locked else
               "💡 روی پیام هر بازیکن ریپلای کن و بنویس «حمله» تا بهش حمله کنی ⚔️"))
    rows = [
        [(f"👉 الان چیکار کنم؟ {label}", act)],
        [("🏰 شهر", "cat:city"), ("💰 پول", "cat:money")],
        [(f"{'🔒 ' if locked else ''}⚔️ جنگ" + (f" (لول {MILITARY_LEVEL})" if locked else ""), "cat:war"),
         (f"{'🔒 ' if locked else ''}🪖 ارتش" + (f" (لول {MILITARY_LEVEL})" if locked else ""), "cat:army")],
        [("🤝 اتحاد", "cat:alliance"), ("👤 پروفایل", "cat:profile")],
        [((f"✅ رویداد امروز: {daily_title}" if daily_claimed
           else f"🔴 رویداد زنده امروز: {daily_title}"), "daily")],
    ]
    return text, kb(rows)

CATS = {
    "city": ("🏰 <b>شهر</b>", [
        [("🏰 شهر من", "city"), ("🏗 ساختمان‌ها", "build")],
        [("🏠 مسکن: خانه و ویلا", "houses"), ("👷 کارگرها", "workers")],
        [("💼 مشاغل", "jobs"), ("🏘 املاک", "props")],
        [("🧺 خرید گروهی", "bulk_buy"), ("⬆️ ارتقای گروهی", "bulk_up")],
        [("🏷 اسم شهر", "city_name"), ("🔬 تحقیق و فناوری", "research")],
    ]),
    "money": ("💰 <b>پول</b>", [
        [("💰 موجودی", "balance"), ("💰 جمع‌آوری منابع", "collect")],
        [("🏦 بانک و وام", "loan"), ("📈 ترید و بورس", "trade")],
        [("🏪 بازار و حراج", "market"), ("🌍 دنیای واقعی", "real")],
        [("🎲 رویداد تصادفی", "event"), ("🔴 رویداد زنده روزانه", "daily")],
    ]),
    "war": ("⚔️ <b>جنگ</b>", [
        [("⚔️ حمله به شهرها", "war"), ("🛡 سپر دفاعی", "shield_screen")],
        [("🌑 تروریست و جاسوس", "shadow"), ("🕵 جاسوسی و خرابکاری", "spy")],
        [("🎯 مأموریت‌ها", "missions"), ("🤖 مشاور جنگی", "ai_advisor")],
        [("📊 تحلیل رقیب", "ai_analyze_help"), ("🔴 رویداد زنده روزانه", "daily")],
    ]),
    "army": ("🪖 <b>ارتش</b>", [
        [("🪖 ارتش زمینی", "army"), ("🛩 نیروی هوایی و پدافند", "airforce")],
        [("🧺 خرید گروهی نظامی", "bulk_preview:buy:army"),
         ("⬆️ ارتقای گروهی نظامی", "bulk_preview:up:army")],
        [("🎖 فرمانده", "commanders"), ("🔬 تحقیق و فناوری", "research")],
    ]),
    "alliance": ("🤝 <b>اتحاد</b>", [
        [("🤝 اتحادها", "alliance"), ("🏆 لیدربورد", "leaderboard")],
        [("🎟 بتل‌پس سیزن", "battlepass"), ("🎯 مأموریت‌ها", "missions")],
    ]),
    "profile": ("👤 <b>پروفایل</b>", [
        [("👤 پروفایل و دستاوردها", "profile"), ("🧭 راهنمای قدم‌به‌قدم", "guide")],
        [("🎖 فرمانده", "commanders"), ("🏷 اسم شهر", "city_name")],
        [("🤖 هوش مصنوعی", "ai"), ("📖 راهنمای دستورها", "help")],
    ]),
}
# Legacy category keys from old messages keep working.
CATS["real"] = CATS["money"]
CATS["shadow"] = CATS["war"]
CATS["social"] = CATS["alliance"]

def screen_cat(p, cat: str):
    title, rows = CATS.get(cat, CATS["city"])
    rows = [list(r) for r in rows]
    if cat == "money":
        rows.insert(1, [(f"💰 برداشت درآمد: {exact(pending_income(p))} سکه", "withdraw")])
    if cat in ("war", "army") and not military_unlocked(p):
        rows = [[(f"🔒 {t} (لول {MILITARY_LEVEL})" if "حمله" in t or "ارتش" in t
                  or "نیروی هوایی" in t or "نظامی" in t else t, d)
                 for t, d in row] for row in rows]
    note = f"\n{military_lock_text(p)}" if cat in ("war", "army") \
        and not military_unlocked(p) else ""
    return f"{title}\n{header(p)}\n{goal_bar(p)}{note}", kb(rows + [BACK])

def screen_airforce(p, page=0):
    ensure_fields(p)
    locked = not military_unlocked(p)
    lines = ["🛩 <b>نیروی هوایی، موشک و پدافند</b>", header(p), "",
             military_lock_text(p) if locked else
             "روی هر یگان بزن تا یکی خریده بشه؛ جزئیات و خرید ۱۰تایی و ارتقا با دکمهٔ «جزئیات» 👇"]
    rows = []
    for cat, title in AIR_CATS.items():
        lines.append(f"\n{title}")
        for k, u in UNITS.items():
            if u.get("cat") != cat:
                continue
            rows.append([(f"{'🔒 ' if locked else ''}{u['name']} (×{fmt(p['army'][k])})",
                          f"buy1_unit:{k}:p{page}"), ("جزئیات", f"unit:{k}")])
    rows, nav = paginate(rows, page, "airforce_page")
    if nav:
        rows.append(nav)
    rows.append([("🧺 خرید گروهی نظامی", "bulk_preview:buy:army"),
                 ("⬆️ ارتقای گروهی نظامی", "bulk_preview:up:army")])
    rows.append([("⚔️ حمله به شهرها", "war"), ("🪖 ارتش زمینی", "army")])
    rows.append(BACK)
    return "\n".join(lines), kb(rows)

def screen_unit(p, k):
    ensure_fields(p)
    u = UNITS[k]
    lvl = p["unit_level"].get(k, 1)
    mult = 1 + 0.15 * (lvl - 1)
    cost1 = " + ".join(f"{fmt(v)} {RES_FA[r]}" for r, v in u["cost"].items())
    cost10 = " + ".join(f"{fmt(v*10)} {RES_FA[r]}" for r, v in u["cost"].items())
    up_cost = int(u["cost"]["gold"] * 20 * (2 ** (lvl - 1)))
    back = "airforce" if u.get("cat") else "army"
    back_label = "🛩 نیروی هوایی" if u.get("cat") else "🪖 ارتش زمینی"
    locked = not military_unlocked(p)
    lock_note = f"\n{military_lock_text(p)}\n" if locked else ""
    text = (f"{'🔒 ' if locked else ''}{u['name']}\n{header(p)}\n{lock_note}\n"
            f"🔢 تعداد: ×{fmt(p['army'][k])}\n"
            f"⭐ لول: {lvl}\n"
            f"⚔️ قدرت حمله هر عدد: {fmt(int(u['atk']*mult))}\n"
            f"🛡 قدرت دفاع هر عدد: {fmt(int(u['def']*mult))}\n\n"
            f"💰 قیمت خرید ۱ عدد: {cost1}\n"
            f"💰 قیمت خرید ۱۰ عدد: {cost10}\n"
            f"⬆️ ارتقا به لول {lvl+1}: {fmt(up_cost)} طلا (قدرت +۱۵٪)")
    lock = "🔒 " if locked else ""
    rows = [[(f"{lock}➕ خرید ۱ عدد", f"train:{k}:1"), (f"{lock}➕➕ خرید ۱۰ عدد", f"train:{k}:10")],
            [(f"{lock}⬆️ ارتقا به لول {lvl+1} ({fmt(up_cost)} طلا)", f"unit_up:{k}")],
            [(back_label, back)], BACK]
    return text, kb(rows)

def tag_markup(markup: dict | None, uid: int) -> dict | None:
    """Bind inline buttons to one player so others in a group can't use them."""
    if not markup:
        return markup
    rows = []
    for row in markup.get("inline_keyboard", []):
        new_row = []
        for btn in row:
            data = btn.get("callback_data", "")
            if data and "@" not in data:
                data = f"{data}@{uid}"
            nb = {"text": btn["text"], "callback_data": data}
            if btn.get("style"):
                nb["style"] = btn["style"]
            new_row.append(nb)
        rows.append(new_row)
    return {"inline_keyboard": rows}

def send(chat_id: int, text: str, markup: dict | None = None,
         reply_to: int | None = None) -> None:
    params = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
    if markup:
        params["reply_markup"] = markup
    if reply_to:
        params["reply_parameters"] = {"message_id": reply_to,
                                      "allow_sending_without_reply": True}
    r = api("sendMessage", params)
    if not r.get("ok") and markup and "style" in str(r.get("description", "")).lower():
        params["reply_markup"] = strip_styles(markup)
        api("sendMessage", params)

def edit(chat_id: int, msg_id: int, text: str, markup: dict | None = None) -> None:
    params = {"chat_id": chat_id, "message_id": msg_id, "text": text, "parse_mode": "HTML"}
    if markup:
        params["reply_markup"] = markup
    r = api("editMessageText", params)
    if not r.get("ok") and markup and "style" in str(r.get("description", "")).lower():
        params["reply_markup"] = strip_styles(markup)
        r = api("editMessageText", params)
    if not r.get("ok"):
        send(chat_id, text, markup)


# ---------------------------------------------------------------- mini-app sync
# One account for bot + mini-app. The bot embeds a fresh player snapshot in
# the web_app keyboard-button URL; the mini-app returns changes with
# Telegram.WebApp.sendData, which Telegram delivers as a web_app_data
# message from the real user, so no token/initData secret is needed here.
SYNC_NUM = ("level", "xp", "gold", "bank_balance", "food", "iron", "oil", "pop", "gem",
            "workers", "worker_level", "wins", "losses", "bp_points",
            "shield_until", "fund", "fund_since", "insurance_until",
            "happiness", "education", "hospital", "police", "terror_ops",
            "agency_ops", "spy_ok", "last_collect", "jobs_last_collect", "props_last_collect",
            "houses_last_collect")
SYNC_DICT = ("buildings", "building_count", "army", "research", "missions", "jobs", "unit_level", "props", "houses")
SYNC_LIST = ("territory", "achievements", "bp_claimed", "revenge")

def sync_snapshot(p: dict) -> dict:
    ensure_fields(p)
    snap = {k: copy.deepcopy(p.get(k)) for k in
            SYNC_NUM + SYNC_DICT + SYNC_LIST +
            ("city", "commander", "commanders_owned", "alliance", "loan", "portfolio", "real_cd",
             "mission_day", "mission_week", "job_items", "prop_items", "house_items",
             "daily_event_day", "item_seq")}
    snap["v"] = int(p.get("sync_v", 0))
    snap["owner"] = is_owner(p)
    snap["name"] = p.get("name")
    return snap

def miniapp_url(p: dict) -> str:
    raw = json.dumps(sync_snapshot(p), ensure_ascii=False,
                     separators=(",", ":")).encode()
    return MINIAPP_URL + "#sync=" + base64.urlsafe_b64encode(raw).decode().rstrip("=")

def miniapp_keyboard(p: dict) -> dict:
    return {"keyboard": [[{"text": "🎮 مینی‌اپ بازی (سینک با ربات)",
                           "web_app": {"url": miniapp_url(p)}}]],
            "resize_keyboard": True, "is_persistent": True}

def send_miniapp_button(chat_id: int, p: dict) -> None:
    send(chat_id,
         "🎮 <b>مینی‌اپ گرافیکی با حساب ربات سینک شده!</b>\n"
         "با دکمه پایین صفحه بازش کن؛ موجودی و پیشرفتت همان حساب ربات است. "
         "توی مینی‌اپ بعد از بازی از بخش پروفایل دکمه «💾 ذخیره و سینک با ربات» رو بزن تا "
         "تغییراتت اینجا هم اعمال بشه. برای تازه شدن اطلاعات، اول بنویس «فایتر».",
         miniapp_keyboard(p))

def _clamp_num(v, cap=10**15):
    try:
        if isinstance(v, bool):
            return None
        if isinstance(v, int):
            n = v
        elif isinstance(v, str) and v.strip().lstrip("-").isdigit():
            n = int(v.strip())
        else:
            n = int(float(v))
        return max(0, min(cap, n))
    except (TypeError, ValueError):
        return None

def apply_miniapp_sync(chat_id: int, user: dict, data_text: str) -> None:
    uid = user["id"]
    p = player(uid, user.get("first_name", "بازیکن"), user.get("username"))
    if len(data_text or "") > 200_000:
        send(chat_id, "⚠️ داده سینک مینی‌اپ خوانا نبود؛ دوباره از دکمه مینی‌اپ وارد شو.")
        return
    try:
        payload = json.loads(data_text)
        assert payload.get("t") == "sync" and isinstance(payload.get("p"), dict)
    except Exception:
        send(chat_id, "⚠️ داده سینک مینی‌اپ خوانا نبود؛ دوباره از دکمه مینی‌اپ وارد شو.")
        return
    if int(payload.get("v", -1)) != int(p.get("sync_v", 0)):
        send(chat_id,
             "⚠️ <b>تعارض سینک:</b> حساب ربات بعد از باز شدن مینی‌اپ تغییر کرده، "
             "پس تغییرات مینی‌اپ اعمال نشد تا پیشرفتت عقب برنگرده. "
             "با دکمه تازه پایین دوباره وارد مینی‌اپ شو.")
        send_miniapp_button(chat_id, p)
        return
    src = payload["p"]
    now = time.time()
    old = {k: p.get(k) for k in SYNC_NUM}
    old_gold = int(p.get("gold", 0))
    old_liquid = old_gold + int(p.get("bank_balance", 0)) + int(p.get("fund", 0))
    # Numeric fields with per-field caps; timestamps may not move into the
    # future or backwards (that would farm collect/cooldowns), level is
    # 1..100 and may rise at most 10 per sync.
    caps = {"level": 100, "xp": 10**7, "gold": 3*10**18, "bank_balance": 3*10**18,
            "food": 10**12, "iron": 10**12, "oil": 10**12, "pop": 10**9,
            "gem": 10**7, "workers": 10**7, "worker_level": 50,
            "wins": 10**7, "losses": 10**7, "bp_points": 10**7,
            "fund": 3*10**18, "happiness": 100, "education": 100,
            "hospital": 100, "police": 100, "terror_ops": 10**7,
            "agency_ops": 10**7, "spy_ok": 10**7}
    for k in SYNC_NUM:
        if k not in src:
            continue
        v = _clamp_num(src[k], caps.get(k, 10**15))
        if v is None:
            continue
        if k in ("shield_until", "insurance_until"):
            v = min(v, int(now) + 8 * 86400)
        elif k in ("last_collect", "jobs_last_collect", "props_last_collect",
                       "houses_last_collect", "fund_since"):
            v = max(int(old.get(k) or 0), min(v, int(now)))
        elif k == "level":
            v = max(1, min(v, int(old.get("level", 1)) + 10))
            if is_owner(p):
                v = max(v, OWNER_LEVEL)
        elif k == "gem":
            v = min(v, int(old.get("gem", 0)) + 1000)
        elif k == "bp_points":
            v = min(v, int(old.get("bp_points", 0)) + 5000)
        p[k] = v
    # Liquid wealth (cash+bank+fund) may not jump implausibly in one sync:
    # generous allowance for a long mini-app session, excess is trimmed.
    try:
        hourly = sum(production(p).values()) + hourly_income(p, "job") \
            + hourly_income(p, "prop") + hourly_income(p, "house")
    except Exception:
        hourly = 0
    allowed_gain = max(200_000_000, int(old_liquid * 0.25) + int(hourly * 72))
    new_liquid = int(p.get("gold", 0)) + int(p.get("bank_balance", 0)) + int(p.get("fund", 0))
    if new_liquid > old_liquid + allowed_gain:
        excess = new_liquid - (old_liquid + allowed_gain)
        cut = min(int(p.get("gold", 0)), excess)
        p["gold"] = int(p.get("gold", 0)) - cut
        excess -= cut
        if excess > 0:
            cut = min(int(p.get("bank_balance", 0)), excess)
            p["bank_balance"] = int(p.get("bank_balance", 0)) - cut
            excess -= cut
        if excess > 0:
            p["fund"] = max(0, int(p.get("fund", 0)) - excess)
    # Dict fields: whitelist keys and cap values per field.
    dict_defs = {"buildings": (BUILDINGS, 50), "building_count": (BUILDINGS, 1000),
                 "army": (UNITS, 10**7), "research": (RESEARCH, 50),
                 "jobs": (JOBS, 25), "props": (PROPS, 20), "houses": (HOUSES, 30),
                 "unit_level": (UNITS, 50)}
    for k, (defs, cap) in dict_defs.items():
        if isinstance(src.get(k), dict):
            cur = p.setdefault(k, {})
            for kk, vv in src[k].items():
                if kk in defs:
                    v = _clamp_num(vv, cap)
                    if v is not None:
                        cur[kk] = v
    if isinstance(src.get("missions"), dict):
        goals = {mk: goal for mk, _t, goal, _r, _w in MISSIONS}
        cur = p.setdefault("missions", {})
        for kk, vv in src["missions"].items():
            base = kk[:-8] if kk.endswith("_claimed") else kk
            if base in goals:
                v = _clamp_num(vv, goals[base])
                if v is not None:
                    # claimed flags may only move 0 -> 1 via real claim
                    if kk.endswith("_claimed"):
                        cur[kk] = 1 if cur.get(kk) else 0
                    else:
                        cur[kk] = v
    # Lists: territory only known cities, achievements/bp only known ids.
    if isinstance(src.get("territory"), list):
        known = {c[0] for c in NPC_CITIES}
        p["territory"] = list(dict.fromkeys(
            x for x in src["territory"] if isinstance(x, str) and x in known))[:100]
    if isinstance(src.get("achievements"), list):
        known = {a[0] for a in ACHIEVEMENTS}
        p["achievements"] = list(dict.fromkeys(
            x for x in src["achievements"] if x in known))[:100]
    if isinstance(src.get("bp_claimed"), list):
        p["bp_claimed"] = sorted({i for i in src["bp_claimed"]
                                   if isinstance(i, int) and 0 <= i < len(BP_TIERS)})
    if isinstance(src.get("revenge"), list):
        p["revenge"] = [safe_text(x, 64) for x in src["revenge"][:50]
                         if isinstance(x, str) and safe_text(x, 64)]
    if isinstance(src.get("portfolio"), dict):
        pf = {}
        for kk, vv in src["portfolio"].items():
            if kk in ASSETS and isinstance(vv, dict):
                pf[kk] = {"qty": max(0.0, min(10**12, float(vv.get("qty") or 0)
                                               if isinstance(vv.get("qty"), (int, float)) else 0)),
                          "avg": _clamp_num(vv.get("avg"), 10**12) or 0}
        # Portfolio value may not jump implausibly either.
        old_pf = portfolio_value(p) if p.get("portfolio") else 0
        p["portfolio"] = pf
        if portfolio_value(p) > old_pf + allowed_gain and pf:
            p["portfolio"] = {}
    if "loan" in src:
        ln = src["loan"]
        old_loan = p.get("loan")
        if ln is None:
            # Debt can only disappear if gold dropped by at least the due
            # amount (real repayment inside the mini-app).
            if not old_loan or old_gold - int(p.get("gold", 0)) >= loan_due(p) * 0.9:
                p["loan"] = None
        elif isinstance(ln, dict) and isinstance(ln.get("amount"), (int, float)):
            amount = _clamp_num(ln["amount"], 10**13) or 0
            if old_loan and amount < int(old_loan.get("amount", 0)) and \
                    old_gold - int(p.get("gold", 0)) < (int(old_loan.get("amount", 0)) - amount) * 0.9:
                pass  # keep old loan: reduction without payment is forged
            elif amount > 0:
                p["loan"] = {"amount": amount, "rate": 0.10,
                             "due": min(_clamp_num(ln.get("due"), 10**12) or int(now),
                                        int(now) + 30 * 86400),
                             "taken": min(_clamp_num(ln.get("taken"), 10**12) or int(now),
                                          int(now))}
    # Commanders: new ones only if their price was actually paid.
    if isinstance(src.get("commanders_owned"), list):
        spent = max(0, old_gold - int(p.get("gold", 0)))
        for k in src["commanders_owned"][:200]:
            if k in COMMANDERS and k not in p["commanders_owned"]:
                price = int(COMMANDERS[k].get("price", 0))
                if price <= spent:
                    spent -= price
                    p["commanders_owned"].append(k)
    if src.get("commander") in COMMANDERS and src["commander"] in p["commanders_owned"]:
        p["commander"] = src["commander"]
    if isinstance(src.get("city"), str) and safe_text(src["city"]):
        p["city"] = safe_text(src["city"])
    if src.get("alliance") is None or src.get("alliance") in ALLIANCES:
        p["alliance"] = src.get("alliance")
    if isinstance(src.get("real_cd"), dict):
        cur = p.setdefault("real_cd", {})
        for kk, vv in src["real_cd"].items():
            if isinstance(kk, str) and len(kk) <= 32 and isinstance(vv, (int, float)):
                # Cooldowns may not move backwards.
                cur[kk] = max(float(cur.get(kk) or 0), min(float(vv), now))
    for field, defs in (("job_items", JOBS), ("prop_items", PROPS), ("house_items", HOUSES)):
        if isinstance(src.get(field), dict):
            cur = {}
            for kk, lst in list(src[field].items())[:40]:
                if kk in defs and isinstance(lst, list):
                    cur[kk] = [{"id": _clamp_num(it.get("id"), 10**12) or 0,
                                "lvl": max(1, min(50, _clamp_num(it.get("lvl"), 50) or 1))}
                               for it in lst[:defs[kk]["cap"]] if isinstance(it, dict)]
            p[field] = cur
    if _clamp_num(src.get("item_seq"), 10**12):
        p["item_seq"] = max(int(p.get("item_seq", 0)), _clamp_num(src["item_seq"], 10**12))
    ensure_fields(p)
    save()
    send(chat_id,
         f"✅ <b>سینک انجام شد!</b> پیشرفت مینی‌اپ روی حساب ربات نشست.\n{header(p)}",
         kb([[("👑 منوی اصلی", "menu"), ("💰 موجودی", "balance")]]))
    send_miniapp_button(chat_id, p)

# ---------------------------------------------------------------- screens
def screen_city(p):
    prod = production(p)
    lines = [f"🏰 <b>{p['city']}</b>", header(p), "", "📦 تولید ساعتی:"]
    lines += [f"• {RES_FA[r]}: {fmt(v)}" for r, v in prod.items()]
    ensure_fields(p)
    lines += ["", "🏗 املاک و ساختمان‌ها (تعداد × لول):"]
    lines += [f"• {b['name']} ×{p['building_count'][k]} | لول {p['buildings'][k]}" for k, b in BUILDINGS.items()]
    lines += [f"• 👷 کارگرها ×{fmt(p['workers'])} | لول {p['worker_level']}",
              f"• 👥 جمعیت شهر: {exact(p['pop'])} نفر (رشد حدود {exact(pop_growth_per_hour(p))} نفر در ساعت؛ با کارگر، ساختمان و رضایت بیشتر می‌شود)"]
    if p["territory"]:
        lines += ["", "🏴 شهرهای تصرف‌شده: " + "، ".join(p["territory"])]
    lines += ["", "🏠 مسکن شهر:"]
    lines += [f"• {d['name']} ×{p['houses'].get(k, 0)} | جمعیت +{exact(d['pop'] * p['houses'].get(k, 0))}"
              for k, d in HOUSES.items()]
    return "\n".join(lines), kb([[("💰 جمع‌آوری منابع", "collect"), ("🏗 ساختمان‌ها", "build")],
                                 [("🏠 مسکن: خانه و ویلا", "houses"), ("💼 مشاغل", "jobs")],
                                 [("🧺 خرید گروهی", "bulk_buy"), ("⬆️ ارتقای گروهی", "bulk_up")],
                                 [("🏷 اسم شهر", "city_name"), ("🧭 راهنمای قدم‌به‌قدم", "guide")], BACK])

def property_cost(p, k) -> int:
    ensure_fields(p)
    count = p["building_count"].get(k, 0)
    return int(BUILDINGS[k]["base"] * 10 * (1.6 ** max(0, count - 1)) * (1 if count else 0.5))

def screen_build(p, page=0):
    ensure_fields(p)
    lines = ["🏗 <b>املاک و ساختمان‌ها</b>", header(p), "",
             "روی هر ساختمان بزن تا یکی خریده بشه؛ جزئیات و ارتقا با دکمهٔ «جزئیات» 👇"]
    rows = []
    for k, b in BUILDINGS.items():
        rows.append([(f"{b['name']} (×{fmt(p['building_count'][k])})", f"buy1_bldg:{k}:p{page}"),
                     ("جزئیات", f"bldg:{k}")])
    rows, nav = paginate(rows, page, "build_page")
    if nav:
        rows.append(nav)
    rows.append([("🧺 خرید گروهی ساختمان‌ها", "bulk_preview:buy:building"),
                 ("⬆️ ارتقای گروهی ساختمان‌ها", "bulk_preview:up:building")])
    rows.append([("🏠 مسکن: خانه و ویلا", "houses")])
    rows.append(BACK)
    return "\n".join(lines), kb(rows)

def screen_bldg(p, k):
    ensure_fields(p)
    b = BUILDINGS[k]
    lvl, count = p["buildings"][k], p["building_count"][k]
    up_cost = int(b["base"] * (1.8 ** lvl)) if count else property_cost(p, k)
    prod_line = (f"📦 تولید هر عدد: {fmt(b['prod'])} {RES_FA[b['res']]} در ساعت\n"
                 if b["res"] else "")
    text = (f"{b['name']}\n{header(p)}\n\n"
            f"🔢 تعداد ملک: ×{fmt(count)}\n"
            f"⭐ لول: {lvl}\n{prod_line}\n"
            f"🏘 قیمت ملک تازه: {fmt(property_cost(p, k))} طلا\n"
            f"⬆️ ارتقا به لول {lvl+1}: {fmt(up_cost)} طلا")
    rows = [[(f"🏘 خرید ملک تازه ({fmt(property_cost(p, k))} طلا)", f"buy_prop:{k}")],
            [(f"⬆️ ارتقا به لول {lvl+1} ({fmt(up_cost)} طلا)", f"build:{k}")],
            [("🏗 ساختمان‌ها", "build")], BACK]
    return text, kb(rows)

def screen_army(p, page=0):
    ensure_fields(p)
    locked = not military_unlocked(p)
    lines = ["🪖 <b>ارتش امپراتوری</b>", header(p), "",
             military_lock_text(p) if locked else
             "روی هر نیرو بزن تا یکی خریده بشه؛ جزئیات و خرید ۱۰تایی و ارتقا با دکمهٔ «جزئیات» 👇"]
    rows = []
    for k, u in UNITS.items():
        if u.get("cat"):
            continue
        rows.append([(f"{'🔒 ' if locked else ''}{u['name']} (×{fmt(p['army'][k])})",
                      f"buy1_unit:{k}:p{page}"), ("جزئیات", f"unit:{k}")])
    rows, nav = paginate(rows, page, "army_page")
    if nav:
        rows.append(nav)
    rows.append([("🧺 خرید گروهی نظامی", "bulk_preview:buy:army"),
                 ("⬆️ ارتقای گروهی نظامی", "bulk_preview:up:army")])
    rows.append([("🛩 نیروی هوایی و پدافند", "airforce"), ("⚔️ حمله به شهرها", "war")])
    rows.append(BACK)
    return "\n".join(lines), kb(rows)

def screen_war(p):
    rows, lines = [], ["⚔️ <b>نقشه جنگ</b> — شهر هدف را انتخاب کن:", header(p), ""]
    if not military_unlocked(p):
        lines.append(military_lock_text(p))
    for i, (name, tier, loot) in enumerate(NPC_CITIES):
        taken = " ✅ تصرف‌شده" if name in p["territory"] else ""
        lines.append(f"🏴 {name} | سطح {tier} | قدرت دشمن ~{fmt(loot*2)} | غنیمت ~{fmt(loot)} طلا{taken}")
        if not taken:
            lock = "🔒 " if not military_unlocked(p) else ""
            rows.append([(f"{lock}⚔️ حمله به {name}", f"attack:{i}")])
    if p["revenge"]:
        lines.append("\n😡 دشمنانی که به تو حمله کردند و منتظر انتقام‌اند:")
        for i, r in enumerate(p["revenge"][-3:]):
            lock = "🔒 " if not military_unlocked(p) else ""
            rows.append([(f"{lock}🔥 انتقام از {r}", f"revenge:{i}")])
    rows.append([("🛡 خرید سپر ۲۴ ساعته (۵۰۰٬۰۰۰ طلا)", "shield")])
    rows.append(BACK)
    return "\n".join(lines), kb(rows)

def battle(p, enemy_name: str, enemy_power: float, loot: int) -> str:
    cmd = COMMANDERS.get(p["commander"] or "", {})
    atk = power(p) * random.uniform(0.85, 1.2)
    lines = [f"⚔️ <b>نبرد با {enemy_name}</b>", f"قدرت ارتش تو: {fmt(atk)} | قدرت دشمن: {fmt(enemy_power)}", ""]
    stages = ["🌅 مرحله ۱: پهپادها و موشک‌ها شلیک شدند!", "🛡 مرحله ۲: تانک‌ها وارد میدان شدند!",
              "✈️ مرحله ۳: جنگنده‌ها آسمان را گرفتند!", "🏰 مرحله ۴: حمله نهایی به دژ شهر!"]
    score = 0
    for i, s in enumerate(stages):
        lines.append(s)
        if i == 0 and p["commander"] == "nader":
            lines.append("⚔️ یورش افشاری نادرشاه! خسارت دو برابر شد!"); score += 1
        if i == 1 and p["commander"] == "cyrus":
            lines.append("👑 فرمان شاهنشاهی کوروش! این مرحله بدون تلفات برده شد!"); score += 1; continue
        if atk * random.uniform(0.7, 1.3) > enemy_power * random.uniform(0.7, 1.3):
            lines.append("✅ این مرحله را بردیم!"); score += 1
        else:
            lines.append("❌ دشمن این مرحله را گرفت...")
    win = score >= 3 or atk > enemy_power * 1.6
    loss_rate = max(0.02, 0.25 - 0.07 * p["research"]["med"]) * (0.5 if win else 1.0)
    losses = []
    ensure_fields(p)
    for u in UNITS:
        dead = int(p["army"].get(u, 0) * loss_rate * random.uniform(0.5, 1.0))
        if dead:
            p["army"][u] -= dead
            losses.append(f"{UNITS[u]['name']} {fmt(dead)}")
    if losses:
        lines.append("💀 تلفات: " + "، ".join(losses))
    if win:
        gain = int(loot * random.uniform(0.9, 1.4) * (1.2 if p["commander"] == "nader" else 1.0))
        p["gold"] += gain; p["food"] += loot // 4; p["iron"] += loot // 6
        p["wins"] += 1
        lines.append(f"\n🏆 <b>پیروزی!</b> غنیمت: {fmt(gain)} طلا + منابع دیگر 🎉")
        lines.append(add_xp(p, 60))
    else:
        p["losses"] += 1
        lines.append("\n💔 شکست خوردیم... ارتش را قوی‌تر کن و برگرد، فرمانده!")
        lines.append(add_xp(p, 15))
    mission_bump(p, "war"); mission_bump(p, "w_war")
    ach = check_achievements(p)
    if ach:
        lines.append(ach)
    return "\n".join(x for x in lines if x), win

def screen_market(p):
    prices = market_prices()
    lines = ["🏪 <b>بازار امپراتوری</b> — قیمت‌ها هر ساعت عوض می‌شوند!", header(p), ""]
    rows = []
    for r in ("food", "iron", "oil"):
        lines.append(f"{RES_FA[r]}: هر واحد {prices[r]} طلا")
        rows.append([(f"خرید ۱۰۰۰ {RES_FA[r]}", f"buy:{r}"), (f"فروش ۱۰۰۰ {RES_FA[r]}", f"sell:{r}")])
    auc = STATE.get("auction")
    if auc:
        left = max(0, int(auc["ends"] - time.time()))
        lines.append(f"\n🔨 <b>حراج زنده:</b> {auc['item']} | بالاترین پیشنهاد: {fmt(auc['bid'])} طلا توسط {auc['bidder']} | {left//60} دقیقه مانده")
        rows.append([(f"🔨 پیشنهاد {fmt(int(auc['bid']*1.2))} طلا", "bid")])
    else:
        rows.append([("🔨 شروع حراج جدید", "auction_new")])
    rows.append(BACK)
    return "\n".join(lines), kb(rows)

def market_prices() -> dict:
    seed = int(time.time() // 3600)
    rng = random.Random(seed)
    return {"food": rng.randint(2, 6), "iron": rng.randint(6, 14), "oil": rng.randint(15, 35)}

AUCTION_ITEMS = ["👑 تاج طلایی کوروش (+۵٪ درآمد)", "🚀 موشک فوق‌سنگین سجیل", "💎 صندوق ۱۰۰ الماس",
                 "🎖 مدال فرمانده افسانه‌ای", "🛸 پهپاد نامرئی شاهد X"]

def screen_alliance(p):
    lines = ["🤝 <b>اتحادها</b>", header(p), ""]
    rows = []
    if p["alliance"]:
        lines.append(f"اتحاد تو: <b>{p['alliance']}</b>")
        lines.append("اعضا با هم به جنگ می‌روند و منابع به اشتراک می‌گذارند.")
        rows.append([("⚔️ جنگ اتحاد (غنیمت مشترک)", "alliance_war")])
        rows.append([("🎁 درخواست کمک منابع از متحدان", "alliance_help")])
        rows.append([("🚪 ترک اتحاد", "alliance_leave")])
    else:
        lines.append("عضو اتحادی نیستی. یکی را انتخاب کن:")
        for i, a in enumerate(ALLIANCES):
            rows.append([(f"پیوستن به {a}", f"alliance_join:{i}")])
    rows.append(BACK)
    return "\n".join(lines), kb(rows)

def screen_spy(p):
    lines = ["🕵 <b>سازمان اطلاعات امپراتوری</b>", header(p), "",
             f"عملیات موفق تا حالا: {p['spy_ok']}",
             "• جاسوسی: اطلاعات و غنیمت از شهر دشمن (۵۰٬۰۰۰ طلا)",
             "• خرابکاری: نابودی بخشی از ارتش و انبار دشمن (۱۵۰٬۰۰۰ طلا)",
             "شانس موفقیت با تحقیق «شبکه اطلاعاتی» بیشتر می‌شود."]
    rows = [[("🕵 عملیات جاسوسی", "spy_do")], [("💣 خرابکاری", "sabotage")], BACK]
    return "\n".join(lines), kb(rows)

def screen_research(p):
    rows, lines = [], ["🔬 <b>تحقیق و فناوری</b>", header(p), ""]
    if p["building_count"].get("lab", 0) == 0:
        lines.append("⚠️ اول آزمایشگاه تحقیق بساز تا فناوری‌ها باز شوند!")
    for k, r in RESEARCH.items():
        lvl = p["research"][k]
        cost = int(r["base"] * (2.2 ** lvl))
        lines.append(f"{r['name']} سطح {lvl} — {r['desc']} | هزینه: {fmt(cost)} طلا")
        rows.append([(f"🔬 {r['name']} ⬆️ {fmt(cost)}", f"research:{k}")])
    rows.append(BACK)
    return "\n".join(lines), kb(rows)

MISSIONS = [
    ("collect", "💰 ۳ بار منابع جمع کن", 3, 20000, False),
    ("war", "⚔️ در ۲ نبرد شرکت کن", 2, 30000, False),
    ("train", "🪖 ۵۰ نیرو آموزش بده", 50, 25000, False),
    ("w_war", "🏴 هفتگی: ۱۰ نبرد", 10, 300000, True),
    ("w_build", "🏗 هفتگی: ۵ ارتقای ساختمان", 5, 200000, True),
]

def screen_missions(p):
    mission_bump(p, "_check", 0)
    rows, lines = [], ["🎯 <b>مأموریت‌های روزانه و هفتگی</b>", header(p), ""]
    for key, title, goal, reward, _weekly in MISSIONS:
        done = p["missions"].get(key, 0)
        claimed = p["missions"].get(key + "_claimed", 0)
        status = "✅ گرفته شد" if claimed else f"{min(done,goal)}/{goal}"
        lines.append(f"{title} — جایزه {fmt(reward)} طلا | {status}")
        if done >= goal and not claimed:
            rows.append([(f"🎁 گرفتن جایزه: {title}", f"mission_claim:{key}")])
    rows.append(BACK)
    return "\n".join(lines), kb(rows)

BP_TIERS = [(100, "gold", 100000), (300, "gem", 20), (600, "gold", 500000),
            (1000, "gem", 50), (1600, "gold", 2000000), (2500, "gem", 150)]

def screen_battlepass(p):
    rows = []
    lines = [f"🎟 <b>بتل‌پس سیزن {STATE['season']}</b>", header(p), "",
             f"امتیاز تو: {p['bp_points']} ⭐ (با هر فعالیت امتیاز می‌گیری)", ""]
    for i, (need, res, amount) in enumerate(BP_TIERS):
        state = "✅ گرفته شد" if i in p["bp_claimed"] else ("🎁 آماده گرفتن" if p["bp_points"] >= need else f"🔒 {need} امتیاز")
        lines.append(f"مرحله {i+1}: {fmt(amount)} {RES_FA[res]} — {state}")
        if p["bp_points"] >= need and i not in p["bp_claimed"]:
            rows.append([(f"🎁 گرفتن جایزه مرحله {i+1}", f"bp_claim:{i}")])
    rows.append(BACK)
    return "\n".join(lines), kb(rows)

def screen_leaderboard(p):
    entries = [(name, lvl, gold, False) for name, lvl, gold in NPC_PLAYERS]
    for pl in STATE["players"].values():
        entries.append((pl["name"] + (" 👑" if is_owner(pl) else "") + f" | 🏰 {pl.get('city','')}", pl["level"], pl["gold"], pl["id"] == p["id"]))
    entries.sort(key=lambda e: -e[2])
    lines = ["🏆 <b>لیدربورد ثروتمندترین امپراتورها</b>", ""]
    for i, (name, lvl, gold, me) in enumerate(entries[:12], 1):
        mark = " ⬅️ تو" if me else ""
        lines.append(f"{i}. {name} — لول {lvl} — {fmt(gold)} طلا{mark}")
    lines += ["", "⚔️ قوی‌ترین ارتش‌ها:"]
    strong = sorted(STATE["players"].values(), key=lambda pl: -power(pl))[:5]
    for i, pl in enumerate(strong, 1):
        lines.append(f"{i}. {pl['name']} — قدرت {fmt(power(pl))}")
    return "\n".join(lines), kb([BACK])

def screen_admin(p):
    """Owner-only admin panel; every other player is rejected."""
    ensure_fields(p)
    if not is_owner(p):
        set_alert(p, "⛔ این بخش فقط برای مدیر ربات است.")
        return "⛔ <b>دسترسی رد شد</b>\nپنل مدیریت فقط برای مدیر ربات است.", kb([BACK])
    players = list(STATE.get("players", {}).values())
    total_gold = sum(int(pl.get("gold", 0)) for pl in players)
    lines = ["🛠 <b>پنل مدیریت امپراتوری فایتر</b>", header(p), "",
             f"👑 مدیر/مالک: <b>{p['name']}</b> (آیدی قفل‌شده)",
             f"👥 بازیکن‌ها: <b>{exact(len(players))}</b> نفر",
             f"🪙 مجموع طلای بازیکن‌ها: <b>{exact(total_gold)}</b>",
             f"⭐ لول تو: <b>{p['level']}</b> | 💵 موجودی تو: <b>$ {exact(p['gold'])}</b>",
             "", "موجودی اولیهٔ ۵۰ میلیارد و لول ۴۰ فقط مخصوص آیدی توست و هیچ بازیکن دیگری مالک نمی‌شود.",
             "", "⭐ <b>تنظیم لول بازیکن:</b>",
             "روی پیام بازیکن ریپلای کن و بنویس: <code>تنظیم لول ۳۰</code>",
             "یا با یوزرنیم: <code>تنظیم لول @username 30</code>",
             "لول بازیکن دقیقاً همان عدد می‌شود (۱ تا ۱۰۰) و به خودش هم اطلاع داده می‌شود.",
             f"🔒 نیروی نظامی و هوایی برای بقیه از لول {MILITARY_LEVEL} باز می‌شود."]
    return "\n".join(lines), kb([[("👑 منوی اصلی", "menu"), ("💰 موجودی", "balance")], BACK])

def screen_profile(p):
    lines = ["👤 <b>پروفایل فرمانده</b>", header(p), "",
             f"نام: {p['name']}" + (" 👑 مالک بازی" if is_owner(p) else ""),
             f"⭐ لول {p['level']} | تجربه {p['xp']}/{p['level']*100}",
             f"🏆 پیروزی {p['wins']} | 💔 شکست {p['losses']} | 🕵 جاسوسی موفق {p['spy_ok']}",
             f"🤝 اتحاد: {p['alliance'] or 'ندارد'}",
             f"👥 جمعیت شهر: {exact(p.get('pop', 0))} نفر",
             f"👷 کارگرها: {fmt(p.get('workers', 0))} نفر (سطح {p.get('worker_level', 1)})",
             f"🏘 املاک: {sum(p.get('building_count', {}).values())} ملک | 🏠 مسکن: {sum(p.get('houses', {}).values())} واحد | 🏦 بدهی: {fmt(loan_due(p))} طلا",
             f"📈 درآمد ساعتی کل: +{exact(total_hourly_income(p))} سکه",
             f"📈 سبد بورس: {fmt(portfolio_value(p))} طلا | 💼 صندوق: {fmt(p.get('fund', 0))} طلا",
             f"💸 انتقال‌ها: {p.get('transfers_sent', 0)} ارسال ({fmt(p.get('gold_sent', 0))} طلا) | "
             f"{p.get('transfers_received', 0)} دریافت ({fmt(p.get('gold_received', 0))} طلا)",
             "", "🏅 دستاوردها:"]
    for key, title, desc, _r in ACHIEVEMENTS:
        lines.append(f"{'✅' if key in p['achievements'] else '🔒'} {title} — {desc}")
    rows = [[("🎖 تغییر فرمانده", "commanders"), ("🏷 اسم شهر", "city_name")],
            [("🧭 راهنمای قدم‌به‌قدم", "guide"), ("🏠 مسکن", "houses")], BACK]
    return "\n".join(lines), kb(rows)

def screen_commanders(p, dyn=None, start=False, page=0):
    ensure_fields(p)
    cur = COMMANDERS.get(p["commander"] or "", {})
    if dyn is None:
        if start and not cur:
            lines = ["👑 <b>اول فرمانده‌ات را انتخاب کن</b>",
                     f"💵 موجودی: $ {exact(p['gold'])} | لول تو: {p['level']}",
                     "پادشاهان ایران از هخامنشی تا پهلوی اینجان؛ اول سلسله را انتخاب کن 👑",
                     "فرمانده‌های رایگان شروع هم داخل سلسله‌ها هستن 🆓", ""]
        else:
            lines = ["🎖 <b>فرمانده‌های امپراتوری</b>",
                     f"فرماندهٔ فعلی: <b>{cur.get('name', 'انتخاب نشده')}</b>"
                     + (f" | {cur['dyn_name']}" if cur else ""),
                     "پادشاهان ایران از هخامنشی تا پهلوی؛ سلسله را انتخاب کن 👑", ""]
        rows = []
        for key, label in DYNASTIES:
            kings = [c for c in COMMANDERS.values() if c["dyn"] == key]
            owned_n = sum(1 for k, c in COMMANDERS.items()
                          if c["dyn"] == key and k in p["commanders_owned"])
            rows.append([(f"{label} — {len(kings)} فرمانده (داری: {owned_n})",
                          f"cmd_dyn:{key}")])
        if cur:
            rows.append(BACK)
        return "\n".join(lines), kb(rows)
    label = dict(DYNASTIES)[dyn]
    lines = [f"🎖 <b>فرمانده‌های {label}</b>",
             f"💵 موجودی: $ {exact(p['gold'])} | لول تو: {p['level']}",
             "روی هر پادشاه بزن تا فرمانده‌ات شود 👑", ""]
    rows = []
    for k, c in COMMANDERS.items():
        if c["dyn"] != dyn:
            continue
        if p["commander"] == k:
            tag = "✅ فعلی"
        elif k in p["commanders_owned"]:
            tag = "✔ داری" if c["price"] else "🆓 رایگان"
        else:
            tag = f"$ {exact(c['price'])}"
        rows.append([(f"{c['name']} | {c['dyn_name']} — {tag}", f"commander:{k}")])
    rows, nav = paginate(rows, page, f"cmd_dyn:{dyn}")
    if nav:
        rows.append(nav)
    rows.append([("🔙 سلسله‌ها", "commanders")])
    if cur:
        rows.append(BACK)
    return "\n".join(lines), kb(rows)

def screen_workers(p):
    ensure_fields(p)
    lines = ["👷 <b>کارگرهای امپراتوری</b>", header(p), "",
             f"👷 تعداد کارگر: <b>{fmt(p['workers'])}</b> نفر | سطح کارگر: {p['worker_level']}"]
    rows = [
        [(f"💰 برداشت درآمد کارگرها ({exact(accrued_income(p, 'job'))} سکه)", "withdraw_jobs")],
        [(f"⬆️ ارتقای کارگرها — لول {p['worker_level']}→{p['worker_level']+1} ({exact(worker_upgrade_cost(p))}س)", "worker_upgrade")],
        [("💼 مشاغل و لیست کارگرها", "jobs")],
        [("🧺 خرید گروهی کارگرها", "bulk_preview:buy:job"),
         ("⬆️ ارتقای گروهی کارگرها", "bulk_preview:up:job")],
        BACK,
    ]
    return "\n".join(lines), kb(rows)

def jobs_total(p) -> int:
    ensure_fields(p)
    return sum(p["jobs"].values())

def screen_jobs(p, page=0):
    """Ocean style: one full-width blue button per job,
    «👨‍🍳 آشپز — +۵/196,966س (×9)» = income/hour / next price in coins (×count)."""
    ensure_fields(p)
    assigned = jobs_total(p)
    free = max(0, p["workers"] - assigned)
    lines = ["💼 <b>مشاغل و لیست کارگرها</b>", header(p), "",
             f"👷 کل کارگرها: <b>{fmt(p['workers'])}</b> نفر | لول کارگر: {p['worker_level']} | "
             f"شاغل: {fmt(assigned)} | آزاد: {fmt(free)}",
             f"📈 درآمد کل ساعتی کارگرها: <b>+{exact(hourly_income(p, 'job'))} سکه</b>"]
    rows = []
    for k, job in JOBS.items():
        n = p["jobs"].get(k, 0)
        total_inc = item_total_income(p, "job", k)
        rows.append([(f"{job['name']} — +{exact(total_inc)}/{exact(job_price(p, k))}س (×{n})",
                      f"job_buy_new:{k}:p{page}")])
    rows, nav = paginate(rows, page, "jobs_page")
    if nav:
        rows.append(nav)
    rows.append([("🧺 خرید گروهی کارگرها", "bulk_preview:buy:job"),
                 ("⬆️ ارتقای گروهی کارگرها", "bulk_preview:up:job")])
    rows.append([("🔥 خرید مکس کارگرها", "max_list:job")])
    rows.append([(f"💰 برداشت درآمد کارگرها ({exact(accrued_income(p, 'job'))} سکه)", "withdraw_jobs")])
    rows.append([(f"⬆️ ارتقای کارگرها — لول {p['worker_level']}→{p['worker_level']+1} ({exact(worker_upgrade_cost(p))}س)",
                  "worker_upgrade")])
    rows.append([("🔁 جابه‌جایی و اخراج", "jobs_manage"), ("👷 کارگرها", "workers")])
    rows.append(BACK)
    return "\n".join(lines), kb(rows)

def screen_upgrade(p, kind="job", page=0):
    ensure_fields(p)
    defs = item_defs(kind)
    title = {"job": "⬆️ <b>ارتقای کارگرها و مشاغل</b>",
             "prop": "⬆️ <b>ارتقای کسب‌وکارها</b>",
             "house": "⬆️ <b>ارتقای مسکن</b>"}[kind]
    lines = [title, header(p)]
    rows = []
    for k, d in defs.items():
        items = p[f"{kind}_items"][k]
        n = len(items)
        if not items:
            continue  # uncluttered: only owned items can be upgraded
        weakest = min(items, key=lambda it: it["lvl"])
        price = item_price(p, kind, k)
        cost = int(price * 0.8 * weakest["lvl"])
        label = (f"⬆️ {d['name']} — +{exact(item_total_income(p, kind, k))}س "
                 f"(×{n}) لول {weakest['lvl']}→{weakest['lvl']+1} — {exact(cost)}س")
        rows.append([(label, f"item_up:{kind}:{k}:p{page}")])
    if not rows:
        lines += ["", "هنوز موردی نداری که ارتقا پیدا کنه؛ اول از مشاغل یا املاک بخر 👇"]
    rows, nav = paginate(rows, page, f"upgrade_page:{kind}")
    if nav:
        rows.append(nav)
    rows.append([("⬆️ ارتقای گروهی", f"bulk_preview:up:{kind}")])
    rows.append([("💼 مشاغل", "jobs"), ("🏘 املاک", "props"), ("🏠 مسکن", "houses")])
    rows.append(BACK)
    return "\n".join(lines), kb(rows)

def screen_jobs_manage(p, page=0):
    ensure_fields(p)
    lines = ["🔁 <b>جابه‌جایی و اخراج کارگرها</b>", header(p), "",
             f"کارگر آزاد: {fmt(max(0, p['workers'] - jobs_total(p)))} نفر"]
    rows = []
    for k, job in JOBS.items():
        n = p["jobs"].get(k, 0)
        if not n and p["workers"] - jobs_total(p) <= 0:
            continue
        rows.append([(f"🔁 {job['name']} (×{fmt(n)}) +۱۰ آزاد", f"job_assign:{k}:10"),
                     (f"➖ اخراج ۱۰", f"job_fire:{k}:10")])
    rows, nav = paginate(rows, page, "jobs_manage_page")
    if nav:
        rows.append(nav)
    rows.append([("💼 مشاغل", "jobs")])
    rows.append(BACK)
    return "\n".join(lines), kb(rows)

def screen_props(p, page=0):
    """Ocean style properties: «🏪 سوپرمارکت — +۱۲۰/63,405س (×9)»."""
    ensure_fields(p)
    lines = ["🏘 <b>املاک امپراتوری</b>", header(p), "",
             f"📈 درآمد کل ساعتی املاک: <b>+{exact(hourly_income(p, 'prop'))} سکه</b>"]
    rows = []
    for k, prop in PROPS.items():
        n = p["props"].get(k, 0)
        total_inc = item_total_income(p, "prop", k)
        rows.append([(f"{prop['name']} — +{exact(total_inc)}/{exact(prop_price(p, k))}س (×{n})",
                      f"prop_buy_new:{k}:p{page}")])
    rows, nav = paginate(rows, page, "props_page")
    if nav:
        rows.append(nav)
    rows.append([("🧺 خرید گروهی املاک", "bulk_preview:buy:prop"),
                 ("⬆️ ارتقای گروهی املاک", "bulk_preview:up:prop")])
    rows.append([("🔥 خرید مکس املاک", "max_list:prop")])
    rows.append([(f"💰 برداشت درآمد املاک ({exact(accrued_income(p, 'prop'))} سکه)", "withdraw_props")])
    rows.append([("🏗 ساختمان‌ها", "build"), ("🏰 شهر من", "city")])
    rows.append(BACK)
    return "\n".join(lines), kb(rows)

def screen_max_list(p, kind="job", page=0):
    """Full-width max-buy list: name stays readable (Telegram rows share
    width equally, so a side max button truncates the item label)."""
    ensure_fields(p)
    defs = item_defs(kind)
    title = {"job": "🔥 <b>خرید مکس کارگرها</b>", "prop": "🔥 <b>خرید مکس املاک</b>",
             "house": "🔥 <b>خرید مکس مسکن</b>"}[kind]
    lines = [title, header(p), "",
             "روی هر مورد بزن تا به اندازه پولت، تا سقف ظرفیت، مکس بخری 👇"]
    rows = []
    for k, d in defs.items():
        n = int(item_counts(p, kind).get(k, 0))
        mc, mt = max_affordable(p, kind, k)
        if n >= d["cap"]:
            label = f"🏁 {d['name']} (×{n}) — ظرفیت کامله"
        elif mc:
            label = f"🔥 مکس {d['name']} (×{n}) — تا {mc} تا با $ {mt:,}"
        else:
            label = f"🔥 مکس {d['name']} (×{n}) — پول کمه"
        rows.append([(label, f"max_buy:{kind}:{k}:p{page}")])
    rows, nav = paginate(rows, page, f"max_list:{kind}")
    if nav:
        rows.append(nav)
    rows.append([("🔙 برگشت", {"job": "jobs", "prop": "props", "house": "houses"}[kind]),
                 ("🏠 خانه", "menu")])
    return "\n".join(lines), kb(rows)

def screen_city_name(p):
    return (f"🏷 <b>اسم شهرت</b>\nاسم فعلی: <b>{p['city']}</b>\n\n"
            "اسم تازه شهر را همین‌جا بنویس و بفرست (مثلاً: تهران بزرگ)؛ "
            "یا بنویس: <code>اسم شهر تهران بزرگ</code>\n"
            "اسم شهر در منو، پروفایل، لیدربورد و مینی‌اپ نمایش داده می‌شود 👑",
            kb([[("🏰 شهر من", "city")], BACK]))

def level_title(p) -> str:
    lvl = int(p.get("level", 1))
    if is_owner(p) or lvl >= 40:
        return "امپراتور اعظم 👑"
    if lvl >= 35:
        return "امپراتور"
    if lvl >= 30:
        return "شاهنشاه"
    if lvl >= 25:
        return "سردار بزرگ"
    if lvl >= 20:
        return "افسانه‌ای"
    if lvl >= 15:
        return "استاد"
    if lvl >= 10:
        return "حرفه‌ای"
    if lvl >= 5:
        return "پرو"
    return "تازه‌کار"

def money(n) -> str:
    """Ocean-style full amount with thousand separators: $ 861,168."""
    return f"$ {int(n):,}"

def balance_card(p) -> str:
    """Ocean-style balance card only: exactly five lines, nothing extra."""
    ensure_fields(p)
    cash = int(p["gold"])
    bank = int(p.get("bank_balance", 0))
    crown = " 👑" if is_owner(p) else ""
    city = f" | 🏰 {p['city']}" if p.get("city") else ""
    return "\n".join([
        f"👤 {p['name']}{crown}{city}",
        f"💵 موجودی: {money(cash)}",
        f"🏦 بانک: {money(bank)}",
        f"💰 مجموع: {money(cash + bank)}",
        f"🏷 سطح: {level_title(p)} (لول {p['level']})"])

def screen_balance(p):
    """«موجودی» reply: only the card, no extra text, no buttons."""
    return balance_card(p), None

HELP_TEXT = (
    "📖 <b>راهنمای دستورهای امپراتوری فایتر</b>\n"
    "همه دستورها بدون اسلش هم کار می‌کنن؛ توی گروه و خصوصی 👑\n\n"
    "• <b>فایتر</b> / <b>شروع</b> / <b>منو</b> — منوی اصلی بازی\n"
    "• <b>موجودی</b> — طلا و منابع تو\n"
    "• <b>کارگرها</b> / <b>مشاغل</b> / <b>لیست کارگرها</b> — استخدام، شغل‌ها و تولید منابع\n"
    "• <b>اسم شهر …</b> — اسم گذاشتن برای شهرت 🏷\n"
    "• <b>جمع‌آوری</b> — برداشت محصول و منابع\n"
    "• <b>شهر من</b> / <b>ساختمان‌ها</b> — شهر و ارتقای ساختمان\n"
    "• <b>ارتش</b> / <b>نیروی هوایی</b> / <b>حمله</b> — نیرو، جنگنده و جنگ (از لول ۲۵ 🔒)\n"
    "• روی پیام بازیکن ریپلای کن و بنویس <b>حمله</b> تا بهش حمله کنی ⚔️\n"
    "• <b>بازار</b> — خریدوفروش و حراج زنده\n"
    "• <b>اتحاد</b> / <b>لیدربورد</b> / <b>برترین‌ها</b>\n"
    "• <b>مأموریت‌ها</b> / <b>بتل‌پس</b> / <b>پروفایل</b>\n"
    "• <b>سپر</b> / <b>جاسوسی</b> / <b>تحقیق</b>\n"
    "• <b>وام</b> / <b>بانک</b> — سپرده، واریز و برداشت، وام و بازپرداخت 🏦\n"
    "• <b>واریز ۱۰۰۰۰۰</b> / <b>برداشت از بانک ۱۰۰۰۰۰</b> — جابه‌جایی پول بانک 💵\n"
    "• <b>ترید</b> / <b>بورس</b> / <b>سهام</b> — خریدوفروش سهام، دلار، طلا و رمزارز 📈\n"
    "• <b>دنیای واقعی</b> — بیمه، مالیات، لاتاری، تبلیغات، گردشگری، دانشگاه، بیمارستان، پلیس، دادگاه 🌍\n"
    "• <b>تروریست‌ها</b> / <b>جاسوس‌ها</b> / <b>موساد</b> / <b>سپاه</b> — روی پیام بازیکن ریپلای کن تا هدف عملیات بشه 🌑\n"
    "• <b>املاک</b> — خرید ملک و دیدن تعداد و لول هر ساختمان 🏘\n"
    "• <b>مسکن</b> / <b>خانه‌ها</b> / <b>ویلا</b> — خانه، آپارتمان، ویلا و برج مسکونی؛ جمعیت و رضایت شهر 🏠\n"
    "• <b>خرید گروهی کارگرها</b> / <b>خرید گروهی ارتش</b> — با پول موجود، منصفانه بین همه پخش می‌شود؛ اول پیش‌نمایش 🧺\n"
    "• <b>ارتقای گروهی مشاغل</b> / <b>ارتقای گروهی ارتش</b> — ضعیف‌ترین‌ها اول ارتقا پیدا می‌کنند ⬆️\n"
    "• <b>الان چیکار کنم؟</b> / <b>راهنمای شروع</b> — بهترین قدم بعدی و هدف بعدی با نوار پیشرفت 🧭\n"
    "• <b>رویداد روزانه</b> — جنگ جهانی، بازار سیاه، حمله دشمن یا جایزه محدود؛ هر روز یکی 🔴\n"
    "• <b>مشاور</b> — مشاور جنگی هوش مصنوعی بر اساس شهر خودت 🤖\n"
    "• <b>فرمانده حرف بزن</b> — با فرمانده زنده‌ات حرف بزن 🎖\n"
    "• روی پیام بازیکن ریپلای کن و بنویس <b>تحلیل</b> — قدرتش رو در برابر خودت تحلیل می‌کنه 📊\n\n"
    "💸 <b>انتقال طلا و منابع:</b>\n"
    "روی پیام بازیکن ریپلای کن و بنویس: <code>انتقال ۱۰۰۰۰۰</code>\n"
    "یا: <code>انتقال @username 500000</code>\n"
    "عددها فارسی و انگلیسی و با هزار/میلیون/میلیارد هم قبولن: <code>انتقال ۲ میلیون</code>\n"
    "برای منبع دیگه: <code>انتقال ۵۰۰۰ غذا</code> یا <code>انتقال @username 1000 آهن</code>\n\n"
    "توی گروه فقط به همین دستورها و منشن جواب می‌دم تا اسپم نشم 😎"
)

def screen_help(p):
    return HELP_TEXT, kb([BACK])

def screen_shield(p):
    active = p["shield_until"] > time.time()
    left = ""
    if active:
        left = f"\n🛡 سپرت فعاله؛ {int((p['shield_until']-time.time())//3600)} ساعت دیگه مونده."
    lines = ["🛡 <b>سپر دفاعی امپراتوری</b>", header(p), left,
             "سپر ۲۴ ساعته: ۵۰۰٬۰۰۰ طلا — هیچ‌کس جرئت حمله به شهرت رو نداره 😎"]
    rows = [[("🛡 خرید/تمدید سپر ۲۴ ساعته", "shield")], BACK]
    return "\n".join(x for x in lines if x), kb(rows)


# ---------------------------------------------------------------- real world
def loan_cap(p) -> int:
    ensure_fields(p)
    return int(1_000_000 + p["level"] ** 2 * 100_000 + len(p["territory"]) * 5_000_000
               + sum(p["building_count"].values()) * 200_000)

def loan_due(p) -> int:
    ensure_fields(p)
    loan = p.get("loan")
    if not loan:
        return 0
    amount = loan["amount"] * (1 + loan["rate"])
    late_days = max(0.0, (time.time() - loan["due"]) / 86400)
    amount *= (1 + 0.02 * late_days)  # 2% daily late penalty
    return int(amount)

def screen_loan(p):
    ensure_fields(p)
    lines = ["🏦 <b>بانک مرکزی امپراتوری</b>", balance_card(p), "",
             "سپرده بانکی امن است؛ با دکمه یا دستور <code>واریز ۱۰۰۰۰۰</code> و "
             "<code>برداشت از بانک ۱۰۰۰۰۰</code> جابه‌جا کن.", ""]
    rows = [[("🏦 واریز نصف موجودی", "bank_dep:50"), ("🏦 واریز همه موجودی", "bank_dep:100")],
            [("💵 برداشت نصف بانک", "bank_wd:50"), ("💵 برداشت همه بانک", "bank_wd:100")]]
    if p.get("loan"):
        loan = p["loan"]
        left = (loan["due"] - time.time()) / 86400
        lines += [f"💳 وام فعلی: {fmt(loan['amount'])} طلا با سود {int(loan['rate']*100)}٪",
                  f"🧾 مبلغ قابل پرداخت الان: <b>{fmt(loan_due(p))} طلا</b>",
                  (f"⏳ سررسید: {left:.1f} روز دیگر" if left > 0 else "🚨 سررسید گذشته! هر روز ۲٪ جریمه دیرکرد می‌خوری"),
                  ""]
        rows.append([("💸 بازپرداخت کامل وام", "loan_repay:100"), ("💸 بازپرداخت نصف", "loan_repay:50")])
    else:
        cap = loan_cap(p)
        lines += [f"سقف وام تو بر اساس لول و دارایی: <b>{fmt(cap)} طلا</b>",
                  "سود وام ۱۰٪، سررسید ۳ روز، جریمه دیرکرد روزی ۲٪.", ""]
        for amount in (1_000_000, 10_000_000, 50_000_000, cap):
            if amount <= cap:
                rows.append([(f"🏦 وام {fmt(amount)} طلا", f"loan_take:{amount}")])
    rows.append([("📈 ترید و بورس", "trade"), ("🌍 دنیای واقعی", "real")])
    rows.append(BACK)
    return "\n".join(lines), kb(rows)

def asset_price(key: str, hours_ago: int = 0) -> int:
    base = ASSETS[key]["base"]
    hour = int(time.time() // 3600) - hours_ago
    rng = random.Random(hash((key, hour // 24)) & 0xffffffff)
    drift = rng.uniform(-0.18, 0.22)
    rng2 = random.Random(hash((key, hour)) & 0xffffffff)
    return max(1, int(base * (1 + drift) * rng2.uniform(0.94, 1.06)))

def sparkline(key: str) -> str:
    vals = [asset_price(key, h) for h in range(11, -1, -1)]
    lo, hi = min(vals), max(vals)
    bars = "▁▂▃▄▅▆▇█"
    return "".join(bars[min(7, int((v - lo) / max(1, hi - lo) * 7))] for v in vals)

def portfolio_value(p) -> int:
    ensure_fields(p)
    return int(sum(v["qty"] * asset_price(k) for k, v in p["portfolio"].items()))

def screen_trade(p):
    ensure_fields(p)
    lines = ["📈 <b>ترید و بورس امپراتوری</b> — قیمت‌ها هر ساعت عوض می‌شوند!", header(p), "",
             f"💼 ارزش سبد تو: <b>{fmt(portfolio_value(p))} طلا</b>", ""]
    rows = []
    for k, a in ASSETS.items():
        price, prev = asset_price(k), asset_price(k, 1)
        arrow = "🟢▲" if price >= prev else "🔴▼"
        held = p["portfolio"].get(k, {}).get("qty", 0)
        lines.append(f"{a['name']}: {fmt(price)} طلا {arrow} {sparkline(k)}" + (f" | داری ×{fmt(held)}" if held else ""))
        rows.append([(f"{a['name']} — {fmt(price)}", f"asset:{k}")])
    rows.append([("🏦 وام و بانک", "loan"), ("🌍 دنیای واقعی", "real")])
    rows.append(BACK)
    return "\n".join(lines), kb(rows)

def screen_asset(p, key):
    ensure_fields(p)
    a = ASSETS[key]
    price = asset_price(key)
    held = p["portfolio"].get(key, {"qty": 0, "avg": 0})
    pnl = int((price - held["avg"]) * held["qty"]) if held["qty"] else 0
    lines = [f"📊 <b>{a['name']}</b>", header(p), "",
             f"💲 قیمت لحظه‌ای: <b>{fmt(price)} طلا</b>  {sparkline(key)}",
             f"💼 موجودی تو: ×{fmt(held['qty'])}" + (f" | میانگین خرید {fmt(held['avg'])} | سود/زیان {fmt(pnl)} طلا" if held["qty"] else "")]
    rows = [[(f"🟢 خرید با {fmt(x)} طلا", f"asset_buy:{key}:{x}") for x in (100_000, 1_000_000)],
            [(f"🟢 خرید با {fmt(10_000_000)} طلا", f"asset_buy:{key}:10000000")],
            [("🔴 فروش ۲۵٪", f"asset_sell:{key}:25"), ("🔴 فروش ۵۰٪", f"asset_sell:{key}:50"),
             ("🔴 فروش همه", f"asset_sell:{key}:100")],
            [("📈 برگشت به بورس", "trade")], BACK]
    return "\n".join(lines), kb(rows)

def cd_left(p, key, hours):
    ensure_fields(p)
    return max(0.0, p["real_cd"].get(key, 0) + hours * 3600 - time.time())

def screen_real(p):
    ensure_fields(p)
    ins = "✅ فعال" if p["insurance_until"] > time.time() else "❌ ندارد"
    lines = ["🌍 <b>دنیای واقعی امپراتوری</b>", header(p), "",
             f"🛡 بیمه شهر: {ins} | 😊 رضایت مردم: {p['happiness']}٪",
             f"🎓 دانشگاه لول {p['education']} | 🏥 بیمارستان لول {p['hospital']} | 🚓 پلیس لول {p['police']}",
             f"💼 صندوق سرمایه‌گذاری: {fmt(p['fund'])} طلا | 📈 سبد بورس: {fmt(portfolio_value(p))} طلا",
             f"🏦 بدهی بانکی: {fmt(loan_due(p))} طلا"]
    rows = [
        [("🏦 وام و بانک", "loan"), ("📈 ترید و بورس", "trade")],
        [("🛡 بیمه شهر", "insurance"), ("🧾 مالیات", "tax")],
        [("🎰 لاتاری", "lottery"), ("📺 تبلیغات و رسانه", "ads")],
        [("✈️ گردشگری", "tourism"), ("🎓 دانشگاه", "university")],
        [("🏥 بیمارستان", "hospital"), ("🚓 پلیس و امنیت", "police")],
        [("⚖️ دادگاه", "court"), ("💼 صندوق سرمایه‌گذاری", "fund")],
        BACK,
    ]
    return "\n".join(lines), kb(rows)

def screen_shadow(p, target=None):
    """Ocean-slim shadow page: one short line + one full-width button per
    group; tapping executes. With a target, ops hit that player."""
    ensure_fields(p)
    suffix = f":{target['id']}" if target else ""
    if target:
        ensure_fields(target)
        head = (f"🎯 هدف: <b>{target['name']}</b> | 🏰 {target.get('city','')} | ⭐ لول {target['level']}"
                + (" | 🛡 سپر فعال!" if target.get("shield_until", 0) > time.time() else ""))
    else:
        head = "🎯 برای هدف بازیکن: روی پیامش ریپلای کن و بنویس «تروریست‌ها» یا «موساد»"
    lines = ["🌑 <b>دنیای سایه‌ها</b>", f"💵 موجودی: $ {exact(p['gold'])}", head, "",
             "☠️ <b>تروریست‌ها</b>"]
    rows = []
    for k, g in TERROR_GROUPS.items():
        rows.append([(f"{g['name']} — $ {exact(g['price'])} | قدرت {g['power']} | ریسک {int(g['risk']*100)}٪",
                      f"terror:{k}{suffix}")])
    lines.append("🕵 <b>جاسوس‌ها</b>")
    for k, g in SPY_GROUPS.items():
        rows.append([(f"{g['name']} — $ {exact(g['price'])} | شانس {int(g['chance']*100)}٪",
                      f"agency:{k}{suffix}")])
    rows.append([("🕵 سازمان اطلاعات خودم", "spy")])
    rows.append(BACK)
    return "\n".join(lines), kb(rows)

def do_shadow(p, kind: str, key: str, target_id: int | None = None):
    """Run a terror/spy op. No target = random NPC city (as before);
    with target = that player takes the loot/damage, shield blocks,
    5-minute anti-spam cooldown, target is notified."""
    ensure_fields(p)
    groups = TERROR_GROUPS if kind == "terror" else SPY_GROUPS if kind == "agency" else {}
    if key not in groups:
        return screen_shadow(p)
    g = groups[key]
    target = None
    if target_id:
        target = STATE["players"].get(str(target_id))
        if not target:
            set_alert(p, "⚠️ این بازیکن هنوز وارد بازی نشده.")
            return screen_shadow(p)
        target = ensure_fields(target)
        if target["id"] == p["id"]:
            set_alert(p, "😅 روی خودت که نمی‌تونی عملیات بزنی فرمانده!")
            return screen_shadow(p)
        now = time.time()
        if now < p.get("shadow_cd", 0):
            left = int(p["shadow_cd"] - now)
            set_alert(p, f"⏳ عملیات سایه در حال آماده‌سازیه؛ {left//60}:{left%60:02d} دیگه می‌تونی روی بازیکن بزنی.")
            return screen_shadow(p, target)
        if target.get("shield_until", 0) > now:
            set_alert(p, f"🛡 {target['name']} سپر فعال داره؛ عملیات دفع شد و چیزی کم نشد!")
            try:
                send(target["id"], f"🛡 <b>{p['name']}</b> خواست با {g['name']} روی شهرت عملیات بزنه ولی سپرت دفعش کرد!")
            except Exception:
                pass
            return screen_shadow(p, target)
    if p["gold"] < g["price"]:
        set_alert(p, f"الان امکان خرید نیست. پول کمه؛ {g['name']} $ {exact(g['price'])} می‌خواد.")
        return screen_shadow(p, target)
    p["gold"] -= g["price"]
    if target:
        p["shadow_cd"] = time.time() + 300
    if kind == "terror":
        p["terror_ops"] += 1
        chance = 1 - g["risk"]
    else:
        p["agency_ops"] += 1
        chance = min(0.97, g["chance"] + 0.03 * p["research"]["spy_t"])
    place = f"{target['name']} | 🏰 {target.get('city','')}" if target else random.choice(NPC_CITIES)[0]
    back_rows = [[("🌑 عملیات دیگر", f"shadow_t:{target['id']}" if target else "shadow")], BACK]
    if random.random() < chance:
        loot = int(g["loot"] * random.uniform(0.7, 1.4 if kind == "terror" else 1.3))
        extra = ""
        if target:
            loot = max(0, min(loot, int(target["gold"] * 0.05)))
            target["gold"] -= loot
            if kind == "terror":
                dmg = int(min(target["iron"], loot // 20))
                target["iron"] -= dmg; p["iron"] += dmg
                extra = f" + {fmt(dmg)} آهن خسارت"
            else:
                gems = min(int(target["gem"]), random.randint(1, 5))
                target["gem"] -= gems; p["gem"] += gems
                extra = f" + {gems} الماس"
        elif kind == "terror":
            p["iron"] += loot // 20
        else:
            p["gem"] += random.randint(1, 5)
            p["spy_ok"] += 1
        if kind == "spy" and target:
            p["spy_ok"] += 1
        p["gold"] += loot
        set_alert(p, f"✅ عملیات {g['name']} موفق بود! غنیمت $ {exact(loot)}{extra}")
        if target:
            if p["name"] not in target["revenge"]:
                target["revenge"].append(p["name"])
            try:
                send(target["id"],
                     f"🚨 <b>{p['name']}</b> با {g['name']} روی شهرت عملیات زد و $ {exact(loot)} غنیمت برد 😡\n"
                     "برای انتقام روی پیامش ریپلای کن و بنویس «حمله» یا «موساد» 🔥")
            except Exception:
                pass
        return (f"{g['name']} در <b>{place}</b> موفق بود! 💥\n"
                f"غنیمت: $ {exact(loot)}{extra}\n{add_xp(p, 50 if kind == 'terror' else 45)}",
                kb(back_rows))
    fine = int(g["price"] * (random.uniform(0.8, 1.6) if kind == "terror" else 0.6))
    p["gold"] = max(0, p["gold"] - fine)
    if kind == "terror":
        p["happiness"] = max(0, p["happiness"] - 5)
        if target and p["name"] not in target["revenge"]:
            target["revenge"].append(p["name"])
        elif not target:
            p["revenge"].append(place)
    set_alert(p, f"🚨 عملیات {g['name']} لو رفت! جریمه $ {exact(fine)} سوخت.")
    if target:
        try:
            send(target["id"],
                 f"🕵 <b>{p['name']}</b> خواست با {g['name']} روی شهرت عملیات بزنه ولی لو رفت و جریمه شد 😎")
        except Exception:
            pass
    return (f"🚨 عملیات {g['name']} در <b>{place}</b> لو رفت! جریمه: $ {exact(fine)} 💸",
            kb(back_rows))

def real_action(p, action):
    ensure_fields(p)
    back = kb([[("🌍 دنیای واقعی", "real")], BACK])
    if action == "insurance":
        if p["insurance_until"] > time.time():
            left = (p["insurance_until"] - time.time()) / 86400
            return f"🛡 بیمه شهرت فعاله؛ {left:.1f} روز دیگه مونده. خسارت رویدادها نصف می‌شه.", back
        cost = int(200_000 + p["pop"] * 20)
        if p["gold"] < cost:
            return f"❌ حق بیمه ۷ روزه {fmt(cost)} طلاست و طلا کافی نداری.", back
        p["gold"] -= cost
        p["insurance_until"] = time.time() + 7 * 86400
        return f"🛡 شهرت ۷ روز بیمه شد ({fmt(cost)} طلا). خسارت رویدادهای بد نصف می‌شه ✅", back
    if action == "tax":
        left = cd_left(p, "tax", 12)
        if left > 0:
            return f"🧾 مالیات رو تازه گرفتی؛ {left/3600:.1f} ساعت دیگه دوباره می‌تونی.", back
        gain = int(p["pop"] * 30 * (0.5 + p["happiness"] / 100) + sum(p["building_count"].values()) * 5000)
        p["gold"] += gain
        p["happiness"] = max(0, p["happiness"] - 3)
        p["real_cd"]["tax"] = time.time()
        return f"🧾 مالیات شهر جمع شد: +{fmt(gain)} طلا 💰 (رضایت مردم ۳٪ کم شد)", back
    if action == "lottery":
        cost = 50_000
        if p["gold"] < cost:
            return f"❌ بلیت لاتاری {fmt(cost)} طلاست.", back
        p["gold"] -= cost
        roll = random.random()
        if roll < 0.02:
            prize = 20_000_000
        elif roll < 0.10:
            prize = 2_000_000
        elif roll < 0.35:
            prize = 150_000
        else:
            prize = 0
        if prize:
            p["gold"] += prize
            return f"🎰🎉 <b>لاتاری رو بردی!</b> جایزه: {fmt(prize)} طلا 🤑", back
        return "🎰 بلیتت نبرد... دفعه بعد شاید جک‌پات مال تو باشه 🍀", back
    if action == "ads":
        left = cd_left(p, "ads", 6)
        if left > 0:
            return f"📺 کمپین تبلیغاتی در حال پخشه؛ {left/3600:.1f} ساعت دیگه نتیجه‌ش میاد.", back
        cost = 300_000
        if p["gold"] < cost:
            return f"❌ کمپین تبلیغاتی {fmt(cost)} طلا می‌خواد.", back
        p["gold"] -= cost
        gain = int(cost * random.uniform(0.6, 2.2))
        p["gold"] += gain
        p["happiness"] = min(100, p["happiness"] + 2)
        p["real_cd"]["ads"] = time.time()
        return f"📺 کمپین رسانه‌ای ترکوند! درآمد تبلیغات: {fmt(gain)} طلا (هزینه {fmt(cost)}) 🎬", back
    if action == "tourism":
        left = cd_left(p, "tourism", 8)
        if left > 0:
            return f"✈️ توریست‌ها هنوز تو شهرن؛ {left/3600:.1f} ساعت دیگه دور بعد.", back
        gain = int((50_000 + len(p["territory"]) * 40_000 + p["happiness"] * 1000) * random.uniform(0.8, 1.5))
        p["gold"] += gain
        p["pop"] += random.randint(10, 80)
        p["real_cd"]["tourism"] = time.time()
        return f"✈️ موج گردشگر اومد شهرت! درآمد هتل و بازار: +{fmt(gain)} طلا 🏨", back
    if action == "university":
        cost = int(500_000 * (1.8 ** p["education"]))
        if p["gold"] < cost:
            return f"❌ ارتقای دانشگاه به لول {p['education']+1} مبلغ {fmt(cost)} طلا می‌خواد.", back
        p["gold"] -= cost
        p["education"] += 1
        return (f"🎓 دانشگاه امپراتوری لول {p['education']} شد! تولید همه منابع +۲٪ و دانشجوها خوشحالن 📚\n{add_xp(p, 60)}", back)
    if action == "hospital":
        cost = int(400_000 * (1.8 ** p["hospital"]))
        if p["gold"] < cost:
            return f"❌ ارتقای بیمارستان به لول {p['hospital']+1} مبلغ {fmt(cost)} طلا می‌خواد.", back
        p["gold"] -= cost
        p["hospital"] += 1
        p["pop"] += 200 * p["hospital"]
        p["happiness"] = min(100, p["happiness"] + 4)
        return f"🏥 بیمارستان لول {p['hospital']} شد! سلامت و جمعیت شهر بالا رفت ❤️", back
    if action == "police":
        cost = int(350_000 * (1.8 ** p["police"]))
        if p["gold"] < cost:
            return f"❌ ارتقای پلیس به لول {p['police']+1} مبلغ {fmt(cost)} طلا می‌خواد.", back
        p["gold"] -= cost
        p["police"] += 1
        p["happiness"] = min(100, p["happiness"] + 3)
        return f"🚓 پلیس امپراتوری لول {p['police']} شد! امنیت شهر بالا رفت و دزدها فرار کردن 😎", back
    if action == "court":
        left = cd_left(p, "court", 10)
        if left > 0:
            return f"⚖️ دادگاه شلوغه؛ {left/3600:.1f} ساعت دیگه پرونده‌ت بررسی می‌شه.", back
        p["real_cd"]["court"] = time.time()
        if random.random() < 0.6:
            gain = random.randint(100_000, 900_000)
            p["gold"] += gain
            return f"⚖️ دادگاه به نفع تو رأی داد! غرامت گرفتی: +{fmt(gain)} طلا 🎉", back
        fine = random.randint(50_000, 400_000)
        p["gold"] = max(0, p["gold"] - fine)
        return f"⚖️ دادگاه جریمه‌ات کرد: {fmt(fine)} طلا 💸 وکیل بهتری بگیر فرمانده!", back
    if action == "fund":
        rows = [[("💼 سرمایه‌گذاری ۱ میلیون", "fund_in"), ("💸 برداشت از صندوق", "fund_out")],
                [("🌍 دنیای واقعی", "real")], BACK]
        return (f"💼 <b>صندوق سرمایه‌گذاری امپراتوری</b>\nموجودی صندوق تو: {fmt(p['fund'])} طلا\n"
                "سود صندوق روزی حدود ۳٪ه؛ هر وقت خواستی برداشت کن.", kb(rows))
    if action == "fund_in":
        amount = 1_000_000
        if p["gold"] < amount:
            return "❌ برای سرمایه‌گذاری ۱ میلیون طلا لازم داری.", back
        p["gold"] -= amount
        if not p["fund"]:
            p["fund_since"] = time.time()
        p["fund"] += amount
        return f"💼 {fmt(amount)} طلا رفت تو صندوق سرمایه‌گذاری. موجودی صندوق: {fmt(p['fund'])} طلا 📈", back
    if action == "fund_out":
        if not p["fund"]:
            return "💼 صندوقت خالیه فرمانده؛ اول سرمایه‌گذاری کن.", back
        days = min(365.0, max(0.0, (time.time() - float(p.get("fund_since") or time.time())) / 86400))
        gain = int(p["fund"] * (1 + 0.03 * days))
        profit = gain - p["fund"]
        p["gold"] += gain
        p["fund"] = 0
        return f"💸 از صندوق برداشت کردی: {fmt(gain)} طلا (سود {fmt(profit)} طلا) 🎉", back
    return screen_real(p)

# ---------------------------------------------------------------- actions
def do_collect(p) -> str:
    now = time.time()
    hours = min(24.0, max(0.0, (now - float(p.get("last_collect") or now)) / 3600))
    p["last_collect"] = now
    prod = production(p)
    gained = []
    for res, rate in prod.items():
        amount = int(rate * hours)
        p[res] += amount
        gained.append(f"{RES_FA[res]} +{fmt(amount)}")
    ensure_fields(p)
    happy = sum(JOBS[k]["happy"] * p["jobs"].get(k, 0) for k in JOBS) / 100
    if happy:
        p["happiness"] = max(0, min(100, p["happiness"] + happy * hours))
    mission_bump(p, "collect")
    text = ("💰 <b>منابع جمع شد!</b>\n" + "\n".join(gained)
            + f"\n👥 جمعیت شهر: {exact(p['pop'])} نفر (+{exact(pop_growth_per_hour(p))}/ساعت)")
    if random.random() < 0.25:
        text += "\n\n" + do_event(p)
    text += "\n" + add_xp(p, 10)
    ach = check_achievements(p)
    if ach:
        text += "\n" + ach
    return text.strip()

def do_event(p) -> str:
    title, res, amount = random.choice(EVENTS)
    ensure_fields(p)
    if amount < 0 and p["insurance_until"] > time.time():
        amount //= 2
        title += " (بیمه نصف خسارت را داد 🛡)"
    if amount < 0 and p["police"] > 0:
        amount = int(amount * max(0.4, 1 - 0.1 * p["police"]))
    p[res] = max(0, p[res] + amount)
    sign = "+" if amount > 0 else ""
    return f"🎲 <b>رویداد زنده:</b> {title}\n{RES_FA[res]} {sign}{fmt(amount)}"


def cat_power(p, cats, kind="atk"):
    ensure_fields(p)
    return sum(UNITS[u][kind] * c * (1 + 0.15 * (p["unit_level"].get(u, 1) - 1))
               for u, c in p["army"].items()
               if u in UNITS and UNITS[u].get("cat") in cats)

def do_pvp(p, target_id: int, mode: str):
    ensure_fields(p)
    target = STATE["players"].get(str(target_id))
    if not target:
        return "⚠️ این بازیکن هنوز وارد بازی نشده.", kb([BACK])
    target = ensure_fields(target)
    if target["id"] == p["id"]:
        return "😅 به خودت که نمی‌تونی حمله کنی فرمانده!", kb([BACK])
    if not military_unlocked(p):
        return military_lock_screen(p, "war")
    now = time.time()
    if now < p.get("pvp_cd", 0):
        left = int(p["pvp_cd"] - now)
        return (f"⏳ ارتش در حال آماده‌سازیه؛ {left//60}:{left%60:02d} دیگه می‌تونی حمله کنی.",
                kb([[("⚔️ جنگ و تصرف", "war")], BACK]))
    if target.get("shield_until", 0) > now:
        return (f"🛡 {target['name']} سپر فعال داره؛ حمله‌ات دفع شد!",
                kb([[("⚔️ جنگ و تصرف", "war")], BACK]))
    modes = {
        "ground": ("🪖 حمله زمینی", power(p), power(target, "def")),
        "air": ("🛩 حمله هوایی", cat_power(p, ("fighter",)) + UNITS["jet"]["atk"] * p["army"].get("jet", 0),
                power(target, "def") * 0.5 + cat_power(target, ("airdef_t",), "def")),
        "missile": ("🚀 حمله موشکی", cat_power(p, ("missile_t",)) + UNITS["missile"]["atk"] * p["army"].get("missile", 0),
                    power(target, "def") * 0.3 + cat_power(target, ("airdef_t",), "def") * 1.2),
        "bomber": ("🦇 بمباران", cat_power(p, ("bomber",)),
                   power(target, "def") * 0.4 + cat_power(target, ("airdef_t", "fighter"), "def")),
    }
    title, atk, dfn = modes.get(mode, modes["ground"])
    if atk <= 0:
        return (f"❌ برای {title} هیچ نیرویی نداری! اول از ارتش/نیروی هوایی بخر.",
                kb([[("🛩 نیروی هوایی", "airforce"), ("🪖 ارتش", "army")], BACK]))
    p["pvp_cd"] = now + 300
    atk_r = atk * random.uniform(0.85, 1.2)
    dfn_r = max(1.0, dfn) * random.uniform(0.85, 1.2)
    lines = [f"⚔️ <b>{title} به {target['name']} | 🏰 {target.get('city','')}</b>",
             f"قدرت حمله تو: {fmt(atk_r)} | قدرت دفاع او: {fmt(dfn_r)}", ""]
    stages = {"ground": ["🌅 تانک‌ها و پیاده‌نظام پیشروی کردند!", "💥 نبرد تن‌به‌تن در خیابان‌های شهر!"],
              "air": ["🛩 جنگنده‌ها آسمان شهر را گرفتند!", "🎯 پدافند دشمن شلیک کرد!"],
              "missile": ["🚀 موشک‌ها شلیک شدند!", "🛡 پدافند موشکی فعال شد!"],
              "bomber": ["🦇 بمب‌افکن‌ها بالای شهر رسیدند!", "💣 بمباران شروع شد!"]}[mode]
    score = 0
    for st in stages + ["🏰 حمله نهایی!"]:
        lines.append(st)
        if atk_r * random.uniform(0.7, 1.3) > dfn_r * random.uniform(0.7, 1.3):
            lines.append("✅ این مرحله را بردیم!"); score += 1
        else:
            lines.append("❌ دشمن این مرحله را گرفت...")
    win = score >= 2
    loss_rate = 0.08 if win else 0.18
    losses = []
    for u in UNITS:
        dead = int(p["army"].get(u, 0) * loss_rate * random.uniform(0.3, 1.0))
        if dead:
            p["army"][u] -= dead
            losses.append(f"{UNITS[u]['name']} {fmt(dead)}")
    if losses:
        lines.append("💀 تلفات تو: " + "، ".join(losses))
    if win:
        loot = int(min(target["gold"] * 0.08, 5_000_000 + target["level"] * 200_000))
        loot = max(0, loot)
        target["gold"] -= loot; p["gold"] += loot; p["wins"] += 1
        lines.append(f"\n🏆 <b>پیروزی!</b> غنیمت: {fmt(loot)} طلا از {target['name']} 🎉")
        lines.append(add_xp(p, 50))
    else:
        p["losses"] += 1
        lines.append(f"\n💔 حمله به {target['name']} شکست خورد...")
        lines.append(add_xp(p, 10))
    if p["name"] not in target["revenge"]:
        target["revenge"].append(p["name"])
    mission_bump(p, "war"); mission_bump(p, "w_war")
    ach = check_achievements(p)
    if ach:
        lines.append(ach)
    try:
        send(target["id"],
             f"🚨 <b>{p['name']}</b> با {title} به شهرت «{target.get('city','')}» حمله کرد! "
             + ("پیروز شد و غنیمت برد 😡" if win else "ولی ارتش تو دفعش کرد 🛡")
             + "\nبرای انتقام روی پیامش ریپلای کن و بنویس «حمله» 🔥")
    except Exception:
        pass
    return "\n".join(x for x in lines if x), kb([[("⚔️ جنگ و تصرف", "war")], BACK])


# ---------------------------------------------------------------- AI (Groq)
# مشاور جنگی، فرمانده زنده، دشمن هوشمند و تحلیل رقیب با Groq.
# The key lives in the registered custom.groq credential; groq_api.chat
# raises until the owner enters it, and every feature below falls back to
# a local rule-based answer so the bot never breaks without AI.
try:
    sys.path.insert(0, "/home/hatch/workspace/custom-connectors/custom.groq/bin")
    from groq_api import chat as _groq_chat
except Exception:  # helper missing -> AI features use local fallbacks
    _groq_chat = None

AI_DAILY_LIMIT = 30        # per player per day (owner: 200)
AI_COOLDOWN = 15           # seconds between AI calls per player
_AI_ENEMY_LAST = [0.0]     # global throttle for enemy flavour lines


def _ai_clean(text: str) -> str:
    """AI output is plain text: strip markup so it cannot inject HTML."""
    t = re.sub(r"<[^>]*>", "", str(text or ""))
    t = t.replace("**", "").replace("`", "")
    t = re.sub(r"(?m)^#{1,6}\s*", "", t)
    return t.strip()[:1500]


def ai_available() -> bool:
    return _groq_chat is not None


def _ai_quota(p: dict) -> str | None:
    """None if the player may call AI now, else a Persian wait message.
    Counts the call only when it is actually attempted."""
    ensure_fields(p)
    today = date.today().isoformat()
    if p.get("ai_day") != today:
        p["ai_day"], p["ai_count"] = today, 0
    limit = 200 if is_owner(p) else AI_DAILY_LIMIT
    if int(p.get("ai_count", 0)) >= limit:
        return (f"🤖 سهمیه هوش مصنوعی امروزت تموم شد ({limit} بار)؛ "
                "فردا دوباره بیا فرمانده. تحلیل عددی «تحلیل» همچنان کار می‌کنه 📊")
    wait = AI_COOLDOWN - (time.time() - float(p.get("ai_last", 0) or 0))
    if wait > 0 and not is_owner(p):
        return f"⏳ مشاور داره فکر می‌کنه؛ {int(wait) + 1} ثانیه دیگه بپرس فرمانده."
    return None


def ai_try(p: dict | None, messages: list[dict], max_tokens: int = 400,
           timeout: float = 15) -> str | None:
    """Groq call with quota + graceful fallback. None = use local answer."""
    if _groq_chat is None:
        return None
    if p is not None:
        blocked = _ai_quota(p)
        if blocked:
            return blocked
        p["ai_count"] = int(p.get("ai_count", 0)) + 1
        p["ai_last"] = time.time()
    try:
        return _ai_clean(_groq_chat(messages, max_tokens=max_tokens,
                                    timeout=timeout)) or None
    except Exception:
        return None  # key not entered yet / quota / network -> fallback


def ground_power(p: dict, kind: str = "atk") -> float:
    ensure_fields(p)
    return sum(UNITS[u][kind] * p["army"].get(u, 0) *
               (1 + 0.15 * (p["unit_level"].get(u, 1) - 1))
               for u in ("infantry", "tank", "drone") if u in UNITS)


def player_stats_text(p: dict) -> str:
    ensure_fields(p)
    cmd = COMMANDERS.get(p.get("commander") or "", {})
    prod = production(p)
    ground = ground_power(p)
    air = cat_power(p, ("fighter", "bomber"))
    missile = cat_power(p, ("missile_t",)) + UNITS["missile"]["atk"] * p["army"].get("missile", 0)
    airdef = cat_power(p, ("airdef_t",), "def")
    return (
        f"نام: {p['name']} | شهر: {p.get('city', '')} | لول: {p['level']} "
        f"({level_title(p)})\n"
        f"فرمانده: {cmd.get('name', '—')} ({cmd.get('dyn_name', '')})\n"
        f"موجودی نقد: {money(p['gold'])} | بانک: {money(p.get('bank_balance', 0))} | "
        f"بدهی وام: {money(loan_due(p))}\n"
        f"جمعیت: {fmt(p.get('pop', 0))} | رضایت: {int(p.get('happiness', 70))}٪ | "
        f"کارگر: {fmt(p['workers'])} (لول {p['worker_level']}) | "
        f"شغل‌ها: {fmt(jobs_total(p))} | املاک: {fmt(sum(p['props'].values()))}\n"
        f"قدرت حمله کل: {fmt(power(p))} | دفاع کل: {fmt(power(p, 'def'))} | "
        f"زمینی: {fmt(ground)} | هوایی: {fmt(air)} | موشکی: {fmt(missile)} | "
        f"پدافند هوایی: {fmt(airdef)}\n"
        f"درآمد ساعتی طلا: {fmt(prod.get('gold', 0))} + کارگرها/املاک "
        f"{fmt(hourly_income(p, 'job') + hourly_income(p, 'prop'))} سکه | "
        f"قلمرو: {len(p['territory'])} شهر | برد/باخت: {p.get('wins', 0)}/{p.get('losses', 0)}"
        + (" | 🛡 سپر فعال" if p.get("shield_until", 0) > time.time() else "")
    )


def _advisor_fallback(p: dict) -> str:
    ensure_fields(p)
    tips = []
    if not military_unlocked(p):
        tips.append(f"🔒 تا لول {MILITARY_LEVEL} روی اقتصاد تمرکز کن: کارگر و شغل بخر، "
                    "درآمد ساعتی رو بالا ببر و هر روز «جمع‌آوری» کن.")
    if p["gold"] > 50_000_000 and hourly_income(p, "job") < 5_000_000:
        tips.append("💰 پول نقدت زیاده ولی درآمدت کمه؛ با «مکس آشپز» و خرید املاک، "
                    "پول رو به درآمد ساعتی تبدیل کن.")
    if power(p, "def") < power(p) * 0.6:
        tips.append("🛡 دفاعت از حمله‌ات ضعیف‌تره؛ پدافند هوایی و دیوار شهر رو تقویت کن "
                    "تا غارت نشی، یا سپر ۲۴ ساعته بخر.")
    if cat_power(p, ("fighter", "bomber")) <= 0 and military_unlocked(p):
        tips.append("🛩 نیروی هوایی نداری؛ چند جنگنده بخر تا حمله هوایی و بمباران باز بشه.")
    if loan_due(p) > 0:
        tips.append(f"🏦 بدهی وامت {money(loan_due(p))}ه؛ قبل از جریمه دیرکرد تسویه‌اش کن.")
    if int(p.get("happiness", 70)) < 50:
        tips.append("😊 رضایت مردم پایینه؛ پزشک و معلم استخدام کن و مالیات رو سبک‌تر کن.")
    if not tips:
        tips.append("👑 وضعیتت خوبه فرمانده؛ ارتش رو متوازن نگه دار، قبل از حمله روی پیام "
                    "رقیب ریپلای کن و بنویس «تحلیل» تا شانس بردت رو بسنجی.")
    return "🤖 <b>مشاور جنگی</b> (حالت داخلی؛ هوش مصنوعی هنوز وصل نیست)\n\n" + "\n".join(tips[:4])


def advisor_reply(p: dict, question: str = "") -> str:
    q = safe_text(question, 500) or "الان بهترین قدم بعدی برای امپراتوری من چیه؟"
    out = ai_try(p, [
        {"role": "system", "content":
         "تو مشاور جنگی بازی استراتژی «امپراتوری فایتر» هستی. فارسی، کوتاه و "
         "عملی جواب بده؛ حداکثر ۵ خط. فقط بر اساس آمار واقعی بازیکن پیشنهاد بده "
         "و از دستورهای بازی استفاده کن: کارگرها، مکس، جمع‌آوری، ارتش، نیروی "
         "هوایی، تحلیل (ریپلای روی رقیب)، حمله، ترید، وام. عدد جعلی نساز."},
        {"role": "user", "content": f"آمار شهر من:\n{player_stats_text(p)}\n\nسؤالم: {q}"},
    ])
    if out and not out.startswith(("🤖 سهمیه", "⏳")):
        return f"🤖 <b>مشاور جنگی</b>\n\n{out}"
    if out:  # quota/cooldown message
        return out + "\n\n" + _advisor_fallback(p)
    return _advisor_fallback(p)


def commander_reply(p: dict, question: str = "") -> str:
    ensure_fields(p)
    cmd = COMMANDERS.get(p.get("commander") or "", {})
    name = cmd.get("name", "فرمانده")
    q = safe_text(question, 500) or "فرمانده، برای نبرد بعدی چه دستوری می‌دی؟"
    out = ai_try(p, [
        {"role": "system", "content":
         f"تو {name} هستی، {cmd.get('title', '')} از سلسله {cmd.get('dyn_name', '')}، "
         f"فرمانده زنده بازی «امپراتوری فایتر». با شخصیت و لحن تاریخی خودت، فارسی و "
         f"کوتاه (حداکثر ۴ خط) با بازیکن حرف بزن؛ او را «فرمانده» صدا کن و به آمار "
         f"شهرش اشاره کن. ویژگی تو: {cmd.get('desc', '')}؛ قدرت ویژه: {cmd.get('special', '')}."},
        {"role": "user", "content": f"آمار شهرم:\n{player_stats_text(p)}\n\nحرفم: {q}"},
    ])
    if out and not out.startswith(("🤖 سهمیه", "⏳")):
        return f"🎖 <b>{name}</b>\n\n{out}"
    lines = [
        f"🎖 <b>{name}</b> ({cmd.get('title', '')})\n",
        f"«فرمانده، شهر «{p.get('city', '')}» با {fmt(p.get('pop', 0))} نفر جمعیت و "
        f"قدرت حمله {fmt(power(p))} زیر پرچم من است. {cmd.get('special', '')}.",
        "اقتصاد را قوی کن، ارتش را متوازن نگه دار و پیش از هر نبرد، دشمن را با "
        "دستور «تحلیل» بسنج؛ پیروزی از آنِ آماده‌هاست!» 👑",
    ]
    if out:
        lines.insert(0, out + "\n")
    return "\n".join(lines)


def _win_chance(atk: float, dfn: float) -> int:
    if atk <= 0:
        return 0
    ratio = atk / max(1.0, dfn)
    return max(1, min(99, round(100 / (1 + math.exp(-2.2 * math.log(ratio))))))


def analyze_players(p: dict, target: dict) -> str:
    """«تحلیل» on a reply: numeric comparison + win chances + best plan.
    AI narrative is appended when Groq is connected; numbers always local."""
    ensure_fields(p); ensure_fields(target)
    modes = {
        "🪖 زمینی": (power(p), power(target, "def")),
        "🛩 هوایی": (cat_power(p, ("fighter",)) + UNITS["jet"]["atk"] * p["army"].get("jet", 0),
                     power(target, "def") * 0.5 + cat_power(target, ("airdef_t",), "def")),
        "🚀 موشکی": (cat_power(p, ("missile_t",)) + UNITS["missile"]["atk"] * p["army"].get("missile", 0),
                     power(target, "def") * 0.3 + cat_power(target, ("airdef_t",), "def") * 1.2),
        "🦇 بمباران": (cat_power(p, ("bomber",)),
                       power(target, "def") * 0.4 + cat_power(target, ("airdef_t", "fighter"), "def")),
    }
    chances = {k: _win_chance(a, d) for k, (a, d) in modes.items()}
    best = max(chances, key=chances.get)
    shield = target.get("shield_until", 0) > time.time()
    income = lambda x: hourly_income(x, "job") + hourly_income(x, "prop")
    lines = [
        f"📊 <b>تحلیل قدرت: تو در برابر {target['name']} | 🏰 {target.get('city', '')}</b>",
        f"⭐ لول: تو {p['level']} ← او {target['level']} | "
        f"💵 نقد: {money(p['gold'])} ← {money(target['gold'])}",
        f"⚔️ حمله کل: {fmt(power(p))} ← {fmt(power(target))} | "
        f"🛡 دفاع کل: {fmt(power(p, 'def'))} ← {fmt(power(target, 'def'))}",
        f"🪖 زمینی: {fmt(ground_power(p))} ← {fmt(ground_power(target))} | "
        f"🛩 هوایی: {fmt(cat_power(p, ('fighter', 'bomber')))} ← "
        f"{fmt(cat_power(target, ('fighter', 'bomber')))} | "
        f"🎯 پدافند: {fmt(cat_power(p, ('airdef_t',), 'def'))} ← "
        f"{fmt(cat_power(target, ('airdef_t',), 'def'))}",
        f"👷 کارگر: {fmt(p['workers'])} ← {fmt(target['workers'])} | "
        f"📈 درآمد ساعتی: {fmt(income(p))} ← {fmt(income(target))} سکه",
        "",
        "🎯 <b>شانس برد تو در هر حمله:</b> " +
        " | ".join(f"{k} {v}٪" for k, v in chances.items()),
    ]
    if shield:
        lines.append("🛡 سپرش فعاله؛ الان حمله نکن، صبر کن سپرش تموم بشه یا با "
                     "«موساد» عملیات مخفی بزن.")
    elif not military_unlocked(p):
        lines.append(f"🔒 نیروی نظامی از لول {MILITARY_LEVEL} باز می‌شه؛ تا اون موقع "
                     "اقتصادت رو قوی کن و با عملیات مخفی اذیتش کن.")
    elif chances[best] >= 65:
        lines.append(f"✅ پیشنهاد: حمله {best} با شانس {chances[best]}٪؛ روی پیامش "
                     "ریپلای کن و بنویس «حمله».")
    elif chances[best] >= 45:
        lines.append(f"⚠️ نبرد نزدیکه؛ بهترین گزینه {best} با شانس {chances[best]}٪ه. "
                     "اول کمی نیرو اضافه کن یا با «سپاه»/«موساد» ضعیفش کن.")
    else:
        lines.append(f"❌ فعلاً ازش ضعیف‌تری (بهترین شانس {chances[best]}٪ با {best})؛ "
                     "حمله نکن، دفاع و پدافندت رو قوی کن و سپر بخر.")
    out = ai_try(p, [
        {"role": "system", "content":
         "تو تحلیل‌گر نظامی بازی «امپراتوری فایتر» هستی. بر اساس اعداد داده‌شده، "
         "فارسی و در حداکثر ۳ خط بگو نقطه ضعف رقیب کجاست و بهترین روش حمله یا "
         "دفاع چیست. عدد تازه نساز."},
        {"role": "user", "content":
         f"من:\n{player_stats_text(p)}\n\nرقیب:\n{player_stats_text(target)}\n\n"
         f"شانس برد من: {chances}"},
    ], max_tokens=250)
    if out and not out.startswith(("🤖 سهمیه", "⏳")):
        lines += ["", f"🤖 <b>تحلیل هوش مصنوعی:</b> {out}"]
    return "\n".join(lines)


def enemy_plan(p: dict, base_power: float, enemy_name: str) -> tuple[float, str]:
    """Smart enemy: adapts to the player's composition and strength.
    Returns (effective enemy power, tactic line for the battle report)."""
    ensure_fields(p)
    atk = max(1.0, power(p))
    air_share = cat_power(p, ("fighter", "bomber")) / atk
    missile_share = (cat_power(p, ("missile_t",)) +
                     UNITS["missile"]["atk"] * p["army"].get("missile", 0)) / atk
    # Enemy scales partly with the player so fights stay tense, bounded so
    # early cities stay beatable and late cities stay dangerous.
    scaled = base_power + min(atk * 0.18, base_power * 1.5)
    if air_share > 0.45:
        return scaled * 1.25, (f"🧠 <b>دشمن هوشمند:</b> {enemy_name} نیروی هوایی‌ات را "
                               "خواند و پدافندش را تقویت کرد! 🎯")
    if missile_share > 0.4:
        return scaled * 1.2, (f"🧠 <b>دشمن هوشمند:</b> {enemy_name} برای موشک‌هایت "
                              "سپر موشکی فعال کرد! 🛡")
    if atk > scaled * 2.2:
        return scaled * 1.1, (f"🧠 <b>دشمن هوشمند:</b> {enemy_name} از قدرتت ترسید و "
                              "همه نیرویش را پشت دیوارها جمع کرد! 🏰")
    if atk < scaled * 0.7:
        return scaled * 0.9, (f"🧠 <b>دشمن هوشمند:</b> {enemy_name} تو را دست‌کم گرفت "
                              "و نیروهایش پراکنده‌اند؛ فرصت توست! 🔥")
    return scaled, f"🧠 <b>دشمن هوشمند:</b> {enemy_name} آرایش متعادل گرفت و منتظر توست. ⚔️"


def enemy_flavour(p: dict, enemy_name: str, win: bool) -> str:
    """One short AI battle-report line; throttled globally, silent offline."""
    now = time.time()
    if now - _AI_ENEMY_LAST[0] < 60:
        return ""
    _AI_ENEMY_LAST[0] = now
    out = ai_try(None, [
        {"role": "system", "content":
         "یک جمله حماسی فارسی کوتاه برای گزارش نبرد بازی استراتژی بنویس؛ بدون عدد."},
        {"role": "user", "content":
         f"نبرد با {enemy_name} {'با پیروزی بازیکن' if win else 'با شکست بازیکن'} تمام شد."},
    ], max_tokens=80, timeout=8)
    return f"\n🎙 {out}" if out else ""


def screen_ai(p):
    ensure_fields(p)
    cmd = COMMANDERS.get(p.get("commander") or "", {})
    status = ("🟢 هوش مصنوعی Groq وصله" if ai_available() else
              "🟡 هوش مصنوعی هنوز وصل نیست؛ مشاور و تحلیل با منطق داخلی کار می‌کنن")
    text = (f"🤖 <b>هوش مصنوعی امپراتوری</b>\n{header(p)}\n{status}\n\n"
            "• <b>مشاور جنگی</b> — بر اساس شهر و ارتش خودت راهنمایی می‌ده\n"
            f"• <b>فرمانده زنده</b> — با {cmd.get('name', 'فرمانده‌ات')} حرف بزن\n"
            "• <b>تحلیل رقیب</b> — روی پیام هر بازیکن ریپلای کن و بنویس «تحلیل» "
            "تا قدرتش رو در برابر خودت بسنجی 📊")
    rows = [[("🤖 مشاور جنگی", "ai_advisor"), ("🎖 فرمانده زنده", "ai_commander")],
            [("📊 تحلیل رقیب (ریپلای + تحلیل)", "ai_analyze_help")], BACK]
    return text, kb(rows)


def _handle_action_inner(p, data: str) -> tuple[str, dict]:
    """Returns (text, markup) for a callback_data action."""
    parts = data.split(":")
    action = parts[0]
    if action == "menu":
        return main_menu(p)
    if action == "next_step":
        _label, act, _reason = next_step(p)
        return handle_action(p, act)
    if action == "guide":
        return screen_guide(p)
    if action == "daily":
        return screen_daily(p)
    if action == "daily_claim":
        return do_daily_claim(p)
    if action == "houses":
        return screen_houses(p)
    if action in ("bulk_buy", "bulk_up"):
        return screen_bulk(p, "buy" if action == "bulk_buy" else "up")
    if action == "bulk_preview":
        return screen_bulk_preview(p, parts[1] if len(parts) > 1 else "buy",
                                   parts[2] if len(parts) > 2 else "job")
    if action == "bulk_confirm":
        return bulk_confirm(p, parts[1] if len(parts) > 1 else "")
    if action == "bulk_cancel":
        pending = p.get("bulk_pending") or {}
        plan = pending.pop(parts[1], None) if len(parts) > 1 else None
        p["bulk_pending"] = pending
        set_alert(p, "❌ عملیات گروهی لغو شد؛ هیچ پولی کم نشد.")
        return screen_bulk(p, plan["mode"] if plan else "buy")
    if action in ("jobs_page", "props_page", "build_page", "army_page",
                  "airforce_page", "jobs_manage_page"):
        page = _int(parts[1], 0) if len(parts) > 1 else 0
        fn = {"jobs_page": screen_jobs, "props_page": screen_props,
              "build_page": screen_build, "army_page": screen_army,
              "airforce_page": screen_airforce,
              "jobs_manage_page": screen_jobs_manage}[action]
        return fn(p, page or 0)
    if action == "upgrade_page":
        kind = parts[1] if len(parts) > 1 and parts[1] in ("job", "prop", "house") else "job"
        return screen_upgrade(p, kind, _int(parts[2], 0) or 0 if len(parts) > 2 else 0)
    if action == "ai":
        return screen_ai(p)
    if action == "ai_advisor":
        p["awaiting"] = "ai_advisor"
        return ("🤖 <b>مشاور جنگی</b>\nسؤالت رو بنویس فرمانده؛ مثلاً: «الان پولم رو چیکار کنم؟» "
                "یا «برای حمله آماده‌ام؟»\n" + advisor_reply(p), kb([[("🤖 هوش مصنوعی", "ai")], BACK]))
    if action == "ai_commander":
        p["awaiting"] = "ai_commander"
        return (commander_reply(p) + "\n\n✍️ حرفت رو بنویس تا فرمانده جواب بده.",
                kb([[("🤖 هوش مصنوعی", "ai")], BACK]))
    if action == "ai_analyze_help":
        return ("📊 <b>تحلیل رقیب</b>\nروی پیام هر بازیکن ریپلای کن و بنویس «تحلیل» "
                "تا قدرتش رو در برابر خودت تحلیل کنم: لول، پول، ارتش، دفاع، درآمد، "
                "شانس برد هر حمله و بهترین روش حمله یا دفاع.\n"
                "یا بنویس: تحلیل @username", kb([[("🤖 هوش مصنوعی", "ai")], BACK]))
    if action == "city":
        return screen_city(p)
    if action == "build" and len(parts) == 1:
        return screen_build(p)
    if action == "build":
        k = parts[1]; b = BUILDINGS[k]; lvl = p["buildings"][k]
        cost = int(b["base"] * (1.8 ** lvl))
        if p["gold"] < cost:
            set_alert(p, f"الان امکان خرید نیست. پول کمه؛ ارتقا $ {cost:,} می‌خواد.")
            return f"❌ طلا کافی نیست! {fmt(cost)} طلا لازم داری.", kb([[("🏗 ساختمان‌ها", "build")], BACK])
        p["gold"] -= cost; p["buildings"][k] += 1
        set_alert(p, f"✅ ارتقا انجام شد! {b['name']} شد لول {p['buildings'][k]}.")
        mission_bump(p, "w_build")
        return (f"✅ {b['name']} به سطح {p['buildings'][k]} رسید!\n{add_xp(p, 25)}",
                kb([[("🏗 ادامه ارتقا", "build")], BACK]))
    if action == "buy_prop":
        ensure_fields(p)
        k = parts[1]; b = BUILDINGS[k]
        cost = property_cost(p, k)
        if p["gold"] < cost:
            set_alert(p, f"الان امکان خرید نیست. پول کمه؛ ملک {b['name']} $ {cost:,} می‌خواد.")
            return f"❌ طلا کافی نیست! ملک {b['name']} {fmt(cost)} طلا می‌خواد.", kb([[("🏗 املاک", "build")], BACK])
        p["gold"] -= cost
        p["building_count"][k] += 1
        set_alert(p, f"✅ خرید انجام شد! {b['name']} ×{p['building_count'][k]} به شهرت اضافه شد.")
        if p["buildings"][k] == 0:
            p["buildings"][k] = 1
        mission_bump(p, "w_build")
        return (f"🏘 ملک تازه خریدی! حالا {b['name']} ×{p['building_count'][k]} | لول {p['buildings'][k]} داری 🎉\n{add_xp(p, 30)}",
                kb([[("🏗 املاک و ساختمان‌ها", "build")], BACK]))
    if action == "buy1_unit":
        # List click buys exactly one unit and stays on the list;
        # detail page (buy x10 / upgrade) is the separate جزئیات button.
        ensure_fields(p)
        k = parts[1]; u = UNITS[k]
        _pg = _int(parts[2][1:], 0) or 0 if len(parts) > 2 and parts[2].startswith("p") else 0
        _fn = screen_airforce if u.get("cat") else screen_army
        back_screen = lambda pp: _fn(pp, _pg)
        if not military_unlocked(p):
            set_alert(p, military_lock_text(p))
            return back_screen(p)
        if k in ("tank", "drone", "jet", "missile", "sam") and p["building_count"].get("factory", 0) == 0:
            set_alert(p, "الان امکان خرید نیست. اول کارخانه تسلیحات بساز.")
            return back_screen(p)
        for res, c in u["cost"].items():
            if p[res] < c:
                set_alert(p, f"الان امکان خرید نیست. {RES_FA[res]} کمه؛ {fmt(c)} لازم داری.")
                return back_screen(p)
        for res, c in u["cost"].items():
            p[res] -= c
        p["army"][k] += 1
        set_alert(p, f"✅ خرید انجام شد! {u['name']} ×{fmt(p['army'][k])} شد.")
        mission_bump(p, "train", 1)
        add_xp(p, 15); check_achievements(p)
        return back_screen(p)
    if action == "buy1_bldg":
        ensure_fields(p)
        k = parts[1]; b = BUILDINGS[k]
        _pg = _int(parts[2][1:], 0) or 0 if len(parts) > 2 and parts[2].startswith("p") else 0
        cost = property_cost(p, k)
        if p["gold"] < cost:
            set_alert(p, f"الان امکان خرید نیست. پول کمه؛ ملک {b['name']} $ {cost:,} می‌خواد.")
            return screen_build(p, _pg)
        p["gold"] -= cost
        p["building_count"][k] += 1
        if p["buildings"][k] == 0:
            p["buildings"][k] = 1
        set_alert(p, f"✅ خرید انجام شد! {b['name']} ×{p['building_count'][k]} به شهرت اضافه شد.")
        mission_bump(p, "w_build"); add_xp(p, 30)
        return screen_build(p, _pg)
    if action in ("bank_dep", "bank_wd"):
        ensure_fields(p)
        pct = max(1, min(100, _int(parts[1], 100) if len(parts) > 1 else 100))
        if action == "bank_dep":
            amount = int(p["gold"]) * pct // 100
            if amount <= 0:
                return "❌ موجودی نقدی برای واریز نداری فرمانده!", kb([[("💰 موجودی", "balance")], BACK])
            p["gold"] -= amount
            p["bank_balance"] = int(p.get("bank_balance", 0)) + amount
            return (f"🏦 {money(amount)} به بانک واریز شد ✅\n\n{balance_card(p)}",
                    kb([[("💰 موجودی", "balance"), ("🏦 بانک", "loan")], BACK]))
        amount = int(p.get("bank_balance", 0)) * pct // 100
        if amount <= 0:
            return "❌ توی بانک چیزی نداری که برداشت کنی فرمانده!", kb([[("💰 موجودی", "balance")], BACK])
        p["bank_balance"] -= amount
        p["gold"] += amount
        return (f"💵 {money(amount)} از بانک برداشت شد ✅\n\n{balance_card(p)}",
                kb([[("💰 موجودی", "balance"), ("🏦 بانک", "loan")], BACK]))
    if action == "loan":
        return screen_loan(p)
    if action == "loan_take":
        ensure_fields(p)
        amount = _int(parts[1]) if len(parts) > 1 else None
        if not amount or amount <= 0:
            return "❌ مبلغ وام معتبر نیست فرمانده!", kb([[("🏦 بانک", "loan")], BACK])
        if p.get("loan"):
            return "❌ اول وام قبلی رو تسویه کن فرمانده!", kb([[("🏦 بانک", "loan")], BACK])
        if amount > loan_cap(p):
            return f"❌ سقف وام تو {fmt(loan_cap(p))} طلاست.", kb([[("🏦 بانک", "loan")], BACK])
        p["loan"] = {"amount": amount, "rate": 0.10, "due": time.time() + 3 * 86400, "taken": time.time()}
        p["gold"] += amount
        return (f"🏦 وام {fmt(amount)} طلا به حسابت نشست! 💸\n"
                f"🧾 بازپرداخت با سود ۱۰٪: {fmt(loan_due(p))} طلا تا ۳ روز دیگه. دیر کنی روزی ۲٪ جریمه!",
                kb([[("🏦 بانک", "loan"), ("📈 ترید کن", "trade")], BACK]))
    if action == "loan_repay":
        ensure_fields(p)
        if not p.get("loan"):
            return "✅ بدهی نداری فرمانده، حسابت پاکه!", kb([[("🏦 بانک", "loan")], BACK])
        due = loan_due(p)
        pay = due if parts[1] == "100" else due // 2
        if p["gold"] < pay:
            return f"❌ طلا کافی نیست! {fmt(pay)} طلا لازم داری ولی {fmt(p['gold'])} داری.", kb([[("🏦 بانک", "loan")], BACK])
        p["gold"] -= pay
        if parts[1] == "100":
            p["loan"] = None
            return f"✅ وام کامل تسویه شد! {fmt(pay)} طلا پرداخت کردی و اعتبارت برگشت 🏦🎉", kb([[("🏦 بانک", "loan")], BACK])
        p["loan"]["amount"] = max(0, int((due - pay) / 1.10))
        return f"💸 نصف بدهی پرداخت شد ({fmt(pay)} طلا). مانده قابل پرداخت: {fmt(loan_due(p))} طلا.", kb([[("🏦 بانک", "loan")], BACK])
    if action == "trade":
        return screen_trade(p)
    if action == "asset":
        if len(parts) < 2 or parts[1] not in ASSETS:
            return screen_trade(p)
        return screen_asset(p, parts[1])
    if action == "asset_buy":
        ensure_fields(p)
        key = parts[1] if len(parts) > 1 else ""
        gold = _int(parts[2]) if len(parts) > 2 else None
        if key not in ASSETS or not gold or gold <= 0:
            return "❌ خرید معتبر نیست فرمانده!", kb([[("📈 بورس", "trade")], BACK])
        if p["gold"] < gold:
            set_alert(p, f"الان امکان خرید نیست. پول کمه؛ {fmt(gold)} طلا می‌خواد.")
            return f"❌ طلا کافی نیست! {fmt(gold)} طلا لازم داری.", kb([[("📈 بورس", "trade")], BACK])
        price = asset_price(key)
        qty = gold / price
        held = p["portfolio"].setdefault(key, {"qty": 0, "avg": 0})
        held["avg"] = (held["avg"] * held["qty"] + gold) / max(0.0001, held["qty"] + qty)
        held["qty"] += qty
        p["gold"] -= gold
        set_alert(p, f"✅ خرید انجام شد! {ASSETS[key]['name']} ×{qty:,.2f} به سبدت اضافه شد.")
        return (f"🟢 خرید انجام شد! ×{qty:,.2f} {ASSETS[key]['name']} به قیمت {fmt(price)} خریدی 📈",
                kb([[("📊 همین سهم", f"asset:{key}"), ("📈 بورس", "trade")], BACK]))
    if action == "asset_sell":
        ensure_fields(p)
        key = parts[1] if len(parts) > 1 else ""
        pct = _int(parts[2]) if len(parts) > 2 else None
        if key not in ASSETS or pct is None or not 1 <= pct <= 100:
            return "❌ فروش معتبر نیست فرمانده!", kb([[("📈 بورس", "trade")], BACK])
        held = p["portfolio"].get(key, {"qty": 0, "avg": 0})
        if held["qty"] <= 0:
            return "❌ از این سهم چیزی نداری که بفروشی!", kb([[("📈 بورس", "trade")], BACK])
        price = asset_price(key)
        qty = held["qty"] * pct / 100
        gain = int(qty * price)
        pnl = int((price - held["avg"]) * qty)
        held["qty"] -= qty
        if held["qty"] <= 0.0001:
            p["portfolio"].pop(key, None)
        p["gold"] += gain
        emoji = "🟢 سود" if pnl >= 0 else "🔴 ضرر"
        return (f"💸 فروش انجام شد! {fmt(gain)} طلا گرفتی ({emoji} {fmt(abs(pnl))} طلا) 📊",
                kb([[("📈 بورس", "trade")], BACK]))
    if action == "real":
        return screen_real(p)
    if action == "shadow":
        return screen_shadow(p)
    if action == "shadow_t":
        target = STATE["players"].get(parts[1]) if len(parts) > 1 else None
        return screen_shadow(p, ensure_fields(target) if target else None)
    if action in ("terror", "agency"):
        tid = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else None
        return do_shadow(p, action, parts[1], tid)
    if action in ("insurance", "tax", "lottery", "ads", "tourism", "university",
                  "hospital", "police", "court", "fund", "fund_in", "fund_out"):
        return real_action(p, action)
    if action == "army":
        return screen_army(p)
    if action == "train":
        k = parts[1] if len(parts) > 1 else ""
        n = _int(parts[2]) if len(parts) > 2 else None
        if k not in UNITS or n is None or not 1 <= n <= 10000:
            return "❌ تعداد معتبر نیست فرمانده!", kb([[("🪖 ارتش", "army")], BACK])
        u = UNITS[k]
        if not military_unlocked(p):
            return military_lock_screen(p, f"unit:{k}")
        if k in ("tank", "drone", "jet", "missile", "sam") and p["building_count"].get("factory", 0) == 0:
            return "❌ اول کارخانه تسلیحات بساز!", kb([[("🏗 ساختمان‌ها", "build")], BACK])
        for res, c in u["cost"].items():
            if p[res] < c * n:
                set_alert(p, f"الان امکان خرید نیست. {RES_FA[res]} کمه؛ {fmt(c*n)} لازم داری.")
                return f"❌ {RES_FA[res]} کافی نیست! {fmt(c*n)} لازم داری.", kb([[("🔙 جزئیات یگان", f"unit:{k}")], BACK])
        for res, c in u["cost"].items():
            p[res] -= c * n
        p["army"][k] += n
        set_alert(p, f"✅ خرید انجام شد! {n} {u['name']} به ارتش اضافه شد؛ حالا ×{fmt(p['army'][k])}.")
        mission_bump(p, "train", n)
        return (f"✅ {n} {u['name']} آموزش دیدند و به ارتش پیوستند!\n{add_xp(p, 15)}\n{check_achievements(p)}".strip(),
                kb([[("🔙 جزئیات یگان", f"unit:{k}"), ("⚔️ جنگ", "war")], BACK]))
    if action == "war":
        return screen_war(p)
    if action == "attack":
        if not military_unlocked(p):
            return military_lock_screen(p, "war")
        idx = _int(parts[1]) if len(parts) > 1 else None
        if idx is None or not 0 <= idx < len(NPC_CITIES):
            return screen_war(p)
        left = cd_left(p, "npc_war", 1/60)
        if left > 0:
            return (f"⏳ ارتش در حال آماده‌سازیه؛ {int(left)+1} ثانیه دیگه می‌تونی حمله کنی.", kb([[("⚔️ جنگ و تصرف", "war")], BACK]))
        p["real_cd"]["npc_war"] = time.time()
        name, tier, loot = NPC_CITIES[idx]
        if power(p) < 50:
            return "❌ ارتش نداری فرمانده! اول نیرو آموزش بده.", kb([[("🪖 ارتش", "army")], BACK])
        epower, tactic = enemy_plan(p, loot * 2 * random.uniform(0.8, 1.2), name)
        text, win = battle(p, name, epower, loot)
        text = tactic + "\n" + text + enemy_flavour(p, name, win)
        if win and name not in p["territory"]:
            p["territory"].append(name)
            text += f"\n🏴 <b>{name} به قلمرو امپراتوری اضافه شد!</b>"
            ach = check_achievements(p)
            if ach:
                text += "\n" + ach
        return text, kb([[("⚔️ ادامه جنگ", "war")], BACK])
    if action == "revenge":
        if not military_unlocked(p):
            return military_lock_screen(p, "war")
        idx = _int(parts[1]) if len(parts) > 1 else None
        if idx is None or not 0 <= idx < len(p["revenge"]):
            return screen_war(p)
        enemy = p["revenge"].pop(idx)
        epower, tactic = enemy_plan(p, power(p) * random.uniform(0.6, 1.0), enemy)
        text, _win = battle(p, enemy, epower, 200000)
        text = tactic + "\n" + text
        return "🔥 <b>عملیات انتقام!</b>\n" + text, kb([[("⚔️ جنگ", "war")], BACK])
    if action == "shield":
        if p["gold"] < 5_000_000:
            return "❌ ۵٬۰۰۰٬۰۰۰ طلا لازم داری.", kb([BACK])
        p["gold"] -= 5_000_000
        p["shield_until"] = time.time() + 24 * 3600
        return "🛡 سپر دفاعی ۲۴ ساعته فعال شد! هیچ‌کس جرئت حمله ندارد 😎", kb([BACK])
    if action == "collect":
        return do_collect(p), kb([[("💰 دوباره جمع کن", "collect"), ("🏰 شهر من", "city")], BACK])
    if action == "event":
        left = cd_left(p, "event", 1)
        if left > 0:
            return (f"🎲 رویداد بعدی {int(left//60)+1} دقیقه دیگه میاد فرمانده؛ صبر کن!", kb([BACK]))
        p["real_cd"]["event"] = time.time()
        return do_event(p), kb([[("🎲 رویداد دیگر", "event")], BACK])
    if action == "market":
        return screen_market(p)
    if action in ("buy", "sell"):
        res = parts[1] if len(parts) > 1 else ""
        if res not in ("food", "iron", "oil", "gem"):
            return screen_market(p)
        price = market_prices()[res] * 1000
        if action == "buy":
            if p["gold"] < price:
                set_alert(p, f"الان امکان خرید نیست. پول کمه؛ {fmt(price)} طلا می‌خواد.")
                return "❌ طلا کافی نیست!", kb([[("🏪 بازار", "market")], BACK])
            p["gold"] -= price; p[res] += 1000
            set_alert(p, f"✅ خرید انجام شد! ۱۰۰۰ {RES_FA[res]} ×{fmt(p[res])} شد.")
            return f"✅ ۱۰۰۰ {RES_FA[res]} خریدی ({fmt(price)} طلا).", kb([[("🏪 بازار", "market")], BACK])
        if p[res] < 1000:
            return f"❌ {RES_FA[res]} کافی نداری!", kb([[("🏪 بازار", "market")], BACK])
        p[res] -= 1000; p["gold"] += price
        return f"✅ ۱۰۰۰ {RES_FA[res]} فروختی و {fmt(price)} طلا گرفتی.", kb([[("🏪 بازار", "market")], BACK])
    if action == "auction_new":
        STATE["auction"] = {"item": random.choice(AUCTION_ITEMS), "bid": 1_000_000,
                            "bidder": "سردار رستم", "ends": time.time() + 1800, "leader_id": None}
        return screen_market(p)
    if action == "bid":
        auc = STATE.get("auction")
        if not auc:
            return screen_market(p)
        amount = int(auc["bid"] * 1.2)
        if p["gold"] < amount:
            return "❌ طلا برای این پیشنهاد کافی نیست!", kb([[("🏪 بازار", "market")], BACK])
        auc["bid"] = amount; auc["bidder"] = p["name"]; auc["leader_id"] = p["id"]
        if random.random() < 0.5:
            auc["bid"] = int(amount * 1.25); auc["bidder"] = random.choice(NPC_PLAYERS)[0]; auc["leader_id"] = None
            return f"🔨 پیشنهاد دادی ولی {auc['bidder']} بالاتر زد: {fmt(auc['bid'])} طلا! ادامه می‌دهی؟", kb([[("🏪 بازار و حراج", "market")], BACK])
        p["gold"] -= amount
        if "auction_win" not in p["achievements"]:
            p["achievements"].append("auction_win"); p["gold"] += 70000
        STATE["auction"] = None
        return f"🏆 <b>حراج را بردی!</b> {auc['item']} با {fmt(amount)} طلا مال تو شد 🎉", kb([[("🏪 بازار", "market")], BACK])
    if action == "alliance":
        return screen_alliance(p)
    if action == "alliance_join":
        idx = _int(parts[1]) if len(parts) > 1 else None
        if idx is None or not 0 <= idx < len(ALLIANCES):
            return screen_alliance(p)
        p["alliance"] = ALLIANCES[idx]
        return f"🤝 به اتحاد <b>{p['alliance']}</b> پیوستی!\n{check_achievements(p)}".strip(), kb([[("🤝 اتحاد", "alliance")], BACK])
    if action == "alliance_leave":
        p["alliance"] = None
        return "🚪 از اتحاد خارج شدی.", kb([[("🤝 اتحادها", "alliance")], BACK])
    if action == "alliance_help":
        if not p.get("alliance"):
            return "🤝 اول به یک اتحاد بپیوند تا متحدان کمک بفرستند!", kb([[("🤝 اتحادها", "alliance")], BACK])
        left = cd_left(p, "alliance_help", 6)
        if left > 0:
            return (f"🎁 متحدان تازه کمک فرستادند؛ {left/3600:.1f} ساعت دیگه دوباره می‌تونن.", kb([[("🤝 اتحاد", "alliance")], BACK]))
        p["real_cd"]["alliance_help"] = time.time()
        gain = random.randint(20000, 120000)
        p["gold"] += gain; p["food"] += 3000
        return f"🎁 متحدان کمک فرستادند: {fmt(gain)} طلا و ۳۰۰۰ غذا!", kb([[("🤝 اتحاد", "alliance")], BACK])
    if action == "alliance_war":
        if not military_unlocked(p):
            return military_lock_screen(p, "alliance")
        text, win = battle(p, "اتحاد رقیب ⚔️", power(p) * random.uniform(0.7, 1.3) + 5000, 400000)
        return "🤝⚔️ <b>جنگ اتحادها!</b>\n" + text, kb([[("🤝 اتحاد", "alliance")], BACK])
    if action == "spy":
        return screen_spy(p)
    if action in ("spy_do", "sabotage"):
        cost = 500000 if action == "spy_do" else 1_500_000
        if p["gold"] < cost:
            return f"❌ {fmt(cost)} طلا لازم داری.", kb([[("🕵 اطلاعات", "spy")], BACK])
        p["gold"] -= cost
        chance = 0.55 + 0.10 * p["research"]["spy_t"]
        target = random.choice(NPC_CITIES)[0]
        if random.random() < chance:
            p["spy_ok"] += 1
            if action == "spy_do":
                loot = random.randint(80000, 400000); p["gold"] += loot
                text = f"🕵 جاسوس‌ها از {target} برگشتند! نقشه دفاعی و {fmt(loot)} طلا آوردند 😎"
            else:
                loot = random.randint(150000, 700000); p["gold"] += loot
                text = f"💣 خرابکاری در {target} موفق بود! انبار مهمات ترکید و {fmt(loot)} طلا غنیمت گرفتی 🔥"
            text += "\n" + add_xp(p, 30) + "\n" + check_achievements(p)
            return text.strip(), kb([[("🕵 عملیات دیگر", "spy")], BACK])
        p["revenge"].append(target)
        return f"🚨 عملیات لو رفت! {target} فهمید و تهدید به انتقام کرد...", kb([[("⚔️ جنگ و انتقام", "war")], BACK])
    if action == "research" and len(parts) == 1:
        return screen_research(p)
    if action == "research":
        if p["building_count"].get("lab", 0) == 0:
            return "❌ اول آزمایشگاه تحقیق بساز!", kb([[("🏗 ساختمان‌ها", "build")], BACK])
        k = parts[1]; r = RESEARCH[k]; lvl = p["research"][k]
        cost = int(r["base"] * (2.2 ** lvl))
        if p["gold"] < cost:
            set_alert(p, f"الان امکان خرید نیست. پول کمه؛ {fmt(cost)} طلا می‌خواد.")
            return f"❌ {fmt(cost)} طلا لازم داری.", kb([[("🔬 تحقیق", "research")], BACK])
        p["gold"] -= cost; p["research"][k] += 1
        set_alert(p, f"✅ خرید انجام شد! {r['name']} شد لول {p['research'][k]}.")
        return f"✅ {r['name']} به سطح {p['research'][k]} رسید!\n{add_xp(p, 40)}", kb([[("🔬 تحقیق", "research")], BACK])
    if action == "missions":
        return screen_missions(p)
    if action == "mission_claim":
        key = parts[1]
        for mk, _t, goal, reward, _w in MISSIONS:
            if mk == key and p["missions"].get(key, 0) >= goal and not p["missions"].get(key + "_claimed"):
                p["missions"][key + "_claimed"] = 1
                p["gold"] += reward
                return f"🎁 جایزه مأموریت گرفتی: {fmt(reward)} طلا!", kb([[("🎯 مأموریت‌ها", "missions")], BACK])
        return screen_missions(p)
    if action == "battlepass":
        return screen_battlepass(p)
    if action == "bp_claim":
        i = _int(parts[1]) if len(parts) > 1 else None
        if i is None or not 0 <= i < len(BP_TIERS):
            return screen_battlepass(p)
        need, res, amount = BP_TIERS[i]
        if p["bp_points"] >= need and i not in p["bp_claimed"]:
            p["bp_claimed"].append(i); p[res] += amount
            return f"🎟 جایزه بتل‌پس مرحله {i+1}: {fmt(amount)} {RES_FA[res]} 🎉", kb([[("🎟 بتل‌پس", "battlepass")], BACK])
        return screen_battlepass(p)
    if action == "leaderboard":
        return screen_leaderboard(p)
    if action == "profile":
        return screen_profile(p)
    if action == "commanders":
        return screen_commanders(p, start=not p["commander"])
    if action == "cmd_dyn":
        return screen_commanders(p, parts[1], start=not p["commander"],
                                 page=_int(parts[2], 0) or 0 if len(parts) > 2 else 0)
    if action == "commander":
        ensure_fields(p)
        k = parts[1]
        c = COMMANDERS.get(k)
        if not c:
            set_alert(p, "این فرمانده پیدا نشد.")
            return screen_commanders(p, start=not p["commander"])
        if k not in p["commanders_owned"]:
            if p["gold"] < c["price"]:
                set_alert(p, f"الان امکان خرید نیست. پول کمه؛ {c['name']} $ {exact(c['price'])} می‌خواد و $ {exact(p['gold'])} داری.")
                return screen_commanders(p, c["dyn"], start=not p["commander"])
            p["gold"] -= c["price"]
            p["commanders_owned"].append(k)
            set_alert(p, f"✅ خرید انجام شد! {c['name']} ({c['dyn_name']}) با $ {exact(c['price'])} فرماندهٔ امپراتوری شد 👑")
        else:
            set_alert(p, f"✅ {c['name']} فرماندهٔ امپراتوری شد 👑")
        p["commander"] = k
        return (f"🎖 فرماندهٔ جدید: <b>{c['name']}</b> | {c['dyn_name']}\n"
                f"{c['title']}\n{c['desc']}\n✨ {c['special']}",
                kb([[("🎖 فرمانده‌ها", "commanders"), ("🏰 شهر من", "city")], BACK]))
    if action == "cat":
        return screen_cat(p, parts[1])
    if action == "airforce":
        return screen_airforce(p)
    if action == "unit":
        if len(parts) < 2 or parts[1] not in UNITS:
            return screen_army(p)
        return screen_unit(p, parts[1])
    if action == "bldg":
        if len(parts) < 2 or parts[1] not in BUILDINGS:
            return screen_build(p)
        return screen_bldg(p, parts[1])
    if action == "unit_up":
        ensure_fields(p)
        k = parts[1]; u = UNITS[k]
        if not military_unlocked(p):
            return military_lock_screen(p, f"unit:{k}")
        lvl = p["unit_level"].get(k, 1)
        cost = int(u["cost"]["gold"] * 20 * (2 ** (lvl - 1)))
        if p["gold"] < cost:
            return (f"❌ طلا کافی نیست! ارتقای {u['name']} به لول {lvl+1} {fmt(cost)} طلا می‌خواد.",
                    kb([[("🔙 جزئیات یگان", f"unit:{k}")], BACK]))
        p["gold"] -= cost
        p["unit_level"][k] = lvl + 1
        set_alert(p, f"✅ ارتقا انجام شد! {u['name']} شد لول {lvl+1}.")
        return (f"⬆️ {u['name']} شد لول {lvl+1}! قدرت هر عددش ۱۵٪ بیشتر شد 🔥\n{add_xp(p, 20)}",
                kb([[("🔙 جزئیات یگان", f"unit:{k}")], BACK]))
    if action == "pvp":
        tid = _int(parts[1]) if len(parts) > 1 else None
        mode = parts[2] if len(parts) > 2 else "ground"
        if tid is None or mode not in ("ground", "air", "missile", "bomber"):
            return screen_war(p)
        return do_pvp(p, tid, mode)
    if action == "admin":
        return screen_admin(p)
    if action == "jobs":
        return screen_jobs(p)
    if action == "upgrade_jobs":
        return screen_upgrade(p, "job")
    if action == "upgrade_props":
        return screen_upgrade(p, "prop")
    if action == "upgrade_houses":
        return screen_upgrade(p, "house")
    if action == "jobs_manage":
        return screen_jobs_manage(p)
    if action == "job_detail":
        if len(parts) < 2 or parts[1] not in JOBS:
            return screen_jobs(p)
        return screen_item_detail(p, "job", parts[1])
    if action == "prop_detail":
        if len(parts) < 2 or parts[1] not in PROPS:
            return screen_props(p)
        return screen_item_detail(p, "prop", parts[1])
    if action == "house_detail":
        if len(parts) < 2 or parts[1] not in HOUSES:
            return screen_houses(p)
        return screen_item_detail(p, "house", parts[1])
    if action == "cap_full":
        set_alert(p, "🏁 ظرفیت این مورد کامله؛ الان امکان خرید نیست.")
        kind = parts[1] if len(parts) > 1 else "job"
        k = parts[2] if len(parts) > 2 else ""
        if kind not in ("job", "prop", "house") or k not in item_defs(kind):
            return screen_jobs(p)
        return screen_item_detail(p, kind, k)
    if action == "item_up":
        ensure_fields(p)
        kind = parts[1] if len(parts) > 1 else ""
        k = parts[2] if len(parts) > 2 else ""
        if kind not in ("job", "prop", "house") or k not in item_defs(kind):
            return screen_jobs(p)
        _pg = _int(parts[3][1:], 0) or 0 if len(parts) > 3 and parts[3].startswith("p") else 0
        items = p[f"{kind}_items"][k]
        if not items:
            set_alert(p, "الان امکان ارتقا نیست؛ اول این مورد رو بخر.")
            return screen_upgrade(p, kind, _pg)
        weakest = min(items, key=lambda it: it["lvl"])
        price = item_price(p, kind, k)
        cost = int(price * 0.8 * weakest["lvl"])
        settle_income(p, kind)
        if p["gold"] < cost:
            set_alert(p, f"الان امکان خرید نیست. پول کمه؛ ارتقا $ {cost:,} می‌خواد.")
            return screen_upgrade(p, kind, _pg)
        p["gold"] -= cost; weakest["lvl"] += 1
        d = item_defs(kind)[k]
        set_alert(p, f"✅ ارتقا انجام شد! {d['name']} #{weakest['id']} شد لول {weakest['lvl']}.")
        add_xp(p, 10)
        return screen_upgrade(p, kind, _pg)
    if action == "max_list":
        kind = parts[1] if len(parts) > 1 and parts[1] in ("job", "prop", "house") else "job"
        return screen_max_list(p, kind, _int(parts[2], 0) or 0 if len(parts) > 2 else 0)
    if action == "max_buy":
        kind = parts[1] if len(parts) > 1 else ""
        k = parts[2] if len(parts) > 2 else ""
        if kind not in ("job", "prop", "house") or k not in item_defs(kind):
            return screen_jobs(p)
        buy_max(p, kind, k)
        return {"job": screen_jobs, "prop": screen_props,
                "house": screen_houses}[kind](p)
    if action == "props":
        return screen_props(p)
    if action == "prop_buy":
        if len(parts) < 2 or parts[1] not in PROPS:
            return screen_props(p)
        return screen_item_detail(p, "prop", parts[1])
    if action == "house_buy_new":
        ensure_fields(p)
        k = parts[1] if len(parts) > 1 else ""
        if k not in HOUSES:
            return screen_houses(p)
        d = HOUSES[k]; price = house_price(p, k)
        settle_income(p, "house")
        if p["houses"].get(k, 0) >= d["cap"]:
            set_alert(p, "🏁 ظرفیت این مورد کامله؛ الان امکان خرید نیست.")
            return screen_houses(p)
        if p["gold"] < price:
            set_alert(p, f"الان امکان خرید نیست. پول کمه؛ {d['name']} $ {price:,} می‌خواد.")
            return screen_houses(p)
        p["gold"] -= price
        p["houses"][k] += 1
        sync_items(p)
        new_id = p["house_items"][k][-1]["id"]
        set_alert(p, f"✅ خرید انجام شد! {d['name']} #{new_id} به شهرت اضافه شد؛ "
                     f"جمعیت شهر رشد می‌کند 👥")
        add_xp(p, 15)
        return screen_houses(p)
    if action == "prop_buy_new":
        ensure_fields(p)
        k = parts[1]; prop = PROPS[k]; price = prop_price(p, k)
        _pg = _int(parts[2][1:], 0) or 0 if len(parts) > 2 and parts[2].startswith("p") else 0
        settle_income(p, "prop")
        if p["props"].get(k, 0) >= prop["cap"]:
            set_alert(p, "🏁 ظرفیت این مورد کامله؛ الان امکان خرید نیست.")
            return screen_props(p, _pg)
        if p["gold"] < price:
            set_alert(p, f"الان امکان خرید نیست. پول کمه؛ {prop['name']} $ {price:,} می‌خواد.")
            return screen_props(p, _pg)
        p["gold"] -= price
        p["props"][k] += 1
        sync_items(p)
        new_id = p["prop_items"][k][-1]["id"]
        set_alert(p, f"✅ خرید انجام شد! {prop['name']} #{new_id} به شهرت اضافه شد.")
        add_xp(p, 15)
        return screen_props(p, _pg)
    if action in ("withdraw", "withdraw_jobs", "withdraw_props", "withdraw_houses"):
        kinds = ("job", "prop", "house") if action == "withdraw" else \
            (("job",) if action == "withdraw_jobs"
             else ("prop",) if action == "withdraw_props" else ("house",))
        parts_txt, total = [], 0
        for kind in kinds:
            amount = settle_income(p, kind)
            total += amount
            label = {"job": "کارگرها", "prop": "املاک", "house": "مسکن"}[kind]
            parts_txt.append(f"💰 درآمد {label}: +{exact(amount)} سکه")
        set_alert(p, f"💰 برداشت انجام شد! +{exact(total)} سکه به موجودیت اضافه شد.")
        return ("\n".join(parts_txt) +
                f"\n💵 مجموع برداشت: <b>+{exact(total)} سکه</b>",
                kb([[("💼 مشاغل", "jobs"), ("🏘 املاک", "props"), ("🏠 مسکن", "houses")], BACK]))
    if action == "city_name":
        p["awaiting"] = "city_name"
        return screen_city_name(p)
    if action == "job_hire":
        if len(parts) < 2 or parts[1] not in JOBS:
            return screen_jobs(p)
        return screen_item_detail(p, "job", parts[1])
    if action in ("job_buy_new", "job_fire", "job_assign"):
        ensure_fields(p)
        jk = parts[1] if len(parts) > 1 else ""
        _pg = _int(parts[2][1:], 0) or 0 if len(parts) > 2 and parts[2].startswith("p") else 0
        n = 1 if _pg or (len(parts) > 2 and parts[2].startswith("p")) else \
            (_int(parts[2]) if len(parts) > 2 else 1)
        if jk not in JOBS or n is None or not 1 <= n <= 1000:
            return "❌ تعداد معتبر نیست فرمانده!", kb([[("💼 مشاغل", "jobs")], BACK])
        job = JOBS[jk]
        settle_income(p, "job")
        if action == "job_buy_new":
            if p["jobs"].get(jk, 0) + n > job["cap"]:
                set_alert(p, "🏁 ظرفیت این مورد کامله؛ الان امکان خرید نیست.")
                return screen_jobs(p, _pg)
            cost = sum(int(job["cost"] * (1.15 ** (p["jobs"].get(jk, 0) + i))) for i in range(n))
            if p["gold"] < cost:
                set_alert(p, f"الان امکان خرید نیست. پول کمه؛ استخدام {job['name']} $ {cost:,} می‌خواد.")
                return screen_jobs(p, _pg)
            p["gold"] -= cost; p["workers"] += n; p["jobs"][jk] += n
            sync_items(p)
            new_id = p["job_items"][jk][-1]["id"]
            set_alert(p, f"✅ استخدام انجام شد! {job['name']} #{new_id} به شهرت اضافه شد.")
            add_xp(p, 10)
            return screen_jobs(p, _pg)
        elif action == "job_assign":
            free = max(0, p["workers"] - jobs_total(p))
            n = min(n, free)
            if not n:
                return ("⚠️ کارگر آزاد نداری؛ اول از «کارگرها» استخدام کن یا از شغل دیگری اخراج کن.",
                        kb([[("💼 مشاغل", "jobs"), ("👷 کارگرها", "workers")], BACK]))
            n = min(n, max(0, job["cap"] - p["jobs"].get(jk, 0)))
            if not n:
                set_alert(p, "🏁 ظرفیت این مورد کامله؛ الان امکان خرید نیست.")
                return screen_jobs(p)
            p["jobs"][jk] += n; sync_items(p)
            msg = f"🔁 {n} کارگر آزاد به شغل {job['name']} جابه‌جا شدن."
        else:
            n = min(n, p["jobs"].get(jk, 0))
            if not n:
                return (f"⚠️ در شغل {job['name']} کسی نداری که اخراج کنی.",
                        kb([[("💼 مشاغل", "jobs")], BACK]))
            p["jobs"][jk] -= n; p["workers"] = max(0, p["workers"] - n); sync_items(p)
            msg = f"➖ {n} {job['name']} اخراج شدن."
        return msg + f"\n{add_xp(p, 10)}", kb([[("💼 مشاغل", "jobs"), ("💰 جمع‌آوری", "collect")], BACK])
    if action == "workers":
        return screen_workers(p)
    if action == "hire":
        return screen_jobs(p)
    if action == "hire_disabled":
        ensure_fields(p)
        n = _int(parts[1]) if len(parts) > 1 else None
        if n is None or not 1 <= n <= 10000:
            return "❌ تعداد معتبر نیست فرمانده!", kb([[("👷 کارگرها", "workers")], BACK])
        cost = WORKER_HIRE_COST * n
        if p["gold"] < cost:
            return (f"❌ طلا کافی نیست! استخدام {fmt(n)} کارگر {fmt(cost)} طلا می‌خواد.",
                    kb([[("👷 کارگرها", "workers")], BACK]))
        p["gold"] -= cost
        p["workers"] += n
        set_alert(p, f"✅ استخدام انجام شد! {fmt(n)} کارگر به شهرت اضافه شد.")
        mission_bump(p, "train", n)
        return (f"✅ {fmt(n)} کارگر جدید استخدام شدن! حالا {fmt(p['workers'])} کارگر داری 👷\n"
                f"تولید منابع شهرت بیشتر شد؛ با «جمع‌آوری» برداشت کن.\n{add_xp(p, 15)}",
                kb([[("👷 کارگرها", "workers"), ("💰 جمع‌آوری", "collect")], BACK]))
    if action == "worker_upgrade":
        ensure_fields(p)
        cost = worker_upgrade_cost(p)
        if p["gold"] < cost:
            return (f"❌ طلا کافی نیست! ارتقای کارگرها {fmt(cost)} طلا می‌خواد.",
                    kb([[("👷 کارگرها", "workers")], BACK]))
        p["gold"] -= cost
        p["worker_level"] += 1
        set_alert(p, f"✅ ارتقا انجام شد! سطح کارگرها شد {p['worker_level']}.")
        return (f"⬆️ سطح کارگرها شد {p['worker_level']}! تولیدشون ۲۵٪ بیشتر شد 👷🔥\n{add_xp(p, 25)}",
                kb([[("👷 کارگرها", "workers")], BACK]))
    if action == "balance":
        return screen_balance(p)
    if action == "help":
        return screen_help(p)
    if action == "shield_screen":
        return screen_shield(p)
    if action in ("tf", "tfc"):
        pending = STATE.get("pending_transfers", {})
        token = parts[1] if len(parts) > 1 else ""
        tr = pending.get(token)
        if not tr:
            return "⚠️ این انتقال دیگه معتبر نیست (شاید قبلاً انجام یا لغو شده).", kb([BACK])
        if tr["from"] != p["id"]:
            return "⛔ فقط فرستنده می‌تونه این انتقال رو تأیید یا لغو کنه.", kb([BACK])
        if time.time() - float(tr.get("created") or 0) > 600:
            pending.pop(token, None)
            return "⌛ این انتقال منقضی شده؛ دوباره دستور انتقال رو بزن.", kb([BACK])
        if action == "tfc":
            pending.pop(token, None)
            save()
            return "❌ انتقال لغو شد؛ هیچ پولی جابه‌جا نشد.", kb([BACK])
        target = STATE["players"].get(str(tr["to"]))
        if not target:
            pending.pop(token, None)
            return "⚠️ بازیکن مقصد پیدا نشد؛ انتقال انجام نشد.", kb([BACK])
        ensure_fields(p); ensure_fields(target)
        res, amount = tr["res"], tr["amount"]
        if p[res] < amount:
            pending.pop(token, None)
            return f"❌ {RES_FA[res]} کافی نداری؛ انتقال انجام نشد.", kb([BACK])
        p[res] -= amount
        target[res] += amount
        p["transfers_sent"] += 1
        target["transfers_received"] += 1
        if res == "gold":
            p["gold_sent"] += amount
            target["gold_received"] += amount
        pending.pop(token, None)
        save()
        # Notify the receiver privately too (may fail if they never started the bot).
        try:
            send(target["id"],
                 f"💸 <b>{p['name']}</b> برات {fmt(amount)} {RES_FA[res]} فرستاد! 🎉\n"
                 f"موجودی جدیدت: {fmt(target[res])} {RES_FA[res]}")
        except Exception:
            pass
        return (f"✅ <b>انتقال انجام شد!</b>\n"
                f"💸 {fmt(amount)} {RES_FA[res]} از <b>{p['name']}</b> به <b>{target['name']}</b> رسید 🎉\n"
                f"موجودی {p['name']}: {fmt(p[res])} {RES_FA[res]} | "
                f"موجودی {target['name']}: {fmt(target[res])} {RES_FA[res]}",
                kb([[("💰 موجودی من", "balance")], BACK]))
    return main_menu(p)

def handle_action(p, data: str) -> tuple[str, dict]:
    """Guarded entry: forged/invalid callback data can never crash the bot
    or reach an action with malformed parameters."""
    if not isinstance(data, str) or len(data) > 128:
        return main_menu(p)
    try:
        return _handle_action_inner(p, data)
    except (KeyError, IndexError, ValueError, TypeError, ZeroDivisionError, OverflowError):
        return main_menu(p)

# ---------------------------------------------------------------- text commands
_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

def normalize(text: str) -> str:
    """Normalize Persian/Arabic variants so command words match reliably."""
    t = (text or "").translate(_FA_DIGITS)
    t = (t.replace("ي", "ی").replace("ك", "ک").replace("ة", "ه")
           .replace("ؤ", "و").replace("إ", "ا").replace("أ", "ا")
           .replace("‌", " ").replace("ـ", ""))
    t = re.sub(r"[ً-ٰٟ]", "", t)  # Arabic diacritics
    t = re.sub(r"[!؟?.,،؛:«»\"'()\[\]{}|/\\_-]+", " ", t)
    return re.sub(r"\s+", " ", t).strip().lower()

# Normalized command phrase -> handle_action key (or "start"/"transfer").
TEXT_COMMANDS = {
    "شروع": "start", "استارت": "start", "start": "start",
    "فایتر": "menu", "fighter": "menu", "امپراتوری فایتر": "menu",
    "منو": "menu", "منوی اصلی": "menu", "خانه": "menu", "menu": "menu",
    "راهنما": "help", "دستورها": "help", "دستورات": "help", "کمک": "help", "help": "help",
    "موجودی": "balance", "موجودیم": "balance", "پولم": "balance", "طلاهام": "balance",
    "منابع": "balance", "منابع من": "balance",
    "پروفایل": "profile", "پروفایلم": "profile", "مشخصات": "profile", "مشخصات من": "profile",
    "شهر من": "city", "شهرم": "city", "شهر": "city",
    "ساختمانها": "build", "ساختمان ها": "build", "ساختمان": "build",
    "کارگرها": "jobs", "کارگر ها": "jobs", "کارگران": "jobs", "کارگر": "jobs",
    "ارتش": "army", "ارتشم": "army", "سربازها": "army", "نیروها": "army",
    "حمله": "war", "حمله کن": "war", "بزن": "war", "بزنش": "war", "جنگ": "war", "نبرد": "war",
    "نیروی هوایی": "airforce", "جنگنده": "airforce", "جنگنده ها": "airforce", "بمب افکن": "airforce", "پدافند": "airforce",
    "بازار": "market", "حراج": "market",
    "اتحاد": "alliance", "اتحادها": "alliance",
    "لیدربورد": "leaderboard", "برترینها": "leaderboard", "برترین ها": "leaderboard",
    "رتبه بندی": "leaderboard", "رتبهبندی": "leaderboard",
    "ماموریتها": "missions", "ماموریت ها": "missions", "ماموریت": "missions",
    "بتل پس": "battlepass", "بتلپس": "battlepass",
    "جمع آوری": "collect", "جمع اوری": "collect", "جمعآوری": "collect",
    "دریافت": "collect", "برداشت": "collect", "محصول": "collect",
    "سپر": "shield_screen",
    "جاسوسی": "spy", "خرابکاری": "spy",
    "تحقیق": "research", "فناوری": "research",
    "فرمانده": "commanders", "فرمانده ها": "commanders", "فرماندهها": "commanders",
    "رویداد": "event",
    "وام": "loan", "بانک": "loan", "بدهی": "loan", "قرض": "loan",
    "واریز به بانک": "bank_dep_cmd", "واریز": "bank_dep_cmd", "سپرده": "bank_dep_cmd",
    "برداشت از بانک": "bank_wd_cmd", "برداشت بانکی": "bank_wd_cmd",
    "ترید": "trade", "بورس": "trade", "سهام": "trade", "تریدینگ": "trade",
    "بیمه": "insurance", "مالیات": "tax", "لاتاری": "lottery", "قرعه کشی": "lottery",
    "تبلیغات": "ads", "رسانه": "ads", "گردشگری": "tourism", "توریست": "tourism",
    "دانشگاه": "university", "بیمارستان": "hospital", "پلیس": "police", "دادگاه": "court",
    "سرمایه گذاری": "fund", "صندوق": "fund",
    "دنیای واقعی": "real", "واقعی": "real",
    "تروریستها": "shadow", "تروریست ها": "shadow", "تروریست": "shadow",
    "جاسوسها": "shadow", "جاسوس ها": "shadow",
    "دنیای سایه ها": "shadow", "سایه ها": "shadow",
    "سپاه پاسداران": "shadow_terror:sepah", "سپاه": "shadow_terror:sepah",
    "داعش": "shadow_terror:daesh", "القاعده": "shadow_terror:qaeda",
    "موساد": "shadow_agency:mossad", "سیا": "shadow_agency:cia", "cia": "shadow_agency:cia",
    "ام آی 6": "shadow_agency:mi6", "ام ای 6": "shadow_agency:mi6", "mi6": "shadow_agency:mi6",
    "املاک": "props", "ملک": "props", "ملکها": "props", "ملک ها": "props",
    "مسکن": "houses", "خانه ها": "houses", "خانهها": "houses", "ویلا": "houses",
    "آپارتمان": "houses", "برج مسکونی": "houses",
    "خرید گروهی": "bulk_buy_cmd", "خرید دسته ای": "bulk_buy_cmd",
    "ارتقای گروهی": "bulk_up_cmd", "ارتقا گروهی": "bulk_up_cmd",
    "الان چیکار کنم": "next_step", "چیکار کنم": "next_step",
    "قدم بعدی": "next_step", "هدف بعدی": "guide", "هدف": "guide",
    "راهنمای شروع": "guide", "شروع قدم به قدم": "guide",
    "رویداد روزانه": "daily", "رویداد زنده": "daily", "جایزه روزانه": "daily",
    "انتقال": "transfer",
    "خرید": "buy_cmd", "استخدام": "buy_cmd", "بخر": "buy_cmd",
    "مکس": "max_cmd", "حداکثر": "max_cmd", "max": "max_cmd",
    "ارتقا": "upgrade_jobs", "ارتقای کارگرها": "upgrade_jobs", "ارتقای کارگر ها": "upgrade_jobs", "ارتقای مشاغل": "upgrade_jobs", "ارتقای کسب وکار": "upgrade_props", "ارتقای مسکن": "upgrade_houses", "ارتقای کسب‌وکار": "upgrade_props", "ارتقای املاک": "upgrade_props", "مشاغل": "jobs", "لیست کارگرها": "jobs", "لیست کارگر ها": "jobs", "شغلها": "jobs", "شغل ها": "jobs",
    "اسم شهر": "city_name_cmd", "نام شهر": "city_name_cmd",
    "مینی اپ": "miniapp", "مینی‌اپ": "miniapp", "مینیاپ": "miniapp",
    "مدیریت": "admin", "پنل مدیریت": "admin", "مدیر": "admin", "ادمین": "admin", "admin": "admin",
    "مشاور جنگی": "ai_advisor_cmd", "مشاور": "ai_advisor_cmd",
    "هوش مصنوعی": "ai", "مشاوره": "ai_advisor_cmd",
    "فرمانده حرف بزن": "ai_commander_cmd", "با فرمانده حرف بزن": "ai_commander_cmd",
    "صحبت با فرمانده": "ai_commander_cmd", "فرمانده زنده": "ai_commander_cmd",
    "تحلیل قدرت": "ai_analyze", "تحلیل": "ai_analyze", "آنالیز": "ai_analyze",
    "تنظیم لول": "set_level", "تنظیم سطح": "set_level", "لول تنظیم": "set_level",
    "ست لول": "set_level", "set level": "set_level", "setlevel": "set_level",
}

SLASH_COMMANDS = {
    "start": "start", "menu": "menu", "help": "help", "balance": "balance",
    "workers": "jobs", "collect": "collect", "city": "city", "build": "build",
    "army": "army", "war": "war", "market": "market", "alliance": "alliance",
    "leaderboard": "leaderboard", "missions": "missions", "battlepass": "battlepass",
    "profile": "profile", "shield": "shield_screen", "spy": "spy", "research": "research",
    "loan": "loan", "trade": "trade", "real": "real", "shadow": "shadow",
    "admin": "admin", "ai": "ai", "advisor": "ai_advisor_cmd",
    "analyze": "ai_analyze", "houses": "houses", "daily": "daily",
    "guide": "guide",
}

RES_WORDS = {"طلا": "gold", "سکه": "gold", "پول": "gold", "غذا": "food",
             "آهن": "iron", "اهن": "iron", "نفت": "oil", "الماس": "gem"}

AMOUNT_MULT = {"هزار": 1_000, "میلیون": 1_000_000, "میلیارد": 1_000_000_000,
               "k": 1_000, "m": 1_000_000, "b": 1_000_000_000}

def parse_amount(tokens: list[str]) -> tuple[int | None, list[str]]:
    """Parse an amount like ۱۰۰۰۰۰ / ۲ میلیون / 500k from tokens.

    Returns (amount, remaining_tokens)."""
    rest = list(tokens)
    for i, tok in enumerate(rest):
        m = re.fullmatch(r"(\d{1,15}(?:\.\d{1,6})?)(k|m|b)?", tok)
        if not m:
            continue
        value = float(m.group(1))
        if not math.isfinite(value):
            continue
        mult = AMOUNT_MULT.get(m.group(2) or "", 1)
        used = [i]
        if mult == 1 and i + 1 < len(rest) and rest[i + 1] in AMOUNT_MULT:
            mult = AMOUNT_MULT[rest[i + 1]]
            used.append(i + 1)
        amount = int(value * mult)
        if amount > 10**15:
            return None, rest
        remaining = [t for j, t in enumerate(rest) if j not in used]
        return (amount if amount > 0 else None), remaining
    return None, rest

def match_text_command(norm: str) -> tuple[str | None, str]:
    """Longest-prefix match of a command phrase; returns (action, rest)."""
    best = None
    for phrase, action in TEXT_COMMANDS.items():
        if norm == phrase or norm.startswith(phrase + " "):
            if best is None or len(phrase) > len(best[0]):
                best = (phrase, action)
    if not best:
        return None, norm
    return best[1], norm[len(best[0]):].strip()

def _plain_name(name: str) -> str:
    return normalize(re.sub(r"[^\w\s\u0600-\u06FF]", " ", name))

def numeric_buy_command(p, rest: str, force_max: bool):
    """«خرید ۱۰ آشپز» / «مکس سوپرمارکت» / «خرید مکس آشپز» / «۱۰ آشپز»."""
    ensure_fields(p)
    want_max = force_max or "مکس" in rest or "max" in rest
    amount, leftover = parse_amount(rest.split())
    query = " ".join(t for t in leftover if t not in ("مکس", "max", "تا", "عدد", "دانه"))
    groups = (("house", HOUSES), ("job", JOBS), ("prop", PROPS), ("unit", UNITS), ("bldg", BUILDINGS))
    found = None
    for kind, defs in groups:
        for k, d in defs.items():
            if query and _plain_name(d["name"]) and (_plain_name(d["name"]) in query or query in _plain_name(d["name"])):
                found = (kind, k, d); break
        if found: break
    if not found:
        return ("😅 اسم مورد رو هم بنویس فرمانده؛ مثلاً: <code>خرید ۱۰ آشپز</code> یا "
                "<code>مکس سوپرمارکت</code> یا <code>ترید ۱۰۰</code>",
                kb([[("💼 مشاغل", "jobs"), ("🏘 املاک", "props")], BACK]))
    kind, k, d = found
    if kind in ("job", "prop", "house"):
        _scr = {"job": screen_jobs, "prop": screen_props, "house": screen_houses}[kind]
        if want_max:
            bought, paid = buy_max(p, kind, k)
            return _scr(p)
        n = min(10000, max(1, amount or 1))
        settle_income(p, kind)
        owned = int(item_counts(p, kind).get(k, 0))
        n = min(n, d["cap"] - owned)
        if n <= 0:
            set_alert(p, "🏁 ظرفیت این مورد کامله؛ الان امکان خرید نیست.")
            return _scr(p)
        base = d["cost"] if kind == "job" else d["price"]
        rate = 1.15 if kind == "job" else 1.18
        total = sum(int(base * (rate ** (owned + i))) for i in range(n))
        if p["gold"] < total:
            set_alert(p, f"الان امکان خرید نیست. پول کمه؛ {n} تا {d['name']} $ {total:,} می‌خواد؛ «مکس {query}» بزن تا به اندازه پولت بخرد.")
            return _scr(p)
        p["gold"] -= total
        if kind == "job":
            p["workers"] += n
        item_counts(p, kind)[k] += n
        sync_items(p)
        set_alert(p, f"✅ خرید انجام شد! {n} تا {d['name']} با $ {total:,} خریده شد؛ حالا ×{owned+n}، موجودی $ {int(p['gold']):,}.")
        add_xp(p, 10 + n)
        return _scr(p)
    if kind == "unit":
        if not military_unlocked(p):
            set_alert(p, military_lock_text(p))
            return screen_airforce(p) if d.get("cat") else screen_army(p)
        if want_max:
            n = min(10000, min(int(p[res] // c) for res, c in d["cost"].items()))
            if n <= 0:
                set_alert(p, f"الان امکان خرید نیست. منبع کمه؛ حتی یکی {d['name']} نمی‌شود خرید.")
                return screen_airforce(p) if d.get("cat") else screen_army(p)
        else:
            n = min(10000, max(1, amount or 1))
            for res, c in d["cost"].items():
                if p[res] < c * n:
                    set_alert(p, f"الان امکان خرید نیست. {RES_FA[res]} کمه؛ {fmt(c*n)} لازم داری.")
                    return screen_airforce(p) if d.get("cat") else screen_army(p)
        for res, c in d["cost"].items():
            p[res] -= c * n
        p["army"][k] += n
        set_alert(p, f"✅ خرید انجام شد! {n} تا {d['name']} خریده شد؛ حالا ×{fmt(p['army'][k])}.")
        mission_bump(p, "train", n); add_xp(p, 15)
        return screen_airforce(p) if d.get("cat") else screen_army(p)
    # building
    n = 0
    if want_max:
        total = 0
        while True:
            cost = int(BUILDINGS[k]["base"] * 10 * (1.6 ** max(0, p["building_count"][k] + n - 1))
                       * (1 if p["building_count"][k] + n else 0.5))
            if total + cost > p["gold"] or n >= 1000:
                break
            total += cost; n += 1
        if n == 0:
            set_alert(p, f"الان امکان خرید نیست. پول کمه؛ حتی یکی {d['name']} نمی‌شود خرید.")
            return screen_build(p)
    else:
        n = min(1000, max(1, amount or 1))
        total = sum(int(BUILDINGS[k]["base"] * 10 * (1.6 ** max(0, p["building_count"][k] + i - 1))
                        * (1 if p["building_count"][k] + i else 0.5)) for i in range(n))
        if p["gold"] < total:
            set_alert(p, f"الان امکان خرید نیست. پول کمه؛ {n} تا {d['name']} $ {total:,} می‌خواد.")
            return screen_build(p)
    p["gold"] -= total; p["building_count"][k] += n
    if p["buildings"][k] == 0:
        p["buildings"][k] = 1
    set_alert(p, f"✅ خرید انجام شد! {n} تا {d['name']} با $ {total:,} خریده شد؛ حالا ×{p['building_count'][k]}.")
    mission_bump(p, "w_build"); add_xp(p, 30)
    return screen_build(p)

def start_flow(chat_id: int, p: dict, reply_to: int | None, in_group: bool) -> None:
    owner_note = ""
    if is_owner(p):
        owner_note = "\n👑 تو مالک این بازی هستی: موجودی ۵۰ میلیارد طلا و لول ۴۰ از همین اول مال توئه!"
    pick_text, markup = screen_commanders(p, start=True)
    if in_group:
        markup = tag_markup(markup, p["id"])
    send(chat_id,
         "👑 <b>به امپراتوری فایتر خوش آمدی، فرمانده!</b>\n"
         "اینجا شهر می‌سازی، کارگر استخدام می‌کنی، ارتش جمع می‌کنی، به شهرها حمله می‌کنی "
         "و امپراتوری‌ات را بزرگ می‌کنی؛ همه‌چیز فقط با متن و دکمه، خفن‌تر از اوشن 🔥" + owner_note +
         "\n\n" + pick_text,
         markup, reply_to=reply_to)

def group_welcome(chat_id: int) -> None:
    welcomed = STATE.setdefault("welcomed_chats", {})
    now = time.time()
    if now - welcomed.get(str(chat_id), 0) < 120:
        return
    welcomed[str(chat_id)] = now
    send(chat_id,
         "👑 <b>امپراتوری فایتر وارد گروه شد!</b> 🔥\n"
         "بازی استراتژی متنی و دکمه‌ای؛ شهر بساز، کارگر بگیر، ارتش جمع کن و به شهرها حمله کن.\n\n"
         "برای شروع بنویس: <b>شروع</b>\n"
         "دستورهای پرکاربرد: <b>فایتر</b> | <b>منو</b> | <b>موجودی</b> | <b>کارگرها</b> | <b>جمع‌آوری</b> | <b>حمله</b>\n"
         "انتقال طلا: روی پیام دوستت ریپلای کن و بنویس <code>انتقال ۱۰۰۰۰۰</code>\n"
         "همه دستورها: <b>راهنما</b>",
         kb([[("👑 شروع بازی", "menu"), ("📖 راهنما", "help")]]))
    save()

def request_transfer(chat_id: int, msg: dict, p: dict, rest_norm: str,
                     raw_text: str, in_group: bool) -> None:
    reply_to = msg["message_id"] if in_group else None
    tokens = rest_norm.split()
    # Resource word (default gold)
    res = "gold"
    for tok in list(tokens):
        if tok in RES_WORDS:
            res = RES_WORDS[tok]
            tokens.remove(tok)
            break
    # Target: @username in the raw text, numeric id token, or replied-to user
    target = None
    m = re.search(r"@([A-Za-z0-9_]{3,32})", raw_text)
    if m and m.group(1).lower() != BOT_USERNAME.lower():
        target = find_player_by_username(m.group(1))
        if target is None:
            send(chat_id,
                 f"⚠️ بازیکن @{m.group(1)} هنوز توی بازی ثبت‌نام نکرده؛ "
                 "بگو اول «شروع» بزنه، بعد انتقال بده.",
                 reply_to=reply_to)
            return
    if target is None:
        for tok in list(tokens):
            if tok.isdigit() and len(tok) >= 6 and tok in STATE["players"]:
                target = ensure_fields(STATE["players"][tok])
                tokens.remove(tok)
                break
    if target is None:
        replied = (msg.get("reply_to_message") or {}).get("from") or {}
        if replied.get("id") and not replied.get("is_bot"):
            if str(replied["id"]) in STATE["players"]:
                target = ensure_fields(STATE["players"][str(replied["id"])])
            else:
                send(chat_id, "⚠️ این بازیکن هنوز توی بازی ثبت‌نام نکرده؛ بگو اول «شروع» بزنه، بعد انتقال بده.",
                     reply_to=reply_to)
                return
    amount, _leftover = parse_amount(tokens)
    if target is None:
        send(chat_id,
             "💸 <b>انتقال چطور کار می‌کنه؟</b>\n"
             "روی پیام بازیکن ریپلای کن و بنویس: <code>انتقال ۱۰۰۰۰۰</code>\n"
             "یا: <code>انتقال @username 500000</code>\n"
             "عدد با هزار/میلیون/میلیارد هم می‌شه: <code>انتقال ۲ میلیون</code>",
             reply_to=reply_to)
        return
    if target["id"] == p["id"]:
        send(chat_id, "😅 به خودت که نمی‌تونی انتقال بدی فرمانده!", reply_to=reply_to)
        return
    if not amount:
        send(chat_id,
             "⚠️ مبلغ انتقال رو هم بنویس؛ مثلاً: <code>انتقال ۱۰۰۰۰۰</code> یا <code>انتقال ۲ میلیون</code>",
             reply_to=reply_to)
        return
    ensure_fields(p)
    if p[res] < amount:
        send(chat_id,
             f"❌ {RES_FA[res]} کافی نداری! موجودی تو {fmt(p[res])} {RES_FA[res]}ه "
             f"ولی خواستی {fmt(amount)} بفرستی.",
             reply_to=reply_to)
        return
    token = secrets.token_hex(8)
    STATE.setdefault("pending_transfers", {})[token] = {
        "from": p["id"], "to": target["id"], "amount": amount, "res": res,
        "chat_id": chat_id, "created": time.time(),
    }
    markup = kb([[("✅ تأیید انتقال", f"tf:{token}"), ("❌ لغو", f"tfc:{token}")]])
    if in_group:
        markup = tag_markup(markup, p["id"])
    send(chat_id,
         f"💸 <b>تأیید انتقال</b>\n"
         f"{fmt(amount)} {RES_FA[res]} از <b>{p['name']}</b> به <b>{target['name']}</b> فرستاده بشه؟\n"
         f"موجودی فعلی تو: {fmt(p[res])} {RES_FA[res]}",
         markup, reply_to=reply_to)
    save()

def request_set_level(chat_id: int, msg: dict, p: dict, rest_norm: str,
                      raw_text: str, in_group: bool) -> None:
    """Owner-only: «تنظیم لول ۳۰» on a reply, or «تنظیم لول @username 30»."""
    reply_to = msg["message_id"] if in_group else None
    if not is_owner(p):
        send(chat_id, "⛔ <b>دسترسی رد شد</b>\nتنظیم لول بازیکن فقط برای مدیر ربات است.",
             reply_to=reply_to)
        return
    tokens = rest_norm.split()
    target = None
    m = re.search(r"@([A-Za-z0-9_]{3,32})", raw_text)
    if m and m.group(1).lower() != BOT_USERNAME.lower():
        target = find_player_by_username(m.group(1))
        if target is None:
            send(chat_id,
                 f"⚠️ بازیکن @{m.group(1)} هنوز توی بازی ثبت‌نام نکرده؛ "
                 "بگو اول «شروع» بزنه، بعد لولش را تنظیم کن.",
                 reply_to=reply_to)
            return
    numbers = [int(t) for t in tokens if t.isdigit()]
    if target is None:
        # «تنظیم لول <آیدی عددی> ۳۰»: a long number that is a known player id
        for n in list(numbers):
            if len(str(n)) >= 6 and str(n) in STATE["players"]:
                target = ensure_fields(STATE["players"][str(n)])
                numbers.remove(n)
                break
    if target is None:
        replied = (msg.get("reply_to_message") or {}).get("from") or {}
        if replied.get("id") and not replied.get("is_bot"):
            target = player(replied["id"], replied.get("first_name", "بازیکن"),
                            replied.get("username"))
    if target is None:
        send(chat_id,
             "⭐ <b>تنظیم لول بازیکن چطور کار می‌کنه؟</b>\n"
             "روی پیام بازیکن ریپلای کن و بنویس: <code>تنظیم لول ۳۰</code>\n"
             "یا با یوزرنیم: <code>تنظیم لول @username 30</code>",
             reply_to=reply_to)
        return
    level = numbers[-1] if numbers else None
    if level is None or not 1 <= level <= 100:
        send(chat_id,
             "⚠️ لول را هم بنویس؛ یک عدد بین ۱ تا ۱۰۰. مثلاً: <code>تنظیم لول ۳۰</code>",
             reply_to=reply_to)
        return
    old_level = int(target.get("level", 1))
    target["level"] = level
    target["xp"] = 0
    ensure_fields(target)  # owner record keeps its locked level-40 floor
    new_level = int(target["level"])
    ach = check_achievements(target)
    save()
    note = ""
    if new_level != level:
        note = f"\n👑 لول مالک بازی از {OWNER_LEVEL} پایین‌تر نمی‌آید؛ لولش {new_level} ماند."
    unlock = (f"\n🔓 نیروی نظامی و هوایی برایش باز شد (لول {MILITARY_LEVEL}+)!"
              if old_level < MILITARY_LEVEL <= new_level else
              f"\n🔒 نیروی نظامی و هوایی برایش قفل شد (زیر لول {MILITARY_LEVEL})."
              if new_level < MILITARY_LEVEL <= old_level else "")
    send(chat_id,
         f"⭐ <b>لول تنظیم شد!</b>\n"
         f"لول <b>{target['name']}</b> از {old_level} شد <b>{new_level}</b> "
         f"(🏷 {level_title(target)}) 👑{unlock}{note}"
         + (f"\n{ach}" if ach else ""),
         reply_to=reply_to)
    if target["id"] != p["id"]:
        try:
            send(target["id"],
                 f"⭐ مدیر ربات لول تو را تنظیم کرد: لولت از {old_level} شد <b>{new_level}</b> "
                 f"(🏷 {level_title(target)}) 👑{unlock}\n"
                 "برای دیدن وضعیت تازه بنویس «فایتر».")
        except Exception:
            pass

# ---------------------------------------------------------------- main loop
def handle_message(msg: dict) -> None:
    chat = msg.get("chat", {})
    chat_id = chat.get("id")
    chat_type = chat.get("type", "private")
    if chat_type == "channel" or chat_id is None:
        return
    in_group = chat_type in ("group", "supergroup")
    user = msg.get("from", {}) or {}
    # Bot added to a group -> welcome (once, deduped with my_chat_member)
    for member in msg.get("new_chat_members", []) or []:
        if BOT_ID and member.get("id") == BOT_ID:
            group_welcome(chat_id)
            return
    if user.get("is_bot") or not user.get("id"):
        return
    if msg.get("web_app_data"):
        if not in_group:
            apply_miniapp_sync(chat_id, user, msg["web_app_data"].get("data", ""))
        return
    raw_text = (msg.get("text") or "").strip()[:2000]
    if not raw_text:
        return
    uid = user["id"]
    if not rate_ok(uid):
        return  # anti-spam: silently drop floods
    reply_to = msg["message_id"] if in_group else None

    # Resolve the command: slash command, mention, or Persian command word.
    action, rest = None, ""
    mentioned = f"@{BOT_USERNAME}".lower() in raw_text.lower()
    replied_to_bot = bool(BOT_ID and ((msg.get("reply_to_message") or {})
                                      .get("from") or {}).get("id") == BOT_ID)
    if raw_text.startswith("/"):
        m = re.match(r"/([A-Za-z0-9_]+)(?:@([A-Za-z0-9_]+))?\s*(.*)", raw_text, re.S)
        if m:
            if m.group(2) and m.group(2).lower() != BOT_USERNAME.lower():
                return  # command for another bot
            action = SLASH_COMMANDS.get(m.group(1).lower())
            rest = normalize(m.group(3) or "")
            if action is None and in_group:
                return
    else:
        text_for_cmd = re.sub(rf"@{re.escape(BOT_USERNAME)}\b", " ", raw_text, flags=re.I)
        action, rest = match_text_command(normalize(text_for_cmd))
        if action is None:
            if in_group and not mentioned and not replied_to_bot:
                return  # stay silent on normal group chatter
            if in_group and mentioned:
                action = "menu"
            elif not in_group:
                action = "menu"  # private chat: any text opens the menu

    if action == "set_level":
        # Owner-only admin command; handled before the registration and
        # commander gates so «تنظیم لول ۳۰» on a reply always lands.
        if not is_owner(uid):
            send(chat_id, "⛔ <b>دسترسی رد شد</b>\nتنظیم لول بازیکن فقط برای مدیر ربات است.",
                 reply_to=reply_to)
            return
        p = player(uid, user.get("first_name", "بازیکن"), user.get("username"))
        request_set_level(chat_id, msg, p, rest, raw_text, in_group)
        save()
        return
    registered = str(uid) in STATE["players"]
    if not registered and action != "start":
        if in_group:
            markup = tag_markup(kb([[("👑 شروع بازی", "start_btn")]]), uid)
            send(chat_id,
                 f"👋 {user.get('first_name', 'فرمانده')}، هنوز وارد امپراتوری نشدی!\n"
                 "بنویس <b>شروع</b> یا دکمه زیر رو بزن تا شهرت ساخته بشه 🏰",
                 markup, reply_to=reply_to)
            return
    p = player(uid, user.get("first_name", "بازیکن"), user.get("username"))
    if action == "start" or not p["commander"]:
        if action in ("start", "menu") or not in_group or replied_to_bot or mentioned:
            start_flow(chat_id, p, reply_to, in_group)
            save()
            return
    if p.get("awaiting") == "city_name" and action in (None, "menu"):
        name = safe_text(raw_text)
        if len(name) >= 2:
            p["city"] = name
            p.pop("awaiting", None)
            send(chat_id, f"🏷 اسم شهرت شد: <b>{name}</b> 👑\n{header(p)}",
                 tag_markup(kb([[("🏰 شهر من", "city")], BACK]), uid) if in_group
                 else kb([[("🏰 شهر من", "city")], BACK]), reply_to=reply_to)
            save()
            if not in_group:
                send_miniapp_button(chat_id, p)
            return
    if action == "city_name_cmd":
        name = safe_text(re.sub(r"^(اسم شهر|نام شهر)\s*", "", raw_text))
        if len(name) >= 2:
            p["city"] = name
            p.pop("awaiting", None)
            send(chat_id, f"🏷 اسم شهرت شد: <b>{name}</b> 👑\n{header(p)}",
                 tag_markup(kb([[("🏰 شهر من", "city")], BACK]), uid) if in_group
                 else kb([[("🏰 شهر من", "city")], BACK]), reply_to=reply_to)
            save()
            if not in_group:
                send_miniapp_button(chat_id, p)
            return
        p["awaiting"] = "city_name"
        text, markup = screen_city_name(p)
        send(chat_id, text, tag_markup(markup, uid) if in_group else markup,
             reply_to=reply_to)
        save()
        return
    if p.get("awaiting") in ("ai_advisor", "ai_commander") and action in (None, "menu"):
        kind = p["awaiting"]
        text = advisor_reply(p, raw_text) if kind == "ai_advisor" else commander_reply(p, raw_text)
        markup = kb([[("🤖 هوش مصنوعی", "ai")], BACK])
        send(chat_id, text, tag_markup(markup, uid) if in_group else markup,
             reply_to=reply_to)
        save()
        return
    if action == "ai":
        text, markup = screen_ai(p)
        send(chat_id, text, tag_markup(markup, uid) if in_group else markup,
             reply_to=reply_to)
        save()
        return
    if action in ("ai_advisor_cmd", "ai_commander_cmd"):
        kind = "ai_advisor" if action == "ai_advisor_cmd" else "ai_commander"
        p["awaiting"] = kind
        text = (advisor_reply(p, rest) if kind == "ai_advisor"
                else commander_reply(p, rest))
        markup = kb([[("🤖 هوش مصنوعی", "ai")], BACK])
        send(chat_id, text, tag_markup(markup, uid) if in_group else markup,
             reply_to=reply_to)
        save()
        return
    if action == "ai_analyze":
        replied = (msg.get("reply_to_message") or {}).get("from") or {}
        target = None
        if replied.get("id") and not replied.get("is_bot"):
            if replied["id"] == uid:
                send(chat_id, "😅 تحلیل خودت؟ روی پیام یه بازیکن دیگه ریپلای کن و بنویس «تحلیل» 📊",
                     reply_to=reply_to)
                return
            if str(replied["id"]) in STATE["players"]:
                target = ensure_fields(STATE["players"][str(replied["id"])])
            else:
                send(chat_id, "⚠️ این بازیکن هنوز توی بازی ثبت‌نام نکرده؛ آماری ازش ندارم.",
                     reply_to=reply_to)
                return
        else:
            m = re.search(r"@([A-Za-z0-9_]{3,32})", raw_text)
            if m and m.group(1).lower() != BOT_USERNAME.lower():
                target = find_player_by_username(m.group(1))
        if target is None:
            text, markup = handle_action(p, "ai_analyze_help")
            send(chat_id, text, tag_markup(markup, uid) if in_group else markup,
                 reply_to=reply_to)
            save()
            return
        if target["id"] == uid:
            send(chat_id, "😅 تحلیل خودت؟ یه رقیب دیگه رو انتخاب کن فرمانده 📊",
                 reply_to=reply_to)
            return
        text = analyze_players(p, target)
        markup = kb([[("⚔️ حمله", "war"), ("🤖 مشاور جنگی", "ai_advisor")], BACK])
        send(chat_id, text, tag_markup(markup, uid) if in_group else markup,
             reply_to=reply_to)
        save()
        return
    if action == "war":
        replied = (msg.get("reply_to_message") or {}).get("from") or {}
        target = None
        if replied.get("id") and not replied.get("is_bot") and replied["id"] != uid:
            if str(replied["id"]) in STATE["players"]:
                target = ensure_fields(STATE["players"][str(replied["id"])])
            else:
                send(chat_id, "⚠️ این بازیکن هنوز توی بازی ثبت‌نام نکرده؛ نمی‌شه بهش حمله کرد.",
                     reply_to=reply_to)
                return
        else:
            m = re.search(r"@([A-Za-z0-9_]{3,32})", raw_text)
            if m and m.group(1).lower() != BOT_USERNAME.lower():
                target = find_player_by_username(m.group(1))
        if target is not None and target["id"] == uid:
            send(chat_id, "😅 به خودت که نمی‌تونی حمله کنی فرمانده!", reply_to=reply_to)
            return
        if target is not None and not military_unlocked(p):
            text, markup = military_lock_screen(p, "war")
            send(chat_id, text, tag_markup(markup, uid) if in_group else markup,
                 reply_to=reply_to)
            save()
            return
        if target is not None:
            markup = kb([
                [("🪖 حمله زمینی", f"pvp:{target['id']}:ground"), ("🛩 حمله هوایی", f"pvp:{target['id']}:air")],
                [("🚀 حمله موشکی", f"pvp:{target['id']}:missile"), ("🦇 بمباران", f"pvp:{target['id']}:bomber")],
                [("❌ لغو", "menu")],
            ])
            if in_group:
                markup = tag_markup(markup, uid)
            send(chat_id,
                 f"⚔️ <b>حمله به {target['name']} | 🏰 {target.get('city','')}</b>\n"
                 f"⭐ لول {target['level']} | 🛡 دفاع {fmt(power(target, 'def'))}"
                 + (" | 🛡 سپر فعال!" if target.get("shield_until", 0) > time.time() else "")
                 + "\nنوع حمله را انتخاب کن فرمانده:",
                 markup, reply_to=reply_to)
            save()
            return
    if action == "shadow" or (action or "").startswith("shadow_"):
        replied = (msg.get("reply_to_message") or {}).get("from") or {}
        target = None
        if replied.get("id") and not replied.get("is_bot") and replied["id"] != uid:
            if str(replied["id"]) in STATE["players"]:
                target = ensure_fields(STATE["players"][str(replied["id"])])
            else:
                send(chat_id, "⚠️ این بازیکن هنوز توی بازی ثبت‌نام نکرده؛ نمی‌شه روش عملیات زد.",
                     reply_to=reply_to)
                return
        elif replied.get("id") == uid:
            send(chat_id, "😅 روی خودت که نمی‌تونی عملیات بزنی فرمانده!", reply_to=reply_to)
            return
        else:
            m = re.search(r"@([A-Za-z0-9_]{3,32})", raw_text)
            if m and m.group(1).lower() != BOT_USERNAME.lower():
                target = find_player_by_username(m.group(1))
        if action == "shadow":
            text, markup = screen_shadow(p, target)
        else:
            kind, key = action[len("shadow_"):].split(":", 1)
            PENDING_ALERT.pop(uid, None)
            text, markup = do_shadow(p, kind, key, target["id"] if target else None)
            alert = PENDING_ALERT.pop(uid, None)
            if alert:
                text = alert + "\n\n" + text
        send(chat_id, text, tag_markup(markup, uid) if in_group else markup,
             reply_to=reply_to)
        save()
        return
    if action == "miniapp" and not in_group:
        send_miniapp_button(chat_id, p)
        save()
        return
    if action in ("bank_dep_cmd", "bank_wd_cmd"):
        ensure_fields(p)
        amount, _leftover = parse_amount(rest.split())
        if not amount:
            text, markup = screen_loan(p)
            send(chat_id, text, tag_markup(markup, uid) if in_group else markup,
                 reply_to=reply_to)
            save()
            return
        if action == "bank_dep_cmd":
            if int(p["gold"]) < amount:
                send(chat_id, f"❌ موجودی نقدت {money(p['gold'])}ه، نمی‌تونی {money(amount)} واریز کنی!",
                     reply_to=reply_to)
                return
            p["gold"] -= amount
            p["bank_balance"] = int(p.get("bank_balance", 0)) + amount
            msg_text = f"🏦 {money(amount)} به بانک واریز شد ✅\n\n{balance_card(p)}"
        else:
            if int(p.get("bank_balance", 0)) < amount:
                send(chat_id, f"❌ موجودی بانکت {money(p.get('bank_balance', 0))}ه، نمی‌تونی {money(amount)} برداشت کنی!",
                     reply_to=reply_to)
                return
            p["bank_balance"] -= amount
            p["gold"] += amount
            msg_text = f"💵 {money(amount)} از بانک برداشت شد ✅\n\n{balance_card(p)}"
        markup = kb([[("💰 موجودی", "balance"), ("🏦 بانک", "loan")], BACK])
        send(chat_id, msg_text, tag_markup(markup, uid) if in_group else markup,
             reply_to=reply_to)
        save()
        return
    if action == "transfer":
        request_transfer(chat_id, msg, p, rest, raw_text, in_group)
        save()
        return
    if action == "trade" and rest:
        amount, leftover = parse_amount(rest.split())
        if amount:
            asset_words = {"دلار": "dollar", "فایترکوین": "coin", "بیت کوین": "coin",
                           "رمزارز": "coin", "فولاد": "steel", "پتروشیمی": "petro",
                           "خودرو": "auto", "بانک": "bank_s", "طلای جهانی": "gold_w",
                           "نفت": "brent", "برنت": "brent"}
            key = next((v for w, v in asset_words.items() if w in rest), "dollar")
            text, markup = handle_action(p, f"asset_buy:{key}:{amount}")
            send(chat_id, text, tag_markup(markup, uid) if in_group else markup,
                 reply_to=reply_to)
            save(); return
    if action in ("bulk_buy_cmd", "bulk_up_cmd"):
        mode = "buy" if action == "bulk_buy_cmd" else "up"
        cat = bulk_cat_from_text(rest)
        if cat:
            text, markup = screen_bulk_preview(p, mode, cat)
        else:
            text, markup = screen_bulk(p, mode)
        send(chat_id, text, tag_markup(markup, uid) if in_group else markup,
             reply_to=reply_to)
        save(); return
    if action in ("buy_cmd", "max_cmd"):
        text, markup = numeric_buy_command(p, rest, action == "max_cmd")
        send(chat_id, text, tag_markup(markup, uid) if in_group else markup,
             reply_to=reply_to)
        save(); return
    try:
        text, markup = handle_action(p, action or "menu")
    except Exception:
        traceback.print_exc()
        text, markup = "⚠️ یک خطای داخلی رخ داد، دوباره تلاش کن فرمانده.", kb([BACK])
    if in_group:
        markup = tag_markup(markup, uid)
    send(chat_id, text, markup, reply_to=reply_to)
    save()
    if not in_group and (action or "menu") == "menu":
        send_miniapp_button(chat_id, p)

def handle_my_chat_member(upd: dict) -> None:
    mcm = upd.get("my_chat_member", {})
    chat = mcm.get("chat", {})
    new_status = (mcm.get("new_chat_member") or {}).get("status")
    if chat.get("type") in ("group", "supergroup") and new_status in ("member", "administrator"):
        group_welcome(chat["id"])

def handle_update(upd: dict) -> None:
    if "message" in upd:
        handle_message(upd["message"])
    elif "my_chat_member" in upd:
        handle_my_chat_member(upd)
    elif "callback_query" in upd:
        cq = upd["callback_query"]
        user = cq.get("from", {})
        uid = user.get("id", 0)
        if not rate_ok(uid):
            api("answerCallbackQuery", {"callback_query_id": cq["id"],
                                        "text": "⏳ یکم آروم‌تر فرمانده!", "show_alert": True})
            return
        data = cq.get("data", "menu")
        # Buttons sent in groups are bound to their owner: data@uid
        if "@" in data:
            data, _, owner = data.rpartition("@")
            if owner.isdigit() and int(owner) != uid:
                api("answerCallbackQuery", {
                    "callback_query_id": cq["id"],
                    "text": "⛔ این دکمه مال تو نیست فرمانده! خودت بنویس «منو» تا منوی خودت بیاد.",
                    "show_alert": True})
                return
        p = player(uid, user.get("first_name", "بازیکن"), user.get("username"))
        msg = cq.get("message", {})
        chat_type = (msg.get("chat") or {}).get("type", "private")
        in_group = chat_type in ("group", "supergroup")
        if data == "start_btn":
            api("answerCallbackQuery", {"callback_query_id": cq["id"]})
            if msg:
                start_flow(msg["chat"]["id"], p, msg["message_id"] if in_group else None, in_group)
            save()
            return
        if not p["commander"] and not data.startswith(("commander", "cmd_dyn")):
            api("answerCallbackQuery", {"callback_query_id": cq["id"]})
            if msg:
                start_flow(msg["chat"]["id"], p, msg["message_id"] if in_group else None, in_group)
            save()
            return
        PENDING_ALERT.pop(uid, None)
        try:
            text, markup = handle_action(p, data)
        except Exception:
            traceback.print_exc()
            text, markup = "⚠️ یک خطای داخلی رخ داد، دوباره تلاش کن فرمانده.", kb([BACK])
        alert = PENDING_ALERT.pop(uid, None)
        if alert:
            api("answerCallbackQuery", {"callback_query_id": cq["id"],
                                        "text": alert[:200], "show_alert": True})
        else:
            api("answerCallbackQuery", {"callback_query_id": cq["id"]})
        if msg:
            if in_group:
                markup = tag_markup(markup, uid)
            edit(msg["chat"]["id"], msg["message_id"], text, markup)
        save()

BOT_COMMANDS = [
    {"command": "start", "description": "شروع بازی امپراتوری فایتر 👑"},
    {"command": "menu", "description": "منوی اصلی بازی"},
    {"command": "balance", "description": "موجودی و منابع 💰"},
    {"command": "workers", "description": "کارگرها 👷"},
    {"command": "houses", "description": "مسکن: خانه و ویلا"},
    {"command": "daily", "description": "رویداد زنده روزانه"},
    {"command": "guide", "description": "راهنمای قدم‌به‌قدم و هدف بعدی"},
    {"command": "collect", "description": "جمع‌آوری منابع"},
    {"command": "city", "description": "شهر من 🏰"},
    {"command": "army", "description": "ارتش 🪖"},
    {"command": "war", "description": "حمله و جنگ ⚔️"},
    {"command": "market", "description": "بازار و حراج 🏪"},
    {"command": "leaderboard", "description": "لیدربورد 🏆"},
    {"command": "loan", "description": "وام و بانک 🏦"},
    {"command": "trade", "description": "ترید و بورس 📈"},
    {"command": "real", "description": "دنیای واقعی 🌍"},
    {"command": "shadow", "description": "تروریست و جاسوس 🌑"},
    {"command": "help", "description": "راهنمای دستورها 📖"},
]

def main() -> None:
    global BOT_ID, BOT_USERNAME
    # Startup must survive a transient network/proxy outage (e.g. right
    # after a VM restart): retry instead of crashing, so systemd never
    # gives up on the service and players are never left unanswered.
    while True:
        try:
            me = api("getMe").get("result", {})
            if not me.get("id"):
                raise RuntimeError("getMe returned no bot id")
            break
        except Exception as exc:
            print("startup getMe failed:", type(exc).__name__, flush=True)
            time.sleep(5)
    BOT_ID = me.get("id")
    BOT_USERNAME = me.get("username") or BOT_USERNAME
    print("bot:", BOT_USERNAME, flush=True)
    for params in ({"commands": BOT_COMMANDS},
                   {"commands": BOT_COMMANDS,
                    "scope": {"type": "all_group_chats"}}):
        try:
            api("setMyCommands", params)
        except Exception as exc:
            print("setMyCommands failed:", type(exc).__name__, flush=True)
    offset = STATE.get("offset", 0)
    while True:
        try:
            r = api("getUpdates", {"offset": offset, "timeout": 25,
                                   "allowed_updates": ["message", "callback_query",
                                                       "my_chat_member"]}, timeout=40)
            if r.get("ok"):
                for upd in r["result"]:
                    offset = upd["update_id"] + 1
                    STATE["offset"] = offset
                    try:
                        handle_update(upd)
                    except Exception:
                        traceback.print_exc()
                if r["result"]:
                    save()
            else:
                print("getUpdates error:", r.get("description"), flush=True)
                time.sleep(5)
        except Exception:
            traceback.print_exc()
            time.sleep(5)

if __name__ == "__main__":
    main()
