"""Ajouts au serveur : Master/Returns, mémoires de mix et décompte."""
import json
import socket
import threading
import time

from flask import jsonify, request


def install(app, bridge):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    sock.settimeout(0.5)
    live = {"master": None, "returns": [], "seen": 0}

    def send(**msg):
        sock.sendto(json.dumps(msg).encode(), ("127.0.0.1", 11002))

    def loop():
        while True:
            try:
                if time.time() - bridge.mix_seen < 3:
                    send(cmd="get")
                    live.update(json.loads(sock.recv(65535)), seen=time.time())
            except (OSError, ValueError):
                pass
            time.sleep(0.3)

    threading.Thread(target=loop, daemon=True).start()
    body = lambda: request.get_json(silent=True) or {}

    @app.get("/api/buses")
    def buses():
        bridge.mix_seen = time.time()
        return jsonify(ok=time.time() - live["seen"] < 2, master=live["master"], returns=live["returns"])

    @app.post("/api/buses")
    def set_bus():
        data = body()
        if "name" in data:
            send(cmd="new", name=str(data["name"])[:30])
        else:
            send(cmd="vol", target=data["target"], value=data["value"])
        return jsonify(ok=True)

    @app.get("/api/memories")
    def memories():
        return jsonify(sorted(bridge.store.get("memories", {})))

    @app.post("/api/memories")
    def memory():
        data = body()
        name = str(data.get("name", "")).strip()
        with bridge.lock:
            saved = bridge.store.setdefault("memories", {})
            if data.get("action") == "save" and name:
                tracks = bridge.mixer()["tracks"]
                saved[name] = {"tracks": {t["name"]: [t["volume"], t["mute"]] for t in tracks},
                               "returns": dict(live["returns"]), "master": live["master"]}
                bridge.write_store()
                return jsonify(ok=True)
            memo = saved.get(name)
            if not memo:
                return jsonify(ok=False), 404
            for i, track in enumerate(bridge.track_names):
                for prop, value in zip(("volume", "mute"), memo["tracks"].get(track, [])):
                    if value is not None:
                        bridge.set_mix(i, prop, value)
            for i, (bus, _) in enumerate(live["returns"]):
                if bus in memo["returns"]:
                    send(cmd="vol", target=i, value=memo["returns"][bus])
            if memo["master"] is not None:
                send(cmd="vol", target="m", value=memo["master"])
        return jsonify(ok=True)
