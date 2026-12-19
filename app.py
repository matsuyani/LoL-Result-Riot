"""Windows用の設定画面と試合プレビュー。start.bat から起動。"""

import sys
if sys.version_info < (3, 10):
    sys.exit("Python 3.10 以上を使用してください。")

import ctypes
import queue
import sqlite3
import subprocess
import threading
import tkinter as tk
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import discord_post
import riot
import service
import settings
from notify import JST


TITLE = "LoL 勝敗通知  /  Riot API"
BG, FG, MUTED = "#F3F6FA", "#12243C", "#485F78"
BLUE, TEAL = "#1559B1", "#08665D"
FONT = "Yu Gothic UI"
NOTICE = (
    "LoL 勝敗通知 is not endorsed by Riot Games and does not reflect the views or "
    "opinions of Riot Games or anyone officially involved in producing or managing "
    "Riot Games properties. Riot Games and all associated properties are trademarks "
    "or registered trademarks of Riot Games, Inc."
)


def display_result(root, timestamp, display):
    """実際に取得した数値を、Discordに送る前にPCで見る。"""
    title, head, rows, score = display
    panel = tk.Toplevel(root)
    panel.title("直近の試合　｜　プレビュー")
    panel.configure(bg="#171B25")
    panel.transient(root)
    dark, white, gray = "#232938", "#F8FAFE", "#BBC7DB"
    from notify import WIN_TITLE
    accent = "#5CE1AF" if title == WIN_TITLE[:128] else "#FF888C"
    date = datetime.fromtimestamp(timestamp, JST).strftime("%Y年%m月%d日  %H:%M")
    tk.Label(panel, text=f"{date}  終了  ·  日本時間", bg="#171B25", fg=gray,
             font=(FONT, 10)).pack(anchor="w", padx=22, pady=(16, 10))
    card = tk.Frame(panel, bg=dark)
    card.pack(fill="both", expand=True, padx=21)
    tk.Frame(card, bg=accent, width=5).pack(side="left", fill="y")
    inner = tk.Frame(card, bg=dark, padx=17, pady=15)
    inner.pack(fill="both", expand=True)

    def label(text, row, column=0, span=3, color=white, font=(FONT, 11), pady=3):
        tk.Label(inner, text=text, font=font, bg=dark, fg=color, justify="left",
                 wraplength=460 if span == 3 else 175).grid(row=row, column=column,
                     columnspan=span, sticky="w", padx=(0, 13), pady=pady)
    label(title, 0, color=accent, font=(FONT, 17, "bold"))
    label(head, 1)
    for col, text in enumerate(["プレイヤー", "チャンピオン", "K/D/A"]):
        label(text, 2, col, 1, gray, (FONT, 9, "bold"), (14, 5))
        inner.grid_columnconfigure(col, weight=1, minsize=109)
    for i, values in enumerate(rows, 3):
        for col, value in enumerate(values):
            label(value, i, col, 1, font=("Consolas", 11, "bold") if col == 2 else (FONT, 11))
    label(score, len(rows) + 3, color=accent, font=(FONT, 11, "bold"), pady=(14, 3))
    tk.Label(panel, text="プレビューのため、Discordには投稿されません。", bg="#171B25",
             fg=gray, font=(FONT, 10)).pack(padx=21, pady=14)
    panel.bind("<Escape>", lambda _event: panel.destroy())


def about():
    messagebox.showinfo(TITLE,
        "Riot IDとAPIキーを入力し、「直近の試合を見る」を押します。\n"
        "自動通知は、試合の前に「Discord通知」タブから開始できます。\n\n"
        "設定はWindowsユーザーごとに暗号化します。APIキーとWebhook URLは非公開です。\n"
        "試合終了の検知は公式サポート対象外のLeague Client APIを使います。"
        "試合結果にはRiotの公式Web APIを使います。\n\n" + NOTICE)


class Window:
    def __init__(self, root):
        self.root = root
        root.title(TITLE)
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.stop = threading.Event()
        self.events = queue.Queue()
        self.busy = False
        self.editable = []
        try:
            self.saved = settings.load()
        except (OSError, ValueError):
            messagebox.showwarning(TITLE, "このPCで設定を開けませんでした。もう一度入力してください。")
            self.saved = {}
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background=BG)
        style.configure("TLabel", background=BG, foreground=FG, font=(FONT, 10))
        style.configure("Help.TLabel", foreground=MUTED, font=(FONT, 9))
        style.configure("TEntry", padding=6, fieldbackground="white", bordercolor="#BBC9D9")
        style.configure("TCombobox", padding=5, fieldbackground="white")
        style.configure("TButton", padding=(10, 6), font=(FONT, 10),
                        background="white", foreground=FG, bordercolor="#BCCBDA")
        style.configure("Big.TButton", foreground="white", background=BLUE,
                        font=(FONT, 11, "bold"), padding=(12, 9))
        style.map("Big.TButton", background=[("active", "#11488E"), ("disabled", "#6B819B")])
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab", font=(FONT, 10, "bold"), padding=(18, 7))
        style.map("TNotebook.Tab", background=[("selected", "#DFEBFF"), ("!selected", BG)],
                  foreground=[("selected", BLUE), ("!selected", MUTED)])
        panel = ttk.Frame(root, padding=(20, 14, 20, 14))
        panel.pack(fill="both", expand=True)
        header = ttk.Frame(panel)
        header.pack(fill="x", pady=(0, 12))
        ttk.Label(header, text="LoL 勝敗通知", font=(FONT, 17, "bold")).pack(side="left")
        ttk.Button(header, text="使い方", command=about).pack(side="right")
        self.tabs = ttk.Notebook(panel)
        self.tabs.pack(fill="both", expand=True)
        self.profile = ttk.Frame(self.tabs, padding=(3, 12, 3, 3))
        self.discord = ttk.Frame(self.tabs, padding=(3, 12, 3, 3))
        self.tabs.add(self.profile, text="1   Riot APIで戦績を見る")
        self.tabs.add(self.discord, text="2   Discord通知")
        row = ttk.Frame(self.profile)
        row.pack(fill="x")
        ttk.Label(row, text="Riot APIキー", font=(FONT, 10, "bold")).pack(side="left")
        ttk.Button(row, text="Riot公式サイトを開く ↗",
                   command=lambda: webbrowser.open("https://developer.riotgames.com/")).pack(side="right")
        self.token = self.entry(self.profile, "token", secret=True)
        self.note(self.profile, "RGAPI- から始まるキーを貼り付けます。開発用キーは24時間で失効します。")
        self.heading(self.profile, "自分のRiot ID", "例　Haru#JP1=はる")
        line = ttk.Frame(self.profile)
        line.pack(fill="x")
        self.platform = tk.StringVar(value=self.saved.get("platform", "JP1"))
        selector = ttk.Combobox(line, textvariable=self.platform, width=6,
                                values=tuple(riot.ROUTES), state="readonly", font=(FONT, 10))
        selector.pack(side="right", padx=(8, 0))
        self.editable.append(selector)
        self.owner = self.entry(line, "owner")
        self.note(self.profile, "右側はプレイするサーバーです。日本なら JP1 を選びます。")
        self.heading(self.profile, "友人のRiot ID（任意）", "1行に1人。自分と同じチームの人だけ掲載")
        self.friends = tk.Text(self.profile, height=3, width=47, wrap="none", undo=True,
                               relief="flat", font=(FONT, 10), padx=7, pady=5, fg=FG,
                               highlightthickness=1, highlightbackground="#BBC9D9",
                               highlightcolor=BLUE, background="white")
        self.friends.insert("1.0", self.saved.get("friends", ""))
        self.friends.pack(fill="both", expand=True)
        self.editable.append(self.friends)
        self.note(self.profile, "「=表示名」は省略できます。例　Sora#765=ソラ")

        self.heading(self.discord, "Discord Webhook URL", "投稿先のテキストチャンネル")
        self.url = self.entry(self.discord, "url", secret=True)
        self.note(self.discord, "Discordのサーバー設定 → 連携サービス → ウェブフックで作成します。")
        self.heading(self.discord, "LoLのフォルダー", "LeagueClient.exe がある場所")
        select = ttk.Frame(self.discord)
        select.pack(fill="x")
        browse = ttk.Button(select, text="参照", command=self.select_folder)
        browse.pack(side="right", padx=(6, 0))
        self.editable.append(browse)
        self.install = self.entry(select, "install", settings.default_install())
        self.note(self.discord, "試合が始まる前に自動通知を開始し、この画面を開いたままプレイします。")
        self.note(self.discord, "初回は通知用の websocket-client を自動でインストールします。")
        self.note(self.discord, "中断した試合の通知がある場合、終了から30分以内の再開で取得を再試行します。")
        ttk.Button(self.discord, text="通知文をメモ帳で開く", command=self.edit_text).pack(anchor="w", pady=(9, 0))
        self.note(self.discord, "勝利時の見出しは WIN_TITLE で変更できます。保存したらアプリを開き直します。")
        self.status = tk.StringVar(value="最初はAPIキーと自分のRiot IDだけで試せます。")
        self.banner = tk.Label(panel, textvariable=self.status, fg=TEAL, bg="#DFEFEC",
                               padx=10, pady=8, font=(FONT, 10), anchor="w", justify="left",
                               wraplength=455)
        self.banner.pack(fill="x", pady=(10, 10))
        self.action = ttk.Button(panel, text="直近の試合を見る", style="Big.TButton", command=self.launch)
        self.action.pack(fill="x")
        self.tabs.bind("<<NotebookTabChanged>>", self.caption)
        root.update_idletasks()
        root.minsize(root.winfo_reqwidth(), min(root.winfo_reqheight(), root.winfo_screenheight() - 85))
        self.root.after(150, self.refresh)

    def heading(self, parent, title, hint):
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=(11, 3))
        ttk.Label(row, text=title, font=(FONT, 10, "bold")).pack(side="left")
        ttk.Label(row, text=hint, style="Help.TLabel").pack(side="left", padx=(10, 0))

    def note(self, parent, text):
        ttk.Label(parent, text=text, style="Help.TLabel", wraplength=460).pack(anchor="w", pady=(5, 0))

    def entry(self, parent, field, fallback="", secret=False):
        var = tk.StringVar(value=self.saved.get(field, fallback))
        box = ttk.Entry(parent, textvariable=var, width=44, font=(FONT, 10), show="●" if secret else "")
        box.pack(fill="x", pady=(3, 0))
        self.editable.append(box)
        return var

    def select_folder(self):
        path = filedialog.askdirectory(title="LeagueClient.exe があるフォルダーを選択")
        if path:
            self.install.set(path)

    def edit_text(self):
        try:
            subprocess.Popen(["notepad.exe", str(Path(__file__).resolve().with_name("notify.py"))])
        except OSError:
            messagebox.showinfo(TITLE, "展開したフォルダー内の notify.py をメモ帳で開いてください。")

    def caption(self, _event=None):
        if not self.busy:
            self.action.configure(state="normal", text="直近の試合を見る" if self.tabs.index("current") == 0
                                  else "保存して自動通知を開始")

    def values(self):
        return {"token": self.token.get().strip(), "owner": self.owner.get().strip(),
                "platform": self.platform.get(), "friends": self.friends.get("1.0", "end-1c").strip(),
                "url": self.url.get().strip(), "install": self.install.get().strip().strip('"')}

    def controls(self, busy):
        self.busy = busy
        for widget in self.editable:
            normal = "readonly" if isinstance(widget, ttk.Combobox) else "normal"
            widget.configure(state="disabled" if busy else normal)

    def launch(self):
        if self.busy:
            self.stop.set()
            self.action.configure(text="停止中…", state="disabled")
            return
        values = self.values()
        auto = self.tabs.index("current") == 1
        try:
            riot.validate_key(values["token"])
            players = discord_post.players_from_text(values["owner"], values["friends"])
            if values["platform"] not in riot.ROUTES:
                raise ValueError("サーバーを選び直してください。")
            path = discord_post.webhook_path(values["url"]) if auto else None
            if auto and not (Path(values["install"]) / "LeagueClient.exe").is_file():
                raise ValueError("「参照」で LeagueClient.exe があるフォルダーを選択してください。")
        except (ValueError, riot.UserError) as exc:
            messagebox.showerror(TITLE, str(exc))
            return
        self.stop.clear()
        self.controls(True)
        self.action.configure(text="自動通知を停止" if auto else "読み込みを中止")
        self.say("Riotに接続しています。")
        threading.Thread(target=self.run, args=(values, players, path), daemon=True).start()

    def say(self, text, error=False):
        self.banner.configure(fg="#8C2525" if error else TEAL, bg="#FCE9E9" if error else "#DFEFEC")
        self.status.set(text)

    def run(self, values, players, path):
        def progress(text):
            self.events.put(("status", text))

        def show(stamp, card):
            self.events.put(("preview", (stamp, card)))

        try:
            service.run(values, players, path, self.stop, progress, show)
        except riot.Stopped:
            pass
        except riot.UserError as exc:
            self.events.put(("error", str(exc)))
        except (OSError, sqlite3.Error):
            self.events.put(("error", "設定または試合IDを保存できません。Windowsの保存先を確認してください。"))
        except Exception as exc:
            self.events.put(("error", f"処理が停止しました（{type(exc).__name__}）。設定と接続を確認してください。"))
        finally:
            self.events.put(("done", None))

    def refresh(self):
        while not self.events.empty():
            kind, value = self.events.get_nowait()
            if kind == "done":
                self.controls(False)
                self.caption()
                if self.stop.is_set():
                    self.say("停止しました。設定を変更できます。")
            elif kind == "preview":
                display_result(self.root, *value)
            else:
                self.say(value, kind == "error")
        self.root.after(150, self.refresh)

    def close(self):
        self.stop.set()
        self.root.destroy()


if __name__ == "__main__":
    ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    Window(root)
    root.mainloop()
