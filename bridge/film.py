"""Film a session: both screens to <folder>/game.mkv, and the game frame number of every picture to <folder>/frames.txt."""
import os
import subprocess

STEP = 4            # one picture every 4 game frames: 15 per second of game time
IDLE = 15           # pictures kept while nobody plays (a model is thinking); the rest of the wait is left out
SIZE = (256, 384)


class Film:
    def __init__(self, folder, popen=subprocess.Popen):
        os.makedirs(folder, exist_ok=True)
        self.folder, self.count, self.idle, self.error = folder, 0, 0, None
        self.index = open(os.path.join(folder, "frames.txt"), "w", buffering=1)
        # Matroska stays readable if the emulator is killed; 4:4:4 keeps the colours of single pixels
        self.out = popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % SIZE, "-r", "15",
                          "-i", "-", "-c:v", "libx264", "-threads", "1", "-preset", "veryfast", "-crf", "12", "-pix_fmt", "yuv444p",
                          os.path.join(folder, "game.mkv")], stdin=subprocess.PIPE, stderr=open(os.path.join(folder, "ffmpeg.log"), "w"))

    def add(self, img, frame, playing):
        self.idle = 0 if playing else self.idle + 1
        if self.error or img is None or self.idle > IDLE:
            return
        try:
            self.out.stdin.write(img.convert("RGB").tobytes())
            self.index.write(f"{frame}\n")
            self.count += 1
        except (OSError, ValueError) as e:       # a full disk must not stop the game
            self.error = f"{type(e).__name__}: {e}"

    def close(self):
        try:
            self.out.stdin.close()
            self.out.wait(timeout=20)
        except (OSError, subprocess.TimeoutExpired) as e:
            self.error = self.error or f"{type(e).__name__}: {e}"
        self.index.close()
        return {"folder": self.folder, "pictures": self.count, "error": self.error}
