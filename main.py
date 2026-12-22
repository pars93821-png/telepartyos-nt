#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TeleStalkZERO — Telegram OSINT Bot
Türkçe arayüz + admin panel + renkli butonlar + korumalar + canlı yükleme
"""

import os
import re
import time
import socket
import sqlite3
import threading
import logging
import random
from collections import deque
from contextlib import contextmanager
from functools import wraps
from logging.handlers import RotatingFileHandler
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from datetime import datetime, date, timedelta
from urllib.parse import quote, urljoin

import requests
import telebot
from telebot import types
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

# ══════════════════════════════════════════════════════════════
#  AYARLAR
# ══════════════════════════════════════════════════════════════
def _load_local_env(path=".env"):
    """Yerel geliştirmede .env oku; mevcut Railway ortam değişkenlerini ezme."""
    if not os.path.isfile(path):
        return
    try:
        with open(path, "r", encoding="utf-8") as env_file:
            for raw_line in env_file:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip().strip("'\"")
                if key:
                    os.environ.setdefault(key, value)
    except OSError:
        pass


_load_local_env()


def _required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(
            f"{name} ortam değişkeni eksik. Token/key'i dosyaya gömmek yerine "
            f"PowerShell'de $env:{name}=\"...\" olarak tanımlayın."
        )
    return value


# Gizli bilgiler artık kaynak kodda tutulmuyor.
BOT_TOKEN = _required_env("BOT_TOKEN")
SEARCH_API_KEY = _required_env("SEARCH_API_KEY")

SEARCH_API_URL = os.environ.get(
    "SEARCH_API_URL", "http://212.80.7.210:20076"
).rstrip("/")
# OkoPanel V2.2'nin dokümante ettiği tekil arama yolu. Eski sağlayıcıya
# dönmek gerekirse Railway'de SEARCH_API_ENDPOINT=/lookup tanımlanabilir.
SEARCH_API_ENDPOINT = os.environ.get("SEARCH_API_ENDPOINT", "/one").strip() or "/one"

ADMIN_IDS = {
    int(part.strip())
    for part in os.environ.get("ADMIN_IDS", "8573809926").split(",")
    if part.strip().isdigit()
}

FREE_DAILY = 0
ADMIN_NOTIFY_EVERY = 30
DAILY_RIGHTS_PER_DAY = 1
BOT_USERNAME = os.environ.get("BOT_USERNAME", "TeleStalkZERO_bot")
CONTACT_ADMIN = os.environ.get("CONTACT_ADMIN", "@hackledin")

# Telegram Stars ile satılan dijital sorgu hakları.
# 20 paket fiyatı kullanıcı isteğindeki 105 ⭐ olarak sabitlendi; diğer
# paketlerde ruble rakamları aynı yıldız tutarı olarak kullanılır.
STAR_CURRENCY = "XTR"
STAR_SUBSCRIPTION_PERIOD = 30 * 24 * 60 * 60
STAR_OFFERS = {
    "pack_20": {
        "kind": "pack",
        "title": "20 Sorgu Hakkı",
        "description": "20 arama hakkı — 1 hak = 1 sorgu",
        "credits": 20,
        "stars": 105,
    },
    "pack_50": {
        "kind": "pack",
        "title": "50 Sorgu Hakkı",
        "description": "50 arama hakkı — 1 hak = 1 sorgu",
        "credits": 50,
        "stars": 250,
    },
    "pack_100": {
        "kind": "pack",
        "title": "100 Sorgu Hakkı",
        "description": "100 arama hakkı — 1 hak = 1 sorgu",
        "credits": 100,
        "stars": 500,
    },
    "pack_500": {
        "kind": "pack",
        "title": "500 Sorgu Hakkı",
        "description": "500 arama hakkı — 1 hak = 1 sorgu",
        "credits": 500,
        "stars": 2000,
    },
    "pack_1000": {
        "kind": "pack",
        "title": "1000 Sorgu Hakkı",
        "description": "1000 arama hakkı — en uygun paket",
        "credits": 1000,
        "stars": 3000,
    },
    "sub_30": {
        "kind": "subscription",
        "title": "30 Günlük Abonelik",
        "description": "30 gün boyunca günde 25 sorgu — ayda 750 sorgu",
        "credits": 0,
        "stars": 1100,
        "days": 30,
        "day_limit": 25,
    },
}

RAILWAY_VOLUME_PATH = os.environ.get("RAILWAY_VOLUME_MOUNT_PATH", "").strip()
DATA_ROOT = RAILWAY_VOLUME_PATH or os.environ.get("CYBERINTEL_DATA_DIR", ".")
DB_PATH = os.path.abspath(
    os.environ.get("CYBERINTEL_DB", os.path.join(DATA_ROOT, "cyberintel.db"))
)
LOG_PATH = os.path.abspath(
    os.environ.get("CYBERINTEL_LOG", os.path.join(DATA_ROOT, "tele_stalkzero.log"))
)
os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
os.makedirs(os.path.dirname(LOG_PATH) or ".", exist_ok=True)

# Arama API'si ayarları: ortak hız limiti, timeout, retry ve concurrency.
API_CONNECT_TIMEOUT = max(2.0, float(os.environ.get("API_CONNECT_TIMEOUT", "15")))
API_TIMEOUT = max(10.0, float(os.environ.get("API_TIMEOUT", "90")))
API_TOTAL_TIMEOUT = max(30.0, min(300.0, float(os.environ.get("API_TOTAL_TIMEOUT", "300"))))
API_RETRIES = max(0, min(4, int(os.environ.get("API_RETRIES", "4"))))
API_MIN_INTERVAL = max(0.2, float(os.environ.get("API_MIN_INTERVAL", "3.0")))
API_MAX_CONCURRENT = max(1, min(8, int(os.environ.get("API_MAX_CONCURRENT", "1"))))
API_BACKOFF_BASE = max(0.5, float(os.environ.get("API_BACKOFF_BASE", "5")))
API_BACKOFF_MAX = max(API_BACKOFF_BASE, float(os.environ.get("API_BACKOFF_MAX", "60")))
API_POLL_INTERVAL = max(1.0, float(os.environ.get("API_POLL_INTERVAL", "5")))
API_POLL_MAX_WAIT = max(
    API_POLL_INTERVAL,
    min(240.0, float(os.environ.get("API_POLL_MAX_WAIT", "240"))),
)
# Kuyruktaki sorgular için birkaç 502/503 normal olabilir. Eski değer olan
# üç ardışık hata, telefon/e-posta gibi daha yavaş türleri sonuçlanmadan kesiyordu.
API_POLL_MAX_TRANSIENT_ERRORS = max(
    3, min(30, int(os.environ.get("API_POLL_MAX_TRANSIENT_ERRORS", "12")))
)
MAX_QUERY_LENGTH = max(32, min(1000, int(os.environ.get("MAX_QUERY_LENGTH", "200"))))

# Telegram progress mesajlarının edit sıklığını düşürür; flood hatalarını azaltır.
PROGRESS_INTERVAL = max(0.8, float(os.environ.get("PROGRESS_INTERVAL", "1.25")))
TELEGRAM_RETRIES = max(0, min(3, int(os.environ.get("TELEGRAM_RETRIES", "2"))))


def _build_logger():
    logger = logging.getLogger("telestalkzero")
    logger.setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())
    if logger.handlers:
        return logger

    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s: %(message)s",
        "%Y-%m-%d %H:%M:%S",
    )
    file_handler = RotatingFileHandler(
        LOG_PATH, maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    return logger


LOGGER = _build_logger()
bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML", threaded=True, num_threads=4)


class RateLimiter:
    """Global minimum interval limiter shared by all API worker threads."""

    def __init__(self, min_interval: float):
        self.min_interval = min_interval
        self._next_allowed = 0.0
        self._lock = threading.Lock()

    def wait(self):
        with self._lock:
            now = time.monotonic()
            delay = max(0.0, self._next_allowed - now)
            self._next_allowed = max(now, self._next_allowed) + self.min_interval
        if delay:
            time.sleep(delay)


class CircuitBreaker:
    """API arka arkaya bozulursa istek fırtınasını keser."""

    def __init__(self, failure_threshold=3, cooldown=30.0):
        self.failure_threshold = failure_threshold
        self.cooldown = cooldown
        self.failures = 0
        self.opened_until = 0.0
        self._lock = threading.Lock()

    def allow(self):
        with self._lock:
            return time.monotonic() >= self.opened_until

    def success(self):
        with self._lock:
            self.failures = 0
            self.opened_until = 0.0

    def failure(self):
        with self._lock:
            self.failures += 1
            if self.failures >= self.failure_threshold:
                self.opened_until = time.monotonic() + self.cooldown


API_RATE_LIMITER = RateLimiter(API_MIN_INTERVAL)
API_SEMAPHORE = threading.BoundedSemaphore(API_MAX_CONCURRENT)
API_CIRCUIT = CircuitBreaker()
API_SESSION = requests.Session()
API_EXECUTOR = ThreadPoolExecutor(
    max_workers=API_MAX_CONCURRENT, thread_name_prefix="api"
)

USER_STATE = {}
_state_lock = threading.Lock()

# ── Anti-spam / flood koruması ──
LAST_ACTION = {}
_last_lock = threading.Lock()
SPAM_COOLDOWN = 3          # saniye
FLOOD_WINDOW = 10          # saniye
FLOOD_MAX = 5              # 10 saniyede max 5 istek
FLOOD_HITS = {}
_flood_lock = threading.Lock()
BLOCKED_USERS = set()
_PROGRESS_LAST_TEXT = {}
_progress_lock = threading.Lock()


def _telegram_exception_detail(exc):
    """Telegram hatalarını token sızdırmadan tanılanabilir hale getirir."""
    detail = str(exc) or repr(exc)
    detail = detail.replace(BOT_TOKEN, "<redacted-token>")
    codes = []
    for attr in ("error_code", "status_code"):
        value = getattr(exc, attr, None)
        if value is not None and value not in codes:
            codes.append(value)
    code_text = f" code={','.join(map(str, codes))}" if codes else ""
    return f"{type(exc).__name__}{code_text}: {detail[:300]}"


def _telegram_call(method, *args, **kwargs):
    """Telegram ağ hatalarını handler'ı düşürmeden sınırlı şekilde tekrarlar."""
    for attempt in range(TELEGRAM_RETRIES + 1):
        try:
            return method(*args, **kwargs)
        except Exception as exc:
            detail = _telegram_exception_detail(exc)
            if "message is not modified" in detail.lower():
                # Telegram aynı içeriği tekrar düzenlemeyi 400 ile reddeder;
                # bu beklenen bir no-op'tur, hata olarak loglama.
                LOGGER.debug("Telegram edit no-op: message is not modified")
                return True
            if attempt >= TELEGRAM_RETRIES:
                LOGGER.warning(
                    "Telegram çağrısı başarısız: %s",
                    detail,
                )
                return None
            time.sleep(min(5.0, 0.5 * (2 ** attempt) + random.random() * 0.25))
    return None


def tg_send_message(chat_id, text, **kwargs):
    return _telegram_call(bot.send_message, chat_id, text, **kwargs)


def tg_edit_message_text(text, chat_id, message_id, **kwargs):
    return _telegram_call(bot.edit_message_text, text, chat_id, message_id, **kwargs)


def tg_reply_to(message, text, **kwargs):
    return _telegram_call(bot.reply_to, message, text, **kwargs)


def tg_answer_callback(callback_id, text=None):
    if text is None:
        return _telegram_call(bot.answer_callback_query, callback_id)
    return _telegram_call(bot.answer_callback_query, callback_id, text)


def tg_answer_pre_checkout(query_id, ok, error_message=None):
    return _telegram_call(
        bot.answer_pre_checkout_query,
        query_id,
        bool(ok),
        error_message=error_message,
    )


def safe_handler(fn):
    """Bir handler içindeki beklenmeyen hatanın polling worker'ını düşürmesini engeller."""
    @wraps(fn)
    def wrapped(update, *args, **kwargs):
        try:
            return fn(update, *args, **kwargs)
        except Exception:
            LOGGER.exception("Handler hatası: %s", fn.__name__)
            chat = getattr(update, "chat", None)
            if chat is None:
                message = getattr(update, "message", None)
                chat = getattr(message, "chat", None)
            chat_id = getattr(chat, "id", None)
            if chat_id:
                tg_send_message(
                    chat_id,
                    "⚠️ Geçici bir sunucu hatası oluştu. Lütfen birkaç saniye sonra tekrar deneyin.",
                )
            return None
    return wrapped


# ── Renkli buton ──
def _btn(txt, cd, style=None):
    b = InlineKeyboardButton(txt, callback_data=cd)
    if style in ("primary", "success", "danger"):
        try:
            b.style = style
        except Exception:
            pass
    return b


try:
    _ikb_to_dict_orig = InlineKeyboardButton.to_dict

    def _ikb_to_dict_styled(self):
        d = _ikb_to_dict_orig(self)
        st = getattr(self, "style", None)
        if st:
            d["style"] = st
        return d

    InlineKeyboardButton.to_dict = _ikb_to_dict_styled
except Exception:
    pass


# ══════════════════════════════════════════════════════════════
#  KORUMA FONKSİYONLARI
# ══════════════════════════════════════════════════════════════
def is_blocked(uid):
    if uid in BLOCKED_USERS:
        return True
    try:
        blocked = bool(int(get_user(uid).get("banned") or 0))
    except Exception:
        blocked = False
    if blocked:
        BLOCKED_USERS.add(uid)
    return blocked


def check_spam(uid, context=""):
    if is_admin(uid):
        return False
    if is_blocked(uid):
        return True

    now = time.monotonic()

    with _last_lock:
        last = LAST_ACTION.get(uid, 0)
        if now - last < SPAM_COOLDOWN:
            record_spam(uid, context or "cooldown")
            return True
        LAST_ACTION[uid] = now

    with _flood_lock:
        arr = FLOOD_HITS.setdefault(uid, deque())
        while arr and now - arr[0] >= FLOOD_WINDOW:
            arr.popleft()
        arr.append(now)
        if len(arr) > FLOOD_MAX:
            record_spam(uid, context or "flood")
            return True

    return False


def spam_warn(chat_id):
    tg_send_message(
        chat_id,
        "🚫 <b>Çok hızlı işlem yapıyorsun!</b>\n"
        "Lütfen birkaç saniye bekle.",
    )


# ══════════════════════════════════════════════════════════════
#  VERİTABANI
# ══════════════════════════════════════════════════════════════
_db_lock = threading.RLock()


@contextmanager
def db():
    """SQLite bağlantısını her işlemden sonra kapatır ve kilitlenmeyi azaltır."""
    conn = sqlite3.connect(
        DB_PATH,
        timeout=15,
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=15000")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with _db_lock:
        with db() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT DEFAULT '',
                    free_date TEXT DEFAULT '',
                    free_used INTEGER DEFAULT 0,
                    balance INTEGER DEFAULT 0,
                    total_queries INTEGER DEFAULT 0,
                    admin_date TEXT DEFAULT '',
                    admin_used INTEGER DEFAULT 0,
                    premium_until TEXT DEFAULT '',
                    day_limit INTEGER DEFAULT 0,
                    day_used INTEGER DEFAULT 0,
                    day_date TEXT DEFAULT '',
                    ref_by INTEGER DEFAULT 0,
                    ref_count INTEGER DEFAULT 0,
                    bonus_date TEXT DEFAULT '',
                    banned INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT ''
                )
                """
            )
            for col, typ in (
                ("admin_date", "TEXT DEFAULT ''"),
                ("admin_used", "INTEGER DEFAULT 0"),
                ("premium_until", "TEXT DEFAULT ''"),
                ("day_limit", "INTEGER DEFAULT 0"),
                ("day_used", "INTEGER DEFAULT 0"),
                ("day_date", "TEXT DEFAULT ''"),
                ("ref_by", "INTEGER DEFAULT 0"),
                ("ref_count", "INTEGER DEFAULT 0"),
                ("bonus_date", "TEXT DEFAULT ''"),
                ("banned", "INTEGER DEFAULT 0"),
            ):
                try:
                    conn.execute(f"ALTER TABLE users ADD COLUMN {col} {typ}")
                except sqlite3.OperationalError:
                    pass
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS star_payments (
                    charge_id TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    payload TEXT NOT NULL,
                    offer_key TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    stars INTEGER NOT NULL,
                    credits INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT ''
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS bot_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL DEFAULT ''
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS spam_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    username TEXT DEFAULT '',
                    chat_id INTEGER DEFAULT 0,
                    action TEXT DEFAULT '',
                    created_at TEXT DEFAULT ''
                )
                """
            )


def ensure_user(uid, username=""):
    with _db_lock:
        with db() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO users (user_id, username, created_at) VALUES (?,?,?)",
                (uid, username or "", datetime.now().isoformat(timespec="seconds")),
            )
            if username:
                conn.execute("UPDATE users SET username=? WHERE user_id=?", (username, uid))


def get_user(uid):
    with _db_lock:
        ensure_user(uid)
        with db() as conn:
            row = conn.execute("SELECT * FROM users WHERE user_id=?", (uid,)).fetchone()
            return dict(row) if row else {}


_USER_COLUMNS = {
    "username", "free_date", "free_used", "balance", "total_queries",
    "admin_date", "admin_used", "premium_until", "day_limit", "day_used",
    "day_date", "ref_by", "ref_count", "bonus_date", "banned", "created_at",
}


def set_user(uid, **kwargs):
    if not kwargs:
        return
    unknown = set(kwargs) - _USER_COLUMNS
    if unknown:
        raise ValueError(f"Geçersiz kullanıcı alanı: {sorted(unknown)}")
    cols = ", ".join(f"{k}=?" for k in kwargs)
    vals = list(kwargs.values()) + [uid]
    with _db_lock:
        with db() as conn:
            conn.execute(f"UPDATE users SET {cols} WHERE user_id=?", vals)


def get_setting(key, default=""):
    with _db_lock:
        with db() as conn:
            row = conn.execute(
                "SELECT value FROM bot_settings WHERE key=?", (str(key),)
            ).fetchone()
            return str(row[0]) if row else str(default)


def set_setting(key, value):
    with _db_lock:
        with db() as conn:
            conn.execute(
                "INSERT INTO bot_settings(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(key), str(value)),
            )


def daily_rights_enabled():
    return get_setting("daily_rights_enabled", "0") == "1"


def maintenance_enabled():
    return get_setting("maintenance_mode", "0") == "1"


def record_spam(uid, action=""):
    try:
        user = get_user(uid)
        with _db_lock:
            with db() as conn:
                conn.execute(
                    "INSERT INTO spam_logs "
                    "(user_id, username, chat_id, action, created_at) VALUES(?,?,?,?,?)",
                    (
                        int(uid),
                        user.get("username") or "",
                        int(uid),
                        str(action or "flood")[:240],
                        datetime.now().isoformat(timespec="seconds"),
                    ),
                )
                conn.execute(
                    "DELETE FROM spam_logs WHERE id NOT IN "
                    "(SELECT id FROM spam_logs ORDER BY id DESC LIMIT 500)"
                )
    except Exception:
        LOGGER.exception("Spam logu yazılamadı: uid=%s", uid)


def is_admin(uid):
    return uid in ADMIN_IDS


def set_blocked(uid, blocked=True):
    """Ban durumunu kalıcı olarak SQLite'a yazar."""
    ensure_user(uid)
    value = 1 if blocked else 0
    set_user(uid, banned=value)
    if value:
        BLOCKED_USERS.add(uid)
    else:
        BLOCKED_USERS.discard(uid)
    return bool(value)


def has_premium(uid):
    if is_admin(uid):
        return True
    until = (get_user(uid).get("premium_until") or "").strip()
    if not until:
        return False
    try:
        return datetime.fromisoformat(until) > datetime.now()
    except Exception:
        return False


def premium_left_text(uid):
    until = (get_user(uid).get("premium_until") or "").strip()
    if not until:
        return "—"
    try:
        dt = datetime.fromisoformat(until)
        left = dt - datetime.now()
        if left.total_seconds() <= 0:
            return "süresi doldu"
        days = left.days
        hours = left.seconds // 3600
        return f"{dt.strftime('%Y-%m-%d')} ({days}g {hours}s)"
    except Exception:
        return until


def day_limit_of(uid):
    return int(get_user(uid).get("day_limit") or 0)


def day_used_today(uid):
    u = get_user(uid)
    today = date.today().isoformat()
    if (u.get("day_date") or "") != today:
        return 0
    return int(u.get("day_used") or 0)


def day_left(uid):
    lim = day_limit_of(uid)
    if lim <= 0:
        return None
    return max(0, lim - day_used_today(uid))


def balance_of(uid):
    if is_admin(uid):
        return 9999
    return int(get_user(uid).get("balance") or 0)


def daily_right_available(uid):
    """Admin panelindeki günlük hak açıksa kullanıcıya günde bir hak verir."""
    if is_admin(uid) or not daily_rights_enabled():
        return False
    user = get_user(uid)
    today = date.today().isoformat()
    if (user.get("free_date") or "") != today:
        return True
    return int(user.get("free_used") or 0) < DAILY_RIGHTS_PER_DAY


def can_query(uid):
    if is_admin(uid):
        return True
    if daily_right_available(uid):
        return True
    if has_premium(uid):
        lim = day_limit_of(uid)
        if lim <= 0:
            return True
        return day_left(uid) > 0
    return balance_of(uid) > 0


def admin_daily_used(uid):
    u = get_user(uid)
    today = date.today().isoformat()
    if (u.get("admin_date") or "") != today:
        return 0
    return int(u.get("admin_used") or 0)


def use_query(uid):
    u = get_user(uid)
    total = int(u.get("total_queries") or 0) + 1
    today = date.today().isoformat()

    if is_admin(uid):
        used = admin_daily_used(uid)
        if (u.get("admin_date") or "") != today:
            used = 0
        used += 1
        set_user(uid, total_queries=total, admin_date=today, admin_used=used)
        if used > 0 and used % ADMIN_NOTIFY_EVERY == 0:
            try:
                tg_send_message(
                    uid,
                    f"⚠️ <b>Admin uyarı</b>\n"
                    f"Bugün <b>{used}</b> sorgu yaptın.\n"
                    f"Her {ADMIN_NOTIFY_EVERY} istekte bildirim gelir (engellenmez).",
                )
            except Exception:
                pass
        return True

    # Günlük hak açıksa, satın alınan bakiyeden önce günde bir kez tüketilir.
    if daily_right_available(uid):
        set_user(
            uid,
            free_date=today,
            free_used=1,
            total_queries=total,
        )
        return True

    if has_premium(uid):
        lim = day_limit_of(uid)
        if lim > 0:
            used = day_used_today(uid)
            if used >= lim:
                return False
            set_user(uid, day_date=today, day_used=used + 1, total_queries=total)
        else:
            set_user(uid, total_queries=total)
        return True

    bal = int(u.get("balance") or 0)
    if bal <= 0:
        return False
    set_user(uid, balance=bal - 1, total_queries=total)
    return True


def status_line(uid):
    if is_admin(uid):
        return (
            f"👑 Admin — <b>Sınırsız</b>\n"
            f"📊 Bugün: <b>{admin_daily_used(uid)}</b> istek "
            f"(her {ADMIN_NOTIFY_EVERY}'de uyarı)"
        )
    parts = [f"💰 Bakiye: <b>{balance_of(uid)}</b>"]
    if daily_rights_enabled():
        parts.append(
            f"🎁 Günlük hak: <b>{'hazır' if daily_right_available(uid) else 'kullanıldı'}</b>"
        )
    if has_premium(uid):
        parts.append(f"💎 Üyelik: <b>{premium_left_text(uid)}</b>")
        lim = day_limit_of(uid)
        if lim > 0:
            parts.append(f"📅 Günlük limit: <b>{day_used_today(uid)}/{lim}</b>")
        else:
            parts.append("📅 Günlük limit: <b>Sınırsız</b>")
    return "\n".join(parts)


def profile_text(uid):
    u = get_user(uid)
    uname = u.get("username") or "—"
    lines = [
        "👤 <b>Profilin</b>",
        "━━━━━━━━━━━━━━━━━━━━━",
        f"🆔 ID: <code>{uid}</code>",
        f"👤 @{_esc(uname)}" if uname != "—" else f"👤 Kullanıcı: <code>{uid}</code>",
    ]
    if is_admin(uid):
        lines.append(f"📊 Bugün (admin): <b>{admin_daily_used(uid)}</b> istek")
        lines.append("👑 Yetki: <b>Admin</b>")
    else:
        lim = day_limit_of(uid)
        if has_premium(uid) and lim > 0:
            lines.append(f"🔍 Bugün limite göre: <b>{day_used_today(uid)}/{lim}</b>")
        elif has_premium(uid):
            lines.append("🔍 Bugün: <b>Sınırsız üyelik</b>")
        lines.append(f"💰 İstek bakiyesi: <b>{balance_of(uid)}</b>")
        if daily_rights_enabled():
            lines.append(
                f"🎁 Günlük hak: <b>{'1 adet hazır' if daily_right_available(uid) else 'kullanıldı'}</b>"
            )
        if has_premium(uid):
            lines.append(f"💎 Üyelik bitiş: <b>{premium_left_text(uid)}</b>")
        else:
            lines.append("💎 Üyelik: <b>Yok</b>")

    bonus = (u.get("bonus_date") or "") == date.today().isoformat()
    lines.append(f"🎁 Günlük bonus: {'✅ alındı' if bonus else '❌ alınmadı'}")
    lines.append(f"👥 Davet edilen: <b>{int(u.get('ref_count') or 0)}</b>")
    lines.append("🎁 Her 2 başarılı davet = +1 sorgu hakkı")
    lines.append("")
    lines.append(f"🔗 Senin linkin:")
    lines.append(f"https://t.me/{BOT_USERNAME}?start={uid}")
    return "\n".join(lines)


def grant_premium(uid, days, day_limit=0):
    ensure_user(uid)
    until = (get_user(uid).get("premium_until") or "").strip()
    now = datetime.now()
    base = now
    if until:
        try:
            old = datetime.fromisoformat(until)
            if old > now:
                base = old
        except Exception:
            pass
    new_until = (base + timedelta(days=int(days))).isoformat(timespec="seconds")
    set_user(
        uid,
        premium_until=new_until,
        day_limit=int(day_limit),
        day_used=0,
        day_date=date.today().isoformat(),
    )
    return new_until


def add_balance(uid, amount):
    ensure_user(uid)
    amount = int(amount)
    if amount <= 0:
        return balance_of(uid)
    if is_admin(uid):
        bal = int(get_user(uid).get("balance") or 0)
    else:
        bal = balance_of(uid)
    set_user(uid, balance=bal + amount)
    return bal + int(amount)


def star_offer_from_payload(payload):
    prefix = "stars:"
    if not isinstance(payload, str) or not payload.startswith(prefix):
        return None
    offer_key = payload[len(prefix):]
    offer = STAR_OFFERS.get(offer_key)
    if not offer:
        return None
    return offer_key, offer


def claim_star_payment(charge_id, uid, payload, offer_key, offer, stars):
    """Aynı Telegram ödeme güncellemesini ikinci kez hak vermeden kaydet."""
    if not charge_id:
        return False
    with _db_lock:
        with db() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO star_payments
                (charge_id, user_id, payload, offer_key, kind, stars, credits, created_at)
                VALUES (?,?,?,?,?,?,?,?)
                """,
                (
                    str(charge_id), uid, payload, offer_key, offer["kind"],
                    int(stars), int(offer.get("credits") or 0),
                    datetime.now().isoformat(timespec="seconds"),
                ),
            )
            return cur.rowcount == 1


def stars_info_text():
    return (
        "💎 <b>Telegram Stars ile sorgu hakkı</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        "🔎 1 hak = 1 arama\n"
        "🎁 Admin panelinden açılırsa günde 1 günlük hak\n"
        "👥 2 arkadaş daveti = +1 sorgu hakkı\n\n"
        "📦 <b>Tek seferlik paketler</b>\n"
        "• 20 istek — <b>105 ⭐</b>\n"
        "• 50 istek — <b>250 ⭐</b>\n"
        "• 100 istek — <b>500 ⭐</b>\n"
        "• 500 istek — <b>2.000 ⭐</b>\n"
        "• 1000 istek — <b>3.000 ⭐</b> 🔥\n\n"
        "🔄 <b>30 günlük abonelik</b>\n"
        "• Günde 25 istek / ayda 750 istek — <b>1.100 ⭐</b>\n\n"
        "Ödeme Telegram Stars üzerinden yapılır; ödeme onaylandıktan sonra haklar otomatik eklenir."
    )


def referral_text(uid):
    link = f"https://t.me/{BOT_USERNAME}?start={uid}"
    encoded = quote(link, safe="")
    share_url = quote(
        "TeleStalkZERO'da sorgu hakkı kazanmak için katıl: " + link,
        safe="",
    )
    u = get_user(uid)
    count = int(u.get("ref_count") or 0)
    return (
        "👥 <b>Arkadaş davet sistemi</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        "2 arkadaşın botu linkinle başlatırsa +1 sorgu hakkı kazanırsın.\n"
        f"📊 Başarılı davet: <b>{count}</b>\n"
        f"🎁 Sonraki ödül: <b>{2 - (count % 2) if count % 2 else 2}</b> davet\n\n"
        f"🔗 Davet linkin:\n<code>{_esc(link)}</code>\n\n"
        f"Arkadaşına göndermek için: <a href=\"https://t.me/share/url?url={encoded}&text={share_url}\">Paylaş</a>"
    )


def paid_users_text():
    with _db_lock:
        with db() as conn:
            rows = conn.execute(
                """
                SELECT sp.user_id, COALESCE(u.username, '') AS username,
                       COUNT(*) AS payments,
                       COALESCE(SUM(sp.stars), 0) AS stars,
                       COALESCE(SUM(sp.credits), 0) AS credits,
                       MAX(sp.created_at) AS last_payment
                FROM star_payments sp
                LEFT JOIN users u ON u.user_id = sp.user_id
                GROUP BY sp.user_id, u.username
                ORDER BY last_payment DESC
                LIMIT 50
                """
            ).fetchall()
    if not rows:
        return "💳 <b>Satın alan kullanıcılar</b>\n━━━━━━━━━━━━━━━━━━━━━\nHenüz başarılı Stars ödemesi yok."
    lines = [
        "💳 <b>Satın alan kullanıcılar</b>",
        "━━━━━━━━━━━━━━━━━━━━━",
    ]
    for row in rows:
        name = f"@{row['username']}" if row["username"] else "kullanıcı adı yok"
        lines.append(
            f"• <code>{row['user_id']}</code> { _esc(name) } — "
            f"{row['credits']} hak / {row['stars']} ⭐ — {row['payments']} ödeme"
        )
    text = "\n".join(lines)
    return text[:3900]


def spam_logs_text():
    with _db_lock:
        with db() as conn:
            rows = conn.execute(
                "SELECT user_id, username, action, created_at "
                "FROM spam_logs ORDER BY id DESC LIMIT 50"
            ).fetchall()
    if not rows:
        return (
            "🚨 <b>Spam logları</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━\n"
            "Kayıtlı flood/spam olayı yok."
        )
    lines = [
        "🚨 <b>Spam / flood logları</b>",
        "━━━━━━━━━━━━━━━━━━━━━",
    ]
    for row in rows:
        username = f"@{row['username']}" if row["username"] else "kullanıcı adı yok"
        lines.append(
            f"• <code>{row['user_id']}</code> { _esc(username) }\n"
            f"  🕒 {row['created_at']} · {_esc(row['action'] or 'flood')}"
        )
    return "\n".join(lines)[:3900]


def notify_admins(text):
    for admin_id in ADMIN_IDS:
        try:
            tg_send_message(admin_id, text)
        except Exception:
            LOGGER.exception("Admin bildirimi gönderilemedi: uid=%s", admin_id)


# ══════════════════════════════════════════════════════════════
#  API
# ══════════════════════════════════════════════════════════════
def api_headers():
    return {
        # OkoPanel dokümanındaki birincil kimlik doğrulama başlığı.
        "X-API-Key": SEARCH_API_KEY,
        # Bazı panel sürümleri Bearer biçimini de kabul ediyor. Ham anahtarı
        # Authorization'a koymak, özellikle anahtar içinde ':' varsa hatalıdır.
        "Authorization": f"Bearer {SEARCH_API_KEY}",
        "Accept": "application/json",
    }


class RetryableAPIError(RuntimeError):
    def __init__(self, message, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


def _retry_after_seconds(response):
    raw = (response.headers.get("Retry-After") or "").strip()
    try:
        return max(0.0, min(API_BACKOFF_MAX, float(raw)))
    except (TypeError, ValueError):
        return None


def _api_error_detail(response):
    """5xx yanıtındaki güvenli hata özetini log için çıkarır."""
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        detail = payload.get("error") or payload.get("message") or payload.get("detail")
        if detail:
            return str(detail)[:180]
    try:
        return response.text.strip()[:180]
    except Exception:
        return ""


def _api_get(url, params, timeout):
    # Hem global istek aralığı hem de eşzamanlı istek sınırı uygulanır.
    with API_SEMAPHORE:
        API_RATE_LIMITER.wait()
        return API_SESSION.get(
            url,
            headers=api_headers(),
            params=params,
            timeout=(API_CONNECT_TIMEOUT, timeout),
        )


def _decode_api_response(response):
    status = response.status_code
    if status == 401:
        return {"ok": False, "error": "API yetkisiz (key hatalı)", "_fatal": True}
    if status == 403:
        return {"ok": False, "error": "API erişimi reddetti", "_fatal": True}
    if status == 429:
        raise RetryableAPIError(
            "API hız limiti uyguladı", _retry_after_seconds(response)
        )
    if status == 408 or 500 <= status <= 599:
        detail = _api_error_detail(response)
        suffix = f": {detail}" if detail else ""
        raise RetryableAPIError(
            f"API geçici hata döndürdü ({status}){suffix}",
            _retry_after_seconds(response),
        )
    if status >= 400:
        return {"ok": False, "error": f"API HTTP hatası ({status})"}

    try:
        payload = response.json()
    except ValueError:
        return {"ok": False, "error": f"API geçersiz JSON döndürdü ({status})"}
    if not isinstance(payload, dict):
        return {"ok": False, "error": "API yanıt biçimi geçersiz"}
    return payload


def _is_pending(payload):
    if not isinstance(payload, dict):
        return False

    containers = [payload, payload.get("meta"), payload.get("data")]
    for container in containers:
        if not isinstance(container, dict):
            continue
        status = str(container.get("status") or "").lower()
        if status in {"pending", "queued", "processing", "running", "in_progress"}:
            return True
    return False


def _response_data(payload):
    """Yeni panelin data/result sarmalayıcılarını tek veri alanına indirger."""
    if not isinstance(payload, dict):
        return {}

    data = payload.get("data")
    if isinstance(data, dict):
        nested = data.get("result")
        if isinstance(nested, (dict, list)) and not any(
            key in data for key in ("main", "bases", "profile_all", "records", "entries")
        ):
            return nested
        return data
    if isinstance(data, list):
        return data

    result = payload.get("result")
    if isinstance(result, (dict, list)):
        return result
    return {}


def _api_endpoint(path):
    """Sağlayıcı yolunu, taban URL'yi bozmadan oluşturur."""
    path = str(path or "").strip()
    if path.startswith("http://") or path.startswith("https://"):
        return path
    return urljoin(f"{SEARCH_API_URL.rstrip('/')}/", path.lstrip("/"))


def _poll_again_in(payload, default=None):
    if default is None:
        default = API_POLL_INTERVAL
    if not isinstance(payload, dict):
        return default
    for container in (payload.get("meta"), payload.get("data")):
        if not isinstance(container, dict):
            continue
        raw = container.get("poll_again_in")
        try:
            return max(1.0, min(15.0, float(raw)))
        except (TypeError, ValueError):
            continue
    return default


def _poll_url(payload, fallback_url=None):
    if not isinstance(payload, dict):
        return None

    meta = payload.get("meta") or {}
    response_data = payload.get("data") or {}
    containers = (meta, response_data, payload)
    poll = None
    for container in containers:
        if isinstance(container, dict):
            poll = container.get("poll") or container.get("poll_url")
            if poll:
                break

    # OkoPanel V2.2 dokümanı ayrı bir result rotası vermiyor; queued yanıt
    # için aynı /one?query isteğinin birkaç saniye sonra tekrarlanmasını
    # söylüyor. Sadece sağlayıcı açıkça poll adresi verirse onu kullan.
    if not poll and fallback_url:
        poll = fallback_url
    if not poll:
        return None
    poll = str(poll)
    return _api_endpoint(poll)


def _resolve_pending(payload, fallback_url=None, fallback_params=None):
    """202 pending yanıtını result endpointinden tamamlanana kadar bekler."""
    if not _is_pending(payload):
        return payload

    poll_url = _poll_url(payload, fallback_url)
    if not poll_url:
        return {
            "ok": False,
            "error": "API isteği kuyruğa alındı fakat takip adresi dönmedi.",
        }

    LOGGER.info("API sonucu pending; result polling başlıyor (maks %.0fs)", API_POLL_MAX_WAIT)

    poll_params = dict(fallback_params or {}) if poll_url == fallback_url else {}
    next_wait = _poll_again_in(payload)

    deadline = time.monotonic() + API_POLL_MAX_WAIT
    transient_errors = 0
    while time.monotonic() < deadline:
        remaining = deadline - time.monotonic()
        time.sleep(min(next_wait, max(0.0, remaining)))
        if time.monotonic() >= deadline:
            break

        try:
            response = _api_get(
                poll_url,
                poll_params,
                min(API_TIMEOUT, max(10.0, deadline - time.monotonic())),
            )
            result = _decode_api_response(response)
            if not _is_pending(result):
                LOGGER.info("API result polling tamamlandı")
                return result
            transient_errors = 0
            # Sağlayıcı yeni bir poll adresi vermediyse aynı endpointte kal.
            # Dokümante edilmemiş /result/{id} rotasına kendiliğinden geçme;
            # OkoPanel V2.2 queued yanıtlarını /one isteğini tekrarlayarak
            # tamamlıyor.
            next_poll_url = _poll_url(result, fallback_url=poll_url)
            if next_poll_url:
                if next_poll_url != poll_url:
                    poll_params = {}
                poll_url = next_poll_url
            next_wait = _poll_again_in(result)
        except RetryableAPIError as exc:
            transient_errors += 1
            LOGGER.warning(
                "Result polling geçici hata (%s/%s): %s",
                transient_errors,
                API_POLL_MAX_TRANSIENT_ERRORS,
                str(exc)[:180],
            )
            # Sonuç endpoint'i hazır olana kadar 502/503/429 döndürebilir.
            # Bu hatayı arama API'sine taşıyıp kullanıcıya genel timeout vermek
            # yerine toplam bekleme penceresi içinde tekrar deniyoruz.
            next_wait = _backoff_seconds(
                min(transient_errors, 4), exc.retry_after
            )
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError, socket.gaierror) as exc:
            transient_errors += 1
            LOGGER.warning(
                "Result polling bağlantı hatası (%s/%s): %s",
                transient_errors,
                API_POLL_MAX_TRANSIENT_ERRORS,
                type(exc).__name__,
            )
            next_wait = min(API_BACKOFF_MAX, API_BACKOFF_BASE)
        except requests.exceptions.RequestException as exc:
            transient_errors += 1
            LOGGER.warning(
                "Result polling isteği başarısız (%s/%s): %s",
                transient_errors,
                API_POLL_MAX_TRANSIENT_ERRORS,
                type(exc).__name__,
            )
            next_wait = min(API_BACKOFF_MAX, API_BACKOFF_BASE)

    return {
        "ok": False,
        "error": "API işlemi beklenen sürede tamamlanmadı. Lütfen tekrar deneyin.",
    }


def _backoff_seconds(attempt, retry_after=None):
    if retry_after is not None:
        return retry_after
    base = API_BACKOFF_BASE * (2 ** max(0, attempt - 1))
    return min(API_BACKOFF_MAX, base + random.uniform(0, 0.5))


def _lookup_endpoint(url, params, timeout):
    return _resolve_pending(
        _decode_api_response(_api_get(url, params, timeout)),
        fallback_url=url,
        fallback_params=params,
    )


def _has_result_data(payload):
    if not isinstance(payload, dict) or not payload.get("ok"):
        return False
    data = _response_data(payload)
    if not isinstance(data, dict):
        return bool(data)
    return any(data.get(key) for key in ("main", "bases", "profile_all", "records", "entries"))


def _is_ambiguous_telegram_result(payload):
    """Provider'ın sayıyı telefon sanıp seçim isteyen yanıtını ayırt eder."""
    if not isinstance(payload, dict):
        return False
    data = _response_data(payload)
    if not isinstance(data, dict):
        return False
    main = data.get("main") or {}
    if isinstance(main, dict):
        if any("Выберите подходящий вариант" in str(key) for key in main):
            return True
        if any("номер телефона" in str(value).lower() for value in main.values()):
            return True
    for base in data.get("bases") or []:
        if isinstance(base, dict) and "Не удалось определить тип запроса" in str(
            base.get("name") or ""
        ):
            return True
    return False


def api_lookup(query: str, kind: str | None = None, timeout: float = API_TIMEOUT,
               retries: int = API_RETRIES, retry_wait: float = API_BACKOFF_BASE):
    query = (query or "").strip()
    if not query:
        return {"ok": False, "error": "Boş sorgu"}
    if len(query) > MAX_QUERY_LENGTH:
        return {
            "ok": False,
            "error": f"Sorgu çok uzun. En fazla {MAX_QUERY_LENGTH} karakter kullanın.",
        }
    if not API_CIRCUIT.allow():
        return {
            "ok": False,
            "error": "Arama servisi geçici olarak koruma modunda. Birkaç saniye sonra tekrar deneyin.",
        }

    timeout = max(5.0, min(float(timeout), 120.0))
    retries = max(0, min(4, int(retries)))

    q = query
    # OkoPanel, Telegram kullanıcı adını @ işaretiyle verdiğimizde
    # meta.kind=telegram döndürür. İşareti kaldırmak sorguyu genel "query"
    # sınıfına düşürüp sağlayıcının yanlış akış metnini göstermesine neden
    # oluyordu. Sayısal Telegram ID'lerine @ eklenmez.
    if kind == "telegram_id":
        # /telegramid akışı, kullanıcıdan gelen tg123... biçimini aynen
        # sağlayıcıya taşır; burada başına @ eklemek yanlış olur.
        q = q.strip().lower()
    elif kind == "telegram":
        q = q.strip()
        if q and not q.startswith("@") and not q.isdigit():
            q = f"@{q}"

    for attempt in range(1, retries + 2):
        try:
            # OkoPanel V2.2 tüm sorgu türlerini /one üzerinden otomatik
            # sınıflandırıyor. Servis menüsü yalnızca Telegram mesajındaki
            # kesin etiketi korur; sağlayıcıya eski /lookup veya /v1 rotasını
            # dayatmak username sonuçlarını yanlış akışa sokuyordu.
            data = _lookup_endpoint(
                _api_endpoint(SEARCH_API_ENDPOINT),
                {"query": q},
                timeout,
            )

            # Sayısal Telegram ID'lerinde /one bazı sürümlerde telefon/ID
            # seçimi döndürebilir. Varsa eski tipli endpointi yalnızca bu özel
            # durumda dene; kullanıcı adlarında ikinci istek atma.
            if kind == "telegram" and q.isdigit() and _is_ambiguous_telegram_result(data):
                typed = _lookup_endpoint(
                    _api_endpoint("/v1/lookup"),
                    {"type": "telegram_id", "query": q},
                    timeout,
                )
                if _has_result_data(typed) or typed.get("_fatal"):
                    data = typed

            API_CIRCUIT.success()
            data.pop("_fatal", None)
            return data

        except RetryableAPIError as exc:
            API_CIRCUIT.failure()
            if attempt > retries:
                LOGGER.warning("Arama API geçici hatası: %s", str(exc)[:220])
                return {
                    "ok": False,
                    "error": "Arama servisi geçici olarak yanıt vermiyor. Lütfen biraz sonra tekrar deneyin.",
                }
            delay = _backoff_seconds(attempt, exc.retry_after)
            LOGGER.warning(
                "API tekrar denemesi: neden=%s deneme=%s/%s bekleme=%.1fs",
                type(exc).__name__, attempt, retries + 1, delay,
            )
            time.sleep(delay)

        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError, socket.gaierror) as exc:
            API_CIRCUIT.failure()
            if attempt > retries:
                LOGGER.warning("Arama API bağlantı hatası: %s", type(exc).__name__)
                return {
                    "ok": False,
                    "error": "Arama sunucusuna şu an ulaşılamıyor. Birkaç saniye sonra tekrar deneyin.",
                }
            delay = _backoff_seconds(attempt, None)
            LOGGER.warning(
                "API bağlantı/timeout; deneme=%s/%s bekleme=%.1fs",
                attempt, retries + 1, delay,
            )
            time.sleep(delay)

        except requests.exceptions.RequestException as exc:
            API_CIRCUIT.failure()
            LOGGER.warning("Arama API isteği başarısız: %s", type(exc).__name__)
            return {"ok": False, "error": "API isteği tamamlanamadı"}

        except Exception:
            API_CIRCUIT.failure()
            LOGGER.exception("Beklenmeyen arama API hatası")
            return {"ok": False, "error": "Beklenmeyen API hatası"}

    return {"ok": False, "error": "API isteği tamamlanamadı"}


def _esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _has_material_result(data: dict) -> bool:
    """Sağlayıcı yalnızca giriş/başlangıç notu döndürdüyse veri sayma."""
    if not isinstance(data, dict):
        return bool(data)

    for key in (
        "main",
        "profile_all",
        "addresses",
        "social_profiles",
        "banks",
        "phonebook_names",
        "crossings",
        "phone_reviews",
        "tg",
        "account",
        "countries",
        "report_meta",
    ):
        if data.get(key):
            return True

    for base in data.get("bases") or []:
        if not isinstance(base, dict):
            continue
        if any(base.get(key) for key in ("records", "entries")):
            return True
    return False


def format_result(payload: dict, title: str = "Sonuç", service_label: str | None = None) -> str:
    if not payload:
        return "❌ Boş yanıt."
    if not payload.get("ok", True) and payload.get("error"):
        return f"❌ <b>Hata:</b> {_esc(payload.get('error'))}"

    data = _response_data(payload)
    if not isinstance(data, dict):
        data = {"records": data} if data else {}
    meta = payload.get("meta") or {}
    if not isinstance(meta, dict):
        meta = {}
    raw_data = payload.get("data")
    if isinstance(raw_data, dict):
        for key in ("query", "kind", "duration_ms"):
            if key not in meta and raw_data.get(key) is not None:
                meta[key] = raw_data[key]
    msg = payload.get("message") or data.get("message") or ""
    has_material = _has_material_result(data)
    if not has_material:
        msg = "Kullanılabilir kayıt bulunamadı"

    lines = [f"🔎 <b>{_esc(title)}</b>", "━━━━━━━━━━━━━━━━━━━━━"]
    if meta.get("query"):
        lines.append(f"📌 Sorgu: <code>{_esc(meta.get('query'))}</code>")
    # Sağlayıcının otomatik sınıflandırmasını kullanıcıya servis etiketi olarak
    # göstermiyoruz. Seçilen Telegram/Telefon/VK menüsü kesin kaynaktır.
    display_kind = service_label or meta.get("kind")
    if display_kind:
        lines.append(f"🏷 Tür: <b>{_esc(display_kind)}</b>")
    if meta.get("duration_ms"):
        lines.append(f"⏱ {meta.get('duration_ms')} ms")
    if msg:
        lines.append(f"💬 {_esc(msg)}")

    main = data.get("main") or {}
    if isinstance(main, dict) and main:
        lines.append("")
        lines.append("<b>📋 Ana bilgiler</b>")
        for k, v in main.items():
            if v in (None, "", []):
                continue
            if isinstance(v, (list, dict)):
                v = str(v)
            lines.append(f"• <b>{_esc(k)}:</b> {_esc(v)}")

    bases = data.get("bases") or []
    printable_bases = [
        base
        for base in bases[:8]
        if isinstance(base, dict)
        and any(base.get(key) for key in ("records", "entries"))
    ]
    if printable_bases:
        lines.append("")
        lines.append("<b>🗂 Kaynaklar</b>")
        for b in printable_bases:
            name = b.get("name") or "Kaynak"
            lines.append(f"\n🔹 <b>{_esc(name)}</b>")
            for key in ("records", "entries"):
                for rec in (b.get(key) or [])[:5]:
                    if isinstance(rec, dict):
                        bits = [
                            f"{_esc(rk)}: {_esc(rv)}"
                            for rk, rv in rec.items()
                            if rv not in (None, "", [])
                        ]
                        if bits:
                            lines.append("  · " + " | ".join(bits))
                    else:
                        lines.append(f"  · {_esc(rec)}")
            for inf in (b.get("info") or [])[:8]:
                lines.append(f"  · {_esc(inf)}")

    if not has_material:
        lines.append("")
        lines.append(
            "⚠️ Sağlayıcı bu sorgu için yalnızca başlangıç/giriş mesajı döndürdü; "
            "kullanılabilir Telegram kaydı bulunamadı."
        )

    profile = data.get("profile_all") or []
    if profile:
        lines.append("")
        lines.append("<b>👤 Profil özeti</b>")
        for p in profile[:12]:
            field = p.get("field") or "?"
            shown = []
            for vv in (p.get("values") or [])[:3]:
                shown.append(_esc(vv.get("value") if isinstance(vv, dict) else vv))
            if shown:
                lines.append(f"• <b>{_esc(field)}:</b> {', '.join(shown)}")

    tr, sc = data.get("total_records"), data.get("source_count")
    if tr is not None or sc is not None:
        lines.append("")
        if tr is not None:
            lines.append(f"📊 Kayıt: <b>{tr}</b>")
        if sc is not None:
            lines.append(f"📚 Kaynak: <b>{sc}</b>")

    text = "\n".join(lines)
    if len(text) > 3900:
        text = text[:3900] + "\n\n… (kısaltıldı)"
    return text


# ══════════════════════════════════════════════════════════════
#  KLAVYELER
# ══════════════════════════════════════════════════════════════
def home_kb(uid):
    mk = InlineKeyboardMarkup(row_width=1)
    mk.add(_btn("🔍 Aramaya Başla", "search_menu", "primary"))
    mk.add(_btn("📚 Komutlar ve örnekler", "commands", "primary"))
    mk.add(_btn("💎 Stars ile Hak Al", "get_balance_info", "success"))
    mk.add(_btn("👥 Arkadaş Davet Et", "referrals", "primary"))
    row = [_btn("👤 Profil", "profile", "primary")]
    if is_admin(uid):
        row.append(_btn("🛡 Admin", "admin_panel", "danger"))
    mk.row(*row)
    return mk


def search_kb():
    mk = InlineKeyboardMarkup(row_width=2)
    mk.add(
        _btn("🆔 ID", "q_id", "primary"),
        _btn("✈️ Telegram", "q_telegram", "primary"),
    )
    mk.add(
        _btn("🆔 Telegram ID", "q_telegram_id", "primary"),
        _btn("📱 Telefon", "q_phone", "primary"),
    )
    mk.add(
        _btn("🕵️ Ad Soyad", "q_fio", "success"),
        _btn("📧 Email", "q_email", "success"),
    )
    mk.add(
        _btn("🚘 VIN", "q_vin", "danger"),
        _btn("🚗 Plaka", "q_plate", "danger"),
    )
    mk.add(
        _btn("📄 Pasaport", "q_passport", "danger"),
        _btn("📄 SNILS", "q_snils", "danger"),
    )
    mk.add(
        _btn("🏢 INN", "q_inn", "success"),
        _btn("🪪 Ehliyet", "q_vu", "success"),
    )
    mk.add(
        _btn("🏚 Adres", "q_address", "primary"),
        _btn("🏚 Kadastro", "q_cadastral", "primary"),
    )
    mk.add(
        _btn("🌐 IP / Domain", "q_ip", "primary"),
        _btn("🔵 VK", "q_vk", "success"),
    )
    mk.add(
        _btn("🎵 TikTok", "q_tiktok", "success"),
        _btn("📸 Instagram", "q_instagram", "success"),
    )
    mk.add(
        _btn("🟠 OK.ru", "q_ok", "success"),
        _btn("🏷 Etiket", "q_tag", "primary"),
    )
    mk.add(_btn("💎 Stars ile Hak Al", "get_balance_info", "success"))
    mk.add(_btn("◀️ Geri", "home", "primary"))
    return mk


def back_kb(to="home"):
    mk = InlineKeyboardMarkup()
    mk.add(_btn("◀️ Geri", to, "primary"))
    return mk


def profile_kb(uid):
    mk = InlineKeyboardMarkup(row_width=1)
    mk.add(_btn("💎 Stars ile Hak Al", "get_balance_info", "success"))
    mk.add(_btn("👥 Arkadaş Davet Et", "referrals", "primary"))
    if is_admin(uid):
        mk.add(_btn("🛡 Admin Panel", "admin_panel", "danger"))
    mk.add(_btn("◀️ Geri", "home", "primary"))
    return mk


def stars_kb():
    mk = InlineKeyboardMarkup(row_width=1)
    for key in ("pack_20", "pack_50", "pack_100", "pack_500", "pack_1000"):
        offer = STAR_OFFERS[key]
        label = f"💎 {offer['credits']} istek — {offer['stars']} ⭐"
        mk.add(_btn(label, f"buy_{key}", "success"))
    sub = STAR_OFFERS["sub_30"]
    mk.add(_btn(f"🔄 30 gün / {sub['stars']} ⭐", "buy_sub_30", "primary"))
    mk.add(_btn("👥 Davet linkim", "referrals", "primary"))
    mk.add(_btn("◀️ Geri", "home", "danger"))
    return mk


def referral_kb():
    mk = InlineKeyboardMarkup(row_width=1)
    mk.add(_btn("💎 Stars ile Hak Al", "get_balance_info", "success"))
    mk.add(_btn("◀️ Geri", "home", "primary"))
    return mk


def commands_text():
    return (
        "📚 <b>Komutlar ve kullanım örnekleri</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        "🕵️ <b>Kimlik / Kişilik</b>\n"
        "<code>/adsoyad Ivan Ivanov</code> — ad, soyad, kısmi FİO\n"
        "<code>/id 123456789</code> — sayısal ID\n\n"
        "📲 <b>İletişim</b>\n"
        "<code>/telefon 79123456789</code> — telefon\n"
        "<code>/email example@example.com</code> — email\n\n"
        "🚘 <b>Ulaşım</b>\n"
        "<code>/plaka A123BC777</code> — araç plakası\n"
        "<code>/vin XTA00000000000000</code> — VIN\n\n"
        "💬 <b>Sosyal ağlar</b>\n"
        "<code>/vk vk.com/username</code>\n"
        "<code>/tiktok tiktok.com/@username</code>\n"
        "<code>/instagram instagram.com/username</code>\n"
        "<code>/ok ok.ru/profile/123</code>\n\n"
        "📟 <b>Telegram</b>\n"
        "<code>/telegram @username</code> — kullanıcı adı\n"
        "<code>/telegramid tg123456789</code> — Telegram ID\n"
        "<i>Telegram ID için tg öneki, sayının telefon sanılmasını azaltır.</i>\n\n"
        "📄 <b>Belgeler</b>\n"
        "<code>/vu 9901234567</code> — ehliyet\n"
        "<code>/passport 4509123456</code> — pasaport\n"
        "<code>/snils 11223344595</code> — SNILS\n"
        "<code>/inn 7701234567</code> — INN / şirket\n\n"
        "🌐 <b>Online izler</b>\n"
        "<code>/tag meslek şehir</code> — etiket/rehber sorgusu\n"
        "<code>/ip 8.8.8.8</code> veya <code>/domain example.com</code>\n\n"
        "🏚 <b>Adres / taşınmaz</b>\n"
        "<code>/adr Moskova, Lenin 1</code>\n"
        "<code>/cadastral 77:01:0001001:1234</code>\n\n"
        "💡 Komutu tek başına yazarsan bot senden değeri ister."
    )


def commands_kb():
    mk = InlineKeyboardMarkup(row_width=1)
    mk.add(_btn("🔍 Sorgu menüsünü aç", "search_menu", "primary"))
    mk.add(_btn("🏠 Ana menü", "home", "primary"))
    return mk


def maintenance_text():
    return (
        "🛠 <b>Bakım modu aktif</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        "Bot şu anda bakımda. Lütfen daha sonra tekrar deneyin."
    )


def maintenance_guard(msg):
    """Bakım sırasında yalnızca adminin komut ve sorgu akışını kullanmasına izin verir."""
    uid = msg.from_user.id
    if is_admin(uid) or not maintenance_enabled():
        return False
    with _state_lock:
        USER_STATE.pop(uid, None)
    tg_reply_to(msg, maintenance_text())
    return True


def admin_kb():
    mk = InlineKeyboardMarkup(row_width=1)
    mk.add(_btn("💰 Bakiye Ver", "adm_bal", "success"))
    mk.add(_btn("📅 Üyelik Ver (süre + limit)", "adm_prem", "primary"))
    daily_label = "✅ Günlük hak: Açık" if daily_rights_enabled() else "⛔ Günlük hak: Kapalı"
    maintenance_label = "🛠 Bakım modu: Açık" if maintenance_enabled() else "🟢 Bakım modu: Kapalı"
    mk.add(_btn(daily_label, "adm_daily", "success"))
    mk.add(_btn(maintenance_label, "adm_maintenance", "danger"))
    mk.add(_btn("🚫 Kullanıcı Banla / Aç", "adm_ban", "danger"))
    mk.add(_btn("💳 Satın Alan Kullanıcılar", "adm_buyers", "primary"))
    mk.add(_btn("🚨 Spam Logları", "adm_spam", "danger"))
    mk.add(_btn("📊 Kullanıcı Bilgi", "adm_info", "primary"))
    mk.add(_btn("◀️ Geri", "home", "danger"))
    return mk


# OkoPanel V2.2'nin belgelenen türleri ve kullanıcıya sunulan yardımcı
# biçimler. Her buton/komut kendi `kind` değerini korur; sağlayıcıya yine tek
# ve belgelenmiş GET /one?query=... isteği gönderilir.
PROMPTS = {
    "id": "🆔 <b>ID Sorgusu</b>\n━━━━━━━━━━━━━━━━━━━━━\nTelegram ID veya sayısal ID gönder.\nÖrnek: <code>123456789</code>",
    "telegram": "✈️ <b>Telegram Kullanıcı Adı</b>\n━━━━━━━━━━━━━━━━━━━━━\n@kullanıcı adını gönder.\nÖrnek: <code>@username</code>",
    "telegram_id": "🆔 <b>Telegram ID</b>\n━━━━━━━━━━━━━━━━━━━━━\nID'yi <code>tg</code> önekiyle veya düz sayı olarak gönder.\nÖrnek: <code>tg123456789</code>",
    "phone": "📱 <b>Telefon Sorgusu</b>\n━━━━━━━━━━━━━━━━━━━━━\nÜlke koduyla telefon gönder.\nÖrnek: <code>79123456789</code>",
    "fio": "🕵️ <b>Ad Soyad / FİO</b>\n━━━━━━━━━━━━━━━━━━━━━\nTam veya kısmi ad-soyad gönder.\nÖrnek: <code>Ivan Ivanov</code>",
    "email": "📧 <b>Email Sorgusu</b>\n━━━━━━━━━━━━━━━━━━━━━\nE-posta adresi gönder.\nÖrnek: <code>example@example.com</code>",
    "vin": "🚘 <b>VIN Sorgusu</b>\n━━━━━━━━━━━━━━━━━━━━━\n17 karakterlik VIN gönder.\nÖrnek: <code>XTA00000000000000</code>",
    "plate": "🚗 <b>Plaka Sorgusu</b>\n━━━━━━━━━━━━━━━━━━━━━\nAraç plakasını gönder.\nÖrnek: <code>A123BC777</code>",
    "passport": "📄 <b>Pasaport Sorgusu</b>\n━━━━━━━━━━━━━━━━━━━━━\nPasaport numarasını gönder.\nÖrnek: <code>4509123456</code>",
    "snils": "📄 <b>SNILS Sorgusu</b>\n━━━━━━━━━━━━━━━━━━━━━\nSNILS numarasını gönder.\nÖrnek: <code>11223344595</code>",
    "inn": "🏢 <b>INN / Vergi Kimliği</b>\n━━━━━━━━━━━━━━━━━━━━━\nINN veya şirket vergi numarasını gönder.\nÖrnek: <code>7701234567</code>",
    "vu": "🪪 <b>Ehliyet Sorgusu</b>\n━━━━━━━━━━━━━━━━━━━━━\nEhliyet numarasını gönder.\nÖrnek: <code>9901234567</code>",
    "address": "🏚 <b>Adres Sorgusu</b>\n━━━━━━━━━━━━━━━━━━━━━\nŞehir ve adres gönder.\nÖrnek: <code>Moskova, Lenin 1</code>",
    "cadastral": "🏚 <b>Kadastro Sorgusu</b>\n━━━━━━━━━━━━━━━━━━━━━\nKadastro numarasını gönder.\nÖrnek: <code>77:01:0001001:1234</code>",
    "ip": "🌐 <b>IP / Domain Sorgusu</b>\n━━━━━━━━━━━━━━━━━━━━━\nIP veya alan adı gönder.\nÖrnek: <code>8.8.8.8</code> ya da <code>example.com</code>",
    "vk": "🔵 <b>VKontakte Sorgusu</b>\n━━━━━━━━━━━━━━━━━━━━━\nVK kullanıcı adı, link veya ID gönder.\nÖrnek: <code>vk.com/username</code>",
    "tiktok": "🎵 <b>TikTok Sorgusu</b>\n━━━━━━━━━━━━━━━━━━━━━\nTikTok kullanıcı adı veya link gönder.\nÖrnek: <code>tiktok.com/@username</code>",
    "instagram": "📸 <b>Instagram Sorgusu</b>\n━━━━━━━━━━━━━━━━━━━━━\nInstagram kullanıcı adı veya link gönder.\nÖrnek: <code>instagram.com/username</code>",
    "ok": "🟠 <b>OK.ru Sorgusu</b>\n━━━━━━━━━━━━━━━━━━━━━\nOK.ru profil linki veya ID gönder.\nÖrnek: <code>ok.ru/profile/123</code>",
    "tag": "🏷 <b>Etiket / Telefon Rehberi</b>\n━━━━━━━━━━━━━━━━━━━━━\nMeslek, şehir veya anahtar kelime gönder.\nÖrnek: <code>doktor Ankara</code>",
}

TITLES = {
    "id": "ID",
    "telegram": "Telegram",
    "telegram_id": "Telegram ID",
    "phone": "Telefon",
    "fio": "Ad Soyad",
    "email": "Email",
    "vin": "VIN",
    "plate": "Plaka",
    "passport": "Pasaport",
    "snils": "SNILS",
    "inn": "INN",
    "vu": "Ehliyet",
    "address": "Adres",
    "cadastral": "Kadastro",
    "ip": "IP / Domain",
    "vk": "VKontakte",
    "tiktok": "TikTok",
    "instagram": "Instagram",
    "ok": "OK.ru",
    "tag": "Etiket",
}

SERVICE_NAMES = dict(TITLES)

# Buton akışına ek olarak her servis doğrudan Telegram komutuyla da
# başlatılabilir. Alias'lar aynı işlevi paylaşır; sonuç etiketi seçilen
# servise göre sabit kalır.
SEARCH_COMMANDS = {
    "id": "id",
    "telegram": "telegram",
    "tg": "telegram",
    "telegramid": "telegram_id",
    "tgid": "telegram_id",
    "telefon": "phone",
    "phone": "phone",
    "adsoyad": "fio",
    "fio": "fio",
    "email": "email",
    "eposta": "email",
    "mail": "email",
    "vin": "vin",
    "plaka": "plate",
    "plate": "plate",
    "arac": "plate",
    "passport": "passport",
    "pasaport": "passport",
    "snils": "snils",
    "inn": "inn",
    "vu": "vu",
    "ehliyet": "vu",
    "adres": "address",
    "address": "address",
    "adr": "address",
    "cadastral": "cadastral",
    "kadastral": "cadastral",
    "kadastro": "cadastral",
    "ip": "ip",
    "domain": "ip",
    "site": "ip",
    "vk": "vk",
    "vkontakte": "vk",
    "tiktok": "tiktok",
    "instagram": "instagram",
    "ok": "ok",
    "odnoklassniki": "ok",
    "tag": "tag",
    "etiket": "tag",
}

PRIMARY_SEARCH_COMMANDS = (
    "id", "telegram", "telegramid", "telefon", "adsoyad", "email", "vin",
    "plaka", "passport", "snils", "inn", "vu", "adres", "cadastral", "ip",
    "vk", "tiktok", "instagram", "ok", "tag",
)


# ══════════════════════════════════════════════════════════════
#  CANLI YÜKLEME ANİMASYONU (100'e kadar, ~30 saniye)
# ══════════════════════════════════════════════════════════════
def _render_loading(chat_id, message_id, service_title, query_text, pct, stage_txt, blocks_total=14):
    pct = max(0, min(100, int(pct)))
    filled = max(0, min(blocks_total, int(blocks_total * pct / 100)))
    bar = "▰" * filled + "▱" * (blocks_total - filled)
    text = (
        f"🔍 <b>{service_title}</b>\n"
        f"{bar}  <b>{pct}%</b> — {stage_txt}\n"
        f"➤ Запрос: <code>{_esc(query_text)}</code>"
    )
    cache_key = (chat_id, message_id)
    with _progress_lock:
        if _PROGRESS_LAST_TEXT.get(cache_key) == text:
            return True
        if len(_PROGRESS_LAST_TEXT) > 2000:
            _PROGRESS_LAST_TEXT.clear()
        _PROGRESS_LAST_TEXT[cache_key] = text

    result = tg_edit_message_text(text, chat_id, message_id)
    if result is None:
        with _progress_lock:
            _PROGRESS_LAST_TEXT.pop(cache_key, None)
    return result


def live_loading(chat_id, message_id, service_title, query_text, stop_event):
    """
    Sayaç 0 → 100 arası ilerler; Telegram'a en fazla PROGRESS_INTERVAL
    aralığında bir edit gönderilir.
    stop_event.set() çağrılırsa erken %100'e atlar ve çıkar.
    """
    blocks_total = 14
    STEP_INTERVAL = 0.25

    stages = [
        (5,   "bağlantı kuruluyor"),
        (15,  "sunucuya ulaşılıyor"),
        (28,  "sorgu hazırlanıyor"),
        (42,  "veritabanı taranıyor"),
        (58,  "kayıtlar çekiliyor"),
        (72,  "kaynaklar kontrol ediliyor"),
        (85,  "sonuçlar derleniyor"),
        (95,  "doğrulanıyor"),
        (100, "tamamlandı"),
    ]

    def _stage_for(pct):
        for lim, txt in stages:
            if pct <= lim:
                return txt
        return stages[-1][1]

    last_render_at = 0.0
    last_pct = -1

    def maybe_render(pct, stage, force=False):
        nonlocal last_render_at, last_pct
        now = time.monotonic()
        if force or last_pct < 0 or now - last_render_at >= PROGRESS_INTERVAL:
            _render_loading(
                chat_id, message_id, service_title, query_text,
                pct, stage, blocks_total,
            )
            last_render_at = now
            last_pct = pct

    try:
        maybe_render(0, "başlatılıyor", force=True)
        # API sonucu gelmeden "tamamlandı" göstermemek için 95'te dur.
        for pct in range(0, 96):
            if stop_event.is_set():
                maybe_render(100, "tamamlandı", force=True)
                return
            maybe_render(pct, _stage_for(pct))
            if stop_event.wait(STEP_INTERVAL):
                maybe_render(100, "tamamlandı", force=True)
                return

        maybe_render(95, "sunucudan sonuç bekleniyor", force=True)
        while not stop_event.wait(PROGRESS_INTERVAL):
            maybe_render(95, "sunucudan sonuç bekleniyor", force=True)
        maybe_render(100, "tamamlandı", force=True)
    except Exception:
        LOGGER.exception("Progress animasyonu hatası")


# ══════════════════════════════════════════════════════════════
#  HANDLERS
# ══════════════════════════════════════════════════════════════
def _process_search_query(msg, kind, text):
    """Seçilen servis için tek bir sorguyu çalıştırır.

    Hem buton akışı hem de /telefon, /telegram gibi doğrudan komutlar aynı
    fonksiyonu kullanır; böylece bir komutun sorgusu başka servis akışına
    düşmez.
    """
    uid = msg.from_user.id

    with _state_lock:
        USER_STATE.pop(uid, None)

    if kind not in PROMPTS:
        tg_reply_to(msg, "❌ Bilinmeyen sorgu türü.", reply_markup=search_kb())
        return

    if not can_query(uid):
        tg_reply_to(
            msg,
            "❌ Sorgulamaya hakkın yok.\n"
            + status_line(uid)
            + "\n\nStars ile paket alabilir veya arkadaş davet edebilirsin.",
            reply_markup=stars_kb(),
        )
        return

    if check_spam(uid, f"{kind}:{text[:120]}"):
        spam_warn(msg.chat.id)
        return

    text = (text or "").strip()
    if not text or len(text) > MAX_QUERY_LENGTH:
        tg_reply_to(
            msg,
            f"❌ Sorgu boş olamaz ve en fazla {MAX_QUERY_LENGTH} karakter olabilir.",
            reply_markup=search_kb(),
        )
        return

    if kind == "telegram_id":
        raw_id = text.strip().lower()
        if raw_id.startswith("tg"):
            raw_id = raw_id[2:]
        raw_id = re.sub(r"[^0-9]", "", raw_id)
        if not raw_id:
            tg_reply_to(
                msg,
                "❌ Telegram ID yalnızca rakamlardan oluşmalı. Örnek: <code>tg123456789</code>",
                reply_markup=search_kb(),
            )
            return
        # OkoPanel biçim tablosu, tg önekini Telegram ID'yi telefon
        # numarasından ayıran pratik bir giriş biçimi olarak kullanır.
        api_kind, q = "telegram_id", f"tg{raw_id}"
    elif kind == "vk":
        api_kind = None
        q = text
        if not re.search(r"vk\.(com|ru)", q, re.I):
            q = f"vk.com/id{q}" if q.isdigit() else f"vk.com/{q.lstrip('@')}"
    elif kind == "tiktok":
        api_kind = None
        q = text if "tiktok.com" in text.lower() else f"tiktok.com/@{text.lstrip('@')}"
    elif kind == "instagram":
        api_kind = None
        q = text if "instagram.com" in text.lower() else f"instagram.com/{text.lstrip('@')}"
    elif kind == "ok":
        api_kind = None
        q = text if "ok.ru" in text.lower() else f"ok.ru/{text.lstrip('@')}"
    elif kind == "tag":
        api_kind = None
        q = text
    elif kind == "plate":
        clean = re.sub(r"\s+", "", text)
        if len(clean) >= 11 and re.match(r"^[A-HJ-NPR-Z0-9]+$", clean, re.I):
            api_kind, q = "vin", clean
        else:
            api_kind, q = "plate", text
    elif kind == "telegram":
        if text.isdigit():
            # Telegram butonuna sayı girildiğinde sağlayıcı bunu telefonla
            # karıştırabiliyor. Telegram ID akışı, açık tg öneki kullanır.
            api_kind, q = "telegram_id", f"tg{text}"
        else:
            api_kind, q = "telegram", text
    elif kind == "phone":
        api_kind = "phone"
        # Doküman telefonları ülke koduyla yalnızca rakam olarak örnekliyor;
        # +, boşluk ve parantezleri sağlayıcıya göndermiyoruz.
        q = re.sub(r"[^0-9]", "", text)
        if q.startswith("00"):
            q = q[2:]
    elif kind == "email":
        api_kind = "email"
        q = text.lower()
    else:
        api_kind, q = (kind if kind in {
            "phone", "fio", "email", "vin", "passport", "snils", "inn",
            "vu", "address", "cadastral", "ip",
        } else None), text

    if not q:
        tg_reply_to(
            msg,
            "❌ Bu servis için geçerli bir değer gönder.",
            reply_markup=search_kb(),
        )
        return

    service_title = SERVICE_NAMES.get(kind, "Sorgu")
    init_text = (
        f"🔍 <b>{service_title}</b>\n"
        f"▱▱▱▱▱▱▱▱▱▱▱▱▱▱  <b>0%</b> — başlatılıyor\n"
        f"➤ Запрос: <code>{_esc(q)}</code>"
    )
    loading_msg = tg_send_message(msg.chat.id, init_text)

    stop_evt = threading.Event()
    anim_thread = None
    if loading_msg:
        anim_thread = threading.Thread(
            target=live_loading,
            args=(loading_msg.chat.id, loading_msg.message_id, service_title, q, stop_evt),
            daemon=True,
        )
        anim_thread.start()

    api_future = API_EXECUTOR.submit(api_lookup, q, api_kind)
    try:
        result = api_future.result(timeout=API_TOTAL_TIMEOUT)
    except FutureTimeoutError:
        api_future.cancel()
        LOGGER.warning("API toplam zaman aşımına ulaştı")
        result = {"ok": False, "error": "API yanıt süresi doldu; lütfen daha sonra tekrar deneyin."}
    except Exception:
        LOGGER.exception("API worker hatası")
        result = {"ok": False, "error": "API worker hatası"}
    finally:
        stop_evt.set()
        if anim_thread:
            anim_thread.join(timeout=2)

    if result.get("ok"):
        use_query(uid)

    body = format_result(
        result,
        TITLES.get(kind, "Sonuç"),
        service_label=SERVICE_NAMES.get(kind, TITLES.get(kind, "Sorgu")),
    )
    body += f"\n\n{status_line(uid)}"

    if loading_msg:
        edited = tg_edit_message_text(
            body,
            loading_msg.chat.id,
            loading_msg.message_id,
            reply_markup=search_kb(),
        )
        if edited is None:
            tg_send_message(msg.chat.id, body, reply_markup=search_kb())
    else:
        tg_send_message(msg.chat.id, body, reply_markup=search_kb())

    if loading_msg:
        with _progress_lock:
            _PROGRESS_LAST_TEXT.pop(
                (loading_msg.chat.id, loading_msg.message_id),
                None,
            )


@bot.message_handler(commands=["start", "menu"])
@safe_handler
def cmd_start(msg):
    uid = msg.from_user.id
    uname = msg.from_user.username or ""
    ensure_user(uid, uname)

    if is_blocked(uid):
        return
    if maintenance_guard(msg):
        return

    with _state_lock:
        USER_STATE.pop(uid, None)

    parts = (msg.text or "").split(maxsplit=1)
    if len(parts) > 1:
        arg = parts[1].strip()
        if arg.isdigit():
            ref = int(arg)
            if ref != uid and not is_blocked(ref):
                u = get_user(uid)
                if not int(u.get("ref_by") or 0):
                    set_user(uid, ref_by=ref)
                    ref_u = get_user(ref)
                    set_user(ref, ref_count=int(ref_u.get("ref_count") or 0) + 1)
                    rc = int(get_user(ref).get("ref_count") or 0)
                    if rc > 0 and rc % 2 == 0:
                        add_balance(ref, 1)
                        try:
                            tg_send_message(
                                ref,
                                f"🎁 Davetin için <b>+1 istek</b> kazandın!\n"
                                f"Toplam davet: <b>{rc}</b>",
                            )
                        except Exception:
                            pass

    name = msg.from_user.first_name or "Kullanıcı"
    tg_send_message(
        msg.chat.id,
        f"👋 <b>TeleStalkZERO</b>'a hoş geldin, {_esc(name)}\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"Profesyonel arama botu.\n\n"
        f"{status_line(uid)}\n\n"
        f"Aşağıdan işlem seç:",
        reply_markup=home_kb(uid),
    )


@bot.message_handler(commands=["admin"])
@safe_handler
def cmd_admin(msg):
    if not is_admin(msg.from_user.id):
        return
    tg_send_message(
        msg.chat.id,
        "🛡 <b>Admin Panel</b>\n━━━━━━━━━━━━━━━━━━━━━\nSadece sana özel.",
        reply_markup=admin_kb(),
    )


@bot.message_handler(commands=["status", "profil"])
@safe_handler
def cmd_status(msg):
    uid = msg.from_user.id
    ensure_user(uid, msg.from_user.username or "")
    if is_blocked(uid):
        return
    if maintenance_guard(msg):
        return
    tg_send_message(msg.chat.id, profile_text(uid), reply_markup=profile_kb(uid))


@bot.message_handler(commands=["terms"])
@safe_handler
def cmd_terms(msg):
    if maintenance_guard(msg):
        return
    tg_send_message(
        msg.chat.id,
        "📄 <b>Kullanım ve ödeme koşulları</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        "• 1 sorgu hakkı, 1 başarılı arama içindir.\n"
        "• Günlük hak yalnızca admin panelinden aktif edilirse günde 1 kez verilir.\n"
        "• Paketler Telegram Stars (XTR) ile satılır.\n"
        "• Ödeme yalnızca Telegram'ın başarılı ödeme bildirimi geldikten sonra hesaba tanımlanır.\n"
        "• Dijital sorgu hakları kullanıldığında iade/itiraz için destek hesabına yazın.\n\n"
        f"Destek: {CONTACT_ADMIN}",
        reply_markup=home_kb(msg.from_user.id),
    )


@bot.message_handler(commands=["paysupport"])
@safe_handler
def cmd_pay_support(msg):
    if maintenance_guard(msg):
        return
    tg_send_message(
        msg.chat.id,
        "💬 <b>Ödeme desteği</b>\n"
        "Ödeme veya hak tanımlama sorunu varsa ödeme makbuzunu ve kullanıcı ID'ni gönder:\n"
        f"{CONTACT_ADMIN}",
        reply_markup=home_kb(msg.from_user.id),
    )


@bot.message_handler(commands=["help"])
@safe_handler
def cmd_help(msg):
    if maintenance_guard(msg):
        return
    tg_send_message(msg.chat.id, commands_text(), reply_markup=commands_kb())


@bot.message_handler(commands=["komutlar"])
@safe_handler
def cmd_commands(msg):
    if maintenance_guard(msg):
        return
    tg_send_message(msg.chat.id, commands_text(), reply_markup=commands_kb())


@bot.message_handler(commands=list(SEARCH_COMMANDS))
@safe_handler
def cmd_direct_search(msg):
    """Her arama türünü kendi Telegram komutuyla başlatır."""
    token = (msg.text or "").split(maxsplit=1)[0]
    command = token.split("@", 1)[0].lstrip("/").lower()
    kind = SEARCH_COMMANDS.get(command)
    if not kind:
        return

    uid = msg.from_user.id
    ensure_user(uid, msg.from_user.username or "")
    if is_blocked(uid):
        return
    if maintenance_guard(msg):
        return
    if not can_query(uid):
        tg_reply_to(
            msg,
            "❌ <b>Sorgulamaya hakkın yok!</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━\n"
            f"{status_line(uid)}\n\n"
            "Günlük hakkın veya bakiyen yok. Stars ile paket alabilir ya da arkadaş davet edebilirsin.",
            reply_markup=stars_kb(),
        )
        return

    parts = (msg.text or "").split(maxsplit=1)
    query = parts[1].strip() if len(parts) > 1 else ""
    if query:
        _process_search_query(msg, kind, query)
        return

    with _state_lock:
        USER_STATE[uid] = {"action": kind}
    tg_reply_to(msg, PROMPTS[kind], reply_markup=back_kb("search_menu"))


def register_bot_commands():
    """Telegram'ın komut menüsünde arama türlerini ayrı gösterir."""
    descriptions = {
        "id": "Sayısal ID sorgusu",
        "telegram": "Telegram kullanıcı adı",
        "telegramid": "Telegram ID sorgusu",
        "telefon": "Telefon sorgusu",
        "adsoyad": "Ad soyad sorgusu",
        "email": "Email sorgusu",
        "vin": "VIN sorgusu",
        "plaka": "Plaka sorgusu",
        "passport": "Pasaport sorgusu",
        "snils": "SNILS sorgusu",
        "inn": "INN sorgusu",
        "vu": "Ehliyet sorgusu",
        "adr": "Adres sorgusu",
        "cadastral": "Kadastro sorgusu",
        "ip": "IP veya domain sorgusu",
        "vk": "VKontakte sorgusu",
        "tiktok": "TikTok sorgusu",
        "instagram": "Instagram sorgusu",
        "ok": "OK.ru sorgusu",
        "tag": "Etiket/rehber sorgusu",
    }
    commands = [
        types.BotCommand("start", "Başlangıç menüsü"),
        types.BotCommand("help", "Komutları göster"),
        types.BotCommand("komutlar", "Örnekleri göster"),
        *(types.BotCommand(name, description) for name, description in descriptions.items()),
        types.BotCommand("profil", "Profil ve bakiye"),
        types.BotCommand("terms", "Kullanım koşulları"),
    ]
    try:
        bot.set_my_commands(commands)
    except Exception:
        LOGGER.exception("Telegram komut menüsü güncellenemedi")


def send_star_offer(chat_id, offer_key):
    offer = STAR_OFFERS.get(offer_key)
    if not offer:
        return False
    payload = f"stars:{offer_key}"
    price = types.LabeledPrice(
        label=offer["title"], amount=int(offer["stars"])
    )
    if offer["kind"] == "subscription":
        link = _telegram_call(
            bot.create_invoice_link,
            title=offer["title"],
            description=offer["description"],
            payload=payload,
            provider_token="",
            currency=STAR_CURRENCY,
            prices=[price],
            subscription_period=STAR_SUBSCRIPTION_PERIOD,
        )
        if not link:
            return False
        markup = InlineKeyboardMarkup()
        markup.add(InlineKeyboardButton("💎 Aboneliği Başlat", url=link))
        tg_send_message(
            chat_id,
            f"🔄 <b>{offer['title']}</b>\n"
            f"{offer['description']}\n"
            f"Fiyat: <b>{offer['stars']} ⭐</b>\n\n"
            "Aşağıdaki düğmeden Telegram Stars ile ödeme yap:",
            reply_markup=markup,
        )
        return True

    result = _telegram_call(
        bot.send_invoice,
        chat_id=chat_id,
        title=offer["title"],
        description=offer["description"],
        invoice_payload=payload,
        provider_token="",
        currency=STAR_CURRENCY,
        prices=[price],
        timeout=25,
    )
    return result is not None


@bot.pre_checkout_query_handler(func=lambda query: True)
@safe_handler
def on_pre_checkout(query):
    payload = getattr(query, "invoice_payload", "") or ""
    parsed = star_offer_from_payload(payload)
    currency = getattr(query, "currency", "") or ""
    amount = int(getattr(query, "total_amount", 0) or 0)
    if not parsed:
        tg_answer_pre_checkout(
            query.id, False, "Bu ödeme paketi artık geçerli değil. Lütfen yeni fatura oluşturun."
        )
        return
    _, offer = parsed
    if currency != STAR_CURRENCY or amount != int(offer["stars"]):
        tg_answer_pre_checkout(
            query.id, False, "Ödeme tutarı doğrulanamadı. Lütfen yeni fatura oluşturun."
        )
        return
    # Telegram, bu yanıtı 10 saniye içinde almazsa checkout'u iptal eder.
    tg_answer_pre_checkout(query.id, True)


@bot.message_handler(content_types=["successful_payment"])
@safe_handler
def on_successful_payment(msg):
    uid = msg.from_user.id
    ensure_user(uid, msg.from_user.username or "")
    payment = msg.successful_payment
    payload = getattr(payment, "invoice_payload", "") or ""
    parsed = star_offer_from_payload(payload)
    currency = getattr(payment, "currency", "") or ""
    stars = int(getattr(payment, "total_amount", 0) or 0)
    charge_id = (
        getattr(payment, "telegram_payment_charge_id", "")
        or getattr(payment, "provider_payment_charge_id", "")
    )
    if not parsed or currency != STAR_CURRENCY:
        LOGGER.warning("Geçersiz Stars ödeme bildirimi: uid=%s payload=%s", uid, payload[:80])
        tg_send_message(uid, "⚠️ Ödeme doğrulanamadı. Lütfen /paysupport üzerinden destek al.")
        return
    offer_key, offer = parsed
    if stars != int(offer["stars"]):
        LOGGER.warning("Stars tutarı uyuşmuyor: uid=%s offer=%s amount=%s", uid, offer_key, stars)
        tg_send_message(uid, "⚠️ Ödeme tutarı paketle eşleşmiyor. Lütfen /paysupport üzerinden destek al.")
        return
    if not claim_star_payment(charge_id, uid, payload, offer_key, offer, stars):
        tg_send_message(uid, "ℹ️ Bu ödeme daha önce hesabına işlendi.", reply_markup=home_kb(uid))
        return

    username = msg.from_user.username or "kullanıcı adı yok"
    notify_admins(
        "💳 <b>Yeni Stars satın alımı</b>\n"
        f"👤 ID: <code>{uid}</code>\n"
        f"🔗 Kullanıcı: @{_esc(username)}\n"
        f"📦 Paket: <b>{_esc(offer['title'])}</b>\n"
        f"💎 Tutar: <b>{stars} ⭐</b>"
    )

    if offer["kind"] == "pack":
        new_balance = add_balance(uid, offer["credits"])
        tg_send_message(
            uid,
            "✅ <b>Ödeme başarılı!</b>\n"
            f"+{offer['credits']} sorgu hakkı hesabına eklendi.\n"
            f"💰 Yeni bakiye: <b>{new_balance}</b>",
            reply_markup=home_kb(uid),
        )
        return

    until = grant_premium(uid, offer["days"], offer["day_limit"])
    tg_send_message(
        uid,
        "✅ <b>Abonelik aktif!</b>\n"
        f"Günde <b>{offer['day_limit']}</b> sorgu, {offer['days']} gün boyunca.\n"
        f"Bitiş: <code>{until[:19]}</code>",
        reply_markup=home_kb(uid),
    )


@bot.callback_query_handler(func=lambda c: True)
@safe_handler
def on_callback(call):
    uid = call.from_user.id
    data = call.data or ""
    ensure_user(uid, call.from_user.username or "")
    cid = call.message.chat.id
    mid = call.message.message_id

    def ack(t=None):
        try:
            tg_answer_callback(call.id, t)
        except Exception:
            LOGGER.exception("Callback acknowledgement hatası")

    if is_blocked(uid):
        ack("🚫 Erişimin engellendi")
        return

    if maintenance_enabled() and not is_admin(uid):
        ack("🛠 Bakım modu")
        tg_send_message(cid, maintenance_text())
        return

    if check_spam(uid, f"callback:{data[:120]}"):
        ack("🚫 Çok hızlı! Biraz bekle.")
        return

    ack()

    # ── Ana menü ──
    if data == "home":
        with _state_lock:
            USER_STATE.pop(uid, None)
        try:
            tg_edit_message_text(
                f"👋 <b>TeleStalkZERO</b>\n━━━━━━━━━━━━━━━━━━━━━\n"
                f"{status_line(uid)}\n\nAşağıdan işlem seç:",
                cid, mid, reply_markup=home_kb(uid),
            )
        except Exception:
            tg_send_message(cid, f"👋 <b>TeleStalkZERO</b>\n{status_line(uid)}", reply_markup=home_kb(uid))
        return

    if data == "profile":
        try:
            tg_edit_message_text(
                profile_text(uid), cid, mid, reply_markup=profile_kb(uid),
            )
        except Exception:
            tg_send_message(cid, profile_text(uid), reply_markup=profile_kb(uid))
        return

    if data == "search_menu":
        try:
            tg_edit_message_text(
                "🔍 <b>Arama menüsü</b>\n━━━━━━━━━━━━━━━━━━━━━\n"
                f"{status_line(uid)}\n\nTür seç:",
                cid, mid, reply_markup=search_kb(),
            )
        except Exception:
            tg_send_message(cid, "🔍 Arama menüsü", reply_markup=search_kb())
        return

    if data == "commands":
        try:
            tg_edit_message_text(
                commands_text(), cid, mid, reply_markup=commands_kb()
            )
        except Exception:
            tg_send_message(cid, commands_text(), reply_markup=commands_kb())
        return

    # ── Telegram Stars ile bakiye / abonelik ──
    if data == "get_balance_info":
        text = stars_info_text()
        try:
            tg_edit_message_text(text, cid, mid, reply_markup=stars_kb())
        except Exception:
            tg_send_message(cid, text, reply_markup=stars_kb())
        return

    if data == "referrals":
        try:
            tg_edit_message_text(
                referral_text(uid), cid, mid, reply_markup=referral_kb()
            )
        except Exception:
            tg_send_message(cid, referral_text(uid), reply_markup=referral_kb())
        return

    if data.startswith("buy_"):
        offer_key = data[4:]
        if offer_key not in STAR_OFFERS:
            tg_send_message(cid, "❌ Paket bulunamadı.", reply_markup=stars_kb())
            return
        if not send_star_offer(cid, offer_key):
            tg_send_message(
                cid,
                "❌ Telegram Stars faturası oluşturulamadı. Birkaç saniye sonra tekrar dene.",
                reply_markup=stars_kb(),
            )
        return

    # ── Admin ──
    if data == "admin_panel":
        if not is_admin(uid):
            return
        try:
            tg_edit_message_text(
                "🛡 <b>Admin Panel</b>\n━━━━━━━━━━━━━━━━━━━━━\n"
                f"Günlük hak: <b>{'Açık' if daily_rights_enabled() else 'Kapalı'}</b>\n"
                f"Bakım modu: <b>{'Açık' if maintenance_enabled() else 'Kapalı'}</b>\n\n"
                "Sadece sana özel işlemler:",
                cid, mid, reply_markup=admin_kb(),
            )
        except Exception:
            tg_send_message(cid, "🛡 Admin Panel", reply_markup=admin_kb())
        return

    if data == "adm_daily":
        if not is_admin(uid):
            return
        enabled = not daily_rights_enabled()
        set_setting("daily_rights_enabled", "1" if enabled else "0")
        tg_edit_message_text(
            "🛡 <b>Admin Panel</b>\n━━━━━━━━━━━━━━━━━━━━━\n"
            f"Günlük hak <b>{'aktif edildi' if enabled else 'kapatıldı'}</b>.",
            cid,
            mid,
            reply_markup=admin_kb(),
        )
        return

    if data == "adm_maintenance":
        if not is_admin(uid):
            return
        enabled = not maintenance_enabled()
        set_setting("maintenance_mode", "1" if enabled else "0")
        tg_edit_message_text(
            "🛡 <b>Admin Panel</b>\n━━━━━━━━━━━━━━━━━━━━━\n"
            f"Bakım modu <b>{'aktif edildi' if enabled else 'kapatıldı'}</b>.\n"
            "Bakım açıkken yalnızca admin komutları çalışır.",
            cid,
            mid,
            reply_markup=admin_kb(),
        )
        return

    if data == "adm_bal":
        if not is_admin(uid):
            return
        with _state_lock:
            USER_STATE[uid] = {"action": "adm_bal"}
        tg_send_message(
            cid,
            "💰 <b>Bakiye ver</b>\n"
            "Format: <code>user_id miktar</code>\n"
            "Örnek: <code>123456789 20</code>\n\n"
            "<i>iptal yazarak çık</i>",
            reply_markup=back_kb("admin_panel"),
        )
        return

    if data == "adm_prem":
        if not is_admin(uid):
            return
        with _state_lock:
            USER_STATE[uid] = {"action": "adm_prem"}
        tg_send_message(
            cid,
            "📅 <b>Üyelik ver</b>\n"
            "Format: <code>user_id gün günlük_limit</code>\n\n"
            "• günlük_limit = o kişinin günde max istek hakkı\n"
            "• 0 yazarsan süre boyunca sınırsız\n\n"
            "Örnekler:\n"
            "<code>123456789 1 10</code> → 1 gün, günde 10 istek\n"
            "<code>123456789 7 20</code> → 7 gün, günde 20 istek\n"
            "<code>123456789 30 0</code> → 30 gün, sınırsız\n\n"
            "<i>iptal yazarak çık</i>",
            reply_markup=back_kb("admin_panel"),
        )
        return

    if data == "adm_ban":
        if not is_admin(uid):
            return
        with _state_lock:
            USER_STATE[uid] = {"action": "adm_ban"}
        tg_send_message(
            cid,
            "🚫 <b>Kullanıcı banla / aç</b>\n"
            "Banlamak için sadece ID, banı kaldırmak için <code>ID aç</code> gönder.\n\n"
            "Örnek: <code>123456789</code> veya <code>123456789 aç</code>",
            reply_markup=back_kb("admin_panel"),
        )
        return

    if data == "adm_buyers":
        if not is_admin(uid):
            return
        tg_send_message(cid, paid_users_text(), reply_markup=back_kb("admin_panel"))
        return

    if data == "adm_spam":
        if not is_admin(uid):
            return
        tg_send_message(cid, spam_logs_text(), reply_markup=back_kb("admin_panel"))
        return

    if data == "adm_info":
        if not is_admin(uid):
            return
        with _state_lock:
            USER_STATE[uid] = {"action": "adm_info"}
        tg_send_message(
            cid,
            "📊 Kullanıcı ID gönder:\n<code>123456789</code>\n\n<i>iptal</i>",
            reply_markup=back_kb("admin_panel"),
        )
        return

    # ── Sorgu türleri ──
    if data.startswith("q_"):
        kind = data[2:]
        if kind not in PROMPTS:
            tg_send_message(cid, "❌ Bilinmeyen tür.")
            return
        if not can_query(uid):
            tg_send_message(
                cid,
                "❌ <b>Sorgulamaya hakkın yok!</b>\n"
                "━━━━━━━━━━━━━━━━━━━━━\n"
                f"{status_line(uid)}\n\n"
                "Günlük hakkın veya bakiyen yok. Stars ile paket alabilir ya da arkadaş davet edebilirsin.",
                reply_markup=stars_kb(),
            )
            return
        with _state_lock:
            USER_STATE[uid] = {"action": kind}
        tg_send_message(cid, PROMPTS[kind], reply_markup=back_kb("search_menu"))
        return

    if data == "noop":
        return


@bot.message_handler(func=lambda m: True, content_types=["text"])
@safe_handler
def on_text(msg):
    uid = msg.from_user.id
    text = (msg.text or "").strip()
    ensure_user(uid, msg.from_user.username or "")

    if is_blocked(uid):
        return
    if maintenance_guard(msg):
        return

    with _state_lock:
        st = dict(USER_STATE.get(uid) or {})

    if not st.get("action"):
        tg_reply_to(msg, "Menüden seçim yap.\n/start", reply_markup=home_kb(uid))
        return

    low = text.lower()
    if low in ("iptal", "cancel", "/cancel", "çık", "cik", "geri"):
        with _state_lock:
            USER_STATE.pop(uid, None)
        tg_reply_to(msg, "❌ İptal edildi.", reply_markup=home_kb(uid))
        return

    action = st.get("action")

    # ── Admin işlemleri ──
    if action == "adm_bal" and is_admin(uid):
        with _state_lock:
            USER_STATE.pop(uid, None)
        parts = text.split()
        if len(parts) < 2 or not parts[0].isdigit():
            tg_reply_to(msg, "❌ Format: <code>id miktar</code>", reply_markup=admin_kb())
            return
        tid, amt = int(parts[0]), int(parts[1])
        new_bal = add_balance(tid, amt)
        tg_reply_to(
            msg,
            f"✅ <code>{tid}</code> bakiyesine <b>+{amt}</b>\nYeni bakiye: <b>{new_bal}</b>",
            reply_markup=admin_kb(),
        )
        try:
            tg_send_message(tid, f"💰 Hesabına <b>+{amt}</b> istek eklendi.\nBakiye: <b>{new_bal}</b>")
        except Exception:
            pass
        return

    if action == "adm_ban" and is_admin(uid):
        with _state_lock:
            USER_STATE.pop(uid, None)
        parts = text.split()
        if not parts or not parts[0].isdigit():
            tg_reply_to(
                msg,
                "❌ Format: <code>user_id</code> veya <code>user_id aç</code>",
                reply_markup=admin_kb(),
            )
            return
        target = int(parts[0])
        if target in ADMIN_IDS:
            tg_reply_to(msg, "❌ Admin hesabı banlanamaz.", reply_markup=admin_kb())
            return
        should_unban = len(parts) > 1 and parts[1].lower() in {"aç", "ac", "unban", "open"}
        set_blocked(target, not should_unban)
        if should_unban:
            tg_reply_to(
                msg,
                f"✅ <code>{target}</code> kullanıcısının banı kaldırıldı.",
                reply_markup=admin_kb(),
            )
        else:
            tg_reply_to(
                msg,
                f"🚫 <code>{target}</code> kullanıcısı banlandı.",
                reply_markup=admin_kb(),
            )
            try:
                tg_send_message(target, "🚫 Hesabın bot yöneticisi tarafından engellendi.")
            except Exception:
                pass
        return

    if action == "adm_prem" and is_admin(uid):
        with _state_lock:
            USER_STATE.pop(uid, None)
        parts = text.split()
        if len(parts) < 3 or not parts[0].isdigit():
            tg_reply_to(
                msg,
                "❌ Format: <code>id gün limit</code>\nÖrnek: <code>123 1 10</code>",
                reply_markup=admin_kb(),
            )
            return
        tid, days, lim = int(parts[0]), int(parts[1]), int(parts[2])
        until = grant_premium(tid, days, lim)
        lim_txt = "sınırsız" if lim <= 0 else f"günde {lim} istek"
        tg_reply_to(
            msg,
            f"✅ Üyelik verildi\n"
            f"👤 <code>{tid}</code>\n"
            f"📅 {days} gün | {lim_txt}\n"
            f"Bitiş: <b>{until[:19]}</b>",
            reply_markup=admin_kb(),
        )
        try:
            tg_send_message(
                tid,
                f"💎 <b>Üyelik aktif!</b>\n"
                f"Süre: <b>{days} gün</b>\n"
                f"Günlük limit: <b>{lim_txt}</b>\n"
                f"Bitiş: <code>{until[:19]}</code>",
            )
        except Exception:
            pass
        return

    if action == "adm_info" and is_admin(uid):
        with _state_lock:
            USER_STATE.pop(uid, None)
        if not text.isdigit():
            tg_reply_to(msg, "❌ Sadece ID gönder.", reply_markup=admin_kb())
            return
        tid = int(text)
        ensure_user(tid)
        tg_reply_to(msg, profile_text(tid), reply_markup=admin_kb())
        return

    # ── Arama ──
    _process_search_query(msg, action, text)
    return


def main():
    init_db()
    register_bot_commands()
    LOGGER.info(
        "TeleStalkZERO aktif | admin_count=%s api_interval=%.2fs api_concurrency=%s",
        len(ADMIN_IDS), API_MIN_INTERVAL, API_MAX_CONCURRENT,
    )
    poll_delay = 1.0
    try:
        while True:
            try:
                bot.infinity_polling(
                    timeout=25,
                    long_polling_timeout=30,
                    skip_pending=True,
                )
                poll_delay = 1.0
            except KeyboardInterrupt:
                LOGGER.info("Kapatma isteği alındı")
                break
            except Exception as exc:
                detail = _telegram_exception_detail(exc)
                error_code = getattr(exc, "error_code", None)
                if error_code is None:
                    error_code = getattr(exc, "status_code", None)
                if error_code == 401:
                    LOGGER.critical(
                        "Telegram BOT_TOKEN reddedildi (401); Railway BOT_TOKEN değişkenini kontrol edin: %s",
                        detail,
                    )
                    raise
                LOGGER.warning(
                    "Telegram polling hatası: %s; %.1fs sonra yeniden denenecek",
                    detail, poll_delay,
                )
                time.sleep(poll_delay + random.uniform(0, 0.5))
                poll_delay = min(60.0, poll_delay * 2)
    finally:
        API_EXECUTOR.shutdown(wait=False)
        API_SESSION.close()


if __name__ == "__main__":
    main()
