# Script Live : Master, Returns et création de mix (absents d'AbletonOSC). UDP/JSON, port 11002.
import json
import socket
from _Framework.ControlSurface import ControlSurface


class Extra(ControlSurface):
    def __init__(self, c_instance):
        ControlSurface.__init__(self, c_instance)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setblocking(False)
        self.sock.bind(("127.0.0.1", 11002))
        self.schedule_message(1, self.tick)

    def tick(self):
        try:
            while True:
                data, sender = self.sock.recvfrom(4096)
                self.handle(json.loads(data.decode("utf-8")), sender)
        except BlockingIOError:
            pass
        except Exception as exc:
            self.log_message("MarkOSCExtra: %s" % exc)
        self.schedule_message(1, self.tick)

    def handle(self, msg, sender):
        song = self.song()
        if msg["cmd"] == "vol":
            track = song.master_track if msg["target"] == "m" else song.return_tracks[int(msg["target"])]
            track.mixer_device.volume.value = max(0.0, min(1.0, float(msg["value"])))
        elif msg["cmd"] == "new" and len(song.return_tracks) < 12:
            song.create_return_track()
            song.return_tracks[-1].name = msg["name"]
        elif msg["cmd"] == "get":
            reply = {"master": song.master_track.mixer_device.volume.value,
                     "returns": [[t.name, t.mixer_device.volume.value] for t in song.return_tracks]}
            self.sock.sendto(json.dumps(reply).encode("utf-8"), sender)

    def disconnect(self):
        self.sock.close()
        ControlSurface.disconnect(self)


def create_instance(c_instance):
    return Extra(c_instance)
