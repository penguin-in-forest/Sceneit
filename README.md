# Sceneit

[한국어](README.ko.md) · [Instagram](https://www.instagram.com/sceneit.shorts/)

Sceneit is an open-source editor for Roblox shorts. Give it a gameplay recording and a one-line prompt. It picks clips, adds English or Korean captions, and lets you fine-tune the result in your browser before exporting a vertical MP4.

## Download for Mac

[Download Sceneit for Mac (.zip)](https://github.com/penguin-in-forest/Sceneit/releases/download/v0.1.0-macos.3/Sceneit-macos-arm64.zip)

Requires an Apple Silicon Mac and macOS 14 or later. The app is signed with Developer ID and notarized by Apple. Unzip the download and double-click `Sceneit.app` to open the browser editor. The editor menus are in Korean, so the steps below include the labels you'll see.

1. Choose **로그인 없이 샘플 편집해 보기** to open a sample with cuts and captions. It works without an account or API key.
2. Adjust the timeline if you like, then choose **편집 저장** to save your changes.
3. Choose **좋아요, 영상 뽑기** to render, then **MP4 받기** to download your 1080 × 1920 MP4.

[![A Roblox Chihuahua short edited with the Korean and English One Moment presets](docs/demo/chihuahua-moment.jpg)](https://github.com/penguin-in-forest/Sceneit/releases/download/v0.1.0-macos.2/Sceneit-Chihuahua-KO-EN.mp4)

[Watch the 7-second Korean and English comparison](https://github.com/penguin-in-forest/Sceneit/releases/download/v0.1.0-macos.2/Sceneit-Chihuahua-KO-EN.mp4)

## Edit your own footage

### Connect a model

Open **모델 선택** in the top bar and choose a connection.

| Connection | Setup |
| --- | --- |
| **ChatGPT** | Sign in through the local Codex CLI and select **모델 사용**. |
| **Claude** | Sign in through the local Claude Code CLI and select **모델 사용**. |
| **API** | Paste a key and select **API 키 적용**. Sceneit selects a default model that can process images. If the key format is ambiguous, choose the issuing provider. |

You can start CLI installation and sign-in from the connection menu. For API keys, Sceneit checks validity and model access on your first editing request. Keys entered in the editor are cleared when the app quits.

### Make a short

1. Choose **새 프로젝트**, add a gameplay recording, and describe the scene in one line. For example, “A Chihuahua tests three squishy floors in a Roblox obby.”
2. Under **편집 옵션**, choose `roblox_en` for English captions or `roblox_ko` for Korean. Both presets can choose the format automatically or let you pick a game introduction, a single moment, steps or a comparison, a creator message, or a first-person story.
3. Choose **시작** to generate cuts. Review the timeline, then choose **좋아요, 자막 넣기** to add captions. Use **자막 위치** to drag captions in the preview and **편집 저장** to save manual timeline edits.
4. Render and download the MP4. If rendering fails, **렌더링 다시 시도** retries with the saved cuts and captions.

During caption editing, **따라가는 반응 자막** lets you add a short reaction caption that follows a point in the video.

AI edits send extracted frames and your prompt to the provider you selected. Requests may count toward your plan's usage or incur API charges. Regenerating captions keeps manual cuts. Regenerating cuts rebuilds the timeline. The Mac app stores projects under `~/Library/Application Support/Sceneit/work`.

## Run from source on macOS

Install Git and Python 3.10 or later, then run these commands.

```sh
git clone https://github.com/penguin-in-forest/Sceneit.git
cd Sceneit
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/get_filmcraft.py
.venv/bin/python -m sceneit_fc.app
```

Leave the process running and open the [local editor](http://localhost:8000) in your browser. See the [FilmCraft setup script](scripts/get_filmcraft.py) for engine setup on other platforms and the [macOS packaging guide](macos/README.md) for building and signing the app.

You can also edit from the command line. The CLI defaults to Claude Code. Use `--model codex:` to connect through Codex.

```sh
.venv/bin/python -m sceneit_fc.run all gameplay --video clip.mp4 --preset roblox_en --situation "A Chihuahua tries a Roblox obby"
```

## Feedback and license

- [Report a bug or share editing feedback](https://github.com/penguin-in-forest/Sceneit/issues). Include your OS, the step you reached, and any error message.
- [Contributing and local tests (Korean)](CONTRIBUTING.md)
- [Benchmark and reproduction steps (Korean)](docs/benchmark.md)

Sceneit code and documentation use the [MIT license](LICENSE). [FilmCraft](https://github.com/storytold/filmcraft) and [bundled fonts](sceneit_fc/assets/fonts) have their own licenses. The Wakppu demo footage and audio are shared with permission and fall outside the MIT license.
