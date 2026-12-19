<div align="center">

# Sceneit

**Turn raw Roblox gameplay into a captioned vertical short with one line of prompt.**

[![Release](https://img.shields.io/github/v/release/penguin-in-forest/Sceneit?include_prereleases&label=release)](https://github.com/penguin-in-forest/Sceneit/releases)
[![macOS 14+ · Apple Silicon](https://img.shields.io/badge/macOS-14%2B%20·%20Apple%20Silicon-black?logo=apple)](#download-for-mac)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)](#run-from-source)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Tests](https://github.com/penguin-in-forest/Sceneit/actions/workflows/tests.yml/badge.svg)](https://github.com/penguin-in-forest/Sceneit/actions/workflows/tests.yml)

[**Download for Mac**](https://github.com/penguin-in-forest/Sceneit/releases/download/v0.1.0-macos.5/Sceneit-macos-arm64.zip) · [User guide (PDF, Korean)](docs/Sceneit-Guide-KO.pdf) · [한국어](README.ko.md) · [Instagram](https://www.instagram.com/sceneit.shorts/) · [Benchmark](docs/benchmark.md)

<a href="https://github.com/penguin-in-forest/Sceneit/releases/download/v0.1.0-macos.2/Sceneit-Chihuahua-KO-EN.mp4">
  <img src="docs/demo/chihuahua-moment.jpg" width="560" alt="The same Roblox clip edited by Sceneit with the Korean and English presets, side by side">
</a>

<sub>▶ Watch the 7-second Korean vs. English example from v0.1.0-macos.2</sub>

</div>

---

Sceneit is an open-source AI editor for Roblox shorts. Drop in a gameplay recording, describe the scene in one sentence, and Sceneit picks the clips, writes English or Korean captions in the style of real viral reels, and hands you a timeline you can fine-tune in the browser before exporting a 1080 × 1920 MP4.

> **~92 seconds, ~$0.43.** In our [benchmark run](docs/benchmark.md), a 28-second raw clip became a finished 21-second short with 6 cuts and 45 caption cards, from new project to saved MP4, on an M1 Pro.

## Highlights

- **One-line prompt → finished short.** AI chooses the moments, the cut rhythm, the caption font set, and the copy.
- **Presets built from real data.** `roblox_en` reflects 119 reels from 10 high-view English accounts; `roblox_ko` reflects 369 reels from 26 Korean accounts. The Korean preset selects a format automatically. The English preset also offers five manual choices.
- **Quick edit.** With the Korean preset and ChatGPT via Codex, you can request cuts and captions together. Sceneit checks the draft and switches to the usual cut review if the quick edit fails.
- **Sound-aware cuts.** Sceneit uses audio cues to avoid cutting through speech or sound effects.
- **Reaction captions & narration.** `roblox_ko` keeps a fixed title and adds a few short reactions timed to the moment; `roblox_en` can voice a game intro with word-by-word captions.
- **Human in the loop.** Review cuts before captions, drag captions in the preview, add reaction captions that follow a point on screen, and re-render without losing manual edits.
- **Bring your own model.** Works with Claude Code, Codex (ChatGPT), or an API key. A no-login sample project lets you try the editor with no account at all.
- **Mac download.** Developer ID signed and notarized by Apple. Double-click to open the editor in your browser.

## See it in action

<table>
  <tr>
    <td width="50%"><img src="docs/images/editor-new-project.jpg" alt="New project screen: source preview on the left, one-line situation and preset options on the right"></td>
    <td width="50%"><img src="docs/images/editor-finished.jpg" alt="Finished short in the editor with captions, ready to download as MP4"></td>
  </tr>
  <tr>
    <td align="center"><sub><b>1. Start.</b> Drop in a recording, write one line, pick a preset.</sub></td>
    <td align="center"><sub><b>2. Finish.</b> Drag captions, tweak the timeline, download the MP4.</sub></td>
  </tr>
</table>

### Plain prompt vs. Sceneit preset

<img src="docs/images/ko-preset-comparison.jpg" alt="Three edits from a one-line request next to three edits from the Sceneit Korean preset, same Chihuahua clip">

Same clip, same model, three runs each. Asked with one line, the model narrates the whole clip with 5–7 captions. The `roblox_ko` preset edits like real Korean reels instead: a fixed title and only 0–3 reaction captions.

### Reactions that land on the moment

<img src="docs/images/reaction-captions.jpg" alt="Three Korean shorts, each with a reaction caption at its key moment">

Korean reaction captions appear exactly when something happens: flipping inside a ball track, wobbling on a ramp, players gathering again.

<sub>Footage: “Track and Friends” by Tiagittos ([archive.org](https://archive.org/details/wholeseriesofgameplay), CC BY-SA 4.0) and “The First ROBLOX Video” by DannyTrex ([archive.org](https://archive.org/details/first_200903), CC0). Excerpts edited and captioned by Sceneit with original audio removed; this compilation is shared under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).</sub>

## How it works

<img src="docs/images/how-it-works.svg" alt="Pipeline: see frames, listen to sound, AI cuts, AI captions, you review, render a 1080 by 1920 MP4">

1. **See.** Sceneit samples a frame every 0.5 seconds and tiles them into contact sheets the model can read at a glance.
2. **Listen.** It measures loud moments locally and, if a speech API key is set, transcribes speech with word timings.
3. **Cut.** The model picks the moments and the editing format; cuts are placed directly on a vertical FilmCraft timeline, with no intermediate files.
4. **Caption.** The model writes captions in the preset's tone, which are then rule-checked and laid out as styled caption tracks.
5. **Render.** [FilmCraft](https://github.com/storytold/filmcraft) renders the final H.264 MP4. There's no ffmpeg dependency.

## Download for Mac

[**Download Sceneit for Mac (.zip)**](https://github.com/penguin-in-forest/Sceneit/releases/download/v0.1.0-macos.5/Sceneit-macos-arm64.zip): Apple Silicon, macOS 14 or later.

Unzip and double-click `Sceneit.app` to open the browser editor. The editor follows your browser language (English or Korean); switch any time with the language button in the top bar.

1. Choose **Try a sample, no sign-in** to open a sample with cuts and captions. No account or API key needed.
2. Adjust the timeline if you like, then choose **Save edits**.
3. Choose **Looks good, render video** to render, then **Download MP4** to get your 1080 × 1920 MP4.

## Edit your own footage

### 1. Connect a model

Open **Connect AI** in the top bar and choose a connection.

| Connection | Setup |
| --- | --- |
| **ChatGPT** | Sign in through the local Codex CLI and select **Use model**. |
| **Claude** | Sign in through the local Claude Code CLI and select **Use model**. |
| **API** | Paste a key and select **Apply API key**. Sceneit selects a default model that can process images. If the key format is ambiguous, choose the issuing provider. |

You can start CLI installation and sign-in from the connection menu. For API keys, Sceneit checks validity and model access on your first editing request. Keys entered in the editor are cleared when the app quits.

### 2. Make a short

1. Choose **New project**, add a gameplay recording, and describe the scene in one line, e.g. *“A Chihuahua tests three squishy floors in a Roblox obby.”*
2. Under **Shorts preset**, choose **English** or **한국어**. Preview the caption style before you start. Korean uses automatic format selection. For English, keep Auto or choose Game intro, One moment, Steps / comparison / list, Creator message, or First-person story.
3. Choose **Start editing** to generate cuts. Review the timeline, then choose **Looks good, add captions**. Use **Caption position** to drag captions in the preview and **Save edits** to keep manual timeline edits.
4. Render and download the MP4. If rendering fails, **Retry render** tries again with the saved cuts and captions.

During caption editing, **Tracking reaction caption** adds a short reaction caption that follows a point in the video.

### Optional tools

- **Quick edit** is off by default. In a new project, connect ChatGPT via Codex, select the Korean preset and turn on **Quick edit**. Review both tracks at the captions step. If the combined request, timing checks or timeline build fail, Sceneit switches to standard editing. Review the cuts before requesting captions. Fallback may use additional AI credits.
- **Narration** is available after you save your edits at the captions step. Review the text, voice and estimated request count, then select **Add narration**. English Game intro and First-person story use a script and word cards. Korean reads body captions, skipping titles and reactions. The selected provider (ElevenLabs, or Typecast for Korean) receives the text and may charge for synthesis. Keys entered in this dialog are used only for that job.

<details>
<summary>Privacy, cost, and where files are stored</summary>

AI edits send extracted frames and your prompt to the provider you selected. If a speech-to-text key is configured, audio may also be sent to the transcription service. Requests may count toward your plan's usage or incur API charges. Regenerating captions keeps manual cuts; regenerating cuts rebuilds the timeline. The Mac app stores projects under `~/Library/Application Support/Sceneit/work`.

</details>

## Run from source

Install Git and Python 3.10 or later, then run:

```sh
git clone https://github.com/penguin-in-forest/Sceneit.git
cd Sceneit
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/get_filmcraft.py
.venv/bin/python -m sceneit_fc.app
```

Leave the process running and open the [local editor](http://localhost:8000). See the [FilmCraft setup script](scripts/get_filmcraft.py) for other platforms and the [macOS packaging guide](macos/README.md) for building and signing the app.

Prefer the terminal? The CLI defaults to Claude Code; use `--model codex:` to connect through Codex.

```sh
.venv/bin/python -m sceneit_fc.run all gameplay --video clip.mp4 --preset roblox_en \
  --situation "A Chihuahua tries a Roblox obby"
```

## Benchmark

One Roblox clip (1080 × 810, 28.5 s), `roblox_en` preset, Claude Code with Sonnet, Apple M1 Pro.

| Stage | Time | Model cost |
| --- | ---: | ---: |
| Project setup & frame extraction | 1.35 s | none |
| Cut selection & timeline | 31.33 s | $0.19 |
| Caption writing | 47.27 s | $0.24 |
| Final MP4 render | 11.91 s | none |
| **Total** | **91.85 s** | **$0.43** |

Single run; results vary with clip length, connection, and model. Full conditions and reproduction steps are in the [benchmark report (Korean)](docs/benchmark.md).

## Project structure

```text
sceneit_fc/
├── app.py           # Local web editor (FastAPI)
├── run.py           # CLI: new → prep → plan → cut → subs → render
├── ai.py            # Claude Code / Codex / API connections
├── sheets.py        # Frame contact sheets the model reads
├── sound.py         # Loud-moment detection, transcription, cut snapping
├── presets.py       # Preset loading + rule checks with one retry
├── timeline.py      # Builds the vertical FilmCraft timeline
├── presets/         # roblox_en, roblox_ko: tone, rules, caption styles
└── web/             # Browser editor UI
macos/               # Native app wrapper, build & signing
tests/               # unittest suite
```

## Roadmap

- [ ] Catch missing captions and captions that cover the action before export
- [ ] Shareable presets: apply another creator's editing rules to your own footage
- [ ] Presets beyond games, toward a general template-based shorts editor

## Contributing & feedback

- [Report a bug or share editing feedback](https://github.com/penguin-in-forest/Sceneit/issues). Include your OS, the step you reached, and any error message.
- [Contributing and local tests](CONTRIBUTING.en.md) ([한국어](CONTRIBUTING.md)): run the suite with `.venv/bin/python -m unittest discover -s tests`

## License

Sceneit code and documentation are [MIT-licensed](LICENSE). [FilmCraft](https://github.com/storytold/filmcraft) and the [bundled fonts](sceneit_fc/assets/fonts) have their own licenses. The Wakppu demo footage and audio are shared with permission and fall outside the MIT license.
