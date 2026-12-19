"""登録名の照合と、1試合につき1件のDiscord投稿。"""

import http.client
import json
import re
import unicodedata
from contextlib import closing
from urllib.parse import urlsplit


def key(name):
    """大小文字と全角・半角の違いを吸収し、タグまで照合する。"""
    return unicodedata.normalize("NFKC", name.strip()).casefold()


def players_from_text(owner, friends):
    # 先頭が自分。入力した順に名前を並べる。
    players = {}
    for i, line in enumerate([owner, *friends.splitlines()]):
        if i and not line.strip():
            continue
        where = f"友人の{i}行目" if i else "自分の欄"
        name, _, alias = line.partition("=")
        name = name.strip().replace("＃", "#")
        if not re.fullmatch(r"[^#\r\n]{1,30}#[^#\s]{1,10}", name):
            raise ValueError(f"{where}に「名前#タグ」の形でRiot IDを入力してください。")
        if any(key(name) == key(other) for other in players):
            raise ValueError(f"{where}のRiot IDが重複しています。")
        label = alias.strip() or name.split("#")[0].strip()
        if not label or len(label) > 30 or any(c in label for c in "\n\r<>@"):
            raise ValueError(f"{where}の表示名を見直してください。30文字までで、< > @ は使えません。")
        players[name] = label
    return players


def webhook_path(url):
    """Discordの受信Webhookだけを受け付ける。"""
    parts = urlsplit(url.strip())
    if (parts.scheme != "https"
            or parts.netloc.lower() not in {"discord.com", "discordapp.com",
                                             "canary.discord.com", "ptb.discord.com"}
            or not re.fullmatch(r"/api/(?:v\d+/)?webhooks/\d+/[A-Za-z0-9._-]+/?", parts.path)):
        raise ValueError("Discordの「ウェブフックURLをコピー」で取得したURLを貼り付けてください。")
    return parts.path.rstrip("/") + "?wait=true"


def post(path, embed, stop):
    body = json.dumps({"embeds": [embed], "allowed_mentions": {"parse": []}},
                      ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json", "User-Agent": "LoLResult/2.0"}
    for attempt in range(3):
        if stop.is_set():
            return "送信を停止しました。"
        # ?wait=true により、Discordが投稿を確定した応答を待つ。
        with closing(http.client.HTTPSConnection("discord.com", timeout=10)) as conn:
            try:
                conn.connect()
            except OSError:
                if attempt < 2 and not stop.wait(2):
                    continue
                return "接続できません。インターネット接続を確認してください。"
            try:
                conn.request("POST", path, body, headers)
                reply = conn.getresponse()
                data = reply.read()
            except (OSError, http.client.HTTPException):
                return "送信結果が不明です。Discordを確認してください。重複防止のため再送しません。"
            if 200 <= reply.status < 300:
                return None
            if reply.status == 429 and attempt < 2:
                try:
                    delay = float(json.loads(data)["retry_after"])
                except (ValueError, KeyError, TypeError):
                    delay = 3
                if 0 <= delay <= 60 and not stop.wait(delay + 0.3):
                    continue
            if reply.status in {401, 403, 404}:
                return "投稿できません。DiscordのWebhook URLとチャンネルの設定を確認してください。"
            return f"Discordへの投稿に失敗しました（HTTP {reply.status}）。"


