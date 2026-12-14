"""Download the MediaPipe Hand Landmarker model into gesture/models/.

Run once:  python -m gesture.download_model
"""

import urllib.request
from pathlib import Path

URL = "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task"
TARGET = Path(__file__).parent / "models" / "hand_landmarker.task"


def main() -> None:
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    if TARGET.exists() and TARGET.stat().st_size > 1_000_000:
        print(f"already present: {TARGET}")
        return
    print(f"downloading {URL} ...")
    urllib.request.urlretrieve(URL, TARGET)
    print(f"saved {TARGET} ({TARGET.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
