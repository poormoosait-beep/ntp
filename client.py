# -*- coding: utf-8 -*-
"""مدیریت شبکه مجال - کلاینت نسخه 2"""
import os, sys, json, socket, ctypes, ctypes.wintypes, winreg
import tkinter as tk
from tkinter import ttk, messagebox

APP_NAME = "Majal"
BASE_DIR = os.path.dirname(os.path.abspath(sys.argv[0]))
CONFIG_FILE = os.path.join(BASE_DIR, "client_config.json")
TOKEN_FILE = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Majal", "session.bin")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

def send_msg(conn, obj):
    data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    conn.sendall(len(data).to_bytes(4, "big") + data)

def recv_exact(conn, n):
    buf = b""
    while len(buf) < n:
        part = conn.recv(n-len(buf))
        if not part: return None
        buf += part
    return buf

def recv_msg(conn):
    header = recv_exact(conn, 4)
    if not header: return None
    size = int.from_bytes(header, "big")
    if size > 20 * 1024 * 1024: raise ValueError("پیام بیش از حد بزرگ است")
    data = recv_exact(conn, size)
    return json.loads(data.decode("utf-8")) if data else None

class DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]

def protect_windows(data, decrypt=False):
    if os.name != "nt": raise RuntimeError("ذخیره امن نشست فقط در ویندوز پشتیبانی می‌شود")
    raw = data if isinstance(data, bytes) else data.encode("utf-8")
    source = ctypes.create_string_buffer(raw)
    in_blob = DATA_BLOB(len(raw), ctypes.cast(source, ctypes.POINTER(ctypes.c_byte)))
    out_blob = DATA_BLOB()
    crypt = ctypes.windll.crypt32
    if decrypt:
        ok = crypt.CryptUnprotectData(ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob))
    else:
        ok = crypt.CryptProtectData(ctypes.byref(in_blob), ctypes.c_wchar_p("Majal session"), None, None, None, 0, ctypes.byref(out_blob))
    if not ok: raise ctypes.WinError()
    try: return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally: ctypes.windll.kernel32.LocalFree(out_blob.pbData)

def save_token(token):
    os.makedirs(os.path.dirname(TOKEN_FILE), exist_ok=True)
    with open(TOKEN_FILE, "wb") as f: f.write(protect_windows(token.encode("utf-8")))

def load_token():
    try:
        with open(TOKEN_FILE, "rb") as f: encrypted = f.read()
        return protect_windows(encrypted, decrypt=True).decode("utf-8")
    except Exception: return None

def clear_token():
    try: os.remove(TOKEN_FILE)
    except OSError: pass

def enable_autostart():
    if os.name != "nt": return
    exe = sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, f'"{exe}" --autostart')

def load_config():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f: cfg = json.load(f)
        ip, port = str(cfg.get("server_ip", "")).strip(), int(cfg.get("port", 5050))
        return (ip, port) if ip and 1 <= port <= 65535 else None
    except Exception: return None

class ClientApp:
    def __init__(self):
        self.sock, self.user = None, None
        self.folders, self.current_folder, self.relative_path = {}, None, ""
        self.config = load_config()
        self.root = tk.Tk()
        self.root.title("مدیریت شبکه مجال | فایل‌های اشتراکی")
        self.root.geometry("1050x700")
        self.root.minsize(850, 580)
        self.root.option_add("*Font", ("Tahoma", 11))
        enable_autostart()
        if not self.config:
            messagebox.showerror("تنظیمات مدیر", "فایل client_config.json کنار برنامه موجود نیست یا معتبر نیست.\nمدیر شبکه باید آن را از پنل سرور بسازد و کنار برنامه قرار دهد.")
            self.root.destroy()
            return
        self.build_login()
        self.root.protocol("WM_DELETE_WINDOW", self.close_window)
        if self.try_resume():
            self.build_main()
        self.root.mainloop()

    def connect(self):
        if self.sock:
            try: self.sock.close()
            except Exception: pass
        self.sock = socket.create_connection(self.config, timeout=8)
        self.sock.settimeout(30)

    def request(self, cmd, **kwargs):
        try:
            if not self.sock: self.connect()
            send_msg(self.sock, {"cmd": cmd, **kwargs})
            response = recv_msg(self.sock)
            if response is None: raise ConnectionError("سرور ارتباط را بست")
            return response
        except Exception as exc:
            try:
                if self.sock: self.sock.close()
            except Exception: pass
            self.sock = None
            messagebox.showerror("خطای ارتباط", f"ارتباط با سرور برقرار نشد:\n{exc}")
            return None

    def build_login(self):
        self.clear()
        box = ttk.Frame(self.root, padding=36); box.pack(expand=True)
        ttk.Label(box, text="مدیریت شبکه مجال", font=("Tahoma", 23, "bold")).pack(pady=12)
        ttk.Label(box, text="ورود به فایل‌های اشتراکی", font=("Tahoma", 15)).pack(pady=8)
        ttk.Label(box, text="نام کاربری").pack(pady=(22, 5))
        self.username = ttk.Entry(box, width=34, justify="right"); self.username.pack(ipady=7)
        ttk.Label(box, text="رمز عبور").pack(pady=(14, 5))
        self.password = ttk.Entry(box, width=34, show="*", justify="right"); self.password.pack(ipady=7)
        ttk.Button(box, text="ورود", command=self.login).pack(fill="x", pady=18, ipady=5)
        ttk.Label(box, text="نشست تا زمان انتخاب «خروج از حساب» حفظ می‌شود.", foreground="#555").pack()

    def login(self):
        resp = self.request("login", username=self.username.get().strip(), password=self.password.get())
        if not resp: return
        if not resp.get("ok"):
            messagebox.showerror("ورود ناموفق", resp.get("error", "خطای نامشخص")); return
        self.user = resp["data"]
        try: save_token(resp["token"])
        except Exception as exc: messagebox.showwarning("ذخیره ورود", f"ورود انجام شد اما ذخیره نشست ممکن نشد:\n{exc}")
        self.build_main()

    def try_resume(self):
        token = load_token()
        if not token: return False
        resp = self.request("resume", token=token)
        if resp is None:
            return False
        if resp.get("ok"):
            self.user = resp["data"]; return True
        clear_token()
        return False

    def build_main(self):
        self.clear()
        outer = ttk.Frame(self.root, padding=16); outer.pack(fill="both", expand=True)
        top = ttk.Frame(outer); top.pack(fill="x", pady=(0, 12))
        ttk.Label(top, text=f"فایل‌های اشتراکی  |  {self.user.get('full_name') or self.user['username']}",
                  font=("Tahoma", 16, "bold")).pack(side="right")
        ttk.Button(top, text="خروج از حساب", command=self.logout).pack(side="left")
        nav = ttk.Frame(outer); nav.pack(fill="x", pady=5)
        ttk.Button(nav, text="پوشه‌های اصلی", command=self.show_roots).pack(side="right", padx=4)
        ttk.Button(nav, text="پوشه بالاتر", command=self.go_up).pack(side="right", padx=4)
        ttk.Button(nav, text="تازه‌سازی", command=self.load_current).pack(side="right", padx=4)
        self.location = ttk.Label(outer, text="پوشه‌های مجاز شما", font=("Tahoma", 11, "bold"))
        self.location.pack(anchor="e", pady=8)
        cols = ("name", "kind", "size")
        self.tree = ttk.Treeview(outer, columns=cols, show="headings")
        self.tree.heading("name", text="نام"); self.tree.heading("kind", text="نوع"); self.tree.heading("size", text="حجم")
        self.tree.column("name", width=560, anchor="e"); self.tree.column("kind", width=150, anchor="center")
        self.tree.column("size", width=140, anchor="center")
        self.tree.pack(fill="both", expand=True); self.tree.bind("<Double-1>", self.open_selected)
        self.show_roots()

    def show_roots(self):
        resp = self.request("list_folders")
        if not resp: return
        if not resp.get("ok"):
            messagebox.showerror("خطا", resp.get("error", "")); return
        self.folders = {int(f["id"]): f for f in resp["data"]}
        self.current_folder, self.relative_path = None, ""
        self.location.config(text="پوشه‌های مجاز شما")
        self.tree.delete(*self.tree.get_children())
        for f in resp["data"]:
            self.tree.insert("", "end", values=(f["name"], f["type"], "—"), tags=(str(f["id"]),))

    def open_selected(self, _event=None):
        sel = self.tree.selection()
        if not sel: return
        values = self.tree.item(sel[0], "values")
        if self.current_folder is None:
            self.current_folder = int(self.tree.item(sel[0], "tags")[0])
            self.relative_path = ""; self.load_current(); return
        if values[1] == "پوشه":
            self.relative_path = os.path.join(self.relative_path, values[0]) if self.relative_path else values[0]
            self.load_current()
        else:
            messagebox.showinfo("فایل", "در این نسخه فهرست فایل‌ها نمایش داده می‌شود؛ دریافت و بازکردن فایل‌ها در گام بعد اضافه خواهد شد.")

    def load_current(self):
        if self.current_folder is None: return self.show_roots()
        resp = self.request("browse_folder", folder_id=self.current_folder, relative_path=self.relative_path)
        if not resp: return
        if not resp.get("ok"):
            messagebox.showerror("خطا", resp.get("error", "")); return
        folder = self.folders.get(self.current_folder, {})
        self.location.config(text=f"{folder.get('name', 'پوشه')}  /  {self.relative_path or 'ریشه'}")
        self.tree.delete(*self.tree.get_children())
        for item in resp["data"]:
            kind = "پوشه" if item["is_dir"] else "فایل"
            size = self.format_size(item["size"]) if not item["is_dir"] else "—"
            self.tree.insert("", "end", values=(item["name"], kind, size))

    def go_up(self):
        if self.current_folder is None: return
        if self.relative_path:
            self.relative_path = os.path.dirname(self.relative_path.replace("\\", "/"))
            self.load_current()
        else: self.show_roots()

    @staticmethod
    def format_size(size):
        units = ["B", "KB", "MB", "GB", "TB"]; value = float(size)
        for unit in units:
            if value < 1024 or unit == units[-1]: return f"{value:.1f} {unit}"
            value /= 1024

    def logout(self):
        self.request("logout"); clear_token(); self.user = None
        if self.sock:
            try: self.sock.close()
            except Exception: pass
        self.sock = None; self.build_login()

    def close_window(self):
        if self.sock:
            try: self.sock.close()
            except Exception: pass
        self.root.destroy()

    def clear(self):
        for widget in self.root.winfo_children(): widget.destroy()

if __name__ == "__main__":
    app = ClientApp()
    if app.root.winfo_exists() and app.try_resume():
        app.build_main()
