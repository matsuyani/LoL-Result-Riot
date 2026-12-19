"""本人の戦績と重複防止。試合の参加者一覧や他人の成績はDBに保存しない。"""

import hashlib
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime

from notify import JST
from riot import UserError, Missing, Busy


@dataclass
class Game:
    match_id: str
    end: int
    duration: int
    queue: int
    mode: str
    team: list
    win: bool


def parse(info, match_id, owner):
    """リメイク・カスタム・勝敗のない試合・自分がいない試合は除く。"""
    queue = int(info.get("queueId") or 0)
    if (not queue or info.get("gameType") in {"CUSTOM_GAME", "TUTORIAL_GAME"}
            or info.get("gameMode") in {"TFT", "PRACTICETOOL", "CHERRY"}
            or info.get("isRemake") or info.get("invalid")):
        return None
    participants = info.get("participants") or []
    me = next((p for p in participants if p.get("puuid") == owner), None)
    if not me or type(me.get("win")) is not bool or not me.get("teamId"):
        return None
    if len({p.get("teamId") for p in participants}) != 2:
        return None
    if not any(p.get("teamId") != me["teamId"] and p.get("win") is not me["win"]
               and type(p.get("win")) is bool for p in participants):
        return None
    length = int(info.get("gameDuration") or 0)
    if length > 86400:
        length //= 1000
    start = int(info.get("gameStartTimestamp") or info.get("gameCreation") or 0) // 1000
    end = int(info.get("gameEndTimestamp") or 0) // 1000
    if not length and end and start:
        length = end - start
    if not end and start:
        end = start + length
    if length <= 0 or not end:
        return None
    if length < 300 and any(p.get("gameEndedInEarlySurrender") for p in participants):
        return None
    team = [p for p in participants if p.get("teamId") == me["teamId"]]
    return Game(match_id, end, length, queue, info.get("gameMode") or "LoL", team, me["win"])


class History:
    def __init__(self, folder, api, roster):
        self.owner = next(iter(roster))
        self.user = hashlib.sha256(self.owner.encode()).hexdigest()
        self.api = api
        self.db = sqlite3.connect(folder / "matches.db", timeout=8)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS matches(id TEXT PRIMARY KEY, state TEXT);
            CREATE TABLE IF NOT EXISTS results(
              owner TEXT, mid TEXT, ended INTEGER, won INTEGER, PRIMARY KEY(owner, mid));
            CREATE TABLE IF NOT EXISTS waiting(
              owner TEXT, mid TEXT, created INTEGER, PRIMARY KEY(owner, mid));
        """)
        with self.db:
            self.db.execute("DELETE FROM waiting WHERE created < ?", (int(time.time()) - 1800,))

    def close(self):
        self.db.close()

    def full(self, mid):
        info = self.api.match(mid)
        game = parse(info, mid, self.owner)
        if game:
            with self.db:
                self.db.execute("INSERT OR REPLACE INTO results VALUES (?,?,?,?)",
                                (self.user, mid, game.end, int(game.win)))
        return game

    def latest(self):
        self.api.status("直近の試合をRiotから取得しています。")
        for i, mid in enumerate(self.api.ids(self.owner)):
            if i >= 30:
                break
            try:
                game = self.full(mid)
            except Missing:
                continue
            if game:
                return game
        raise UserError("対象の試合が見つかりません。プレイしたサーバーとRiot IDを確認してください。")

    def record(self, game):
        """試合終了日の通算と、前日から続く連勝・連敗を区別して数える。"""
        self.api.status("日本時間で、その日の戦績と連勝・連敗を集計しています。")
        midnight = int(datetime.fromtimestamp(game.end, JST).replace(
            hour=0, minute=0, second=0, microsecond=0).timestamp())
        # 終了直後は履歴の一覧に今回の試合がまだ載らない場合がある。
        wins, losses, streak = int(game.win), int(not game.win), 1
        continuing = True
        for i, mid in enumerate(self.api.ids(self.owner)):
            if mid == game.match_id:
                continue
            if i >= 80:
                return None
            row = self.db.execute("SELECT ended,won FROM results WHERE owner=? AND mid=?",
                                  (self.user, mid)).fetchone()
            if row is None:
                earlier = self.full(mid)
                if earlier is None:
                    continue
                ended, won = earlier.end, earlier.win
            else:
                ended, won = row
            if ended > game.end:
                continue
            if continuing and won == game.win:
                streak += 1
            else:
                continuing = False
            if ended >= midnight:
                wins += int(won)
                losses += int(not won)
            elif not continuing:
                break
        return wins, losses, streak

    def summary(self, game):
        try:
            return self.record(game)
        except (Missing, Busy):
            return None

    def already(self, mid):
        # v1 は数字部分だけを記録していた。日本サーバーの旧記録も尊重する。
        old = mid[4:] if mid.startswith("JP1_") else mid
        return self.db.execute("SELECT 1 FROM matches WHERE id IN (?,?)", (mid, old)).fetchone()

    def pending(self):
        return [row[0] for row in self.db.execute(
            "SELECT mid FROM waiting WHERE owner=? ORDER BY created", (self.user,))]

    def remember(self, mid):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO waiting VALUES (?,?,?)",
                            (self.user, mid, int(time.time())))

    def forget(self, mid):
        with self.db:
            self.db.execute("DELETE FROM waiting WHERE owner=? AND mid=?", (self.user, mid))

    def reserve(self, mid):
        # Discordの応答を待つ間に同じイベントがもう一度届いても、1件だけにする。
        with self.db:
            claimed = self.db.execute("INSERT OR IGNORE INTO matches VALUES (?, 'sending')",
                                      (mid,)).rowcount
            self.db.execute("DELETE FROM waiting WHERE owner=? AND mid=?", (self.user, mid))
        return bool(claimed)

    def sent(self, mid, error):
        with self.db:
            self.db.execute("UPDATE matches SET state=? WHERE id=?",
                            ("unconfirmed" if error else "sent", mid))
