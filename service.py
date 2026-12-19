"""画面の操作とRiot APIをつなぐ。プレビューからはDiscordへ送らない。"""

import importlib
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import discord_post
import notify
import riot
import settings
from history import History


def load_listener(status, stop):
    # 履歴の表示はPythonの標準機能だけで動く。自動通知で初めてWebSocketが必要になる。
    target = settings.FOLDER / "vendor"
    if str(target) not in sys.path:
        sys.path.insert(0, str(target))
    if not (target / "websocket" / "__init__.py").is_file():
        status("初回の自動通知に必要なライブラリを準備しています。")
        requirements = Path(__file__).with_name("requirements.txt")
        cmd = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
               "--no-input", "--only-binary=:all:", "--target", str(target),
               "--upgrade", "-r", str(requirements)]
        try:
            result = subprocess.run(cmd, timeout=120, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode:
                raise OSError
        except (OSError, subprocess.TimeoutExpired):
            raise riot.UserError("自動通知を準備できませんでした。ネット接続とPythonのpipを確認してください。直近の試合は表示できます。") from None
        importlib.invalidate_caches()
    if stop.is_set():
        raise riot.Stopped
    try:
        import league
    except ImportError:
        raise riot.UserError("websocket-client を読み込めません。はじめに.txt の手順を確認してください。") from None
    return league


def deliver(mid, history, roster, names, path, stop, status):
    if history.already(mid):
        history.forget(mid)
        return
    history.remember(mid)
    # 待機中に戦績を巡回せず、受け取った試合IDだけを照会する。
    status("試合終了を検知しました。Riotで結果を確認しています。")
    for delay in (0, 2, 4, 7, 12, 20, 30, 45, 60, 90):
        if stop.wait(delay):
            raise riot.Stopped
        try:
            game = history.full(mid)
            break
        except (riot.Missing, riot.Busy):
            status("Riotが結果を準備しています。この試合だけを再確認します。")
    else:
        raise riot.UserError("試合結果がまだ届きません。30分以内に通知を再開すると、この試合を再取得します。")
    if not game:
        history.forget(mid)
        status("本人の勝敗が確定した対象試合ではないため、次の試合を待っています。")
        return
    report, _ = notify.build(game, roster, names, history.summary(game))
    if stop.is_set():
        raise riot.Stopped
    if history.reserve(mid):
        error = discord_post.post(path, report, stop)
        history.sent(mid, error)
        if error:
            raise riot.UserError(error)
        status("Discordに投稿しました。次の試合を待っています。")


def run(values, players, path, stop, status, preview):
    api = riot.Riot(values["token"], values["platform"], stop, status)
    roster = api.accounts(players)
    if stop.is_set():
        raise riot.Stopped
    settings.save(values)
    with closing(History(settings.FOLDER, api, roster)) as history:
        if path is None:
            game = history.latest()
            record = history.summary(game)
            names = riot.champions(settings.FOLDER)
            _, display = notify.build(game, roster, names, record)
            if not stop.is_set():
                preview(game.end, display)
                status("戦績を取得しました。Discordには投稿していません。")
            return
        listener = load_listener(status, stop)
        status("チャンピオンの日本語名を準備しています。")
        names = riot.champions(settings.FOLDER)
        for mid in history.pending():
            if mid.startswith(values["platform"] + "_"):
                deliver(mid, history, roster, names, path, stop, status)
        for mid in listener.completed(values["install"], values["platform"], stop, status):
            deliver(mid, history, roster, names, path, stop, status)
