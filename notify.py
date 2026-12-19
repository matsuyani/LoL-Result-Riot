"""Discordの通知文。変更したら保存してアプリを開き直してください。"""

# 勝ったとき・負けたときの見出しは、この2行の引用符の中を書き換えます。
WIN_TITLE = "🟢 我々の勝利です"
LOSS_TITLE = "🔴 皆さんGO NEXTです"

# {n} には連勝数・連敗数が入ります。
WIN_STREAK = "🔥 現在{n}連勝中！"
LOSS_STREAK = "現在{n}連敗中"

import unicodedata
from datetime import datetime, timedelta, timezone

JST = timezone(timedelta(hours=9))
MODES = {
    400: "ノーマル ドラフト", 420: "ランク ソロ／デュオ", 430: "ノーマル",
    440: "ランク フレックス", 450: "ARAM", 490: "スイフトプレイ",
    720: "ARAM Clash", 2400: "ARAM メイヘム",
}


def clean(name):
    return str(name).replace(chr(96), "｀").replace("\r", " ").replace("\n", " ")


def width(word):
    return sum(0 if unicodedata.combining(ch) else
               2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in word)


def table(rows):
    """DiscordはMarkdown表を表示しないため、等幅の文字で列をそろえる。"""
    lines = [("プレイヤー", "チャンピオン", "K/D/A"), *rows]
    left = max(width(a) for a, _, _ in lines)
    mid = max(width(b) for _, b, _ in lines)
    if left + mid + 10 > 40:
        return "\n".join(f"{a}  /  {b}\n    K/D/A  {k}" for a, b, k in rows)
    return "\n".join(a + " " * (left - width(a) + 2)
                     + b + " " * (mid - width(b) + 2) + k for a, b, k in lines)


def build(game, roster, champions, record):
    """自分と同じチームで、登録済みのメンバーだけを1件の通知にする。"""
    allies = {p["puuid"]: p for p in game.team if p.get("puuid")}
    rows = []
    for puuid, alias in roster.items():
        if puuid not in allies:
            continue
        p = allies[puuid]
        name = champions.get(str(p.get("championId"))) or p.get("championName") or "不明"
        kda = "/".join(str(p.get(field, "–")) for field in ("kills", "deaths", "assists"))
        rows.append((clean(alias), clean(name), kda))
    title = (WIN_TITLE if game.win else LOSS_TITLE)[:128]
    mode = MODES.get(game.queue, {"CLASSIC": "サモナーズリフト", "ARAM": "ARAM"}.get(game.mode, game.mode))
    minutes, seconds = divmod(game.duration, 60)
    head = f"🎮 {mode}　｜　試合時間 {minutes}分{seconds:02d}秒"
    score = []
    if record is not None:
        wins, losses, streak = record
        if streak >= 2:
            score.append((WIN_STREAK if game.win else LOSS_STREAK).format(n=streak))
        date = datetime.fromtimestamp(game.end, JST).date()
        day = "本日" if date == datetime.now(JST).date() else f"{date.month}月{date.day}日"
        rate = f"{100*wins/(wins+losses):.1f}".removesuffix(".0")
        score.append(f"{day}の戦績　{wins}勝{losses}敗（勝率{rate}%）")
    else:
        score.append("戦績の集計は保留中です。")
    grid = table(rows)
    block = chr(96) * 3
    description = "\n".join([head, block, grid, block, *score])
    embed = {"title": title, "color": 0x16A373 if game.win else 0xE04754,
             "description": description}
    return embed, (title, head, rows, "\n".join(score))
