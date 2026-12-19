"""PC上のLoLクライアントから、試合の開始と終了のイベントを受け取る。"""

import base64
import http.client
import json
import ssl
from contextlib import closing
from pathlib import Path

import websocket


PHASE = "/lol-gameflow/v1/gameflow-phase"
SESSION = "/lol-gameflow/v1/session"
RESULT = "/lol-end-of-game/v1/eog-stats-block"
PLAYING = {"GameStart", "InProgress", "Reconnect"}
ENDING = {"WaitingForStats", "PreEndOfGame", "EndOfGame"}
LOCAL = "127.0.0.1"


def number(value):
    return str(value) if str(value).isdecimal() and int(value) > 0 else ""


class Client:
    def __init__(self, install):
        # LoL起動中だけ存在するローカル接続情報。保存も外部送信もしない。
        line = (Path(install) / "lockfile").read_text(encoding="utf-8").strip()
        app, pid, port, secret, scheme = line.split(":", 4)
        if (app.lower() != "leagueclient" or scheme != "https"
                or not pid.isdecimal() or not secret or not 0 < int(port) < 65536):
            raise ValueError("接続情報を読み取れません。")
        self.port = int(port)
        token = base64.b64encode(("riot:" + secret).encode()).decode("ascii")
        self.headers = {"Authorization": "Basic " + token}
        # Riotがローカルで使用する自己署名証明書への対応。接続先はループバック固定。
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.context.check_hostname = False
        self.context.verify_mode = ssl.CERT_NONE

    def get(self, path):
        try:
            with closing(http.client.HTTPSConnection(
                    LOCAL, self.port, context=self.context, timeout=2)) as conn:
                conn.request("GET", path, headers=self.headers)
                resp = conn.getresponse()
                if resp.status == 200:
                    return json.loads(resp.read())
        except (OSError, ValueError, http.client.HTTPException):
            pass  # 起動中やリザルトの準備中はデータがないことがある。
        return None

    def connect(self):
        ws = websocket.create_connection(
            f"wss://{LOCAL}:{self.port}/", header=self.headers,
            sslopt={"cert_reqs": ssl.CERT_NONE, "check_hostname": False},
            http_no_proxy=[LOCAL], suppress_origin=True, redirect_limit=0, timeout=5,
        )
        try:
            for path in (SESSION, PHASE, RESULT):
                ws.send(json.dumps([5, "OnJsonApiEvent" + path.replace("/", "_")]))
            ws.settimeout(0.6)
            return ws
        except Exception:
            ws.close()
            raise


class MatchEvents:
    """参加中の試合IDと終了イベントを対応させる。起動前の試合には反応しない。"""
    def __init__(self, platform, status):
        self.platform = platform
        self.status = status
        self.active = False
        self.game_id = ""
        self.custom = False
        self.last = ""

    def accept(self, client, uri, data):
        if uri == RESULT:
            if not self.active or not isinstance(data, dict):
                return
            current = number(data.get("gameId"))
            if not current or self.game_id and current != self.game_id:
                return
            self.game_id = current
            self.custom |= data.get("gameType") in {"CUSTOM_GAME", "TUTORIAL_GAME"}
        else:
            if uri == PHASE and isinstance(data, str):
                phase = data
                session = client.get(SESSION) if phase in PLAYING | ENDING else {}
            elif uri == SESSION and isinstance(data, dict):
                phase, session = data.get("phase"), data
            else:
                return
            game = (session or {}).get("gameData") or {}
            current = number(game.get("gameId"))
            if phase in PLAYING:
                if not self.active or (current and current != self.game_id):
                    self.active, self.custom, self.game_id = True, False, ""
                    self.status("試合中です。終了後にRiotから戦績を取得します。")
                self.game_id = current or self.game_id
                self.custom |= bool(game.get("isCustomGame"))
                return
            if not self.active:
                return
            if phase not in ENDING:
                if phase in {"Lobby", "Matchmaking", "ChampSelect", "TerminatedInError"}:
                    self.active = False
                return
            if current and self.game_id and current != self.game_id:
                return
            self.game_id = self.game_id or current
            if not self.game_id:
                block = client.get(RESULT) or {}
                self.game_id = number(block.get("gameId"))
                if not self.game_id:
                    self.status("終了情報を受け取りました。試合IDの確定待ちです。")
                    return
        self.active = False
        if self.custom:
            self.status("カスタム試合は対象外です。次の試合を待っています。")
            return
        mid = self.platform + "_" + self.game_id
        if mid != self.last:
            self.last = mid
            return mid


def completed(install, platform, stop, status):
    tracker = MatchEvents(platform, status)
    while not stop.is_set():
        try:
            client = Client(install)
            with closing(client.connect()) as ws:
                status("LoLに接続しました。自動通知が有効です。")
                session = client.get(SESSION)
                if isinstance(session, dict) and session.get("phase"):
                    mid = tracker.accept(client, SESSION, session)
                else:
                    mid = tracker.accept(client, PHASE, client.get(PHASE))
                if mid:
                    yield mid
                while not stop.is_set():
                    try:
                        raw = ws.recv()
                    except websocket.WebSocketTimeoutException:
                        continue
                    if not raw:
                        break
                    packet = json.loads(raw)
                    if not isinstance(packet, list) or len(packet) < 3 or packet[0] != 8:
                        continue
                    item = packet[2]
                    if not isinstance(item, dict) or item.get("eventType") == "Delete":
                        continue
                    mid = tracker.accept(client, item.get("uri"), item.get("data"))
                    if mid:
                        yield mid
        except FileNotFoundError:
            status("自動通知を開始しました。LoLの起動を待っています。")
        except (OSError, ValueError, websocket.WebSocketException, http.client.HTTPException):
            status("LoLに再接続しています。LoLクライアントを開いたままにしてください。")
        stop.wait(3)
