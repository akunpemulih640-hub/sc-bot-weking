import asyncio
import copy
import html
import io
import json
import logging
import os
import re
import time
import unicodedata
from datetime import datetime, timedelta

import httpx
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    Update,
)
from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)
from telegram.request import HTTPXRequest

# ==================== 1. ENV & LOGGING ====================


def load_dotenv_file(env_path: str = ".env") -> None:
    if not os.path.exists(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                s = line.strip()
                if not s or s.startswith("#") or "=" not in s:
                    continue
                k, v = s.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v
    except Exception as e:
        print(f"Gagal membaca {env_path}: {e}")


load_dotenv_file(".env")

ERROR_LOG_FILE = os.environ.get("ERROR_LOG_FILE", "bot_errors.log")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.FileHandler(ERROR_LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger("weking_thirdwave_bot")


def log_error(tag: str, exc: Exception) -> None:
    logger.error(f"[{tag}] {type(exc).__name__}: {exc}")


# ==================== 2. KONFIGURASI & FILE DB ====================


def parse_admin_ids(raw_val: str, fallback: list[int]) -> list[int]:
    if not raw_val:
        return fallback
    ids = []
    for part in re.split(r"[\s,;]+", raw_val.strip()):
        if part.isdigit():
            val = int(part)
            if val not in ids:
                ids.append(val)
    return ids if ids else fallback


BOT_TOKEN = os.environ.get("BOT_TOKEN", "9029195174:AAFmUR_bRFvcPmYFvHPzisUU1f0s4sCgj_c")
ADMINS = parse_admin_ids(os.environ.get("ADMINS", ""), [7584406374])
ENV_TW_BASE_URL = os.environ.get("TW_BASE_URL", "https://thirdwave.im").strip()
ENV_TW_API_KEY = os.environ.get("TW_API_KEY", "").strip()

USER_DATA_FILE = os.environ.get("USER_DATA_FILE", "users.json")
PAID_SMS_FILE = os.environ.get("PAID_SMS_FILE", "paid_sms.json")
STATS_FILE = os.environ.get("STATS_FILE", "user_stats.json")
BANNED_USERS_FILE = os.environ.get("BANNED_USERS_FILE", "banned_users.json")
ACTIVITY_LOGS_FILE = os.environ.get("ACTIVITY_LOGS_FILE", "activity_logs.json")
SETTINGS_FILE = os.environ.get("SETTINGS_FILE", "settings.json")
ACTIVE_NUMBERS_FILE = os.environ.get("ACTIVE_NUMBERS_FILE", "active_numbers.json")
MANUAL_STOCK_FILE = os.environ.get("MANUAL_STOCK_FILE", "manual_stock.json")
PREFIX_RULES_FILE = os.environ.get("PREFIX_RULES_FILE", "prefix_rules.json")
BLACKLIST_PREFIX_FILE = os.environ.get("BLACKLIST_PREFIX_FILE", "blacklist_prefixes.json")
SERVICES_FILE = os.environ.get("SERVICES_FILE", "custom_services.json")
STOCK_CHANNEL_MSGS_FILE = os.environ.get("STOCK_CHANNEL_MSGS_FILE", "stock_channel_messages.json")
OTP_GROUP_MSGS_FILE = os.environ.get("OTP_GROUP_MSGS_FILE", "otp_group_messages.json")
RECLAIM_HISTORY_FILE = os.environ.get("RECLAIM_HISTORY_FILE", "reclaim_history.json")
MENU_DESIGN_FILE = os.environ.get("MENU_DESIGN_FILE", "menu_design_data.json")

DEFAULT_SERVICES = ["WhatsApp", "Facebook", "Telegram", "SMS Service"]

USER_IDLE_EXPIRE_SECONDS = 15 * 60
LOW_STOCK_ALERT_COOLDOWN = 600.0
USER_FLOOD_WINDOW = 4.0
USER_FLOOD_MAX_EVENTS = 8
USER_FLOOD_WARN_COOLDOWN = 5.0
DAILY_RECAP_INTERVAL_SECONDS = 86400.0
DEFAULT_POLL_INTERVAL_SECONDS = 2.5
STOCK_SYNC_INTERVAL_SECONDS = 600.0
AUTO_RESTOCK_INTERVAL_SECONDS = 60.0

DEFAULT_FORCE_JOIN_TARGETS = [
    {
        "label": "WEKING CHANNEL",
        "chat_id": -1003922772014,
        "url": "https://t.me/wekingchennel",
    },
    {
        "label": "WEKING DISCUSI",
        "chat_id": -1004457463066,
        "url": "https://t.me/wekingxdiscusi",
    },
    {
        "label": "WEKING OTP",
        "chat_id": -1004430742483,
        "url": "https://t.me/otpweking",
    },
]

DEFAULT_TEXT_TEMPLATES = {
    "stock_header_text": "",
    "number_selected_text": (
        "🟢 <b>{service} Number Selected Successfully!</b>\n\n"
        "🌐 <b>Country:</b> {country}\n\n"
        "🔔 <b>Waiting For OTP...</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "{numbers}"
    ),
    "otp_user_text": (
        "✅ <b>OTP BERHASIL DITERIMA!</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "📞 <b>Nomor:</b> <code>+{number}</code>\n"
        "🔑 <b>OTP:</b> <code>{otp}</code>\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "💬 <b>Pesan SMS:</b>\n<code>{sms}</code>\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━"
    ),
    "otp_group_text": (
        "🚀 <b>OTP LIVE MASUK</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "⚙️ <b>Layanan:</b> <code>{service}</code>\n"
        "📞 <b>Ponsel:</b> <code>{number}</code>\n"
        "🌐 <b>Negara:</b> {country}\n"
        "🔑 <b>Kode OTP:</b> <code>{otp}</code>\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "💬 <b>SMS:</b>\n<code>{sms}</code>"
    ),
    "session_expired_text": (
        "⏳ Session Expired\n\n"
        "Your session for {service} has ended.\n"
        "Please request a new number."
    ),
}

TEXT_LABELS = {
    "stock_header_text": "Header Stok",
    "number_selected_text": "Teks Pilih No",
    "otp_user_text": "Teks OTP User",
    "otp_group_text": "Teks OTP Grup",
    "session_expired_text": "Session Expired",
}

DEFAULT_FEATURES = {
    "btn_change_number": True,
    "btn_change_country": True,
    "btn_otp_group": True,
    "btn_back_main": True,
}

FEATURE_LABELS = {
    "btn_change_number": "Tombol Change Number",
    "btn_change_country": "Tombol Change Country",
    "btn_otp_group": "Tombol Otp Group",
    "btn_back_main": "Tombol Back to Main",
}

# Warna tombol satuan: "danger" (Merah), "primary" (Biru), "success" (Hijau), "default" (Gelap/Polos)
BUTTON_COLOR_CHOICES = {
    "danger": ("🔴 Merah", "danger"),
    "primary": ("🔵 Biru", "primary"),
    "success": ("🟢 Hijau", "success"),
    "default": ("⚫ Gelap", None),
}

# Daftar lengkap semua tombol agar bisa diatur warnanya satu per satu
ALL_BUTTON_DEFINITIONS: list[tuple[str, str, str]] = [
    # Menu Utama User & Admin
    ("btn_ambil_nomor", "AMBIL NOMOR", "danger"),
    ("btn_trafik", "TRAFIK", "primary"),
    ("btn_leaderboard", "LEADERBOARD", "primary"),
    ("btn_referral", "REFERRAL", "success"),
    ("btn_bantuan", "BANTUAN", "primary"),
    ("btn_panel_admin", "PANEL ADMIN", "primary"),
    ("btn_kembali_utama", "BACK TO MAIN (REPLY)", "default"),
    ("btn_batal", "BATAL", "danger"),
    # Tombol Pilih Layanan & Negara
    ("btn_pilih_layanan", "TOMBOL LAYANAN (WA/FB/TG/DLL)", "primary"),
    ("btn_pilih_negara", "TOMBOL NEGARA / REGION", "primary"),
    ("btn_kembali_layanan", "BACK TO SERVICES", "danger"),
    ("btn_back_country_list", "BACK (LIST NEGARA)", "danger"),
    # Tombol Setelah Nomor Terpilih
    ("btn_change_number", "Change Number", "danger"),
    ("btn_change_country", "Change Country", "primary"),
    ("btn_otp_group", "Otp Group", "success"),
    ("btn_back_main", "Back to Main", "danger"),
    # Panel Admin Utama
    ("adm_sistem", "ADMIN: SISTEM", "primary"),
    ("adm_menu_design", "ADMIN: MENU DESIGN", "primary"),
    ("adm_warna_tombol", "ADMIN: WARNA TOMBOL", "success"),
    ("adm_tema_teks", "ADMIN: TEMA & TEKS", "primary"),
    ("adm_user_banned", "ADMIN: USER & BANNED", "primary"),
    ("adm_broadcast", "ADMIN: BROADCAST", "primary"),
    ("adm_nomor_aktif", "ADMIN: NOMOR AKTIF", "primary"),
    ("adm_cek_api", "ADMIN: CEK & PING API TW", "primary"),
    ("adm_atur_api", "ADMIN: ATUR API KEY TW", "primary"),
    ("adm_sinkron_stok", "ADMIN: SINKRON & BERSIHKAN STOK", "primary"),
    ("adm_hit_rate", "ADMIN: HIT RATE", "primary"),
    ("adm_statistik", "ADMIN: STATISTIK & REKAP", "primary"),
    ("adm_export_stok", "ADMIN: EXPORT STOK", "primary"),
    ("adm_backup_log", "ADMIN: BACKUP & LOG", "primary"),
    ("adm_tambah_layanan", "ADMIN: TAMBAH LAYANAN", "success"),
    ("adm_hapus_layanan", "ADMIN: HAPUS LAYANAN", "danger"),
    ("adm_tambah_stok", "ADMIN: TAMBAH STOK", "danger"),
    ("adm_cek_stok", "ADMIN: CEK STOK", "primary"),
    ("adm_hapus_nomor", "ADMIN: HAPUS NOMOR", "danger"),
    ("adm_hapus_region", "ADMIN: HAPUS REGION", "danger"),
    # Sub-menu SISTEM
    ("sys_base_url", "SYS: BASE URL TW", "primary"),
    ("sys_sender_id", "SYS: SENDER ID", "primary"),
    ("sys_range_name", "SYS: RENTANG (RANGE)", "primary"),
    ("sys_channel_otp", "SYS: CHANNEL OTP", "primary"),
    ("sys_channel_stok", "SYS: CHANNEL STOK", "primary"),
    ("sys_link_otp", "SYS: LINK OTP GROUP", "primary"),
    ("sys_limit_harian", "SYS: LIMIT HARIAN", "primary"),
    ("sys_jumlah_ambil", "SYS: JUMLAH AMBIL", "primary"),
    ("sys_stok_rendah", "SYS: BATAS STOK RENDAH", "primary"),
    ("sys_kadaluarsa_stok", "SYS: KADALUARSA STOK", "primary"),
    ("sys_blacklist_prefix", "SYS: BLACKLIST PREFIX", "danger"),
    ("sys_cooldown", "SYS: COOLDOWN", "primary"),
    ("sys_maintenance", "SYS: TOGGLE MAINTENANCE", "danger"),
    ("sys_auto_expire", "SYS: AUTO-EXPIRE STOK", "primary"),
    ("sys_auto_restock", "SYS: AUTO-RESTOCK TW", "success"),
    # Sub-menu NOMOR AKTIF, USER, BROADCAST & BACKUP
    ("act_lihat", "AKTIF: LIHAT AKTIF", "primary"),
    ("act_lepas", "AKTIF: LEPAS NOMOR", "danger"),
    ("act_auto_tarik", "AKTIF: AUTO-TARIK 15M", "primary"),
    ("act_riwayat", "AKTIF: RIWAYAT TARIK", "primary"),
    ("act_bersihkan", "AKTIF: BERSIHKAN AKTIF", "danger"),
    ("usr_kirim_pesan", "USER: KIRIM PESAN", "primary"),
    ("usr_cari_uname", "USER: CARI USERNAME", "primary"),
    ("usr_daftar_user", "USER: DAFTAR USER", "primary"),
    ("usr_ban", "USER: BANNED USER", "danger"),
    ("usr_unban", "USER: UNBANNED USER", "success"),
    ("usr_daftar_ban", "USER: DAFTAR BANNED", "danger"),
    ("bc_semua", "BCAST: B-CAST SEMUA", "primary"),
    ("bc_aktif", "BCAST: B-CAST AKTIF", "primary"),
    ("bc_welcome", "BCAST: PESAN WELCOME", "primary"),
    ("bc_support", "BCAST: USERNAME SUPPORT", "primary"),
    ("bkp_json", "BACKUP: BACKUP JSON", "primary"),
    ("bkp_log", "BACKUP: LOG ERROR", "danger"),
    ("adm_kembali", "ADMIN: KEMBALI KE ADMIN", "default"),
]

DEFAULT_INDIVIDUAL_BUTTON_COLORS = {k: default_c for k, _, default_c in ALL_BUTTON_DEFINITIONS}
INDIVIDUAL_BUTTON_LABELS = {k: label for k, label, _ in ALL_BUTTON_DEFINITIONS}

DEFAULT_SETTINGS = {
    "tw_base_url": ENV_TW_BASE_URL or "https://thirdwave.im",
    "tw_api_key": ENV_TW_API_KEY,
    "tw_sender_id": "",
    "tw_range_name": "",
    "otp_group_id": "-1004430742483",
    "stock_channel_id": "",
    "stock_theme": "default",
    "button_colors": dict(DEFAULT_INDIVIDUAL_BUTTON_COLORS),
    "features": dict(DEFAULT_FEATURES),
    "welcome_message": (
        " 💳  WEKING I BOT  👑\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "WhatsApp, Telegram, & Facebook di sini!\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━"
    ),
    "otp_group_url": "https://t.me/otpweking",
    "channel_url": "https://t.me/wekingchennel",
    "support_username": "admin",
    "maintenance_mode": False,
    "auto_reclaim_enabled": True,
    "auto_expire_stock_enabled": True,
    "auto_restock_tw_enabled": True,
    "stock_expiry_hours": 24,
    "low_stock_threshold": 10,
    "daily_request_limit": 10,
    "cooldown_time": 3.0,
    "numbers_per_request": 5,
    "force_join_enabled": True,
    "force_join_targets": DEFAULT_FORCE_JOIN_TARGETS,
    **DEFAULT_TEXT_TEMPLATES,
}

STOCK_THEMES = {
    "default": {
        "name": "Biru Klasik",
        "accent": "🔹",
        "region_icon": "🌍",
        "count_icon": "📊",
        "header": "<b>📢 UPDATE STOK NOMOR</b>",
    },
    "emerald": {
        "name": "Hijau Emerald",
        "accent": "🟢",
        "region_icon": "🏳️",
        "count_icon": "📈",
        "header": "<b>🟢 STOK BARU TERSEDIA</b>",
    },
    "crimson": {
        "name": "Merah Menyala",
        "accent": "🔴",
        "region_icon": "📍",
        "count_icon": "🔢",
        "header": "<b>🔴 ALERT STOK MASUK</b>",
    },
    "gold": {
        "name": "Emas VIP",
        "accent": "🟡",
        "region_icon": "🌐",
        "count_icon": "💎",
        "header": "<b>👑 VIP STOCK UPDATE</b>",
    },
}

# ==================== 2B. MENU DESIGN & PREMIUM EMOJI ====================

PEM = {
    "ok": '<tg-emoji emoji-id="5352694861990501856">✅</tg-emoji>',
    "no": '<tg-emoji emoji-id="6267000941547885720">❌</tg-emoji>',
    "warn": '<tg-emoji emoji-id="5336944168944047463">⚠️</tg-emoji>',
    "admin": '<tg-emoji emoji-id="5353032893096567467">📊</tg-emoji>',
    "user": '<tg-emoji emoji-id="5352861489541714456">👤</tg-emoji>',
    "file": '<tg-emoji emoji-id="5352721946054268944">📁</tg-emoji>',
    "rocket": '<tg-emoji emoji-id="5352597830089347330">🚀</tg-emoji>',
    "graph": '<tg-emoji emoji-id="5352877703043258544">📊</tg-emoji>',
    "money": '<tg-emoji emoji-id="5348469219761626211">💸</tg-emoji>',
    "gift": '<tg-emoji emoji-id="5420396762189831222">🎁</tg-emoji>',
    "msg": '<tg-emoji emoji-id="5337302974806922068">💬</tg-emoji>',
    "gear": '<tg-emoji emoji-id="5420155432272438703">⚙️</tg-emoji>',
    "link": '<tg-emoji emoji-id="5420517437885943844">🔗</tg-emoji>',
    "trash": '<tg-emoji emoji-id="5422557736330106570">🗑</tg-emoji>',
    "upload": '<tg-emoji emoji-id="5353001161878182134">📤</tg-emoji>',
    "world": '<tg-emoji emoji-id="5336972142066047577">🌐</tg-emoji>',
    "lock": '<tg-emoji emoji-id="5353022963132174959">🔐</tg-emoji>',
    "phone": '<tg-emoji emoji-id="4969841369850840381">📱</tg-emoji>',
    "num": '<tg-emoji emoji-id="5352862640592949843">🔢</tg-emoji>',
    "pin": '<tg-emoji emoji-id="5352922460897452503">📍</tg-emoji>',
    "star": '<tg-emoji emoji-id="5352552689983067014">✨</tg-emoji>',
    "hi": '<tg-emoji emoji-id="5353027129250453493">👋</tg-emoji>',
}

GLOBAL_BODY_EMOJIS = {
    "➖": "5870818207383686839", "🚫": "5334807341109908955", "😒": "5334763399299506604",
    "🖥": "5334880948259427772", "🌐": "5334590977837403844", "🌟": "5337102391244263212",
    "🕓": "5336983442125001376", "⌛": "4958503072801228000", "💬": "5337302974806922068",
    "🔐": "5337255927735163754", "🍏": "5337132498965010628", "❔": "5336850036145823599",
    "⚠️": "5336944168944047463", "🔥": "5337267511261960341", "💸": "5348469219761626211",
    "📊": "5353032893096567467", "🔢": "5352862640592949843", "👤": "5352861489541714456",
    "📁": "5352721946054268944", "🚀": "5352597830089347330", "💎": "5352838545826420397",
    "📍": "5352922460897452503", "👋": "5353027129250453493", "✅": "5352694861990501856",
    "✨": "5352552689983067014", "📤": "5353001161878182134", "📅": "5352585194295564660",
    "✏️": "5395444784611480792", "📱": "5337132498965010628", "🔗": "5420517437885943844",
    "❌": "5420130255174145507", "⚙️": "5420155432272438703", "🫂": "5420145051336485498",
    "➕": "5420323438508155202", "🗑": "5422557736330106570", "🎁": "5420396762189831222",
    "💳": "5190899075968441286", "📝": "5192739271886282680", "🛡": "5190447043545438788",
    "🤝": "5192805934073685937", "💰": "5190576863226933563", "👀": "5190645917711114179",
    "🟢": "5192812028632274956", "🧪": "5190781475468915802", "🎨": "5190751148704833975",
    "📂": "5257969839313526622", "🌍": "5780471598922337683", "📌": "5318986077455795572",
    "📢": "5789428375261023681", "📈": "5352877703043258544", "🔔": "5352980533150259581",
}

MENU_DESIGN_LABELS = {
    "start": "Menu /start",
    "get_number": "Menu GET NUMBER",
    "select_country": "Menu Select Country",
    "search_number": "Menu Search Number",
    "traffic": "Menu TRAFFIC",
    "refer": "Menu Refer",
    "withdrawal": "Menu WITHDRAWAL",
    "support": "Menu SUPPORT",
}

DEFAULT_CUSTOM_MESSAGES = {
    "start": {
        "text": (
            f" 💳  WEKING I BOT  👑\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"{PEM['hi']} WhatsApp, Telegram, & Facebook di sini!\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━"
        ),
        "buttons": [],
    },
    "get_number": {
        "text": f"{PEM['pin']} Select a service:",
        "buttons": [],
    },
    "select_country": {
        "text": "📌 Select a country for {service}:",
        "buttons": [],
    },
    "search_number": {
        "text": f"{PEM['num']} <b>Search Number</b>\n\nEnter 3 to 9 digits to search for a number:",
        "buttons": [],
    },
    "traffic": {
        "text": (
            f"{PEM['graph']} <b>Traffic Overview</b>\n\n"
            f"{PEM['ok']} Available: <b>{{avail}}</b>\n"
            f"{PEM['rocket']} Assigned: <b>{{assigned}}</b>"
        ),
        "buttons": [],
    },
    "refer": {
        "text": (
            "➖➖➖➖➖➖➖\n"
            f"« {PEM['gift']} REFER & EARN »\n"
            "➖➖➖➖➖➖➖\n"
            f"{PEM['link']} YOUR LINK:\n<code>{{ref_link}}</code>\n"
            "➖➖➖➖➖➖➖\n"
            f"{PEM['user']} TOTAL REFERS: <b>{{total_ref}}</b>\n"
            "➖➖➖➖➖➖➖\n"
            f"{PEM['money']} PER REFER: <b>{{ref_reward}}</b>\n"
            "➖➖➖➖➖➖➖"
        ),
        "buttons": [],
    },
    "withdrawal": {
        "text": (
            "➖➖➖➖➖➖➖\n"
            "《 😒 WITHDRAWAL 》\n"
            "➖➖➖➖➖➖➖\n"
            "👋 Total Otp: {total_otp}\n"
            "➖➖➖➖➖➖➖\n"
            "🫂 Total Reffer :{total_ref}\n"
            "➖➖➖➖➖➖➖\n"
            "📅 BALANCE: {bal}\n"
            "➖➖➖➖➖➖➖\n"
            "🔐 MINIMUM: {min_w}\n"
            "➖➖➖➖➖➖➖\n"
            "SELECT METHOD:"
        ),
        "buttons": [],
    },
    "support": {
        "text": f"{PEM['msg']} Contact us for any help:",
        "buttons": [],
    },
}


def load_menu_design_data() -> dict:
    data = load_json(MENU_DESIGN_FILE, {})
    if not isinstance(data, dict):
        data = {}
    if not isinstance(data.get("custom_messages"), dict):
        data["custom_messages"] = copy.deepcopy(DEFAULT_CUSTOM_MESSAGES)
    else:
        for k, v in DEFAULT_CUSTOM_MESSAGES.items():
            if k not in data["custom_messages"] or not isinstance(data["custom_messages"][k], dict):
                data["custom_messages"][k] = copy.deepcopy(v)
            else:
                data["custom_messages"][k].setdefault("text", v["text"])
                data["custom_messages"][k].setdefault("buttons", copy.deepcopy(v["buttons"]))
    if not isinstance(data.get("body_emojis"), dict):
        data["body_emojis"] = dict(GLOBAL_BODY_EMOJIS)
    return data


def save_menu_design_data(data: dict) -> None:
    save_json(MENU_DESIGN_FILE, data)


def render_body_text(text: str, body_emojis: dict | None = None) -> str:
    if not text:
        return ""
    emoji_map = body_emojis if body_emojis is not None else GLOBAL_BODY_EMOJIS
    parts = re.split(r"(<tg-emoji.*?</tg-emoji>)", str(text))
    for i in range(len(parts)):
        if not parts[i].startswith("<tg-emoji"):
            for normal_emj, prem_id in emoji_map.items():
                if normal_emj in parts[i]:
                    parts[i] = parts[i].replace(
                        normal_emj, f'<tg-emoji emoji-id="{prem_id}">{normal_emj}</tg-emoji>'
                    )
    return "".join(parts)


def extract_premium_html_from_message(msg) -> str:
    if msg is None:
        return ""
    text = getattr(msg, "text", None) or getattr(msg, "caption", None) or ""
    entities = getattr(msg, "entities", None) or getattr(msg, "caption_entities", None) or []
    if not entities:
        return text
    try:
        b_text = text.encode("utf-16-le")
        c_entities = [e for e in entities if getattr(e, "type", None) == "custom_emoji" and getattr(e, "custom_emoji_id", None)]
        c_entities.sort(key=lambda x: x.offset, reverse=True)
        for ent in c_entities:
            offset = ent.offset * 2
            length = ent.length * 2
            eid = ent.custom_emoji_id
            emoji_char = b_text[offset : offset + length].decode("utf-16-le")
            html_tag = f'<tg-emoji emoji-id="{eid}">{emoji_char}</tg-emoji>'
            replacement = html_tag.encode("utf-16-le")
            b_text = b_text[:offset] + replacement + b_text[offset + length :]
        return b_text.decode("utf-16-le")
    except Exception:
        return text


def has_custom_menu_override(menu_key: str, data: dict | None = None) -> bool:
    d = data if data is not None else load_menu_design_data()
    cfg = d.get("custom_messages", {}).get(menu_key, {})
    default_cfg = DEFAULT_CUSTOM_MESSAGES.get(menu_key, {})
    cur_text = str(cfg.get("text") or "")
    def_text = str(default_cfg.get("text") or "")
    cur_btns = cfg.get("buttons") or []
    return (cur_text != def_text) or bool(cur_btns)


def build_custom_inline_keyboard(menu_key: str, data: dict | None = None) -> InlineKeyboardMarkup | None:
    d = data if data is not None else load_menu_design_data()
    btns = d.get("custom_messages", {}).get(menu_key, {}).get("buttons", [])
    if not isinstance(btns, list) or not btns:
        return None
    rows: list[list[InlineKeyboardButton]] = []
    for row in btns:
        if not isinstance(row, list):
            continue
        kb_row: list[InlineKeyboardButton] = []
        for b in row:
            if not isinstance(b, dict):
                continue
            label = str(b.get("text") or "").strip()
            if not label:
                continue
            target = str(b.get("url") or b.get("callback_data") or "").strip()
            raw_style = str(b.get("style") or "").strip()
            api_style = raw_style if raw_style in ("danger", "primary", "success") else None
            if target.startswith(("http://", "https://")):
                kb_row.append(rbtn(label, style=api_style, url=target))
            elif target:
                kb_row.append(rbtn(label, style=api_style, callback_data=target))
        if kb_row:
            rows.append(kb_row)
    return InlineKeyboardMarkup(rows) if rows else None


def render_menu_design_text(menu_key: str, placeholders: dict | None = None, data: dict | None = None) -> str:
    d = data if data is not None else load_menu_design_data()
    cfg = d.get("custom_messages", {}).get(menu_key, DEFAULT_CUSTOM_MESSAGES.get(menu_key, {"text": ""}))
    raw_txt = str(cfg.get("text") or "")
    if placeholders:
        for k, v in placeholders.items():
            raw_txt = raw_txt.replace(f"{{{k}}}", str(v))
    return render_body_text(raw_txt, d.get("body_emojis"))


def menu_design_list_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [rbtn("✏️ Edit /start", style="primary", callback_data="md_edit_start"), rbtn("🎨 Warna Tombol", style="success", callback_data="open_btn_color_picker_0")],
        [rbtn("📱 GET NUMBER", style="primary", callback_data="md_edit_get_number"), rbtn("👀 Search No", style="primary", callback_data="md_edit_search_number")],
        [rbtn("🌐 Select Country", style="primary", callback_data="md_edit_select_country"), rbtn("📊 TRAFFIC", style="primary", callback_data="md_edit_traffic")],
        [rbtn("🎁 Refer", style="success", callback_data="md_edit_refer"), rbtn("📅 WITHDRAWAL", style="primary", callback_data="md_edit_withdrawal")],
        [rbtn("🫂 SUPPORT", style="primary", callback_data="md_edit_support"), rbtn("🟢 Reset Default", style="danger", callback_data="md_reset_defaults")],
    ])


def menu_edit_options_keyboard(menu_key: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [rbtn("✏️ Edit Teks", style="success", callback_data=f"md_text_{menu_key}"), rbtn("⚙️ Edit Tombol", style="primary", callback_data=f"md_btns_{menu_key}")],
        [rbtn("❌ Kembali", style="danger", callback_data="menu_design_list")],
    ])


def menu_buttons_list_keyboard(menu_key: str, data: dict) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    btns = data.get("custom_messages", {}).get(menu_key, {}).get("buttons", [])
    if isinstance(btns, list):
        for idx, row in enumerate(btns):
            label = ", ".join(str(b.get("text", "")) for b in row if isinstance(b, dict)) if isinstance(row, list) else str(row)
            rows.append([
                rbtn(f"🎨 Warna: {label}", style="primary", callback_data=f"md_btncolor_{menu_key}_{idx}"),
                rbtn("❌ Hapus", style="danger", callback_data=f"md_delrow_{menu_key}_{idx}"),
            ])
    rows.append([rbtn("➕ Tambah Tombol", style="success", callback_data=f"md_addbtn_{menu_key}")])
    rows.append([rbtn("⬅️ Kembali", style="danger", callback_data=f"md_edit_{menu_key}")])
    return InlineKeyboardMarkup(rows)


def individual_button_color_keyboard(settings: dict, page: int = 0) -> InlineKeyboardMarkup:
    b_colors = settings.get("button_colors") if isinstance(settings.get("button_colors"), dict) else {}
    per_page = 12
    total_pages = max(1, (len(ALL_BUTTON_DEFINITIONS) + per_page - 1) // per_page)
    page = max(0, min(page, total_pages - 1))
    start_idx = page * per_page
    chunk = ALL_BUTTON_DEFINITIONS[start_idx : start_idx + per_page]

    badge_map = {"danger": "🔴", "primary": "🔵", "success": "🟢", "default": "⚫"}
    rows: list[list[InlineKeyboardButton]] = []
    pair: list[InlineKeyboardButton] = []

    for b_key, b_label, def_style in chunk:
        cur_style = str(b_colors.get(b_key) or def_style or "primary")
        badge = badge_map.get(cur_style, "🔵")
        short_lbl = b_label if len(b_label) <= 18 else f"{b_label[:16]}.."
        pair.append(rbtn(f"{badge} {short_lbl}", style="primary", callback_data=f"pick_btn_{b_key}_{page}"))
        if len(pair) == 2:
            rows.append(pair)
            pair = []
    if pair:
        rows.append(pair)

    nav_row: list[InlineKeyboardButton] = []
    if page > 0:
        nav_row.append(rbtn("⬅️ Prev", style="primary", callback_data=f"btn_clr_page_{page - 1}"))
    nav_row.append(rbtn(f"Hal {page + 1}/{total_pages}", style="default", callback_data=f"btn_clr_page_{page}"))
    if page < total_pages - 1:
        nav_row.append(rbtn("Next ➡️", style="primary", callback_data=f"btn_clr_page_{page + 1}"))
    rows.append(nav_row)

    rows.append([rbtn("♻️ Reset Semua Warna Tombol", style="danger", callback_data=f"reset_btn_colors_{page}")])
    return InlineKeyboardMarkup(rows)


def color_choice_keyboard(target_callback_prefix: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            rbtn("🔴 Merah", style="danger", callback_data=f"{target_callback_prefix}_danger"),
            rbtn("🔵 Biru", style="primary", callback_data=f"{target_callback_prefix}_primary"),
        ],
        [
            rbtn("🟢 Hijau", style="success", callback_data=f"{target_callback_prefix}_success"),
            rbtn("⚫ Gelap", style="default", callback_data=f"{target_callback_prefix}_default"),
        ],
    ])


TW_AUTH_NOTIFIED = False
TW_RATE_LIMITED_UNTIL: float = 0.0
USER_LAST_REQUEST_TIME: dict[int, float] = {}
USER_LAST_CALLBACK_TIME: dict[int, float] = {}
USER_LAST_ACTIVITY_TIME: dict[int, float] = {}
USER_TRACKED_MSGS: dict[int, list[int]] = {}
LOW_STOCK_LAST_ALERT: dict[str, float] = {}
USER_EVENT_TIMESTAMPS: dict[int, list[float]] = {}
USER_FLOOD_LAST_WARN: dict[int, float] = {}
LAST_AUTO_DAILY_RECAP_TS: float = time.time()


def load_json(filepath: str, default_val):
    if not os.path.exists(filepath):
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(default_val, f, indent=2)
        return json.loads(json.dumps(default_val))
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        log_error(f"load_json:{filepath}", e)
        return json.loads(json.dumps(default_val))


def save_json(filepath: str, data) -> None:
    try:
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception as e:
        log_error(f"save_json:{filepath}", e)


def load_settings() -> dict:
    data = load_json(SETTINGS_FILE, DEFAULT_SETTINGS)
    if not isinstance(data, dict):
        data = json.loads(json.dumps(DEFAULT_SETTINGS))
    updated = False
    for k, v in DEFAULT_SETTINGS.items():
        if k not in data:
            data[k] = json.loads(json.dumps(v))
            updated = True
    if not isinstance(data.get("features"), dict):
        data["features"] = dict(DEFAULT_FEATURES)
        updated = True
    else:
        for fk, fv in DEFAULT_FEATURES.items():
            if fk not in data["features"]:
                data["features"][fk] = fv
                updated = True
    if not isinstance(data.get("button_colors"), dict):
        data["button_colors"] = dict(DEFAULT_INDIVIDUAL_BUTTON_COLORS)
        updated = True
    else:
        for bk, bv in DEFAULT_INDIVIDUAL_BUTTON_COLORS.items():
            if bk not in data["button_colors"]:
                data["button_colors"][bk] = bv
                updated = True
    if updated:
        save_settings(data)
    return data


def save_settings(settings: dict) -> None:
    save_json(SETTINGS_FILE, settings)


def get_btn_style(settings: dict, btn_key: str) -> str | None:
    b_colors = settings.get("button_colors") if isinstance(settings, dict) else {}
    raw_val = b_colors.get(btn_key) if isinstance(b_colors, dict) else None
    chosen = str(raw_val or DEFAULT_INDIVIDUAL_BUTTON_COLORS.get(btn_key, "primary"))
    if chosen in ("danger", "primary", "success"):
        return chosen
    return None


def is_feature_on(settings: dict, feat_key: str) -> bool:
    feats = settings.get("features") if isinstance(settings, dict) else {}
    if not isinstance(feats, dict):
        return DEFAULT_FEATURES.get(feat_key, True)
    return bool(feats.get(feat_key, DEFAULT_FEATURES.get(feat_key, True)))


def get_tw_base_url(settings: dict | None = None) -> str:
    cfg = settings if isinstance(settings, dict) else load_settings()
    raw = str(cfg.get("tw_base_url") or ENV_TW_BASE_URL or "https://thirdwave.im").strip()
    return (raw or "https://thirdwave.im").rstrip("/")


def get_tw_api_key(settings: dict | None = None) -> str:
    cfg = settings if isinstance(settings, dict) else load_settings()
    return str(cfg.get("tw_api_key") or ENV_TW_API_KEY or "").strip()


def mask_token(token: str) -> str:
    t = (token or "").strip()
    if not t:
        return "Belum diatur"
    if len(t) <= 10:
        return "*" * len(t)
    return f"{t[:6]}...{t[-4:]}"


def build_tw_headers(base_url: str) -> dict[str, str]:
    return {
        "Accept": "application/json",
        "User-Agent": "WekingThirdWaveBot/1.0",
        "Referer": f"{base_url}/",
    }


def build_tw_client(
    timeout: float,
    headers: dict[str, str],
    follow_redirects: bool = True,
) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=timeout,
        verify=True,
        headers=headers,
        follow_redirects=follow_redirects,
    )


def get_batch_size(settings: dict | None = None) -> int:
    cfg = settings if isinstance(settings, dict) else load_settings()
    try:
        return max(1, int(cfg.get("numbers_per_request", 5)))
    except Exception:
        return 5


def get_low_stock_threshold(settings: dict | None = None) -> int:
    cfg = settings if isinstance(settings, dict) else load_settings()
    try:
        return max(0, int(cfg.get("low_stock_threshold", 10)))
    except Exception:
        return 10


def get_stock_expiry_hours(settings: dict | None = None) -> int:
    cfg = settings if isinstance(settings, dict) else load_settings()
    try:
        return max(0, int(cfg.get("stock_expiry_hours", 24)))
    except Exception:
        return 24


def load_services_list() -> list[str]:
    raw = load_json(SERVICES_FILE, DEFAULT_SERVICES)
    services: list[str] = []
    seen_lower: set[str] = set()

    def push_svc(val: str):
        cleaned = re.sub(r"\s+", " ", str(val or "").strip())
        if not cleaned or len(cleaned) > 32:
            return
        low = cleaned.lower()
        if low in ("whatsapp", "wa", "w"):
            cleaned = "WhatsApp"
            low = "whatsapp"
        elif low in ("facebook", "fb", "meta", "f"):
            cleaned = "Facebook"
            low = "facebook"
        elif low in ("telegram", "tg", "t"):
            cleaned = "Telegram"
            low = "telegram"
        elif low in ("sms service", "sms", "umum", "sms umum", "other", "multi"):
            cleaned = "SMS Service"
            low = "sms service"
        else:
            cleaned = cleaned.title()
            low = cleaned.lower()

        if low not in seen_lower:
            seen_lower.add(low)
            services.append(cleaned)

    for d_svc in DEFAULT_SERVICES:
        push_svc(d_svc)
    if isinstance(raw, list):
        for item in raw:
            push_svc(str(item))

    if not services:
        services = list(DEFAULT_SERVICES)
    return services


def save_services_list(services: list[str]) -> list[str]:
    cleaned_list: list[str] = []
    seen_lower: set[str] = set()
    for d_svc in DEFAULT_SERVICES:
        seen_lower.add(d_svc.lower())
        cleaned_list.append(d_svc)
    for item in services:
        cleaned = re.sub(r"\s+", " ", str(item or "").strip())
        if not cleaned or len(cleaned) > 32:
            continue
        low = cleaned.lower()
        if low in ("whatsapp", "wa", "w"):
            cleaned = "WhatsApp"
        elif low in ("facebook", "fb", "meta", "f"):
            cleaned = "Facebook"
        elif low in ("telegram", "tg", "t"):
            cleaned = "Telegram"
        elif low in ("sms service", "sms", "umum", "sms umum", "other", "multi"):
            cleaned = "SMS Service"
        else:
            cleaned = cleaned.title()
        if cleaned.lower() not in seen_lower:
            seen_lower.add(cleaned.lower())
            cleaned_list.append(cleaned)
    save_json(SERVICES_FILE, cleaned_list)
    return cleaned_list


def add_custom_service(raw_name: str) -> tuple[bool, str, str]:
    cleaned = re.sub(r"\s+", " ", str(raw_name or "").strip())
    if not cleaned or len(cleaned) < 2 or len(cleaned) > 32:
        return False, "", "Nama layanan harus 2–32 karakter."
    low = cleaned.lower()
    if low in ("whatsapp", "wa", "w"):
        return False, "WhatsApp", "Layanan WhatsApp sudah tersedia."
    if low in ("facebook", "fb", "meta", "f"):
        return False, "Facebook", "Layanan Facebook sudah tersedia."
    if low in ("telegram", "tg", "t"):
        return False, "Telegram", "Layanan Telegram sudah tersedia."
    if low in ("sms service", "sms", "umum", "sms umum", "other", "multi"):
        return False, "SMS Service", "Layanan SMS Service sudah tersedia."

    formatted = cleaned.title()
    services = load_services_list()
    if any(s.lower() == formatted.lower() for s in services):
        return False, formatted, f"Layanan <b>{html.escape(formatted)}</b> sudah ada."

    services.append(formatted)
    save_services_list(services)
    return True, formatted, f"Layanan <b>{html.escape(formatted)}</b> berhasil ditambahkan."


def delete_custom_service(target_service: str, delete_stock: bool = False) -> dict:
    svc_norm = normalize_service_name(target_service)
    if svc_norm in DEFAULT_SERVICES:
        return {"ok": False, "reason": "Layanan bawaan utama tidak dapat dihapus.", "moved_stock": 0, "deleted_stock": 0}

    services = load_services_list()
    new_services = [s for s in services if s.lower() != svc_norm.lower()]
    save_services_list(new_services)

    stock = load_json(MANUAL_STOCK_FILE, [])
    moved_stock = 0
    deleted_stock = 0
    if isinstance(stock, list):
        kept_stock = []
        for item in stock:
            if not isinstance(item, dict):
                continue
            item_svc = normalize_service_name(item.get("service", "SMS Service"))
            if item_svc.lower() == svc_norm.lower():
                if delete_stock:
                    deleted_stock += 1
                else:
                    item["service"] = "SMS Service"
                    kept_stock.append(item)
                    moved_stock += 1
            else:
                kept_stock.append(item)
        if moved_stock > 0 or deleted_stock > 0:
            save_json(MANUAL_STOCK_FILE, kept_stock)

    rules = load_prefix_rules()
    if rules:
        changed_rules = False
        for p, r_svc in list(rules.items()):
            if normalize_service_name(r_svc).lower() == svc_norm.lower():
                rules[p] = "SMS Service"
                changed_rules = True
        if changed_rules:
            save_json(PREFIX_RULES_FILE, rules)

    return {
        "ok": True,
        "service": svc_norm,
        "moved_stock": moved_stock,
        "deleted_stock": deleted_stock,
    }


def normalize_service_name(raw_service: str | None) -> str:
    s = str(raw_service or "").strip().lower()
    if s in ("whatsapp", "wa", "w"):
        return "WhatsApp"
    if s in ("facebook", "fb", "meta", "f"):
        return "Facebook"
    if s in ("telegram", "tg", "t"):
        return "Telegram"
    if s in ("sms service", "sms", "umum", "sms umum", "other", "multi"):
        return "SMS Service"
    for svc in load_services_list():
        if svc.lower() == s:
            return svc
    return str(raw_service or "WhatsApp").strip().title() or "WhatsApp"


def item_matches_service(item: dict, selected_service: str) -> bool:
    sel_norm = normalize_service_name(selected_service)
    item_svc = normalize_service_name(item.get("service", "SMS Service"))
    return item_svc.lower() == sel_norm.lower()


# ==================== PREFIX ROUTER, BLACKLIST & AUTO-TAGGING ====================


def load_prefix_rules() -> dict[str, str]:
    raw = load_json(PREFIX_RULES_FILE, {})
    if not isinstance(raw, dict):
        return {}
    cleaned: dict[str, str] = {}
    for k, v in raw.items():
        p = re.sub(r"\D", "", str(k))
        if len(p) >= 4:
            cleaned[p] = normalize_service_name(v)
    return cleaned


def load_blacklisted_prefixes() -> list[str]:
    raw = load_json(BLACKLIST_PREFIX_FILE, [])
    if not isinstance(raw, list):
        return []
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in raw:
        p = re.sub(r"\D", "", str(item or ""))
        if len(p) >= 3 and p not in seen:
            seen.add(p)
            cleaned.append(p)
    cleaned.sort()
    return cleaned


def save_blacklisted_prefixes(prefixes: list[str]) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in prefixes:
        p = re.sub(r"\D", "", str(item or ""))
        if len(p) >= 3 and p not in seen:
            seen.add(p)
            cleaned.append(p)
    cleaned.sort()
    save_json(BLACKLIST_PREFIX_FILE, cleaned)
    return cleaned


def is_number_blacklisted(clean_num: str, blacklist: list[str] | None = None) -> str | None:
    num_digits = re.sub(r"\D", "", str(clean_num))
    if not num_digits:
        return None
    bl = blacklist if blacklist is not None else load_blacklisted_prefixes()
    for p in sorted(bl, key=len, reverse=True):
        if num_digits.startswith(p):
            return p
    return None


def purge_blacklisted_stock_and_active(prefixes: list[str]) -> tuple[int, int]:
    if not prefixes:
        return 0, 0
    stock = load_json(MANUAL_STOCK_FILE, [])
    removed_stock = 0
    if isinstance(stock, list):
        kept = []
        for item in stock:
            if not isinstance(item, dict):
                continue
            c_num = normalize_number(item.get("number", ""))
            if is_number_blacklisted(c_num, prefixes):
                removed_stock += 1
            else:
                kept.append(item)
        if removed_stock > 0:
            save_json(MANUAL_STOCK_FILE, kept)

    active_nums = load_json(ACTIVE_NUMBERS_FILE, {})
    removed_active = 0
    if isinstance(active_nums, dict):
        for k in list(active_nums.keys()):
            if is_number_blacklisted(normalize_number(k), prefixes):
                active_nums.pop(k, None)
                removed_active += 1
        if removed_active > 0:
            save_json(ACTIVE_NUMBERS_FILE, active_nums)

    return removed_stock, removed_active


def resolve_service_by_prefix(clean_num: str, fallback_service: str, rules: dict[str, str]) -> str:
    num_digits = re.sub(r"\D", "", str(clean_num))
    for length in range(min(8, len(num_digits)), 3, -1):
        prefix = num_digits[:length]
        if prefix in rules:
            return normalize_service_name(rules[prefix])
    return normalize_service_name(fallback_service)


def learn_prefix_from_otp(clean_num: str, detected_service: str) -> int:
    num_digits = re.sub(r"\D", "", str(clean_num))
    svc_norm = normalize_service_name(detected_service)
    if len(num_digits) < 6 or svc_norm == "SMS Service":
        return 0

    prefix = num_digits[:6]
    rules = load_prefix_rules()
    if rules.get(prefix) != svc_norm:
        rules[prefix] = svc_norm
        save_json(PREFIX_RULES_FILE, rules)

    stock = load_json(MANUAL_STOCK_FILE, [])
    if not isinstance(stock, list) or not stock:
        return 0

    moved_count = 0
    for item in stock:
        if not isinstance(item, dict):
            continue
        item_num = re.sub(r"\D", "", str(item.get("number", "")))
        cur_svc = normalize_service_name(item.get("service", "SMS Service"))
        if item_num.startswith(prefix) and cur_svc == "SMS Service":
            item["service"] = svc_norm
            moved_count += 1

    if moved_count > 0:
        save_json(MANUAL_STOCK_FILE, stock)
    return moved_count


def is_user_flooding(uid: int | None) -> bool:
    if uid is None or is_admin(int(uid)):
        return False
    u_int = int(uid)
    now_ts = time.monotonic()
    bucket = [ts for ts in USER_EVENT_TIMESTAMPS.get(u_int, []) if (now_ts - ts) <= USER_FLOOD_WINDOW]
    bucket.append(now_ts)
    USER_EVENT_TIMESTAMPS[u_int] = bucket
    return len(bucket) > USER_FLOOD_MAX_EVENTS


async def should_warn_flood(uid: int | None) -> bool:
    if uid is None:
        return False
    u_int = int(uid)
    now_ts = time.monotonic()
    last_w = USER_FLOOD_LAST_WARN.get(u_int, 0.0)
    if (now_ts - last_w) >= USER_FLOOD_WARN_COOLDOWN:
        USER_FLOOD_LAST_WARN[u_int] = now_ts
        return True
    return False


def touch_user_activity(uid: int | None) -> None:
    if uid is not None:
        USER_LAST_ACTIVITY_TIME[int(uid)] = time.time()


def get_user_last_activity_ts(uid: int, meta: dict | None = None) -> float:
    if uid in USER_LAST_ACTIVITY_TIME:
        return USER_LAST_ACTIVITY_TIME[uid]
    if isinstance(meta, dict) and meta.get("timestamp"):
        try:
            return datetime.fromisoformat(meta["timestamp"]).timestamp()
        except Exception:
            pass
    return 0.0


def track_user_msg(uid: int | None, msg_id: int | None) -> None:
    if uid is None or msg_id is None:
        return
    bucket = USER_TRACKED_MSGS.setdefault(int(uid), [])
    mid = int(msg_id)
    if mid not in bucket:
        bucket.append(mid)
    if len(bucket) > 30:
        del bucket[:-30]


async def clear_previous_user_msgs(bot, uid: int | None, extra_msg_ids: list[int] | None = None) -> None:
    if uid is None:
        return
    u_int = int(uid)
    ids_to_delete: list[int] = list(USER_TRACKED_MSGS.pop(u_int, []))
    if extra_msg_ids:
        for m in extra_msg_ids:
            if m and int(m) not in ids_to_delete:
                ids_to_delete.append(int(m))

    for mid in ids_to_delete:
        try:
            await bot.delete_message(chat_id=u_int, message_id=mid)
            await asyncio.sleep(0.03)
        except Exception:
            pass


def render_template(template_str: str, fallback: str, values: dict) -> str:
    src = template_str if isinstance(template_str, str) and template_str.strip() else fallback
    result = src
    for k, v in values.items():
        result = result.replace(f"{{{k}}}", str(v))
    return result


def parse_chat_id(raw_target):
    cleaned = str(raw_target or "").strip()
    if not cleaned:
        return None
    return int(cleaned) if cleaned.lstrip("-").isdigit() else cleaned


# ==================== 3. UTILITAS, USER, STATS & HIT RATE ====================


def is_admin(user_id: int) -> bool:
    return user_id in ADMINS


def is_user_banned(uid: int) -> bool:
    banned_list = load_json(BANNED_USERS_FILE, [])
    return str(uid) in banned_list


def ban_user(uid: str) -> bool:
    banned_list = load_json(BANNED_USERS_FILE, [])
    uid_str = str(uid).strip()
    if uid_str and uid_str not in banned_list:
        banned_list.append(uid_str)
        save_json(BANNED_USERS_FILE, banned_list)
        return True
    return False


def unban_user(uid: str) -> bool:
    banned_list = load_json(BANNED_USERS_FILE, [])
    uid_str = str(uid).strip()
    if uid_str in banned_list:
        banned_list.remove(uid_str)
        save_json(BANNED_USERS_FILE, banned_list)
        return True
    return False


def get_user(uid: int, username: str | None = None, full_name: str | None = None) -> dict:
    uid_str = str(uid)
    data = load_json(USER_DATA_FILE, {})
    if not isinstance(data, dict):
        data = {}

    if uid_str not in data:
        data[uid_str] = {
            "user_id": uid_str,
            "username": username,
            "full_name": full_name,
            "referrals": 0,
            "referred_by": None,
        }
        save_json(USER_DATA_FILE, data)
    else:
        updated = False
        if username and data[uid_str].get("username") != username:
            data[uid_str]["username"] = username
            updated = True
        if full_name and data[uid_str].get("full_name") != full_name:
            data[uid_str]["full_name"] = full_name
            updated = True
        if updated:
            save_json(USER_DATA_FILE, data)
    return data[uid_str]


def get_all_user_ids() -> list[int]:
    data = load_json(USER_DATA_FILE, {})
    ids: list[int] = []
    seen: set[int] = set()

    def push_id(val):
        try:
            uid_int = int(str(val).strip())
            if uid_int not in seen:
                seen.add(uid_int)
                ids.append(uid_int)
        except Exception:
            pass

    if isinstance(data, dict):
        for k, v in data.items():
            push_id(k)
            if isinstance(v, dict):
                push_id(v.get("user_id") or v.get("id"))
    elif isinstance(data, list):
        for item in data:
            if isinstance(item, dict):
                push_id(item.get("user_id") or item.get("id"))
            else:
                push_id(item)
    return ids


def unstyle_text(text: str) -> str:
    return unicodedata.normalize("NFKC", str(text)) if text else ""


def normalize_number(num) -> str:
    return re.sub(r"\D", "", str(num))


def mask_number(num) -> str:
    num_str = str(num).replace("+", "").replace(" ", "").strip()
    if len(num_str) >= 8:
        return f"{num_str[:4]}✦✦✦{num_str[-4:]}"
    return num_str


def extract_otp(text: str) -> str:
    if not text or text == "No Content":
        return "N/A"
    text_clean = str(text).strip()
    label_match = re.search(
        r"(?:code|otp|verify|verification|pin|confirmation|kod|passcode|kode)[\s:-]+([a-zA-Z0-9]{3,10})\b",
        text_clean,
        re.IGNORECASE,
    )
    if label_match:
        return label_match.group(1).strip()
    spaced_otp = re.search(r"\b(\d{3}[\s-]\d{3})\b", text_clean)
    if spaced_otp:
        return spaced_otp.group(1)
    digit_match = re.search(r"\b(\d{4,8})\b", text_clean)
    if digit_match:
        return digit_match.group(1)
    return "N/A"


def load_country_map(filename: str = "Country.txt") -> dict[str, tuple[str, str]]:
    country_map: dict[str, tuple[str, str]] = {}
    if not os.path.exists(filename):
        return country_map
    try:
        with open(filename, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = line.split("|")
                if len(parts) >= 3:
                    country_map[parts[0].strip()] = (parts[1].strip(), parts[2].strip())
    except Exception as e:
        log_error("load_country_map", e)
    return country_map


def get_country_info(number) -> tuple[str, str]:
    clean_num = normalize_number(number)
    country_map = load_country_map()
    for prefix in sorted(country_map.keys(), key=len, reverse=True):
        if clean_num.startswith(prefix):
            return country_map[prefix]
    return "🇲🇱", "Mali"


def detect_service(full_sms: str, cli_sender: str = "") -> str:
    combined = f"{cli_sender} {full_sms}".lower()
    if not combined.strip():
        return "SMS SERVICE"
    if "facebook" in combined or "fb" in combined or "meta" in combined:
        return "FACEBOOK"
    if "whatsapp" in combined or "wa" in combined:
        return "WHATSAPP"
    if "telegram" in combined or "tg" in combined:
        return "TELEGRAM"

    for svc in load_services_list():
        if svc.lower() == "sms service":
            continue
        if re.search(rf"\b{re.escape(svc.lower())}\b", combined):
            return svc.upper()

    return cli_sender.strip().upper() if cli_sender.strip() else "SMS SERVICE"


def add_number_taken(uid: int, count: int = 1) -> None:
    uid_str = str(uid)
    stats = load_json(STATS_FILE, {})
    if uid_str not in stats:
        stats[uid_str] = {"numbers_taken": [], "otps_received": []}
    now_iso = datetime.now().isoformat()
    stats[uid_str]["numbers_taken"].extend([now_iso] * count)
    save_json(STATS_FILE, stats)


def add_otp_received(uid: int) -> None:
    uid_str = str(uid)
    stats = load_json(STATS_FILE, {})
    if uid_str not in stats:
        stats[uid_str] = {"numbers_taken": [], "otps_received": []}
    stats[uid_str]["otps_received"].append(datetime.now().isoformat())
    save_json(STATS_FILE, stats)


def log_global_activity(uid: int, action: str, details: dict) -> None:
    logs = load_json(ACTIVITY_LOGS_FILE, [])
    if not isinstance(logs, list):
        logs = []
    logs.append({
        "uid": str(uid),
        "action": action,
        "details": details,
        "timestamp": datetime.now().isoformat(),
    })
    save_json(ACTIVITY_LOGS_FILE, logs)


def build_hit_rate_report(hours: int | None = None) -> str:
    logs = load_json(ACTIVITY_LOGS_FILE, [])
    if not isinstance(logs, list):
        logs = []

    cutoff = (datetime.now() - timedelta(hours=hours)) if hours else None
    period_label = f"{hours} Jam Terakhir" if hours else "Semua Waktu (All-Time)"

    taken_by_svc: dict[str, int] = {}
    otp_by_svc: dict[str, int] = {}
    taken_by_region: dict[str, int] = {}
    otp_by_region: dict[str, int] = {}

    total_taken = 0
    total_otp = 0

    for entry in logs:
        if not isinstance(entry, dict):
            continue
        ts_raw = entry.get("timestamp")
        if cutoff and ts_raw:
            try:
                if datetime.fromisoformat(ts_raw) < cutoff:
                    continue
            except Exception:
                continue

        act = entry.get("action")
        dtls = entry.get("details") if isinstance(entry.get("details"), dict) else {}

        if act == "NUMBER_REQUESTED":
            cnt = max(1, int(dtls.get("count") or (int(dtls.get("batches", 1)) * get_batch_size())))
            svc = normalize_service_name(dtls.get("service") or "SMS Service")
            raw_cty = str(dtls.get("country") or "").strip()
            if not raw_cty and dtls.get("number"):
                fl, cn = get_country_info(dtls.get("number"))
                raw_cty = f"{fl} {cn}"
            if not raw_cty:
                raw_cty = "🇲🇱 Mali"

            taken_by_svc[svc] = taken_by_svc.get(svc, 0) + cnt
            taken_by_region[raw_cty] = taken_by_region.get(raw_cty, 0) + cnt
            total_taken += cnt

        elif act == "OTP_RECEIVED":
            num_clean = normalize_number(dtls.get("number") or "")
            svc = normalize_service_name(dtls.get("service") or detect_service(dtls.get("sms", ""), dtls.get("cli", "")))
            fl, cn = get_country_info(num_clean) if num_clean else ("🇲🇱", "Mali")
            reg_label = f"{fl} {cn}"

            otp_by_svc[svc] = otp_by_svc.get(svc, 0) + 1
            otp_by_region[reg_label] = otp_by_region.get(reg_label, 0) + 1
            total_otp += 1

    overall_rate = (total_otp / total_taken * 100.0) if total_taken > 0 else 0.0
    lines = [
        "🎯 <b>DASHBOARD RASIO SUKSES (HIT RATE)</b>",
        f"🕒 <i>Periode: {html.escape(period_label)}</i>",
        "━━━━━━━━━━━━━━━━━━━━━━━━",
        f"📊 <b>Total Diambil:</b> <code>{total_taken}</code> | <b>OTP Masuk:</b> <code>{total_otp}</code> | <b>Rate:</b> <code>{overall_rate:.1f}%</code>",
    ]

    all_svcs = sorted(set(taken_by_svc.keys()) | set(otp_by_svc.keys()))
    if all_svcs:
        lines.append("\n<b>📱 Per Layanan:</b>")
        for svc in all_svcs:
            t_c = taken_by_svc.get(svc, 0)
            o_c = otp_by_svc.get(svc, 0)
            rate = (o_c / t_c * 100.0) if t_c > 0 else (100.0 if o_c > 0 else 0.0)
            lines.append(f"• <b>{html.escape(svc)}:</b> <code>{o_c}/{t_c}</code> (<code>{rate:.1f}%</code>)")

    all_regs = sorted(set(taken_by_region.keys()) | set(otp_by_region.keys()))
    if all_regs:
        lines.append("\n<b>🌍 Per Negara / Region:</b>")
        ranked_regs = sorted(
            all_regs,
            key=lambda r: (otp_by_region.get(r, 0) / taken_by_region.get(r, 1)) if taken_by_region.get(r, 0) > 0 else 0.0,
            reverse=True,
        )
        for reg in ranked_regs[:15]:
            t_c = taken_by_region.get(reg, 0)
            o_c = otp_by_region.get(reg, 0)
            rate = (o_c / t_c * 100.0) if t_c > 0 else (100.0 if o_c > 0 else 0.0)
            lines.append(f"• {html.escape(reg)}: <code>{o_c}/{t_c}</code> (<code>{rate:.1f}%</code>)")

    if total_taken == 0 and total_otp == 0:
        lines.append("\n<i>Belum ada data transaksi pada periode ini.</i>")

    return "\n".join(lines)


def record_reclaim_history(entries: list[tuple[str, dict]], reason: str) -> None:
    if not entries:
        return
    history = load_json(RECLAIM_HISTORY_FILE, [])
    if not isinstance(history, list):
        history = []
    now_iso = datetime.now().isoformat()
    for raw_num, meta in entries:
        clean_num = normalize_number(raw_num)
        if not clean_num:
            continue
        meta_dict = meta if isinstance(meta, dict) else {}
        history.append({
            "number": clean_num,
            "uid": str(meta_dict.get("uid") or "-"),
            "service": normalize_service_name(meta_dict.get("service") or "WhatsApp"),
            "country": str(meta_dict.get("country") or "Mali"),
            "reason": reason,
            "timestamp": now_iso,
        })
    if len(history) > 500:
        history = history[-500:]
    save_json(RECLAIM_HISTORY_FILE, history)


def ingest_numbers_to_stock(raw_lines_text: str, service_name: str) -> dict:
    default_svc = normalize_service_name(service_name)
    prefix_rules = load_prefix_rules()
    blacklist = load_blacklisted_prefixes()

    stock = load_json(MANUAL_STOCK_FILE, [])
    if not isinstance(stock, list):
        stock = []
    active_nums = load_json(ACTIVE_NUMBERS_FILE, {})
    active_set = {normalize_number(k) for k in active_nums.keys()} if isinstance(active_nums, dict) else set()
    existing_nums = {normalize_number(i.get("number", "")) for i in stock if isinstance(i, dict)}

    raw_candidates: list[str] = []
    seen_batch: set[str] = set()
    for line in (raw_lines_text or "").splitlines():
        c_num = normalize_number(line)
        if len(c_num) < 7 or c_num in seen_batch:
            continue
        seen_batch.add(c_num)
        raw_candidates.append(c_num)

    raw_candidates.sort()

    added_numbers: list[str] = []
    auto_routed_count = 0
    dup_stock_count = 0
    dup_active_count = 0
    blacklisted_count = 0
    now_iso = datetime.now().isoformat()

    for c_num in raw_candidates:
        if is_number_blacklisted(c_num, blacklist):
            blacklisted_count += 1
            continue
        if c_num in active_set:
            dup_active_count += 1
            continue
        if c_num in existing_nums:
            dup_stock_count += 1
            continue

        resolved_svc = resolve_service_by_prefix(c_num, default_svc, prefix_rules)
        if resolved_svc != default_svc:
            auto_routed_count += 1

        flag, c_name = get_country_info(c_num)
        stock.append({
            "number": c_num,
            "service": resolved_svc,
            "country": c_name,
            "flag": flag,
            "added_at": now_iso,
        })
        existing_nums.add(c_num)
        added_numbers.append(f"+{c_num}")

    if added_numbers:
        save_json(MANUAL_STOCK_FILE, stock)

    return {
        "added": added_numbers,
        "auto_routed": auto_routed_count,
        "dup_stock": dup_stock_count,
        "dup_active": dup_active_count,
        "blacklisted": blacklisted_count,
        "total_stock": len(stock),
    }


def build_daily_admin_recap(api_status: str | None = None) -> str:
    cutoff = datetime.now() - timedelta(hours=24)
    logs = load_json(ACTIVITY_LOGS_FILE, [])
    reclaim_hist = load_json(RECLAIM_HISTORY_FILE, [])
    stock = load_json(MANUAL_STOCK_FILE, [])
    active_nums = load_json(ACTIVE_NUMBERS_FILE, {})

    taken_24h = 0
    otp_24h = 0
    for entry in (logs if isinstance(logs, list) else []):
        if not isinstance(entry, dict):
            continue
        ts_raw = entry.get("timestamp")
        if not ts_raw:
            continue
        try:
            if datetime.fromisoformat(ts_raw) < cutoff:
                continue
        except Exception:
            continue
        act = entry.get("action")
        dtls = entry.get("details") if isinstance(entry.get("details"), dict) else {}
        if act == "NUMBER_REQUESTED":
            taken_24h += int(dtls.get("count") or (int(dtls.get("batches", 1)) * get_batch_size()))
        elif act == "OTP_RECEIVED":
            otp_24h += 1

    reclaimed_24h = 0
    for item in (reclaim_hist if isinstance(reclaim_hist, list) else []):
        if not isinstance(item, dict):
            continue
        ts_raw = item.get("timestamp")
        if not ts_raw:
            continue
        try:
            if datetime.fromisoformat(ts_raw) >= cutoff:
                reclaimed_24h += 1
        except Exception:
            pass

    token_present = bool(get_tw_api_key())
    api_label = api_status or ("API Key Terpasang" if token_present else "API Key Kosong")
    return (
        "📊 <b>REKAP RINGKAS HARIAN (24 JAM)</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📤 <b>Nomor Diambil:</b> <code>{taken_24h}</code> nomor\n"
        f"🔑 <b>OTP Diterima:</b> <code>{otp_24h}</code> OTP\n"
        f"🔄 <b>Nomor Ditarik/Dilepas:</b> <code>{reclaimed_24h}</code> nomor\n"
        f"📞 <b>Nomor Aktif Saat Ini:</b> <code>{len(active_nums) if isinstance(active_nums, dict) else 0}</code>\n"
        f"📦 <b>Sisa Stok Tersedia:</b> <code>{len(stock) if isinstance(stock, list) else 0}</code>\n"
        f"🔑 <b>Status API ThirdWave:</b> <code>{html.escape(api_label)}</code>"
    )


async def daily_admin_recap_loop(app) -> None:
    global LAST_AUTO_DAILY_RECAP_TS
    while True:
        try:
            await asyncio.sleep(60.0)
            now_ts = time.time()
            if (now_ts - LAST_AUTO_DAILY_RECAP_TS) >= DAILY_RECAP_INTERVAL_SECONDS:
                LAST_AUTO_DAILY_RECAP_TS = now_ts
                a_stat, a_detail = await verify_tw_api_live()
                recap_txt = build_daily_admin_recap(f"{a_stat} ({a_detail})")
                for admin_id in ADMINS:
                    try:
                        await app.bot.send_message(chat_id=admin_id, text=recap_txt, parse_mode="HTML")
                        await asyncio.sleep(0.05)
                    except Exception as e:
                        log_error("daily_admin_recap_loop:send", e)
        except Exception as e:
            log_error("daily_admin_recap_loop", e)


def count_user_daily_requests(uid: int, hours: int = 24) -> int:
    logs = load_json(ACTIVITY_LOGS_FILE, [])
    cutoff = datetime.now() - timedelta(hours=hours)
    uid_str = str(uid)
    total = 0
    for entry in logs:
        if not isinstance(entry, dict):
            continue
        if str(entry.get("uid")) != uid_str or entry.get("action") != "NUMBER_REQUESTED":
            continue
        ts_raw = entry.get("timestamp")
        if not ts_raw:
            continue
        try:
            if datetime.fromisoformat(ts_raw) >= cutoff:
                total += int(entry.get("details", {}).get("batches", 1))
        except Exception:
            pass
    return total


# ==================== 4. STOK, IDLE 15 MENIT, AUTO-EXPIRE, AUTO-RESTOCK & CHANNEL ====================


def build_detailed_stock_report(stock: list[dict]) -> str:
    if not isinstance(stock, list) or not stock:
        return (
            "📊 <b>LAPORAN RINCIAN SISA STOK NOMOR</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━\n"
            "📦 <b>Total Stok Tersedia:</b> <code>0</code> nomor\n\n"
            "<i>Stok nomor saat ini kosong.</i>"
        )

    by_service: dict[str, dict[str, int]] = {}
    service_totals: dict[str, int] = {}

    for item in stock:
        if not isinstance(item, dict):
            continue
        svc = normalize_service_name(item.get("service") or "SMS Service")
        flag = str(item.get("flag") or "🇲🇱").strip() or "🇲🇱"
        cty = str(item.get("country") or "Mali").strip() or "Mali"
        region_label = f"{flag} {cty}"

        service_totals[svc] = service_totals.get(svc, 0) + 1
        cty_map = by_service.setdefault(svc, {})
        cty_map[region_label] = cty_map.get(region_label, 0) + 1

    lines = [
        "📊 <b>LAPORAN RINCIAN SISA STOK NOMOR</b>",
        "━━━━━━━━━━━━━━━━━━━━━━━━",
        f"📦 <b>Total Stok Global:</b> <code>{len(stock)}</code> nomor",
    ]

    for svc in sorted(by_service.keys()):
        svc_total = service_totals.get(svc, 0)
        lines.append(f"\n🔹 <b>{html.escape(svc)}</b> (<code>{svc_total}</code> nomor)")
        for region_label, cnt in sorted(by_service[svc].items(), key=lambda x: x[1], reverse=True):
            lines.append(f"   ├ {html.escape(region_label)}: <code>{cnt}</code>")

    return "\n".join(lines)


async def check_and_notify_low_stock(bot, service_name: str | None = None, country_name: str | None = None) -> None:
    settings = load_settings()
    threshold = get_low_stock_threshold(settings)
    if threshold <= 0:
        return

    stock = load_json(MANUAL_STOCK_FILE, [])
    if not isinstance(stock, list):
        return

    now_ts = time.time()
    alerts: list[str] = []
    norm_svc = normalize_service_name(service_name) if service_name else None

    if norm_svc and country_name:
        bucket_key = f"{norm_svc}|{country_name}"
        rem_bucket = sum(
            1
            for i in stock
            if isinstance(i, dict)
            and normalize_service_name(i.get("service") or "SMS Service") == norm_svc
            and str(i.get("country") or "Mali") == country_name
        )
        if rem_bucket <= threshold:
            last_alert = LOW_STOCK_LAST_ALERT.get(bucket_key, 0.0)
            if (now_ts - last_alert) >= LOW_STOCK_ALERT_COOLDOWN:
                LOW_STOCK_LAST_ALERT[bucket_key] = now_ts
                alerts.append(f"• <b>{html.escape(norm_svc)} - {html.escape(country_name)}:</b> sisa <code>{rem_bucket}</code> nomor")
    elif norm_svc:
        svc_key = f"svc:{norm_svc}"
        rem_svc = sum(1 for i in stock if isinstance(i, dict) and normalize_service_name(i.get("service") or "SMS Service") == norm_svc)
        if rem_svc <= threshold:
            last_alert = LOW_STOCK_LAST_ALERT.get(svc_key, 0.0)
            if (now_ts - last_alert) >= LOW_STOCK_ALERT_COOLDOWN:
                LOW_STOCK_LAST_ALERT[svc_key] = now_ts
                alerts.append(f"• Layanan <b>{html.escape(norm_svc)}:</b> sisa <code>{rem_svc}</code> nomor")

    if len(stock) <= threshold:
        global_key = "global_stock"
        last_global = LOW_STOCK_LAST_ALERT.get(global_key, 0.0)
        if (now_ts - last_global) >= LOW_STOCK_ALERT_COOLDOWN:
            LOW_STOCK_LAST_ALERT[global_key] = now_ts
            alerts.append(f"• <b>Total Stok Global:</b> sisa <code>{len(stock)}</code> nomor")

    if not alerts:
        return

    msg = (
        f"⚠️ <b>PERINGATAN STOK MENIPIS</b> (Batas: <code>{threshold}</code>)\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
        + "\n".join(alerts)
    )
    for admin_id in ADMINS:
        try:
            await bot.send_message(chat_id=admin_id, text=msg, parse_mode="HTML")
            await asyncio.sleep(0.05)
        except Exception as e:
            log_error("check_and_notify_low_stock", e)


def return_numbers_to_stock(entries: list[tuple[str, dict]], reason: str = "idle_15m") -> int:
    if not entries:
        return 0
    stock = load_json(MANUAL_STOCK_FILE, [])
    existing_nums = {normalize_number(i.get("number", "")) for i in stock if isinstance(i, dict)}
    blacklist = load_blacklisted_prefixes()
    returned_count = 0
    now_iso = datetime.now().isoformat()

    for raw_num, meta in entries:
        clean_num = normalize_number(raw_num)
        if not clean_num:
            continue
        meta_dict = meta if isinstance(meta, dict) else {}
        svc_norm = normalize_service_name(meta_dict.get("service") or "SMS Service")
        if clean_num not in existing_nums and not is_number_blacklisted(clean_num, blacklist):
            flag, c_name = get_country_info(clean_num)
            stock.append({
                "number": clean_num,
                "service": svc_norm,
                "country": meta_dict.get("country") or c_name,
                "flag": meta_dict.get("flag") or flag,
                "added_at": meta_dict.get("added_at") or now_iso,
            })
            existing_nums.add(clean_num)
            returned_count += 1
        uid_val = meta_dict.get("uid")
        if uid_val:
            log_global_activity(uid_val, "NUMBER_RETURNED", {"number": clean_num, "service": svc_norm, "reason": reason})

    if returned_count > 0:
        save_json(MANUAL_STOCK_FILE, stock)
    record_reclaim_history(entries, reason=reason)
    return returned_count


async def auto_restock_from_tw_once(limit: int = 100) -> dict:
    if not get_tw_api_key():
        return {"added": 0, "skipped_bl": 0, "total_stock": len(load_json(MANUAL_STOCK_FILE, [])), "checked": False}

    status_code, msgs, _, _ = await fetch_tw_traffic(limit=min(100, max(1, int(limit))))
    if status_code != 200 or not msgs:
        return {"added": 0, "skipped_bl": 0, "total_stock": len(load_json(MANUAL_STOCK_FILE, [])), "checked": status_code == 200}

    stock = load_json(MANUAL_STOCK_FILE, [])
    if not isinstance(stock, list):
        stock = []
    active_nums = load_json(ACTIVE_NUMBERS_FILE, {})
    reclaim_hist = load_json(RECLAIM_HISTORY_FILE, [])
    prefix_rules = load_prefix_rules()
    blacklist = load_blacklisted_prefixes()

    known_numbers: set[str] = {normalize_number(i.get("number", "")) for i in stock if isinstance(i, dict)}
    if isinstance(active_nums, dict):
        known_numbers.update(normalize_number(k) for k in active_nums.keys())
    if isinstance(reclaim_hist, list):
        for h in reclaim_hist:
            if isinstance(h, dict) and h.get("number"):
                known_numbers.add(normalize_number(h.get("number")))

    added_cnt = 0
    skipped_bl = 0
    now_iso = datetime.now().isoformat()

    for item in msgs:
        num, full_sms, _, cli_sender, _ = parse_tw_sms_item(item)
        if len(num) < 7 or num in known_numbers:
            continue

        if is_number_blacklisted(num, blacklist):
            skipped_bl += 1
            known_numbers.add(num)
            continue

        detected_raw = detect_service(full_sms, cli_sender)
        fallback_svc = normalize_service_name(detected_raw)
        svc_final = resolve_service_by_prefix(num, fallback_svc, prefix_rules)
        flag, c_name = get_country_info(num)

        stock.append({
            "number": num,
            "service": svc_final,
            "country": c_name,
            "flag": flag,
            "added_at": now_iso,
        })
        known_numbers.add(num)
        added_cnt += 1

    if added_cnt > 0:
        save_json(MANUAL_STOCK_FILE, stock)

    return {
        "added": added_cnt,
        "skipped_bl": skipped_bl,
        "total_stock": len(stock),
        "checked": True,
    }


async def auto_restock_from_tw_loop(app) -> None:
    while True:
        try:
            await asyncio.sleep(AUTO_RESTOCK_INTERVAL_SECONDS)
            settings = load_settings()
            if not settings.get("auto_restock_tw_enabled", True):
                continue
            if time.monotonic() < TW_RATE_LIMITED_UNTIL:
                continue

            res = await auto_restock_from_tw_once(limit=100)
            if res["added"] > 0:
                logger.info(f"[auto_restock_thirdwave] +{res['added']} nomor baru masuk stok (total={res['total_stock']})")
        except Exception as e:
            log_error("auto_restock_from_tw_loop", e)


async def sync_expired_stock_with_tw(bot=None) -> dict:
    settings = load_settings()
    stock = load_json(MANUAL_STOCK_FILE, [])
    if not isinstance(stock, list) or not stock:
        return {"removed_panel": 0, "removed_age": 0, "removed_bl": 0, "remaining": 0, "checked_panel": False}

    expiry_hours = get_stock_expiry_hours(settings)
    cutoff_dt = datetime.now() - timedelta(hours=expiry_hours) if expiry_hours > 0 else None
    blacklist = load_blacklisted_prefixes()

    panel_checked = False
    panel_seen_numbers: set[str] = set()
    panel_active_prefixes: set[str] = set()
    try:
        status_code, msgs, _, _ = await fetch_tw_traffic(limit=100)
        if status_code == 200:
            panel_checked = True
            for m in msgs:
                n_str, _, _, _, _ = parse_tw_sms_item(m)
                if len(n_str) >= 7:
                    panel_seen_numbers.add(n_str)
                    panel_active_prefixes.add(n_str[:5])
    except Exception as e:
        log_error("sync_expired_stock_with_tw:fetch", e)

    kept_stock: list[dict] = []
    removed_panel = 0
    removed_age = 0
    removed_bl = 0
    affected_buckets: set[tuple[str, str]] = set()
    removed_nums_set: set[str] = set()

    for item in stock:
        if not isinstance(item, dict):
            continue
        c_num = normalize_number(item.get("number", ""))
        if len(c_num) < 7:
            continue

        svc_norm = normalize_service_name(item.get("service") or "SMS Service")
        cty_name = str(item.get("country") or "Mali")

        if is_number_blacklisted(c_num, blacklist):
            removed_bl += 1
            removed_nums_set.add(c_num)
            affected_buckets.add((svc_norm, cty_name))
            continue

        is_age_expired = False
        added_raw = item.get("added_at")
        if cutoff_dt and added_raw:
            try:
                if datetime.fromisoformat(str(added_raw)) < cutoff_dt:
                    is_age_expired = True
            except Exception:
                pass

        if is_age_expired:
            removed_age += 1
            removed_nums_set.add(c_num)
            affected_buckets.add((svc_norm, cty_name))
            continue

        if panel_checked:
            if c_num in panel_seen_numbers:
                removed_panel += 1
                removed_nums_set.add(c_num)
                affected_buckets.add((svc_norm, cty_name))
                continue

            if len(panel_active_prefixes) >= 5 and c_num[:5] not in panel_active_prefixes and added_raw:
                try:
                    if datetime.fromisoformat(str(added_raw)) < (datetime.now() - timedelta(hours=6)):
                        removed_panel += 1
                        removed_nums_set.add(c_num)
                        affected_buckets.add((svc_norm, cty_name))
                        continue
                except Exception:
                    pass

        kept_stock.append(item)

    total_removed = removed_panel + removed_age + removed_bl
    if total_removed > 0:
        save_json(MANUAL_STOCK_FILE, kept_stock)

        active_nums = load_json(ACTIVE_NUMBERS_FILE, {})
        if isinstance(active_nums, dict) and removed_nums_set:
            act_changed = False
            for k in list(active_nums.keys()):
                if normalize_number(k) in removed_nums_set:
                    active_nums.pop(k, None)
                    act_changed = True
            if act_changed:
                save_json(ACTIVE_NUMBERS_FILE, active_nums)

        if bot:
            for svc, cty in affected_buckets:
                await cleanup_depleted_stock_files(bot, svc, cty)
                await check_and_notify_low_stock(bot, svc, cty)

    return {
        "removed_panel": removed_panel,
        "removed_age": removed_age,
        "removed_bl": removed_bl,
        "remaining": len(kept_stock),
        "checked_panel": panel_checked,
    }


async def expired_stock_sync_loop(app) -> None:
    while True:
        try:
            await asyncio.sleep(STOCK_SYNC_INTERVAL_SECONDS)
            settings = load_settings()
            if not settings.get("auto_expire_stock_enabled", True):
                continue

            res = await sync_expired_stock_with_tw(app.bot)
            total_del = res["removed_panel"] + res["removed_age"] + res["removed_bl"]
            if total_del > 0:
                logger.info(
                    f"[auto_expire_stock] Dihapus {total_del} nomor kadaluarsa "
                    f"(panel={res['removed_panel']}, umur={res['removed_age']}, bl={res['removed_bl']}), sisa={res['remaining']}"
                )
                msg = (
                    "🧹 <b>AUTO-HAPUS STOK KADALUARSA</b>\n"
                    "━━━━━━━━━━━━━━━━━━━━━━━━\n"
                    f"🌐 <b>Kadaluarsa / Terpakai di Panel:</b> <code>{res['removed_panel']}</code> nomor\n"
                    f"⏳ <b>Melewati Batas Waktu Stok:</b> <code>{res['removed_age']}</code> nomor\n"
                    f"🚫 <b>Terkena Blacklist Prefix:</b> <code>{res['removed_bl']}</code> nomor\n"
                    f"📦 <b>Sisa Stok Tersedia:</b> <code>{res['remaining']}</code> nomor"
                )
                for admin_id in ADMINS:
                    try:
                        await app.bot.send_message(chat_id=admin_id, text=msg, parse_mode="HTML")
                        await asyncio.sleep(0.05)
                    except Exception:
                        pass
        except Exception as e:
            log_error("expired_stock_sync_loop", e)


async def expired_numbers_reclaim_loop(app) -> None:
    while True:
        try:
            settings = load_settings()
            if not settings.get("auto_reclaim_enabled", True):
                await asyncio.sleep(10.0)
                continue

            active_numbers = load_json(ACTIVE_NUMBERS_FILE, {})
            if isinstance(active_numbers, dict) and active_numbers:
                now_ts = time.time()
                expired_entries: list[tuple[str, dict]] = []
                kept_active: dict[str, dict] = {}

                for num_key, info in active_numbers.items():
                    meta = info if isinstance(info, dict) else {}
                    try:
                        u_int = int(meta.get("uid"))
                    except Exception:
                        u_int = 0

                    last_act = get_user_last_activity_ts(u_int, meta) if u_int else 0.0
                    is_idle_expired = (last_act <= 0.0) or ((now_ts - last_act) >= USER_IDLE_EXPIRE_SECONDS)

                    if is_idle_expired:
                        expired_entries.append((num_key, meta))
                    else:
                        kept_active[num_key] = meta

                if expired_entries:
                    save_json(ACTIVE_NUMBERS_FILE, kept_active)
                    returned = return_numbers_to_stock(expired_entries, reason="user_idle_15m")

                    by_user: dict[int, str] = {}
                    for _, meta in expired_entries:
                        try:
                            u_int = int(meta.get("uid"))
                            if u_int not in by_user:
                                by_user[u_int] = normalize_service_name(meta.get("service") or "WhatsApp")
                        except Exception:
                            pass

                    for u_int, svc_label in by_user.items():
                        expired_msg = render_template(
                            settings.get("session_expired_text", ""),
                            DEFAULT_TEXT_TEMPLATES["session_expired_text"],
                            {"service": svc_label},
                        )
                        try:
                            await app.bot.send_message(u_int, expired_msg)
                        except Exception:
                            pass

                    logger.info(f"[idle_15m] Tarik {len(expired_entries)} nomor aktif, kembali ke stok: {returned}")
        except Exception as e:
            log_error("expired_numbers_reclaim_loop", e)
        await asyncio.sleep(10.0)


def format_stock_caption(service_name: str, flag: str, region_name: str, total_count: int) -> str:
    settings = load_settings()
    theme = STOCK_THEMES.get(settings.get("stock_theme", "default"), STOCK_THEMES["default"])
    custom_header = str(settings.get("stock_header_text") or "").strip()
    header = render_body_text(custom_header) if custom_header else theme["header"]
    svc_norm = normalize_service_name(service_name)
    return (
        f"{header}\n"
        f"{theme['accent']} <b>Layanan:</b> {html.escape(svc_norm)}\n"
        f"{theme['region_icon']} <b>Region:</b> {flag} {html.escape(region_name)}\n"
        f"{theme['count_icon']} <b>Total Count:</b> <code>{total_count}</code>"
    )


def record_stock_channel_message(service_name: str, country_name: str, chat_id, message_id: int) -> None:
    bucket_key = f"{normalize_service_name(service_name)}|{country_name}"
    records = load_json(STOCK_CHANNEL_MSGS_FILE, {})
    if not isinstance(records, dict):
        records = {}
    records.setdefault(bucket_key, []).append({
        "chat_id": str(chat_id),
        "message_id": int(message_id),
        "timestamp": datetime.now().isoformat(),
    })
    save_json(STOCK_CHANNEL_MSGS_FILE, records)


async def cleanup_depleted_stock_files(bot, service_name: str, country_name: str) -> None:
    norm_svc = normalize_service_name(service_name)
    stock = load_json(MANUAL_STOCK_FILE, [])
    remaining = [
        item for item in stock
        if normalize_service_name(item.get("service", "SMS Service")) == norm_svc and item.get("country", "Mali") == country_name
    ]
    if remaining:
        return

    bucket_key = f"{norm_svc}|{country_name}"
    records = load_json(STOCK_CHANNEL_MSGS_FILE, {})
    if not isinstance(records, dict):
        return

    for entry in records.get(bucket_key, []):
        chat_dest = parse_chat_id(entry.get("chat_id"))
        msg_id = entry.get("message_id")
        if chat_dest is not None and msg_id:
            try:
                await bot.delete_message(chat_id=chat_dest, message_id=int(msg_id))
                await asyncio.sleep(0.05)
            except Exception as e:
                log_error("cleanup_depleted_stock_files", e)

    records.pop(bucket_key, None)
    save_json(STOCK_CHANNEL_MSGS_FILE, records)


def record_otp_group_message(chat_id, message_id: int) -> None:
    msgs = load_json(OTP_GROUP_MSGS_FILE, [])
    if not isinstance(msgs, list):
        msgs = []
    msgs.append({
        "chat_id": str(chat_id),
        "message_id": int(message_id),
        "created_at": time.time(),
    })
    save_json(OTP_GROUP_MSGS_FILE, msgs)


async def otp_group_auto_delete_loop(app) -> None:
    one_day_seconds = 86400.0
    while True:
        try:
            msgs = load_json(OTP_GROUP_MSGS_FILE, [])
            if isinstance(msgs, list) and msgs:
                now = time.time()
                kept = []
                changed = False
                for entry in msgs:
                    created_at = float(entry.get("created_at", now))
                    if (now - created_at) >= one_day_seconds:
                        chat_dest = parse_chat_id(entry.get("chat_id"))
                        msg_id = entry.get("message_id")
                        if chat_dest is not None and msg_id:
                            try:
                                await app.bot.delete_message(chat_id=chat_dest, message_id=int(msg_id))
                                await asyncio.sleep(0.05)
                            except Exception:
                                pass
                        changed = True
                    else:
                        kept.append(entry)
                if changed:
                    save_json(OTP_GROUP_MSGS_FILE, kept)
        except Exception as e:
            log_error("otp_group_auto_delete_loop", e)
        await asyncio.sleep(600.0)


async def notify_stock_added(
    bot,
    service_name: str,
    flag: str,
    region_name: str,
    added_numbers: list[str],
    uploaded_doc=None,
) -> None:
    if not added_numbers:
        return

    norm_svc = normalize_service_name(service_name)
    settings = load_settings()
    caption = format_stock_caption(norm_svc, flag, region_name, len(added_numbers))
    safe_region = re.sub(r"[^A-Za-z0-9_-]+", "_", region_name).strip("_") or "Region"
    safe_service = re.sub(r"[^A-Za-z0-9_-]+", "_", norm_svc).strip("_") or "Service"

    if uploaded_doc:
        file_id = uploaded_doc.file_id
        doc_filename = uploaded_doc.file_name or f"{safe_region}_{safe_service}_Numbers.txt"

        async def build_stream():
            tg_file = await bot.get_file(file_id)
            raw_bytes = await tg_file.download_as_bytearray()
            bio = io.BytesIO(bytes(raw_bytes))
            bio.name = doc_filename
            return bio, doc_filename
    else:
        doc_filename = f"{safe_region}_{safe_service}_Numbers.txt"
        txt_bytes = ("\n".join(added_numbers) + "\n").encode("utf-8")

        async def build_stream():
            bio = io.BytesIO(txt_bytes)
            bio.name = doc_filename
            return bio, doc_filename

    channel_target = str(settings.get("stock_channel_id") or "").strip()
    if channel_target:
        try:
            chat_dest = parse_chat_id(channel_target)
            doc_io, fname = await build_stream()
            doc_io.seek(0)
            sent_msg = await bot.send_document(
                chat_id=chat_dest,
                document=doc_io,
                filename=fname,
                caption=caption,
                parse_mode="HTML",
            )
            if sent_msg and sent_msg.message_id:
                record_stock_channel_message(norm_svc, region_name, chat_dest, sent_msg.message_id)
        except Exception as e:
            log_error("notify_stock_added:channel", e)

    recipients = list(dict.fromkeys(get_all_user_ids() + ADMINS))
    for uid_target in recipients:
        try:
            doc_io, fname = await build_stream()
            doc_io.seek(0)
            await bot.send_document(
                chat_id=uid_target,
                document=doc_io,
                filename=fname,
                caption=caption,
                parse_mode="HTML",
            )
            await asyncio.sleep(0.05)
        except Exception:
            pass


# ==================== 5. THIRDWAVE SMS REST API & MONITOR ====================


def extract_retry_after_seconds(resp: httpx.Response, payload=None) -> float:
    hdr = resp.headers.get("Retry-After")
    if hdr:
        try:
            val = float(str(hdr).strip())
            if val > 0:
                return min(val, 120.0)
        except Exception:
            pass
    if isinstance(payload, dict):
        for key in ("retryAfterSeconds", "retry_after_seconds", "retryAfter", "retry_after"):
            if key in payload:
                try:
                    val = float(payload[key])
                    if val > 0:
                        return min(val, 120.0)
                except Exception:
                    pass
    return 10.0


def extract_api_error_code(payload, resp: httpx.Response) -> str:
    if isinstance(payload, dict):
        err = payload.get("error") or payload.get("message") or payload.get("kesalahan") or payload.get("code")
        if err:
            return str(err)
    return f"HTTP_{resp.status_code}"


def extract_messages_list(payload) -> list[dict]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in ("records", "data", "messages", "traffic", "catatan", "items", "results"):
            val = payload.get(key)
            if isinstance(val, list):
                return [item for item in val if isinstance(item, dict)]
    return []


async def fetch_tw_traffic(limit: int = 20) -> tuple[int, list[dict], str, float]:
    settings = load_settings()
    base_url = get_tw_base_url(settings)
    api_key = get_tw_api_key(settings)

    if not api_key:
        return 0, [], "missing_api_key", 0.0

    url = f"{base_url}/api/v1/traffic"
    headers = build_tw_headers(base_url)
    params: dict[str, object] = {
        "api_key": api_key,
        "limit": max(1, min(100, int(limit))),
    }

    sender_id = str(settings.get("tw_sender_id") or "").strip()
    range_name = str(settings.get("tw_range_name") or "").strip()
    if sender_id:
        params["sender_id"] = sender_id
    if range_name:
        params["range_name"] = range_name

    async with build_tw_client(
        timeout=15.0,
        headers=headers,
        follow_redirects=True,
    ) as client:
        resp = await client.get(url, params=params)

    try:
        payload = resp.json()
    except Exception:
        payload = {}

    if resp.status_code == 200:
        return 200, extract_messages_list(payload), "ok", 0.0

    err_code = extract_api_error_code(payload, resp)
    retry_sec = extract_retry_after_seconds(resp, payload) if resp.status_code == 429 else 0.0
    return resp.status_code, [], err_code, retry_sec


async def verify_tw_api_live() -> tuple[str, str]:
    api_key = get_tw_api_key()
    if not api_key:
        return "empty", "TW_API_KEY belum diatur"
    try:
        status_code, msgs, err_code, retry_sec = await fetch_tw_traffic(limit=5)
        if status_code == 200:
            return "aman", f"HTTP 200 OK ({len(msgs)} pesan terbaru)"
        if status_code == 429:
            return "rate_limited", f"429 rate_limited (tunggu {retry_sec:.0f}s)"
        return "error", f"HTTP {status_code} ({err_code})"
    except Exception as e:
        log_error("verify_tw_api_live", e)
        return "error", str(e)


async def run_api_check_and_reply(message) -> None:
    status, detail = await verify_tw_api_live()
    ping_txt = await ping_tw_endpoint()
    if status == "aman":
        await message.reply_text(f"✅ API ThirdWave aman ({html.escape(detail)})\n\n{ping_txt}", parse_mode="HTML")
    elif status == "empty":
        await message.reply_text(f"❌ API Key ThirdWave belum diatur.\n\n{ping_txt}", parse_mode="HTML")
    else:
        await message.reply_text(f"⚠️ API ThirdWave bermasalah: <code>{html.escape(detail[:180])}</code>\n\n{ping_txt}", parse_mode="HTML")


async def ping_tw_endpoint() -> str:
    settings = load_settings()
    base_url = get_tw_base_url(settings)
    api_key = get_tw_api_key(settings)
    t0 = time.monotonic()

    if not api_key:
        return (
            f"⚠️ <b>PING THIRDWAVE API</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🌐 <b>Base URL:</b> <code>{html.escape(base_url)}</code>\n"
            f"🔑 <b>API Key:</b> <code>Belum diatur</code>"
        )

    try:
        status_code, msgs, err_code, retry_sec = await fetch_tw_traffic(limit=5)
        latency_ms = int((time.monotonic() - t0) * 1000)
        extra_info = f" | Retry-After: <code>{retry_sec:.0f}s</code>" if status_code == 429 else ""
        return (
            f"📡 <b>PING THIRDWAVE REST API</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🌐 <b>Endpoint:</b> <code>{html.escape(base_url)}/api/v1/traffic</code>\n"
            f"🔑 <b>API Key:</b> <code>{html.escape(mask_token(api_key))}</code>\n"
            f"📶 <b>Status:</b> <code>{status_code} ({html.escape(err_code)})</code>{extra_info}\n"
            f"📨 <b>Pesan Terambil:</b> <code>{len(msgs)}</code>\n"
            f"⚡ <b>Latensi:</b> <code>{latency_ms} ms</code>"
        )
    except Exception as e:
        log_error("ping_tw_endpoint", e)
        latency_ms = int((time.monotonic() - t0) * 1000)
        return (
            f"❌ <b>PING THIRDWAVE GAGAL</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🌐 <b>Endpoint:</b> <code>{html.escape(base_url)}/api/v1/traffic</code>\n"
            f"⚡ <b>Latensi:</b> <code>{latency_ms} ms</code>\n"
            f"⚠️ <b>Error:</b> <code>{html.escape(str(e)[:180])}</code>"
        )


def parse_tw_sms_item(item: dict) -> tuple[str, str, str, str, str]:
    raw_num = (
        item.get("number")
        or item.get("recipient")
        or item.get("destination")
        or item.get("nomor")
        or item.get("msisdn")
        or item.get("to")
        or item.get("phone_number")
        or item.get("phone")
        or ""
    )
    num = normalize_number(raw_num)

    raw_sms = (
        item.get("content")
        or item.get("konten")
        or item.get("message")
        or item.get("sms")
        or item.get("text")
        or item.get("body")
        or ""
    )
    full_sms = str(raw_sms).strip()
    otp_code = extract_otp(full_sms)

    if not full_sms:
        full_sms = f"Kode verifikasi Anda adalah: {otp_code}" if otp_code != "N/A" else "Tanpa Konten SMS"

    cli_sender = str(
        item.get("sender_id")
        or item.get("sender")
        or item.get("cli")
        or item.get("from")
        or ""
    ).strip()
    ts_val = str(item.get("time") or item.get("waktu") or item.get("timestamp") or item.get("created_at") or item.get("createdAt") or "").strip()
    msg_id = str(item.get("id") or f"{num}_{cli_sender}_{ts_val}_{otp_code}_{full_sms[:24]}")
    return num, full_sms, otp_code, cli_sender, msg_id


async def monitor_loop(app) -> None:
    global TW_AUTH_NOTIFIED, TW_RATE_LIMITED_UNTIL
    while True:
        try:
            now_mono = time.monotonic()
            if now_mono < TW_RATE_LIMITED_UNTIL:
                await asyncio.sleep(min(5.0, TW_RATE_LIMITED_UNTIL - now_mono))
                continue

            settings = load_settings()
            api_key = get_tw_api_key(settings)
            if not api_key:
                await asyncio.sleep(5.0)
                continue

            otp_target = settings.get("otp_group_id")
            status_code, msgs, err_code, retry_sec = await fetch_tw_traffic(limit=50)

            if status_code == 429:
                wait_s = retry_sec if retry_sec > 0 else 15.0
                TW_RATE_LIMITED_UNTIL = time.monotonic() + wait_s
                logger.warning(f"[tw_api] 429 rate_limited, jeda {wait_s:.1f}s")
                await asyncio.sleep(min(wait_s, 10.0))
                continue

            if status_code in (401, 403):
                if not TW_AUTH_NOTIFIED:
                    TW_AUTH_NOTIFIED = True
                    for a_id in ADMINS:
                        try:
                            await app.bot.send_message(
                                a_id,
                                f"⚠️ <b>API ThirdWave Ditolak ({status_code})</b>\nKode: <code>{html.escape(err_code)}</code>",
                                parse_mode="HTML",
                            )
                        except Exception:
                            pass
                await asyncio.sleep(10.0)
                continue

            if status_code != 200:
                await asyncio.sleep(DEFAULT_POLL_INTERVAL_SECONDS)
                continue

            TW_AUTH_NOTIFIED = False

            if msgs:
                active_numbers = load_json(ACTIVE_NUMBERS_FILE, {})
                paid_data = load_json(PAID_SMS_FILE, {})
                active_changed = False

                for item in msgs:
                    num, full_sms, otp_code, cli_sender, otp_id = parse_tw_sms_item(item)
                    if not num:
                        continue

                    if num in active_numbers and otp_id not in paid_data:
                        meta_info = active_numbers.pop(num, {})
                        active_changed = True
                        user_id = (meta_info.get("uid") if isinstance(meta_info, dict) else None) or ADMINS[0]
                        paid_data[otp_id] = True
                        save_json(PAID_SMS_FILE, paid_data)

                        service = detect_service(full_sms, cli_sender)
                        moved_cnt = learn_prefix_from_otp(num, service)
                        if moved_cnt > 0:
                            logger.info(f"[auto_prefix] Prefix {num[:6]} -> {service}, pindah {moved_cnt} stok")

                        add_otp_received(user_id)
                        log_global_activity(user_id, "OTP_RECEIVED", {
                            "number": num,
                            "service": normalize_service_name(service),
                            "otp": otp_code,
                            "sms": full_sms,
                            "cli": cli_sender,
                        })

                        flag, c_name = get_country_info(num)
                        masked_num = mask_number(num)
                        safe_sms = html.escape(full_sms)

                        user_msg = render_template(
                            settings.get("otp_user_text", ""),
                            DEFAULT_TEXT_TEMPLATES["otp_user_text"],
                            {"number": num, "otp": otp_code, "sms": safe_sms},
                        )
                        user_msg = render_body_text(user_msg)
                        try:
                            await app.bot.send_message(user_id, user_msg, parse_mode="HTML")
                        except Exception:
                            pass

                        group_msg = render_template(
                            settings.get("otp_group_text", ""),
                            DEFAULT_TEXT_TEMPLATES["otp_group_text"],
                            {
                                "service": service,
                                "number": masked_num,
                                "country": f"{flag} {c_name}",
                                "otp": otp_code,
                                "sms": safe_sms,
                            },
                        )
                        group_msg = render_body_text(group_msg)
                        kb = InlineKeyboardMarkup([[rbtn("📢 JOIN PANEL", style="primary", url=settings.get("channel_url"))]])
                        try:
                            sent_otp = await app.bot.send_message(otp_target, group_msg, parse_mode="HTML", reply_markup=kb)
                            if sent_otp and sent_otp.message_id:
                                record_otp_group_message(otp_target, sent_otp.message_id)
                        except Exception as e:
                            log_error("monitor_loop:send_otp_group", e)

                if active_changed:
                    save_json(ACTIVE_NUMBERS_FILE, active_numbers)

        except Exception as e:
            log_error("monitor_loop", e)
        await asyncio.sleep(DEFAULT_POLL_INTERVAL_SECONDS)


# ==================== 6. KEYBOARDS ====================


def rkbtn(text: str, style: str | None = None) -> KeyboardButton:
    return KeyboardButton(text=text, api_kwargs={"style": style}) if style else KeyboardButton(text=text)


def rbtn(text: str, style: str | None = None, callback_data: str | None = None, url: str | None = None) -> InlineKeyboardButton:
    return InlineKeyboardButton(**{
        k: v
        for k, v in [
            ("text", text),
            ("callback_data", callback_data),
            ("url", url),
            ("api_kwargs", {"style": style} if style else None),
        ]
        if v is not None
    })


def service_icon(service_name: str) -> str:
    low = normalize_service_name(service_name).lower()
    if low == "whatsapp":
        return "🟢"
    if low == "facebook":
        return "📘"
    if low == "telegram":
        return "✈️"
    if low == "sms service":
        return "📱"
    return "🔹"


def build_selected_number_keyboard(settings: dict, c_key: str, service_name: str, otp_link: str) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []

    top_row: list[InlineKeyboardButton] = []
    if is_feature_on(settings, "btn_change_number"):
        top_row.append(rbtn("🔄 Change Number", style=get_btn_style(settings, "btn_change_number"), callback_data=f"change_num_{c_key}"))
    if is_feature_on(settings, "btn_change_country"):
        top_row.append(rbtn("🌐 Change Country", style=get_btn_style(settings, "btn_change_country"), callback_data=f"back_to_country_{service_name}"))
    if top_row:
        rows.append(top_row)

    if is_feature_on(settings, "btn_otp_group") and otp_link:
        rows.append([rbtn("📢 Otp Group", style=get_btn_style(settings, "btn_otp_group"), url=otp_link)])

    if is_feature_on(settings, "btn_back_main"):
        rows.append([rbtn("🏠 Back to Main", style=get_btn_style(settings, "btn_back_main"), callback_data="back_to_main")])

    return InlineKeyboardMarkup(rows)


def main_keyboard(user_id: int) -> ReplyKeyboardMarkup:
    settings = load_settings()
    keyboard = [
        [rkbtn("📱 AMBIL NOMOR", style=get_btn_style(settings, "btn_ambil_nomor"))],
        [
            rkbtn("📊 TRAFIK", style=get_btn_style(settings, "btn_trafik")),
            rkbtn("🏆 LEADERBOARD", style=get_btn_style(settings, "btn_leaderboard")),
        ],
        [
            rkbtn("🎁 REFERRAL", style=get_btn_style(settings, "btn_referral")),
            rkbtn("💬 BANTUAN", style=get_btn_style(settings, "btn_bantuan")),
        ],
    ]
    if is_admin(user_id):
        keyboard.append([rkbtn("⚙️ PANEL ADMIN", style=get_btn_style(settings, "btn_panel_admin"))])
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)


def admin_main_keyboard() -> ReplyKeyboardMarkup:
    s = load_settings()
    keyboard = [
        [rkbtn("⚙️ SISTEM", style=get_btn_style(s, "adm_sistem")), rkbtn("🎨 MENU DESIGN", style=get_btn_style(s, "adm_menu_design"))],
        [rkbtn("🎨 WARNA TOMBOL", style=get_btn_style(s, "adm_warna_tombol")), rkbtn("🎨 TEMA & TEKS", style=get_btn_style(s, "adm_tema_teks"))],
        [rkbtn("👥 USER & BANNED", style=get_btn_style(s, "adm_user_banned")), rkbtn("📢 BROADCAST", style=get_btn_style(s, "adm_broadcast"))],
        [rkbtn("📞 NOMOR AKTIF", style=get_btn_style(s, "adm_nomor_aktif")), rkbtn("📡 CEK & PING API TW", style=get_btn_style(s, "adm_cek_api"))],
        [rkbtn("🔑 ATUR API KEY TW", style=get_btn_style(s, "adm_atur_api")), rkbtn("🔄 SINKRON & BERSIHKAN STOK", style=get_btn_style(s, "adm_sinkron_stok"))],
        [rkbtn("🎯 HIT RATE", style=get_btn_style(s, "adm_hit_rate")), rkbtn("📈 STATISTIK & REKAP", style=get_btn_style(s, "adm_statistik"))],
        [rkbtn("📥 EXPORT STOK", style=get_btn_style(s, "adm_export_stok")), rkbtn("💾 BACKUP & LOG", style=get_btn_style(s, "adm_backup_log"))],
        [rkbtn("➕ TAMBAH LAYANAN", style=get_btn_style(s, "adm_tambah_layanan")), rkbtn("🗑 HAPUS LAYANAN", style=get_btn_style(s, "adm_hapus_layanan"))],
        [rkbtn("➕ TAMBAH STOK", style=get_btn_style(s, "adm_tambah_stok")), rkbtn("📊 CEK STOK", style=get_btn_style(s, "adm_cek_stok"))],
        [rkbtn("🗑 HAPUS NOMOR", style=get_btn_style(s, "adm_hapus_nomor")), rkbtn("🗂 HAPUS REGION", style=get_btn_style(s, "adm_hapus_region"))],
        [rkbtn("🔙 MENU UTAMA", style=get_btn_style(s, "btn_kembali_utama"))],
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)


def admin_system_config_keyboard() -> ReplyKeyboardMarkup:
    s = load_settings()
    keyboard = [
        [rkbtn("🌐 BASE URL TW", style=get_btn_style(s, "sys_base_url")), rkbtn("🔑 ATUR API KEY TW", style=get_btn_style(s, "adm_atur_api"))],
        [rkbtn("🏷 SENDER ID", style=get_btn_style(s, "sys_sender_id")), rkbtn("🗺 RENTANG (RANGE)", style=get_btn_style(s, "sys_range_name"))],
        [rkbtn("📢 CHANNEL OTP", style=get_btn_style(s, "sys_channel_otp")), rkbtn("📢 CHANNEL STOK", style=get_btn_style(s, "sys_channel_stok"))],
        [rkbtn("🔗 LINK OTP GROUP", style=get_btn_style(s, "sys_link_otp")), rkbtn("🔢 LIMIT HARIAN", style=get_btn_style(s, "sys_limit_harian"))],
        [rkbtn("🔢 JUMLAH AMBIL", style=get_btn_style(s, "sys_jumlah_ambil")), rkbtn("⚠️ BATAS STOK RENDAH", style=get_btn_style(s, "sys_stok_rendah"))],
        [rkbtn("⏳ KADALUARSA STOK", style=get_btn_style(s, "sys_kadaluarsa_stok")), rkbtn("🚫 BLACKLIST PREFIX", style=get_btn_style(s, "sys_blacklist_prefix"))],
        [rkbtn("⏱ COOLDOWN", style=get_btn_style(s, "sys_cooldown")), rkbtn("🛠 TOGGLE MAINTENANCE", style=get_btn_style(s, "sys_maintenance"))],
        [rkbtn("🔁 AUTO-EXPIRE STOK", style=get_btn_style(s, "sys_auto_expire")), rkbtn("🤖 AUTO-RESTOCK TW", style=get_btn_style(s, "sys_auto_restock"))],
        [rkbtn("🔙 KEMBALI KE ADMIN", style=get_btn_style(s, "adm_kembali"))],
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)


def admin_active_numbers_keyboard() -> ReplyKeyboardMarkup:
    s = load_settings()
    keyboard = [
        [rkbtn("📋 LIHAT AKTIF", style=get_btn_style(s, "act_lihat")), rkbtn("🔓 LEPAS NOMOR", style=get_btn_style(s, "act_lepas"))],
        [rkbtn("🔁 AUTO-TARIK 15M", style=get_btn_style(s, "act_auto_tarik")), rkbtn("📜 RIWAYAT TARIK", style=get_btn_style(s, "act_riwayat"))],
        [rkbtn("🧹 BERSIHKAN AKTIF", style=get_btn_style(s, "act_bersihkan")), rkbtn("🔙 KEMBALI KE ADMIN", style=get_btn_style(s, "adm_kembali"))],
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)


def admin_backup_log_keyboard() -> ReplyKeyboardMarkup:
    s = load_settings()
    keyboard = [
        [rkbtn("📦 BACKUP JSON", style=get_btn_style(s, "bkp_json")), rkbtn("📄 LOG ERROR", style=get_btn_style(s, "bkp_log"))],
        [rkbtn("🔙 KEMBALI KE ADMIN", style=get_btn_style(s, "adm_kembali"))],
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)


def admin_user_management_keyboard() -> ReplyKeyboardMarkup:
    s = load_settings()
    keyboard = [
        [rkbtn("💬 KIRIM PESAN", style=get_btn_style(s, "usr_kirim_pesan")), rkbtn("🔍 CARI USERNAME", style=get_btn_style(s, "usr_cari_uname"))],
        [rkbtn("📜 DAFTAR USER", style=get_btn_style(s, "usr_daftar_user")), rkbtn("🚫 BANNED USER", style=get_btn_style(s, "usr_ban"))],
        [rkbtn("✅ UNBANNED USER", style=get_btn_style(s, "usr_unban")), rkbtn("📜 DAFTAR BANNED", style=get_btn_style(s, "usr_daftar_ban"))],
        [rkbtn("🔙 KEMBALI KE ADMIN", style=get_btn_style(s, "adm_kembali"))],
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)


def admin_notice_bcast_keyboard() -> ReplyKeyboardMarkup:
    s = load_settings()
    keyboard = [
        [rkbtn("📢 B-CAST SEMUA", style=get_btn_style(s, "bc_semua")), rkbtn("📢 B-CAST AKTIF", style=get_btn_style(s, "bc_aktif"))],
        [rkbtn("📝 PESAN WELCOME", style=get_btn_style(s, "bc_welcome")), rkbtn("💬 USERNAME SUPPORT", style=get_btn_style(s, "bc_support"))],
        [rkbtn("🔙 KEMBALI KE ADMIN", style=get_btn_style(s, "adm_kembali"))],
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)


def cancel_keyboard() -> ReplyKeyboardMarkup:
    s = load_settings()
    return ReplyKeyboardMarkup([[rkbtn("❌ BATAL", style=get_btn_style(s, "btn_batal"))]], resize_keyboard=True)


def add_service_choice_keyboard() -> InlineKeyboardMarkup:
    s = load_settings()
    svc_style = get_btn_style(s, "btn_pilih_layanan")
    services = load_services_list()
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for svc in services:
        st = svc_style or ("success" if svc == "WhatsApp" else "primary")
        row.append(rbtn(f"{service_icon(svc)} {svc}", style=st, callback_data=f"add_svc_{svc}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([rbtn("❌ Batal", style=get_btn_style(s, "btn_batal"), callback_data="add_svc_cancel")])
    return InlineKeyboardMarkup(rows)


def delete_service_choice_keyboard() -> InlineKeyboardMarkup:
    s = load_settings()
    custom_svcs = [sv for sv in load_services_list() if sv not in DEFAULT_SERVICES]
    rows: list[list[InlineKeyboardButton]] = []
    for svc in custom_svcs:
        rows.append([
            rbtn(f"↩️ Pindah SMS: {svc}", style="primary", callback_data=f"del_svc_move_{svc}"),
            rbtn(f"🗑 + Stok: {svc}", style="danger", callback_data=f"del_svc_purge_{svc}"),
        ])
    rows.append([rbtn("❌ Batal", style=get_btn_style(s, "btn_batal"), callback_data="del_svc_cancel")])
    return InlineKeyboardMarkup(rows)


def theme_and_text_keyboard() -> InlineKeyboardMarkup:
    settings = load_settings()
    current_theme = settings.get("stock_theme", "default")

    rows = [
        [rbtn(f"{info['accent']} {info['name']}{' ✅' if key == current_theme else ''}", style="primary", callback_data=f"set_theme_{key}")]
        for key, info in STOCK_THEMES.items()
    ]
    rows.append([rbtn("🎨 Atur Warna Tombol Satu-Satu", style="success", callback_data="open_btn_color_picker_0")])

    for f_key, f_label in FEATURE_LABELS.items():
        on = is_feature_on(settings, f_key)
        rows.append([
            rbtn(f"{'✅' if on else '❌'} {f_label}", style="primary" if on else "danger", callback_data=f"toggle_feat_{f_key}")
        ])

    def txt_btn_label(key: str) -> str:
        is_custom = bool(str(settings.get(key) or "").strip())
        badge = " [Custom]" if is_custom else ""
        return f"✏️ {TEXT_LABELS[key]}{badge}"

    rows.append([
        rbtn(txt_btn_label("stock_header_text"), style="success", callback_data="edit_txt_stock_header_text"),
        rbtn(txt_btn_label("number_selected_text"), style="success", callback_data="edit_txt_number_selected_text"),
    ])
    rows.append([
        rbtn(txt_btn_label("otp_user_text"), style="primary", callback_data="edit_txt_otp_user_text"),
        rbtn(txt_btn_label("otp_group_text"), style="primary", callback_data="edit_txt_otp_group_text"),
    ])
    rows.append([rbtn(txt_btn_label("session_expired_text"), style="primary", callback_data="edit_txt_session_expired_text")])
    rows.append([rbtn("♻️ Reset Semua ke Default", style="danger", callback_data="reset_all_texts")])
    return InlineKeyboardMarkup(rows)


def build_service_keyboard(stock: list[dict]) -> InlineKeyboardMarkup:
    s = load_settings()
    svc_style = get_btn_style(s, "btn_pilih_layanan")
    counts: dict[str, int] = {svc: 0 for svc in load_services_list()}
    for item in stock:
        if not isinstance(item, dict):
            continue
        srv = normalize_service_name(item.get("service", "SMS Service"))
        counts[srv] = counts.get(srv, 0) + 1

    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for svc, cnt in counts.items():
        row.append(rbtn(f"{service_icon(svc)} {svc} ({cnt})", style=svc_style, callback_data=f"sel_srv_{svc}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return InlineKeyboardMarkup(rows)


def build_country_keyboard(service_name: str, filtered_stock: list[dict]) -> InlineKeyboardMarkup:
    s = load_settings()
    cty_style = get_btn_style(s, "btn_pilih_negara")
    country_counts: dict[str, int] = {}
    for item in filtered_stock:
        if not isinstance(item, dict):
            continue
        if not item_matches_service(item, service_name):
            continue
        key = f"{item.get('flag', '🇲🇱')} {item.get('country', 'Mali')}"
        country_counts[key] = country_counts.get(key, 0) + 1

    buttons = []
    row = []
    for c_key, cnt in country_counts.items():
        row.append(rbtn(f"{c_key} ({cnt})", style=cty_style, callback_data=f"sel_cty_{c_key}"))
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    buttons.append([rbtn("🔙 Back", style=get_btn_style(s, "btn_kembali_layanan"), callback_data="back_to_services")])
    return InlineKeyboardMarkup(buttons)


def build_delete_bucket_keyboard() -> InlineKeyboardMarkup:
    s = load_settings()
    stock = load_json(MANUAL_STOCK_FILE, [])
    buckets: dict[str, dict] = {}
    for item in stock:
        if not isinstance(item, dict):
            continue
        srv = normalize_service_name(item.get("service", "SMS Service"))
        cty = item.get("country", "Mali")
        flg = item.get("flag", "🇲🇱")
        key = f"{srv}|{cty}"
        if key not in buckets:
            buckets[key] = {"service": srv, "country": cty, "flag": flg, "count": 0}
        buckets[key]["count"] += 1

    rows = [
        [rbtn(f"🗑 {info['service']} - {info['flag']} {info['country']} ({info['count']})", style="danger", callback_data=f"del_bkt_{key}")]
        for key, info in buckets.items()
    ]
    rows.append([rbtn("❌ Batal", style=get_btn_style(s, "btn_batal"), callback_data="del_bkt_cancel")])
    return InlineKeyboardMarkup(rows)


# ==================== 7. FORCE JOIN & COMMANDS ====================


async def is_user_member(bot, user_id: int, channel) -> bool:
    try:
        member = await bot.get_chat_member(chat_id=channel, user_id=user_id)
        return member.status in ["creator", "administrator", "member"]
    except Exception:
        return False


def get_force_join_targets(settings: dict) -> list[dict]:
    targets = settings.get("force_join_targets")
    return targets if isinstance(targets, list) and targets else DEFAULT_FORCE_JOIN_TARGETS


async def check_force_sub(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    uid = update.effective_user.id
    if is_admin(uid):
        return True

    settings = load_settings()
    if not settings.get("force_join_enabled", True):
        return True

    not_joined = []
    for item in get_force_join_targets(settings):
        chat_ref = parse_chat_id(item.get("chat_id", ""))
        if chat_ref is None:
            continue
        if not await is_user_member(context.bot, uid, chat_ref):
            not_joined.append(item)

    if not_joined:
        buttons = []
        for item in not_joined:
            label = item.get("label") or str(item.get("chat_id"))
            url = str(item.get("url") or "").strip()
            if url.startswith(("http://", "https://")):
                buttons.append([rbtn(f"📢 {label}", style="danger", url=url)])
        buttons.append([rbtn("🔄 Refresh", style="primary", callback_data="check_join")])

        msg = (
            "🔒 <b>Channel Join Required!</b>\n\n"
            "Silakan gabung ke channel & grup resmi di bawah ini terlebih dahulu, lalu tekan <b>Refresh</b>:"
        )
        markup = InlineKeyboardMarkup(buttons)
        if update.message:
            await update.message.reply_text(msg, parse_mode="HTML", reply_markup=markup)
        elif update.callback_query:
            try:
                await update.callback_query.message.edit_text(msg, parse_mode="HTML", reply_markup=markup)
            except Exception:
                await update.callback_query.message.reply_text(msg, parse_mode="HTML", reply_markup=markup)
        return False

    return True


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    uid = update.effective_user.id if update.effective_user else None
    touch_user_activity(uid)

    if not await check_force_sub(update, context):
        return

    users_db = load_json(USER_DATA_FILE, {})
    is_new = str(uid) not in users_db
    user_data = get_user(uid, update.effective_user.username, update.effective_user.full_name)

    if context.args and is_new:
        referrer_id = str(context.args[0])
        if referrer_id != str(uid) and referrer_id in users_db:
            user_data["referred_by"] = referrer_id
            users_db[referrer_id]["referrals"] = users_db[referrer_id].get("referrals", 0) + 1
            save_json(USER_DATA_FILE, users_db)
            try:
                await context.bot.send_message(
                    int(referrer_id),
                    f"🎁 <b>Referral Baru!</b>\n\nUser: {html.escape(update.effective_user.full_name or 'N/A')}",
                    parse_mode="HTML",
                )
            except Exception:
                pass

    settings = load_settings()
    md_data = load_menu_design_data()
    if has_custom_menu_override("start", md_data):
        start_txt = render_menu_design_text("start", data=md_data) or render_body_text(settings.get("welcome_message") or "")
        custom_kb = build_custom_inline_keyboard("start", md_data)
        await update.message.reply_text(
            start_txt,
            parse_mode="HTML",
            reply_markup=custom_kb if custom_kb else main_keyboard(uid),
        )
        if custom_kb:
            await update.message.reply_text("👇 Menu Navigasi:", reply_markup=main_keyboard(uid))
        return

    welcome_rendered = render_body_text(settings.get("welcome_message") or "")
    await update.message.reply_text(
        welcome_rendered,
        parse_mode="HTML",
        reply_markup=main_keyboard(uid),
    )


async def cmd_menu_design(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user:
        touch_user_activity(update.effective_user.id)
    if not update.effective_user or not is_admin(update.effective_user.id):
        return
    await update.message.reply_text(
        f"{PEM['gear']} <b>MENU DESIGN & PREMIUM EMOJI EDITOR</b>\n\nPilih menu yang ingin diatur:",
        parse_mode="HTML",
        reply_markup=menu_design_list_keyboard(),
    )


async def cmd_warna_tombol(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user:
        touch_user_activity(update.effective_user.id)
    if not update.effective_user or not is_admin(update.effective_user.id):
        return
    await update.message.reply_text(
        "🎨 <b>ATUR WARNA TOMBOL SATU-SATU</b>\n\nPilih tombol yang ingin kamu ubah warnanya:",
        parse_mode="HTML",
        reply_markup=individual_button_color_keyboard(load_settings(), page=0),
    )


async def cmd_cek_api(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user:
        touch_user_activity(update.effective_user.id)
    if update.effective_user and is_admin(update.effective_user.id):
        await run_api_check_and_reply(update.message)


async def cmd_set_token(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user:
        touch_user_activity(update.effective_user.id)
    if not update.effective_user or not is_admin(update.effective_user.id):
        return
    context.user_data["admin_edit_mode"] = "tw_api_key"
    await update.message.reply_text(
        "🔑 <b>ATUR API KEY THIRDWAVE</b>\nSilakan kirimkan API Key ThirdWave (<code>tw_...</code>) Anda ke chat ini.",
        parse_mode="HTML",
        reply_markup=cancel_keyboard(),
    )


# ==================== 8. MESSAGE & ADMIN HANDLER ====================


async def handle_admin_edit_input(update: Update, context: ContextTypes.DEFAULT_TYPE, edit_mode: str, raw_text: str) -> None:
    settings = load_settings()

    if edit_mode == "md_edit_text":
        mkey = context.user_data.get("md_target_key") or "start"
        context.user_data["admin_edit_mode"] = None
        context.user_data.pop("md_target_key", None)

        md_data = load_menu_design_data()
        if raw_text.strip().lower() == "reset":
            md_data["custom_messages"][mkey]["text"] = DEFAULT_CUSTOM_MESSAGES.get(mkey, {}).get("text", "")
        else:
            prem_html = extract_premium_html_from_message(update.message)
            md_data["custom_messages"][mkey]["text"] = prem_html
        save_menu_design_data(md_data)

        preview_html = render_menu_design_text(mkey, data=md_data)
        await update.message.reply_text(
            f"✅ <b>{html.escape(MENU_DESIGN_LABELS.get(mkey, mkey))}</b> disimpan!\n\n<b>Preview:</b>\n{preview_html}",
            parse_mode="HTML",
            reply_markup=menu_edit_options_keyboard(mkey),
        )
        return

    if edit_mode == "md_add_btn":
        mkey = context.user_data.get("md_target_key") or "start"
        context.user_data["admin_edit_mode"] = None
        context.user_data.pop("md_target_key", None)

        if "|" not in raw_text:
            await update.message.reply_text(
                "❌ Format salah! Gunakan: <code>Nama Tombol | callback_atau_url</code>",
                parse_mode="HTML",
                reply_markup=admin_main_keyboard(),
            )
            return

        label, target = [p.strip() for p in raw_text.split("|", 1)]
        if not label or not target:
            await update.message.reply_text("❌ Nama tombol dan target tidak boleh kosong.", reply_markup=admin_main_keyboard())
            return

        btn_obj = {"text": label, "style": "primary"}
        if target.startswith(("http://", "https://")):
            btn_obj["url"] = target
        else:
            btn_obj["callback_data"] = target

        md_data = load_menu_design_data()
        md_data["custom_messages"].setdefault(mkey, {"text": "", "buttons": []})
        md_data["custom_messages"][mkey].setdefault("buttons", []).append([btn_obj])
        save_menu_design_data(md_data)

        await update.message.reply_text(
            f"✅ Tombol <b>{html.escape(label)}</b> ditambahkan ke <code>{html.escape(mkey)}</code>!",
            parse_mode="HTML",
            reply_markup=menu_buttons_list_keyboard(mkey, md_data),
        )
        return

    if edit_mode == "add_service":
        context.user_data["admin_edit_mode"] = None
        ok, svc_name, msg_txt = add_custom_service(raw_text)
        prefix = "✅" if ok else "⚠️"
        await update.message.reply_text(
            f"{prefix} {msg_txt}",
            parse_mode="HTML",
            reply_markup=admin_main_keyboard(),
        )
        return

    if edit_mode in DEFAULT_TEXT_TEMPLATES:
        context.user_data["admin_edit_mode"] = None
        new_val = "" if raw_text.strip().lower() == "reset" else extract_premium_html_from_message(update.message)
        settings[edit_mode] = new_val
        save_settings(settings)
        preview_txt = new_val if new_val.strip() else DEFAULT_TEXT_TEMPLATES[edit_mode] or "(Mengikuti header tema aktif)"
        await update.message.reply_text(
            f"✅ <b>{html.escape(TEXT_LABELS.get(edit_mode, edit_mode))}</b> berhasil disimpan!\n\n"
            f"<b>Preview:</b>\n<code>{html.escape(preview_txt)}</code>",
            parse_mode="HTML",
            reply_markup=admin_main_keyboard(),
        )
        return

    if edit_mode == "blacklist_prefix":
        context.user_data["admin_edit_mode"] = None
        tokens = [re.sub(r"\D", "", t) for t in re.split(r"[\s,;]+", raw_text.strip()) if len(re.sub(r"\D", "", t)) >= 3]
        if not tokens:
            await update.message.reply_text("❌ Masukkan minimal 1 prefix angka (3-10 digit).", reply_markup=admin_system_config_keyboard())
            return

        cur_bl = load_blacklisted_prefixes()
        cur_set = set(cur_bl)
        added_bl: list[str] = []
        removed_bl: list[str] = []

        for tok in tokens:
            if tok in cur_set:
                cur_set.remove(tok)
                removed_bl.append(tok)
            else:
                cur_set.add(tok)
                added_bl.append(tok)

        updated_bl = save_blacklisted_prefixes(list(cur_set))
        purged_stock, purged_active = purge_blacklisted_stock_and_active(updated_bl)
        bl_display = ", ".join(f"<code>{html.escape(p)}</code>" for p in updated_bl) or "<i>Kosong</i>"

        await update.message.reply_text(
            f"🚫 <b>BLACKLIST PREFIX DIPERBARUI</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"➕ Ditambahkan: <code>{len(added_bl)}</code> | ➖ Dihapus: <code>{len(removed_bl)}</code>\n"
            f"🗑 Stok dibersihkan: <code>{purged_stock}</code> | Aktif dibersihkan: <code>{purged_active}</code>\n"
            f"📋 <b>Daftar Prefix Aktif ({len(updated_bl)}):</b> {bl_display}",
            parse_mode="HTML",
            reply_markup=admin_system_config_keyboard(),
        )
        return

    if edit_mode == "release_active_num":
        context.user_data["admin_edit_mode"] = None
        target_nums = {
            normalize_number(t)
            for t in re.split(r"[\s,;]+", raw_text)
            if len(normalize_number(t)) >= 7
        }
        active_nums = load_json(ACTIVE_NUMBERS_FILE, {})
        if not isinstance(active_nums, dict) or not target_nums:
            await update.message.reply_text("❌ Nomor aktif tidak ditemukan atau format tidak valid.", reply_markup=admin_active_numbers_keyboard())
            return

        to_return: list[tuple[str, dict]] = []
        for k in list(active_nums.keys()):
            if normalize_number(k) in target_nums:
                info = active_nums.pop(k, {})
                to_return.append((k, info if isinstance(info, dict) else {}))

        save_json(ACTIVE_NUMBERS_FILE, active_nums)
        returned_cnt = return_numbers_to_stock(to_return, reason="admin_released")
        await update.message.reply_text(
            f"🔓 <b>NOMOR AKTIF DILEPAS</b>\n"
            f"• Dilepas dari aktif: <code>{len(to_return)}</code> nomor\n"
            f"• Dikembalikan ke stok: <code>{returned_cnt}</code> nomor",
            parse_mode="HTML",
            reply_markup=admin_active_numbers_keyboard(),
        )
        return

    if edit_mode == "manual_del_stock":
        context.user_data["admin_edit_mode"] = None
        target_nums = {
            normalize_number(t)
            for t in re.split(r"[\s,;]+", raw_text)
            if len(normalize_number(t)) >= 7
        }
        if not target_nums:
            await update.message.reply_text("❌ Tidak ada format nomor valid yang terdeteksi.", reply_markup=admin_main_keyboard())
            return

        stock = load_json(MANUAL_STOCK_FILE, [])
        deleted_items = [i for i in stock if normalize_number(i.get("number", "")) in target_nums]
        remaining_stock = [i for i in stock if normalize_number(i.get("number", "")) not in target_nums]
        save_json(MANUAL_STOCK_FILE, remaining_stock)

        active_nums = load_json(ACTIVE_NUMBERS_FILE, {})
        removed_active = 0
        if isinstance(active_nums, dict):
            for k in list(active_nums.keys()):
                if normalize_number(k) in target_nums:
                    active_nums.pop(k, None)
                    removed_active += 1
            if removed_active:
                save_json(ACTIVE_NUMBERS_FILE, active_nums)

        buckets_to_check = {(normalize_service_name(i.get("service", "SMS Service")), i.get("country", "Mali")) for i in deleted_items}
        for svc, cty in buckets_to_check:
            await cleanup_depleted_stock_files(context.bot, svc, cty)

        for svc, cty in buckets_to_check:
            await check_and_notify_low_stock(context.bot, svc, cty)
        if not buckets_to_check:
            await check_and_notify_low_stock(context.bot)

        deleted_display = ", ".join(f"<code>+{normalize_number(i.get('number', ''))}</code>" for i in deleted_items) or "-"
        await update.message.reply_text(
            f"🗑 <b>HAPUS NOMOR SELESAI</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"✅ Dihapus dari stok: <code>{len(deleted_items)}</code> nomor\n"
            f"📞 Nomor terhapus: {deleted_display}\n"
            f"🧹 Dihapus dari nomor aktif: <code>{removed_active}</code>\n"
            f"📦 Sisa stok sekarang: <code>{len(remaining_stock)}</code> nomor",
            parse_mode="HTML",
            reply_markup=admin_main_keyboard(),
        )
        return

    if edit_mode == "manual_add_stock":
        selected_service = context.user_data.get("pending_stock_service")
        if not selected_service:
            await update.message.reply_text("📦 <b>Pilih layanan tujuan terlebih dahulu:</b>", parse_mode="HTML", reply_markup=add_service_choice_keyboard())
            return

        selected_service = normalize_service_name(selected_service)
        context.user_data["admin_edit_mode"] = None
        context.user_data.pop("pending_stock_service", None)

        res_ing = ingest_numbers_to_stock(raw_text, selected_service)
        added_numbers = res_ing["added"]
        first_flag, first_region = get_country_info(added_numbers[0]) if added_numbers else ("🌐", "Global")
        await update.message.reply_text(
            f"✅ <b>RINGKASAN TAMBAH STOK ({html.escape(selected_service)})</b>\n"
            f"• Masuk ke stok: <code>{len(added_numbers)}</code> nomor\n"
            f"• Otomatis ter-sortir prefix: <code>{res_ing['auto_routed']}</code> nomor\n"
            f"• Ditolak (blacklist prefix): <code>{res_ing['blacklisted']}</code>\n"
            f"• Dilewati (duplikat stok): <code>{res_ing['dup_stock']}</code>\n"
            f"• Dilewati (sedang aktif): <code>{res_ing['dup_active']}</code>\n"
            f"📦 Total stok tersedia: <code>{res_ing['total_stock']}</code> nomor",
            parse_mode="HTML",
            reply_markup=admin_main_keyboard(),
        )
        await notify_stock_added(context.bot, selected_service, first_flag, first_region, added_numbers, None)
        return

    context.user_data["admin_edit_mode"] = None
    clean_input = raw_text.strip()

    if edit_mode == "stock_channel_id":
        settings["stock_channel_id"] = clean_input
        save_settings(settings)
        await update.message.reply_text(f"✅ ID Channel Stok diatur ke: <code>{html.escape(clean_input)}</code>", parse_mode="HTML", reply_markup=admin_system_config_keyboard())
    elif edit_mode == "otp_group_url":
        settings["otp_group_url"] = clean_input
        save_settings(settings)
        await update.message.reply_text(f"✅ Link OTP Group diperbarui: <code>{html.escape(clean_input)}</code>", parse_mode="HTML", reply_markup=admin_system_config_keyboard())
    elif edit_mode == "tw_base_url":
        settings["tw_base_url"] = clean_input.rstrip("/")
        save_settings(settings)
        await update.message.reply_text("✅ Base URL ThirdWave berhasil diperbarui!", reply_markup=admin_system_config_keyboard())
    elif edit_mode == "tw_api_key":
        global TW_AUTH_NOTIFIED
        tok_val = "" if clean_input.lower() in ("-", "off", "none", "null") else clean_input
        settings["tw_api_key"] = tok_val
        save_settings(settings)
        TW_AUTH_NOTIFIED = False
        await update.message.reply_text(
            f"✅ API Key ThirdWave diperbarui: <code>{html.escape(mask_token(tok_val))}</code>",
            parse_mode="HTML",
            reply_markup=admin_main_keyboard(),
        )
    elif edit_mode == "tw_sender_id":
        val = "" if clean_input.lower() in ("-", "off", "none", "null", "kosong") else clean_input
        settings["tw_sender_id"] = val
        save_settings(settings)
        await update.message.reply_text(
            f"✅ Filter <code>sender_id</code> diatur ke: <code>{html.escape(val or 'Semua')}</code>",
            parse_mode="HTML",
            reply_markup=admin_system_config_keyboard(),
        )
    elif edit_mode == "tw_range_name":
        val = "" if clean_input.lower() in ("-", "off", "none", "null", "kosong") else clean_input
        settings["tw_range_name"] = val
        save_settings(settings)
        await update.message.reply_text(
            f"✅ Filter <code>range_name</code> diatur ke: <code>{html.escape(val or 'Semua')}</code>",
            parse_mode="HTML",
            reply_markup=admin_system_config_keyboard(),
        )
    elif edit_mode == "otp_channel":
        settings["otp_group_id"] = clean_input
        save_settings(settings)
        await update.message.reply_text(f"✅ ID Channel OTP diatur ke: <code>{clean_input}</code>", parse_mode="HTML", reply_markup=admin_system_config_keyboard())
    elif edit_mode == "daily_request_limit":
        try:
            lim = max(1, int(float(clean_input)))
            settings["daily_request_limit"] = lim
            save_settings(settings)
            await update.message.reply_text(f"✅ Limit harian ambil nomor diatur ke: <code>{lim}x / 24 jam</code>", parse_mode="HTML", reply_markup=admin_system_config_keyboard())
        except Exception:
            await update.message.reply_text("❌ Masukkan angka bulat yang valid (contoh: 10).", reply_markup=admin_system_config_keyboard())
    elif edit_mode == "numbers_per_request":
        try:
            batch_val = max(1, min(50, int(float(clean_input))))
            settings["numbers_per_request"] = batch_val
            save_settings(settings)
            await update.message.reply_text(f"✅ Jumlah nomor per request diatur ke: <code>{batch_val} nomor</code>", parse_mode="HTML", reply_markup=admin_system_config_keyboard())
        except Exception:
            await update.message.reply_text("❌ Masukkan angka bulat yang valid (contoh: 5).", reply_markup=admin_system_config_keyboard())
    elif edit_mode == "low_stock_threshold":
        try:
            thresh_val = max(0, int(float(clean_input)))
            settings["low_stock_threshold"] = thresh_val
            save_settings(settings)
            status_txt = f"<code>{thresh_val} nomor</code>" if thresh_val > 0 else "<code>Nonaktif (0)</code>"
            await update.message.reply_text(f"⚠️ Batas stok menipis diatur ke: {status_txt}", parse_mode="HTML", reply_markup=admin_system_config_keyboard())
        except Exception:
            await update.message.reply_text("❌ Masukkan angka bulat >= 0 (contoh: 10).", reply_markup=admin_system_config_keyboard())
    elif edit_mode == "stock_expiry_hours":
        try:
            exp_h = max(0, int(float(clean_input)))
            settings["stock_expiry_hours"] = exp_h
            save_settings(settings)
            status_txt = f"<code>{exp_h} jam</code>" if exp_h > 0 else "<code>Hanya Cek Panel (0)</code>"
            await update.message.reply_text(f"⏳ Batas kadaluarsa stok diatur ke: {status_txt}", parse_mode="HTML", reply_markup=admin_system_config_keyboard())
        except Exception:
            await update.message.reply_text("❌ Masukkan angka jam >= 0 (contoh: 24).", reply_markup=admin_system_config_keyboard())
    elif edit_mode == "cooldown":
        settings["cooldown_time"] = float(clean_input)
        save_settings(settings)
        await update.message.reply_text("✅ Cooldown diperbarui!", reply_markup=admin_system_config_keyboard())
    elif edit_mode == "welcome":
        settings["welcome_message"] = extract_premium_html_from_message(update.message)
        save_settings(settings)
        await update.message.reply_text("✅ Pesan Sambutan diperbarui!", reply_markup=admin_notice_bcast_keyboard())
    elif edit_mode == "support":
        settings["support_username"] = clean_input.replace("@", "")
        save_settings(settings)
        await update.message.reply_text("✅ Username Support diperbarui!", reply_markup=admin_notice_bcast_keyboard())
    elif edit_mode == "search_username":
        uname = clean_input.lstrip("@").lower()
        users = load_json(USER_DATA_FILE, {})
        matches = [
            f"• ID: <code>{k}</code> | @{html.escape(str(v.get('username') or '-'))} | Nama: {html.escape(str(v.get('full_name') or '-'))}"
            for k, v in users.items()
            if isinstance(v, dict) and uname in str(v.get("username") or "").lower()
        ]
        await update.message.reply_text(
            "🔍 <b>HASIL PENCARIAN USERNAME</b>\n\n" + ("\n".join(matches[:20]) if matches else "<i>Tidak ditemukan.</i>"),
            parse_mode="HTML",
            reply_markup=admin_user_management_keyboard(),
        )
    elif edit_mode == "ban_user":
        msg = f"✅ User {clean_input} dibanned!" if ban_user(clean_input) else "❌ User sudah dibanned sebelumnya!"
        await update.message.reply_text(msg, reply_markup=admin_user_management_keyboard())
    elif edit_mode == "unban_user":
        msg = f"✅ User {clean_input} di-unban!" if unban_user(clean_input) else "❌ User tidak ada dalam daftar banned!"
        await update.message.reply_text(msg, reply_markup=admin_user_management_keyboard())
    elif edit_mode == "direct_msg":
        parts = clean_input.split(maxsplit=1)
        if len(parts) == 2 and parts[0].isdigit():
            try:
                await context.bot.send_message(int(parts[0]), f"💬 <b>PESAN DARI ADMIN:</b>\n\n{render_body_text(parts[1])}", parse_mode="HTML")
                await update.message.reply_text("✅ Pesan terkirim!", reply_markup=admin_user_management_keyboard())
            except Exception as e:
                await update.message.reply_text(f"❌ Gagal: {e}", reply_markup=admin_user_management_keyboard())
        else:
            await update.message.reply_text("❌ Format: USER_ID PESAN", reply_markup=admin_user_management_keyboard())
    elif edit_mode in ("broadcast_all", "broadcast_active"):
        source_keys = load_json(USER_DATA_FILE, {}).keys() if edit_mode == "broadcast_all" else load_json(STATS_FILE, {}).keys()
        label = "SEMUA USER" if edit_mode == "broadcast_all" else "USER AKTIF"
        bcast_body = render_body_text(extract_premium_html_from_message(update.message))
        succ, fail = 0, 0
        progress = await update.message.reply_text(f"📢 Broadcast ke {label} sedang dikirim...")
        for u_id in source_keys:
            try:
                await context.bot.send_message(int(u_id), f"📢 <b>PENGUMUMAN:</b>\n\n{bcast_body}", parse_mode="HTML")
                succ += 1
            except Exception:
                fail += 1
            await asyncio.sleep(0.04)
        await progress.edit_text(f"✅ Broadcast {label} Selesai!\nBerhasil: {succ} | Gagal: {fail}")


async def handle_admin_menu_button(update: Update, context: ContextTypes.DEFAULT_TYPE, text: str) -> bool:
    if text in ("PANEL ADMIN", "⚙️ PANEL ADMIN"):
        await update.message.reply_text("⚙️ <b>PANEL KONTROL ADMIN</b>", parse_mode="HTML", reply_markup=admin_main_keyboard())
    elif text in ("🎨 MENU DESIGN", "MENU DESIGN"):
        await update.message.reply_text(
            f"{PEM['gear']} <b>MENU DESIGN & PREMIUM EMOJI EDITOR</b>\n\nPilih menu yang ingin diatur:",
            parse_mode="HTML",
            reply_markup=menu_design_list_keyboard(),
        )
    elif text in ("🎨 WARNA TOMBOL", "WARNA TOMBOL"):
        await update.message.reply_text(
            "🎨 <b>ATUR WARNA TOMBOL SATU-SATU</b>\n\nPilih tombol yang ingin kamu ubah warnanya:",
            parse_mode="HTML",
            reply_markup=individual_button_color_keyboard(load_settings(), page=0),
        )
    elif text in ("⚙️ SISTEM", "⚙️ KONFIGURASI SISTEM"):
        await update.message.reply_text("⚙️ <b>KONFIGURASI SISTEM</b>", parse_mode="HTML", reply_markup=admin_system_config_keyboard())
    elif text == "➕ TAMBAH LAYANAN":
        context.user_data["admin_edit_mode"] = "add_service"
        svcs = load_services_list()
        svc_list_txt = ", ".join(f"<code>{html.escape(s)}</code>" for s in svcs)
        await update.message.reply_text(
            f"➕ <b>TAMBAH LAYANAN BARU</b>\n"
            f"Layanan aktif saat ini: {svc_list_txt}\n\n"
            f"Kirimkan nama layanan baru (contoh: <code>TikTok</code> atau <code>Instagram</code>):",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
    elif text == "🗑 HAPUS LAYANAN":
        custom_svcs = [s for s in load_services_list() if s not in DEFAULT_SERVICES]
        if not custom_svcs:
            await update.message.reply_text(
                "⚠️ Tidak ada layanan tambahan yang bisa dihapus.",
                parse_mode="HTML",
                reply_markup=admin_main_keyboard(),
            )
            return True
        await update.message.reply_text(
            "🗑 <b>PILIH LAYANAN YANG INGIN DIHAPUS:</b>",
            parse_mode="HTML",
            reply_markup=delete_service_choice_keyboard(),
        )
    elif text == "📞 NOMOR AKTIF":
        settings = load_settings()
        active_nums = load_json(ACTIVE_NUMBERS_FILE, {})
        cnt = len(active_nums) if isinstance(active_nums, dict) else 0
        reclaim_state = "AKTIF (15m)" if settings.get("auto_reclaim_enabled", True) else "NONAKTIF"
        await update.message.reply_text(
            f"📞 <b>KELOLA NOMOR AKTIF</b>\nSedang menunggu OTP: <code>{cnt}</code> nomor\nAuto-tarik 15m: <b>{reclaim_state}</b>",
            parse_mode="HTML",
            reply_markup=admin_active_numbers_keyboard(),
        )
    elif text in ("🔁 AUTO-TARIK 15M", "🔁 TOGGLE AUTO-TARIK 15M"):
        settings = load_settings()
        new_state = not settings.get("auto_reclaim_enabled", True)
        settings["auto_reclaim_enabled"] = new_state
        save_settings(settings)
        await update.message.reply_text(
            f"🔁 Auto-tarik nomor idle 15 menit sekarang: <b>{'AKTIF' if new_state else 'NONAKTIF'}</b>",
            parse_mode="HTML",
            reply_markup=admin_active_numbers_keyboard(),
        )
    elif text in ("🔁 AUTO-EXPIRE STOK", "🔁 TOGGLE AUTO-HAPUS KADALUARSA"):
        settings = load_settings()
        new_state = not settings.get("auto_expire_stock_enabled", True)
        settings["auto_expire_stock_enabled"] = new_state
        save_settings(settings)
        await update.message.reply_text(
            f"🔁 Auto-hapus stok kadaluarsa ThirdWave sekarang: <b>{'AKTIF' if new_state else 'NONAKTIF'}</b>",
            parse_mode="HTML",
            reply_markup=admin_system_config_keyboard(),
        )
    elif text in ("🤖 AUTO-RESTOCK TW", "🤖 TOGGLE AUTO-RESTOCK THIRDWAVE"):
        settings = load_settings()
        new_state = not settings.get("auto_restock_tw_enabled", True)
        settings["auto_restock_tw_enabled"] = new_state
        save_settings(settings)
        await update.message.reply_text(
            f"🤖 Auto-restock nomor dari ThirdWave sekarang: <b>{'AKTIF' if new_state else 'NONAKTIF'}</b>",
            parse_mode="HTML",
            reply_markup=admin_system_config_keyboard(),
        )
    elif text == "🚫 BLACKLIST PREFIX":
        context.user_data["admin_edit_mode"] = "blacklist_prefix"
        bl = load_blacklisted_prefixes()
        bl_text = ", ".join(f"<code>{html.escape(p)}</code>" for p in bl) if bl else "<i>Belum ada</i>"
        await update.message.reply_text(
            f"🚫 <b>KELOLA BLACKLIST PREFIX</b>\n"
            f"Prefix aktif saat ini: {bl_text}\n\n"
            f"Kirim prefix (bisa banyak, pisah spasi/koma). Prefix baru akan <b>ditambahkan</b>, prefix yang sudah ada akan <b>dihapus</b>:",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
    elif text in ("⏳ KADALUARSA STOK", "⏳ ATUR KADALUARSA STOK"):
        context.user_data["admin_edit_mode"] = "stock_expiry_hours"
        cur_exp = get_stock_expiry_hours()
        await update.message.reply_text(
            f"⏳ Batas kadaluarsa stok saat ini: <code>{cur_exp} jam</code> (0 = hanya cek panel)\nMasukkan batas jam kadaluarsa stok:",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
    elif text in ("🔄 SINKRON & BERSIHKAN STOK", "🔄 SINKRON STOK THIRDWAVE", "🧹 BERSIHKAN STOK / AKTIF"):
        prog = await update.message.reply_text("🔄 Menyinkronkan & membersihkan stok + nomor aktif...")
        res_sync = await sync_expired_stock_with_tw(context.bot)
        stock = load_json(MANUAL_STOCK_FILE, [])
        valid_stock = [i for i in stock if isinstance(i, dict) and normalize_number(i.get("number", ""))]
        removed_stock = len(stock) - len(valid_stock)
        save_json(MANUAL_STOCK_FILE, valid_stock)

        active_nums = load_json(ACTIVE_NUMBERS_FILE, {})
        expired_list: list[tuple[str, dict]] = []
        if isinstance(active_nums, dict):
            cutoff = datetime.now() - timedelta(hours=24)
            cleaned_active = {}
            for k, v in active_nums.items():
                keep = True
                if isinstance(v, dict) and v.get("timestamp"):
                    try:
                        if datetime.fromisoformat(v["timestamp"]) < cutoff:
                            keep = False
                    except Exception:
                        pass
                if keep:
                    cleaned_active[k] = v
                else:
                    expired_list.append((k, v if isinstance(v, dict) else {}))
            save_json(ACTIVE_NUMBERS_FILE, cleaned_active)
            return_numbers_to_stock(expired_list, reason="stale_24h_cleanup")

        total_exp = res_sync["removed_panel"] + res_sync["removed_age"] + res_sync["removed_bl"]
        await prog.edit_text(
            f"🔄 <b>SINKRON & BERSIHKAN SELESAI</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"• Stok tidak valid dihapus: <code>{removed_stock}</code>\n"
            f"• Stok kadaluarsa/blacklist dihapus: <code>{total_exp}</code>\n"
            f"• Nomor aktif >24 jam dikembalikan: <code>{len(expired_list)}</code>\n"
            f"📦 Sisa stok aktif: <code>{len(valid_stock)}</code> nomor",
            parse_mode="HTML",
        )
    elif text in ("🎯 HIT RATE", "🎯 RASIO SUKSES (HIT RATE)"):
        report_24h = build_hit_rate_report(hours=24)
        report_all = build_hit_rate_report(hours=None)
        await update.message.reply_text(
            f"{report_24h}\n\n{report_all}",
            parse_mode="HTML",
            reply_markup=admin_main_keyboard(),
        )
    elif text in ("📜 RIWAYAT TARIK", "📜 RIWAYAT TARIK NO"):
        hist = load_json(RECLAIM_HISTORY_FILE, [])
        if not isinstance(hist, list) or not hist:
            await update.message.reply_text("📭 Belum ada riwayat tarik/lepas nomor.", reply_markup=admin_active_numbers_keyboard())
            return True
        lines = ["📜 <b>RIWAYAT TARIK / LEPAS NOMOR (20 Terakhir)</b>\n"]
        for item in reversed(hist[-20:]):
            if not isinstance(item, dict):
                continue
            num_s = html.escape(str(item.get("number") or "-"))
            uid_s = html.escape(str(item.get("uid") or "-"))
            rsn_s = html.escape(str(item.get("reason") or "-"))
            ts_s = html.escape(str(item.get("timestamp") or "")[:19].replace("T", " "))
            lines.append(f"• <code>+{num_s}</code> | User: <code>{uid_s}</code> | <code>{rsn_s}</code> | <i>{ts_s}</i>")
        await update.message.reply_text("\n".join(lines), parse_mode="HTML", reply_markup=admin_active_numbers_keyboard())
    elif text in ("📋 LIHAT AKTIF", "📋 LIHAT NOMOR AKTIF"):
        active_nums = load_json(ACTIVE_NUMBERS_FILE, {})
        if not isinstance(active_nums, dict) or not active_nums:
            await update.message.reply_text("📭 Tidak ada nomor aktif saat ini.", reply_markup=admin_active_numbers_keyboard())
            return True
        now_ts = time.time()
        lines = [f"📋 <b>DAFTAR NOMOR AKTIF ({len(active_nums)})</b>\n"]
        for num_k, info in list(active_nums.items())[:25]:
            meta = info if isinstance(info, dict) else {}
            u_raw = meta.get("uid", "-")
            try:
                u_int = int(u_raw)
            except Exception:
                u_int = 0
            last_act = get_user_last_activity_ts(u_int, meta) if u_int else 0.0
            idle_sec = max(0, int(now_ts - last_act)) if last_act > 0 else USER_IDLE_EXPIRE_SECONDS
            rem_sec = max(0, int(USER_IDLE_EXPIRE_SECONDS - idle_sec))
            lines.append(f"• <code>+{html.escape(str(num_k))}</code> | User: <code>{html.escape(str(u_raw))}</code> | Sisa idle: <code>{rem_sec // 60}m {rem_sec % 60}s</code>")
        await update.message.reply_text("\n".join(lines), parse_mode="HTML", reply_markup=admin_active_numbers_keyboard())
    elif text in ("🔓 LEPAS NOMOR", "🔓 LEPAS NOMOR AKTIF"):
        context.user_data["admin_edit_mode"] = "release_active_num"
        await update.message.reply_text("🔓 Masukkan nomor aktif yang ingin dilepas & dikembalikan ke stok:", reply_markup=cancel_keyboard())
    elif text in ("🧹 BERSIHKAN AKTIF", "🧹 BERSIHKAN SEMUA AKTIF"):
        active_nums = load_json(ACTIVE_NUMBERS_FILE, {})
        if not isinstance(active_nums, dict) or not active_nums:
            await update.message.reply_text("📭 Tidak ada nomor aktif untuk dibersihkan.", reply_markup=admin_active_numbers_keyboard())
            return True
        entries = [(k, v if isinstance(v, dict) else {}) for k, v in active_nums.items()]
        save_json(ACTIVE_NUMBERS_FILE, {})
        returned_cnt = return_numbers_to_stock(entries, reason="admin_clear_all")
        await update.message.reply_text(
            f"🧹 <b>SEMUA NOMOR AKTIF DIBERSIHKAN</b>\n• Dilepas: <code>{len(entries)}</code> nomor\n• Kembali ke stok: <code>{returned_cnt}</code> nomor",
            parse_mode="HTML",
            reply_markup=admin_active_numbers_keyboard(),
        )
    elif text == "💾 BACKUP & LOG":
        await update.message.reply_text("💾 <b>BACKUP DATA & LOG ERROR</b>", parse_mode="HTML", reply_markup=admin_backup_log_keyboard())
    elif text in ("📦 BACKUP JSON", "📦 BACKUP FILE JSON"):
        backup_files = [
            SETTINGS_FILE,
            MENU_DESIGN_FILE,
            MANUAL_STOCK_FILE,
            SERVICES_FILE,
            PREFIX_RULES_FILE,
            BLACKLIST_PREFIX_FILE,
            ACTIVE_NUMBERS_FILE,
            USER_DATA_FILE,
            RECLAIM_HISTORY_FILE,
        ]
        sent = 0
        for fname in backup_files:
            if os.path.exists(fname):
                try:
                    with open(fname, "rb") as f:
                        await update.message.reply_document(io.BytesIO(f.read()), filename=fname, caption=f"💾 Backup <code>{html.escape(fname)}</code>", parse_mode="HTML")
                    sent += 1
                    await asyncio.sleep(0.1)
                except Exception as e:
                    log_error("backup_file_json", e)
        await update.message.reply_text(f"✅ Backup selesai dikirim ({sent} file).", reply_markup=admin_backup_log_keyboard())
    elif text in ("📄 LOG ERROR", "📄 LIHAT LOG ERROR"):
        if not os.path.exists(ERROR_LOG_FILE):
            await update.message.reply_text("📭 File log error belum ada.", reply_markup=admin_backup_log_keyboard())
            return True
        try:
            with open(ERROR_LOG_FILE, "r", encoding="utf-8", errors="ignore") as f:
                tail_lines = f.readlines()[-25:]
            log_snippet = "".join(tail_lines).strip() or "(Kosong)"
            await update.message.reply_text(
                f"📄 <b>LOG ERROR TERAKHIR ({ERROR_LOG_FILE})</b>\n\n<code>{html.escape(log_snippet[-3500:])}</code>",
                parse_mode="HTML",
                reply_markup=admin_backup_log_keyboard(),
            )
        except Exception as e:
            await update.message.reply_text(f"❌ Gagal baca log: {html.escape(str(e))}", reply_markup=admin_backup_log_keyboard())
    elif text in ("👥 USER & BANNED", "👥 MANAJEMEN USER"):
        await update.message.reply_text("👥 <b>MANAJEMEN USER & BANNED</b>", parse_mode="HTML", reply_markup=admin_user_management_keyboard())
    elif text == "📢 BROADCAST":
        await update.message.reply_text("📢 <b>PENGUMUMAN & BROADCAST</b>", parse_mode="HTML", reply_markup=admin_notice_bcast_keyboard())
    elif text in ("🎨 TEMA & TEKS", "🎨 TEMA & WARNA"):
        await update.message.reply_text(
            "🎨 <b>TEMA WARNA, FITUR & EDIT TEKS BOT</b>",
            parse_mode="HTML",
            reply_markup=theme_and_text_keyboard(),
        )
    elif text in ("🔗 LINK OTP GROUP", "🔗 ATUR LINK OTP GROUP"):
        context.user_data["admin_edit_mode"] = "otp_group_url"
        cur = load_settings().get("otp_group_url", "")
        await update.message.reply_text(f"🔗 Link OTP Group saat ini: <code>{html.escape(cur)}</code>\n\nMasukkan link grup tujuan baru:", parse_mode="HTML", reply_markup=cancel_keyboard())
    elif text in ("📢 CHANNEL STOK", "📢 ATUR CHANNEL STOK"):
        context.user_data["admin_edit_mode"] = "stock_channel_id"
        cur = load_settings().get("stock_channel_id", "")
        await update.message.reply_text(f"📢 Channel Stok saat ini: <code>{html.escape(cur or '-')}</code>\n\nMasukkan ID Channel stok tujuan:", parse_mode="HTML", reply_markup=cancel_keyboard())
    elif text in ("🔑 ATUR API KEY TW", "🔑 ATUR API KEY THIRDWAVE"):
        context.user_data["admin_edit_mode"] = "tw_api_key"
        cur_t = mask_token(get_tw_api_key())
        await update.message.reply_text(
            f"🔑 API Key ThirdWave saat ini: <code>{html.escape(cur_t)}</code>\nMasukkan API Key baru (atau ketik <code>off</code> untuk menghapus):",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
    elif text in ("🏷 SENDER ID", "🏷 ATUR SENDER ID"):
        context.user_data["admin_edit_mode"] = "tw_sender_id"
        cur_s = load_settings().get("tw_sender_id", "")
        await update.message.reply_text(
            f"🏷 Filter <code>sender_id</code> saat ini: <code>{html.escape(cur_s or 'Semua')}</code>\nMasukkan awalan ID pengirim (atau ketik <code>off</code> untuk semua):",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
    elif text in ("🗺 RENTANG (RANGE)", "🗺 ATUR NAMA RENTANG"):
        context.user_data["admin_edit_mode"] = "tw_range_name"
        cur_r = load_settings().get("tw_range_name", "")
        await update.message.reply_text(
            f"🗺 Filter <code>range_name</code> saat ini: <code>{html.escape(cur_r or 'Semua')}</code>\nMasukkan awalan nama rentang (atau ketik <code>off</code> untuk semua):",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
    elif text in ("📡 CEK & PING API TW", "🔑 CEK API THIRDWAVE", "📡 PING THIRDWAVE API"):
        await run_api_check_and_reply(update.message)
    elif text in ("📥 EXPORT STOK", "📥 EXPORT STOK .TXT"):
        stock = load_json(MANUAL_STOCK_FILE, [])
        if not stock:
            await update.message.reply_text("❌ Stok nomor saat ini kosong.", reply_markup=admin_main_keyboard())
            return True
        lines = [f"+{normalize_number(i.get('number', ''))}" for i in stock if normalize_number(i.get("number", ""))]
        bio = io.BytesIO(("\n".join(lines) + "\n").encode("utf-8"))
        bio.name = f"Sisa_Stok_{len(lines)}_Nomor.txt"
        await update.message.reply_document(bio, caption=f"📥 <b>EXPORT SISA STOK</b>\nTotal nomor: <code>{len(lines)}</code>", parse_mode="HTML", reply_markup=admin_main_keyboard())
    elif text in ("📈 STATISTIK & REKAP", "📈 STATISTIK RINGKAS", "📊 REKAP HARIAN"):
        active_nums = load_json(ACTIVE_NUMBERS_FILE, {})
        stock = load_json(MANUAL_STOCK_FILE, [])
        svc_cnt: dict[str, int] = {svc: 0 for svc in load_services_list()}
        for item in stock:
            s = normalize_service_name(item.get("service", "SMS Service"))
            svc_cnt[s] = svc_cnt.get(s, 0) + 1
        svc_lines = "\n".join(f"• {html.escape(k)}: <code>{v}</code>" for k, v in svc_cnt.items())
        a_stat, a_detail = await verify_tw_api_live()
        recap_24h = build_daily_admin_recap(f"{a_stat} ({a_detail})")
        await update.message.reply_text(
            f"📈 <b>STATISTIK RINGKAS BOT</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"👥 <b>Total User:</b> <code>{len(get_all_user_ids())}</code>\n"
            f"📞 <b>Nomor Aktif:</b> <code>{len(active_nums) if isinstance(active_nums, dict) else 0}</code>\n"
            f"📦 <b>Total Stok:</b> <code>{len(stock)}</code>\n"
            f"{svc_lines}\n\n{recap_24h}",
            parse_mode="HTML",
            reply_markup=admin_main_keyboard(),
        )
    elif text == "🗑 HAPUS NOMOR":
        context.user_data["admin_edit_mode"] = "manual_del_stock"
        await update.message.reply_text("🗑 <b>HAPUS NOMOR SPESIFIK</b>\n\nKirimkan nomor yang ingin dihapus (pisahkan spasi/baris):", parse_mode="HTML", reply_markup=cancel_keyboard())
    elif text in ("🗂 HAPUS REGION", "🗂 HAPUS STOK REGION/LAYANAN"):
        if not load_json(MANUAL_STOCK_FILE, []):
            await update.message.reply_text("❌ Tidak ada stok yang bisa dihapus.", reply_markup=admin_main_keyboard())
            return True
        await update.message.reply_text("🗂 <b>PILIH LAYANAN & REGION YANG INGIN DIHAPUS STOKNYA:</b>", parse_mode="HTML", reply_markup=build_delete_bucket_keyboard())
    elif text in ("📊 CEK STOK", "📊 CEK SISA STOK"):
        stock = load_json(MANUAL_STOCK_FILE, [])
        await update.message.reply_text(
            build_detailed_stock_report(stock),
            parse_mode="HTML",
            reply_markup=admin_main_keyboard(),
        )
    elif text in ("➕ TAMBAH STOK", "➕ TAMBAH NOMOR MANUAL"):
        context.user_data["admin_edit_mode"] = "manual_add_stock"
        stock_count = len(load_json(MANUAL_STOCK_FILE, []))
        await update.message.reply_text(
            f"📱 <b>TAMBAH STOK NOMOR / FILE .TXT</b>\nStok saat ini di database: <code>{stock_count}</code> nomor.\n\nPilih <b>layanan awal</b> (prefix yang sudah dikenal akan otomatis di-sortir):",
            parse_mode="HTML",
            reply_markup=add_service_choice_keyboard(),
        )
    elif text in ("🌐 BASE URL TW", "🌐 ATUR BASE URL THIRDWAVE"):
        context.user_data["admin_edit_mode"] = "tw_base_url"
        cur_b = get_tw_base_url()
        await update.message.reply_text(
            f"🌐 Base URL ThirdWave saat ini: <code>{html.escape(cur_b)}</code>\nMasukkan URL baru (contoh: <code>https://thirdwave.im</code>):",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
    elif text in ("📢 CHANNEL OTP", "📢 ATUR ID CHANNEL OTP"):
        context.user_data["admin_edit_mode"] = "otp_channel"
        await update.message.reply_text("Masukkan ID Channel OTP (misal: -100xxxxxxxxxx atau @channel):", parse_mode="HTML", reply_markup=cancel_keyboard())
    elif text in ("🔢 LIMIT HARIAN", "🔢 ATUR LIMIT HARIAN"):
        context.user_data["admin_edit_mode"] = "daily_request_limit"
        cur_lim = load_settings().get("daily_request_limit", 10)
        await update.message.reply_text(f"Limit harian saat ini: <code>{cur_lim}x</code>\nMasukkan batas maksimal ambil nomor per user dalam 24 jam:", parse_mode="HTML", reply_markup=cancel_keyboard())
    elif text in ("🔢 JUMLAH AMBIL", "🔢 ATUR JUMLAH NOMOR"):
        context.user_data["admin_edit_mode"] = "numbers_per_request"
        cur_batch = get_batch_size()
        await update.message.reply_text(f"Jumlah nomor per request saat ini: <code>{cur_batch}</code>\nMasukkan jumlah nomor per ambil (1-50):", parse_mode="HTML", reply_markup=cancel_keyboard())
    elif text in ("⚠️ BATAS STOK RENDAH", "⚠️ ATUR BATAS STOK MENIPIS"):
        context.user_data["admin_edit_mode"] = "low_stock_threshold"
        cur_thresh = get_low_stock_threshold()
        await update.message.reply_text(
            f"Batas stok menipis saat ini: <code>{cur_thresh}</code> nomor (0 = nonaktif)\nMasukkan angka batas peringatan stok menipis:",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
    elif text in ("⏱ COOLDOWN", "⏱ ATUR COOLDOWN"):
        context.user_data["admin_edit_mode"] = "cooldown"
        await update.message.reply_text("Masukkan waktu cooldown request nomor (dalam detik):", parse_mode="HTML", reply_markup=cancel_keyboard())
    elif text in ("🛠 TOGGLE MAINTENANCE", "🚫 TOGGLE MAINTENANCE"):
        settings = load_settings()
        settings["maintenance_mode"] = not settings.get("maintenance_mode", False)
        save_settings(settings)
        await update.message.reply_text(f"🛠 Mode Maintenance sekarang: <b>{'AKTIF' if settings['maintenance_mode'] else 'NONAKTIF'}</b>", parse_mode="HTML")
    elif text in ("💬 KIRIM PESAN", "💬 KIRIM PESAN KE USER"):
        context.user_data["admin_edit_mode"] = "direct_msg"
        await update.message.reply_text("Masukkan USER_ID dan PESAN (contoh: 123456789 Halo):", reply_markup=cancel_keyboard())
    elif text == "🔍 CARI USERNAME":
        context.user_data["admin_edit_mode"] = "search_username"
        await update.message.reply_text("Masukkan Username Telegram (tanpa @):", reply_markup=cancel_keyboard())
    elif text == "📜 DAFTAR USER":
        users = load_json(USER_DATA_FILE, {})
        lines = [f"Total User: {len(users)}\n"]
        for idx, (u_id, u_data) in enumerate(users.items(), 1):
            uname = u_data.get("username") or "-" if isinstance(u_data, dict) else "-"
            lines.append(f"{idx}. ID: {u_id} | @{uname}")
        bio = io.BytesIO("\n".join(lines).encode("utf-8"))
        bio.name = "Daftar_User.txt"
        await update.message.reply_document(bio, caption=f"👥 Total User Terdaftar: {len(users)}")
    elif text == "🚫 BANNED USER":
        context.user_data["admin_edit_mode"] = "ban_user"
        await update.message.reply_text("Masukkan USER_ID yang ingin dibanned:", reply_markup=cancel_keyboard())
    elif text == "✅ UNBANNED USER":
        context.user_data["admin_edit_mode"] = "unban_user"
        await update.message.reply_text("Masukkan USER_ID yang ingin di-unban:", reply_markup=cancel_keyboard())
    elif text in ("📜 DAFTAR BANNED", "📜 DAFTAR BANNED USER"):
        banned = load_json(BANNED_USERS_FILE, [])
        await update.message.reply_text(f"🚫 <b>Daftar User Banned ({len(banned)}):</b>\n\n" + "\n".join(banned), parse_mode="HTML")
    elif text in ("📢 B-CAST SEMUA", "📢 BROADCAST KE SEMUA USER"):
        context.user_data["admin_edit_mode"] = "broadcast_all"
        await update.message.reply_text("Masukkan teks broadcast untuk SEMUA user:", reply_markup=cancel_keyboard())
    elif text in ("📢 B-CAST AKTIF", "📢 BROADCAST USER AKTIF"):
        context.user_data["admin_edit_mode"] = "broadcast_active"
        await update.message.reply_text("Masukkan teks broadcast khusus untuk USER AKTIF:", reply_markup=cancel_keyboard())
    elif text in ("📝 PESAN WELCOME", "📝 ATUR PESAN SELAMAT DATANG"):
        context.user_data["admin_edit_mode"] = "welcome"
        await update.message.reply_text("Masukkan Teks Sambutan (Mendukung HTML & Premium Emoji):", reply_markup=cancel_keyboard())
    elif text in ("💬 USERNAME SUPPORT", "💬 ATUR USERNAME SUPPORT"):
        context.user_data["admin_edit_mode"] = "support"
        await update.message.reply_text("Masukkan Username Telegram Support:", reply_markup=cancel_keyboard())
    elif text in ("🔙 KEMBALI KE ADMIN", "KEMBALI KE ADMIN"):
        await update.message.reply_text("⚙️ <b>PANEL KONTROL ADMIN</b>", parse_mode="HTML", reply_markup=admin_main_keyboard())
    elif text in ("🔙 MENU UTAMA", "🔙 KEMBALI KE MENU UTAMA", "KEMBALI KE MENU UTAMA"):
        await update.message.reply_text("Kembali ke Menu Utama.", reply_markup=main_keyboard(update.effective_user.id))
    else:
        return False
    return True


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    uid = update.effective_user.id if update.effective_user else None
    if is_user_flooding(uid):
        if update.message and await should_warn_flood(uid):
            await update.message.reply_text("🛑 Terlalu banyak aksi beruntun! Pelan-pelan ya bro.")
        return

    touch_user_activity(uid)
    if update.effective_user:
        get_user(uid, update.effective_user.username, update.effective_user.full_name)

    edit_mode = context.user_data.get("admin_edit_mode")

    if update.message and update.message.document and is_admin(uid):
        doc = update.message.document
        fname_lower = (doc.file_name or "").lower()

        if fname_lower.endswith(".txt"):
            selected_service = context.user_data.get("pending_stock_service")
            if not selected_service:
                await update.message.reply_text("📦 <b>Pilih layanan terlebih dahulu sebelum upload file .txt:</b>", parse_mode="HTML", reply_markup=add_service_choice_keyboard())
                return

            selected_service = normalize_service_name(selected_service)
            file_content = (await (await context.bot.get_file(doc.file_id)).download_as_bytearray()).decode("utf-8", errors="ignore")
            context.user_data.pop("pending_stock_service", None)
            context.user_data.pop("admin_edit_mode", None)

            res_ing = ingest_numbers_to_stock(file_content, selected_service)
            added_numbers = res_ing["added"]
            first_flag, first_region = get_country_info(added_numbers[0]) if added_numbers else ("🌐", "Global")
            await update.message.reply_text(
                f"✅ <b>RINGKASAN UPLOAD STOK ({html.escape(selected_service)})</b>\n"
                f"• Masuk ke stok: <code>{len(added_numbers)}</code> nomor\n"
                f"• Otomatis ter-sortir prefix: <code>{res_ing['auto_routed']}</code> nomor\n"
                f"• Ditolak (blacklist prefix): <code>{res_ing['blacklisted']}</code>\n"
                f"• Dilewati (duplikat stok): <code>{res_ing['dup_stock']}</code>\n"
                f"• Dilewati (sedang aktif): <code>{res_ing['dup_active']}</code>\n"
                f"📦 Total stok tersedia: <code>{res_ing['total_stock']}</code> nomor",
                parse_mode="HTML",
                reply_markup=admin_main_keyboard(),
            )
            await notify_stock_added(context.bot, selected_service, first_flag, first_region, added_numbers, doc)
            return

    if not update.message or not update.message.text:
        return

    raw_text = update.message.text
    clean_text = raw_text.strip()
    text = unstyle_text(clean_text)

    if is_user_banned(uid):
        await update.message.reply_text("🚫 <b>ANDA TELAH DI-BANNED DARI BOT INI!</b>", parse_mode="HTML")
        return
    if not await check_force_sub(update, context):
        return

    settings = load_settings()
    if settings.get("maintenance_mode", False) and not is_admin(uid):
        await update.message.reply_text("🛠 <b>Bot sedang dalam mode maintenance. Silakan coba lagi nanti.</b>", parse_mode="HTML")
        return

    if text == "❌ BATAL":
        context.user_data.pop("admin_edit_mode", None)
        context.user_data.pop("pending_stock_service", None)
        context.user_data.pop("md_target_key", None)
        await update.message.reply_text("Aksi dibatalkan.", reply_markup=main_keyboard(uid))
        return

    if edit_mode and is_admin(uid):
        await handle_admin_edit_input(update, context, edit_mode, raw_text)
        return

    if is_admin(uid) and await handle_admin_menu_button(update, context, text):
        return

    if clean_text in ("AMBIL NOMOR", "📱 AMBIL NOMOR"):
        await clear_previous_user_msgs(context.bot, uid, [update.message.message_id])

        cd_sec = float(settings.get("cooldown_time", 3.0))
        now_ts = time.time()
        last_req = USER_LAST_REQUEST_TIME.get(uid, 0.0)
        if not is_admin(uid) and (now_ts - last_req) < cd_sec:
            m_cd = await update.message.reply_text(f"⏳ Terlalu cepat! Tunggu <b>{round(cd_sec - (now_ts - last_req), 1)} detik</b> sebelum ambil nomor lagi.", parse_mode="HTML")
            track_user_msg(uid, m_cd.message_id)
            return

        daily_limit = int(settings.get("daily_request_limit", 10))
        used_today = count_user_daily_requests(uid, hours=24)
        if not is_admin(uid) and used_today >= daily_limit:
            m_lim = await update.message.reply_text(f"🚫 <b>Batas Harian Tercapai!</b>\nKamu sudah mengambil nomor sebanyak <code>{used_today}/{daily_limit}</code> kali dalam 24 jam terakhir.", parse_mode="HTML")
            track_user_msg(uid, m_lim.message_id)
            return

        batch_size = get_batch_size(settings)
        USER_LAST_REQUEST_TIME[uid] = now_ts
        stock = load_json(MANUAL_STOCK_FILE, [])
        if len(stock) < batch_size:
            m_emp = await update.message.reply_text(f"❌ <b>Stok nomor tidak mencukupi!</b>\nStok global saat ini: {len(stock)} nomor. Minimal butuh {batch_size} nomor.", parse_mode="HTML")
            track_user_msg(uid, m_emp.message_id)
            return

        md_data = load_menu_design_data()
        srv_header = render_menu_design_text("get_number", data=md_data) if has_custom_menu_override("get_number", md_data) else "📂 <b>Select a Service:</b>"
        m_srv = await update.message.reply_text(srv_header, parse_mode="HTML", reply_markup=build_service_keyboard(stock))
        track_user_msg(uid, m_srv.message_id)
        return

    if text in ("REFERRAL", "🎁 REFERRAL"):
        b_info = await context.bot.get_me()
        u_info = get_user(uid)
        used_today = count_user_daily_requests(uid, hours=24)
        daily_limit = int(settings.get("daily_request_limit", 10))
        ref_link = f"https://t.me/{b_info.username}?start={uid}"
        total_ref = u_info.get("referrals", 0)
        md_data = load_menu_design_data()
        if has_custom_menu_override("refer", md_data):
            ref_txt = render_menu_design_text(
                "refer",
                placeholders={
                    "ref_link": html.escape(ref_link),
                    "total_ref": total_ref,
                    "ref_reward": f"{used_today}/{daily_limit} Kuota",
                },
                data=md_data,
            )
            await update.message.reply_text(ref_txt, parse_mode="HTML", reply_markup=build_custom_inline_keyboard("refer", md_data))
            return

        await update.message.reply_text(
            f"🎁 <b>PROGRAM REFERRAL & KUOTA</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"<b>Link Referral Anda:</b>\n<code>{ref_link}</code>\n\n"
            f"👥 <b>Total Referral:</b> {total_ref}\n"
            f"🔢 <b>Kuota Request (24j):</b> <code>{used_today}/{daily_limit}</code>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━",
            parse_mode="HTML",
        )
        return

    if text in ("TRAFIK", "📊 TRAFIK"):
        logs = load_json(ACTIVITY_LOGS_FILE, [])
        one_h_ago = datetime.now() - timedelta(hours=1)
        counts: dict[tuple[str, str, str], int] = {}
        total = 0

        for log in logs:
            if log.get("action") == "OTP_RECEIVED":
                try:
                    if datetime.fromisoformat(log.get("timestamp")) >= one_h_ago:
                        dtls = log.get("details", {})
                        srv = detect_service(dtls.get("sms"), dtls.get("cli", ""))
                        flag, cname = get_country_info(dtls.get("number"))
                        key = (srv, flag, cname)
                        counts[key] = counts.get(key, 0) + 1
                        total += 1
                except Exception:
                    pass

        md_data = load_menu_design_data()
        if has_custom_menu_override("traffic", md_data):
            stock_cnt = len(load_json(MANUAL_STOCK_FILE, []))
            active_cnt = len(load_json(ACTIVE_NUMBERS_FILE, {}))
            trf_txt = render_menu_design_text(
                "traffic",
                placeholders={"avail": stock_cnt, "assigned": active_cnt, "total_otp": total},
                data=md_data,
            )
            await update.message.reply_text(trf_txt, parse_mode="HTML", reply_markup=build_custom_inline_keyboard("traffic", md_data))
            return

        if total == 0:
            await update.message.reply_text("📊 <b>Trafik Live (1 Jam Terakhir)</b>\n\n<i>Belum ada transaksi OTP dalam 1 jam terakhir.</i>", parse_mode="HTML")
            return

        lines = ["📊 <b>Trafik Live (1 Jam Terakhir)</b>\n"]
        for (srv, flag, cname), count in sorted(counts.items(), key=lambda x: x[1], reverse=True):
            lines.append(f"📱 <b>{srv}</b> | {flag} {cname} | {(count / total) * 100:.1f}%")
        await update.message.reply_text("\n".join(lines), parse_mode="HTML")
        return

    if text in ("LEADERBOARD", "🏆 LEADERBOARD"):
        stats = load_json(STATS_FILE, {})
        users = load_json(USER_DATA_FILE, {})
        ranked = sorted(
            ((u_id, len(s_data.get("otps_received", []))) for u_id, s_data in stats.items() if len(s_data.get("otps_received", [])) > 0),
            key=lambda x: x[1],
            reverse=True,
        )[:10]

        lines = ["🏆 <b>TOP 10 LEADERBOARD OTP</b>\n━━━━━━━━━━━━━━━━━━━━━━━━\n"]
        if ranked:
            for idx, (r_uid, count) in enumerate(ranked, 1):
                u_name = users.get(str(r_uid), {}).get("full_name") or f"User ({r_uid[-4:]})"
                lines.append(f"<b>#{idx}</b> {html.escape(u_name)} - <code>{count} OTP</code>")
        else:
            lines.append("<i>Belum ada catatan OTP yang tersedia.</i>")
        await update.message.reply_text("\n".join(lines), parse_mode="HTML")
        return

    if text in ("BANTUAN", "💬 BANTUAN"):
        sup = settings.get("support_username", "admin")
        md_data = load_menu_design_data()
        sup_kb = build_custom_inline_keyboard("support", md_data) or InlineKeyboardMarkup(
            [[rbtn("📩 Hubungi Support", style="primary", url=f"https://t.me/{sup}")]]
        )
        sup_txt = (
            render_menu_design_text("support", placeholders={"support": f"@{sup}"}, data=md_data)
            if has_custom_menu_override("support", md_data)
            else "💬 Butuh bantuan? Klik tombol di bawah untuk menghubungi support:"
        )
        await update.message.reply_text(sup_txt, parse_mode="HTML", reply_markup=sup_kb)


# ==================== 9. CALLBACK HANDLER ====================


async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    uid = query.from_user.id
    if is_user_flooding(uid):
        try:
            await query.answer("🛑 Terlalu cepat, tunggu sebentar ya bro!", show_alert=False)
        except Exception:
            pass
        return

    touch_user_activity(uid)
    data = query.data

    now_cb = time.monotonic()
    if not is_admin(uid) and (now_cb - USER_LAST_CALLBACK_TIME.get(uid, 0.0)) < 0.7:
        await query.answer("⏳ Tunggu sebentar...", show_alert=False)
        return
    USER_LAST_CALLBACK_TIME[uid] = now_cb

    await query.answer()

    if data == "check_join":
        if await check_force_sub(update, context):
            try:
                await query.message.delete()
            except Exception:
                pass
            await query.message.reply_text("✅ Verifikasi berhasil! Silakan lanjutkan.", reply_markup=main_keyboard(uid))
        else:
            await query.answer("❌ Kamu belum bergabung ke semua channel/grup yang diwajibkan!", show_alert=True)
        return

    # --- Ubah Warna Semua Tombol Satu-Satu ---
    if data.startswith("open_btn_color_picker_"):
        if not is_admin(uid):
            return
        page_str = data.replace("open_btn_color_picker_", "", 1)
        page = int(page_str) if page_str.isdigit() else 0
        await query.edit_message_text(
            "🎨 <b>ATUR WARNA TOMBOL SATU-SATU</b>\n\nPilih tombol yang ingin diubah warnanya:",
            parse_mode="HTML",
            reply_markup=individual_button_color_keyboard(load_settings(), page=page),
        )
        return

    if data.startswith("btn_clr_page_"):
        if not is_admin(uid):
            return
        page_str = data.replace("btn_clr_page_", "", 1)
        page = int(page_str) if page_str.isdigit() else 0
        await query.edit_message_text(
            "🎨 <b>ATUR WARNA TOMBOL SATU-SATU</b>\n\nPilih tombol yang ingin diubah warnanya:",
            parse_mode="HTML",
            reply_markup=individual_button_color_keyboard(load_settings(), page=page),
        )
        return

    if data.startswith("pick_btn_"):
        if not is_admin(uid):
            return
        rest = data.replace("pick_btn_", "", 1)
        parts = rest.rsplit("_", 1)
        page = int(parts[1]) if len(parts) == 2 and parts[1].isdigit() else 0
        b_key = parts[0] if len(parts) == 2 and parts[1].isdigit() else rest
        if b_key not in INDIVIDUAL_BUTTON_LABELS:
            return
        await query.edit_message_text(
            f"🎨 Pilih warna untuk tombol <b>{html.escape(INDIVIDUAL_BUTTON_LABELS[b_key])}</b>:",
            parse_mode="HTML",
            reply_markup=color_choice_keyboard(f"setbtnclr_{page}_{b_key}"),
        )
        return

    if data.startswith("setbtnclr_"):
        if not is_admin(uid):
            return
        rest = data.replace("setbtnclr_", "", 1)
        parts = rest.split("_", 1)
        page = int(parts[0]) if len(parts) == 2 and parts[0].isdigit() else 0
        body = parts[1] if len(parts) == 2 and parts[0].isdigit() else rest
        for b_key in INDIVIDUAL_BUTTON_LABELS:
            prefix = f"{b_key}_"
            if body.startswith(prefix):
                color_code = body[len(prefix) :]
                if color_code in BUTTON_COLOR_CHOICES:
                    settings = load_settings()
                    b_colors = settings.setdefault("button_colors", dict(DEFAULT_INDIVIDUAL_BUTTON_COLORS))
                    b_colors[b_key] = color_code
                    save_settings(settings)
                    c_label = BUTTON_COLOR_CHOICES[color_code][0]
                    await query.edit_message_text(
                        f"✅ Warna tombol <b>{html.escape(INDIVIDUAL_BUTTON_LABELS[b_key])}</b> diubah ke <b>{c_label}</b>!",
                        parse_mode="HTML",
                        reply_markup=individual_button_color_keyboard(settings, page=page),
                    )
                return
        return

    if data.startswith("reset_btn_colors_"):
        if not is_admin(uid):
            return
        page_str = data.replace("reset_btn_colors_", "", 1)
        page = int(page_str) if page_str.isdigit() else 0
        settings = load_settings()
        settings["button_colors"] = dict(DEFAULT_INDIVIDUAL_BUTTON_COLORS)
        save_settings(settings)
        await query.edit_message_text(
            "♻️ Semua warna tombol satuan di-reset ke default!",
            parse_mode="HTML",
            reply_markup=individual_button_color_keyboard(settings, page=page),
        )
        return

    # --- Menu Design & Premium Emoji Callbacks ---
    if data == "menu_design_list":
        if not is_admin(uid):
            return
        await query.edit_message_text(
            f"{PEM['gear']} <b>MENU DESIGN & PREMIUM EMOJI EDITOR</b>\n\nPilih menu yang ingin diatur:",
            parse_mode="HTML",
            reply_markup=menu_design_list_keyboard(),
        )
        return

    if data.startswith("md_edit_"):
        if not is_admin(uid):
            return
        mkey = data.replace("md_edit_", "", 1)
        md_data = load_menu_design_data()
        label = MENU_DESIGN_LABELS.get(mkey, mkey)
        preview = render_menu_design_text(mkey, data=md_data) or "<i>(Kosong)</i>"
        btn_cnt = len(md_data.get("custom_messages", {}).get(mkey, {}).get("buttons", []))
        await query.edit_message_text(
            f"⚙️ <b>{html.escape(label)}</b> (<code>{html.escape(mkey)}</code>)\n"
            f"🔘 Baris tombol custom: <code>{btn_cnt}</code>\n\n"
            f"<b>Preview Body:</b>\n{preview}",
            parse_mode="HTML",
            reply_markup=menu_edit_options_keyboard(mkey),
        )
        return

    if data.startswith("md_text_"):
        if not is_admin(uid):
            return
        mkey = data.replace("md_text_", "", 1)
        context.user_data["admin_edit_mode"] = "md_edit_text"
        context.user_data["md_target_key"] = mkey
        await query.message.reply_text(
            f"✏️ Kirim teks baru untuk <code>{html.escape(mkey)}</code>\n"
            f"• Mendukung tag HTML & Premium Emoji Telegram\n"
            f"• Ketik <code>reset</code> untuk mengembalikan ke default",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
        return

    if data.startswith("md_btns_"):
        if not is_admin(uid):
            return
        mkey = data.replace("md_btns_", "", 1)
        md_data = load_menu_design_data()
        await query.edit_message_text(
            f"🔘 <b>Inline Buttons: <code>{html.escape(mkey)}</code></b>\nPilih tombol untuk ubah warna / hapus atau tambah baru:",
            parse_mode="HTML",
            reply_markup=menu_buttons_list_keyboard(mkey, md_data),
        )
        return

    if data.startswith("md_btncolor_"):
        if not is_admin(uid):
            return
        rest = data.replace("md_btncolor_", "", 1)
        parts = rest.rsplit("_", 1)
        if len(parts) == 2 and parts[1].isdigit():
            mkey, idx_s = parts
            await query.edit_message_text(
                f"🎨 Pilih warna baris tombol #{int(idx_s) + 1} pada <code>{html.escape(mkey)}</code>:",
                parse_mode="HTML",
                reply_markup=color_choice_keyboard(f"setmdbclr_{mkey}_{idx_s}"),
            )
        return

    if data.startswith("setmdbclr_"):
        if not is_admin(uid):
            return
        rest = data.replace("setmdbclr_", "", 1)
        parts = rest.rsplit("_", 2)
        if len(parts) == 3 and parts[1].isdigit():
            mkey, idx_s, color_code = parts
            idx = int(idx_s)
            md_data = load_menu_design_data()
            btns = md_data.get("custom_messages", {}).get(mkey, {}).get("buttons", [])
            if 0 <= idx < len(btns) and isinstance(btns[idx], list):
                for b in btns[idx]:
                    if isinstance(b, dict):
                        b["style"] = color_code
                save_menu_design_data(md_data)
            await query.edit_message_text(
                f"✅ Warna baris tombol diperbarui pada <code>{html.escape(mkey)}</code>!",
                parse_mode="HTML",
                reply_markup=menu_buttons_list_keyboard(mkey, md_data),
            )
        return

    if data.startswith("md_addbtn_"):
        if not is_admin(uid):
            return
        mkey = data.replace("md_addbtn_", "", 1)
        context.user_data["admin_edit_mode"] = "md_add_btn"
        context.user_data["md_target_key"] = mkey
        await query.message.reply_text(
            "➕ Kirim format tombol:\n<code>Nama Tombol | callback_atau_https://url</code>",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
        return

    if data.startswith("md_delrow_"):
        if not is_admin(uid):
            return
        parts = data.split("_", 3)
        if len(parts) == 4 and parts[3].isdigit():
            _, _, mkey, idx_str = parts
            idx = int(idx_str)
            md_data = load_menu_design_data()
            btns = md_data.get("custom_messages", {}).get(mkey, {}).get("buttons", [])
            if 0 <= idx < len(btns):
                btns.pop(idx)
                save_menu_design_data(md_data)
            await query.edit_message_text(
                f"🔘 <b>Inline Buttons: <code>{html.escape(mkey)}</code></b>",
                parse_mode="HTML",
                reply_markup=menu_buttons_list_keyboard(mkey, md_data),
            )
        return

    if data == "md_reset_defaults":
        if not is_admin(uid):
            return
        md_data = load_menu_design_data()
        md_data["custom_messages"] = copy.deepcopy(DEFAULT_CUSTOM_MESSAGES)
        md_data["body_emojis"] = dict(GLOBAL_BODY_EMOJIS)
        save_menu_design_data(md_data)
        await query.edit_message_text(
            f"{PEM['ok']} <b>Semua Menu Design & Emoji di-reset ke default!</b>",
            parse_mode="HTML",
            reply_markup=menu_design_list_keyboard(),
        )
        return

    if data == "del_svc_cancel":
        await query.edit_message_text("❌ Penghapusan layanan dibatalkan.")
        return

    if data.startswith(("del_svc_move_", "del_svc_purge_")):
        if not is_admin(uid):
            return
        purge_stock = data.startswith("del_svc_purge_")
        raw_svc = data.replace("del_svc_move_", "", 1) if not purge_stock else data.replace("del_svc_purge_", "", 1)
        res_del = delete_custom_service(raw_svc, delete_stock=purge_stock)
        if not res_del.get("ok"):
            await query.edit_message_text(f"⚠️ {html.escape(str(res_del.get('reason') or 'Gagal menghapus layanan'))}", parse_mode="HTML")
            return
        await query.edit_message_text(
            f"🗑 <b>LAYANAN DIHAPUS</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"• Layanan: <b>{html.escape(res_del['service'])}</b>\n"
            f"• Stok dipindah ke SMS Service: <code>{res_del['moved_stock']}</code>\n"
            f"• Stok ikut dihapus: <code>{res_del['deleted_stock']}</code>",
            parse_mode="HTML",
        )
        return

    if data == "del_bkt_cancel":
        await query.edit_message_text("❌ Penghapusan stok region/layanan dibatalkan.")
        return

    if data.startswith("del_bkt_"):
        if not is_admin(uid):
            return
        bucket_str = data.replace("del_bkt_", "", 1)
        if "|" not in bucket_str:
            return
        raw_svc, cty_name = bucket_str.split("|", 1)
        svc_name = normalize_service_name(raw_svc)
        stock = load_json(MANUAL_STOCK_FILE, [])
        deleted_cnt = sum(1 for i in stock if normalize_service_name(i.get("service", "SMS Service")) == svc_name and i.get("country", "Mali") == cty_name)
        remaining = [i for i in stock if not (normalize_service_name(i.get("service", "SMS Service")) == svc_name and i.get("country", "Mali") == cty_name)]
        save_json(MANUAL_STOCK_FILE, remaining)
        await cleanup_depleted_stock_files(context.bot, svc_name, cty_name)
        await check_and_notify_low_stock(context.bot, svc_name, cty_name)
        await query.edit_message_text(
            f"🗑 <b>STOK DIHAPUS</b>\n"
            f"• Layanan & Region: <b>{html.escape(svc_name)} - {html.escape(cty_name)}</b>\n"
            f"• Jumlah terhapus: <code>{deleted_cnt}</code> nomor\n"
            f"• Sisa stok global: <code>{len(remaining)}</code> nomor",
            parse_mode="HTML",
        )
        return

    if data == "add_svc_cancel":
        context.user_data.pop("pending_stock_service", None)
        context.user_data.pop("admin_edit_mode", None)
        await query.edit_message_text("❌ Proses tambah stok dibatalkan.")
        return

    if data.startswith("add_svc_"):
        if not is_admin(uid):
            return
        svc_choice = normalize_service_name(data.replace("add_svc_", "", 1))
        context.user_data["pending_stock_service"] = svc_choice
        context.user_data["admin_edit_mode"] = "manual_add_stock"
        await query.edit_message_text(
            f"✅ Layanan awal dipilih: <b>{html.escape(svc_choice)}</b>\n\nKirim <b>daftar nomor (teks)</b> atau <b>upload file .txt</b> ke chat ini.",
            parse_mode="HTML",
        )
        return

    if data.startswith("set_theme_"):
        if not is_admin(uid):
            return
        theme_key = data.replace("set_theme_", "", 1)
        if theme_key in STOCK_THEMES:
            settings = load_settings()
            settings["stock_theme"] = theme_key
            save_settings(settings)
            await query.edit_message_text(
                f"✅ Tema & warna notifikasi diubah ke: <b>{STOCK_THEMES[theme_key]['name']}</b>",
                parse_mode="HTML",
                reply_markup=theme_and_text_keyboard(),
            )
        return

    if data.startswith("toggle_feat_"):
        if not is_admin(uid):
            return
        feat_key = data.replace("toggle_feat_", "", 1)
        if feat_key in DEFAULT_FEATURES:
            settings = load_settings()
            feats = settings.setdefault("features", dict(DEFAULT_FEATURES))
            feats[feat_key] = not is_feature_on(settings, feat_key)
            save_settings(settings)
            await query.edit_message_text(
                f"🎛 <b>{FEATURE_LABELS[feat_key]}</b>: <b>{'AKTIF' if feats[feat_key] else 'DIHAPUS/NONAKTIF'}</b>",
                parse_mode="HTML",
                reply_markup=theme_and_text_keyboard(),
            )
        return

    if data.startswith("edit_txt_"):
        if not is_admin(uid):
            return
        field_key = data.replace("edit_txt_", "", 1)
        if field_key not in DEFAULT_TEXT_TEMPLATES:
            return
        context.user_data["admin_edit_mode"] = field_key
        current_val = load_settings().get(field_key) or DEFAULT_TEXT_TEMPLATES[field_key]
        placeholders_hint = {
            "stock_header_text": "Teks judul notifikasi stok (ketik <code>reset</code> untuk kembali ke tema).",
            "number_selected_text": "Variabel: <code>{service}</code>, <code>{country}</code>, <code>{numbers}</code>",
            "otp_user_text": "Variabel: <code>{number}</code>, <code>{otp}</code>, <code>{sms}</code>",
            "otp_group_text": "Variabel: <code>{service}</code>, <code>{number}</code>, <code>{country}</code>, <code>{otp}</code>, <code>{sms}</code>",
            "session_expired_text": "Variabel: <code>{service}</code>",
        }.get(field_key, "")
        await query.message.reply_text(
            f"✏️ <b>EDIT {html.escape(TEXT_LABELS.get(field_key, field_key))}</b>\n"
            f"{placeholders_hint}\n\n"
            f"<b>Teks saat ini:</b>\n<code>{html.escape(current_val)}</code>\n\n"
            f"Kirim teks baru sekarang (mendukung tag HTML):",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
        return

    if data == "reset_all_texts":
        if not is_admin(uid):
            return
        settings = load_settings()
        for k, v in DEFAULT_TEXT_TEMPLATES.items():
            settings[k] = v
        settings["button_colors"] = dict(DEFAULT_INDIVIDUAL_BUTTON_COLORS)
        settings["features"] = dict(DEFAULT_FEATURES)
        save_settings(settings)
        await query.edit_message_text(
            "♻️ <b>Semua template teks, warna tombol & fitur berhasil di-reset ke default!</b>",
            parse_mode="HTML",
            reply_markup=theme_and_text_keyboard(),
        )
        return

    if data.startswith("sel_srv_"):
        if not await check_force_sub(update, context):
            return
        batch_size = get_batch_size()
        service_name = normalize_service_name(data.replace("sel_srv_", "", 1))
        stock = load_json(MANUAL_STOCK_FILE, [])
        filtered_stock = [i for i in stock if isinstance(i, dict) and item_matches_service(i, service_name)]
        if len(filtered_stock) < batch_size:
            await query.answer(f"❌ Stok untuk {service_name} kurang dari {batch_size} nomor!", show_alert=True)
            return
        context.user_data["selected_service"] = service_name
        track_user_msg(uid, query.message.message_id)
        md_data = load_menu_design_data()
        cty_header = (
            render_menu_design_text("select_country", placeholders={"service": html.escape(service_name)}, data=md_data)
            if has_custom_menu_override("select_country", md_data)
            else f"📂 <b>Select a Country ({html.escape(service_name)}):</b>"
        )
        await query.edit_message_text(
            cty_header,
            parse_mode="HTML",
            reply_markup=build_country_keyboard(service_name, filtered_stock),
        )
        return

    if data == "back_to_services":
        track_user_msg(uid, query.message.message_id)
        md_data = load_menu_design_data()
        srv_header = render_menu_design_text("get_number", data=md_data) if has_custom_menu_override("get_number", md_data) else "📂 <b>Select a Service:</b>"
        await query.edit_message_text(srv_header, parse_mode="HTML", reply_markup=build_service_keyboard(load_json(MANUAL_STOCK_FILE, [])))
        return

    if data.startswith("back_to_country_"):
        service_name = normalize_service_name(data.replace("back_to_country_", "", 1))
        context.user_data["selected_service"] = service_name
        stock = load_json(MANUAL_STOCK_FILE, [])
        filtered_stock = [i for i in stock if isinstance(i, dict) and item_matches_service(i, service_name)]
        track_user_msg(uid, query.message.message_id)
        md_data = load_menu_design_data()
        cty_header = (
            render_menu_design_text("select_country", placeholders={"service": html.escape(service_name)}, data=md_data)
            if has_custom_menu_override("select_country", md_data)
            else f"📂 <b>Select a Country ({html.escape(service_name)}):</b>"
        )
        await query.edit_message_text(
            cty_header,
            parse_mode="HTML",
            reply_markup=build_country_keyboard(service_name, filtered_stock),
        )
        return

    if data.startswith(("sel_cty_", "change_num_")):
        if not await check_force_sub(update, context):
            return

        settings = load_settings()
        daily_limit = int(settings.get("daily_request_limit", 10))
        used_today = count_user_daily_requests(uid, hours=24)
        if not is_admin(uid) and used_today >= daily_limit:
            await query.answer(f"❌ Batas harian ({daily_limit}x/24j) sudah tercapai!", show_alert=True)
            return

        batch_size = get_batch_size(settings)
        c_key = data.replace("change_num_", "", 1) if data.startswith("change_num_") else data.replace("sel_cty_", "", 1)
        service_name = normalize_service_name(context.user_data.get("selected_service", "WhatsApp"))
        stock = load_json(MANUAL_STOCK_FILE, [])
        active_numbers = load_json(ACTIVE_NUMBERS_FILE, {})
        if not isinstance(active_numbers, dict):
            active_numbers = {}

        matching_items = [
            i for i in stock
            if isinstance(i, dict)
            and item_matches_service(i, service_name)
            and f"{i.get('flag', '🇲🇱')} {i.get('country', 'Mali')}" == c_key
            and normalize_number(i.get("number", "")) not in active_numbers
        ]
        if len(matching_items) < batch_size:
            await query.answer(f"❌ Stok {service_name} di negara ini kurang dari {batch_size} nomor.", show_alert=True)
            return

        await clear_previous_user_msgs(context.bot, uid)

        selected_items = matching_items[:batch_size]
        selected_set = {normalize_number(i["number"]) for i in selected_items}
        target_country_name = selected_items[0].get("country", "Mali")

        save_json(MANUAL_STOCK_FILE, [i for i in stock if normalize_number(i.get("number", "")) not in selected_set])
        await cleanup_depleted_stock_files(context.bot, service_name, target_country_name)
        await check_and_notify_low_stock(context.bot, service_name, target_country_name)

        now_iso = datetime.now().isoformat()
        numbers_output_lines = []
        for item in selected_items:
            clean_num = normalize_number(item["number"])
            assigned_svc = normalize_service_name(item.get("service") or service_name)
            active_numbers[clean_num] = {
                "uid": uid,
                "timestamp": now_iso,
                "service": assigned_svc,
                "country": item.get("country", "Mali"),
                "flag": item.get("flag", "🇲🇱"),
                "added_at": item.get("added_at") or now_iso,
            }
            numbers_output_lines.append(f"{item.get('flag', '🇲🇱')} <code>+{clean_num}</code>")

        save_json(ACTIVE_NUMBERS_FILE, active_numbers)
        add_number_taken(uid, len(selected_items))
        log_global_activity(uid, "NUMBER_REQUESTED", {
            "service": service_name,
            "country": c_key,
            "batches": 1,
            "count": len(selected_items),
        })

        otp_link = settings.get("otp_group_url") or settings.get("channel_url")
        txt = render_template(
            settings.get("number_selected_text", ""),
            DEFAULT_TEXT_TEMPLATES["number_selected_text"],
            {
                "service": html.escape(service_name),
                "country": html.escape(c_key),
                "numbers": "\n".join(numbers_output_lines),
            },
        )
        txt = render_body_text(txt)
        kb = build_selected_number_keyboard(settings, c_key, service_name, otp_link)
        try:
            await query.message.delete()
        except Exception:
            pass
        sent_num_msg = await context.bot.send_message(chat_id=uid, text=txt, parse_mode="HTML", reply_markup=kb)
        track_user_msg(uid, sent_num_msg.message_id)
        return

    if data == "back_to_main":
        await clear_previous_user_msgs(context.bot, uid, [query.message.message_id])
        await context.bot.send_message(chat_id=uid, text="🏠 Kembali ke Menu Utama.", reply_markup=main_keyboard(uid))


# ==================== 10. ENTRYPOINT ====================


async def post_init(application) -> None:
    asyncio.create_task(monitor_loop(application))
    asyncio.create_task(otp_group_auto_delete_loop(application))
    asyncio.create_task(expired_numbers_reclaim_loop(application))
    asyncio.create_task(expired_stock_sync_loop(application))
    asyncio.create_task(auto_restock_from_tw_loop(application))
    asyncio.create_task(daily_admin_recap_loop(application))


def main() -> None:
    request_config = HTTPXRequest(connect_timeout=15.0, read_timeout=15.0)
    app = ApplicationBuilder().token(BOT_TOKEN).request(request_config).post_init(post_init).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("menudesign", cmd_menu_design))
    app.add_handler(CommandHandler("warna", cmd_warna_tombol))
    app.add_handler(CommandHandler("cekthirdwave", cmd_cek_api))
    app.add_handler(CommandHandler("settoken", cmd_set_token))
    app.add_handler(CallbackQueryHandler(button_callback))
    app.add_handler(MessageHandler(filters.TEXT & (~filters.COMMAND), handle_message))
    app.add_handler(MessageHandler(filters.Document.ALL, handle_message))

    logger.info("BOT THIRDWAVE SMS FORWARDER BERHASIL DIJALANKAN...")
    print("🚀 BOT THIRDWAVE SMS FORWARDER BERHASIL DIJALANKAN...")
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
