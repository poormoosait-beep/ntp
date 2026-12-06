# -*- coding: utf-8 -*-
"""
مدیریت شبکه مجال - نسخه کلاینت
----------------------------------
- آدرس سرور فقط یک‌بار وارد و ذخیره می‌شود؛ تغییر بعدی آن فقط با نام کاربری و رمز مدیر ممکن است.
- ثبت‌نام / ورود (پس از تایید مدیر)
- پوشه‌های مجاز (عمومی / مشترک / شخصی) داخل خود برنامه باز و مرور می‌شوند؛ Explorer باز نمی‌شود.
"""

import os
import sys
import json
import socket
import shutil
import subprocess
import datetime

import tkinter as tk
from tkinter import messagebox, filedialog

import customtkinter as ctk
from ui_common import *

# ================== ذخیره تنظیمات ==================
CONF_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "MajalNetwork")
CONF_FILE = os.path.join(CONF_DIR, "client.json")


def load_conf():
    try:
        with open(CONF_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_conf(conf):
    try:
        os.makedirs(CONF_DIR, exist_ok=True)
        with open(CONF_FILE, "w", encoding="utf-8") as f:
            json.dump(conf, f, ensure_ascii=False, indent=2)
    except OSError as e:
        messagebox.showerror("خطا", f"ذخیره تنظیمات ممکن نشد:\n{e}")


# ================== پروتکل شبکه (هماهنگ با server.py) ==================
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
    data = recv_exact(conn, int.from_bytes(header, "big"))
    if data is None:
        return None
    return json.loads(data.decode("utf-8"))


def open_connection(ip, port, timeout=4):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    s.connect((ip, port))
    s.settimeout(None)
    return s


# ================== ابزارهای فایل ==================
def within(root, p):
    try:
        r = os.path.normcase(os.path.abspath(root))
        q = os.path.normcase(os.path.abspath(p))
        return os.path.commonpath([r, q]) == r
    except ValueError:
        return False


def same_path(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def human_size(n):
    for unit in ("بایت", "کیلوبایت", "مگابایت", "گیگابایت"):
        if n < 1024 or unit == "گیگابایت":
            return f"{n:.0f} {unit}" if unit == "بایت" else f"{n:.1f} {unit}"
        n /= 1024


def open_file(path):
    try:
        if os.name == "nt":
            os.startfile(path)  # noqa
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception as e:
        messagebox.showerror("خطا", f"باز کردن فایل ممکن نبود:\n{e}")


# ================== صفحه مرورگر فایل (داخل برنامه) ==================
class FilesPage(ctk.CTkFrame):
    TYPE_STYLE = {"عمومی": ("🌍", C["accent"]), "مشترک": ("👥", C["primary"]), "شخصی": ("🔒", C["warn"])}

    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.roots = []
        self.root_item = None
        self.path = None
        self.iid_map = {}

        page_header(self, "پوشه‌های شبکه", "پوشه‌هایی که به آن‌ها دسترسی دارید؛ داخل همین برنامه باز می‌شوند").pack(fill="x", pady=(0, 12))
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True)
        self.roots_frame = ctk.CTkScrollableFrame(body, fg_color="transparent")
        self.browser = ctk.CTkFrame(body, fg_color="transparent")
        self.build_browser()
        self.load_roots()

    # ---------- ریشه‌ها ----------
    def load_roots(self):
        resp = self.app.request("list_folders")
        self.roots = resp["data"] if resp and resp.get("ok") else []
        if resp and not resp.get("ok"):
            messagebox.showerror("خطا", resp.get("error", "خطای نامشخص"))
        self.show_roots()

    def show_roots(self):
        self.browser.pack_forget()
        self.root_item = None
        for w in self.roots_frame.winfo_children():
            w.destroy()
        self.roots_frame.pack(fill="both", expand=True)
        if not self.roots:
            ctk.CTkLabel(self.roots_frame, text="هنوز پوشه‌ای برای شما تعریف نشده است.",
                         font=font(13), text_color=C["muted"]).pack(pady=60)
            return
        for c in range(3):
            self.roots_frame.grid_columnconfigure(c, weight=1, uniform="r")
        for i, item in enumerate(self.roots):
            icon, color = self.TYPE_STYLE.get(item["type"], ("📁", C["primary"]))
            cd = card(self.roots_frame)
            cd.grid(row=i // 3, column=2 - (i % 3), padx=8, pady=8, sticky="nsew")
            ctk.CTkLabel(cd, text=icon, font=font(26), width=56, height=56, corner_radius=16,
                         fg_color=color, text_color="white").pack(anchor="e", padx=16, pady=(16, 8))
            ctk.CTkLabel(cd, text=item["name"], font=font(14, "bold"), text_color=C["text"],
                         anchor="e", wraplength=240, justify="right").pack(fill="x", padx=16)
            ctk.CTkLabel(cd, text=f"دسترسی {item['type']}", font=font(10), text_color=color,
                         anchor="e").pack(fill="x", padx=16, pady=(2, 6))
            btn(cd, "باز کردن", lambda it=item: self.open_root(it), "primary", width=120, height=34).pack(
                anchor="e", padx=16, pady=(4, 16))

    def open_root(self, item):
        if not os.path.isdir(item["path"]):
            messagebox.showwarning(
                "پوشه در دسترس نیست",
                "این پوشه از روی این کامپیوتر قابل دسترس نیست.\n"
                "مطمئن شوید به شبکه داخلی و پوشه اشتراکی دسترسی دارید.")
            return
        self.root_item = item
        self.roots_frame.pack_forget()
        self.browser.pack(fill="both", expand=True)
        self.browse(item["path"])

    # ---------- مرورگر ----------
    def build_browser(self):
        bar = ctk.CTkFrame(self.browser, fg_color="transparent")
        bar.pack(fill="x", pady=(0, 8))
        for text, cmd, kind in [("🏠 پوشه‌ها", self.show_roots, "ghost"),
                                ("⬆ بالا", self.go_up, "ghost"),
                                ("⟳", lambda: self.refresh(), "ghost"),
                                ("＋ پوشه جدید", self.new_folder, "accent"),
                                ("⇪ افزودن فایل", self.add_files, "primary")]:
            btn(bar, text, cmd, kind, width=60 if text == "⟳" else 120, height=36).pack(side="right", padx=3)
        self.search = entry(bar, "جستجو در این پوشه...", width=220)
        self.search.pack(side="left")
        self.search.bind("<KeyRelease>", lambda e: self.refresh())

        self.crumb = ctk.CTkLabel(self.browser, text="", font=font(12, "bold"), text_color=C["primary"],
                                  anchor="e", fg_color=C["card"], corner_radius=10, height=38)
        self.crumb.pack(fill="x", pady=(0, 8))

        wrap, self.tree = make_table(self.browser, [
            ("name", "نام", 380), ("kind", "نوع", 100), ("size", "اندازه", 120), ("mtime", "آخرین تغییر", 160)], height=16)
        wrap.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", self.on_open)
        self.tree.bind("<Return>", self.on_open)

        self.status = ctk.CTkLabel(self.browser, text="", font=font(10), text_color=C["muted"], anchor="e")
        self.status.pack(fill="x", pady=(6, 0))

    def browse(self, path):
        self.path = path
        self.search.delete(0, "end")
        self.refresh()

    def refresh(self):
        if not self.path or not self.root_item:
            return
        rel = os.path.relpath(self.path, self.root_item["path"])
        parts = [self.root_item["name"]] + ([] if rel == "." else rel.replace("/", "\\").split("\\"))
        self.crumb.configure(text="   ‹   ".join(reversed(parts)) + "   ")

        self.iid_map = {}
        for i in self.tree.get_children():
            self.tree.delete(i)
        q = self.search.get().strip().casefold()
        try:
            entries = list(os.scandir(self.path))
        except PermissionError:
            self.status.configure(text="⛔ شما به این پوشه دسترسی ندارید", text_color=C["danger"])
            return
        except OSError as e:
            self.status.configure(text=f"خطا در خواندن پوشه: {e}", text_color=C["danger"])
            return

        def is_dir(e):
            try:
                return e.is_dir()
            except OSError:
                return False

        entries.sort(key=lambda e: (not is_dir(e), e.name.casefold()))
        count = 0
        for e in entries:
            if q and q not in e.name.casefold():
                continue
            d = is_dir(e)
            try:
                st = e.stat()
                size = "" if d else human_size(st.st_size)
                mt = datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y/%m/%d  %H:%M")
            except OSError:
                size, mt = "", ""
            kind = "پوشه" if d else (os.path.splitext(e.name)[1][1:].upper() or "فایل")
            iid = self.tree.insert("", "end", values=(("📁  " if d else "📄  ") + e.name, kind, size, mt),
                                   tags=("odd",) if count % 2 else ())
            self.iid_map[iid] = (e.path, d)
            count += 1
        self.status.configure(text=f"{count} مورد", text_color=C["muted"])

    def on_open(self, event=None):
        is_click = event is not None and getattr(event.type, "name", str(event.type)) == "ButtonPress"
        iid = self.tree.identify_row(event.y) if is_click else None
        if not iid:
            sel = self.tree.selection()
            iid = sel[0] if sel else None
        if not iid or iid not in self.iid_map:
            return
        path, d = self.iid_map[iid]
        if d:
            if within(self.root_item["path"], path):
                self.browse(path)
        else:
            open_file(path)

    def go_up(self):
        if not self.path:
            return
        if same_path(self.path, self.root_item["path"]):
            self.show_roots()
            return
        parent = os.path.dirname(os.path.abspath(self.path))
        if within(self.root_item["path"], parent):
            self.browse(parent)
        else:
            self.show_roots()

    def new_folder(self):
        d = make_dialog(self, "پوشه جدید", 380, 270)
        f = ctk.CTkFrame(d, fg_color="transparent")
        f.pack(fill="x", padx=28)
        e = field(f, "نام پوشه")

        def submit():
            name = e.get().strip()
            if not name or any(ch in name for ch in '\\/:*?"<>|'):
                messagebox.showerror("خطا", "نام پوشه معتبر نیست", parent=d)
                return
            try:
                os.mkdir(os.path.join(self.path, name))
            except OSError as ex:
                messagebox.showerror("خطا", f"ساخت پوشه ممکن نشد:\n{ex}", parent=d)
                return
            d.destroy()
            self.refresh()
        btn(d, "ایجاد", submit, "primary", width=324, height=44).pack(padx=28, pady=20)

    def add_files(self):
        files = filedialog.askopenfilenames(title="فایل‌هایی که می‌خواهید به این پوشه اضافه شوند")
        if not files:
            return
        for src in files:
            dst = os.path.join(self.path, os.path.basename(src))
            if os.path.exists(dst) and not messagebox.askyesno("فایل تکراری", f"«{os.path.basename(src)}» وجود دارد. جایگزین شود؟"):
                continue
            try:
                shutil.copy2(src, dst)
            except OSError as ex:
                messagebox.showerror("خطا", f"کپی «{os.path.basename(src)}» ممکن نشد:\n{ex}")
        self.refresh()


# ================== صفحه تنظیمات ==================
class SettingsPage(ctk.CTkFrame):
    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        page_header(self, "تنظیمات", "اطلاعات اتصال و حساب کاربری").pack(fill="x", pady=(0, 14))

        c1 = card(self)
        c1.pack(fill="x", pady=6)
        ctk.CTkLabel(c1, text="اتصال به سرور", font=font(14, "bold"), text_color=C["text"],
                     anchor="e").pack(fill="x", padx=20, pady=(16, 6))
        ip, port = app.conf.get("server_ip", "—"), app.conf.get("server_port", "—")
        ctk.CTkLabel(c1, text=f"آدرس ذخیره‌شده:   {ip}   :   {port}", font=font(13), text_color=C["primary"],
                     anchor="e").pack(fill="x", padx=20)
        ctk.CTkLabel(c1, text="برای ایمنی، تغییر آدرس سرور فقط با نام کاربری و رمز مدیر سیستم ممکن است.",
                     font=font(11), text_color=C["muted"], anchor="e").pack(fill="x", padx=20, pady=(4, 10))
        btn(c1, "🔐 تغییر آدرس سرور (مدیر)", lambda: app.admin_server_dialog(self, None), "accent",
            width=230).pack(anchor="e", padx=20, pady=(0, 18))

        c2 = card(self)
        c2.pack(fill="x", pady=6)
        u = app.user or {}
        ctk.CTkLabel(c2, text="حساب کاربری", font=font(14, "bold"), text_color=C["text"],
                     anchor="e").pack(fill="x", padx=20, pady=(16, 6))
        ctk.CTkLabel(c2, text=f"نام:  {u.get('full_name') or '—'}", font=font(12), text_color=C["text"],
                     anchor="e").pack(fill="x", padx=20)
        ctk.CTkLabel(c2, text=f"نام کاربری:  {u.get('username', '—')}", font=font(12), text_color=C["text"],
                     anchor="e").pack(fill="x", padx=20, pady=(2, 16))


# ================== برنامه اصلی ==================
class ClientApp:
    def __init__(self):
        ctk.set_appearance_mode("light")
        self.root = ctk.CTk()
        self.root.title("مدیریت شبکه مجال")
        self.root.geometry("1150x720")
        self.root.minsize(960, 620)
        setup_style(self.root)

        self.conf = load_conf()
        self.sock = None
        self.user = None
        self.last_error = ""

        self.root.after(100, self.start)
        self.root.mainloop()

    # ---------- شبکه ----------
    def connect(self):
        try:
            self.sock = open_connection(self.conf["server_ip"], int(self.conf["server_port"]))
            return True
        except Exception as e:
            self.sock = None
            self.last_error = str(e)
            return False

    def close_sock(self):
        try:
            if self.sock:
                self.sock.close()
        except Exception:
            pass
        self.sock = None

    def request(self, cmd, **kwargs):
        if not self.sock and not self.connect():
            messagebox.showerror("خطای ارتباط", f"اتصال به سرور برقرار نشد:\n{self.last_error}")
            return None
        try:
            send_msg(self.sock, dict(cmd=cmd, **kwargs))
            resp = recv_msg(self.sock)
            if resp is None:
                raise ConnectionError("ارتباط با سرور قطع شد")
            return resp
        except Exception as e:
            self.close_sock()
            messagebox.showerror("خطای ارتباط", f"ارتباط با سرور قطع شد:\n{e}")
            return None

    def clear(self):
        self.root.unbind("<Return>")
        for w in self.root.winfo_children():
            w.destroy()

    def start(self):
        if not self.conf.get("server_ip"):
            self.show_setup()
        elif self.connect():
            self.show_login()
        else:
            self.show_offline()

    # ================== راه‌اندازی اولیه (یک‌بار) ==================
    def center_card(self, w=440, h=520):
        self.clear()
        self.root.configure(fg_color=C["navy"])
        wrap = ctk.CTkFrame(self.root, fg_color=C["navy"], corner_radius=0)
        wrap.pack(fill="both", expand=True)
        box = ctk.CTkFrame(wrap, fg_color=C["card"], corner_radius=22, width=w, height=h)
        box.place(relx=0.5, rely=0.5, anchor="center")
        box.pack_propagate(False)
        ctk.CTkLabel(box, text="🌐", font=font(32), width=72, height=72, corner_radius=36,
                     fg_color=C["primary"], text_color="white").pack(pady=(32, 8))
        ctk.CTkLabel(box, text="مدیریت شبکه مجال", font=font(19, "bold"), text_color=C["text"]).pack()
        return box

    def show_setup(self):
        box = self.center_card(440, 560)
        ctk.CTkLabel(box, text="راه‌اندازی اولیه", font=font(12), text_color=C["muted"]).pack(pady=(2, 4))
        ctk.CTkLabel(box, text="آدرس سرور را فقط یک‌بار وارد کنید؛ ذخیره می‌شود و دیگر پرسیده نمی‌شود.",
                     font=font(11), text_color=C["muted"], wraplength=340).pack(pady=(0, 6))
        f = ctk.CTkFrame(box, fg_color="transparent")
        f.pack(fill="x", padx=40)
        self.s_ip = field(f, "آدرس IP سرور", "مثلا 192.168.1.10")
        self.s_port = field(f, "پورت")
        self.s_port.insert(0, "5050")
        self.s_msg = ctk.CTkLabel(f, text="", font=font(11), text_color=C["danger"], wraplength=340)
        self.s_msg.pack(pady=(10, 0))
        btn(f, "آزمایش اتصال و ذخیره", self.do_setup, "primary", width=360, height=44).pack(pady=(6, 0))
        self.root.bind("<Return>", lambda e: self.do_setup())

    def do_setup(self):
        ip = self.s_ip.get().strip()
        try:
            port = int(self.s_port.get().strip())
        except ValueError:
            self.s_msg.configure(text="پورت نامعتبر است")
            return
        if not ip:
            self.s_msg.configure(text="آدرس سرور را وارد کنید")
            return
        try:
            s = open_connection(ip, port)
            send_msg(s, {"cmd": "ping"})
            ok = recv_msg(s)
            s.close()
            if not ok or not ok.get("ok"):
                raise ConnectionError("پاسخ نامعتبر از سرور")
        except Exception as e:
            self.s_msg.configure(text=f"اتصال ناموفق: {e}")
            return
        self.conf["server_ip"], self.conf["server_port"] = ip, port
        save_conf(self.conf)
        if self.connect():
            self.show_login()

    # ================== حالت آفلاین ==================
    def show_offline(self):
        box = self.center_card(460, 520)
        ctk.CTkLabel(box, text="اتصال به سرور برقرار نشد", font=font(14, "bold"),
                     text_color=C["danger"]).pack(pady=(6, 4))
        ctk.CTkLabel(box, text=f"{self.conf.get('server_ip')} : {self.conf.get('server_port')}",
                     font=font(13), text_color=C["primary"]).pack()
        ctk.CTkLabel(box, text=self.last_error, font=font(10), text_color=C["muted"], wraplength=360).pack(pady=8)
        f = ctk.CTkFrame(box, fg_color="transparent")
        f.pack(fill="x", padx=40, pady=8)
        btn(f, "⟳ تلاش مجدد", self.start, "primary", width=380, height=44).pack(pady=4)
        btn(f, "🔐 تغییر آدرس سرور (مدیر)", lambda: self.admin_server_dialog(self.root, self.start),
            "ghost", width=380, height=44).pack(pady=4)

    # ================== تغییر آدرس سرور با رمز مدیر ==================
    def admin_server_dialog(self, parent, after):
        d = make_dialog(parent, "تغییر آدرس سرور (فقط مدیر)", 420, 600)
        f = ctk.CTkFrame(d, fg_color="transparent")
        f.pack(fill="x", padx=30)
        ctk.CTkLabel(f, text="برای ایمنی، تایید مدیر سیستم لازم است.", font=font(11),
                     text_color=C["muted"], anchor="e").pack(fill="x", pady=(6, 0))
        e_ip = field(f, "آدرس IP جدید سرور")
        e_ip.insert(0, str(self.conf.get("server_ip", "")))
        e_port = field(f, "پورت")
        e_port.insert(0, str(self.conf.get("server_port", 5050)))
        e_user = field(f, "نام کاربری مدیر")
        e_pass = field(f, "رمز عبور مدیر", show="•")
        msg = ctk.CTkLabel(f, text="", font=font(11), text_color=C["danger"], wraplength=340)
        msg.pack(pady=(10, 0))

        def submit():
            ip = e_ip.get().strip()
            try:
                port = int(e_port.get().strip())
            except ValueError:
                msg.configure(text="پورت نامعتبر است")
                return
            try:
                s = open_connection(ip, port)
                send_msg(s, {"cmd": "login", "username": e_user.get().strip(), "password": e_pass.get()})
                resp = recv_msg(s)
                s.close()
            except Exception as ex:
                msg.configure(text=f"اتصال به آدرس جدید ناموفق: {ex}")
                return
            if not resp or not resp.get("ok"):
                msg.configure(text=(resp or {}).get("error", "پاسخ نامعتبر از سرور"))
                return
            if resp["data"].get("role") != "admin":
                msg.configure(text="این حساب مدیر نیست؛ اجازه تغییر آدرس را ندارد")
                return
            self.conf["server_ip"], self.conf["server_port"] = ip, port
            save_conf(self.conf)
            self.close_sock()
            d.destroy()
            messagebox.showinfo("انجام شد", "آدرس سرور تغییر کرد.\nبرنامه اتصال را از نو برقرار می‌کند.")
            self.user = None
            self.start()
        btn(d, "تایید و ذخیره آدرس", submit, "primary", width=360, height=44).pack(padx=30, pady=18)

    # ================== ورود / ثبت‌نام ==================
    def show_login(self):
        self.clear()
        self.user = None
        self.root.configure(fg_color=C["card"])

        brand = ctk.CTkFrame(self.root, fg_color=C["navy"], corner_radius=0, width=430)
        brand.pack(side="right", fill="y")
        brand.pack_propagate(False)
        ctk.CTkLabel(brand, text="🌐", font=font(46), width=100, height=100, corner_radius=50,
                     fg_color=C["primary"], text_color="white").pack(pady=(110, 18))
        ctk.CTkLabel(brand, text="مدیریت شبکه مجال", font=font(24, "bold"), text_color="white").pack()
        ctk.CTkLabel(brand, text="دسترسی امن و سازمان‌یافته به فایل‌های شبکه", font=font(12),
                     text_color="#8EA6D3").pack(pady=(6, 30))
        for t in ("📁  پوشه‌های عمومی، مشترک و شخصی", "👥  دسترسی بر اساس واحد سازمانی",
                  "🔐  ورود پس از تایید مدیر شبکه"):
            ctk.CTkLabel(brand, text=t, font=font(12), text_color="white", anchor="e").pack(fill="x", padx=60, pady=6)

        side = ctk.CTkFrame(self.root, fg_color=C["card"], corner_radius=0)
        side.pack(side="left", fill="both", expand=True)
        form = ctk.CTkFrame(side, fg_color="transparent", width=400)
        form.place(relx=0.5, rely=0.5, anchor="center")

        tabs = ctk.CTkTabview(form, width=400, height=470, fg_color=C["card"],
                              segmented_button_selected_color=C["primary"],
                              segmented_button_selected_hover_color=C["primary_h"],
                              segmented_button_unselected_color=C["bg"],
                              text_color=C["text"])
        try:
            tabs._segmented_button.configure(font=font(12, "bold"))
        except Exception:
            pass
        tabs.pack()
        t_login = tabs.add("ورود")
        t_reg = tabs.add("ثبت‌نام")

        # --- ورود ---
        self.in_user = field(t_login, "نام کاربری")
        self.in_pass = field(t_login, "رمز عبور", show="•")
        if self.conf.get("remember_user"):
            self.in_user.insert(0, self.conf["remember_user"])
        self.remember = ctk.CTkCheckBox(t_login, text="مرا به خاطر بسپار", font=font(11), text_color=C["muted"])
        self.remember.pack(anchor="e", pady=(12, 0))
        if self.conf.get("remember_user"):
            self.remember.select()
        self.in_msg = ctk.CTkLabel(t_login, text="", font=font(11), text_color=C["danger"], wraplength=360)
        self.in_msg.pack(pady=(8, 0))
        btn(t_login, "ورود به حساب", self.do_login, "primary", width=360, height=44).pack(pady=(4, 0))

        # --- ثبت‌نام ---
        self.rg_name = field(t_reg, "نام کامل")
        self.rg_user = field(t_reg, "نام کاربری")
        self.rg_pass = field(t_reg, "رمز عبور", show="•")
        self.rg_pass2 = field(t_reg, "تکرار رمز عبور", show="•")
        self.rg_msg = ctk.CTkLabel(t_reg, text="", font=font(11), text_color=C["danger"], wraplength=360)
        self.rg_msg.pack(pady=(8, 0))
        btn(t_reg, "ارسال درخواست ثبت‌نام", self.do_register, "accent", width=360, height=44).pack(pady=(4, 0))

        ctk.CTkLabel(form, text=f"سرور:  {self.conf.get('server_ip')} : {self.conf.get('server_port')}",
                     font=font(10), text_color=C["muted"]).pack(pady=(10, 0))
        ctk.CTkButton(form, text="⚙ تغییر آدرس سرور (مدیر)", font=font(10), fg_color="transparent",
                      text_color=C["primary"], hover_color=C["bg"], width=200, height=26,
                      command=lambda: self.admin_server_dialog(self.root, None)).pack()
        self.root.bind("<Return>", lambda e: self.do_login() if tabs.get() == "ورود" else self.do_register())
        self.in_pass.focus() if self.in_user.get() else self.in_user.focus()

    def do_login(self):
        resp = self.request("login", username=self.in_user.get().strip(), password=self.in_pass.get())
        if resp is None:
            return
        if resp.get("ok"):
            self.user = resp["data"]
            self.conf["remember_user"] = self.in_user.get().strip() if self.remember.get() else ""
            save_conf(self.conf)
            self.build_main()
        else:
            self.in_msg.configure(text=resp.get("error", "خطای نامشخص"))

    def do_register(self):
        if self.rg_pass.get() != self.rg_pass2.get():
            self.rg_msg.configure(text="رمز عبور و تکرار آن یکسان نیست", text_color=C["danger"])
            return
        if len(self.rg_pass.get()) < 4:
            self.rg_msg.configure(text="رمز عبور باید حداقل ۴ کاراکتر باشد", text_color=C["danger"])
            return
        resp = self.request("register", username=self.rg_user.get().strip(), password=self.rg_pass.get(),
                            full_name=self.rg_name.get().strip())
        if resp is None:
            return
        if resp.get("ok"):
            self.rg_msg.configure(text=resp.get("message", "درخواست ارسال شد."), text_color=C["success"])
        else:
            self.rg_msg.configure(text=resp.get("error", "خطای نامشخص"), text_color=C["danger"])

    # ================== محیط اصلی ==================
    def build_main(self):
        self.clear()
        self.root.configure(fg_color=C["bg"])
        items = [("files", "پوشه‌های شبکه", "📁"), ("settings", "تنظیمات", "⚙")]
        footer = [("logout", "خروج از حساب", "⏻")]
        self.sidebar = Sidebar(self.root, "مدیریت شبکه مجال", "پنل کاربری", items, footer, self.show_page)
        self.sidebar.pack(side="right", fill="y")

        content = ctk.CTkFrame(self.root, fg_color=C["bg"], corner_radius=0)
        content.pack(side="left", fill="both", expand=True)
        top = ctk.CTkFrame(content, fg_color=C["card"], corner_radius=0, height=60)
        top.pack(fill="x")
        top.pack_propagate(False)
        ctk.CTkLabel(top, text=f"👤  {self.user.get('full_name') or self.user['username']}",
                     font=font(12, "bold"), text_color=C["text"]).pack(side="right", padx=24)
        ctk.CTkLabel(top, text="● متصل به سرور", font=font(11), text_color=C["success"]).pack(side="left", padx=24)

        self.area = ctk.CTkFrame(content, fg_color=C["bg"], corner_radius=0)
        self.area.pack(fill="both", expand=True, padx=26, pady=20)
        self.pages = {"files": FilesPage(self.area, self), "settings": SettingsPage(self.area, self)}
        self.show_page("files")

    def show_page(self, key):
        if key == "logout":
            if messagebox.askyesno("خروج", "از حساب کاربری خارج می‌شوید؟"):
                self.request_quiet("logout")
                self.close_sock()
                self.connect()
                self.show_login()
            return
        for p in self.pages.values():
            p.pack_forget()
        self.pages[key].pack(fill="both", expand=True)
        self.sidebar.select(key)

    def request_quiet(self, cmd):
        try:
            if self.sock:
                send_msg(self.sock, {"cmd": cmd})
                recv_msg(self.sock)
        except Exception:
            pass


if __name__ == "__main__":
    ClientApp()