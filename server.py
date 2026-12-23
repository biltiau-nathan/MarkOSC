"""Serveur MarkOSC : pont entre la page web et AbletonOSC.

Repères (locators) Ableton reconnus :
  Mon morceau     -> un morceau de la setlist
  > Refrain       -> une section du morceau précédent
  STOP            -> arrête la lecture et prépare le morceau suivant
"""
import json
import logging
import os
import sys
import threading
import time

from flask import Flask, jsonify, request, send_from_directory
from pythonosc import dispatcher, osc_server, udp_client

import extra

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def load_config():
    cfg = {"web_host": "0.0.0.0", "web_port": 5050, "osc_host": "127.0.0.1",
           "osc_send_port": 11000, "osc_listen_port": 11001}
    try:
        with open(os.path.join(BASE_DIR, "config.json"), encoding="utf-8") as f:
            cfg.update(json.load(f))
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as exc:
        print(f"config.json illisible, valeurs par défaut utilisées : {exc}")
    return cfg


CFG = load_config()

logging.basicConfig(level=logging.INFO, stream=sys.stdout,
                    format="%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S")
logging.getLogger("werkzeug").setLevel(logging.WARNING)  # sinon une ligne par requête
log = logging.getLogger("MarkOSC")


class Bridge:
    def __init__(self, client):
        self.client = client
        self.lock = threading.RLock()
        self.playing = False
        self.tempo = 120.0
        self.time = 0.0
        self.length = None
        self.cues = []          # [(id_ableton, nom, beat)] triés par beat
        self.last_reply = 0.0
        self.hold_until = 0.0   # ignore les valeurs périmées juste après une commande
        self.queued = None      # id du repère en attente (mode quantifié)
        self.target = None      # beat demandé, tant que Live ne l'a pas confirmé
        self.sent_at = 0.0
        self.tries = 0
        self.track_names = []
        self.mix = {}           # (piste, "volume"/"mute"/"solo") -> valeur
        self.mix_hold = {}      # ignore les anciennes valeurs après un réglage
        self.mix_seen = 0.0     # dernière consultation de la page Mix
        self.count = None       # décompte en cours : (début, durée d'un temps)
        self.sends = {}         # (piste, return) -> niveau
        self.sends_seen = {}    # return -> dernière consultation
        self.beats_per_bar = 4
        self.loop = None        # id du repère en boucle
        self.store = {"active": "Principale", "lists": {}, "songs": {}}
        try:
            with open(STORE, encoding="utf-8") as f:
                self.store.update(json.load(f))
        except (OSError, ValueError):
            pass

    def send(self, address, *args, quiet=False):
        if not quiet:
            log.info("OSC -> %s %s", address, list(args))
        self.client.send_message(address, list(args))

    # ---------- réception ----------
    def on_message(self, address, *args):
        with self.lock:
            self.last_reply = time.time()
            if address == "/live/error":
                log.warning("AbletonOSC : %s", args)
                return
            prop = address.rsplit("/", 1)[-1]
            if address == "/live/song/get/track_names":
                names = [str(a) for a in args]
                if names != self.track_names:
                    self.track_names, self.mix, self.mix_hold, self.sends = names, {}, {}, {}
                return
            if address == "/live/track/get/send":
                if len(args) >= 3:
                    key = (int(args[0]), int(args[1]))
                    if time.time() >= self.mix_hold.get(key, 0):
                        self.sends[key] = float(args[2])
                return
            if address.startswith("/live/track/get/"):
                if len(args) >= 2 and prop in (*MIX_PROPS, METER):
                    key = (int(args[0]), prop)
                    if time.time() >= self.mix_hold.get(key, 0):
                        self.mix[key] = float(args[1])
                return
            if prop == "cue_points":
                self._set_cues(args)
                return
            if not args:
                return
            if prop == "signature_numerator":
                self.beats_per_bar = int(args[0])
            elif prop == "tempo":
                self.tempo = float(args[0])
            elif prop == "song_length":
                self.length = float(args[0])
            elif self.target is not None:
                if prop == "current_song_time":
                    self._confirm(float(args[0]))
                elif prop == "is_playing" and time.time() - self.sent_at > 0.25:
                    self.playing = bool(args[0])
            elif time.time() < self.hold_until:
                return
            elif prop == "is_playing":
                self.playing = bool(args[0])
            elif prop == "current_song_time":
                self._advance(float(args[0]))

    def _set_cues(self, args):
        # AbletonOSC répond : nom, beat, nom, beat...
        cues = [(i // 2, str(args[i]), float(args[i + 1])) for i in range(0, len(args) - 1, 2)]
        cues.sort(key=lambda c: c[2])
        if cues != self.cues:
            log.info("%d repère(s) reçu(s)", len(cues))
            self.cues = cues
            self.queued = None

    def _advance(self, new_time):
        previous, self.time = self.time, new_time
        if self.queued is not None:
            target = next((c[2] for c in self.cues if c[0] == self.queued), None)
            jumped = new_time < previous or new_time - previous > 2
            if target is None or (jumped and target - 0.1 <= new_time < target + 2) \
                    or previous < target <= new_time:
                self.queued = None
            return  # un saut demandé ne doit pas déclencher un STOP
        if not self.playing or not 0 < new_time - previous < 4:
            return
        if self.loop is not None:
            return
        songs = self.songs()
        for i, song in enumerate(songs):
            if not (song["start"] <= previous < song["end"] <= new_time):
                continue
            following = songs[i + 1] if i + 1 < len(songs) else None
            marker = any(is_stop(n) and abs(beat - song["end"]) < 0.01 for _, n, beat in self.cues)
            if marker or song["stop"] or not following:
                self.stop()
                if following:
                    self.locate(following["start"])
            elif abs(following["start"] - song["end"]) > 0.1:
                self.jump(following["id"])  # la setlist diffère de l'ordre de Live
            return

    def _confirm(self, live_time):
        """Vérifie que Live a bien sauté ; sinon renvoie la commande."""
        elapsed = time.time() - self.sent_at
        if elapsed < 0.25:
            return  # réponse peut-être antérieure au saut
        latest = self.target + elapsed * self.tempo / 60 + 1
        if self.playing and self.target - 0.5 <= live_time <= latest:
            self.time, self.target = live_time, None
        elif self.tries < 3:
            self.tries += 1
            if live_time >= self.target - 0.5 and live_time <= latest:
                self.play()  # bonne position mais lecture arrêtée
                self.sent_at = time.time()
                return
            log.info("Saut non confirmé (Live est à %.1f), nouvel essai %d", live_time, self.tries)
            self._go()
        else:
            log.warning("Live n'a pas suivi le saut vers le beat %.1f", self.target)
            self.target = None

    def _go(self):
        target = self.target
        self.sent_at = time.time()
        self.send("/live/song/set/current_song_time", float(target))
        self.time = target
        if self.playing:
            # Pendant la lecture, déplacer la tête suffit. Si elle s'est arrêtée
            # entre-temps, la vérification relance.
            return
        # À l'arrêt : laisser Live déplacer la tête avant de lancer la lecture
        sent = self.sent_at

        def start():
            with self.lock:
                if self.target == target and self.sent_at == sent:
                    self.play()

        threading.Timer(0.12, start).start()

    # ---------- setlist ----------
    def songs(self):
        songs = []
        for i, (cue_id, name, beat) in enumerate(self.cues):
            if is_stop(name):
                if songs and songs[-1]["end"] is None:
                    songs[-1]["end"] = beat
            elif name.startswith(">") and songs:
                songs[-1]["sections"].append(
                    {"id": cue_id, "name": name.lstrip("> "), "start": beat})
            else:
                if songs and songs[-1]["end"] is None:
                    songs[-1]["end"] = beat
                songs.append({"id": cue_id, "name": name.lstrip("> "), "start": beat,
                              "end": None, "sections": []})
        if songs and songs[-1]["end"] is None:
            start = songs[-1]["start"]
            songs[-1]["end"] = self.length if self.length and self.length > start else start + 32
        order = self.store["lists"].get(self.store["active"], [])
        songs.sort(key=lambda s: order.index(s["name"]) if s["name"] in order else len(order))
        for song in songs:
            extra = self.store["songs"].get(song["name"], {})
            song["stop"] = bool(extra.get("stop"))
            song["lyrics"] = extra.get("lyrics", "")
        return songs

    def save_setlist(self, data):
        with self.lock:
            name = str(data["name"]).strip() or "Principale"
            self.store["active"] = name
            if "order" in data:
                self.store["lists"][name] = data["order"]
            self.store["songs"].update(data.get("songs", {}))
            self.write_store()

    def write_store(self):
        with open(STORE + ".tmp", "w", encoding="utf-8") as f:
            json.dump(self.store, f, ensure_ascii=False, indent=2)
        os.replace(STORE + ".tmp", STORE)

    # ---------- mix personnels : un Return Live par personne ----------
    def personal(self, bus):
        with self.lock:
            self.mix_seen = self.sends_seen[bus] = time.time()
            return {"connected": time.time() - self.last_reply < 2.5,
                    "names": self.store.get("mixes", []),
                    "tracks": [{"id": i, "name": n, "value": self.sends.get((i, bus))}
                               for i, n in enumerate(self.track_names)]}

    def set_send(self, bus, track, value):
        with self.lock:
            if (track, bus) not in self.sends:
                return False
            value = min(1.0, max(0.0, float(value)))
            self.send("/live/track/set/send", track, bus, value, quiet=True)
            self.sends[(track, bus)] = value
            self.mix_hold[(track, bus)] = time.time() + 0.5
            return True

    def set_loop(self, cue_id):
        """Boucle sur une section ou un morceau ; None pour sortir."""
        with self.lock:
            if cue_id is not None:
                spans = []
                for song in self.songs():
                    starts = [(c["id"], c["start"]) for c in song["sections"]]
                    ends = [x[1] for x in starts[1:]] + [song["end"]]
                    spans += [(i, a, z) for (i, a), z in zip(starts, ends)]
                    spans.append((song["id"], song["start"], song["end"]))
                span = next((x for x in spans if x[0] == cue_id), None)
                if not span:
                    return False
                self.send("/live/song/set/loop_start", float(span[1]))
                self.send("/live/song/set/loop_length", float(span[2] - span[1]))
            self.send("/live/song/set/loop", int(cue_id is not None))
            self.loop = cue_id
            return True

    def snapshot(self):
        with self.lock:
            return {"connected": time.time() - self.last_reply < 2.5,
                    "playing": self.playing, "tempo": round(self.tempo, 1),
                    "time": self.time, "queued": self.queued, "loop": self.loop, "bar": self.beats_per_bar,
                    "count": self.count and {"id": self.count[0], "elapsed": time.time() - self.count[0],
                                             "beat": self.count[1]}, "songs": self.songs()}

    # ---------- mixage ----------
    def mixer(self):
        with self.lock:
            self.mix_seen = time.time()
            tracks = [{"id": i, "name": name,
                       **{p: self.mix.get((i, p)) for p in MIX_PROPS},
                       "level": self.mix.get((i, METER), 0)}
                      for i, name in enumerate(self.track_names)]
            return {"connected": time.time() - self.last_reply < 2.5, "tracks": tracks}

    def set_mix(self, track, prop, value):
        with self.lock:
            if prop not in MIX_PROPS or not 0 <= track < len(self.track_names):
                return False
            value = min(1.0, max(0.0, float(value)))
            if prop != "volume":
                value = int(value >= 0.5)
            self.send(f"/live/track/set/{prop}", track, value, quiet=prop == "volume")
            self.mix[(track, prop)] = value
            self.mix_hold[(track, prop)] = time.time() + 0.5
            return True

    def count_in(self, cue_id):
        """Une mesure de silence, une mesure décomptée, puis le morceau démarre."""
        with self.lock:
            cue = next((c for c in self.cues if c[0] == cue_id), None)
            if cue is None:
                return False
            if self.playing:
                self.stop()
            if self.loop is not None:
                self.set_loop(None)
            self.locate(cue[2])
            token, beat = time.time(), 60 / self.tempo
            self.count = (token, beat)

            def start():
                with self.lock:
                    if self.count and self.count[0] == token:
                        self.count = None
                        self.play()

            threading.Timer(2 * self.beats_per_bar * beat, start).start()
            return True

    # ---------- commandes ----------
    def stop(self):
        self.send("/live/song/stop_playing")
        self.playing = False
        self.queued = self.target = self.count = None
        self.hold_until = time.time() + 0.3

    def locate(self, beat):
        self.send("/live/song/set/current_song_time", float(beat))
        self.time = float(beat)
        self.hold_until = time.time() + 0.3

    def play(self):
        self.send("/live/song/continue_playing")
        self.playing = True
        self.hold_until = time.time() + 0.3

    def jump(self, cue_id, quantized=False):
        with self.lock:
            if self.loop is not None:
                self.set_loop(None)
            cue = next((c for c in self.cues if c[0] == cue_id), None)
            if cue is None:
                return False
            if quantized and self.playing:
                # Live attend la prochaine division de la quantification globale
                self.target = None
                self.send("/live/song/cue_point/jump", cue_id)
                self.queued = cue_id
            else:
                self.queued = None
                self.target, self.tries = cue[2], 0
                self._go()
            return True

    def transport(self, action, quantized=False):
        with self.lock:
            if action == "toggle_play":
                if self.count:
                    self.stop()
                    return True
                self.stop() if self.playing else self.play()
                return True
            if action == "stop":
                self.stop()
                return True
            songs = self.songs()
            if not songs or action not in ("prev", "next", "restart"):
                return False
            current = 0
            for i, song in enumerate(songs):
                if song["start"] <= self.time + 0.05 < song["end"]:
                    current = i
            if action == "next":
                if current == len(songs) - 1:
                    return True
                current += 1
            elif action == "prev":
                current = max(current - 1, 0)
            return self.jump(songs[current]["id"], quantized)

    def poll_forever(self):
        tick = 0
        while True:
            try:
                self.send("/live/song/get/is_playing", quiet=True)
                self.send("/live/song/get/current_song_time", quiet=True)
                if tick % 10 == 0:
                    for prop in ("tempo", "cue_points", "song_length", "signature_numerator"):
                        self.send(f"/live/song/get/{prop}", quiet=True)
                # Le mixeur n'est interrogé que si sa page est ouverte
                if tick % 5 == 0 and time.time() - self.mix_seen < 3:
                    self.send("/live/song/get/track_names", quiet=True)
                    for i in range(len(self.track_names)):
                        for prop in MIX_PROPS:
                            self.send(f"/live/track/get/{prop}", i, quiet=True)
            except OSError as exc:
                log.warning("Envoi OSC impossible : %s", exc)
                time.sleep(2)
            if tick % 2 == 0 and time.time() - self.mix_seen < 3:
                for i in range(len(self.track_names)):
                    self.send(f"/live/track/get/{METER}", i, quiet=True)
            if tick % 5 == 2:
                for bus, seen in list(self.sends_seen.items()):
                    if time.time() - seen < 3:
                        for i in range(len(self.track_names)):
                            self.send("/live/track/get/send", i, bus, quiet=True)
            tick += 1
            time.sleep(0.1)


MIX_PROPS = ("volume", "mute", "solo")


METER = "output_meter_level"
STORE = os.path.join(BASE_DIR, "setlists.json")


def is_stop(name):
    return name.strip().upper() == "STOP"


bridge = Bridge(udp_client.SimpleUDPClient(CFG["osc_host"], int(CFG["osc_send_port"])))
app = Flask(__name__, static_folder=None)  # ne pas exposer le dossier du projet


@app.get("/")
def index():
    return send_from_directory(BASE_DIR, "index.html")


@app.get("/mix")
def mix_page():
    return send_from_directory(BASE_DIR, "mix.html")


@app.get("/api/mix")
def get_mix():
    return jsonify(bridge.mixer())


@app.post("/api/mix/<int:track>/<prop>")
def set_mix(track, prop):
    value = (request.get_json(silent=True) or {}).get("value")
    if not isinstance(value, (int, float)):
        return jsonify(ok=False), 400
    ok = bridge.set_mix(track, prop, value)
    return jsonify(ok=ok), 200 if ok else 404


@app.get("/<any('moi','chant'):page>")
def extra_page(page):
    return send_from_directory(BASE_DIR, page + ".html")


@app.get("/style.css")
def style():
    return send_from_directory(BASE_DIR, "style.css")


@app.get("/api/perso/<int:bus>")
def get_personal(bus):
    return jsonify(bridge.personal(min(bus, 11)))


@app.post("/api/perso/<int:bus>/<int:track>")
def set_personal(bus, track):
    value = (request.get_json(silent=True) or {}).get("value")
    ok = isinstance(value, (int, float)) and bridge.set_send(bus, track, value)
    return jsonify(ok=ok), 200 if ok else 400


@app.post("/api/mixes")
def set_mixes():
    names = (request.get_json(silent=True) or {}).get("names")
    if not isinstance(names, list):
        return jsonify(ok=False), 400
    with bridge.lock:
        bridge.store["mixes"] = [str(n) for n in names][:12]
        bridge.write_store()
    return jsonify(ok=True)


@app.get("/edit")
def edit_page():
    return send_from_directory(BASE_DIR, "edit.html")


@app.get("/api/setlists")
def get_setlists():
    return jsonify(active=bridge.store["active"], lists=bridge.store["lists"], songs=bridge.songs())


@app.post("/api/setlists")
def post_setlists():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or "name" not in data:
        return jsonify(ok=False), 400
    bridge.save_setlist(data)
    return jsonify(ok=True)


@app.post("/api/loop")
def loop():
    ok = bridge.set_loop(request.args.get("id", type=int))
    return jsonify(ok=ok), 200 if ok else 404


@app.get("/api/state")
def get_state():
    return jsonify(bridge.snapshot())


def quantized_requested():
    return request.args.get("quantized") == "1"


@app.post("/api/jump/<int:cue_id>")
def jump(cue_id):
    ok = bridge.count_in(cue_id) if request.args.get("count") == "1" else bridge.jump(cue_id, quantized_requested())
    return jsonify(ok=ok), 200 if ok else 404


@app.post("/api/transport/<action>")
def transport(action):
    ok = bridge.transport(action, quantized_requested())
    return jsonify(ok=ok), 200 if ok else 400


def main():
    extra.install(app, bridge)
    disp = dispatcher.Dispatcher()
    disp.set_default_handler(bridge.on_message)
    listen = int(CFG["osc_listen_port"])
    try:
        osc = osc_server.ThreadingOSCUDPServer(("0.0.0.0", listen), disp)
    except OSError as exc:
        sys.exit(f"Port OSC {listen} indisponible ({exc}). MarkOSC tourne peut-être déjà.")
    threading.Thread(target=osc.serve_forever, daemon=True).start()
    threading.Thread(target=bridge.poll_forever, daemon=True).start()

    port = int(CFG["web_port"])
    log.info("OSC : envoi vers %s:%s, écoute sur %s", CFG["osc_host"], CFG["osc_send_port"], listen)
    log.info("Interface web : http://127.0.0.1:%s", port)
    try:
        app.run(host=CFG["web_host"], port=port, debug=False, threaded=True)
    except PermissionError:
        sys.exit(f"Le système refuse le port {port}. Utilise un port au-dessus de 1024, ex. 5050.")


if __name__ == "__main__":
    main()
