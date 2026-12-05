# -*- coding: utf-8 -*-
"""
مدیریت شبکه مجال - نسخه کلاینت
----------------------------------
کاربر با این برنامه:
  - به سرور وصل می‌شود
  - ثبت‌نام می‌کند (و منتظر تایید مدیر می‌ماند) یا وارد می‌شود
  - لیست پوشه‌های مجاز خودش (عمومی/مشترک/شخصی) را می‌بیند
  - با دابل‌کلیک، پوشه را در Explorer سیستم باز می‌کند
"""

import socket
import json
import os
import sys
import subprocess

import tkinter as tk
from tkinter import ttk, messagebox


# ================== پروتکل شبکه (باید با server.py یکسان باشد) ==================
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


def open_folder(path):
    try:
        if os.name == "nt":
            os.startfile(path)  # noqa
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception as e:
        messagebox.showerror("خطا", f"امکان باز کردن پوشه نبود:\n{e}")


class ClientApp:
    def __init__(self):
        self.sock = None
        self.user = None

        self.root = tk.Tk()
        self.root.title("مدیریت شبکه مجال - کلاینت")
        self.root.geometry("460x420")

        self.build_connect_frame()
        self.root.mainloop()

    # ---------- ارسال درخواست به سرور ----------
    def request(self, cmd, **kwargs):
        if not self.sock:
            messagebox.showerror("خطا", "ابتدا به سرور وصل شوید")
            return None
        try:
            payload = {"cmd": cmd}
            payload.update(kwargs)
            send_msg(self.sock, payload)
            return recv_msg(self.sock)
        except Exception as e:
            messagebox.showerror("خطای ارتباط", f"ارتباط با سرور برقرار نشد:\n{e}")
            return None

    # ================== صفحه ۱: اتصال به سرور ==================
    def build_connect_frame(self):
        self.clear_root()
        frame = ttk.Frame(self.root, padding=30)
        frame.pack(expand=True)

        ttk.Label(frame, text="اتصال به سرور مجال", font=("Tahoma", 14, "bold")).pack(pady=10)

        ttk.Label(frame, text="آدرس IP سرور:").pack(pady=4)
        self.ip_entry = ttk.Entry(frame, width=25)
        self.ip_entry.insert(0, "127.0.0.1")
        self.ip_entry.pack()

        ttk.Label(frame, text="پورت:").pack(pady=4)
        self.port_entry = ttk.Entry(frame, width=25)
        self.port_entry.insert(0, "5050")
        self.port_entry.pack()

        ttk.Button(frame, text="اتصال", command=self.connect_to_server).pack(pady=20)

        self.status_label = ttk.Label(frame, text="", foreground="red")
        self.status_label.pack()

    def connect_to_server(self):
        ip = self.ip_entry.get().strip()
        try:
            port = int(self.port_entry.get().strip())
        except ValueError:
            self.status_label.config(text="پورت نامعتبر است")
            return

        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(5)
            s.connect((ip, port))
            s.settimeout(None)
            self.sock = s
        except Exception as e:
            self.status_label.config(text=f"اتصال ناموفق: {e}")
            return

        self.build_login_frame()

    # ================== صفحه ۲: ورود / ثبت‌نام ==================
    def build_login_frame(self):
        self.clear_root()
        frame = ttk.Frame(self.root, padding=20)
        frame.pack(expand=True, fill="both")

        nb = ttk.Notebook(frame)
        nb.pack(expand=True, fill="both")

        login_tab = ttk.Frame(nb)
        register_tab = ttk.Frame(nb)
        nb.add(login_tab, text="ورود")
        nb.add(register_tab, text="ثبت‌نام")

        # --- ورود ---
        ttk.Label(login_tab, text="نام کاربری:").pack(pady=6)
        self.login_user = ttk.Entry(login_tab, width=30)
        self.login_user.pack()

        ttk.Label(login_tab, text="رمز عبور:").pack(pady=6)
        self.login_pass = ttk.Entry(login_tab, width=30, show="*")
        self.login_pass.pack()

        ttk.Button(login_tab, text="ورود", command=self.do_login).pack(pady=15)
        self.login_status = ttk.Label(login_tab, text="", foreground="red")
        self.login_status.pack()

        # --- ثبت‌نام ---
        ttk.Label(register_tab, text="نام کامل:").pack(pady=6)
        self.reg_name = ttk.Entry(register_tab, width=30)
        self.reg_name.pack()

        ttk.Label(register_tab, text="نام کاربری:").pack(pady=6)
        self.reg_user = ttk.Entry(register_tab, width=30)
        self.reg_user.pack()

        ttk.Label(register_tab, text="رمز عبور:").pack(pady=6)
        self.reg_pass = ttk.Entry(register_tab, width=30, show="*")
        self.reg_pass.pack()

        ttk.Button(register_tab, text="ثبت‌نام", command=self.do_register).pack(pady=15)
        self.reg_status = ttk.Label(register_tab, text="", foreground="blue", wraplength=300)
        self.reg_status.pack()

    def do_login(self):
        resp = self.request("login", username=self.login_user.get().strip(), password=self.login_pass.get())
        if resp is None:
            return
        if resp.get("ok"):
            self.user = resp["data"]
            self.build_main_frame()
        else:
            self.login_status.config(text=resp.get("error", "خطای نامشخص"))

    def do_register(self):
        resp = self.request(
            "register",
            username=self.reg_user.get().strip(),
            password=self.reg_pass.get(),
            full_name=self.reg_name.get().strip(),
        )
        if resp is None:
            return
        if resp.get("ok"):
            self.reg_status.config(foreground="green", text=resp.get("message", "ثبت‌نام انجام شد."))
        else:
            self.reg_status.config(foreground="red", text=resp.get("error", "خطای نامشخص"))

    # ================== صفحه ۳: پوشه‌های مجاز ==================
    def build_main_frame(self):
        self.clear_root()
        self.root.geometry("600x450")
        frame = ttk.Frame(self.root, padding=10)
        frame.pack(expand=True, fill="both")

        top = ttk.Frame(frame)
        top.pack(fill="x")
        ttk.Label(top, text=f"خوش آمدید: {self.user.get('full_name') or self.user['username']}",
                  font=("Tahoma", 12, "bold")).pack(side="right")
        ttk.Button(top, text="خروج", command=self.logout).pack(side="left")

        ttk.Label(frame, text="برای باز کردن هر پوشه، روی آن دابل‌کلیک کنید.").pack(pady=5)

        cols = ("name", "type", "path")
        self.folder_tree = ttk.Treeview(frame, columns=cols, show="headings", height=15)
        self.folder_tree.heading("name", text="نام پوشه")
        self.folder_tree.heading("type", text="نوع دسترسی")
        self.folder_tree.heading("path", text="مسیر")
        self.folder_tree.column("path", width=250)
        self.folder_tree.pack(fill="both", expand=True, pady=10)
        self.folder_tree.bind("<Double-1>", self.on_folder_double_click)

        btns = ttk.Frame(frame)
        btns.pack()
        ttk.Button(btns, text="تازه‌سازی لیست پوشه‌ها", command=self.load_folders).pack()

        self.load_folders()

    def load_folders(self):
        resp = self.request("list_folders")
        if resp is None:
            return
        for i in self.folder_tree.get_children():
            self.folder_tree.delete(i)
        if resp.get("ok"):
            for f in resp["data"]:
                self.folder_tree.insert("", "end", values=(f["name"], f["type"], f["path"]))
        else:
            messagebox.showerror("خطا", resp.get("error", "خطای نامشخص"))

    def on_folder_double_click(self, event):
        sel = self.folder_tree.selection()
        if not sel:
            return
        values = self.folder_tree.item(sel[0])["values"]
        path = values[2]
        if not os.path.exists(path):
            messagebox.showwarning("هشدار", f"این مسیر از روی این سیستم در دسترس نیست:\n{path}\n\n"
                                             "مطمئن شوید این کامپیوتر به شبکه داخلی و پوشه اشتراکی دسترسی دارد.")
            return
        open_folder(path)

    def logout(self):
        self.user = None
        try:
            if self.sock:
                self.sock.close()
        except Exception:
            pass
        self.sock = None
        self.build_connect_frame()

    # ---------- کمکی ----------
    def clear_root(self):
        for widget in self.root.winfo_children():
            widget.destroy()


if __name__ == "__main__":
    ClientApp()
