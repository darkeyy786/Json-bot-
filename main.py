#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
  AYUSH SHOP BOT (Manual Payment Edition)
  - Compatible with: Pydroid 3 (Android), Termux, Linux, Windows, macOS
  - Dependencies: requests, qrcode, pillow
    Install: pip install requests qrcode pillow
  - Features:
    * Manual UPI Payment System (Admin-fixed QR Image & UPI ID)
    * User pays -> taps "I've Done" -> submits UTR (or Payment Screenshot)
    * Instant Admin Alert with Approve / Reject Buttons + Pending Queue
    * Atomic Balance Credit, Referral Commission & User Notifications
    * Exact Main Menu: GET JSONS / GET JSON IN BULK / Deposit / My Orders /
      Refer & Earn / My Balance / Support
    * Redeem Code System (Instant Wallet Balance Credit)
    * Atomic One-Time Stock System (FIFO DB removal - zero duplicates)
    * Bulk Purchase System (Admin-configurable Min Qty, Price & Source)
    * Force Join Channels + Transaction Log Channel + New User Alerts
    * Clean Summary Statistics, Broadcast, User Management & DB Backup
=============================================================================
"""

import os
import re
import sys
import io
import time
import json
import uuid
import html
import sqlite3
import logging
import threading
import traceback
from datetime import datetime, timedelta
from urllib.parse import quote
from typing import Any, Dict, List, Optional, Tuple

try:
    import requests
except ImportError:
    print("[ERROR] 'requests' library missing! Run: pip install requests qrcode pillow")
    sys.exit(1)

try:
    import qrcode
    from PIL import Image, ImageDraw, ImageFont
    HAS_QR_PIL = True
except ImportError:
    try:
        import qrcode
        HAS_QR_PIL = False
    except ImportError:
        qrcode = None
        HAS_QR_PIL = False

# =============================================================================
# 1. CONFIGURATION
# =============================================================================
BOT_TOKEN = "9218194913:AAEKihCqqDYzdU40sfWBY2Fpl3nNNAJnA2M"
OWNER_ID = "8273971897","8397277454"
DEFAULT_STORE_NAME = "AYUSH SHOP BOT"
DEFAULT_UPI_ID = "pt683983@okaxis"  # Admin sets/fixes UPI ID from Admin Panel

# Database & Logging
BASE_DIR = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
DB_PATH = os.path.join(BASE_DIR, "ayush_shop.db")
LOG_PATH = os.path.join(BASE_DIR, "ayush_shop.log")

# Timing Settings
POLL_TIMEOUT = 25
ORDER_EXPIRE_MINUTES = 30

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOG_PATH, encoding="utf-8"),
    ],
)
logger = logging.getLogger("AyushShopBot")


# =============================================================================
# 2. TELEGRAM BOT API CLIENT (OFFICIAL COLORED BUTTONS)
# =============================================================================
def btn(
    text: str,
    callback_data: Optional[str] = None,
    url: Optional[str] = None,
    style: Optional[str] = None,
    copy_text: Optional[str] = None,
) -> Dict[str, Any]:
    b: Dict[str, Any] = {"text": text}
    if style in ("primary", "success", "danger"):
        b["style"] = style
    if callback_data is not None:
        b["callback_data"] = callback_data[:64]
    elif url is not None:
        b["url"] = url
    elif copy_text is not None:
        b["copy_text"] = {"text": copy_text}
    return b


def kb(rows: List[List[Dict[str, Any]]]) -> Dict[str, Any]:
    return {"inline_keyboard": rows}


class TelegramClient:
    def __init__(self, token: str):
        self.token = token
        self.base_url = f"https://api.telegram.org/bot{token}"
        self.session = requests.Session()
        self.bot_username = ""

    def call(
        self,
        method: str,
        payload: Optional[Dict[str, Any]] = None,
        files: Optional[Dict[str, Any]] = None,
        timeout: int = 35,
    ) -> Dict[str, Any]:
        url = f"{self.base_url}/{method}"
        try:
            if files:
                data = {}
                for k, v in (payload or {}).items():
                    if isinstance(v, (dict, list)):
                        data[k] = json.dumps(v)
                    elif v is not None:
                        data[k] = str(v)
                resp = self.session.post(url, data=data, files=files, timeout=timeout)
            else:
                resp = self.session.post(url, json=payload or {}, timeout=timeout)
            result = resp.json()
            if not result.get("ok"):
                err_desc = result.get("description", "Unknown Telegram API error")
                if "style" in err_desc.lower() and payload and "reply_markup" in payload:
                    cleaned = self._strip_styles(payload)
                    resp2 = self.session.post(url, json=cleaned, timeout=timeout)
                    return resp2.json()
                logger.warning(f"TG API [{method}] error: {err_desc}")
            return result
        except requests.exceptions.Timeout:
            return {"ok": False, "description": "Request timeout"}
        except Exception as e:
            logger.error(f"TG API [{method}] exception: {e}")
            return {"ok": False, "description": str(e)}

    @staticmethod
    def _strip_styles(payload: Dict[str, Any]) -> Dict[str, Any]:
        p = json.loads(json.dumps(payload))
        rm = p.get("reply_markup")
        if isinstance(rm, dict) and "inline_keyboard" in rm:
            for row in rm["inline_keyboard"]:
                for b in row:
                    b.pop("style", None)
        return p

    def get_me(self) -> Dict[str, Any]:
        res = self.call("getMe")
        if res.get("ok"):
            self.bot_username = res["result"].get("username", "")
        return res

    def get_updates(self, offset: int = 0, timeout: int = POLL_TIMEOUT) -> List[Dict[str, Any]]:
        res = self.call(
            "getUpdates",
            {"offset": offset, "timeout": timeout, "allowed_updates": ["message", "callback_query"]},
            timeout=timeout + 10,
        )
        return res.get("result", []) if res.get("ok") else []

    def send_message(
        self,
        chat_id: Any,
        text: str,
        reply_markup: Optional[Dict[str, Any]] = None,
        parse_mode: str = "HTML",
        disable_web_page_preview: bool = True,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": parse_mode,
            "disable_web_page_preview": disable_web_page_preview,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        return self.call("sendMessage", payload)

    def send_photo_bytes(
        self,
        chat_id: int,
        photo_bytes: bytes,
        caption: str = "",
        reply_markup: Optional[Dict[str, Any]] = None,
        parse_mode: str = "HTML",
        filename: str = "upi_qr.png",
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "chat_id": chat_id,
            "caption": caption,
            "parse_mode": parse_mode,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        files = {"photo": (filename, io.BytesIO(photo_bytes), "image/png")}
        return self.call("sendPhoto", payload, files=files)

    def send_photo_id(
        self,
        chat_id: int,
        photo_file_id: str,
        caption: str = "",
        reply_markup: Optional[Dict[str, Any]] = None,
        parse_mode: str = "HTML",
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "chat_id": chat_id,
            "photo": photo_file_id,
            "caption": caption,
            "parse_mode": parse_mode,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        return self.call("sendPhoto", payload)

    def edit_message_text(
        self,
        chat_id: int,
        message_id: int,
        text: str,
        reply_markup: Optional[Dict[str, Any]] = None,
        parse_mode: str = "HTML",
        disable_web_page_preview: bool = True,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
            "parse_mode": parse_mode,
            "disable_web_page_preview": disable_web_page_preview,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        return self.call("editMessageText", payload)

    def edit_message_caption(
        self,
        chat_id: int,
        message_id: int,
        caption: str,
        reply_markup: Optional[Dict[str, Any]] = None,
        parse_mode: str = "HTML",
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": message_id,
            "caption": caption,
            "parse_mode": parse_mode,
        }
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        return self.call("editMessageCaption", payload)

    def send_document(
        self,
        chat_id: int,
        file_bytes: bytes,
        filename: str,
        caption: str = "",
        parse_mode: str = "HTML",
    ) -> Dict[str, Any]:
        payload = {"chat_id": chat_id, "caption": caption, "parse_mode": parse_mode}
        files = {"document": (filename, io.BytesIO(file_bytes), "application/octet-stream")}
        return self.call("sendDocument", payload, files=files)

    def delete_message(self, chat_id: int, message_id: int) -> Dict[str, Any]:
        return self.call("deleteMessage", {"chat_id": chat_id, "message_id": message_id})

    def answer_callback_query(
        self, callback_query_id: str, text: str = "", show_alert: bool = False
    ) -> Dict[str, Any]:
        return self.call(
            "answerCallbackQuery",
            {"callback_query_id": callback_query_id, "text": text[:200], "show_alert": show_alert},
        )

    def get_chat_member(self, chat_id: str, user_id: int) -> Dict[str, Any]:
        return self.call("getChatMember", {"chat_id": chat_id, "user_id": user_id})

    def get_file_bytes(self, file_id: str) -> Optional[bytes]:
        res = self.call("getFile", {"file_id": file_id})
        if not res.get("ok"):
            return None
        file_path = res["result"].get("file_path")
        if not file_path:
            return None
        dl_url = f"https://api.telegram.org/file/bot{self.token}/{file_path}"
        try:
            r = self.session.get(dl_url, timeout=30)
            if r.status_code == 200:
                return r.content
        except Exception as e:
            logger.error(f"File download error: {e}")
        return None


# =============================================================================
# 3. DATABASE LAYER (THREAD-SAFE SQLITE)
# =============================================================================
class Database:
    def __init__(self, db_path: str):
        self.db_path = db_path
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(db_path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL;")
            self.conn.execute("PRAGMA foreign_keys=ON;")
            self._init_tables()

    def _init_tables(self) -> None:
        cur = self.conn.cursor()
        cur.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT DEFAULT '',
                full_name TEXT DEFAULT '',
                balance REAL DEFAULT 0.0,
                total_deposited REAL DEFAULT 0.0,
                total_spent REAL DEFAULT 0.0,
                referred_by INTEGER DEFAULT NULL,
                referral_earnings REAL DEFAULT 0.0,
                referral_count INTEGER DEFAULT 0,
                is_banned INTEGER DEFAULT 0,
                is_admin INTEGER DEFAULT 0,
                joined_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                emoji TEXT DEFAULT '📦',
                description TEXT DEFAULT '',
                price REAL NOT NULL,
                is_active INTEGER DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS stock_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER NOT NULL,
                content TEXT NOT NULL,
                added_at TEXT NOT NULL,
                FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_code TEXT UNIQUE NOT NULL,
                user_id INTEGER NOT NULL,
                product_id INTEGER NOT NULL,
                product_name TEXT NOT NULL,
                price_paid REAL NOT NULL,
                delivered_content TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS deposits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id TEXT UNIQUE NOT NULL,
                user_id INTEGER NOT NULL,
                amount REAL NOT NULL,
                status TEXT DEFAULT 'PENDING',
                utr TEXT DEFAULT '',
                proof_file_id TEXT DEFAULT '',
                chat_id INTEGER DEFAULT NULL,
                message_id INTEGER DEFAULT NULL,
                created_at TEXT NOT NULL,
                paid_at TEXT DEFAULT NULL,
                reviewed_by INTEGER DEFAULT NULL
            );

            CREATE TABLE IF NOT EXISTS redeem_codes (
                code TEXT PRIMARY KEY,
                amount REAL NOT NULL,
                max_uses INTEGER DEFAULT 1,
                used_count INTEGER DEFAULT 0,
                is_active INTEGER DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS redeem_claims (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL,
                user_id INTEGER NOT NULL,
                claimed_at TEXT NOT NULL,
                UNIQUE(code, user_id)
            );

            CREATE TABLE IF NOT EXISTS force_channels (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id TEXT UNIQUE NOT NULL,
                title TEXT NOT NULL,
                invite_link TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS user_states (
                user_id INTEGER PRIMARY KEY,
                state TEXT NOT NULL,
                data TEXT DEFAULT '{}'
            );
            """
        )

        # Safe migrations for existing DBs
        existing_user_cols = {r["name"] for r in cur.execute("PRAGMA table_info(users)").fetchall()}
        for col, ddl in [
            ("referred_by", "ALTER TABLE users ADD COLUMN referred_by INTEGER DEFAULT NULL"),
            ("referral_earnings", "ALTER TABLE users ADD COLUMN referral_earnings REAL DEFAULT 0.0"),
            ("referral_count", "ALTER TABLE users ADD COLUMN referral_count INTEGER DEFAULT 0"),
        ]:
            if col not in existing_user_cols:
                cur.execute(ddl)

        existing_dep_cols = {r["name"] for r in cur.execute("PRAGMA table_info(deposits)").fetchall()}
        for col, ddl in [
            ("proof_file_id", "ALTER TABLE deposits ADD COLUMN proof_file_id TEXT DEFAULT ''"),
            ("reviewed_by", "ALTER TABLE deposits ADD COLUMN reviewed_by INTEGER DEFAULT NULL"),
        ]:
            if col not in existing_dep_cols:
                cur.execute(ddl)

        defaults = {
            "store_name": DEFAULT_STORE_NAME,
            "upi_id": DEFAULT_UPI_ID,
            "qr_image": "",
            "welcome_image": "",
            "welcome_text": (
                "💎 <b>ᴡᴇʟᴄᴏᴍᴇ ᴛᴏ {store_name}</b>\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                "👋 <i>Hello, {name}</i> ✨\n\n"
                "<blockquote>"
                "💳 <b>ᴘᴀʏᴍᴇɴᴛ:</b> Manual UPI QR + Fast Admin Approval\n"
                "⚡ <b>ᴅᴇʟɪᴠᴇʀʏ:</b> Ultra-Fast 1-Click Delivery\n"
                "🛡️ <b>ꜱᴛᴏᴄᴋ:</b> 100% Fresh One-Time Accounts"
                "</blockquote>\n"
                "👇 <b>Choose an option below to begin:</b>"
            ),
            "support_url": "https://t.me/",
            "min_deposit": "10",
            "referral_percent": "5",
            "bulk_min_qty": "5",
            "bulk_price": "5.0",
            "bulk_product_id": "0",
            "log_channel_id": "",
            "force_join_enabled": "0",
            "maintenance_mode": "0",
        }
        for k, v in defaults.items():
            cur.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))

    def get_setting(self, key: str, default: str = "") -> str:
        with self.lock:
            row = self.conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.lock:
            self.conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, str(value)),
            )

    # --- Users ---
    def ensure_user(
        self, user_id: int, username: str = "", full_name: str = "", referred_by: Optional[int] = None
    ) -> Tuple[sqlite3.Row, bool]:
        now = datetime.now().isoformat(timespec="seconds")
        with self.lock:
            row = self.conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
            if row:
                self.conn.execute(
                    "UPDATE users SET username = ?, full_name = ? WHERE user_id = ?",
                    (username or "", full_name or "", user_id),
                )
                return self.conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone(), False

            valid_ref = None
            if referred_by and referred_by != user_id:
                ref_row = self.conn.execute("SELECT user_id FROM users WHERE user_id = ?", (referred_by,)).fetchone()
                if ref_row:
                    valid_ref = referred_by
                    self.conn.execute(
                        "UPDATE users SET referral_count = referral_count + 1 WHERE user_id = ?",
                        (valid_ref,),
                    )

            is_admin = 1 if user_id == OWNER_ID else 0
            self.conn.execute(
                "INSERT INTO users (user_id, username, full_name, referred_by, is_admin, joined_at) VALUES (?, ?, ?, ?, ?, ?)",
                (user_id, username or "", full_name or "", valid_ref, is_admin, now),
            )
            return self.conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone(), True

    def get_user(self, user_id: int) -> Optional[sqlite3.Row]:
        with self.lock:
            return self.conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()

    def is_admin(self, user_id: int) -> bool:
        if user_id == OWNER_ID:
            return True
        u = self.get_user(user_id)
        return bool(u and u["is_admin"])

    def update_balance(self, user_id: int, delta: float) -> float:
        with self.lock:
            self.conn.execute(
                "UPDATE users SET balance = MAX(0, ROUND(balance + ?, 2)) WHERE user_id = ?",
                (delta, user_id),
            )
            row = self.conn.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,)).fetchone()
            return float(row["balance"]) if row else 0.0

    def set_ban(self, user_id: int, banned: bool) -> None:
        with self.lock:
            self.conn.execute("UPDATE users SET is_banned = ? WHERE user_id = ?", (1 if banned else 0, user_id))

    def get_all_user_ids(self) -> List[int]:
        with self.lock:
            rows = self.conn.execute("SELECT user_id FROM users WHERE is_banned = 0").fetchall()
            return [r["user_id"] for r in rows]

    # --- FSM State ---
    def set_state(self, user_id: int, state: str, data: Optional[Dict[str, Any]] = None) -> None:
        with self.lock:
            self.conn.execute(
                "INSERT INTO user_states (user_id, state, data) VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET state=excluded.state, data=excluded.data",
                (user_id, state, json.dumps(data or {})),
            )

    def get_state(self, user_id: int) -> Tuple[Optional[str], Dict[str, Any]]:
        with self.lock:
            row = self.conn.execute("SELECT state, data FROM user_states WHERE user_id = ?", (user_id,)).fetchone()
            if not row:
                return None, {}
            try:
                return row["state"], json.loads(row["data"] or "{}")
            except Exception:
                return row["state"], {}

    def clear_state(self, user_id: int) -> None:
        with self.lock:
            self.conn.execute("DELETE FROM user_states WHERE user_id = ?", (user_id,))

    # --- Products & Atomic One-Time Stock ---
    def add_product(self, name: str, price: float, emoji: str = "📦", description: str = "") -> int:
        now = datetime.now().isoformat(timespec="seconds")
        with self.lock:
            cur = self.conn.execute(
                "INSERT INTO products (name, emoji, description, price, created_at) VALUES (?, ?, ?, ?, ?)",
                (name.strip(), emoji.strip() or "📦", description.strip(), round(price, 2), now),
            )
            return int(cur.lastrowid)

    def get_products(self, active_only: bool = True) -> List[sqlite3.Row]:
        with self.lock:
            q = """
                SELECT p.*, COUNT(s.id) AS stock_count
                FROM products p
                LEFT JOIN stock_items s ON p.id = s.product_id
            """
            if active_only:
                q += " WHERE p.is_active = 1"
            q += " GROUP BY p.id ORDER BY p.id ASC"
            return self.conn.execute(q).fetchall()

    def get_product(self, product_id: int) -> Optional[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(
                """
                SELECT p.*, COUNT(s.id) AS stock_count
                FROM products p
                LEFT JOIN stock_items s ON p.id = s.product_id
                WHERE p.id = ?
                GROUP BY p.id
                """,
                (product_id,),
            ).fetchone()

    def update_product_price(self, product_id: int, new_price: float) -> None:
        with self.lock:
            self.conn.execute("UPDATE products SET price = ? WHERE id = ?", (round(new_price, 2), product_id))

    def delete_product(self, product_id: int) -> None:
        with self.lock:
            self.conn.execute("DELETE FROM products WHERE id = ?", (product_id,))

    def append_stock_queue(self, user_id: int, product_id: int, items: List[str]) -> Tuple[int, int, int]:
        with self.lock:
            row = self.conn.execute("SELECT state, data FROM user_states WHERE user_id = ?", (user_id,)).fetchone()
            data = json.loads(row["data"] or "{}") if row else {}
            queue: List[str] = list(data.get("pending_stock", []))
            existing_db = {
                r["content"]
                for r in self.conn.execute("SELECT content FROM stock_items WHERE product_id = ?", (product_id,)).fetchall()
            }
            seen = set(queue) | existing_db
            added_now = 0
            skipped_now = 0
            for raw in items:
                val = raw.strip()
                if not val:
                    continue
                if val in seen:
                    skipped_now += 1
                    continue
                seen.add(val)
                queue.append(val)
                added_now += 1
            data["product_id"] = product_id
            data["pending_stock"] = queue
            self.conn.execute(
                "INSERT INTO user_states (user_id, state, data) VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET state=excluded.state, data=excluded.data",
                (user_id, "ADM_STOCK_QUEUE", json.dumps(data)),
            )
            return added_now, skipped_now, len(queue)

    def add_stock_bulk(self, product_id: int, items: List[str]) -> Tuple[int, int]:
        now = datetime.now().isoformat(timespec="seconds")
        added = 0
        skipped = 0
        with self.lock:
            existing = {
                r["content"]
                for r in self.conn.execute("SELECT content FROM stock_items WHERE product_id = ?", (product_id,)).fetchall()
            }
            seen = set(existing)
            for raw in items:
                val = raw.strip()
                if not val:
                    continue
                if val in seen:
                    skipped += 1
                    continue
                seen.add(val)
                self.conn.execute(
                    "INSERT INTO stock_items (product_id, content, added_at) VALUES (?, ?, ?)",
                    (product_id, val, now),
                )
                added += 1
        return added, skipped

    def clear_product_stock(self, product_id: int) -> int:
        with self.lock:
            cur = self.conn.execute("DELETE FROM stock_items WHERE product_id = ?", (product_id,))
            return cur.rowcount

    def atomic_purchase(self, user_id: int, product_id: int) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        now = datetime.now().isoformat(timespec="seconds")
        with self.lock:
            try:
                self.conn.execute("BEGIN IMMEDIATE")
                user = self.conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
                if not user:
                    self.conn.execute("ROLLBACK")
                    return False, "User not found.", None
                if user["is_banned"]:
                    self.conn.execute("ROLLBACK")
                    return False, "Your account is banned.", None

                prod = self.conn.execute("SELECT * FROM products WHERE id = ? AND is_active = 1", (product_id,)).fetchone()
                if not prod:
                    self.conn.execute("ROLLBACK")
                    return False, "Product not found or unavailable.", None

                stock = self.conn.execute(
                    "SELECT id, content FROM stock_items WHERE product_id = ? ORDER BY id ASC LIMIT 1",
                    (product_id,),
                ).fetchone()
                if not stock:
                    self.conn.execute("ROLLBACK")
                    return False, "Sorry, this product is currently Out of Stock!", None

                price = float(prod["price"])
                if float(user["balance"]) < price:
                    self.conn.execute("ROLLBACK")
                    needed = round(price - float(user["balance"]), 2)
                    return False, f"Insufficient balance! Need ₹{needed:.2f} more.", None

                del_cur = self.conn.execute("DELETE FROM stock_items WHERE id = ?", (stock["id"],))
                if del_cur.rowcount != 1:
                    self.conn.execute("ROLLBACK")
                    return False, "Stock item already claimed, please retry.", None

                new_balance = round(float(user["balance"]) - price, 2)
                self.conn.execute(
                    "UPDATE users SET balance = ?, total_spent = ROUND(total_spent + ?, 2) WHERE user_id = ?",
                    (new_balance, price, user_id),
                )

                order_code = f"PUR_{user_id}_{int(time.time())}_{uuid.uuid4().hex[:4].upper()}"
                self.conn.execute(
                    "INSERT INTO orders (order_code, user_id, product_id, product_name, price_paid, delivered_content, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (order_code, user_id, product_id, prod["name"], price, stock["content"], now),
                )

                rem_row = self.conn.execute(
                    "SELECT COUNT(*) AS cnt FROM stock_items WHERE product_id = ?", (product_id,)
                ).fetchone()
                remaining_stock = int(rem_row["cnt"]) if rem_row else 0

                self.conn.execute("COMMIT")
                return True, "Purchase successful!", {
                    "order_code": order_code,
                    "product_name": prod["name"],
                    "emoji": prod["emoji"],
                    "price_paid": price,
                    "new_balance": new_balance,
                    "content": stock["content"],
                    "remaining_stock": remaining_stock,
                    "qty": 1,
                }
            except Exception as e:
                try:
                    self.conn.execute("ROLLBACK")
                except Exception:
                    pass
                logger.error(f"atomic_purchase error: {e}")
                return False, f"Transaction error: {e}", None

    # --- Buy in Bulk ---
    def get_bulk_available_stock(self) -> int:
        bulk_pid = int(self.get_setting("bulk_product_id", "0") or 0)
        with self.lock:
            if bulk_pid > 0:
                row = self.conn.execute("SELECT COUNT(*) FROM stock_items WHERE product_id = ?", (bulk_pid,)).fetchone()
            else:
                row = self.conn.execute(
                    "SELECT COUNT(*) FROM stock_items s JOIN products p ON s.product_id = p.id WHERE p.is_active = 1"
                ).fetchone()
            return int(row[0]) if row else 0

    def atomic_bulk_purchase(self, user_id: int, qty: int) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        now = datetime.now().isoformat(timespec="seconds")
        min_qty = int(float(self.get_setting("bulk_min_qty", "5")))
        unit_price = float(self.get_setting("bulk_price", "5.0"))
        bulk_pid = int(self.get_setting("bulk_product_id", "0") or 0)

        if qty < min_qty:
            return False, f"Minimum bulk quantity is {min_qty}.", None

        total_cost = round(qty * unit_price, 2)
        with self.lock:
            try:
                self.conn.execute("BEGIN IMMEDIATE")
                user = self.conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
                if not user:
                    self.conn.execute("ROLLBACK")
                    return False, "User not found.", None
                if user["is_banned"]:
                    self.conn.execute("ROLLBACK")
                    return False, "Your account is banned.", None

                if bulk_pid > 0:
                    stocks = self.conn.execute(
                        "SELECT id, product_id, content FROM stock_items WHERE product_id = ? ORDER BY id ASC LIMIT ?",
                        (bulk_pid, qty),
                    ).fetchall()
                else:
                    stocks = self.conn.execute(
                        """
                        SELECT s.id, s.product_id, s.content
                        FROM stock_items s
                        JOIN products p ON s.product_id = p.id
                        WHERE p.is_active = 1
                        ORDER BY s.id ASC LIMIT ?
                        """,
                        (qty,),
                    ).fetchall()

                if len(stocks) < qty:
                    self.conn.execute("ROLLBACK")
                    return False, f"Insufficient stock! Only {len(stocks)} item(s) available right now.", None

                if float(user["balance"]) < total_cost:
                    self.conn.execute("ROLLBACK")
                    needed = round(total_cost - float(user["balance"]), 2)
                    return False, f"Insufficient balance! Total: ₹{total_cost:.2f} (Need ₹{needed:.2f} more).", None

                ids_to_del = [s["id"] for s in stocks]
                placeholders = ",".join("?" for _ in ids_to_del)
                del_cur = self.conn.execute(f"DELETE FROM stock_items WHERE id IN ({placeholders})", ids_to_del)
                if del_cur.rowcount != qty:
                    self.conn.execute("ROLLBACK")
                    return False, "Stock changed during checkout, please try again.", None

                new_balance = round(float(user["balance"]) - total_cost, 2)
                self.conn.execute(
                    "UPDATE users SET balance = ?, total_spent = ROUND(total_spent + ?, 2) WHERE user_id = ?",
                    (new_balance, total_cost, user_id),
                )

                items_list = [s["content"] for s in stocks]
                combined_content = "\n\n".join(items_list)
                order_code = f"BLK_{user_id}_{int(time.time())}_{uuid.uuid4().hex[:4].upper()}"
                self.conn.execute(
                    "INSERT INTO orders (order_code, user_id, product_id, product_name, price_paid, delivered_content, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (order_code, user_id, bulk_pid, f"Bulk Pack ({qty}x)", total_cost, combined_content, now),
                )

                rem = self.get_bulk_available_stock()
                self.conn.execute("COMMIT")
                return True, "Bulk pack purchased!", {
                    "order_code": order_code,
                    "product_name": f"Bulk Pack ({qty}x)",
                    "emoji": "📦",
                    "price_paid": total_cost,
                    "new_balance": new_balance,
                    "items": items_list,
                    "content": combined_content,
                    "remaining_stock": rem,
                    "qty": qty,
                }
            except Exception as e:
                try:
                    self.conn.execute("ROLLBACK")
                except Exception:
                    pass
                logger.error(f"atomic_bulk_purchase error: {e}")
                return False, f"Transaction error: {e}", None

    def get_user_orders(self, user_id: int, limit: int = 10) -> List[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(
                "SELECT * FROM orders WHERE user_id = ? ORDER BY id DESC LIMIT ?", (user_id, limit)
            ).fetchall()

    # --- Redeem Codes ---
    def create_redeem_code(self, code: str, amount: float, max_uses: int = 1) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with self.lock:
            self.conn.execute(
                """
                INSERT INTO redeem_codes (code, amount, max_uses, used_count, is_active, created_at)
                VALUES (?, ?, ?, 0, 1, ?)
                ON CONFLICT(code) DO UPDATE SET amount=excluded.amount, max_uses=excluded.max_uses, is_active=1
                """,
                (code.strip().upper(), round(amount, 2), max_uses, now),
            )

    def claim_redeem_code(self, user_id: int, code: str) -> Tuple[bool, str]:
        now = datetime.now().isoformat(timespec="seconds")
        code_u = code.strip().upper()
        with self.lock:
            try:
                self.conn.execute("BEGIN IMMEDIATE")
                c = self.conn.execute("SELECT * FROM redeem_codes WHERE code = ? AND is_active = 1", (code_u,)).fetchone()
                if not c:
                    self.conn.execute("ROLLBACK")
                    return False, "❌ Invalid or expired Redeem Code!"
                if c["used_count"] >= c["max_uses"]:
                    self.conn.execute("ROLLBACK")
                    return False, "❌ This Redeem Code has reached its usage limit!"
                claimed = self.conn.execute(
                    "SELECT 1 FROM redeem_claims WHERE code = ? AND user_id = ?", (code_u, user_id)
                ).fetchone()
                if claimed:
                    self.conn.execute("ROLLBACK")
                    return False, "❌ You have already claimed this Redeem Code!"

                val = float(c["amount"])
                self.conn.execute("UPDATE redeem_codes SET used_count = used_count + 1 WHERE code = ?", (code_u,))
                self.conn.execute(
                    "INSERT INTO redeem_claims (code, user_id, claimed_at) VALUES (?, ?, ?)",
                    (code_u, user_id, now),
                )
                self.conn.execute("UPDATE users SET balance = ROUND(balance + ?, 2) WHERE user_id = ?", (val, user_id))
                u = self.conn.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,)).fetchone()
                self.conn.execute("COMMIT")
                return True, (
                    f"✅ <b>Redeem Code Claimed!</b>\n"
                    f"🎟️ Code: <code>{html.escape(code_u)}</code>\n"
                    f"💰 Added: <b>₹{val:.2f}</b>\n"
                    f"💳 New Balance: <b>₹{float(u['balance']):.2f}</b>"
                )
            except Exception as e:
                try:
                    self.conn.execute("ROLLBACK")
                except Exception:
                    pass
                return False, f"Error: {e}"

    def list_redeem_codes(self) -> List[sqlite3.Row]:
        with self.lock:
            return self.conn.execute("SELECT * FROM redeem_codes ORDER BY created_at DESC").fetchall()

    def delete_redeem_code(self, code: str) -> None:
        with self.lock:
            self.conn.execute("DELETE FROM redeem_codes WHERE code = ?", (code.strip().upper(),))

    # --- Manual Deposits (Admin Approve / Reject) ---
    def create_deposit(self, order_id: str, user_id: int, amount: float) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with self.lock:
            self.conn.execute(
                "INSERT INTO deposits (order_id, user_id, amount, status, created_at) VALUES (?, ?, ?, 'PENDING', ?)",
                (order_id, user_id, round(amount, 2), now),
            )

    def attach_deposit_message(self, order_id: str, chat_id: int, message_id: int) -> None:
        with self.lock:
            self.conn.execute(
                "UPDATE deposits SET chat_id = ?, message_id = ? WHERE order_id = ?",
                (chat_id, message_id, order_id),
            )

    def get_deposit(self, order_id: str) -> Optional[sqlite3.Row]:
        with self.lock:
            return self.conn.execute("SELECT * FROM deposits WHERE order_id = ?", (order_id,)).fetchone()

    def submit_deposit_proof(self, order_id: str, user_id: int, utr: str, proof_file_id: str = "") -> Tuple[bool, str]:
        with self.lock:
            dep = self.conn.execute("SELECT * FROM deposits WHERE order_id = ? AND user_id = ?", (order_id, user_id)).fetchone()
            if not dep:
                return False, "Order not found."
            if dep["status"] == "PAID":
                return False, "This order is already approved and credited."
            if dep["status"] == "REJECTED":
                return False, "This order was already rejected."
            if dep["status"] == "CANCELLED":
                return False, "This order was cancelled."
            if dep["status"] == "SUBMITTED":
                return False, "Proof already submitted! Please wait for Admin approval."

            # Prevent duplicate UTR reuse on already-PAID orders
            if utr and utr != "SCREENSHOT":
                dup = self.conn.execute(
                    "SELECT order_id FROM deposits WHERE UPPER(utr) = UPPER(?) AND status = 'PAID' AND order_id != ?",
                    (utr, order_id),
                ).fetchone()
                if dup:
                    return False, "This UTR has already been used and approved for another order!"

            self.conn.execute(
                "UPDATE deposits SET status = 'SUBMITTED', utr = ?, proof_file_id = ? WHERE order_id = ? AND user_id = ?",
                (utr, proof_file_id, order_id, user_id),
            )
            return True, "Submitted for admin approval."

    def get_submitted_deposits(self, limit: int = 15) -> List[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(
                "SELECT * FROM deposits WHERE status = 'SUBMITTED' ORDER BY id ASC LIMIT ?",
                (limit,),
            ).fetchall()

    def approve_deposit_atomic(self, order_id: str, admin_id: int) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        now = datetime.now().isoformat(timespec="seconds")
        with self.lock:
            try:
                self.conn.execute("BEGIN IMMEDIATE")
                dep = self.conn.execute("SELECT * FROM deposits WHERE order_id = ?", (order_id,)).fetchone()
                if not dep:
                    self.conn.execute("ROLLBACK")
                    return False, "Order not found.", None
                if dep["status"] == "PAID":
                    self.conn.execute("ROLLBACK")
                    return False, "Already approved!", None
                if dep["status"] not in ("PENDING", "SUBMITTED"):
                    self.conn.execute("ROLLBACK")
                    return False, f"Cannot approve order with status: {dep['status']}", None

                cur = self.conn.execute(
                    "UPDATE deposits SET status = 'PAID', paid_at = ?, reviewed_by = ? WHERE order_id = ? AND status IN ('PENDING', 'SUBMITTED')",
                    (now, admin_id, order_id),
                )
                if cur.rowcount != 1:
                    self.conn.execute("ROLLBACK")
                    return False, "Order status already changed.", None

                amount = float(dep["amount"])
                user_id = int(dep["user_id"])

                self.conn.execute(
                    "UPDATE users SET balance = ROUND(balance + ?, 2), total_deposited = ROUND(total_deposited + ?, 2) WHERE user_id = ?",
                    (amount, amount, user_id),
                )
                u = self.conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()

                ref_id = u["referred_by"] if u else None
                ref_bonus = 0.0
                if ref_id:
                    pct_row = self.conn.execute("SELECT value FROM settings WHERE key = 'referral_percent'").fetchone()
                    pct = float(pct_row["value"]) if pct_row else 0.0
                    if pct > 0:
                        ref_bonus = round(amount * (pct / 100.0), 2)
                        if ref_bonus > 0:
                            self.conn.execute(
                                "UPDATE users SET balance = ROUND(balance + ?, 2), referral_earnings = ROUND(referral_earnings + ?, 2) WHERE user_id = ?",
                                (ref_bonus, ref_bonus, ref_id),
                            )

                self.conn.execute("COMMIT")
                return True, "Approved!", {
                    "order_id": order_id,
                    "user_id": user_id,
                    "amount": amount,
                    "new_balance": float(u["balance"]) if u else amount,
                    "utr": dep["utr"] or "N/A",
                    "chat_id": dep["chat_id"],
                    "message_id": dep["message_id"],
                    "referred_by": ref_id,
                    "ref_bonus": ref_bonus,
                }
            except Exception as e:
                try:
                    self.conn.execute("ROLLBACK")
                except Exception:
                    pass
                logger.error(f"approve_deposit_atomic error: {e}")
                return False, f"Error: {e}", None

    def reject_deposit_atomic(self, order_id: str, admin_id: int) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        now = datetime.now().isoformat(timespec="seconds")
        with self.lock:
            try:
                self.conn.execute("BEGIN IMMEDIATE")
                dep = self.conn.execute("SELECT * FROM deposits WHERE order_id = ?", (order_id,)).fetchone()
                if not dep:
                    self.conn.execute("ROLLBACK")
                    return False, "Order not found.", None
                if dep["status"] == "PAID":
                    self.conn.execute("ROLLBACK")
                    return False, "Already approved — cannot reject!", None
                if dep["status"] == "REJECTED":
                    self.conn.execute("ROLLBACK")
                    return False, "Already rejected!", None
                if dep["status"] not in ("PENDING", "SUBMITTED"):
                    self.conn.execute("ROLLBACK")
                    return False, f"Cannot reject order with status: {dep['status']}", None

                self.conn.execute(
                    "UPDATE deposits SET status = 'REJECTED', paid_at = ?, reviewed_by = ? WHERE order_id = ?",
                    (now, admin_id, order_id),
                )
                self.conn.execute("COMMIT")
                return True, "Rejected!", {
                    "order_id": order_id,
                    "user_id": int(dep["user_id"]),
                    "amount": float(dep["amount"]),
                    "utr": dep["utr"] or "N/A",
                    "chat_id": dep["chat_id"],
                    "message_id": dep["message_id"],
                }
            except Exception as e:
                try:
                    self.conn.execute("ROLLBACK")
                except Exception:
                    pass
                logger.error(f"reject_deposit_atomic error: {e}")
                return False, f"Error: {e}", None

    def cancel_deposit(self, order_id: str, user_id: int) -> bool:
        with self.lock:
            cur = self.conn.execute(
                "UPDATE deposits SET status = 'CANCELLED' WHERE order_id = ? AND user_id = ? AND status = 'PENDING'",
                (order_id, user_id),
            )
            return cur.rowcount == 1

    # --- Force Join ---
    def add_force_channel(self, chat_id: str, title: str, invite_link: str) -> None:
        with self.lock:
            self.conn.execute(
                "INSERT INTO force_channels (chat_id, title, invite_link) VALUES (?, ?, ?) ON CONFLICT(chat_id) DO UPDATE SET title=excluded.title, invite_link=excluded.invite_link",
                (chat_id.strip(), title.strip(), invite_link.strip()),
            )

    def get_force_channels(self) -> List[sqlite3.Row]:
        with self.lock:
            return self.conn.execute("SELECT * FROM force_channels ORDER BY id ASC").fetchall()

    def remove_force_channel(self, ch_id: int) -> None:
        with self.lock:
            self.conn.execute("DELETE FROM force_channels WHERE id = ?", (ch_id,))

    # --- Summary-Only Statistics ---
    def get_stats(self) -> Dict[str, Any]:
        today_prefix = datetime.now().strftime("%Y-%m-%d")
        with self.lock:
            total_users = self.conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            today_users = self.conn.execute("SELECT COUNT(*) FROM users WHERE joined_at LIKE ?", (f"{today_prefix}%",)).fetchone()[0]
            banned_users = self.conn.execute("SELECT COUNT(*) FROM users WHERE is_banned = 1").fetchone()[0]
            total_user_bal = self.conn.execute("SELECT COALESCE(SUM(balance), 0) FROM users").fetchone()[0]
            total_products = self.conn.execute("SELECT COUNT(*) FROM products WHERE is_active = 1").fetchone()[0]
            total_orders = self.conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
            today_orders = self.conn.execute("SELECT COUNT(*) FROM orders WHERE created_at LIKE ?", (f"{today_prefix}%",)).fetchone()[0]
            total_sales = self.conn.execute("SELECT COALESCE(SUM(price_paid), 0) FROM orders").fetchone()[0]
            total_deposits = self.conn.execute("SELECT COALESCE(SUM(amount), 0) FROM deposits WHERE status='PAID'").fetchone()[0]
            today_deposits = self.conn.execute(
                "SELECT COALESCE(SUM(amount), 0) FROM deposits WHERE status='PAID' AND paid_at LIKE ?",
                (f"{today_prefix}%",),
            ).fetchone()[0]
            pending_deps = self.conn.execute("SELECT COUNT(*) FROM deposits WHERE status='SUBMITTED'").fetchone()[0]
            total_stock = self.conn.execute("SELECT COUNT(*) FROM stock_items").fetchone()[0]
            return {
                "total_users": total_users,
                "today_users": today_users,
                "banned_users": banned_users,
                "total_user_bal": float(total_user_bal),
                "total_products": total_products,
                "total_orders": total_orders,
                "today_orders": today_orders,
                "total_sales": float(total_sales),
                "total_deposits": float(total_deposits),
                "today_deposits": float(today_deposits),
                "pending_deps": int(pending_deps),
                "total_stock": total_stock,
            }


# =============================================================================
# 4. UPI QR GENERATOR & STOCK PARSER
# =============================================================================
def build_upi_uri(upi_id: str, store_name: str, amount: float, order_id: str) -> str:
    return (
        f"upi://pay?pa={quote(upi_id, safe='@')}"
        f"&pn={quote(store_name)}"
        f"&am={amount:.2f}"
        f"&cu=INR"
        f"&tn={quote(order_id)}"
        f"&tr={quote(order_id)}"
    )


def generate_qr_png(qr_data: str, order_id: str = "", amount: float = 0.0) -> bytes:
    """Generate crisp amount-based UPI QR PNG bytes (used only when no custom QR image is uploaded)."""
    if qrcode is not None:
        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=10,
            border=3,
        )
        qr.add_data(qr_data)
        qr.make(fit=True)
        img = qr.make_image(fill_color="#111111", back_color="#FFFFFF")
        if HAS_QR_PIL:
            img = img.convert("RGB")
            w, h = img.size
            footer_h = 60
            canvas = Image.new("RGB", (w, h + footer_h), "#FFFFFF")
            canvas.paste(img, (0, 0))
            draw = ImageDraw.Draw(canvas)
            font = ImageFont.load_default()
            draw.text((14, h + 10), f"Scan & Pay: Rs.{amount:.2f} | UPI", fill="#111111", font=font)
            draw.text((14, h + 32), f"Order: {order_id}", fill="#555555", font=font)
            buf = io.BytesIO()
            canvas.save(buf, format="PNG")
            return buf.getvalue()
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    try:
        r = requests.get(
            "https://api.qrserver.com/v1/create-qr-code/",
            params={"size": "400x400", "data": qr_data},
            timeout=15,
        )
        if r.status_code == 200 and r.content:
            return r.content
    except Exception as e:
        logger.warning(f"QR fallback failed: {e}")
    return b""


def parse_stock_items(raw_text: str, from_file: bool = False) -> List[str]:
    txt = (raw_text or "").strip()
    if not txt:
        return []
    try:
        json.loads(txt)
        return [txt]
    except Exception:
        pass
    if re.search(r"\n\s*\n|\n---+\n", txt):
        blocks = [b.strip() for b in re.split(r"\n\s*\n|\n---+\n", txt) if b.strip()]
        if blocks:
            return blocks
    if from_file:
        return [ln.strip() for ln in txt.splitlines() if ln.strip()]
    return [txt]


# =============================================================================
# 5. BOT ENGINE (AYUSH SHOP BOT - MANUAL PAYMENT)
# =============================================================================
class AyushShopBot:
    def __init__(self, token: str, db_path: str):
        self.tg = TelegramClient(token)
        self.db = Database(db_path)
        self.running = True
        self._rate_limit: Dict[int, float] = {}

    # --- Force Join ---
    def check_force_join(self, user_id: int) -> Tuple[bool, List[sqlite3.Row]]:
        if self.db.is_admin(user_id):
            return True, []
        if self.db.get_setting("force_join_enabled", "0") != "1":
            return True, []
        channels = self.db.get_force_channels()
        if not channels:
            return True, []
        missing = []
        for ch in channels:
            res = self.tg.get_chat_member(ch["chat_id"], user_id)
            if not res.get("ok"):
                missing.append(ch)
                continue
            if res["result"].get("status", "") in ("left", "kicked"):
                missing.append(ch)
        return len(missing) == 0, missing

    def send_force_join_prompt(self, chat_id: int, missing: List[sqlite3.Row]) -> None:
        rows = [[btn(f"📢 Join {ch['title']}", url=ch["invite_link"], style="primary")] for ch in missing]
        rows.append([btn("✅ I've Joined — Verify", callback_data="fj_verify", style="success")])
        self.tg.send_message(
            chat_id,
            "🔒 <b>Access Locked!</b>\n\nPlease join our channel(s) below to unlock the bot:",
            reply_markup=kb(rows),
        )

    # --- Main Menu ---
    def build_main_menu_markup(self, user_id: int) -> Dict[str, Any]:
        support_url = self.db.get_setting("support_url", "https://t.me/")
        if not support_url.startswith(("http://", "https://", "tg://")):
            support_url = "https://t.me/"
        rows = [
            [btn("🛍️ GET JSONS", callback_data="menu_shop", style="primary")],
            [btn("📦 GET JSON IN BULK", callback_data="menu_bulk", style="primary")],
            [btn("💰 Deposit", callback_data="menu_deposit", style="success"), btn("📦 My Orders", callback_data="menu_orders", style="primary")],
            [btn("🎁 Refer & Earn", callback_data="menu_refer", style="success"), btn("💳 My Balance", callback_data="menu_balance")],
            [btn("🆘 Support", url=support_url)],
        ]
        if self.db.is_admin(user_id):
            rows.append([btn("👑 Admin Panel", callback_data="adm_main", style="danger")])
        return kb(rows)

    def send_main_menu(
        self, chat_id: int, user_id: int, full_name: str, edit_msg_id: Optional[int] = None, is_photo_msg: bool = False
    ) -> None:
        store_name = html.escape(self.db.get_setting("store_name", DEFAULT_STORE_NAME))
        tpl = self.db.get_setting("welcome_text")
        try:
            text = tpl.format(store_name=store_name, name=html.escape(full_name or "Friend"))
        except Exception:
            text = tpl
        markup = self.build_main_menu_markup(user_id)
        welcome_img = self.db.get_setting("welcome_image", "").strip()

        if edit_msg_id and not welcome_img and not is_photo_msg:
            res = self.tg.edit_message_text(chat_id, edit_msg_id, text, reply_markup=markup)
            if res.get("ok"):
                return

        if edit_msg_id:
            self.tg.delete_message(chat_id, edit_msg_id)

        if welcome_img:
            res = self.tg.send_photo_id(chat_id, welcome_img, caption=text, reply_markup=markup)
            if res.get("ok"):
                return
        self.tg.send_message(chat_id, text, reply_markup=markup)

    def _edit_or_send(self, chat_id: int, msg_id: Optional[int], is_photo: bool, text: str, markup: Dict[str, Any]) -> None:
        if msg_id and not is_photo:
            res = self.tg.edit_message_text(chat_id, msg_id, text, reply_markup=markup)
            if res.get("ok"):
                return
        if msg_id and is_photo:
            self.tg.delete_message(chat_id, msg_id)
        self.tg.send_message(chat_id, text, reply_markup=markup)

    # --- Transaction Channel Logging ---
    @staticmethod
    def _normalize_channel_id(raw_ch: str) -> Any:
        ch = (raw_ch or "").strip()
        if not ch:
            return ""
        m = re.match(r"^https?://t\.me/([A-Za-z0-9_]+)$", ch)
        if m:
            ch = "@" + m.group(1)
        elif ch.startswith("t.me/"):
            ch = "@" + ch.split("/", 1)[1].strip("/")
        if ch.lstrip("-").isdigit():
            return int(ch)
        return ch

    def post_transaction_log(self, user_id: int, full_name: str, info: Dict[str, Any]) -> None:
        raw_ch = self.db.get_setting("log_channel_id", "").strip()
        ch_id = self._normalize_channel_id(raw_ch)
        if not ch_id:
            return
        safe_name = html.escape(full_name or f"User_{str(user_id)[-4:]}")
        now_str = datetime.now().strftime("%d %b %Y, %I:%M %p")
        msg_txt = (
            f"🧾 <b>ɴᴇᴡ ᴘᴜʀᴄʜᴀꜱᴇ ʀᴇᴄᴇɪᴘᴛ</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🆔 <b>Transaction ID:</b> <code>{info['order_code']}</code>\n"
            f"🛍️ <b>Product:</b> {info['emoji']} {html.escape(info['product_name'])}\n"
            f"📦 <b>Quantity:</b> {info.get('qty', 1)}\n"
            f"💰 <b>Amount Paid:</b> <b>₹{info['price_paid']:.2f}</b>\n"
            f"👤 <b>Buyer:</b> {safe_name} (<code>{user_id}</code>)\n"
            f"📊 <b>Stock Left:</b> {info['remaining_stock']}\n"
            f"🕒 <b>Time:</b> {now_str}"
        )
        res = self.tg.send_message(ch_id, msg_txt)
        if not res.get("ok"):
            err = html.escape(str(res.get("description", "Unknown error")))
            logger.error(f"Txn channel forward failed ({ch_id}): {err}")
            self.tg.send_message(
                OWNER_ID,
                f"⚠️ <b>Txn Channel Forward Failed!</b>\nChannel: <code>{html.escape(str(ch_id))}</code>\nError: <code>{err}</code>\n<i>Ensure bot is Admin in the channel with Post Messages permission.</i>",
            )

    # --- Storefront ---
    def show_shop(self, chat_id: int, user_id: int, msg_id: Optional[int] = None, is_photo: bool = False) -> None:
        products = self.db.get_products(active_only=True)
        u = self.db.get_user(user_id)
        bal = float(u["balance"]) if u else 0.0
        store_name = html.escape(self.db.get_setting("store_name", DEFAULT_STORE_NAME))

        if not products:
            text = f"🛍️ <b>{store_name}</b>\n\n😔 No products added yet. Check back soon!"
            markup = kb([[btn("⬅️ Back to Menu", callback_data="menu_home", style="primary")]])
        else:
            lines = [f"🛍️ <b>{store_name}</b>  |  💳 Balance: <b>₹{bal:.2f}</b>\n", "Select a product below:\n"]
            rows = []
            pair: List[Dict[str, Any]] = []
            for idx, p in enumerate(products, start=1):
                cnt = int(p["stock_count"])
                badge = f"🟢 In Stock ({cnt})" if cnt > 0 else "🔴 Out of Stock"
                lines.append(f"<b>{idx}.</b> {p['emoji']} <b>{html.escape(p['name'])}</b> | 💰 <b>₹{p['price']:.2f}</b>\n📊 {badge}\n")
                b_style = "success" if cnt > 0 else "danger"
                pair.append(btn(f"{idx}. {p['emoji']} {p['name']} (₹{p['price']:.0f})", callback_data=f"prod_{p['id']}", style=b_style))
                if len(pair) == 2:
                    rows.append(pair)
                    pair = []
            if pair:
                rows.append(pair)
            rows.append([
                btn("💰 Deposit", callback_data="menu_deposit", style="success"),
                btn("⬅️ Main Menu", callback_data="menu_home", style="primary"),
            ])
            text = "\n".join(lines)
            markup = kb(rows)

        self._edit_or_send(chat_id, msg_id, is_photo, text, markup)

    def show_product_detail(self, chat_id: int, user_id: int, product_id: int, msg_id: int) -> None:
        p = self.db.get_product(product_id)
        if not p:
            self.tg.edit_message_text(
                chat_id, msg_id, "❌ Product not found.",
                reply_markup=kb([[btn("⬅️ Back to Store", callback_data="menu_shop", style="primary")]]),
            )
            return

        u = self.db.get_user(user_id)
        bal = float(u["balance"]) if u else 0.0
        cnt = int(p["stock_count"])
        status_str = f"🟢 <b>{cnt} Available</b>" if cnt > 0 else "🔴 <b>Out of Stock</b>"
        desc = html.escape(p["description"]) if p["description"] else "Instant automated delivery after purchase."

        text = (
            f"{p['emoji']} <b>{html.escape(p['name'])}</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"📝 {desc}\n\n"
            f"💰 <b>Price:</b> ₹{p['price']:.2f}\n"
            f"📊 <b>Stock:</b> {status_str}\n"
            f"💳 <b>Your Balance:</b> ₹{bal:.2f}"
        )
        rows = []
        if cnt > 0:
            rows.append([btn(f"✅ Buy Now — ₹{p['price']:.2f}", callback_data=f"buy_{p['id']}", style="success")])
        else:
            rows.append([btn("🔴 Currently Out of Stock", callback_data="noop", style="danger")])
        rows.append([
            btn("⬅️ Back to Store", callback_data="menu_shop", style="primary"),
            btn("🏠 Main Menu", callback_data="menu_home"),
        ])
        self.tg.edit_message_text(chat_id, msg_id, text, reply_markup=kb(rows))

    # --- Buy in Bulk Menu ---
    def show_bulk_menu(self, chat_id: int, user_id: int, msg_id: Optional[int] = None, is_photo: bool = False) -> None:
        min_qty = int(float(self.db.get_setting("bulk_min_qty", "5")))
        unit_price = float(self.db.get_setting("bulk_price", "5.0"))
        avail = self.db.get_bulk_available_stock()
        u = self.db.get_user(user_id)
        bal = float(u["balance"]) if u else 0.0

        text = (
            "📦 <b>ʙᴜʏ ɪɴ ʙᴜʟᴋ • ᴡʜᴏʟᴇꜱᴀʟᴇ ᴘᴀᴄᴋꜱ</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "<blockquote>"
            f"💰 <b>Bulk Rate:</b> ₹{unit_price:.2f} / item\n"
            f"🔢 <b>Minimum Qty:</b> {min_qty} items\n"
            f"📊 <b>Available Stock:</b> {avail} items\n"
            f"💳 <b>Your Balance:</b> ₹{bal:.2f}"
            "</blockquote>\n"
            "⚡ Bulk items are pulled directly from live stock & delivered instantly!"
        )
        rows = []
        if avail >= min_qty:
            rows.append([btn("🛒 Enter Quantity & Buy", callback_data="bulk_buy", style="success")])
        else:
            rows.append([btn(f"🔴 Need {min_qty}+ Stock (Avail: {avail})", callback_data="noop", style="danger")])
        rows.append([btn("💰 Deposit", callback_data="menu_deposit", style="primary"), btn("⬅️ Main Menu", callback_data="menu_home")])
        self._edit_or_send(chat_id, msg_id, is_photo, text, kb(rows))

    # --- Manual Deposit Flow (Admin Fixed QR & UPI -> UTR/Screenshot -> Admin Approve/Reject) ---
    def show_deposit_menu(self, chat_id: int, msg_id: Optional[int] = None, is_photo: bool = False) -> None:
        min_dep = float(self.db.get_setting("min_deposit", "10"))
        text = (
            "💳 <b>ᴅᴇᴘᴏꜱɪᴛ ʙᴀʟᴀɴᴄᴇ • ᴍᴀɴᴜᴀʟ ᴜᴘɪ</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "<blockquote>"
            "📷 <b>ꜱᴄᴀɴ & ᴘᴀʏ:</b> Pay exact amount to our QR / UPI\n"
            "🧾 <b>ᴀᴅᴍɪɴ ᴀᴘᴘʀᴏᴠᴀʟ:</b> Submit UTR or Screenshot"
            "</blockquote>\n"
            f"💵 <b>ᴍɪɴɪᴍᴜᴍ ᴅᴇᴘᴏꜱɪᴛ:</b> <code>₹{min_dep:.0f}</code>\n\n"
            "👇 <b>Select an amount or tap Custom Amount:</b>"
        )
        markup = kb([
            [btn("₹10", callback_data="dep_10", style="primary"), btn("₹50", callback_data="dep_50", style="primary"), btn("₹100", callback_data="dep_100", style="primary")],
            [btn("₹200", callback_data="dep_200", style="primary"), btn("₹500", callback_data="dep_500", style="primary"), btn("₹1000", callback_data="dep_1000", style="primary")],
            [btn("✏️ Custom UPI Amount", callback_data="dep_custom", style="success"), btn("🎟️ Redeem Code", callback_data="menu_redeem", style="primary")],
            [btn("⬅️ Main Menu", callback_data="menu_home", style="danger")],
        ])
        self._edit_or_send(chat_id, msg_id, is_photo, text, markup)

    def initiate_deposit(self, chat_id: int, user_id: int, amount: float) -> None:
        min_dep = float(self.db.get_setting("min_deposit", "10"))
        if amount < min_dep:
            self.tg.send_message(chat_id, f"⚠️ Minimum deposit amount is <b>₹{min_dep:.0f}</b>.")
            return
        if amount > 50000:
            self.tg.send_message(chat_id, "⚠️ Maximum single deposit is ₹50,000.")
            return

        upi_id = self.db.get_setting("upi_id", "").strip()
        qr_image = self.db.get_setting("qr_image", "").strip()
        store_name = self.db.get_setting("store_name", DEFAULT_STORE_NAME)

        # If admin hasn't configured either QR or UPI yet
        if not upi_id and not qr_image:
            self.tg.send_message(
                chat_id,
                "⚠️ <b>Payment method not set yet!</b>\nPlease contact the admin to configure QR Code / UPI ID.",
                reply_markup=kb([[btn("🏠 Main Menu", callback_data="menu_home", style="primary")]]),
            )
            self.tg.send_message(
                OWNER_ID,
                "⚠️ <b>Action Needed:</b> A user tried to deposit, but your <b>QR Code / UPI ID</b> is not set yet.\n"
                "Go to <b>Admin Panel → 💳 QR & UPI Settings</b> to fix them.",
            )
            return

        order_id = f"ORD_{user_id}_{int(time.time()) % 100000}"
        self.db.create_deposit(order_id, user_id, amount)

        upi_line = f"🏦 <b>ᴜᴘɪ ɪᴅ:</b> <code>{html.escape(upi_id)}</code>\n" if upi_id else ""
        caption = (
            f"💳 <b>ᴍᴀɴᴜᴀʟ ᴜᴘɪ ᴘᴀʏᴍᴇɴᴛ — ₹{amount:.2f}</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🆔 <b>ᴏʀᴅᴇʀ ɪᴅ:</b> <code>{order_id}</code>\n"
            f"{upi_line}\n"
            "<blockquote>"
            "1️⃣ Scan this QR or pay exact <b>₹{amt:.2f}</b> to the UPI ID.\n"
            "2️⃣ After paying, tap <b>I've Done</b>.\n"
            "3️⃣ Send your <b>UTR Number</b> or <b>Payment Screenshot</b>.\n"
            "4️⃣ Admin will verify & approve your balance quickly!"
            "</blockquote>\n"
            f"⏳ <i>Order expires if not submitted within {ORDER_EXPIRE_MINUTES} mins</i>"
        ).format(amt=amount)

        rows = []
        if upi_id:
            rows.append([btn("📋 Copy UPI ID", copy_text=upi_id, style="primary")])
        rows.append([
            btn("✅ I've Done", callback_data=f"done_{order_id}", style="success"),
            btn("❌ Cancel", callback_data=f"can_{order_id}", style="danger"),
        ])

        sent: Dict[str, Any] = {}
        # Priority 1: Admin's uploaded custom QR image
        if qr_image:
            sent = self.tg.send_photo_id(chat_id, qr_image, caption=caption, reply_markup=kb(rows))
        # Priority 2: Auto-generated QR from Admin's UPI ID
        if (not sent.get("ok")) and upi_id:
            upi_uri = build_upi_uri(upi_id, store_name, amount, order_id)
            qr_bytes = generate_qr_png(upi_uri, order_id=order_id, amount=amount)
            if qr_bytes:
                sent = self.tg.send_photo_bytes(chat_id, qr_bytes, caption=caption, reply_markup=kb(rows))
        # Final fallback: text-only instructions
        if not sent.get("ok"):
            sent = self.tg.send_message(chat_id, caption, reply_markup=kb(rows))

        if sent.get("ok"):
            self.db.attach_deposit_message(order_id, chat_id, sent["result"]["message_id"])

    def notify_admin_payment_request(
        self, order_id: str, user_id: int, full_name: str, username: str, amount: float, utr: str, proof_file_id: str = ""
    ) -> None:
        uname_str = f"@{username}" if username else "No Username"
        now_str = datetime.now().strftime("%d %b %Y, %I:%M %p")
        caption = (
            f"🔔 <b>ɴᴇᴡ ᴍᴀɴᴜᴀʟ ᴘᴀʏᴍᴇɴᴛ ʀᴇǫᴜᴇꜱᴛ</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🆔 <b>Order ID:</b> <code>{order_id}</code>\n"
            f"👤 <b>User:</b> {html.escape(full_name or 'Unknown')} ({html.escape(uname_str)})\n"
            f"🆔 <b>User ID:</b> <code>{user_id}</code>\n"
            f"💰 <b>Amount:</b> <b>₹{amount:.2f}</b>\n"
            f"🧾 <b>UTR / Ref:</b> <code>{html.escape(utr)}</code>\n"
            f"🕒 <b>Time:</b> {now_str}\n\n"
            "👇 <b>Tap Approve to credit balance or Reject:</b>"
        )
        markup = kb([
            [
                btn("✅ Approve", callback_data=f"adm_dapp_{order_id}", style="success"),
                btn("❌ Reject", callback_data=f"adm_drej_{order_id}", style="danger"),
            ]
        ])
        if proof_file_id:
            res = self.tg.send_photo_id(OWNER_ID, proof_file_id, caption=caption, reply_markup=markup)
            if res.get("ok"):
                return
        self.tg.send_message(OWNER_ID, caption, reply_markup=markup)

    def complete_deposit_notification(self, info: Dict[str, Any]) -> None:
        uid = info["user_id"]
        amt = info["amount"]
        bal = info["new_balance"]
        oid = info["order_id"]
        utr = info.get("utr") or "Verified"

        if info.get("chat_id") and info.get("message_id"):
            self.tg.delete_message(info["chat_id"], info["message_id"])

        self.tg.send_message(
            uid,
            f"✅ <b>ᴘᴀʏᴍᴇɴᴛ ᴀᴘᴘʀᴏᴠᴇᴅ!</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🆔 <b>Order ID:</b> <code>{oid}</code>\n"
            f"🧾 <b>UTR/Ref:</b> <code>{html.escape(utr)}</code>\n"
            f"💰 <b>Added:</b> ₹{amt:.2f}\n"
            f"💳 <b>New Balance:</b> ₹{bal:.2f}",
            reply_markup=kb([
                [btn("🛍️ Buy Now", callback_data="menu_shop", style="success")],
                [btn("🏠 Main Menu", callback_data="menu_home", style="primary")],
            ]),
        )

        if info.get("referred_by") and info.get("ref_bonus", 0) > 0:
            self.tg.send_message(
                info["referred_by"],
                f"🎁 <b>Referral Commission Received!</b>\nYour referral deposited ₹{amt:.2f} — you earned <b>₹{info['ref_bonus']:.2f}</b>!",
            )

    def reject_deposit_notification(self, info: Dict[str, Any]) -> None:
        uid = info["user_id"]
        amt = info["amount"]
        oid = info["order_id"]
        utr = info.get("utr") or "N/A"
        support_url = self.db.get_setting("support_url", "https://t.me/")
        if not support_url.startswith(("http://", "https://", "tg://")):
            support_url = "https://t.me/"

        self.tg.send_message(
            uid,
            f"❌ <b>ᴘᴀʏᴍᴇɴᴛ ʀᴇᴊᴇᴄᴛᴇᴅ</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🆔 <b>Order ID:</b> <code>{oid}</code>\n"
            f"💰 <b>Amount:</b> ₹{amt:.2f}\n"
            f"🧾 <b>UTR/Ref:</b> <code>{html.escape(utr)}</code>\n\n"
            "Your payment could not be verified by the admin. "
            "If you actually paid, please contact Support with your receipt!",
            reply_markup=kb([
                [btn("🆘 Support", url=support_url, style="primary"), btn("💰 Try Again", callback_data="menu_deposit", style="success")],
                [btn("🏠 Main Menu", callback_data="menu_home")],
            ]),
        )

    # --- Clean & Easy Admin Panel ---
    def show_admin_panel(self, chat_id: int, msg_id: Optional[int] = None, is_photo: bool = False) -> None:
        st = self.db.get_stats()
        fj_on = self.db.get_setting("force_join_enabled", "0") == "1"
        maint_on = self.db.get_setting("maintenance_mode", "0") == "1"
        store_name = html.escape(self.db.get_setting("store_name", DEFAULT_STORE_NAME))
        pend = st["pending_deps"]
        pend_lbl = f"🧾 Pending Payments ({pend})" if pend > 0 else "🧾 Pending Payments"

        text = (
            f"👑 <b>{store_name} • ᴀᴅᴍɪɴ ᴘᴀɴᴇʟ</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"👥 <b>Users:</b> {st['total_users']}  |  📦 <b>Stock:</b> {st['total_stock']}\n"
            f"🛒 <b>Orders:</b> {st['total_orders']}  |  💰 <b>Deposits:</b> ₹{st['total_deposits']:.2f}\n"
            f"⏳ <b>Pending Approvals:</b> {pend}\n"
            f"🔒 <b>Force Join:</b> {'🟢 ON' if fj_on else '🔴 OFF'}  |  🛠️ <b>Maint:</b> {'🟠 ON' if maint_on else '🟢 OFF'}"
        )
        markup = kb([
            [btn(pend_lbl, callback_data="adm_pend_deps", style="danger" if pend > 0 else "primary")],
            [btn("💳 QR & UPI Settings", callback_data="adm_pay_cfg", style="success"), btn("🎟️ Redeem Codes", callback_data="adm_redeem", style="primary")],
            [btn("➕ Add Product", callback_data="adm_add_prod", style="success"), btn("📥 Add Stock", callback_data="adm_add_stock", style="success")],
            [btn("📦 Products", callback_data="adm_prods", style="primary"), btn("📦 Bulk Settings", callback_data="adm_bulk", style="primary")],
            [btn("📊 Statistics", callback_data="adm_ustats", style="primary"), btn("📢 Txn Channel", callback_data="adm_txn_ch", style="primary")],
            [btn("📢 Force Join", callback_data="adm_fj", style="primary"), btn("👤 Manage User", callback_data="adm_user")],
            [btn("🖼️ Welcome Media", callback_data="adm_welcome"), btn("📣 Broadcast", callback_data="adm_bcast", style="danger")],
            [btn("⚙️ Settings", callback_data="adm_settings"), btn("💾 Backup DB", callback_data="adm_backup", style="success")],
            [btn("🏠 Main Menu", callback_data="menu_home")],
        ])
        self._edit_or_send(chat_id, msg_id, is_photo, text, markup)

    def show_payment_settings(self, chat_id: int, msg_id: Optional[int] = None, is_photo: bool = False) -> None:
        upi_id = self.db.get_setting("upi_id", "").strip()
        has_qr = bool(self.db.get_setting("qr_image", "").strip())
        min_dep = self.db.get_setting("min_deposit", "10")
        text = (
            "💳 <b>ǫʀ & ᴜᴘɪ ᴘᴀʏᴍᴇɴᴛ ꜱᴇᴛᴛɪɴɢꜱ</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🏦 <b>UPI ID:</b> <code>{html.escape(upi_id) if upi_id else 'Not Set'}</code>\n"
            f"📷 <b>Custom QR Image:</b> {'🟢 Set' if has_qr else '🔴 Not Set (auto-QR from UPI)'}\n"
            f"💵 <b>Min Deposit:</b> ₹{html.escape(min_dep)}\n\n"
            "<i>If you upload a Custom QR Image, users will always see your exact uploaded QR photo! "
            "Otherwise, the bot auto-generates a QR from your UPI ID.</i>"
        )
        rows = [
            [btn("🏦 Set / Change UPI ID", callback_data="adm_set_upi_id", style="success")],
            [btn("📷 Upload QR Image", callback_data="adm_qr_set", style="success"), btn("🗑️ Remove QR", callback_data="adm_qr_del", style="danger")],
            [btn("👁️ Preview QR", callback_data="adm_qr_preview", style="primary"), btn("💵 Min Deposit", callback_data="adm_set_min_deposit", style="primary")],
            [btn("⬅️ Back to Admin", callback_data="adm_main")],
        ]
        self._edit_or_send(chat_id, msg_id, is_photo, text, kb(rows))

    def show_pending_deposits(self, chat_id: int, msg_id: Optional[int] = None, is_photo: bool = False) -> None:
        deps = self.db.get_submitted_deposits(limit=10)
        if not deps:
            self._edit_or_send(
                chat_id,
                msg_id,
                is_photo,
                "🧾 <b>Pending Manual Payments</b>\n━━━━━━━━━━━━━━━━━━━━━━\n\n✅ No pending payment requests right now!",
                kb([[btn("⬅️ Back to Admin", callback_data="adm_main", style="primary")]]),
            )
            return

        lines = ["🧾 <b>ᴘᴇɴᴅɪɴɢ ᴍᴀɴᴜᴀʟ ᴘᴀʏᴍᴇɴᴛꜱ</b>\n━━━━━━━━━━━━━━━━━━━━━━\n"]
        rows: List[List[Dict[str, Any]]] = []
        for d in deps:
            lines.append(
                f"🆔 <code>{d['order_id']}</code> | ₹<b>{d['amount']:.2f}</b>\n"
                f"👤 User: <code>{d['user_id']}</code> | UTR: <code>{html.escape(d['utr'] or 'N/A')}</code>\n"
            )
            rows.append([
                btn(f"✅ {d['order_id'][-5:]} (₹{d['amount']:.0f})", callback_data=f"adm_dapp_{d['order_id']}", style="success"),
                btn(f"❌ {d['order_id'][-5:]}", callback_data=f"adm_drej_{d['order_id']}", style="danger"),
            ])
        rows.append([btn("🔄 Refresh", callback_data="adm_pend_deps", style="primary"), btn("⬅️ Back", callback_data="adm_main")])
        self._edit_or_send(chat_id, msg_id, is_photo, "\n".join(lines), kb(rows))

    def show_summary_statistics(self, chat_id: int, msg_id: int, is_photo: bool) -> None:
        st = self.db.get_stats()
        text = (
            "📊 <b>ꜱᴛᴏʀᴇ ꜱᴛᴀᴛɪꜱᴛɪᴄꜱ • ᴛᴏᴛᴀʟ ꜱᴜᴍᴍᴀʀʏ</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "<blockquote>"
            f"👥 <b>Total Users:</b> {st['total_users']}\n"
            f"🆕 <b>Joined Today:</b> {st['today_users']}\n"
            f"🚫 <b>Banned Users:</b> {st['banned_users']}\n"
            f"💳 <b>Total User Balance:</b> ₹{st['total_user_bal']:.2f}\n"
            "</blockquote>\n"
            "<blockquote>"
            f"🛍️ <b>Active Products:</b> {st['total_products']}\n"
            f"📦 <b>Available Stock:</b> {st['total_stock']} items\n"
            f"🛒 <b>Total Orders:</b> {st['total_orders']} (Today: {st['today_orders']})\n"
            f"💵 <b>Total Sales Revenue:</b> ₹{st['total_sales']:.2f}\n"
            f"💰 <b>Total Deposits:</b> ₹{st['total_deposits']:.2f} (Today: ₹{st['today_deposits']:.2f})\n"
            f"⏳ <b>Pending Approvals:</b> {st['pending_deps']}"
            "</blockquote>"
        )
        self._edit_or_send(
            chat_id, msg_id, is_photo, text,
            kb([[btn("⬅️ Back to Admin", callback_data="adm_main", style="primary")]]),
        )

    # --- Update Router ---
    def handle_update(self, upd: Dict[str, Any]) -> None:
        try:
            if "message" in upd:
                self.handle_message(upd["message"])
            elif "callback_query" in upd:
                self.handle_callback(upd["callback_query"])
        except Exception as e:
            logger.error(f"Update error: {e}\n{traceback.format_exc()}")

    def _is_rate_limited(self, user_id: int) -> bool:
        now = time.time()
        last = self._rate_limit.get(user_id, 0.0)
        if now - last < 0.45:
            return True
        self._rate_limit[user_id] = now
        return False

    def handle_message(self, msg: Dict[str, Any]) -> None:
        if msg.get("chat", {}).get("type") != "private":
            return
        user = msg.get("from", {})
        user_id = int(user["id"])
        username = user.get("username", "")
        full_name = f"{user.get('first_name', '')} {user.get('last_name', '')}".strip()
        chat_id = int(msg["chat"]["id"])
        text = (msg.get("text") or "").strip()

        ref_by = None
        if text.startswith("/start "):
            arg = text.split(maxsplit=1)[1].strip()
            if arg.isdigit():
                ref_by = int(arg)

        u_row, is_new = self.db.ensure_user(user_id, username, full_name, referred_by=ref_by)
        if is_new and user_id != OWNER_ID:
            st = self.db.get_stats()
            uname_str = f"@{username}" if username else "No Username"
            ref_str = f"\n🔗 Referred By: <code>{ref_by}</code>" if u_row["referred_by"] else ""
            self.tg.send_message(
                OWNER_ID,
                f"🆕 <b>New User Joined!</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"👤 <b>Name:</b> {html.escape(full_name or 'Unknown')}\n"
                f"🔖 <b>Username:</b> {html.escape(uname_str)}\n"
                f"🆔 <b>User ID:</b> <code>{user_id}</code>{ref_str}\n"
                f"👥 <b>Total Users:</b> {st['total_users']}",
            )

        if u_row["is_banned"]:
            self.tg.send_message(chat_id, "🚫 You are banned from using this bot.")
            return

        if self.db.get_setting("maintenance_mode", "0") == "1" and not self.db.is_admin(user_id):
            self.tg.send_message(chat_id, "🛠️ <b>Bot is under maintenance.</b> Please check back shortly!")
            return

        if text.startswith("/start"):
            self.db.clear_state(user_id)
            ok, missing = self.check_force_join(user_id)
            if not ok:
                self.send_force_join_prompt(chat_id, missing)
                return
            self.send_main_menu(chat_id, user_id, full_name)
            return

        if text.startswith("/admin") and self.db.is_admin(user_id):
            self.db.clear_state(user_id)
            self.show_admin_panel(chat_id)
            return

        if text == "/cancel":
            self.db.clear_state(user_id)
            self.tg.send_message(chat_id, "✅ Action cancelled.", reply_markup=kb([[btn("🏠 Main Menu", callback_data="menu_home", style="primary")]]))
            return

        state, data = self.db.get_state(user_id)
        if state:
            self.handle_fsm_input(chat_id, user_id, full_name, username, msg, text, state, data)
            return

        ok, missing = self.check_force_join(user_id)
        if not ok:
            self.send_force_join_prompt(chat_id, missing)
            return
        self.send_main_menu(chat_id, user_id, full_name)

    def _finalize_stock_queue(self, chat_id: int, user_id: int, data: Dict[str, Any]) -> None:
        pid = int(data["product_id"])
        queued = data.get("pending_stock", [])
        self.db.clear_state(user_id)
        if not queued:
            self.tg.send_message(
                chat_id,
                "⚠️ No stock items were added (queue was empty).",
                reply_markup=kb([[btn("👑 Admin Panel", callback_data="adm_main", style="primary")]]),
            )
            return
        added, skipped = self.db.add_stock_bulk(pid, queued)
        p = self.db.get_product(pid)
        pname = f"{p['emoji']} {html.escape(p['name'])}" if p else f"Product #{pid}"
        self.tg.send_message(
            chat_id,
            f"✅ <b>Saved Successfully!</b>\n"
            f"📦 <b>Product:</b> {pname}\n"
            f"➕ <b>Added:</b> {added} unique items\n"
            f"⏭️ <b>Duplicates Skipped:</b> {skipped}",
            reply_markup=kb([[btn("👑 Admin Panel", callback_data="adm_main", style="primary")]]),
        )

    def handle_fsm_input(
        self,
        chat_id: int,
        user_id: int,
        full_name: str,
        username: str,
        msg: Dict[str, Any],
        text: str,
        state: str,
        data: Dict[str, Any],
    ) -> None:
        if state == "WAIT_CUSTOM_DEPOSIT":
            try:
                amt = float(text.replace("₹", "").strip())
            except ValueError:
                self.tg.send_message(chat_id, "❌ Please enter a valid number (e.g. `150`). Send /cancel to abort.")
                return
            self.db.clear_state(user_id)
            self.initiate_deposit(chat_id, user_id, amt)
            return

        if state == "WAIT_UTR":
            oid = data["order_id"]
            dep = self.db.get_deposit(oid)
            if not dep:
                self.db.clear_state(user_id)
                self.tg.send_message(chat_id, "❌ Order not found.")
                return
            if dep["status"] == "PAID":
                self.db.clear_state(user_id)
                self.tg.send_message(chat_id, "✅ This payment is already approved and credited!")
                return

            proof_fid = ""
            utr = ""
            if "photo" in msg and msg["photo"]:
                proof_fid = msg["photo"][-1]["file_id"]
                caption_txt = (msg.get("caption") or "").strip()
                utr = caption_txt if caption_txt else "SCREENSHOT"
            elif text:
                if not re.match(r"^[A-Za-z0-9]{6,30}$", text.strip()):
                    self.tg.send_message(
                        chat_id,
                        "❌ Invalid UTR format.\nSend your <b>12-digit alphanumeric UTR number</b> OR send a <b>payment screenshot photo</b> (or /cancel):",
                    )
                    return
                utr = text.strip()
            else:
                self.tg.send_message(
                    chat_id,
                    "❌ Please send your <b>UTR number</b> or a <b>payment screenshot photo</b> (or /cancel):",
                )
                return

            ok, res_msg = self.db.submit_deposit_proof(oid, user_id, utr, proof_file_id=proof_fid)
            self.db.clear_state(user_id)
            if not ok:
                self.tg.send_message(
                    chat_id,
                    f"⚠️ {html.escape(res_msg)}",
                    reply_markup=kb([[btn("🏠 Main Menu", callback_data="menu_home", style="primary")]]),
                )
                return

            self.tg.send_message(
                chat_id,
                f"⏳ <b>Payment Proof Submitted!</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🆔 <b>Order ID:</b> <code>{oid}</code>\n"
                f"💰 <b>Amount:</b> ₹{dep['amount']:.2f}\n"
                f"🧾 <b>UTR / Ref:</b> <code>{html.escape(utr)}</code>\n\n"
                "✅ Your request has been sent to the Admin. "
                "Your wallet balance will be credited as soon as it is approved!",
                reply_markup=kb([[btn("🏠 Main Menu", callback_data="menu_home", style="primary")]]),
            )
            self.notify_admin_payment_request(
                oid, user_id, full_name, username, float(dep["amount"]), utr, proof_file_id=proof_fid
            )
            return

        if state == "WAIT_REDEEM_CODE":
            self.db.clear_state(user_id)
            ok, r_msg = self.db.claim_redeem_code(user_id, text)
            self.tg.send_message(chat_id, r_msg, reply_markup=kb([[btn("🏠 Main Menu", callback_data="menu_home", style="primary")]]))
            return

        if state == "WAIT_BULK_QTY":
            if not text.isdigit():
                self.tg.send_message(chat_id, "❌ Please enter a valid whole number quantity (e.g. `10`), or /cancel:")
                return
            qty = int(text)
            self.db.clear_state(user_id)
            ok, msg_txt, info = self.db.atomic_bulk_purchase(user_id, qty)
            if not ok or not info:
                self.tg.send_message(
                    chat_id,
                    f"❌ <b>Bulk Purchase Failed</b>\n\n{html.escape(msg_txt)}",
                    reply_markup=kb([
                        [btn("💰 Deposit", callback_data="menu_deposit", style="success")],
                        [btn("⬅️ Main Menu", callback_data="menu_home", style="primary")],
                    ]),
                )
                return

            self.tg.send_message(
                chat_id,
                f"🎉 <b>Bulk Pack Delivered!</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"📦 <b>Pack:</b> {html.escape(info['product_name'])}\n"
                f"🆔 <b>Order ID:</b> <code>{info['order_code']}</code>\n"
                f"💰 <b>Paid:</b> ₹{info['price_paid']:.2f}\n"
                f"💳 <b>Remaining Balance:</b> ₹{info['new_balance']:.2f}",
                reply_markup=kb([[btn("🏠 Main Menu", callback_data="menu_home", style="primary")]]),
            )
            if len(info["items"]) > 3 or len(info["content"]) > 3200:
                self.tg.send_document(
                    chat_id,
                    info["content"].encode("utf-8"),
                    f"{info['order_code']}.txt",
                    caption=f"📦 <b>{qty}x Bulk Pack</b>",
                )
            else:
                self.tg.send_message(chat_id, f"<pre>{html.escape(info['content'])}</pre>")

            self.post_transaction_log(user_id, full_name, info)
            self.tg.send_message(
                OWNER_ID,
                f"📦 <b>Bulk Pack Sold!</b>\n👤 User: <code>{user_id}</code>\n🔢 Qty: <b>{qty}</b>\n💰 Paid: ₹{info['price_paid']:.2f}\n📊 Stock Left: {info['remaining_stock']}",
            )
            return

        if not self.db.is_admin(user_id):
            self.db.clear_state(user_id)
            return

        if state == "ADM_QR_IMG":
            if "photo" in msg and msg["photo"]:
                fid = msg["photo"][-1]["file_id"]
                self.db.set_setting("qr_image", fid)
                self.db.clear_state(user_id)
                self.tg.send_message(
                    chat_id,
                    "✅ <b>Custom QR Code Saved!</b>\nAll users will now see this QR image when depositing.",
                    reply_markup=kb([[btn("💳 QR & UPI Settings", callback_data="adm_pay_cfg", style="primary")]]),
                )
            else:
                self.tg.send_message(chat_id, "❌ Please send a Photo of your QR Code (or /cancel):")
            return

        if state == "ADM_PROD_NAME":
            parts = text.split(maxsplit=1)
            emoji = parts[0] if len(parts) > 1 and len(parts[0]) <= 3 else "📦"
            name = parts[1] if len(parts) > 1 and len(parts[0]) <= 3 else text
            self.db.set_state(user_id, "ADM_PROD_PRICE", {"emoji": emoji, "name": name})
            self.tg.send_message(chat_id, f"💰 Enter price in ₹ for <b>{emoji} {html.escape(name)}</b> (e.g. `15`):")
            return

        if state == "ADM_PROD_PRICE":
            try:
                price = float(text.replace("₹", "").strip())
                if price < 0:
                    raise ValueError
            except ValueError:
                self.tg.send_message(chat_id, "❌ Invalid price. Enter a positive number:")
                return
            data["price"] = price
            self.db.set_state(user_id, "ADM_PROD_DESC", data)
            self.tg.send_message(chat_id, "📝 Enter product description (or send `-` to skip):")
            return

        if state == "ADM_PROD_DESC":
            desc = "" if text == "-" else text
            pid = self.db.add_product(data["name"], data["price"], emoji=data["emoji"], description=desc)
            self.db.set_state(user_id, "ADM_STOCK_QUEUE", {"product_id": pid, "pending_stock": []})
            self.tg.send_message(
                chat_id,
                f"✅ <b>Product Created!</b> ({data['emoji']} {html.escape(data['name'])} — ₹{data['price']:.2f})\n\n"
                f"📥 <b>Now send your stock contents!</b>\n"
                f"• Send <b>1 item per message</b> (multi-line JSON supported!), or separate multiple items with a blank line, or upload a <code>.txt</code> file.\n"
                f"• Send as many messages as you want.\n"
                f"• When finished, type <code>done</code> (or click Done below) to save all at once!",
                reply_markup=kb([[btn("✅ Done & Save All", callback_data="adm_stock_done", style="success")]]),
            )
            return

        if state == "ADM_STOCK_QUEUE":
            if text.lower() == "done":
                self._finalize_stock_queue(chat_id, user_id, data)
                return
            raw_text = text
            from_file = False
            if "document" in msg:
                file_bytes = self.tg.get_file_bytes(msg["document"]["file_id"])
                if file_bytes:
                    raw_text = file_bytes.decode("utf-8", errors="ignore")
                    from_file = True
            lines = parse_stock_items(raw_text, from_file=from_file)
            if not lines:
                self.tg.send_message(chat_id, "⚠️ Empty message. Send stock items or type <code>done</code>.")
                return
            pid = int(data["product_id"])
            added_now, skipped_now, total_q = self.db.append_stock_queue(user_id, pid, lines)
            self.tg.send_message(
                chat_id,
                f"📥 <b>Added to Queue:</b> +{added_now} item(s)"
                + (f" <i>({skipped_now} duplicate skipped)</i>" if skipped_now else "")
                + f"\n📊 <b>Total in Queue:</b> {total_q}\n\nSend next item(s) or type <code>done</code> to save in 1→2→3 order!",
                reply_markup=kb([[btn("✅ Done & Save All", callback_data="adm_stock_done", style="success")]]),
            )
            return

        if state == "ADM_REDEEM_CREATE":
            parts = text.split()
            if len(parts) < 2:
                self.tg.send_message(chat_id, "❌ Format: <code>CODE AMOUNT MAX_USES</code> (e.g. `AYUSH50 50 100`)")
                return
            code = parts[0].upper()
            try:
                amt = float(parts[1])
                uses = int(parts[2]) if len(parts) > 2 else 1
            except ValueError:
                self.tg.send_message(chat_id, "❌ Invalid amount or max uses.")
                return
            self.db.create_redeem_code(code, amt, uses)
            self.db.clear_state(user_id)
            self.tg.send_message(
                chat_id,
                f"✅ Redeem Code <code>{code}</code> created (₹{amt:.2f}, {uses} uses)!",
                reply_markup=kb([[btn("🎟️ Redeem Codes", callback_data="adm_redeem", style="primary")]]),
            )
            return

        if state == "ADM_EDIT_PRICE":
            pid = int(data["product_id"])
            try:
                new_p = float(text.replace("₹", "").strip())
            except ValueError:
                self.tg.send_message(chat_id, "❌ Invalid price. Enter a number:")
                return
            self.db.update_product_price(pid, new_p)
            self.db.clear_state(user_id)
            self.tg.send_message(
                chat_id,
                f"✅ Price updated to <b>₹{new_p:.2f}</b>!",
                reply_markup=kb([[btn("👑 Admin Panel", callback_data="adm_main", style="primary")]]),
            )
            return

        if state == "ADM_WELCOME_IMG":
            if "photo" in msg and msg["photo"]:
                fid = msg["photo"][-1]["file_id"]
                self.db.set_setting("welcome_image", fid)
                self.db.clear_state(user_id)
                self.tg.send_message(chat_id, "✅ Welcome Image updated!", reply_markup=kb([[btn("🖼️ Welcome Media", callback_data="adm_welcome", style="primary")]]))
            else:
                self.tg.send_message(chat_id, "❌ Please send a Photo (or /cancel):")
            return

        if state == "ADM_WELCOME_TXT":
            self.db.set_setting("welcome_text", text)
            self.db.clear_state(user_id)
            self.tg.send_message(chat_id, "✅ Welcome Text updated!", reply_markup=kb([[btn("🖼️ Welcome Media", callback_data="adm_welcome", style="primary")]]))
            return

        if state == "ADM_FJ_ADD":
            parts = [p.strip() for p in text.split("|")]
            if len(parts) < 3:
                self.tg.send_message(chat_id, "❌ Format: <code>@channelusername | Channel Name | https://t.me/channelusername</code>")
                return
            self.db.add_force_channel(parts[0], parts[1], parts[2])
            self.db.clear_state(user_id)
            self.tg.send_message(
                chat_id,
                f"✅ Added Force Join channel: <b>{html.escape(parts[1])}</b>",
                reply_markup=kb([[btn("📢 Force Join", callback_data="adm_fj", style="primary")]]),
            )
            return

        if state == "ADM_USER_LOOKUP":
            if not text.isdigit():
                self.tg.send_message(chat_id, "❌ Send numeric Telegram User ID:")
                return
            target_id = int(text)
            u = self.db.get_user(target_id)
            self.db.clear_state(user_id)
            if not u:
                self.tg.send_message(chat_id, "❌ User not found.", reply_markup=kb([[btn("👑 Admin Panel", callback_data="adm_main", style="primary")]]))
                return
            ban_lbl = "✅ Unban User" if u["is_banned"] else "🚫 Ban User"
            ban_sty = "success" if u["is_banned"] else "danger"
            self.tg.send_message(
                chat_id,
                f"👤 <b>User Details</b>\n"
                f"🆔 ID: <code>{u['user_id']}</code>\n"
                f"📛 Name: {html.escape(u['full_name'])}\n"
                f"💳 Balance: <b>₹{u['balance']:.2f}</b>\n"
                f"📥 Deposited: ₹{u['total_deposited']:.2f}\n"
                f"🛒 Spent: ₹{u['total_spent']:.2f}\n"
                f"🎁 Referrals: {u['referral_count']} (Earned: ₹{u['referral_earnings']:.2f})\n"
                f"🚫 Banned: {'Yes' if u['is_banned'] else 'No'}",
                reply_markup=kb([
                    [btn("➕ Add Balance", callback_data=f"adm_ubal_{target_id}_add", style="success"), btn("➖ Deduct Balance", callback_data=f"adm_ubal_{target_id}_sub", style="danger")],
                    [btn(ban_lbl, callback_data=f"adm_uban_{target_id}", style=ban_sty)],
                    [btn("👑 Admin Panel", callback_data="adm_main", style="primary")],
                ]),
            )
            return

        if state == "ADM_USER_BAL":
            target_id = int(data["target_id"])
            op = data["op"]
            try:
                amt = abs(float(text.replace("₹", "").strip()))
            except ValueError:
                self.tg.send_message(chat_id, "❌ Enter a valid amount:")
                return
            delta = amt if op == "add" else -amt
            new_bal = self.db.update_balance(target_id, delta)
            self.db.clear_state(user_id)
            self.tg.send_message(
                chat_id,
                f"✅ Updated user <code>{target_id}</code> balance!\n💳 New Balance: <b>₹{new_bal:.2f}</b>",
                reply_markup=kb([[btn("👑 Admin Panel", callback_data="adm_main", style="primary")]]),
            )
            return

        if state == "ADM_BROADCAST":
            self.db.clear_state(user_id)
            uids = self.db.get_all_user_ids()
            self.tg.send_message(chat_id, f"📣 Broadcasting to <b>{len(uids)}</b> users...")

            def _bcast() -> None:
                ok_cnt, fail_cnt = 0, 0
                for target in uids:
                    r = self.tg.send_message(target, text)
                    if r.get("ok"):
                        ok_cnt += 1
                    else:
                        fail_cnt += 1
                    time.sleep(0.05)
                self.tg.send_message(chat_id, f"📣 <b>Broadcast Complete!</b>\n✅ Sent: {ok_cnt}\n❌ Failed: {fail_cnt}")

            threading.Thread(target=_bcast, daemon=True).start()
            return

        if state == "ADM_SET_VALUE":
            key = data["key"]
            val_to_save = str(self._normalize_channel_id(text.strip())) if key == "log_channel_id" else text.strip()
            self.db.set_setting(key, val_to_save)
            self.db.clear_state(user_id)
            if key.startswith("bulk_"):
                back_cb = "adm_bulk"
            elif key == "log_channel_id":
                back_cb = "adm_txn_ch"
            elif key in ("upi_id", "min_deposit"):
                back_cb = "adm_pay_cfg"
            else:
                back_cb = "adm_settings"
            self.tg.send_message(
                chat_id,
                f"✅ Setting <code>{key}</code> updated to <code>{html.escape(val_to_save)}</code>!",
                reply_markup=kb([[btn("⬅️ Back", callback_data=back_cb, style="primary")]]),
            )
            return

    # --- Callback Handler ---
    def handle_callback(self, cq: Dict[str, Any]) -> None:
        cq_id = cq["id"]
        user = cq["from"]
        user_id = int(user["id"])
        full_name = f"{user.get('first_name', '')} {user.get('last_name', '')}".strip()
        msg = cq.get("message") or {}
        chat_id = int(msg.get("chat", {}).get("id", user_id))
        msg_id = int(msg.get("message_id", 0))
        is_photo = bool(msg.get("photo"))
        data = cq.get("data", "")

        if self._is_rate_limited(user_id):
            self.tg.answer_callback_query(cq_id, "⏳ Slow down a bit!")
            return

        u_row, _ = self.db.ensure_user(user_id, user.get("username", ""), full_name)
        if u_row["is_banned"]:
            self.tg.answer_callback_query(cq_id, "🚫 You are banned.", show_alert=True)
            return

        if data == "noop":
            self.tg.answer_callback_query(cq_id)
            return

        if data == "fj_verify":
            ok, _ = self.check_force_join(user_id)
            if not ok:
                self.tg.answer_callback_query(cq_id, "❌ You haven't joined all channels yet!", show_alert=True)
                return
            self.tg.answer_callback_query(cq_id, "✅ Verified!")
            self.send_main_menu(chat_id, user_id, full_name, edit_msg_id=msg_id, is_photo_msg=is_photo)
            return

        ok_fj, missing = self.check_force_join(user_id)
        if not ok_fj:
            self.tg.answer_callback_query(cq_id, "🔒 Please join our channels first!", show_alert=True)
            self.send_force_join_prompt(chat_id, missing)
            return

        if data.startswith("adm_") and self.db.is_admin(user_id):
            self.handle_admin_callback(cq_id, chat_id, user_id, msg_id, is_photo, msg, data)
            return

        self.tg.answer_callback_query(cq_id)

        if data == "menu_home":
            self.db.clear_state(user_id)
            self.send_main_menu(chat_id, user_id, full_name, edit_msg_id=msg_id, is_photo_msg=is_photo)
            return

        if data == "menu_shop":
            self.show_shop(chat_id, user_id, msg_id=msg_id, is_photo=is_photo)
            return

        if data == "menu_bulk":
            self.show_bulk_menu(chat_id, user_id, msg_id=msg_id, is_photo=is_photo)
            return

        if data == "bulk_buy":
            min_qty = int(float(self.db.get_setting("bulk_min_qty", "5")))
            avail = self.db.get_bulk_available_stock()
            self.db.set_state(user_id, "WAIT_BULK_QTY")
            self.tg.send_message(
                chat_id,
                f"🔢 Enter quantity to buy in bulk (Min: <b>{min_qty}</b>, Available: <b>{avail}</b>), or /cancel:",
            )
            return

        if data == "menu_redeem":
            self.db.set_state(user_id, "WAIT_REDEEM_CODE")
            self.tg.send_message(chat_id, "🎟️ Send your <b>Redeem Code</b> to add balance to your wallet (or /cancel):")
            return

        if data == "menu_refer":
            pct = self.db.get_setting("referral_percent", "5")
            ref_link = f"https://t.me/{self.tg.bot_username}?start={user_id}"
            self._edit_or_send(
                chat_id,
                msg_id,
                is_photo,
                f"🎁 <b>ʀᴇꜰᴇʀ & ᴇᴀʀɴ • {pct}% ʟɪꜰᴇᴛɪᴍᴇ</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🔗 <b>Your Invite Link:</b>\n<code>{ref_link}</code>\n\n"
                f"<blockquote>"
                f"👥 <b>Total Referrals:</b> {u_row['referral_count']}\n"
                f"💰 <b>Total Earned:</b> ₹{u_row['referral_earnings']:.2f}"
                f"</blockquote>\n"
                f"👉 Share your link! Every time your friend's deposit is approved, you earn <b>{pct}%</b> instant commission!",
                kb([
                    [btn("📋 Copy Invite Link", copy_text=ref_link, style="success")],
                    [btn("⬅️ Main Menu", callback_data="menu_home", style="primary")],
                ]),
            )
            return

        if data.startswith("prod_"):
            pid = int(data.split("_")[1])
            self.show_product_detail(chat_id, user_id, pid, msg_id)
            return

        if data.startswith("buy_"):
            pid = int(data.split("_")[1])
            ok, res_msg, info = self.db.atomic_purchase(user_id, pid)
            if not ok or not info:
                self.tg.edit_message_text(
                    chat_id,
                    msg_id,
                    f"❌ <b>Purchase Failed</b>\n\n{html.escape(res_msg)}",
                    reply_markup=kb([
                        [btn("💰 Deposit", callback_data="menu_deposit", style="success")],
                        [btn("⬅️ Back to Store", callback_data="menu_shop", style="primary")],
                    ]),
                )
                return

            self.tg.edit_message_text(
                chat_id,
                msg_id,
                f"🎉 <b>ᴘᴜʀᴄʜᴀꜱᴇ ꜱᴜᴄᴄᴇꜱꜱꜰᴜʟ!</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🛍️ <b>Product:</b> {info['emoji']} {html.escape(info['product_name'])}\n"
                f"🆔 <b>Order ID:</b> <code>{info['order_code']}</code>\n"
                f"💰 <b>Paid:</b> ₹{info['price_paid']:.2f}\n"
                f"💳 <b>Remaining Balance:</b> ₹{info['new_balance']:.2f}\n\n"
                f"🎁 <b>Your Delivered Item:</b>\n<pre>{html.escape(info['content'])}</pre>",
                reply_markup=kb([
                    [btn("🛍️ Buy More", callback_data="menu_shop", style="primary"), btn("📦 My Orders", callback_data="menu_orders")],
                    [btn("🏠 Main Menu", callback_data="menu_home")],
                ]),
            )
            self.post_transaction_log(user_id, full_name, info)
            alert = (
                f"🛒 <b>New Order Sold!</b>\n"
                f"👤 User: <code>{user_id}</code>\n"
                f"📦 Product: {info['emoji']} {html.escape(info['product_name'])}\n"
                f"💰 Paid: ₹{info['price_paid']:.2f}\n"
                f"📊 Stock Left: <b>{info['remaining_stock']}</b>"
            )
            if info["remaining_stock"] == 0:
                alert += "\n⚠️ <b>ALERT: Product is now OUT OF STOCK!</b>"
            self.tg.send_message(OWNER_ID, alert)
            return

        if data == "menu_deposit":
            self.show_deposit_menu(chat_id, msg_id=msg_id, is_photo=is_photo)
            return

        if data == "dep_custom":
            self.db.set_state(user_id, "WAIT_CUSTOM_DEPOSIT")
            self.tg.send_message(chat_id, "✏️ Enter the amount in ₹ you want to deposit (e.g. `150`):")
            return

        if data.startswith("dep_"):
            amt = float(data.split("_")[1])
            self.initiate_deposit(chat_id, user_id, amt)
            return

        if data.startswith("done_"):
            oid = data[5:]
            dep = self.db.get_deposit(oid)
            if not dep:
                self.tg.send_message(chat_id, "❌ Order not found.")
                return
            if dep["status"] == "PAID":
                self.tg.send_message(chat_id, "✅ This order is already approved and credited!")
                return
            if dep["status"] == "SUBMITTED":
                self.tg.send_message(chat_id, "⏳ Proof already submitted! Please wait for Admin approval.")
                return
            self.db.set_state(user_id, "WAIT_UTR", {"order_id": oid})
            self.tg.send_message(
                chat_id,
                f"🧾 <b>Submit Payment Proof</b>\n\n"
                f"For Order <code>{oid}</code> (<b>₹{dep['amount']:.2f}</b>), please send:\n"
                f"• Your <b>12-digit UTR / Reference Number</b>, OR\n"
                f"• A <b>Payment Screenshot photo</b> (you can add UTR in caption)\n\n"
                f"Send /cancel to abort.",
            )
            return

        if data.startswith("can_"):
            oid = data[4:]
            if self.db.cancel_deposit(oid, user_id):
                self.db.clear_state(user_id)
                self.tg.delete_message(chat_id, msg_id)
                self.tg.send_message(chat_id, f"❌ Deposit order <code>{oid}</code> cancelled.", reply_markup=kb([[btn("🏠 Main Menu", callback_data="menu_home", style="primary")]]))
            return

        if data == "menu_balance":
            self._edit_or_send(
                chat_id,
                msg_id,
                is_photo,
                f"💳 <b>ᴍʏ ᴡᴀʟʟᴇᴛ</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"💰 <b>Current Balance:</b> ₹{u_row['balance']:.2f}\n"
                f"📥 <b>Total Deposited:</b> ₹{u_row['total_deposited']:.2f}\n"
                f"🛒 <b>Total Spent:</b> ₹{u_row['total_spent']:.2f}\n"
                f"🎁 <b>Referral Earnings:</b> ₹{u_row['referral_earnings']:.2f}",
                kb([
                    [btn("💰 Deposit", callback_data="menu_deposit", style="success")],
                    [btn("⬅️ Main Menu", callback_data="menu_home", style="primary")],
                ]),
            )
            return

        if data == "menu_orders":
            orders = self.db.get_user_orders(user_id, limit=8)
            if not orders:
                txt = "📦 <b>My Orders</b>\n\nYou haven't purchased anything yet!"
            else:
                lines = ["📦 <b>ʏᴏᴜʀ ᴏʀᴅᴇʀ ʜɪꜱᴛᴏʀʏ</b>\n"]
                for o in orders:
                    lines.append(
                        f"🆔 <code>{o['order_code']}</code>\n"
                        f"🛍️ {html.escape(o['product_name'])} (₹{o['price_paid']:.2f})\n"
                        f"🎁 <code>{html.escape(o['delivered_content'])}</code>\n"
                    )
                txt = "\n".join(lines)
            self._edit_or_send(
                chat_id, msg_id, is_photo, txt,
                kb([[btn("⬅️ Main Menu", callback_data="menu_home", style="primary")]]),
            )
            return

    def handle_admin_callback(
        self, cq_id: str, chat_id: int, user_id: int, msg_id: int, is_photo: bool, msg: Dict[str, Any], data: str
    ) -> None:
        # Manual Deposit Approve / Reject (instant feedback via alert)
        if data.startswith("adm_dapp_"):
            oid = data[9:]
            ok, status_msg, info = self.db.approve_deposit_atomic(oid, admin_id=user_id)
            self.tg.answer_callback_query(cq_id, f"{'✅' if ok else '⚠️'} {status_msg}", show_alert=True)
            if ok and info:
                self.complete_deposit_notification(info)
                orig = msg.get("caption") or msg.get("text") or ""
                if "Pending Manual Payments" in orig or "ᴘᴇɴᴅɪɴɢ ᴍᴀɴᴜᴀʟ ᴘᴀʏᴍᴇɴᴛꜱ" in orig:
                    self.show_pending_deposits(chat_id, msg_id=msg_id, is_photo=is_photo)
                else:
                    new_txt = (
                        f"✅ <b>APPROVED — ₹{info['amount']:.2f}</b>\n"
                        f"🆔 Order: <code>{oid}</code>\n"
                        f"👤 User: <code>{info['user_id']}</code>\n"
                        f"🧾 UTR: <code>{html.escape(info['utr'])}</code>\n"
                        f"💳 New Balance: ₹{info['new_balance']:.2f}"
                    )
                    if is_photo:
                        self.tg.edit_message_caption(chat_id, msg_id, new_txt, reply_markup=kb([]))
                    else:
                        self.tg.edit_message_text(chat_id, msg_id, new_txt, reply_markup=kb([]))
            return

        if data.startswith("adm_drej_"):
            oid = data[9:]
            ok, status_msg, info = self.db.reject_deposit_atomic(oid, admin_id=user_id)
            self.tg.answer_callback_query(cq_id, f"{'❌' if ok else '⚠️'} {status_msg}", show_alert=True)
            if ok and info:
                self.reject_deposit_notification(info)
                orig = msg.get("caption") or msg.get("text") or ""
                if "Pending Manual Payments" in orig or "ᴘᴇɴᴅɪɴɢ ᴍᴀɴᴜᴀʟ ᴘᴀʏᴍᴇɴᴛꜱ" in orig:
                    self.show_pending_deposits(chat_id, msg_id=msg_id, is_photo=is_photo)
                else:
                    new_txt = (
                        f"❌ <b>REJECTED — ₹{info['amount']:.2f}</b>\n"
                        f"🆔 Order: <code>{oid}</code>\n"
                        f"👤 User: <code>{info['user_id']}</code>\n"
                        f"🧾 UTR: <code>{html.escape(info['utr'])}</code>"
                    )
                    if is_photo:
                        self.tg.edit_message_caption(chat_id, msg_id, new_txt, reply_markup=kb([]))
                    else:
                        self.tg.edit_message_text(chat_id, msg_id, new_txt, reply_markup=kb([]))
            return

        self.tg.answer_callback_query(cq_id)

        if data == "adm_main":
            self.show_admin_panel(chat_id, msg_id=msg_id, is_photo=is_photo)
            return

        if data == "adm_pend_deps":
            self.show_pending_deposits(chat_id, msg_id=msg_id, is_photo=is_photo)
            return

        if data == "adm_pay_cfg":
            self.show_payment_settings(chat_id, msg_id=msg_id, is_photo=is_photo)
            return

        if data == "adm_qr_set":
            self.db.set_state(user_id, "ADM_QR_IMG")
            self.tg.send_message(chat_id, "📷 Send your <b>UPI QR Code Photo</b> now (or /cancel):")
            return

        if data == "adm_qr_del":
            self.db.set_setting("qr_image", "")
            self.show_payment_settings(chat_id, msg_id=msg_id, is_photo=is_photo)
            return

        if data == "adm_qr_preview":
            qr_img = self.db.get_setting("qr_image", "").strip()
            upi_id = self.db.get_setting("upi_id", "").strip()
            cap = f"👁️ <b>Current Payment Preview</b>\n🏦 UPI ID: <code>{html.escape(upi_id) if upi_id else 'Not Set'}</code>"
            if qr_img:
                self.tg.send_photo_id(chat_id, qr_img, caption=cap)
            elif upi_id:
                uri = build_upi_uri(upi_id, self.db.get_setting("store_name", DEFAULT_STORE_NAME), 10.0, "PREVIEW")
                b = generate_qr_png(uri, order_id="PREVIEW", amount=10.0)
                if b:
                    self.tg.send_photo_bytes(chat_id, b, caption=cap + "\n<i>(Auto-generated from UPI ID)</i>")
                else:
                    self.tg.send_message(chat_id, cap)
            else:
                self.tg.send_message(chat_id, "⚠️ Neither QR Image nor UPI ID is set yet.")
            return

        if data == "adm_ustats":
            self.show_summary_statistics(chat_id, msg_id, is_photo)
            return

        if data == "adm_txn_ch":
            ch = self.db.get_setting("log_channel_id", "") or "Not Set"
            self._edit_or_send(
                chat_id,
                msg_id,
                is_photo,
                f"📢 <b>ᴛʀᴀɴꜱᴀᴄᴛɪᴏɴ ʟᴏɢ ᴄʜᴀɴɴᴇʟ</b>\n━━━━━━━━━━━━━━━━━━━━━━\n"
                f"Current Channel: <code>{html.escape(ch)}</code>\n\n"
                "All normal & bulk purchase receipts are forwarded here automatically.\n"
                "<i>Make sure the bot is Admin in that channel!</i>",
                kb([
                    [btn("➕ Set / Change Channel", callback_data="adm_set_log_channel_id", style="success")],
                    [btn("🗑️ Remove Channel", callback_data="adm_clr_txn_ch", style="danger")],
                    [btn("⬅️ Back to Admin", callback_data="adm_main")],
                ]),
            )
            return

        if data == "adm_clr_txn_ch":
            self.db.set_setting("log_channel_id", "")
            self.handle_admin_callback(cq_id, chat_id, user_id, msg_id, is_photo, msg, "adm_txn_ch")
            return

        if data == "adm_bulk":
            min_qty = self.db.get_setting("bulk_min_qty", "5")
            b_price = self.db.get_setting("bulk_price", "5.0")
            b_pid = self.db.get_setting("bulk_product_id", "0")
            pid_lbl = "All Stocked Products" if b_pid == "0" else f"Product ID #{b_pid}"
            self._edit_or_send(
                chat_id,
                msg_id,
                is_photo,
                f"📦 <b>ʙᴜʏ ɪɴ ʙᴜʟᴋ ꜱᴇᴛᴛɪɴɢꜱ</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🔢 <b>Min Quantity:</b> {min_qty}\n"
                f"💰 <b>Price / Item:</b> ₹{b_price}\n"
                f"🛍️ <b>Stock Source:</b> {pid_lbl}",
                kb([
                    [btn("🔢 Set Min Qty", callback_data="adm_set_bulk_min_qty", style="primary"), btn("💰 Set Bulk Price", callback_data="adm_set_bulk_price", style="primary")],
                    [btn("🛍️ Set Source Product ID", callback_data="adm_set_bulk_product_id", style="success")],
                    [btn("⬅️ Back to Admin", callback_data="adm_main")],
                ]),
            )
            return

        if data == "adm_redeem":
            codes = self.db.list_redeem_codes()
            lines = ["🎟️ <b>ʀᴇᴅᴇᴇᴍ ᴄᴏᴅᴇꜱ</b>\n"]
            rows = [[btn("➕ Create Redeem Code", callback_data="adm_rdm_add", style="success")]]
            for c in codes[:10]:
                lines.append(f"• <code>{c['code']}</code> — ₹{c['amount']:.2f} ({c['used_count']}/{c['max_uses']})")
                rows.append([btn(f"🗑️ Delete {c['code']}", callback_data=f"adm_rdm_del_{c['code']}", style="danger")])
            rows.append([btn("⬅️ Back to Admin", callback_data="adm_main")])
            self._edit_or_send(chat_id, msg_id, is_photo, "\n".join(lines), kb(rows))
            return

        if data == "adm_rdm_add":
            self.db.set_state(user_id, "ADM_REDEEM_CREATE")
            self.tg.send_message(chat_id, "🎟️ Send Redeem Code details:\n<code>CODE AMOUNT MAX_USES</code>\nExample: <code>AYUSH50 50 100</code>")
            return

        if data.startswith("adm_rdm_del_"):
            code = data[12:]
            self.db.delete_redeem_code(code)
            self.handle_admin_callback(cq_id, chat_id, user_id, msg_id, is_photo, msg, "adm_redeem")
            return

        if data == "adm_add_prod":
            self.db.set_state(user_id, "ADM_PROD_NAME")
            self.tg.send_message(chat_id, "➕ Send Product Emoji + Name (e.g. `🔥 Swiggy JSON`):")
            return

        if data == "adm_add_stock":
            prods = self.db.get_products(active_only=False)
            if not prods:
                self._edit_or_send(chat_id, msg_id, is_photo, "❌ Create a product first!", kb([[btn("⬅️ Back", callback_data="adm_main", style="primary")]]))
                return
            rows = [[btn(f"{p['emoji']} {p['name']} ({p['stock_count']} left)", callback_data=f"adm_stk_{p['id']}", style="primary")] for p in prods]
            rows.append([btn("⬅️ Back", callback_data="adm_main")])
            self._edit_or_send(chat_id, msg_id, is_photo, "📥 <b>Select product to add stock:</b>", kb(rows))
            return

        if data.startswith("adm_stk_"):
            pid = int(data.split("_")[2])
            self.db.set_state(user_id, "ADM_STOCK_QUEUE", {"product_id": pid, "pending_stock": []})
            self.tg.send_message(
                chat_id,
                "📥 <b>Send stock items now!</b>\n"
                "• Send <b>1 item per message</b> (multi-line JSON supported!), or separate multiple items with a blank line, or upload a <code>.txt</code> file.\n"
                "• When finished, type <code>done</code> (or click Done below) to save all at once!",
                reply_markup=kb([[btn("✅ Done & Save All", callback_data="adm_stock_done", style="success")]]),
            )
            return

        if data == "adm_stock_done":
            st, sdata = self.db.get_state(user_id)
            if st == "ADM_STOCK_QUEUE":
                self._finalize_stock_queue(chat_id, user_id, sdata)
            return

        if data == "adm_prods":
            prods = self.db.get_products(active_only=False)
            rows = [[btn(f"{p['emoji']} {p['name']} — ₹{p['price']:.0f} ({p['stock_count']})", callback_data=f"adm_p_{p['id']}", style="primary")] for p in prods]
            rows.append([btn("⬅️ Back", callback_data="adm_main")])
            self._edit_or_send(chat_id, msg_id, is_photo, "📦 <b>Manage Products:</b>", kb(rows))
            return

        if data.startswith("adm_p_"):
            pid = int(data.split("_")[2])
            p = self.db.get_product(pid)
            if not p:
                return
            self._edit_or_send(
                chat_id,
                msg_id,
                is_photo,
                f"{p['emoji']} <b>{html.escape(p['name'])}</b> (ID: {pid})\n💰 Price: ₹{p['price']:.2f}\n📊 Stock: {p['stock_count']}",
                kb([
                    [btn("📥 Add Stock", callback_data=f"adm_stk_{pid}", style="success"), btn("✏️ Edit Price", callback_data=f"adm_ep_{pid}", style="primary")],
                    [btn("🧹 Clear Stock", callback_data=f"adm_cs_{pid}", style="danger"), btn("🗑️ Delete Product", callback_data=f"adm_dp_{pid}", style="danger")],
                    [btn("⬅️ Back", callback_data="adm_prods")],
                ]),
            )
            return

        if data.startswith("adm_ep_"):
            pid = int(data.split("_")[2])
            self.db.set_state(user_id, "ADM_EDIT_PRICE", {"product_id": pid})
            self.tg.send_message(chat_id, "💰 Enter new price in ₹:")
            return

        if data.startswith("adm_cs_"):
            pid = int(data.split("_")[2])
            removed = self.db.clear_product_stock(pid)
            self._edit_or_send(chat_id, msg_id, is_photo, f"🧹 Cleared {removed} stock items.", kb([[btn("⬅️ Back", callback_data="adm_prods", style="primary")]]))
            return

        if data.startswith("adm_dp_"):
            pid = int(data.split("_")[2])
            self.db.delete_product(pid)
            self._edit_or_send(chat_id, msg_id, is_photo, "🗑️ Product deleted.", kb([[btn("⬅️ Back", callback_data="adm_prods", style="primary")]]))
            return

        if data == "adm_welcome":
            has_img = bool(self.db.get_setting("welcome_image", "").strip())
            self._edit_or_send(
                chat_id,
                msg_id,
                is_photo,
                f"🖼️ <b>Welcome Image & Text</b>\n\nWelcome Image: {'🟢 Set' if has_img else '🔴 Not Set'}\nPlaceholders: <code>{{store_name}}</code>, <code>{{name}}</code>",
                kb([
                    [btn("🖼️ Set Welcome Image", callback_data="adm_wimg_set", style="success"), btn("🗑️ Remove Image", callback_data="adm_wimg_del", style="danger")],
                    [btn("✏️ Edit Welcome Text", callback_data="adm_wtxt_set", style="primary")],
                    [btn("⬅️ Back", callback_data="adm_main")],
                ]),
            )
            return

        if data == "adm_wimg_set":
            self.db.set_state(user_id, "ADM_WELCOME_IMG")
            self.tg.send_message(chat_id, "🖼️ Send the Welcome Photo now (or /cancel):")
            return

        if data == "adm_wimg_del":
            self.db.set_setting("welcome_image", "")
            self.handle_admin_callback(cq_id, chat_id, user_id, msg_id, is_photo, msg, "adm_welcome")
            return

        if data == "adm_wtxt_set":
            self.db.set_state(user_id, "ADM_WELCOME_TXT")
            self.tg.send_message(chat_id, "✏️ Send new Welcome Text (HTML supported, use `{store_name}` and `{name}`):")
            return

        if data == "adm_fj":
            enabled = self.db.get_setting("force_join_enabled", "0") == "1"
            chs = self.db.get_force_channels()
            lines = [f"📢 <b>Force Join Settings</b>\nStatus: {'🟢 ON' if enabled else '🔴 OFF'}\n"]
            rows = [
                [btn("🔴 Turn OFF" if enabled else "🟢 Turn ON", callback_data="adm_fj_toggle", style="danger" if enabled else "success")],
                [btn("➕ Add Channel", callback_data="adm_fj_add", style="primary")],
            ]
            for ch in chs:
                lines.append(f"• {html.escape(ch['title'])} (<code>{html.escape(ch['chat_id'])}</code>)")
                rows.append([btn(f"🗑️ Remove {ch['title']}", callback_data=f"adm_fj_del_{ch['id']}", style="danger")])
            rows.append([btn("⬅️ Back", callback_data="adm_main")])
            self._edit_or_send(chat_id, msg_id, is_photo, "\n".join(lines), kb(rows))
            return

        if data == "adm_fj_toggle":
            cur = self.db.get_setting("force_join_enabled", "0")
            self.db.set_setting("force_join_enabled", "0" if cur == "1" else "1")
            self.handle_admin_callback(cq_id, chat_id, user_id, msg_id, is_photo, msg, "adm_fj")
            return

        if data == "adm_fj_add":
            self.db.set_state(user_id, "ADM_FJ_ADD")
            self.tg.send_message(chat_id, "📢 Make bot Admin in channel, then send:\n<code>@channelusername | Channel Name | https://t.me/channelusername</code>")
            return

        if data.startswith("adm_fj_del_"):
            cid = int(data.split("_")[3])
            self.db.remove_force_channel(cid)
            self.handle_admin_callback(cq_id, chat_id, user_id, msg_id, is_photo, msg, "adm_fj")
            return

        if data == "adm_user":
            self.db.set_state(user_id, "ADM_USER_LOOKUP")
            self.tg.send_message(chat_id, "👤 Send the Telegram User ID to manage:")
            return

        if data.startswith("adm_ubal_"):
            parts = data.split("_")
            tid = int(parts[2])
            op = parts[3]
            self.db.set_state(user_id, "ADM_USER_BAL", {"target_id": tid, "op": op})
            self.tg.send_message(chat_id, f"💰 Enter amount in ₹ to {'add to' if op == 'add' else 'deduct from'} user <code>{tid}</code>:")
            return

        if data.startswith("adm_uban_"):
            tid = int(data.split("_")[2])
            u = self.db.get_user(tid)
            if u:
                new_ban = not bool(u["is_banned"])
                self.db.set_ban(tid, new_ban)
                self._edit_or_send(
                    chat_id, msg_id, is_photo,
                    f"✅ User <code>{tid}</code> is now {'🚫 BANNED' if new_ban else '✅ UNBANNED'}.",
                    kb([[btn("⬅️ Back", callback_data="adm_main", style="primary")]]),
                )
            return

        if data == "adm_bcast":
            self.db.set_state(user_id, "ADM_BROADCAST")
            self.tg.send_message(chat_id, "📣 Send the broadcast message (HTML supported) or /cancel:")
            return

        if data == "adm_settings":
            maint = self.db.get_setting("maintenance_mode", "0") == "1"
            upi_cur = self.db.get_setting("upi_id", "") or "Not Set"
            self._edit_or_send(
                chat_id,
                msg_id,
                is_photo,
                f"⚙️ <b>Bot Settings</b>\n🏦 UPI ID: <code>{html.escape(upi_cur)}</code>\nSelect a setting to update:",
                kb([
                    [btn("🏷️ Store Name", callback_data="adm_set_store_name"), btn("💳 QR & UPI", callback_data="adm_pay_cfg")],
                    [btn("🆘 Support URL", callback_data="adm_set_support_url"), btn("💰 Min Deposit", callback_data="adm_set_min_deposit")],
                    [btn("🎁 Referral %", callback_data="adm_set_referral_percent"), btn(f"🛠️ Maint: {'ON' if maint else 'OFF'}", callback_data="adm_toggle_maint", style="danger" if maint else "success")],
                    [btn("⬅️ Back", callback_data="adm_main", style="primary")],
                ]),
            )
            return

        if data == "adm_toggle_maint":
            cur = self.db.get_setting("maintenance_mode", "0")
            self.db.set_setting("maintenance_mode", "0" if cur == "1" else "1")
            self.handle_admin_callback(cq_id, chat_id, user_id, msg_id, is_photo, msg, "adm_settings")
            return

        if data.startswith("adm_set_"):
            key = data[8:]
            self.db.set_state(user_id, "ADM_SET_VALUE", {"key": key})
            hint = " (e.g. `@yourchannel` or `-1001234567890` — make bot Admin first!)" if key == "log_channel_id" else ""
            if key == "bulk_product_id":
                hint = " (`0` for all products, or a specific Product ID)"
            elif key == "upi_id":
                hint = " (e.g. `yourname@ybl` or `yourname@ptyes`)"
            self.tg.send_message(chat_id, f"✏️ Enter new value for <code>{key}</code>{hint}:")
            return

        if data == "adm_backup":
            try:
                with open(self.db.db_path, "rb") as f:
                    raw = f.read()
                fname = f"ayush_shop_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
                self.tg.send_document(chat_id, raw, fname, caption="💾 <b>Database Backup</b>")
            except Exception as e:
                self.tg.send_message(chat_id, f"❌ Backup failed: {e}")
            return

    # --- Polling Loop ---
    def run(self) -> None:
        me = self.tg.get_me()
        if not me.get("ok"):
            logger.error(f"Failed to authenticate bot token: {me}")
            return
        logger.info(f"AYUSH SHOP BOT started as @{self.tg.bot_username} | Owner: {OWNER_ID}")

        offset = 0
        while self.running:
            try:
                updates = self.tg.get_updates(offset=offset)
                for upd in updates:
                    offset = max(offset, int(upd["update_id"]) + 1)
                    threading.Thread(target=self.handle_update, args=(upd,), daemon=True).start()
            except KeyboardInterrupt:
                logger.info("Stopping bot...")
                self.running = False
                break
            except Exception as e:
                logger.error(f"Polling error: {e}")
                time.sleep(3)


if __name__ == "__main__":
    bot = AyushShopBot(BOT_TOKEN, DB_PATH)
    bot.run()
