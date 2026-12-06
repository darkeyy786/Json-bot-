#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
  DARK VAULT STORE TELEGRAM BOT (Clean Production Edition)
  - Compatible with: Pydroid 3 (Android), Termux, Linux, Windows, macOS
  - Dependencies: requests  (pip install requests)
  - Features:
    * Clean 1 / 1 / 2 / 1 Official Colored Button Layout (primary/success/danger)
    * Direct ZapUPI "Pay Now" Checkout Link + Automatic Background Approval
    * Atomic One-Time Stock System (FIFO DB removal on purchase - zero duplicates)
    * Multi-Message Stock Adding during Product Creation & Restock (type 'done')
    * Custom Welcome Image + Welcome Text
    * Multi-Channel Force Join System
    * Complete Owner/Admin Panel (Products, Stock, Users, Broadcast, Backup)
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
from typing import Any, Dict, List, Optional, Tuple

try:
    import requests
except ImportError:
    print("[ERROR] 'requests' library missing! Run: pip install requests")
    sys.exit(1)

# =============================================================================
# 1. CONFIGURATION
# =============================================================================
BOT_TOKEN = "9116488119:AAGSferhG7L8GGhnJzTmJQAJwfu723eb-4E"
OWNER_ID = 9271598391
ZAPUPI_API_KEY = "zap56e92bc812c66cb08342405da8ad7ad4"

# ZapUPI API Endpoints
ZAPUPI_CREATE_ORDER_URL = "https://pay.zapupi.com/api/create-order"
ZAPUPI_STATUS_URLS = [
    "https://pay.zapupi.com/api/order-status",
    "https://pay.zapupi.com/api/check-order-status",
    "https://pay.zapupi.com/api/check-status",
]

# Database & Logging
BASE_DIR = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
DB_PATH = os.path.join(BASE_DIR, "darkvault_store.db")
LOG_PATH = os.path.join(BASE_DIR, "bot.log")

# Timing Settings
POLL_TIMEOUT = 25
AUTO_VERIFY_INTERVAL_SEC = 6
ORDER_EXPIRE_MINUTES = 15

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOG_PATH, encoding="utf-8"),
    ],
)
logger = logging.getLogger("ZapUPIStoreBot")


# =============================================================================
# 2. TELEGRAM BOT API CLIENT (OFFICIAL COLORED BUTTONS)
# =============================================================================
def btn(
    text: str,
    callback_data: Optional[str] = None,
    url: Optional[str] = None,
    style: Optional[str] = None,
) -> Dict[str, Any]:
    """
    InlineKeyboardButton with official Telegram Bot API styles:
      - "primary" -> Blue
      - "success" -> Green
      - "danger"  -> Red
    """
    b: Dict[str, Any] = {"text": text}
    if style in ("primary", "success", "danger"):
        b["style"] = style
    if callback_data is not None:
        b["callback_data"] = callback_data[:64]
    elif url is not None:
        b["url"] = url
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
        chat_id: int,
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
# 3. DATABASE LAYER (THREAD-SAFE SQLITE WITH ATOMIC STOCK REMOVAL)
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
                payment_url TEXT DEFAULT '',
                utr TEXT DEFAULT '',
                chat_id INTEGER DEFAULT NULL,
                message_id INTEGER DEFAULT NULL,
                created_at TEXT NOT NULL,
                paid_at TEXT DEFAULT NULL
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

        defaults = {
            "store_name": "Dark Vault Store",
            "welcome_image": "",
            "welcome_text": (
                "💎 <b>ᴡᴇʟᴄᴏᴍᴇ ᴛᴏ {store_name}</b>\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                "👋 <i>Hello, {name}</i> ✨\n\n"
                "<blockquote>"
                "💳 <b>ᴘᴀʏᴍᴇɴᴛ:</b> Instant UPI Auto-Approval\n"
                "⚡ <b>ᴅᴇʟɪᴠᴇʀʏ:</b> Ultra-Fast 1-Click Delivery\n"
                "🛡️ <b>ꜱᴛᴏᴄᴋ:</b> 100% Fresh One-Time Accounts"
                "</blockquote>\n"
                "👇 <b>Choose an option below to begin:</b>"
            ),
            "support_url": "https://t.me/",
            "min_deposit": "10",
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
    def ensure_user(self, user_id: int, username: str = "", full_name: str = "") -> sqlite3.Row:
        now = datetime.now().isoformat(timespec="seconds")
        with self.lock:
            row = self.conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
            if row:
                self.conn.execute(
                    "UPDATE users SET username = ?, full_name = ? WHERE user_id = ?",
                    (username or "", full_name or "", user_id),
                )
                return self.conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()

            is_admin = 1 if user_id == OWNER_ID else 0
            self.conn.execute(
                "INSERT INTO users (user_id, username, full_name, is_admin, joined_at) VALUES (?, ?, ?, ?, ?)",
                (user_id, username or "", full_name or "", is_admin, now),
            )
            return self.conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()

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
        """Thread-safe atomic append to user's pending stock queue (preserves 1-2-3 order, zero duplicates)."""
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
        """Atomic FIFO purchase: pops 1 stock item and permanently deletes it from DB."""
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

                # Permanently remove the item from stock DB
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
                }
            except Exception as e:
                try:
                    self.conn.execute("ROLLBACK")
                except Exception:
                    pass
                logger.error(f"atomic_purchase error: {e}")
                return False, f"Transaction error: {e}", None

    def get_user_orders(self, user_id: int, limit: int = 10) -> List[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(
                "SELECT * FROM orders WHERE user_id = ? ORDER BY id DESC LIMIT ?", (user_id, limit)
            ).fetchall()

    # --- Deposits (ZapUPI Direct Checkout) ---
    def create_deposit(self, order_id: str, user_id: int, amount: float, payment_url: str = "") -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with self.lock:
            self.conn.execute(
                "INSERT INTO deposits (order_id, user_id, amount, status, payment_url, created_at) VALUES (?, ?, ?, 'PENDING', ?, ?)",
                (order_id, user_id, round(amount, 2), payment_url, now),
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

    def get_pending_deposits(self) -> List[sqlite3.Row]:
        cutoff = (datetime.now() - timedelta(minutes=ORDER_EXPIRE_MINUTES)).isoformat(timespec="seconds")
        with self.lock:
            self.conn.execute(
                "UPDATE deposits SET status = 'EXPIRED' WHERE status = 'PENDING' AND created_at < ?",
                (cutoff,),
            )
            return self.conn.execute("SELECT * FROM deposits WHERE status = 'PENDING' ORDER BY id ASC").fetchall()

    def approve_deposit_atomic(self, order_id: str, utr: str = "") -> Tuple[bool, Optional[Dict[str, Any]]]:
        now = datetime.now().isoformat(timespec="seconds")
        with self.lock:
            try:
                self.conn.execute("BEGIN IMMEDIATE")
                dep = self.conn.execute("SELECT * FROM deposits WHERE order_id = ?", (order_id,)).fetchone()
                if not dep or dep["status"] != "PENDING":
                    self.conn.execute("ROLLBACK")
                    return False, None

                cur = self.conn.execute(
                    "UPDATE deposits SET status = 'PAID', utr = ?, paid_at = ? WHERE order_id = ? AND status = 'PENDING'",
                    (utr, now, order_id),
                )
                if cur.rowcount != 1:
                    self.conn.execute("ROLLBACK")
                    return False, None

                amount = float(dep["amount"])
                user_id = int(dep["user_id"])

                self.conn.execute(
                    "UPDATE users SET balance = ROUND(balance + ?, 2), total_deposited = ROUND(total_deposited + ?, 2) WHERE user_id = ?",
                    (amount, amount, user_id),
                )
                u = self.conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()

                self.conn.execute("COMMIT")
                return True, {
                    "order_id": order_id,
                    "user_id": user_id,
                    "amount": amount,
                    "new_balance": float(u["balance"]) if u else amount,
                    "utr": utr,
                    "chat_id": dep["chat_id"],
                    "message_id": dep["message_id"],
                }
            except Exception as e:
                try:
                    self.conn.execute("ROLLBACK")
                except Exception:
                    pass
                logger.error(f"approve_deposit_atomic error: {e}")
                return False, None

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

    # --- Analytics ---
    def get_stats(self) -> Dict[str, Any]:
        today_prefix = datetime.now().strftime("%Y-%m-%d")
        with self.lock:
            total_users = self.conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            today_users = self.conn.execute("SELECT COUNT(*) FROM users WHERE joined_at LIKE ?", (f"{today_prefix}%",)).fetchone()[0]
            total_orders = self.conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
            total_sales = self.conn.execute("SELECT COALESCE(SUM(price_paid), 0) FROM orders").fetchone()[0]
            total_deposits = self.conn.execute("SELECT COALESCE(SUM(amount), 0) FROM deposits WHERE status='PAID'").fetchone()[0]
            today_deposits = self.conn.execute(
                "SELECT COALESCE(SUM(amount), 0) FROM deposits WHERE status='PAID' AND paid_at LIKE ?",
                (f"{today_prefix}%",),
            ).fetchone()[0]
            total_stock = self.conn.execute("SELECT COUNT(*) FROM stock_items").fetchone()[0]
            return {
                "total_users": total_users,
                "today_users": today_users,
                "total_orders": total_orders,
                "total_sales": float(total_sales),
                "total_deposits": float(total_deposits),
                "today_deposits": float(today_deposits),
                "total_stock": total_stock,
            }


# =============================================================================
# 4. ZAPUPI GATEWAY CLIENT (DIRECT PAY LINK + MULTI-FORMAT STATUS CHECK)
# =============================================================================
class ZapUPIClient:
    def __init__(self, api_key: str):
        self.api_key = api_key
        self.session = requests.Session()

    def create_order(self, order_id: str, amount: float) -> Dict[str, Any]:
        payload = {
            "zap_key": self.api_key,
            "order_id": str(order_id),
            "amount": f"{amount:.2f}" if amount % 1 != 0 else str(int(amount)),
        }
        try:
            resp = self.session.post(
                ZAPUPI_CREATE_ORDER_URL,
                json=payload,
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                timeout=20,
            )
            data = resp.json()
            nested = data.get("data") or data.get("result") or {}
            if not isinstance(nested, dict):
                nested = {}

            payment_url = (
                data.get("payment_url")
                or nested.get("payment_url")
                or data.get("url")
                or nested.get("url")
                or data.get("pay_url")
                or nested.get("pay_url")
                or ""
            )
            status_val = str(data.get("status", "")).lower()
            is_ok = (status_val in ("true", "success", "1", "ok", "created") or data.get("status") is True) and bool(payment_url)
            if not is_ok and payment_url.startswith(("http://", "https://")):
                is_ok = True

            return {
                "ok": is_ok,
                "payment_url": payment_url,
                "raw": data,
                "error": data.get("message") or data.get("error") or ("No payment_url returned" if not payment_url else ""),
            }
        except Exception as e:
            logger.error(f"ZapUPI create_order error: {e}")
            return {"ok": False, "error": str(e), "payment_url": ""}

    def check_order_status(self, order_id: str) -> Dict[str, Any]:
        payload = {"zap_key": self.api_key, "order_id": str(order_id)}
        for url in ZAPUPI_STATUS_URLS:
            for use_json in (True, False):
                try:
                    if use_json:
                        resp = self.session.post(
                            url,
                            json=payload,
                            headers={"Content-Type": "application/json", "Accept": "application/json"},
                            timeout=15,
                        )
                    else:
                        resp = self.session.post(url, data=payload, timeout=15)

                    if resp.status_code == 404:
                        break
                    data = resp.json()
                    nested = data.get("data") or data.get("result") or {}
                    if not isinstance(nested, dict):
                        nested = {}

                    logger.info(f"ZapUPI status [{order_id}] raw: {data}")
                    utr = str(
                        nested.get("utr")
                        or data.get("utr")
                        or nested.get("txn_id")
                        or data.get("txn_id")
                        or nested.get("bank_ref")
                        or ""
                    ).strip()

                    # Strict transaction status extraction:
                    # Top-level data["status"] == "SUCCESS" often means API call succeeded, NOT payment!
                    if nested:
                        raw_txn_status = (
                            nested.get("txn_status")
                            or nested.get("payment_status")
                            or nested.get("order_status")
                            or nested.get("status")
                            or ""
                        )
                    else:
                        raw_txn_status = (
                            data.get("txn_status")
                            or data.get("payment_status")
                            or data.get("order_status")
                            or ""
                        )
                        if not raw_txn_status:
                            top_s = str(data.get("status") or "").strip().upper()
                            # Only trust top-level "COMPLETED"/"PAID"/"TXN_SUCCESS" OR "SUCCESS" with a real UTR
                            if top_s in ("COMPLETED", "PAID", "TXN_SUCCESS", "APPROVED", "SETTLED"):
                                raw_txn_status = top_s
                            elif top_s == "SUCCESS" and utr:
                                raw_txn_status = "SUCCESS"

                    txn_status = str(raw_txn_status or "PENDING").strip().upper()
                    paid = txn_status in ("SUCCESS", "COMPLETED", "PAID", "TXN_SUCCESS", "APPROVED", "SETTLED")
                    if paid:
                        return {"paid": True, "status": txn_status, "utr": utr, "raw": data}
                    # If endpoint responded cleanly with non-404 JSON, no need to retry form-encoded on same URL
                    if resp.status_code == 200 and data:
                        break
                except Exception as e:
                    logger.debug(f"ZapUPI status [{url}] error: {e}")
        return {"paid": False, "status": "PENDING", "utr": ""}


def parse_stock_items(raw_text: str, from_file: bool = False) -> List[str]:
    """
    Parse stock items without breaking multi-line JSONs or multi-line account blocks:
      - Valid JSON message -> 1 item
      - Blocks separated by blank lines or '---' -> 1 item per block
      - Normal Telegram message -> 1 item (preserves multi-line format)
      - Uploaded .txt file without blank lines -> 1 item per line
    """
    txt = (raw_text or "").strip()
    if not txt:
        return []
    # 1. Single valid JSON object/array -> always 1 item
    try:
        json.loads(txt)
        return [txt]
    except Exception:
        pass
    # 2. Multiple blocks separated by blank line or ---
    if re.search(r"\n\s*\n|\n---+\n", txt):
        blocks = [b.strip() for b in re.split(r"\n\s*\n|\n---+\n", txt) if b.strip()]
        if blocks:
            return blocks
    # 3. Uploaded .txt file with single-line items
    if from_file:
        return [ln.strip() for ln in txt.splitlines() if ln.strip()]
    # 4. Single Telegram message = 1 complete stock item
    return [txt]


# =============================================================================
# 5. BOT ENGINE
# =============================================================================
class StoreBot:
    def __init__(self, token: str, zapupi_key: str, db_path: str):
        self.tg = TelegramClient(token)
        self.zap = ZapUPIClient(zapupi_key)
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

    # --- Main Menu (Strict 1 / 1 / 2 / 1 Layout) ---
    def build_main_menu_markup(self, user_id: int) -> Dict[str, Any]:
        support_url = self.db.get_setting("support_url", "https://t.me/")
        if not support_url.startswith(("http://", "https://", "tg://")):
            support_url = "https://t.me/"
        rows = [
            [btn("🛍️ Buy Products", callback_data="menu_shop", style="primary")],      # Row 1: 1
            [btn("💰 Deposit Balance", callback_data="menu_deposit", style="success")], # Row 2: 1
            [                                                                           # Row 3: 2
                btn("📦 My Orders", callback_data="menu_orders", style="primary"),
                btn("💳 My Balance", callback_data="menu_balance"),
            ],
            [btn("🆘 Support", url=support_url)],                                       # Row 4: 1
        ]
        if self.db.is_admin(user_id):
            rows[-1].append(btn("👑 Admin Panel", callback_data="adm_main", style="danger"))
        return kb(rows)

    def send_main_menu(
        self, chat_id: int, user_id: int, full_name: str, edit_msg_id: Optional[int] = None, is_photo_msg: bool = False
    ) -> None:
        store_name = html.escape(self.db.get_setting("store_name", "Dark Vault Store"))
        tpl = self.db.get_setting("welcome_text")
        text = tpl.format(store_name=store_name, name=html.escape(full_name or "Friend"))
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

    # --- Storefront ---
    def show_shop(self, chat_id: int, user_id: int, msg_id: Optional[int] = None, is_photo: bool = False) -> None:
        products = self.db.get_products(active_only=True)
        u = self.db.get_user(user_id)
        bal = float(u["balance"]) if u else 0.0

        if not products:
            text = "🛍️ <b>ᴅᴀʀᴋ ᴠᴀᴜʟᴛ ꜱᴛᴏʀᴇ</b>\n\n😔 No products added yet. Check back soon!"
            markup = kb([[btn("⬅️ Back to Menu", callback_data="menu_home", style="primary")]])
        else:
            lines = [f"🛍️ <b>ᴅᴀʀᴋ ᴠᴀᴜʟᴛ ꜱᴛᴏʀᴇ</b>  |  💳 Balance: <b>₹{bal:.2f}</b>\n", "Select a product below:\n"]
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

    # --- Deposit Flow (Direct ZapUPI Checkout Link — No QR) ---
    def show_deposit_menu(self, chat_id: int, msg_id: Optional[int] = None, is_photo: bool = False) -> None:
        min_dep = float(self.db.get_setting("min_deposit", "10"))
        text = (
            "💳 <b>ᴅᴇᴘᴏꜱɪᴛ ʙᴀʟᴀɴᴄᴇ • ᴜᴘɪ ᴛʀᴀɴꜱᴀᴄᴛɪᴏɴ</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "<blockquote>"
            "⚡ <b>ɪɴꜱᴛᴀɴᴛ ᴜᴘɪ:</b> Direct Secure Checkout\n"
            "🤖 <b>ᴀᴜᴛᴏ-ᴄʀᴇᴅɪᴛ:</b> Balance Added Automatically"
            "</blockquote>\n"
            f"💵 <b>ᴍɪɴɪᴍᴜᴍ ᴅᴇᴘᴏꜱɪᴛ:</b> <code>₹{min_dep:.0f}</code>\n\n"
            "👇 <b>Select an amount or tap Custom Amount:</b>"
        )
        markup = kb([
            [btn("₹10", callback_data="dep_10", style="primary"), btn("₹50", callback_data="dep_50", style="primary"), btn("₹100", callback_data="dep_100", style="primary")],
            [btn("₹200", callback_data="dep_200", style="primary"), btn("₹500", callback_data="dep_500", style="primary"), btn("₹1000", callback_data="dep_1000", style="primary")],
            [btn("✏️ Custom Amount", callback_data="dep_custom", style="success"), btn("⬅️ Main Menu", callback_data="menu_home", style="danger")],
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

        order_id = f"ORD_{user_id}_{int(time.time()) % 100000}"
        res = self.zap.create_order(order_id, amount)
        if not res.get("ok") or not res.get("payment_url"):
            err = html.escape(str(res.get("error") or "Gateway error"))
            self.tg.send_message(
                chat_id,
                f"❌ <b>Could not create UPI transaction!</b>\nReason: <code>{err}</code>",
                reply_markup=kb([[btn("🔄 Retry", callback_data="menu_deposit", style="primary")]]),
            )
            return

        payment_url = res["payment_url"]
        self.db.create_deposit(order_id, user_id, amount, payment_url=payment_url)

        text = (
            f"💳 <b>ᴜᴘɪ ᴛʀᴀɴꜱᴀᴄᴛɪᴏɴ — ₹{amount:.2f}</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🆔 <b>ᴏʀᴅᴇʀ ɪᴅ:</b> <code>{order_id}</code>\n"
            f"🔗 <b>ᴄʜᴇᴄᴋᴏᴜᴛ:</b> <a href=\"{html.escape(payment_url)}\">Open Secure UPI Payment</a>\n\n"
            "<blockquote>"
            "👇 Tap <b>Pay Now</b> below to complete your UPI payment.\n"
            "🤖 Balance is credited <b>automatically</b> within seconds after payment."
            "</blockquote>\n"
            f"⏳ <i>Valid for {ORDER_EXPIRE_MINUTES} minutes</i>"
        )
        rows = [
            [btn(f"💳 Pay Now — ₹{amount:.0f}", url=payment_url, style="success")],
            [
                btn("🔄 Verify Payment", callback_data=f"ver_{order_id}", style="primary"),
                btn("❌ Cancel", callback_data=f"can_{order_id}", style="danger"),
            ],
        ]
        sent = self.tg.send_message(chat_id, text, reply_markup=kb(rows))
        if sent.get("ok"):
            self.db.attach_deposit_message(order_id, chat_id, sent["result"]["message_id"])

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
            f"✅ <b>Payment Approved Automatically!</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🆔 <b>Order ID:</b> <code>{oid}</code>\n"
            f"🧾 <b>UTR/Ref:</b> <code>{html.escape(utr)}</code>\n"
            f"💰 <b>Added:</b> ₹{amt:.2f}\n"
            f"💳 <b>New Balance:</b> ₹{bal:.2f}",
            reply_markup=kb([
                [btn("🛍️ Buy Products Now", callback_data="menu_shop", style="success")],
                [btn("🏠 Main Menu", callback_data="menu_home", style="primary")],
            ]),
        )

        self.tg.send_message(
            OWNER_ID,
            f"🔔 <b>New UPI Transaction!</b>\n"
            f"👤 User: <code>{uid}</code>\n"
            f"💰 Amount: <b>₹{amt:.2f}</b>\n"
            f"🆔 Order: <code>{oid}</code>\n"
            f"🧾 UTR: <code>{html.escape(utr)}</code>",
        )

    # --- Background Auto-Approval Worker ---
    def start_auto_verifier(self) -> None:
        def _worker() -> None:
            logger.info("ZapUPI Auto-Approval background thread started.")
            while self.running:
                try:
                    pending = self.db.get_pending_deposits()
                    for dep in pending:
                        if not self.running:
                            break
                        res = self.zap.check_order_status(dep["order_id"])
                        if res.get("paid"):
                            ok, info = self.db.approve_deposit_atomic(dep["order_id"], utr=res.get("utr", ""))
                            if ok and info:
                                self.complete_deposit_notification(info)
                except Exception as e:
                    logger.error(f"Auto-verifier loop error: {e}")
                time.sleep(AUTO_VERIFY_INTERVAL_SEC)

        threading.Thread(target=_worker, daemon=True, name="ZapUPIAutoVerifier").start()

    # --- Admin Panel ---
    def show_admin_panel(self, chat_id: int, msg_id: Optional[int] = None, is_photo: bool = False) -> None:
        st = self.db.get_stats()
        fj_on = self.db.get_setting("force_join_enabled", "0") == "1"
        maint_on = self.db.get_setting("maintenance_mode", "0") == "1"
        text = (
            "👑 <b>ᴅᴀʀᴋ ᴠᴀᴜʟᴛ • ᴀᴅᴍɪɴ ᴘᴀɴᴇʟ</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"👥 <b>Users:</b> {st['total_users']} (Today: +{st['today_users']})\n"
            f"📦 <b>Available Stock:</b> {st['total_stock']} items\n"
            f"🛒 <b>Total Orders:</b> {st['total_orders']} (₹{st['total_sales']:.2f})\n"
            f"💰 <b>Deposits:</b> ₹{st['total_deposits']:.2f} (Today: ₹{st['today_deposits']:.2f})\n"
            f"🔒 <b>Force Join:</b> {'🟢 ON' if fj_on else '🔴 OFF'}  |  🛠️ <b>Maint:</b> {'🟠 ON' if maint_on else '🟢 OFF'}"
        )
        markup = kb([
            [btn("➕ Add Product", callback_data="adm_add_prod", style="success"), btn("📥 Add Stock", callback_data="adm_add_stock", style="success")],
            [btn("📦 Manage Products", callback_data="adm_prods", style="primary"), btn("🖼️ Welcome Media", callback_data="adm_welcome", style="primary")],
            [btn("📢 Force Join", callback_data="adm_fj", style="primary"), btn("👤 Manage User", callback_data="adm_user", style="primary")],
            [btn("📣 Broadcast", callback_data="adm_bcast", style="danger"), btn("⚙️ Settings", callback_data="adm_settings")],
            [btn("💾 Backup DB", callback_data="adm_backup", style="success"), btn("🏠 Main Menu", callback_data="menu_home")],
        ])
        self._edit_or_send(chat_id, msg_id, is_photo, text, markup)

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

        u_row = self.db.ensure_user(user_id, username, full_name)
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
            self.handle_fsm_input(chat_id, user_id, msg, text, state, data)
            return

        ok, missing = self.check_force_join(user_id)
        if not ok:
            self.send_force_join_prompt(chat_id, missing)
            return
        self.send_main_menu(chat_id, user_id, full_name)

    def _finalize_stock_queue(self, chat_id: int, user_id: int, data: Dict[str, Any]) -> None:
        """Save all queued multi-message stock items to DB when admin sends 'done'."""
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
        self, chat_id: int, user_id: int, msg: Dict[str, Any], text: str, state: str, data: Dict[str, Any]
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

        if not self.db.is_admin(user_id):
            self.db.clear_state(user_id)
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
            self.db.set_setting(key, text)
            self.db.clear_state(user_id)
            self.tg.send_message(
                chat_id,
                f"✅ Setting <code>{key}</code> updated!",
                reply_markup=kb([[btn("⚙️ Settings", callback_data="adm_settings", style="primary")]]),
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

        u_row = self.db.ensure_user(user_id, user.get("username", ""), full_name)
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

        self.tg.answer_callback_query(cq_id)

        if data == "menu_home":
            self.db.clear_state(user_id)
            self.send_main_menu(chat_id, user_id, full_name, edit_msg_id=msg_id, is_photo_msg=is_photo)
            return

        if data == "menu_shop":
            self.show_shop(chat_id, user_id, msg_id=msg_id, is_photo=is_photo)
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
                        [btn("💰 Deposit Balance", callback_data="menu_deposit", style="success")],
                        [btn("⬅️ Back to Store", callback_data="menu_shop", style="primary")],
                    ]),
                )
                return

            self.tg.edit_message_text(
                chat_id,
                msg_id,
                f"🎉 <b>Purchase Successful!</b>\n"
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

        if data.startswith("ver_"):
            oid = data[4:]
            dep = self.db.get_deposit(oid)
            if not dep:
                self.tg.send_message(chat_id, "❌ Order not found.")
                return
            if dep["status"] == "PAID":
                self.tg.send_message(chat_id, "✅ This order is already approved and credited!")
                return
            res = self.zap.check_order_status(oid)
            if res.get("paid"):
                ok, info = self.db.approve_deposit_atomic(oid, utr=res.get("utr", ""))
                if ok and info:
                    self.complete_deposit_notification(info)
            else:
                self.tg.send_message(
                    chat_id,
                    "⏳ <b>Payment not confirmed yet.</b>\nIf you just completed your UPI payment, wait 5–10 seconds — auto-approval will credit it automatically!",
                )
            return

        if data.startswith("can_"):
            oid = data[4:]
            if self.db.cancel_deposit(oid, user_id):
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
                f"🛒 <b>Total Spent:</b> ₹{u_row['total_spent']:.2f}",
                kb([
                    [btn("💰 Deposit Balance", callback_data="menu_deposit", style="success")],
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

        if data.startswith("adm_") and self.db.is_admin(user_id):
            self.handle_admin_callback(chat_id, user_id, msg_id, is_photo, data)

    def handle_admin_callback(self, chat_id: int, user_id: int, msg_id: int, is_photo: bool, data: str) -> None:
        if data == "adm_main":
            self.show_admin_panel(chat_id, msg_id=msg_id, is_photo=is_photo)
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
                "• Send multiple messages, multi-line text, or <code>.txt</code> files.\n"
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
                f"{p['emoji']} <b>{html.escape(p['name'])}</b>\n💰 Price: ₹{p['price']:.2f}\n📊 Stock: {p['stock_count']}",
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
            self.handle_admin_callback(chat_id, user_id, msg_id, is_photo, "adm_welcome")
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
            self.handle_admin_callback(chat_id, user_id, msg_id, is_photo, "adm_fj")
            return

        if data == "adm_fj_add":
            self.db.set_state(user_id, "ADM_FJ_ADD")
            self.tg.send_message(chat_id, "📢 Make bot Admin in channel, then send:\n<code>@channelusername | Channel Name | https://t.me/channelusername</code>")
            return

        if data.startswith("adm_fj_del_"):
            cid = int(data.split("_")[3])
            self.db.remove_force_channel(cid)
            self.handle_admin_callback(chat_id, user_id, msg_id, is_photo, "adm_fj")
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
            self._edit_or_send(
                chat_id,
                msg_id,
                is_photo,
                "⚙️ <b>Bot Settings</b>\nSelect a setting to update:",
                kb([
                    [btn("🏷️ Store Name", callback_data="adm_set_store_name"), btn("🆘 Support URL", callback_data="adm_set_support_url")],
                    [btn("💰 Min Deposit", callback_data="adm_set_min_deposit"), btn(f"🛠️ Maint: {'ON' if maint else 'OFF'}", callback_data="adm_toggle_maint", style="danger" if maint else "success")],
                    [btn("⬅️ Back", callback_data="adm_main", style="primary")],
                ]),
            )
            return

        if data == "adm_toggle_maint":
            cur = self.db.get_setting("maintenance_mode", "0")
            self.db.set_setting("maintenance_mode", "0" if cur == "1" else "1")
            self.handle_admin_callback(chat_id, user_id, msg_id, is_photo, "adm_settings")
            return

        if data.startswith("adm_set_"):
            key = data[8:]
            self.db.set_state(user_id, "ADM_SET_VALUE", {"key": key})
            self.tg.send_message(chat_id, f"✏️ Enter new value for <code>{key}</code>:")
            return

        if data == "adm_backup":
            try:
                with open(self.db.db_path, "rb") as f:
                    raw = f.read()
                fname = f"zapupi_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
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
        logger.info(f"Bot started as @{self.tg.bot_username} | Owner: {OWNER_ID}")
        self.start_auto_verifier()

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
    bot = StoreBot(BOT_TOKEN, ZAPUPI_API_KEY, DB_PATH)
    bot.run()
