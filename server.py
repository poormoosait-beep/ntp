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
from tkinter import ttk, messagebox, simpledialog, filedialog

# ================== تنظیمات ==================
HOST = "0.0.0.0"
PORT = 5050

BASE_DIR = os.path.dirname(os.path.abspath(sys.argv[0]))
DB_FILE = os.path.join(BASE_DIR, "majal.db")
PERSONAL_ROOT = os.path.join(BASE_DIR, "PersonalFolders")

os.makedirs(PERSONAL_ROOT, exist_ok=True)

db_lock = threading.Lock()


# ================== ابزارهای رمز عبور ==================
def hash_password(password, salt=None):
    if salt is None:
        salt = secrets.token_hex(8)
    h = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 240000).hex()
    return f"pbkdf2${salt}${h}"


def verify_password(password, stored):
    try:
        parts = stored.split("$")
        if len(parts) == 3 and parts[0] == "pbkdf2":
            _, salt, expected = parts
            actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 240000).hex()
            return secrets.compare_digest(actual, expected)
        salt, expected = parts
        actual = hashlib.sha256((salt + password).encode("utf-8")).hexdigest()
        return secrets.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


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
    c.execute("""CREATE TABLE IF NOT EXISTS session_tokens (
        token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL, created_at TEXT NOT NULL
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


def ensure_personal_folder(username):
    path = os.path.join(PERSONAL_ROOT, username)
    os.makedirs(path, exist_ok=True)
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
        self.session_token = None

    def run(self):
        self.log(f"اتصال جدید از {self.addr}")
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
            self.log(f"قطع اتصال {self.addr}")

    def handle(self, msg):
        cmd = msg.get("cmd")

        if cmd == "ping":
            return {"ok": True}

        if cmd == "register":
            return self.do_register(msg)

        if cmd == "login":
            return self.do_login(msg)
        if cmd == "resume":
            return self.do_resume(msg)
        if cmd == "logout":
            return self.do_logout()
        if cmd == "list_folders":
            if not self.user:
                return {"ok": False, "error": "ابتدا وارد شوید"}
            return {"ok": True, "data": get_accessible_folders(self.user)}
        if cmd == "browse_folder":
            if not self.user:
                return {"ok": False, "error": "ابتدا وارد شوید"}
            return self.browse_folder(msg)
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

        if not row["password"].startswith("pbkdf2$"):
            with db_lock:
                conn2 = get_conn()
                conn2.execute("UPDATE users SET password=? WHERE id=?", (hash_password(password), row["id"]))
                conn2.commit()
                conn2.close()
        self.user = {"id": row["id"], "username": row["username"], "full_name": row["full_name"],
                     "role": row["role"], "unit_id": row["unit_id"]}
        self.session_token = secrets.token_urlsafe(40)
        with db_lock:
            conn3 = get_conn()
            conn3.execute("INSERT INTO session_tokens(token_hash,user_id,created_at) VALUES (?,?,?)",
                          (hashlib.sha256(self.session_token.encode()).hexdigest(), row["id"], datetime.datetime.now().isoformat()))
            conn3.commit()
            conn3.close()
        return {"ok": True, "data": self.user, "token": self.session_token}

    def do_resume(self, msg):
        token = (msg.get("token") or "").strip()
        digest = hashlib.sha256(token.encode()).hexdigest()
        with db_lock:
            conn = get_conn()
            row = conn.execute("""SELECT u.* FROM session_tokens t JOIN users u ON u.id=t.user_id
                                  WHERE t.token_hash=? AND u.status='active'""", (digest,)).fetchone()
            conn.close()
        if not row:
            return {"ok": False, "error": "نشست معتبر نیست"}
        self.user = {"id": row["id"], "username": row["username"], "full_name": row["full_name"],
                     "role": row["role"], "unit_id": row["unit_id"]}
        self.session_token = token
        return {"ok": True, "data": self.user}

    def do_logout(self):
        if self.session_token:
            digest = hashlib.sha256(self.session_token.encode()).hexdigest()
            with db_lock:
                conn = get_conn()
                conn.execute("DELETE FROM session_tokens WHERE token_hash=?", (digest,))
                conn.commit()
                conn.close()
        self.user = None
        self.session_token = None
        return {"ok": True}

    def browse_folder(self, msg):
        try:
            folder_id = int(msg.get("folder_id"))
            relative = msg.get("relative_path") or ""
            normalized = relative.replace("\\\\", "/")
            if os.path.isabs(relative) or any(p == ".." for p in normalized.split("/")):
                return {"ok": False, "error": "مسیر درخواستی مجاز نیست"}
            allowed = {int(f["id"]): f for f in get_accessible_folders(self.user)}
            if folder_id not in allowed:
                return {"ok": False, "error": "شما به این پوشه دسترسی ندارید"}
            root_path = os.path.realpath(allowed[folder_id]["path"])
            target = os.path.realpath(os.path.join(root_path, relative))
            if os.path.commonpath([root_path, target]) != root_path or not os.path.isdir(target):
                return {"ok": False, "error": "مسیر پوشه معتبر نیست"}
            items = []
            with os.scandir(target) as entries:
                for entry in entries:
                    try:
                        if entry.is_symlink():
                            continue
                        is_dir = entry.is_dir(follow_symlinks=False)
                        stat = entry.stat(follow_symlinks=False)
                        items.append({"name": entry.name, "is_dir": is_dir, "size": 0 if is_dir else stat.st_size})
                    except OSError:
                        continue
            items.sort(key=lambda x: (not x["is_dir"], x["name"].casefold()))
            return {"ok": True, "data": items}
        except (OSError, ValueError, TypeError) as exc:
            return {"ok": False, "error": f"خواندن پوشه ممکن نیست: {exc}"}


# ================== سرور شبکه ================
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


# ================== رابط گرافیکی مدیریت ==================
class ServerApp:
    def __init__(self):
        init_db()
        self.log_queue = queue.Queue()
        self.net = NetworkServer(self.queue_log, lambda: self.root.after(0, self.refresh_all))

        self.root = tk.Tk()
        self.root.title("مدیریت شبکه مجال - سرور")
        self.root.geometry("920x560")

        self.build_ui()
        self.net.start()
        self.refresh_all()
        self.root.after(300, self.poll_log)
        self.root.mainloop()

    # ---------- کمکی‌های دیتابیس ----------
    def db(self):
        with db_lock:
            return get_conn()

    def queue_log(self, text):
        self.log_queue.put(text)

    def poll_log(self):
        while not self.log_queue.empty():
            line = self.log_queue.get()
            self.log_text.insert(tk.END, line + "\n")
            self.log_text.see(tk.END)
        self.root.after(300, self.poll_log)

    def refresh_all(self):
        self.refresh_pending()
        self.refresh_users()
        self.refresh_units()
        self.refresh_folders()

    # ---------- ساخت رابط ----------
    def build_ui(self):
        nb = ttk.Notebook(self.root)
        nb.pack(fill="both", expand=True)

        self.tab_pending = ttk.Frame(nb)
        self.tab_users = ttk.Frame(nb)
        self.tab_units = ttk.Frame(nb)
        self.tab_folders = ttk.Frame(nb)
        self.tab_server = ttk.Frame(nb)

        nb.add(self.tab_pending, text="کاربران در انتظار تایید")
        nb.add(self.tab_users, text="مدیریت کاربران")
        nb.add(self.tab_units, text="واحدها")
        nb.add(self.tab_folders, text="پوشه‌ها و دسترسی‌ها")
        nb.add(self.tab_server, text="سرور / لاگ")

        self.build_pending_tab()
        self.build_users_tab()
        self.build_units_tab()
        self.build_folders_tab()
        self.build_server_tab()

    # ---------- تب: در انتظار تایید ----------
    def build_pending_tab(self):
        frame = self.tab_pending
        cols = ("id", "username", "full_name", "created_at")
        self.pending_tree = ttk.Treeview(frame, columns=cols, show="headings", height=15)
        headers = {"id": "شناسه", "username": "نام کاربری", "full_name": "نام کامل", "created_at": "تاریخ درخواست"}
        for c in cols:
            self.pending_tree.heading(c, text=headers[c])
            self.pending_tree.column(c, width=160)
        self.pending_tree.pack(fill="both", expand=True, padx=10, pady=10)

        btns = ttk.Frame(frame)
        btns.pack(pady=5)
        ttk.Button(btns, text="تایید کاربر", command=self.approve_user).pack(side="right", padx=5)
        ttk.Button(btns, text="رد درخواست", command=self.reject_user).pack(side="right", padx=5)
        ttk.Button(btns, text="تازه‌سازی", command=self.refresh_pending).pack(side="right", padx=5)

    def refresh_pending(self):
        for i in self.pending_tree.get_children():
            self.pending_tree.delete(i)
        conn = self.db()
        c = conn.cursor()
        c.execute("SELECT * FROM users WHERE status='pending'")
        for row in c.fetchall():
            self.pending_tree.insert("", "end", values=(row["id"], row["username"], row["full_name"], row["created_at"]))
        conn.close()

    def get_selected_pending_id(self):
        sel = self.pending_tree.selection()
        if not sel:
            messagebox.showwarning("توجه", "یک کاربر را انتخاب کنید")
            return None
        return self.pending_tree.item(sel[0])["values"][0]

    def approve_user(self):
        uid = self.get_selected_pending_id()
        if uid is None:
            return
        conn = self.db()
        c = conn.cursor()
        c.execute("UPDATE users SET status='active' WHERE id=?", (uid,))
        conn.commit()
        conn.close()
        self.refresh_pending()
        self.refresh_users()
        self.queue_log(f"کاربر با شناسه {uid} تایید شد.")

    def reject_user(self):
        uid = self.get_selected_pending_id()
        if uid is None:
            return
        if not messagebox.askyesno("تایید", "درخواست این کاربر رد و حذف شود؟"):
            return
        conn = self.db()
        c = conn.cursor()
        c.execute("DELETE FROM users WHERE id=?", (uid,))
        conn.commit()
        conn.close()
        self.refresh_pending()
        self.queue_log(f"درخواست کاربر {uid} رد شد.")

    # ---------- تب: مدیریت کاربران ----------
    def build_users_tab(self):
        frame = self.tab_users
        cols = ("id", "username", "full_name", "role", "unit", "status")
        self.users_tree = ttk.Treeview(frame, columns=cols, show="headings", height=15)
        headers = {"id": "شناسه", "username": "نام کاربری", "full_name": "نام کامل",
                   "role": "نقش", "unit": "واحد", "status": "وضعیت"}
        for c in cols:
            self.users_tree.heading(c, text=headers[c])
            self.users_tree.column(c, width=140)
        self.users_tree.pack(fill="both", expand=True, padx=10, pady=10)

        btns = ttk.Frame(frame)
        btns.pack(pady=5)
        ttk.Button(btns, text="افزودن کاربر", command=self.add_user_dialog).pack(side="right", padx=5)
        ttk.Button(btns, text="فعال‌سازی", command=lambda: self.set_user_status("active")).pack(side="right", padx=5)
        ttk.Button(btns, text="غیرفعال‌سازی", command=lambda: self.set_user_status("disabled")).pack(side="right", padx=5)
        ttk.Button(btns, text="حذف کاربر", command=self.delete_user).pack(side="right", padx=5)
        ttk.Button(btns, text="تعیین واحد", command=self.set_user_unit).pack(side="right", padx=5)
        ttk.Button(btns, text="تغییر رمز عبور", command=self.change_password).pack(side="right", padx=5)
        ttk.Button(btns, text="تازه‌سازی", command=self.refresh_users).pack(side="right", padx=5)

    def refresh_users(self):
        for i in self.users_tree.get_children():
            self.users_tree.delete(i)
        conn = self.db()
        c = conn.cursor()
        c.execute("""SELECT u.*, un.name as unit_name FROM users u
                     LEFT JOIN units un ON un.id = u.unit_id
                     WHERE u.status != 'pending'""")
        for row in c.fetchall():
            status_fa = {"active": "فعال", "disabled": "غیرفعال"}.get(row["status"], row["status"])
            self.users_tree.insert("", "end", values=(
                row["id"], row["username"], row["full_name"] or "",
                row["role"], row["unit_name"] or "-", status_fa))
        conn.close()

    def get_selected_user_id(self):
        sel = self.users_tree.selection()
        if not sel:
            messagebox.showwarning("توجه", "یک کاربر را انتخاب کنید")
            return None
        return self.users_tree.item(sel[0])["values"][0]

    def add_user_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("افزودن کاربر جدید")
        win.geometry("300x260")

        ttk.Label(win, text="نام کاربری:").pack(pady=4)
        e_user = ttk.Entry(win); e_user.pack()
        ttk.Label(win, text="نام کامل:").pack(pady=4)
        e_name = ttk.Entry(win); e_name.pack()
        ttk.Label(win, text="رمز عبور:").pack(pady=4)
        e_pass = ttk.Entry(win, show="*"); e_pass.pack()
        ttk.Label(win, text="نقش:").pack(pady=4)
        role_var = tk.StringVar(value="user")
        ttk.Combobox(win, textvariable=role_var, values=["user", "admin"], state="readonly").pack()

        def submit():
            username = e_user.get().strip()
            password = e_pass.get()
            if not username or not password:
                messagebox.showerror("خطا", "نام کاربری و رمز عبور الزامی است")
                return
            conn = self.db()
            c = conn.cursor()
            c.execute("SELECT id FROM users WHERE username=?", (username,))
            if c.fetchone():
                messagebox.showerror("خطا", "این نام کاربری قبلا استفاده شده")
                conn.close()
                return
            pw = hash_password(password)
            c.execute(
                "INSERT INTO users (username,password,full_name,role,status,created_at) VALUES (?,?,?,?,?,?)",
                (username, pw, e_name.get().strip(), role_var.get(), "active", datetime.datetime.now().isoformat()),
            )
            conn.commit()
            conn.close()
            self.refresh_users()
            self.queue_log(f"کاربر {username} ایجاد شد.")
            win.destroy()

        ttk.Button(win, text="ایجاد کاربر", command=submit).pack(pady=15)

    def set_user_status(self, status):
        uid = self.get_selected_user_id()
        if uid is None:
            return
        conn = self.db()
        c = conn.cursor()
        c.execute("UPDATE users SET status=? WHERE id=?", (status, uid))
        conn.commit()
        conn.close()
        self.refresh_users()
        self.queue_log(f"وضعیت کاربر {uid} به {status} تغییر کرد.")

    def delete_user(self):
        uid = self.get_selected_user_id()
        if uid is None:
            return
        if not messagebox.askyesno("تایید حذف", "این کاربر برای همیشه حذف شود؟"):
            return
        conn = self.db()
        c = conn.cursor()
        c.execute("DELETE FROM users WHERE id=?", (uid,))
        c.execute("DELETE FROM folder_access WHERE user_id=?", (uid,))
        conn.commit()
        conn.close()
        self.refresh_users()
        self.queue_log(f"کاربر {uid} حذف شد.")

    def set_user_unit(self):
        uid = self.get_selected_user_id()
        if uid is None:
            return
        conn = self.db()
        c = conn.cursor()
        c.execute("SELECT id, name FROM units")
        units = c.fetchall()
        conn.close()
        if not units:
            messagebox.showinfo("توجه", "ابتدا از تب «واحدها» یک واحد بسازید")
            return

        win = tk.Toplevel(self.root)
        win.title("تعیین واحد")
        win.geometry("260x120")
        ttk.Label(win, text="واحد مورد نظر را انتخاب کنید:").pack(pady=10)
        names = [u["name"] for u in units]
        var = tk.StringVar(value=names[0])
        ttk.Combobox(win, textvariable=var, values=names, state="readonly").pack()

        def submit():
            unit_id = next(u["id"] for u in units if u["name"] == var.get())
            conn2 = self.db()
            c2 = conn2.cursor()
            c2.execute("UPDATE users SET unit_id=? WHERE id=?", (unit_id, uid))
            conn2.commit()
            conn2.close()
            self.refresh_users()
            win.destroy()

        ttk.Button(win, text="ثبت", command=submit).pack(pady=10)

    def change_password(self):
        uid = self.get_selected_user_id()
        if uid is None:
            return
        new_pass = simpledialog.askstring("تغییر رمز عبور", "رمز عبور جدید:", show="*")
        if not new_pass:
            return
        conn = self.db()
        c = conn.cursor()
        c.execute("UPDATE users SET password=? WHERE id=?", (hash_password(new_pass), uid))
        conn.commit()
        conn.close()
        self.queue_log(f"رمز عبور کاربر {uid} تغییر کرد.")

    # ---------- تب: واحدها ----------
    def build_units_tab(self):
        frame = self.tab_units
        left = ttk.Frame(frame)
        left.pack(side="left", fill="both", expand=True, padx=10, pady=10)

        self.units_list = tk.Listbox(left, height=18)
        self.units_list.pack(fill="both", expand=True)

        btns = ttk.Frame(left)
        btns.pack(pady=5)
        ttk.Entry_var = None
        self.unit_name_entry = ttk.Entry(btns, width=20)
        self.unit_name_entry.pack(side="right", padx=5)
        ttk.Button(btns, text="افزودن واحد", command=self.add_unit).pack(side="right", padx=5)
        ttk.Button(btns, text="حذف واحد", command=self.delete_unit).pack(side="right", padx=5)

        right = ttk.Frame(frame)
        right.pack(side="left", fill="both", expand=True, padx=10, pady=10)
        ttk.Label(right, text="اعضای واحد انتخاب‌شده:").pack()
        self.unit_members_list = tk.Listbox(right, height=18)
        self.unit_members_list.pack(fill="both", expand=True)
        self.units_list.bind("<<ListboxSelect>>", lambda e: self.show_unit_members())

    def refresh_units(self):
        self.units_list.delete(0, tk.END)
        conn = self.db()
        c = conn.cursor()
        c.execute("SELECT * FROM units ORDER BY name")
        self._units_cache = c.fetchall()
        conn.close()
        for u in self._units_cache:
            self.units_list.insert(tk.END, u["name"])

    def add_unit(self):
        name = self.unit_name_entry.get().strip()
        if not name:
            return
        conn = self.db()
        c = conn.cursor()
        try:
            c.execute("INSERT INTO units (name) VALUES (?)", (name,))
            conn.commit()
            self.queue_log(f"واحد «{name}» ایجاد شد.")
        except sqlite3.IntegrityError:
            messagebox.showerror("خطا", "این واحد قبلا وجود دارد")
        conn.close()
        self.unit_name_entry.delete(0, tk.END)
        self.refresh_units()

    def delete_unit(self):
        sel = self.units_list.curselection()
        if not sel:
            return
        unit = self._units_cache[sel[0]]
        if not messagebox.askyesno("تایید", f"واحد «{unit['name']}» حذف شود؟"):
            return
        conn = self.db()
        c = conn.cursor()
        c.execute("DELETE FROM units WHERE id=?", (unit["id"],))
        c.execute("UPDATE users SET unit_id=NULL WHERE unit_id=?", (unit["id"],))
        c.execute("DELETE FROM folder_access WHERE unit_id=?", (unit["id"],))
        conn.commit()
        conn.close()
        self.refresh_units()
        self.refresh_users()

    def show_unit_members(self):
        sel = self.units_list.curselection()
        self.unit_members_list.delete(0, tk.END)
        if not sel:
            return
        unit = self._units_cache[sel[0]]
        conn = self.db()
        c = conn.cursor()
        c.execute("SELECT full_name, username FROM users WHERE unit_id=?", (unit["id"],))
        for row in c.fetchall():
            self.unit_members_list.insert(tk.END, f"{row['full_name'] or row['username']} ({row['username']})")
        conn.close()

    # ---------- تب: پوشه‌ها و دسترسی‌ها ----------
    def build_folders_tab(self):
        frame = self.tab_folders
        cols = ("id", "name", "path", "type")
        self.folders_tree = ttk.Treeview(frame, columns=cols, show="headings", height=15)
        headers = {"id": "شناسه", "name": "نام پوشه", "path": "مسیر شبکه", "type": "نوع"}
        for c in cols:
            self.folders_tree.heading(c, text=headers[c])
        self.folders_tree.column("path", width=300)
        self.folders_tree.pack(fill="both", expand=True, padx=10, pady=10)

        btns = ttk.Frame(frame)
        btns.pack(pady=5)
        ttk.Button(btns, text="افزودن پوشه", command=self.add_folder_dialog).pack(side="right", padx=5)
        ttk.Button(btns, text="حذف پوشه", command=self.delete_folder).pack(side="right", padx=5)
        ttk.Button(btns, text="مدیریت دسترسی", command=self.manage_folder_access).pack(side="right", padx=5)
        ttk.Button(btns, text="تازه‌سازی", command=self.refresh_folders).pack(side="right", padx=5)

    def refresh_folders(self):
        for i in self.folders_tree.get_children():
            self.folders_tree.delete(i)
        conn = self.db()
        c = conn.cursor()
        c.execute("SELECT * FROM folders")
        type_fa = {"public": "عمومی", "shared": "مشترک"}
        for row in c.fetchall():
            self.folders_tree.insert("", "end", values=(row["id"], row["name"], row["path"], type_fa.get(row["ftype"], row["ftype"])))
        conn.close()

    def add_folder_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("افزودن پوشه")
        win.geometry("420x220")

        ttk.Label(win, text="نام پوشه:").pack(pady=4)
        e_name = ttk.Entry(win, width=40); e_name.pack()

        ttk.Label(win, text="مسیر شبکه (مثلا \\\\SERVER\\Share\\Public):").pack(pady=4)
        path_frame = ttk.Frame(win); path_frame.pack()
        e_path = ttk.Entry(path_frame, width=35); e_path.pack(side="right")

        def browse():
            p = filedialog.askdirectory()
            if p:
                e_path.delete(0, tk.END)
                e_path.insert(0, p)
        ttk.Button(path_frame, text="انتخاب...", command=browse).pack(side="right", padx=5)

        ttk.Label(win, text="نوع پوشه:").pack(pady=4)
        type_var = tk.StringVar(value="عمومی")
        ttk.Combobox(win, textvariable=type_var, values=["عمومی", "مشترک"], state="readonly").pack()

        def submit():
            name = e_name.get().strip()
            path = e_path.get().strip()
            if not name or not path:
                messagebox.showerror("خطا", "نام و مسیر الزامی است")
                return
            ftype = "public" if type_var.get() == "عمومی" else "shared"
            conn = self.db()
            c = conn.cursor()
            c.execute("INSERT INTO folders (name, path, ftype) VALUES (?,?,?)", (name, path, ftype))
            conn.commit()
            conn.close()
            self.refresh_folders()
            self.queue_log(f"پوشه «{name}» اضافه شد.")
            win.destroy()

        ttk.Button(win, text="ایجاد", command=submit).pack(pady=15)

    def get_selected_folder(self):
        sel = self.folders_tree.selection()
        if not sel:
            messagebox.showwarning("توجه", "یک پوشه را انتخاب کنید")
            return None
        values = self.folders_tree.item(sel[0])["values"]
        return {"id": values[0], "name": values[1], "path": values[2], "type_fa": values[3]}

    def delete_folder(self):
        f = self.get_selected_folder()
        if not f:
            return
        if not messagebox.askyesno("تایید", f"پوشه «{f['name']}» حذف شود؟ (فایل‌های واقعی حذف نمی‌شوند)"):
            return
        conn = self.db()
        c = conn.cursor()
        c.execute("DELETE FROM folders WHERE id=?", (f["id"],))
        c.execute("DELETE FROM folder_access WHERE folder_id=?", (f["id"],))
        conn.commit()
        conn.close()
        self.refresh_folders()

    def manage_folder_access(self):
        f = self.get_selected_folder()
        if not f:
            return
        if f["type_fa"] != "مشترک":
            messagebox.showinfo("توجه", "فقط پوشه‌های «مشترک» نیاز به مدیریت دسترسی دارند.\nپوشه عمومی برای همه و پوشه شخصی فقط برای خود کاربر است.")
            return

        conn = self.db()
        c = conn.cursor()
        c.execute("SELECT id, name FROM units")
        units = c.fetchall()
        c.execute("SELECT id, username, full_name FROM users WHERE status='active'")
        users = c.fetchall()
        c.execute("SELECT unit_id, user_id FROM folder_access WHERE folder_id=?", (f["id"],))
        existing = c.fetchall()
        conn.close()

        granted_units = {e["unit_id"] for e in existing if e["unit_id"]}
        granted_users = {e["user_id"] for e in existing if e["user_id"]}

        win = tk.Toplevel(self.root)
        win.title(f"دسترسی پوشه: {f['name']}")
        win.geometry("420x450")

        ttk.Label(win, text="واحدهایی که دسترسی دارند:").pack(pady=5)
        unit_frame = ttk.Frame(win); unit_frame.pack(fill="x")
        unit_vars = {}
        for u in units:
            var = tk.BooleanVar(value=u["id"] in granted_units)
            unit_vars[u["id"]] = var
            ttk.Checkbutton(unit_frame, text=u["name"], variable=var).pack(anchor="e")

        ttk.Label(win, text="کاربرانی که به‌صورت جداگانه دسترسی دارند:").pack(pady=5)
        user_frame = ttk.Frame(win); user_frame.pack(fill="both", expand=True)
        canvas_list = tk.Listbox(user_frame, selectmode="multiple", height=12)
        canvas_list.pack(fill="both", expand=True)
        user_ids = []
        for i, u in enumerate(users):
            label = f"{u['full_name'] or u['username']} ({u['username']})"
            canvas_list.insert(tk.END, label)
            user_ids.append(u["id"])
            if u["id"] in granted_users:
                canvas_list.selection_set(i)

        def submit():
            conn2 = self.db()
            c2 = conn2.cursor()
            c2.execute("DELETE FROM folder_access WHERE folder_id=?", (f["id"],))
            for uid, var in unit_vars.items():
                if var.get():
                    c2.execute("INSERT INTO folder_access (folder_id, unit_id) VALUES (?,?)", (f["id"], uid))
            for idx in canvas_list.curselection():
                c2.execute("INSERT INTO folder_access (folder_id, user_id) VALUES (?,?)", (f["id"], user_ids[idx]))
            conn2.commit()
            conn2.close()
            self.queue_log(f"دسترسی پوشه «{f['name']}» به‌روزرسانی شد.")
            win.destroy()

        ttk.Button(win, text="ذخیره دسترسی‌ها", command=submit).pack(pady=10)

    # ---------- تب: سرور / لاگ ----------
    def build_server_tab(self):
        frame = self.tab_server
        info = ttk.Frame(frame)
        info.pack(fill="x", padx=10, pady=10)

        try:
            local_ip = socket.gethostbyname(socket.gethostname())
        except Exception:
            local_ip = "نامشخص"

        self.local_ip = local_ip
        ttk.Label(info, text=f"آدرس IP این سرور: {local_ip}      پورت: {PORT}", font=("Tahoma", 11, "bold")).pack(anchor="e")
        ttk.Label(info, text="مدیر شبکه فایل تنظیمات کلاینت را از این بخش می‌سازد.").pack(anchor="e")
        ttk.Button(info, text="ساخت فایل تنظیمات کلاینت", command=self.export_client_config).pack(anchor="e", pady=6)

        btns = ttk.Frame(frame)
        btns.pack(pady=5)
        ttk.Button(btns, text="توقف سرور", command=self.stop_server).pack(side="right", padx=5)
        ttk.Button(btns, text="شروع مجدد سرور", command=self.start_server).pack(side="right", padx=5)

        self.log_text = tk.Text(frame, height=20)
        self.log_text.pack(fill="both", expand=True, padx=10, pady=10)

    def export_client_config(self):
        target = filedialog.asksaveasfilename(title="ذخیره تنظیمات کلاینت", initialfile="client_config.json",
            defaultextension=".json", filetypes=[("JSON", "*.json")])
        if not target:
            return
        try:
            with open(target, "w", encoding="utf-8") as f:
                json.dump({"server_ip": self.local_ip, "port": PORT}, f, ensure_ascii=False, indent=2)
            messagebox.showinfo("انجام شد", "فایل ساخته شد؛ آن را کنار MajalClient.exe قرار دهید.")
        except OSError as exc:
            messagebox.showerror("خطا", str(exc))

    def stop_server(self):
        self.net.stop()

    def start_server(self):
        try:
            self.net.start()
        except OSError as e:
            messagebox.showerror("خطا", f"امکان راه‌اندازی سرور نبود: {e}")


if __name__ == "__main__":
    ServerApp()