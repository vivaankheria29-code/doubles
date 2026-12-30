# Doubles

Add a pile of photos. Doubles finds each person in them and fills an envelope with every photo they're in, ready to hand out. It runs in your browser and everything stays on your computer.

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

- **Download everyone** gives you a ZIP with one folder per person.
- **Download** on a person gives you a ZIP of just their photos.
- **Share** makes a private link and QR code. Start with `doubles --lan` so people on your Wi-Fi can open it. Links work while Doubles is running, and you can turn them off.

Everyone in a group photo gets a copy, always the original file at full quality.

## Fix mistakes

- One person in two envelopes: open one and choose **Merge**.
- Wrong person in an envelope: open the photo, select the face, and say who it is.
- Strangers in the background: choose **Hide**.

People you've named, corrected or shared are never merged automatically. Recognition does make mistakes, most often with children, side views and small or blurry faces, so look through the envelopes before sharing.

## Options

| Option | What it does |
| --- | --- |
| `--lan` | Lets people on your network open share links |
| `--port 8000` | Port to run on |
| `--data ./data` | Where photos, face data and models are kept |
| `--threshold 0.4` | How alike two faces must be. Raise it if people get mixed together, lower it if they get split. Applies to newly added photos |
| `--no-browser` | Doesn't open the browser |

## Privacy

- Photos and face data are stored unencrypted in the data folder. Delete the folder to remove everything.
- The only thing downloaded is the face models, and nothing is uploaded.
- With `--lan`, other devices can open share links only. The rest of the app answers only to the computer it runs on.
- Links use plain HTTP, so use `--lan` on networks you trust.
- Face data is sensitive, and some places have laws about it. Ask people before sorting their photos.

## How it works

FastAPI and SQLite on the server, plain JavaScript in the browser with no build step. Faces are found with [YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) and compared with [SFace](https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface), both run by OpenCV. Similar faces are then grouped with average-linkage clustering, which never puts two faces from one photo in the same group (`doubles/grouping.py`).

Run the tests with `pip install -e '.[dev]'` and `pytest`.
