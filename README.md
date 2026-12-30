# Doubles

Add a pile of photos. Doubles finds each person in them and fills an envelope with every photo they're in, ready to hand out. It runs on your computer, and anyone on the same Wi-Fi can use it from their own browser.

## Run it

You need Python 3.10 or newer.

```sh
python3 -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install .
doubles
```

Your browser opens at http://localhost:8000. The first time you add photos, Doubles downloads two face models (about 39 MB). After that it works offline.

## Hand out photos

**Over Wi-Fi.** While Doubles is running, anyone on the same network can open the address it shows (or scan the QR code under **Wi-Fi: on**) and use the whole app: add photos, name people, fix mistakes, delete and download. Everyone works on the same photos and sees each other's changes within a few seconds.

On the computer running Doubles, the same button lets you switch others to view and download only, or to nothing. Start with `doubles --private` so no other device can connect at all.

If other devices can't open the address, allow Python through your computer's firewall. Guest and public Wi-Fi often stops devices from reaching each other.

**Yourself.**

- **Download everyone** gives you a ZIP with one folder per person.
- **Download** on a person gives you a ZIP of just their photos.
- **Share** on a person makes a link to only their photos. Set Wi-Fi to **Nothing** first if people shouldn't see everyone else's.

Everyone in a group photo gets a copy, always the original file at full quality.

## Fix mistakes

- One person in two envelopes: open one and choose **Merge**.
- Wrong person in an envelope: open the photo, select the face, and say who it is.
- Strangers in the background: choose **Hide**.

People you've named, corrected or shared are never merged automatically. Recognition does make mistakes, most often with children, side views and small or blurry faces, so look through the envelopes before sharing.

## Options

| Option | What it does |
| --- | --- |
| `--private` | Only this computer can connect |
| `--port 8000` | Port to run on |
| `--data ./data` | Where photos, face data and models are kept |
| `--threshold 0.4` | How alike two faces must be. Raise it if people get mixed together, lower it if they get split. Applies to newly added photos |
| `--no-browser` | Doesn't open the browser |

## Privacy

- Photos and face data are stored unencrypted in the data folder. Delete the folder to remove everything.
- The only thing downloaded is the face models, and nothing is uploaded.
- Wi-Fi access is on when you first start. There's no password, so anyone on the network can see, change and delete every photo in Doubles. On networks you don't trust, use `--private`.
- Deleting in Doubles never touches the files you added from, so keep your originals.
- Pages use plain HTTP, which isn't encrypted on the network.
- Face data is sensitive, and some places have laws about it. Ask people before sorting their photos.

## How it works

FastAPI and SQLite on the server, plain JavaScript in the browser with no build step. Faces are found with [YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) and compared with [SFace](https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface), both run by OpenCV. Similar faces are then grouped with average-linkage clustering, which never puts two faces from one photo in the same group (`doubles/grouping.py`).

Run the tests with `pip install -e '.[dev]'` and `pytest`.
