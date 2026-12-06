# -*- coding: utf-8 -*-
"""
مدیریت شبکه مجال - نسخه سرور
----------------------------------
این برنامه یک سرور شبکه داخلی (LAN) است که:
  - کاربران را مدیریت می‌کند (تعریف، فعال/غیرفعال، حذف، تایید ثبت‌نام)
  - واحدها/گروه‌های سازمانی را مدیریت می‌کند
  - دسترسی به پوشه‌های عمومی/مشترک/شخصی را کنترل می‌کند
  - به درخواست‌های کلاینت‌های داخل شبکه پاسخ می‌دهد

نکته امنیتی مهم:
  این برنامه فقط تعیین می‌کند هر کاربر «چه پوشه‌ای را ببیند». فایل‌های واقعی
  باید روی یک پوشه اشتراکی شبکه (Shared Folder) باشند که از قبل در شبکه
  به اشتراک گذاشته شده است. برای امنیت کامل، پیشنهاد می‌شود دسترسی NTFS/Share
  ویندوزی هم با همین ساختار واحدها/کاربران هماهنگ شود.
"""

import socket
import threading
import sqlite3
import json
import hashlib
import secrets
import os
import sys
import datetime
import queue

import tkinter as tk
from tkinter import ttk, messagebox, filedialog

import customtkinter as ctk
from ui_common import *

# ================== تنظیمات ==================
HOST = "0.0.0.0"
PORT = 5050

BASE_DIR = os.path.dirname(os.path.abspath(sys.argv[0]))
DB_FILE = os.path.join(BASE_DIR, "majal.db")
PERSONAL_ROOT = os.path.join(BASE_DIR, "PersonalFolders")

os.makedirs(PERSONAL_ROOT, exist_ok=True)

db_lock = threading.RLock()
ACTIVE = {"n": 0}


# ================== ابزارهای رمز عبور ==================
def hash_password(password, salt=None):
    if salt is None:
        salt = secrets.token_hex(8)
    h = hashlib.sha256((salt + password).encode("utf-8")).hexdigest()
    return f"{salt}${h}"


def verify_password(password, stored):
    try:
        salt, h = stored.split("$")
    except ValueError:
        return False
    return hashlib.sha256((salt + password).encode("utf-8")).hexdigest() == h


# ================== دیتابیس ==================
def get_conn():
    conn = sqlite3.connect(DB_FILE, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_conn()
    c = conn.cursor()
    c.execute("""CREATE TABLE IF NOT EXISTS units (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT UNIQUE NOT NULL
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        full_name TEXT,
        role TEXT DEFAULT 'user',
        unit_id INTEGER,
        status TEXT DEFAULT 'pending',
        created_at TEXT
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS folders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        path TEXT NOT NULL,
        ftype TEXT NOT NULL
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS folder_access (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        folder_id INTEGER NOT NULL,
        user_id INTEGER,
        unit_id INTEGER
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT
    )""")
    conn.commit()

    # ساخت کاربر مدیر پیش‌فرض در اولین اجرا
    c.execute("SELECT * FROM users WHERE username=?", ("admin",))
    if not c.fetchone():
        pw = hash_password("admin123")
        c.execute(
            "INSERT INTO users (username,password,full_name,role,status,created_at) VALUES (?,?,?,?,?,?)",
            ("admin", pw, "مدیر سیستم", "admin", "active", datetime.datetime.now().isoformat()),
        )
        conn.commit()
    conn.close()


def get_setting(key, default=None):
    with db_lock:
        conn = get_conn()
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        conn.close()
    return row["value"] if row else default


def set_setting(key, value):
    with db_lock:
        conn = get_conn()
        conn.execute("INSERT OR REPLACE INTO settings (key,value) VALUES (?,?)", (key, value))
        conn.commit()
        conn.close()


def ensure_personal_folder(username):
    """ریشه پوشه‌های شخصی از تنظیمات خوانده می‌شود. بهتر است مسیر شبکه‌ای (UNC) باشد
    تا کلاینت‌ها هم به آن دسترسی داشته باشند."""
    root = get_setting("personal_root", PERSONAL_ROOT)
    path = os.path.join(root, username)
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        pass
    return path


# ================== پروتکل شبکه (پیام با طول مشخص) ==================
def send_msg(conn, obj):
    data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    conn.sendall(len(data).to_bytes(4, "big") + data)


def recv_exact(conn, n):
    buf = b""
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            return None
        buf += chunk
    return buf


def recv_msg(conn):
    header = recv_exact(conn, 4)
    if not header:
        return None
    length = int.from_bytes(header, "big")
    data = recv_exact(conn, length)
    if data is None:
        return None
    return json.loads(data.decode("utf-8"))


# ================== منطق دسترسی ==================
def get_accessible_folders(user):
    with db_lock:
        conn = get_conn()
        c = conn.cursor()
        result = []

        # پوشه‌های عمومی: همه کاربران فعال می‌بینند
        c.execute("SELECT * FROM folders WHERE ftype='public'")
        for row in c.fetchall():
            result.append({"id": row["id"], "name": row["name"], "path": row["path"], "type": "عمومی"})

        # پوشه‌های مشترک: فقط کاربران/واحدهای مجاز
        c.execute(
            """SELECT DISTINCT f.* FROM folders f
               JOIN folder_access fa ON fa.folder_id = f.id
               WHERE f.ftype='shared' AND (fa.user_id=? OR (fa.unit_id IS NOT NULL AND fa.unit_id=?))""",
            (user["id"], user["unit_id"]),
        )
        for row in c.fetchall():
            result.append({"id": row["id"], "name": row["name"], "path": row["path"], "type": "مشترک"})

        conn.close()

    # پوشه شخصی: همیشه فقط برای خود کاربر
    personal_path = ensure_personal_folder(user["username"])
    result.append({"id": 0, "name": "پوشه شخصی من", "path": personal_path, "type": "شخصی"})

    return result


# ================== مدیریت اتصال هر کلاینت ==================
class ClientHandler(threading.Thread):
    def __init__(self, conn, addr, log_func, on_change):
        super().__init__(daemon=True)
        self.conn = conn
        self.addr = addr
        self.log = log_func
        self.on_change = on_change
        self.user = None

    def run(self):
        self.log(f"اتصال جدید از {self.addr}")
        ACTIVE["n"] += 1
        try:
            while True:
                msg = recv_msg(self.conn)
                if msg is None:
                    break
                resp = self.handle(msg)
                send_msg(self.conn, resp)
        except Exception as e:
            self.log(f"خطا در ارتباط با {self.addr}: {e}")
        finally:
            self.conn.close()
            ACTIVE["n"] = max(0, ACTIVE["n"] - 1)
            self.log(f"قطع اتصال {self.addr}")

    def handle(self, msg):
        cmd = msg.get("cmd")

        if cmd == "ping":
            return {"ok": True}

        if cmd == "register":
            return self.do_register(msg)

        if cmd == "login":
            return self.do_login(msg)

        if cmd == "logout":
            self.user = None
            return {"ok": True}

        if cmd == "list_folders":
            if not self.user:
                return {"ok": False, "error": "ابتدا وارد شوید"}
            return {"ok": True, "data": get_accessible_folders(self.user)}

        return {"ok": False, "error": "دستور نامعتبر"}

    def do_register(self, msg):
        username = (msg.get("username") or "").strip()
        password = msg.get("password") or ""
        full_name = (msg.get("full_name") or "").strip()

        if not username or not password:
            return {"ok": False, "error": "نام کاربری و رمز عبور الزامی است"}

        with db_lock:
            conn = get_conn()
            c = conn.cursor()
            c.execute("SELECT id FROM users WHERE username=?", (username,))
            if c.fetchone():
                conn.close()
                return {"ok": False, "error": "این نام کاربری قبلا ثبت شده است"}

            pw = hash_password(password)
            c.execute(
                "INSERT INTO users (username,password,full_name,role,status,created_at) VALUES (?,?,?,?,?,?)",
                (username, pw, full_name, "user", "pending", datetime.datetime.now().isoformat()),
            )
            conn.commit()
            conn.close()

        self.on_change()
        return {"ok": True, "message": "درخواست ثبت‌نام ارسال شد. منتظر تایید مدیر بمانید."}

    def do_login(self, msg):
        self.user = None
        username = (msg.get("username") or "").strip()
        password = msg.get("password") or ""

        with db_lock:
            conn = get_conn()
            c = conn.cursor()
            c.execute("SELECT * FROM users WHERE username=?", (username,))
            row = c.fetchone()
            conn.close()

        if not row:
            return {"ok": False, "error": "نام کاربری یافت نشد"}

        if not verify_password(password, row["password"]):
            return {"ok": False, "error": "رمز عبور اشتباه است"}

        if row["status"] == "pending":
            return {"ok": False, "error": "حساب شما هنوز توسط مدیر تایید نشده است"}

        if row["status"] == "disabled":
            return {"ok": False, "error": "حساب شما غیرفعال شده است"}

        self.user = {
            "id": row["id"],
            "username": row["username"],
            "full_name": row["full_name"],
            "role": row["role"],
            "unit_id": row["unit_id"],
        }
        return {"ok": True, "data": self.user}


# ================== سرور شبکه ==================
class NetworkServer:
    def __init__(self, log_func, on_change):
        self.log = log_func
        self.on_change = on_change
        self.sock = None
        self.running = False
        self.thread = None

    def start(self):
        if self.running:
            return
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((HOST, PORT))
        self.sock.listen(20)
        self.running = True
        self.thread = threading.Thread(target=self.accept_loop, daemon=True)
        self.thread.start()
        self.log(f"سرور روی پورت {PORT} روشن شد.")

    def accept_loop(self):
        while self.running:
            try:
                conn, addr = self.sock.accept()
            except OSError:
                break
            ClientHandler(conn, addr, self.log, self.on_change).start()

    def stop(self):
        if not self.running:
            return
        self.running = False
        try:
            self.sock.close()
        except Exception:
            pass
        self.log("سرور متوقف شد.")




# ================== رابط گرافیکی پنل مدیریت ==================
class ServerApp:
    def __init__(self):
        init_db()
        self.log_queue = queue.Queue()
        self.dirty = False
        self.admin = None
        self.fail_count = 0
        self.locked_until = 0
        self.net = NetworkServer(self.queue_log, self.on_net_change)

        ctk.set_appearance_mode("light")
        self.root = ctk.CTk()
        self.root.title("مدیریت شبکه مجال | پنل مدیریت سرور")
        self.root.geometry("1200x740")
        self.root.minsize(1000, 640)
        setup_style(self.root)

        try:
            self.net.start()
        except OSError as e:
            messagebox.showerror("خطا", f"امکان راه‌اندازی سرور نبود (پورت {PORT} اشغال است؟):\n{e}")

        self.show_login()
        self.root.after(400, self.poll)
        self.root.mainloop()

    # ---------- کمکی ----------
    def db(self):
        with db_lock:
            return get_conn()

    def queue_log(self, text):
        stamp = datetime.datetime.now().strftime("%H:%M:%S")
        self.log_queue.put(f"[{stamp}] {text}")

    def on_net_change(self):
        self.dirty = True

    def poll(self):
        lines = []
        while not self.log_queue.empty():
            lines.append(self.log_queue.get())
        if self.admin and hasattr(self, "log_box"):
            if lines:
                self.log_box.configure(state="normal")
                for ln in lines:
                    self.log_box.insert("end", ln + "\n")
                self.log_box.see("end")
                self.log_box.configure(state="disabled")
            if self.dirty:
                self.dirty = False
                self.refresh_all()
            self.update_dashboard()
        self.root.after(1500, self.poll)

    def clear(self):
        for w in self.root.winfo_children():
            w.destroy()
        for attr in ("log_box",):
            if hasattr(self, attr):
                delattr(self, attr)

    # ================== صفحه ورود مدیر ==================
    def show_login(self):
        self.clear()
        self.admin = None
        self.root.configure(fg_color=C["navy"])
        wrap = ctk.CTkFrame(self.root, fg_color=C["navy"], corner_radius=0)
        wrap.pack(fill="both", expand=True)

        box = ctk.CTkFrame(wrap, fg_color=C["card"], corner_radius=22, width=420, height=520)
        box.place(relx=0.5, rely=0.5, anchor="center")
        box.pack_propagate(False)

        ctk.CTkLabel(box, text="🌐", font=font(34), width=74, height=74, corner_radius=37,
                     fg_color=C["primary"], text_color="white").pack(pady=(34, 10))
        ctk.CTkLabel(box, text="مدیریت شبکه مجال", font=font(20, "bold"),
                     text_color=C["text"]).pack()
        ctk.CTkLabel(box, text="ورود امن مدیر سیستم به پنل سرور", font=font(11),
                     text_color=C["muted"]).pack(pady=(2, 10))

        form = ctk.CTkFrame(box, fg_color="transparent")
        form.pack(fill="x", padx=36)
        self.l_user = field(form, "نام کاربری مدیر", "admin")
        self.l_pass = field(form, "رمز عبور", "••••••••", show="•")
        self.l_msg = ctk.CTkLabel(form, text="", font=font(11), text_color=C["danger"])
        self.l_msg.pack(pady=(10, 0))
        btn(form, "ورود به پنل مدیریت", self.admin_login, "primary", width=348, height=44).pack(pady=(6, 0))
        self.l_user.focus()
        self.root.bind("<Return>", lambda e: self.admin_login())

        ctk.CTkLabel(wrap, text="سرور روی پورت {} در حال گوش‌دادن به کلاینت‌هاست".format(PORT),
                     font=font(10), text_color="#8EA6D3").pack(side="bottom", pady=14)

    def admin_login(self):
        now = datetime.datetime.now().timestamp()
        if now < self.locked_until:
            self.l_msg.configure(text=f"ورودهای ناموفق زیاد؛ {int(self.locked_until - now)} ثانیه صبر کنید")
            return
        username = self.l_user.get().strip()
        password = self.l_pass.get()
        conn = self.db()
        row = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        conn.close()
        ok = bool(row) and verify_password(password, row["password"]) \
            and row["role"] == "admin" and row["status"] == "active"
        if not ok:
            self.fail_count += 1
            if self.fail_count >= 5:
                self.locked_until = now + 30
                self.fail_count = 0
            self.l_msg.configure(text="نام کاربری یا رمز عبور مدیر اشتباه است")
            self.queue_log(f"تلاش ناموفق ورود به پنل مدیریت با نام «{username}»")
            return
        self.fail_count = 0
        self.admin = dict(row)
        self.root.unbind("<Return>")
        self.queue_log(f"مدیر «{username}» وارد پنل شد.")
        self.build_main()

    # ================== چارچوب اصلی ==================
    def build_main(self):
        self.clear()
        self.root.configure(fg_color=C["bg"])
        items = [
            ("dashboard", "داشبورد", "🏠"),
            ("pending", "درخواست‌های ثبت‌نام", "🕓"),
            ("users", "مدیریت کاربران", "👥"),
            ("units", "واحدها", "🏢"),
            ("folders", "پوشه‌ها و دسترسی‌ها", "📁"),
            ("server", "سرور و گزارش‌ها", "🖥"),
        ]
        footer = [("logout", "خروج از پنل", "⏻")]
        self.sidebar = Sidebar(self.root, "مدیریت شبکه مجال", "پنل مدیریت سرور", items, footer, self.show_page)
        self.sidebar.pack(side="right", fill="y")

        self.content = ctk.CTkFrame(self.root, fg_color=C["bg"], corner_radius=0)
        self.content.pack(side="left", fill="both", expand=True)

        top = ctk.CTkFrame(self.content, fg_color=C["card"], corner_radius=0, height=60)
        top.pack(fill="x")
        top.pack_propagate(False)
        ctk.CTkLabel(top, text=f"👤  {self.admin.get('full_name') or self.admin['username']}",
                     font=font(12, "bold"), text_color=C["text"]).pack(side="right", padx=24)
        self.top_status = ctk.CTkLabel(top, text="", font=font(11), text_color=C["success"])
        self.top_status.pack(side="left", padx=24)

        self.area = ctk.CTkFrame(self.content, fg_color=C["bg"], corner_radius=0)
        self.area.pack(fill="both", expand=True, padx=26, pady=20)

        self.pages = {
            "dashboard": self.build_dashboard(),
            "pending": self.build_pending(),
            "users": self.build_users(),
            "units": self.build_units(),
            "folders": self.build_folders(),
            "server": self.build_server(),
        }
        self.refresh_all()
        self.show_page("dashboard")

    def show_page(self, key):
        if key == "logout":
            if messagebox.askyesno("خروج", "از پنل مدیریت خارج می‌شوید؟\n(سرور همچنان برای کلاینت‌ها روشن می‌ماند)"):
                self.queue_log("مدیر از پنل خارج شد.")
                self.show_login()
            return
        for p in self.pages.values():
            p.pack_forget()
        self.pages[key].pack(fill="both", expand=True)
        self.sidebar.select(key)
        self.refresh_all()

    def refresh_all(self):
        if not self.admin:
            return
        self.refresh_pending()
        self.refresh_users()
        self.refresh_units()
        self.refresh_folders()
        self.update_dashboard()

    # ================== داشبورد ==================
    def build_dashboard(self):
        p = ctk.CTkFrame(self.area, fg_color="transparent")
        page_header(p, "داشبورد", "نمای کلی وضعیت شبکه و کاربران").pack(fill="x", pady=(0, 16))

        grid = ctk.CTkFrame(p, fg_color="transparent")
        grid.pack(fill="x")
        self.stats = {}
        defs = [("active", "کاربران فعال", "✅", C["success"]),
                ("pending", "در انتظار تایید", "🕓", C["warn"]),
                ("units", "تعداد واحدها", "🏢", C["primary"]),
                ("folders", "پوشه‌های تعریف‌شده", "📁", C["accent"]),
                ("online", "کلاینت‌های متصل", "🔌", C["navy2"])]
        for i, (k, t, ic, col) in enumerate(defs):
            sc = stat_card(grid, t, 0, ic, col)
            sc.grid(row=i // 3, column=2 - (i % 3), padx=8, pady=8, sticky="nsew")
            self.stats[k] = sc
        for c in range(3):
            grid.grid_columnconfigure(c, weight=1, uniform="s")

        info = card(p)
        info.pack(fill="x", pady=16, padx=8)
        try:
            ip = socket.gethostbyname(socket.gethostname())
        except Exception:
            ip = "نامشخص"
        ctk.CTkLabel(info, text="اطلاعات اتصال کلاینت‌ها", font=font(14, "bold"),
                     text_color=C["text"], anchor="e").pack(fill="x", padx=20, pady=(16, 4))
        ctk.CTkLabel(info, text=f"آدرس سرور:  {ip}        پورت:  {PORT}", font=font(13),
                     text_color=C["primary"], anchor="e").pack(fill="x", padx=20)
        ctk.CTkLabel(info, text="این آدرس را فقط یک‌بار در نرم‌افزار کلاینت هر کامپیوتر وارد کنید؛ ذخیره می‌شود.",
                     font=font(11), text_color=C["muted"], anchor="e").pack(fill="x", padx=20, pady=(2, 16))
        return p

    def update_dashboard(self):
        if not hasattr(self, "stats"):
            return
        try:
            conn = self.db()
            q = lambda s: conn.execute(s).fetchone()[0]
            vals = {
                "active": q("SELECT COUNT(*) FROM users WHERE status='active'"),
                "pending": q("SELECT COUNT(*) FROM users WHERE status='pending'"),
                "units": q("SELECT COUNT(*) FROM units"),
                "folders": q("SELECT COUNT(*) FROM folders"),
                "online": ACTIVE["n"],
            }
            conn.close()
            for k, v in vals.items():
                self.stats[k].value_label.configure(text=str(v))
            if hasattr(self, "top_status"):
                state = "● سرور روشن" if self.net.running else "● سرور متوقف"
                self.top_status.configure(text=state,
                                          text_color=C["success"] if self.net.running else C["danger"])
        except Exception:
            pass

    # ================== درخواست‌های ثبت‌نام ==================
    def build_pending(self):
        p = ctk.CTkFrame(self.area, fg_color="transparent")
        page_header(p, "درخواست‌های ثبت‌نام", "کاربرانی که از نرم‌افزار کلاینت ثبت‌نام کرده‌اند و منتظر تایید شما هستند").pack(fill="x", pady=(0, 12))
        toolbar(p, [("✔ تایید کاربر", self.approve_user, "success"),
                    ("✖ رد درخواست", self.reject_user, "danger"),
                    ("⟳ تازه‌سازی", self.refresh_pending, "ghost")]).pack(fill="x", pady=(0, 10))
        wrap, self.pending_tree = make_table(p, [
            ("id", "شناسه", 70), ("username", "نام کاربری", 180),
            ("full_name", "نام کامل", 220), ("created_at", "تاریخ درخواست", 220)])
        wrap.pack(fill="both", expand=True)
        return p

    def refresh_pending(self):
        conn = self.db()
        rows = conn.execute("SELECT * FROM users WHERE status='pending'").fetchall()
        conn.close()
        fill_table(self.pending_tree, [(r["id"], r["username"], r["full_name"] or "", r["created_at"][:16].replace("T", "  ")) for r in rows])

    def _sel(self, tree, msg="یک ردیف را انتخاب کنید"):
        sel = tree.selection()
        if not sel:
            messagebox.showwarning("توجه", msg)
            return None
        return tree.item(sel[0])["values"]

    def approve_user(self):
        v = self._sel(self.pending_tree, "یک کاربر را انتخاب کنید")
        if not v:
            return
        conn = self.db()
        conn.execute("UPDATE users SET status='active' WHERE id=?", (v[0],))
        conn.commit()
        conn.close()
        self.queue_log(f"ثبت‌نام کاربر «{v[1]}» تایید شد.")
        self.refresh_all()

    def reject_user(self):
        v = self._sel(self.pending_tree, "یک کاربر را انتخاب کنید")
        if not v or not messagebox.askyesno("تایید", f"درخواست «{v[1]}» رد و حذف شود؟"):
            return
        conn = self.db()
        conn.execute("DELETE FROM users WHERE id=?", (v[0],))
        conn.commit()
        conn.close()
        self.queue_log(f"درخواست «{v[1]}» رد شد.")
        self.refresh_all()

    # ================== مدیریت کاربران ==================
    def build_users(self):
        p = ctk.CTkFrame(self.area, fg_color="transparent")
        page_header(p, "مدیریت کاربران", "تعریف، فعال/غیرفعال‌سازی، حذف و تعیین واحد و نقش کاربران").pack(fill="x", pady=(0, 12))
        toolbar(p, [("＋ افزودن کاربر", self.add_user_dialog, "primary"),
                    ("فعال‌سازی", lambda: self.set_status("active"), "success"),
                    ("غیرفعال‌سازی", lambda: self.set_status("disabled"), "ghost"),
                    ("تعیین واحد", self.set_unit_dialog, "accent"),
                    ("رمز عبور", self.change_password, "ghost"),
                    ("🗑 حذف", self.delete_user, "danger")]).pack(fill="x", pady=(0, 10))
        wrap, self.users_tree = make_table(p, [
            ("id", "شناسه", 60), ("username", "نام کاربری", 150), ("full_name", "نام کامل", 190),
            ("role", "نقش", 100), ("unit", "واحد", 150), ("status", "وضعیت", 100)])
        wrap.pack(fill="both", expand=True)
        return p

    def refresh_users(self):
        conn = self.db()
        rows = conn.execute("""SELECT u.*, un.name AS unit_name FROM users u
                               LEFT JOIN units un ON un.id=u.unit_id
                               WHERE u.status!='pending'""").fetchall()
        conn.close()
        st = {"active": "فعال", "disabled": "غیرفعال"}
        rl = {"admin": "مدیر", "user": "کاربر"}
        fill_table(self.users_tree, [(r["id"], r["username"], r["full_name"] or "",
                                      rl.get(r["role"], r["role"]), r["unit_name"] or "—",
                                      st.get(r["status"], r["status"])) for r in rows])

    def add_user_dialog(self):
        d = make_dialog(self.root, "افزودن کاربر جدید", 400, 520)
        f = ctk.CTkFrame(d, fg_color="transparent")
        f.pack(fill="x", padx=28)
        e_user = field(f, "نام کاربری")
        e_name = field(f, "نام کامل")
        e_pass = field(f, "رمز عبور", show="•")
        ctk.CTkLabel(f, text="نقش", font=font(11), text_color=C["muted"], anchor="e").pack(fill="x", pady=(10, 3))
        role = ctk.CTkOptionMenu(f, values=["کاربر", "مدیر"], height=40, font=font(12),
                                 fg_color=C["bg"], button_color=C["primary"], text_color=C["text"])
        role.pack(fill="x")

        def submit():
            username = e_user.get().strip()
            if not username or not e_pass.get():
                messagebox.showerror("خطا", "نام کاربری و رمز عبور الزامی است", parent=d)
                return
            conn = self.db()
            if conn.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone():
                conn.close()
                messagebox.showerror("خطا", "این نام کاربری قبلا استفاده شده", parent=d)
                return
            conn.execute("INSERT INTO users (username,password,full_name,role,status,created_at) VALUES (?,?,?,?,?,?)",
                         (username, hash_password(e_pass.get()), e_name.get().strip(),
                          "admin" if role.get() == "مدیر" else "user", "active",
                          datetime.datetime.now().isoformat()))
            conn.commit()
            conn.close()
            self.queue_log(f"کاربر «{username}» ایجاد شد.")
            self.refresh_all()
            d.destroy()

        btn(d, "ایجاد کاربر", submit, "primary", width=344, height=44).pack(padx=28, pady=22)

    def set_status(self, status):
        v = self._sel(self.users_tree, "یک کاربر را انتخاب کنید")
        if not v:
            return
        if status == "disabled" and v[1] == self.admin["username"]:
            messagebox.showwarning("توجه", "نمی‌توانید حساب خودتان را غیرفعال کنید")
            return
        conn = self.db()
        conn.execute("UPDATE users SET status=? WHERE id=?", (status, v[0]))
        conn.commit()
        conn.close()
        self.queue_log(f"وضعیت «{v[1]}» → {'فعال' if status == 'active' else 'غیرفعال'}")
        self.refresh_all()

    def delete_user(self):
        v = self._sel(self.users_tree, "یک کاربر را انتخاب کنید")
        if not v:
            return
        if v[1] == self.admin["username"]:
            messagebox.showwarning("توجه", "نمی‌توانید حساب خودتان را حذف کنید")
            return
        if not messagebox.askyesno("تایید حذف", f"کاربر «{v[1]}» برای همیشه حذف شود؟"):
            return
        conn = self.db()
        conn.execute("DELETE FROM users WHERE id=?", (v[0],))
        conn.execute("DELETE FROM folder_access WHERE user_id=?", (v[0],))
        conn.commit()
        conn.close()
        self.queue_log(f"کاربر «{v[1]}» حذف شد.")
        self.refresh_all()

    def set_unit_dialog(self):
        v = self._sel(self.users_tree, "یک کاربر را انتخاب کنید")
        if not v:
            return
        conn = self.db()
        units = conn.execute("SELECT id, name FROM units ORDER BY name").fetchall()
        conn.close()
        if not units:
            messagebox.showinfo("توجه", "ابتدا از بخش «واحدها» یک واحد بسازید")
            return
        d = make_dialog(self.root, f"تعیین واحد برای «{v[1]}»", 380, 270)
        names = ["— بدون واحد —"] + [u["name"] for u in units]
        om = ctk.CTkOptionMenu(d, values=names, height=40, font=font(12), fg_color=C["bg"],
                               button_color=C["primary"], text_color=C["text"])
        om.pack(fill="x", padx=28, pady=24)

        def submit():
            uid = next((u["id"] for u in units if u["name"] == om.get()), None)
            conn2 = self.db()
            conn2.execute("UPDATE users SET unit_id=? WHERE id=?", (uid, v[0]))
            conn2.commit()
            conn2.close()
            self.refresh_all()
            d.destroy()
        btn(d, "ثبت", submit, "primary", width=324, height=44).pack(padx=28)

    def change_password(self):
        v = self._sel(self.users_tree, "یک کاربر را انتخاب کنید")
        if not v:
            return
        d = make_dialog(self.root, f"تغییر رمز «{v[1]}»", 380, 300)
        f = ctk.CTkFrame(d, fg_color="transparent")
        f.pack(fill="x", padx=28)
        e1 = field(f, "رمز عبور جدید", show="•")

        def submit():
            if len(e1.get()) < 4:
                messagebox.showerror("خطا", "رمز عبور باید حداقل ۴ کاراکتر باشد", parent=d)
                return
            conn = self.db()
            conn.execute("UPDATE users SET password=? WHERE id=?", (hash_password(e1.get()), v[0]))
            conn.commit()
            conn.close()
            self.queue_log(f"رمز عبور «{v[1]}» تغییر کرد.")
            d.destroy()
        btn(d, "ذخیره رمز جدید", submit, "primary", width=324, height=44).pack(padx=28, pady=20)

    # ================== واحدها ==================
    def build_units(self):
        p = ctk.CTkFrame(self.area, fg_color="transparent")
        page_header(p, "واحدها و گروه‌ها", "واحدهای سازمانی را بسازید؛ دسترسی پوشه‌های مشترک بر اساس واحد تعیین می‌شود").pack(fill="x", pady=(0, 12))

        add = ctk.CTkFrame(p, fg_color="transparent")
        add.pack(fill="x", pady=(0, 10))
        btn(add, "＋ افزودن واحد", self.add_unit, "primary").pack(side="right", padx=4)
        self.unit_entry = entry(add, "نام واحد جدید (مثلا: مالی)", width=280)
        self.unit_entry.pack(side="right", padx=4)
        btn(add, "🗑 حذف واحد", self.delete_unit, "danger").pack(side="left", padx=4)

        both = ctk.CTkFrame(p, fg_color="transparent")
        both.pack(fill="both", expand=True)
        w1, self.units_tree = make_table(both, [("id", "شناسه", 60), ("name", "نام واحد", 220), ("count", "تعداد اعضا", 100)])
        w1.pack(side="right", fill="both", expand=True, padx=(8, 0))
        w2, self.members_tree = make_table(both, [("username", "نام کاربری", 150), ("full_name", "نام کامل", 200)])
        w2.pack(side="left", fill="both", expand=True, padx=(0, 8))
        self.units_tree.bind("<<TreeviewSelect>>", lambda e: self.show_members())
        return p

    def refresh_units(self):
        conn = self.db()
        rows = conn.execute("""SELECT un.id, un.name, COUNT(u.id) AS n FROM units un
                               LEFT JOIN users u ON u.unit_id=un.id GROUP BY un.id ORDER BY un.name""").fetchall()
        conn.close()
        fill_table(self.units_tree, [(r["id"], r["name"], r["n"]) for r in rows])
        fill_table(self.members_tree, [])

    def add_unit(self):
        name = self.unit_entry.get().strip()
        if not name:
            return
        conn = self.db()
        try:
            conn.execute("INSERT INTO units (name) VALUES (?)", (name,))
            conn.commit()
            self.queue_log(f"واحد «{name}» ایجاد شد.")
        except sqlite3.IntegrityError:
            messagebox.showerror("خطا", "این واحد قبلا وجود دارد")
        conn.close()
        self.unit_entry.delete(0, "end")
        self.refresh_all()

    def delete_unit(self):
        v = self._sel(self.units_tree, "یک واحد را انتخاب کنید")
        if not v or not messagebox.askyesno("تایید", f"واحد «{v[1]}» حذف شود؟"):
            return
        conn = self.db()
        conn.execute("DELETE FROM units WHERE id=?", (v[0],))
        conn.execute("UPDATE users SET unit_id=NULL WHERE unit_id=?", (v[0],))
        conn.execute("DELETE FROM folder_access WHERE unit_id=?", (v[0],))
        conn.commit()
        conn.close()
        self.refresh_all()

    def show_members(self):
        sel = self.units_tree.selection()
        if not sel:
            return
        uid = self.units_tree.item(sel[0])["values"][0]
        conn = self.db()
        rows = conn.execute("SELECT username, full_name FROM users WHERE unit_id=?", (uid,)).fetchall()
        conn.close()
        fill_table(self.members_tree, [(r["username"], r["full_name"] or "") for r in rows])

    # ================== پوشه‌ها و دسترسی‌ها ==================
    def build_folders(self):
        p = ctk.CTkFrame(self.area, fg_color="transparent")
        page_header(p, "پوشه‌ها و دسترسی‌ها", "پوشه‌های عمومی برای همه، مشترک برای واحد/کاربران مشخص، و شخصی فقط برای خود فرد").pack(fill="x", pady=(0, 12))

        toolbar(p, [("＋ افزودن پوشه", self.add_folder_dialog, "primary"),
                    ("🔐 مدیریت دسترسی", self.manage_access, "accent"),
                    ("🗑 حذف پوشه", self.delete_folder, "danger")]).pack(fill="x", pady=(0, 10))
        wrap, self.folders_tree = make_table(p, [
            ("id", "شناسه", 60), ("name", "نام پوشه", 200), ("type", "نوع", 100), ("path", "مسیر شبکه", 420)], height=9)
        wrap.pack(fill="both", expand=True)

        pc = card(p)
        pc.pack(fill="x", pady=(14, 0))
        ctk.CTkLabel(pc, text="ریشه پوشه‌های شخصی کاربران", font=font(13, "bold"),
                     text_color=C["text"], anchor="e").pack(fill="x", padx=18, pady=(14, 0))
        ctk.CTkLabel(pc, text="مسیر شبکه‌ای که برای هر کاربر یک زیرپوشه شخصی در آن ساخته می‌شود (مثال: \\\\SERVER\\Share\\Personal). باید برای کلاینت‌ها هم قابل دسترس باشد.",
                     font=font(10), text_color=C["muted"], anchor="e", wraplength=800, justify="right").pack(fill="x", padx=18)
        row = ctk.CTkFrame(pc, fg_color="transparent")
        row.pack(fill="x", padx=18, pady=12)
        btn(row, "ذخیره", self.save_personal_root, "success", width=90).pack(side="left")
        btn(row, "انتخاب...", lambda: self._browse_into(self.personal_entry), "ghost", width=90).pack(side="left", padx=6)
        self.personal_entry = entry(row, "", width=500)
        self.personal_entry.pack(side="right")
        self.personal_entry.insert(0, get_setting("personal_root", PERSONAL_ROOT))
        return p

    def _browse_into(self, ent):
        p = filedialog.askdirectory()
        if p:
            ent.delete(0, "end")
            ent.insert(0, p)

    def save_personal_root(self):
        path = self.personal_entry.get().strip()
        if not path:
            return
        set_setting("personal_root", path)
        self.queue_log(f"ریشه پوشه‌های شخصی: {path}")
        messagebox.showinfo("ذخیره شد", "مسیر ریشه پوشه‌های شخصی ذخیره شد.")

    def refresh_folders(self):
        conn = self.db()
        rows = conn.execute("SELECT * FROM folders").fetchall()
        conn.close()
        tf = {"public": "عمومی", "shared": "مشترک"}
        fill_table(self.folders_tree, [(r["id"], r["name"], tf.get(r["ftype"], r["ftype"]), r["path"]) for r in rows])

    def add_folder_dialog(self):
        d = make_dialog(self.root, "افزودن پوشه", 500, 480)
        f = ctk.CTkFrame(d, fg_color="transparent")
        f.pack(fill="x", padx=28)
        e_name = field(f, "نام نمایشی پوشه")
        ctk.CTkLabel(f, text="مسیر پوشه اشتراکی در شبکه", font=font(11), text_color=C["muted"],
                     anchor="e").pack(fill="x", pady=(10, 3))
        pr = ctk.CTkFrame(f, fg_color="transparent")
        pr.pack(fill="x")
        btn(pr, "انتخاب...", lambda: self._browse_into(e_path), "ghost", width=90, height=40).pack(side="left")
        e_path = entry(pr, "\\\\SERVER\\Share\\Folder", width=330)
        e_path.pack(side="right")
        ctk.CTkLabel(f, text="نوع پوشه", font=font(11), text_color=C["muted"], anchor="e").pack(fill="x", pady=(10, 3))
        tp = ctk.CTkOptionMenu(f, values=["عمومی (همه می‌بینند)", "مشترک (واحد/کاربران مشخص)"], height=40,
                               font=font(12), fg_color=C["bg"], button_color=C["primary"], text_color=C["text"])
        tp.pack(fill="x")

        def submit():
            name, path = e_name.get().strip(), e_path.get().strip()
            if not name or not path:
                messagebox.showerror("خطا", "نام و مسیر الزامی است", parent=d)
                return
            ftype = "public" if tp.get().startswith("عمومی") else "shared"
            conn = self.db()
            conn.execute("INSERT INTO folders (name,path,ftype) VALUES (?,?,?)", (name, path, ftype))
            conn.commit()
            conn.close()
            self.queue_log(f"پوشه «{name}» اضافه شد.")
            self.refresh_all()
            d.destroy()
        btn(d, "ایجاد پوشه", submit, "primary", width=444, height=44).pack(padx=28, pady=22)

    def delete_folder(self):
        v = self._sel(self.folders_tree, "یک پوشه را انتخاب کنید")
        if not v or not messagebox.askyesno("تایید", f"پوشه «{v[1]}» از لیست حذف شود؟\n(فایل‌های واقعی حذف نمی‌شوند)"):
            return
        conn = self.db()
        conn.execute("DELETE FROM folders WHERE id=?", (v[0],))
        conn.execute("DELETE FROM folder_access WHERE folder_id=?", (v[0],))
        conn.commit()
        conn.close()
        self.refresh_all()

    def manage_access(self):
        v = self._sel(self.folders_tree, "یک پوشه را انتخاب کنید")
        if not v:
            return
        if v[2] != "مشترک":
            messagebox.showinfo("توجه", "فقط پوشه‌های «مشترک» نیاز به مدیریت دسترسی دارند.\nعمومی برای همه و شخصی فقط برای خود کاربر است.")
            return
        fid = v[0]
        conn = self.db()
        units = conn.execute("SELECT id, name FROM units ORDER BY name").fetchall()
        users = conn.execute("SELECT id, username, full_name FROM users WHERE status='active' AND role!='admin' ORDER BY username").fetchall()
        ex = conn.execute("SELECT unit_id, user_id FROM folder_access WHERE folder_id=?", (fid,)).fetchall()
        conn.close()
        gu = {e["unit_id"] for e in ex if e["unit_id"]}
        gp = {e["user_id"] for e in ex if e["user_id"]}

        d = make_dialog(self.root, f"دسترسی پوشه «{v[1]}»", 520, 640)
        ctk.CTkLabel(d, text="واحدهایی که به این پوشه دسترسی دارند", font=font(11),
                     text_color=C["muted"], anchor="e").pack(fill="x", padx=28, pady=(10, 2))
        sf1 = ctk.CTkScrollableFrame(d, height=170, fg_color=C["bg"], corner_radius=10)
        sf1.pack(fill="x", padx=28)
        uvars = {}
        for u in units:
            var = tk.BooleanVar(value=u["id"] in gu)
            uvars[u["id"]] = var
            ctk.CTkCheckBox(sf1, text=u["name"], variable=var, font=font(12), text_color=C["text"]).pack(anchor="e", pady=4, padx=8)
        if not units:
            ctk.CTkLabel(sf1, text="هنوز واحدی تعریف نشده", text_color=C["muted"], font=font(11)).pack(pady=10)

        ctk.CTkLabel(d, text="کاربرانی که جداگانه دسترسی دارند (مثلا ۵ نفر مشخص)", font=font(11),
                     text_color=C["muted"], anchor="e").pack(fill="x", padx=28, pady=(14, 2))
        sf2 = ctk.CTkScrollableFrame(d, height=230, fg_color=C["bg"], corner_radius=10)
        sf2.pack(fill="x", padx=28)
        pvars = {}
        for u in users:
            var = tk.BooleanVar(value=u["id"] in gp)
            pvars[u["id"]] = var
            ctk.CTkCheckBox(sf2, text=f"{u['full_name'] or u['username']}  ({u['username']})", variable=var,
                            font=font(12), text_color=C["text"]).pack(anchor="e", pady=4, padx=8)

        def submit():
            c2 = self.db()
            c2.execute("DELETE FROM folder_access WHERE folder_id=?", (fid,))
            for k, var in uvars.items():
                if var.get():
                    c2.execute("INSERT INTO folder_access (folder_id, unit_id) VALUES (?,?)", (fid, k))
            for k, var in pvars.items():
                if var.get():
                    c2.execute("INSERT INTO folder_access (folder_id, user_id) VALUES (?,?)", (fid, k))
            c2.commit()
            c2.close()
            self.queue_log(f"دسترسی پوشه «{v[1]}» به‌روز شد.")
            d.destroy()
        btn(d, "ذخیره دسترسی‌ها", submit, "primary", width=464, height=44).pack(padx=28, pady=18)

    # ================== سرور و گزارش‌ها ==================
    def build_server(self):
        p = ctk.CTkFrame(self.area, fg_color="transparent")