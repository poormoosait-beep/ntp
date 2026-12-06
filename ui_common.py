# -*- coding: utf-8 -*-
"""
ماژول مشترک طراحی «مدیریت شبکه مجال»
تم رنگی، سایدبار قابل‌جمع‌شدن (با نماد فلش)، جدول، دکمه و دیالوگ مشترک بین سرور و کلاینت.

برای تغییر رنگ‌ها و ظاهر کل نرم‌افزار (مثلا هماهنگ‌کردن با سایت شرکت)
فقط دیکشنری C پایین را ویرایش کنید.
"""

import tkinter as tk
from tkinter import ttk

import customtkinter as ctk

# ================== رنگ‌ها و فونت (قابل تغییر) ==================
C = {
    "navy":    "#0A1F44",   # سایدبار / هدر جدول
    "navy2":   "#14336E",   # هاور سایدبار
    "primary": "#1565D8",   # آبی اصلی (دکمه‌ها)
    "primary_h": "#0F4FB0",
    "accent":  "#12B5A6",   # سبز-آبی (تاکید)
    "bg":      "#EEF2F8",   # پس‌زمینه محتوا
    "card":    "#FFFFFF",
    "text":    "#14213D",
    "muted":   "#6B7A99",
    "border":  "#DCE3F0",
    "danger":  "#D64545",
    "danger_h": "#B23535",
    "success": "#1E9E6A",
    "success_h": "#177E54",
    "warn":    "#E69A1A",
}
FONT = "Tahoma"   # روی ویندوز فارسی را کامل پشتیبانی می‌کند


def font(size=12, weight="normal"):
    return ctk.CTkFont(family=FONT, size=size, weight=weight)


# ================== استایل جدول ==================
def setup_style(root):
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure("Majal.Treeview", background="white", fieldbackground="white",
                    foreground=C["text"], rowheight=36, borderwidth=0, font=(FONT, 10))
    style.configure("Majal.Treeview.Heading", background=C["navy"], foreground="white",
                    font=(FONT, 10, "bold"), relief="flat", padding=9)
    style.map("Majal.Treeview", background=[("selected", C["primary"])],
              foreground=[("selected", "white")])
    style.map("Majal.Treeview.Heading", background=[("active", C["navy2"])])
    style.configure("Majal.Vertical.TScrollbar", background=C["border"], troughcolor=C["bg"],
                    borderwidth=0, arrowsize=12)


def make_table(parent, columns, height=12):
    """columns: لیست (id, عنوان, عرض). ستون اول در سمت راست نمایش داده می‌شود (RTL)."""
    wrap = ctk.CTkFrame(parent, fg_color=C["card"], corner_radius=12,
                        border_width=1, border_color=C["border"])
    ids = [c[0] for c in columns]
    tree = ttk.Treeview(wrap, columns=ids, show="headings", height=height,
                        style="Majal.Treeview", selectmode="browse")
    for cid, title, width in columns:
        tree.heading(cid, text=title, anchor="e")
        tree.column(cid, width=width, anchor="e")
    tree["displaycolumns"] = list(reversed(ids))
    sb = ttk.Scrollbar(wrap, orient="vertical", command=tree.yview, style="Majal.Vertical.TScrollbar")
    tree.configure(yscrollcommand=sb.set)
    sb.pack(side="left", fill="y", padx=(0, 4), pady=6)
    tree.pack(side="right", fill="both", expand=True, padx=6, pady=6)
    tree.tag_configure("odd", background="#F6F8FC")
    return wrap, tree


def fill_table(tree, rows):
    for i in tree.get_children():
        tree.delete(i)
    for n, values in enumerate(rows):
        tree.insert("", "end", values=values, tags=("odd",) if n % 2 else ())


# ================== دکمه و فیلد ==================
_KINDS = {
    "primary": (C["primary"], C["primary_h"], "white"),
    "danger":  (C["danger"], C["danger_h"], "white"),
    "success": (C["success"], C["success_h"], "white"),
    "ghost":   ("#E4EAF5", "#D3DCEE", C["text"]),
    "accent":  (C["accent"], "#0E9488", "white"),
}


def btn(parent, text, command, kind="primary", width=130, height=36):
    fg, hv, tc = _KINDS[kind]
    return ctk.CTkButton(parent, text=text, command=command, width=width, height=height,
                         corner_radius=10, fg_color=fg, hover_color=hv, text_color=tc,
                         font=font(12, "bold"))


def entry(parent, placeholder="", show=None, width=300):
    return ctk.CTkEntry(parent, placeholder_text=placeholder, show=show, width=width, height=40,
                        corner_radius=10, border_color=C["border"], fg_color="white",
                        text_color=C["text"], justify="right", font=font(12))


def field(parent, label, placeholder="", show=None, width=300):
    ctk.CTkLabel(parent, text=label, font=font(11), text_color=C["muted"],
                 anchor="e").pack(fill="x", padx=2, pady=(10, 3))
    e = entry(parent, placeholder, show, width)
    e.pack(fill="x")
    return e


def card(parent, **kw):
    return ctk.CTkFrame(parent, fg_color=C["card"], corner_radius=14,
                        border_width=1, border_color=C["border"], **kw)


def toolbar(parent, buttons):
    """buttons: لیست (متن, تابع, نوع). از راست به چپ چیده می‌شوند."""
    bar = ctk.CTkFrame(parent, fg_color="transparent")
    for text, cmd, kind in buttons:
        btn(bar, text, cmd, kind, width=max(100, len(text) * 11 + 30)).pack(side="right", padx=4)
    return bar


def page_header(parent, title, subtitle=""):
    f = ctk.CTkFrame(parent, fg_color="transparent")
    ctk.CTkLabel(f, text=title, font=font(20, "bold"), text_color=C["text"], anchor="e").pack(fill="x")
    if subtitle:
        ctk.CTkLabel(f, text=subtitle, font=font(11), text_color=C["muted"], anchor="e").pack(fill="x")
    return f


def stat_card(parent, title, value, icon, color):
    c = card(parent)
    ctk.CTkLabel(c, text=icon, font=font(26), width=54, height=54, corner_radius=14,
                 fg_color=color, text_color="white").pack(side="right", padx=16, pady=16)
    box = ctk.CTkFrame(c, fg_color="transparent")
    box.pack(side="right", fill="x", expand=True, pady=12)
    ctk.CTkLabel(box, text=title, font=font(11), text_color=C["muted"], anchor="e").pack(fill="x")
    lbl = ctk.CTkLabel(box, text=str(value), font=font(24, "bold"), text_color=C["text"], anchor="e")
    lbl.pack(fill="x")
    c.value_label = lbl
    return c


# ================== دیالوگ ==================
def make_dialog(master, title, w, h):
    top = master.winfo_toplevel()
    d = ctk.CTkToplevel(top)
    d.title(title)
    x = top.winfo_rootx() + (top.winfo_width() - w) // 2
    y = top.winfo_rooty() + (top.winfo_height() - h) // 2
    d.geometry(f"{w}x{h}+{max(x, 0)}+{max(y, 0)}")
    d.configure(fg_color=C["card"])
    d.resizable(False, False)
    d.transient(top)
    d.after(150, lambda: (d.lift(), d.focus_force(), d.grab_set()))
    ctk.CTkLabel(d, text=title, font=font(15, "bold"), text_color=C["text"],
                 anchor="e").pack(fill="x", padx=24, pady=(20, 0))
    return d


# ================== سایدبار قابل جمع‌شدن با نماد فلش ==================
class Sidebar(ctk.CTkFrame):
    """
    سایدبار سمت راست (راست‌چین). دکمه فلش بالای آن فهرست را می‌بندد (فقط آیکن‌ها)
    و دوباره باز می‌کند.
    items: [(key, عنوان, آیکن)]    footer: [(key, عنوان, آیکن)]
    """
    W_OPEN = 250
    W_CLOSED = 72

    def __init__(self, master, title, subtitle, items, footer, on_select):
        super().__init__(master, width=self.W_OPEN, fg_color=C["navy"], corner_radius=0)
        self.pack_propagate(False)
        self.expanded = True
        self.on_select = on_select
        self.buttons = {}
        self.meta = {}
        self.current = None

        # --- هدر: دکمه فلش + نام برند ---
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", padx=12, pady=(18, 6))
        self.toggle_btn = ctk.CTkButton(head, text="▶", width=38, height=38, corner_radius=10,
                                        fg_color=C["navy2"], hover_color=C["primary"],
                                        font=font(14, "bold"), command=self.toggle)
        self.toggle_btn.pack(side="left")
        self.brand = ctk.CTkFrame(head, fg_color="transparent")
        self.brand.pack(side="right", fill="x", expand=True)
        self.title_lbl = ctk.CTkLabel(self.brand, text=title, font=font(14, "bold"),
                                      text_color="white", anchor="e")
        self.title_lbl.pack(fill="x")
        self.sub_lbl = ctk.CTkLabel(self.brand, text=subtitle, font=font(10),
                                    text_color="#8EA6D3", anchor="e")
        self.sub_lbl.pack(fill="x")

        self.menu_lbl = ctk.CTkLabel(self, text="فهرست", font=font(10), text_color="#6F88BA", anchor="e")
        self.menu_lbl.pack(fill="x", padx=20, pady=(14, 4))

        for key, label, icon in items:
            self._add(key, label, icon, top=True)

        spacer = ctk.CTkFrame(self, fg_color="transparent")
        spacer.pack(fill="both", expand=True)

        for key, label, icon in footer:
            self._add(key, label, icon, top=False)
        ctk.CTkFrame(self, fg_color="transparent", height=12).pack()

    def _add(self, key, label, icon, top):
        b = ctk.CTkButton(self, text=f"{label}   {icon}", height=46, corner_radius=12,
                          fg_color="transparent", hover_color=C["navy2"], text_color="white",
                          anchor="e", font=font(13),
                          command=lambda k=key: self.on_select(k))
        b.pack(fill="x", padx=12, pady=3)
        self.buttons[key] = b
        self.meta[key] = (label, icon)

    def select(self, key):
        self.current = key
        for k, b in self.buttons.items():
            if k == key:
                b.configure(fg_color=C["primary"])
            else:
                b.configure(fg_color="transparent")

    def toggle(self):
        self.expanded = not self.expanded
        target = self.W_OPEN if self.expanded else self.W_CLOSED
        if self.expanded:
            self.toggle_btn.configure(text="▶")
            self._apply_text()
        else:
            self.toggle_btn.configure(text="◀")
            self.brand.pack_forget()
            self.menu_lbl.pack_forget()
        self._animate(target)

    def _apply_text(self):
        self.brand.pack(side="right", fill="x", expand=True)
        self.menu_lbl.pack(fill="x", padx=20, pady=(14, 4), after=self.brand.master)
        for k, b in self.buttons.items():
            label, icon = self.meta[k]
            b.configure(text=f"{label}   {icon}", anchor="e")

    def _animate(self, target):
        cur = self.winfo_width() if self.winfo_width() > 1 else self.W_OPEN
        step = 28
        if abs(cur - target) <= step:
            self.configure(width=target)
            if not self.expanded:
                for k, b in self.buttons.items():
                    b.configure(text=self.meta[k][1], anchor="center")
            return
        self.configure(width=cur + (step if target > cur else -step))
        self.after(10, lambda: self._animate(target))