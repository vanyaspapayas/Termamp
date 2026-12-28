import os
import subprocess
import tempfile
import json
import time
import threading
import pathlib
import socket
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum

@dataclass(frozen=True)
class TrackEntry:
    name: str
    author: str
    track_order: int
    length: int
    path: str   
    album_id: int | None = None

class PlayerState(Enum):
    STOPPED = "stopped"
    PLAYING = "playing"
    PAUSED = "paused"

BASE = pathlib.Path(__file__).parent.parent
class AbstractPlayer(ABC):
    @abstractmethod
    def play(self, file):
        ...

    @abstractmethod
    def stop(self):
        ...

    @abstractmethod
    def pause(self):
        ...

    @abstractmethod
    def resume(self):
        ...

    @abstractmethod
    def load_queue(self, tracks, start_index=0):
        ...

    @abstractmethod
    def goto(self, offset):
        ...

    @abstractmethod
    def seek_rel(self, sec):
        ...

    @abstractmethod
    def seek_abs(self, sec):
        ...   

    @abstractmethod
    def close(self):
        ...

    def __enter__(self):
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

class mpvPlayer(AbstractPlayer):
    def __init__(self, storage=None, console = None):
        self.socket_path = os.path.join(tempfile.gettempdir(), f"termamp-{os.getpid()}.sock")

        self.proc = subprocess.Popen(
            [
                "mpv",
                "--no-video",
                "--no-terminal",
                "--idle=yes",
                f"--input-ipc-server={self.socket_path}",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )   

        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)

        now = time.time()
        end = now
        while end - now <= 2:
            end = time.time()
            time.sleep(0.15)
            try: 
                self.sock.connect(self.socket_path) 
                # print(self.sock)
                break
            except:
                pass
        else:
            self.close() 
            raise TimeoutError

        self.queue = []
        self.index = 0
        self.storage = storage
        self.state = PlayerState.STOPPED
        threading.Thread(target=self._check_events, daemon=True).start()

    def _send(self, command):
        payload = {"command": command}
        self.sock.sendall((json.dumps(payload) + '\n').encode('utf-8'))
    
    def close(self):
        try:
            self._send(['quit'])
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=2)  
        except subprocess.TimeoutExpired:
            self.proc.terminate()
            self.proc.wait()

        pathlib.Path(self.socket_path).unlink(missing_ok=True)

    def play(self, file):
        self.state = PlayerState.PLAYING
        self.resume()
        self._send(['loadfile', str(file)])

    def stop(self):
        self.state = PlayerState.STOPPED
        self._send(['stop'])

    def pause(self):
        self.state = PlayerState.PAUSED
        self._send(['set_property', 'pause', True])

    def resume(self):
        self.state = PlayerState.PLAYING
        self._send(['set_property', 'pause', False])

    def seek_rel(self, sec):
        self._send(['seek', str(sec), 'relative'])

    def seek_abs(self, sec):
        self._send(['seek', str(sec), 'absolute'])

    def volume_rel(self, sec):
        self._send(["add", "volume", sec])

    def volume_abs(self, sec):
        self._send(["set_property", "volume", sec])

    def _play_current(self):
        if self.storage is not None:
            self.play(self.storage.get_path(self.queue[self.index]))
        else:
            self.play(self.queue[self.index])

    def _check_events(self):
        try:
            with self.sock.makefile('r', encoding='utf-8') as stream:
                for line in stream:
                    data = json.loads(line)
                    if data.get('event') == 'end-file' and data.get('reason') == 'eof':
                        self.index += 1
                        if self.index < len(self.queue):
                            self._play_current()
                        else:
                            self.stop()
        except OSError:
            pass

    def load_queue(self, tracks, start_index=0):
        if not tracks: return
        if not(0 <= start_index < len(tracks)):
            raise IndexError('index out of range')
        self.index = start_index
        self.queue = tracks
        self._play_current()

    def goto(self, offset):
        if not self.queue: return
        self.index += offset
        if self.index < 0: self.index = 0
        if self.index >= len(self.queue): self.index = len(self.queue) - 1
        self._play_current()

    def get_queue(self):
        return self.queue

    def get_index(self):
        return self.index

    def get_status(self):
        return {"index": self.index, "queue": self.queue, "state": self.state}

    
    

if __name__ == "__main__":
    # with mpvPlayer() as player:
    #     player.play("/Users/vanyaspapayas/termamp/music/Aphex/02. Cornish Acid.mp3")
    #     time.sleep(3)
    #     player.pause()
    #     time.sleep(2)
    #     player.resume()
    #     time.sleep(3)
    #     player.seek_rel(15)
    #     time.sleep(5)
    #     player.seek_abs(0)
    #     time.sleep(5)

    tracks = [
        BASE / "music/Aphex/01. 4.mp3",
        BASE / "music/Aphex/02. Cornish Acid.mp3",
        BASE / "music/Aphex/03. Peek 82454201.mp3",
    ]
    with mpvPlayer() as player:
        player.load_queue(tracks)   
        time.sleep(3)
        player.goto(1)              
        time.sleep(3)
        player.goto(-1)             
        time.sleep(3)
        player.goto(1000)
        time.sleep(5)