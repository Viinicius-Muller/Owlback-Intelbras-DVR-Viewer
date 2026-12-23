![Owlback](branding/kit/png/github-social-preview.png)

**English** | [Português (Brasil)](README.pt-BR.md)

# Owlback

A modern viewer for Intelbras vehicle DVR recordings. It plays every camera in sync, reads the recorder's SD card directly, and saves footage in the original format or as `.mp4`.

> Independent project, not affiliated with or endorsed by Intelbras.

![Four cameras playing in sync, with the list of recordings on the left](docs/main-en.png)

[Efficiency](#efficiency) · [Features](#features) · [Compatibility](#compatibility) · [Getting started](#getting-started) · [Usage](#usage) · [Help](#help) · [Tech stack](#tech-stack) · [To-do](#to-do) · [Suggestions](#suggestions)

## Efficiency

Compared with iFleet Media Player / TMR Media Player (2020 version), distributed by Intelbras:

| Task | Owlback | iFleet / TMR | Speedup |
|---|---|---|---|
| Save an SD card to the PC as `.dav` | **45 min** | almost 3 h | about 4× |
| Load the recordings on the SD card | **2 s** | 27 s | about 13× |
| Open a folder with 172 GB of `.dav` recordings | **0.5 s** | 6 s | 12× |

Both card tests used the same 128 GB card, full of Intelbras recordings. These are informal measurements; results vary with the PC, card, card reader and disk.

## Features

**Viewing**

- All cameras in a synchronised grid, or one camera enlarged
- Speeds from 0.5× to 32×
- Jump to an exact date and time
- Recordings listed by day, with day and camera filters
- Sound, in sync with the video, from one camera at a time
- Save a picture of the cameras as PNG, at the video's own resolution
- The list on the left can be collapsed or resized
- Interface in Portuguese or English

**SD card**

- Reads the recorder's own card format (DHFS 4.1), which Windows does not recognise
- Reads the card of older recorders such as the MVD 3204 GW, with hidden files without extension (`0001`, `0002`…), through the recorder's own index, read straight from the card: a few seconds the first time (7 s for a 64 GB card), then about a second
- Shows the secondary (low-resolution) streams as separate cameras

**Saving**

- Export a clip to MP4, one file per camera, without re-encoding the video; the sound goes in as AAC
- Download whole days, choosing the cameras, in the original format (identical copy) or as `.mp4`
- Shows the estimated size and free disk space first
- Skips recordings already saved, so an interrupted download can be continued
- Optionally sorts the downloads into one folder per day
- Keeps the PC from going to sleep during downloads and exports, and optionally during playback
- Optionally keeps running in the system tray when its window is closed

**Safety**

- Recordings and cards are only opened for reading
- Existing files are never overwritten
- Runs entirely on your PC: the server only accepts local connections, protected by a key created each time it starts

## Compatibility

| Recorder or format | Status |
|---|---|
| MVD 3404 (G / W / GW) | Tested |
| MVD 3204 GW | Tested, reading its SD card |
| MVD 1404 and MVD 5404 GW | Likely to work, not tested yet |
| Other recorders using `.dav` files in the DHAV format | May work |
| Intelbras SD card (DHFS 4.1) | Works, tested with one card |
| MVD 3204 GW SD card (hidden `0001`, `0002`… files) | Works, tested with one card |
| Intelbras `.264` files, also when renamed to `.dav` | Works, tested with 24 vehicles |
| H.265 video | Not played, but identified; it can be downloaded in the original format |

### What is on an MVD 3204 GW card

The card holds the recorder's own file system (`rmfs4.0`), spread over files of 128 MB, each with 32 blocks of 4 MB from different cameras and times. That is why the files, renamed to `.dav`, show mixed-up videos in other players. Owlback puts each recording back together from the header of its blocks.

| Data | Owlback |
|---|---|
| Recorder's index, with the header of every block | Read: the card opens in a few seconds the first time and in about a second after that, and Owlback notices when the recorder has written to it. Recordings the recorder left out of its index, still on the card, are found and shown too |
| H.264 video (1280 × 720 on the card tested) | Played, and saved as `.mp4` without re-encoding or in the original format (`.264`) |
| Sound (IMA ADPCM, on the cameras with a microphone) | Played, and saved as AAC in the `.mp4` |
| Event changes inside a recording | Recognised: the recorder starts again in a new block. The old frames left at the end of the block before are left out, and what it writes twice is shown once |
| GPS track (one `.dat` file a day), alarms, statistics and device information | Not read yet |

## Getting started

### Installer

Download `Owlback-Setup-<version>.exe` from the [latest release](../../releases/latest) and run it. It installs for your Windows user only, without asking for an administrator, and already includes ffmpeg for saving MP4. It adds Owlback to the Start menu, and an uninstaller in Windows Settings.

You need Windows 10 or 11 (64-bit) and Microsoft Edge, which comes with Windows, or Google Chrome.

> [!NOTE]
> The installer is not signed, so Windows SmartScreen may say it protected your PC. Click **More info**, then **Run anyway**.

### From the source code

You need:

- **Windows**
- **[Python 3.12](https://www.python.org/downloads/)**; there are no packages to install
- **Microsoft Edge or Google Chrome**
- **ffmpeg**, only for saving MP4. The easiest way to install it is to open Windows Terminal and type `winget install Gyan.FFmpeg`. You can also [download it](https://ffmpeg.org/download.html) and put `ffmpeg.exe` in `C:\ffmpeg\bin` or on the `PATH`. Owlback finds it without restarting

Download this repository and double-click `Owlback.pyw`.

You can also start it from a terminal, in the project folder, and open the address it prints:

```
py -3.12 -m owlback "D:\Recordings"
```

The folder is optional. Owlback stops by itself shortly after you close its window, once any export or download has finished.

Either way, settings are kept in `%LOCALAPPDATA%\Owlback`.

## Usage

The interface starts in Portuguese. To change to English, click the gear at the bottom right (**Configurações**, Settings) and choose **English**. The button names below are the English ones.

**Open a folder:** click **Open folder** and choose the folder with the `.dav` or `.264` files. Subfolders are included. Then pick a day and a time in the list. A folder with numbered files (`0001.dav`…) opens much faster when it holds the recorder's index, as copies of a whole card do: under a minute the first time, then in about a second. Otherwise it can take a few minutes the first time, with the progress on the screen.

**Open an SD card:** connect the card and click **Load SD card**. This also works with the card of an MVD 3204 GW, whose files Windows shows as hidden: there is no need to show them or to rename them.

> [!WARNING]
> Windows may offer to format the card because it does not recognise the format. Click **Cancel**: formatting erases the recordings.

**Watch:** **Play** starts and pauses all cameras together. Use **Speed** to change the speed, **Go to** to jump to a date and time, and **Filters** to limit the days and cameras shown.

**Listen:** the player starts muted. Click the speaker icon to turn the sound on, and use the slider next to it for the volume, which is remembered. Only one camera is heard: the enlarged one or, in the grid, the first visible one with sound, marked with a small speaker. Sound plays at 1× only.

**Export a clip:** use **Mark start** and **Mark end**, then **Export MP4**. A clip can have up to 24 hours and may begin about 2 seconds before the marked start.

**Save a picture:** **Save picture** saves a PNG of the enlarged camera or, in the grid, one per visible camera, in the destination folder.

**Download whole days:** click **Download recordings**, choose the days, cameras and format, then **Download**. **Change** sets the destination folder.

![The download dialog, with four days chosen and the estimated size](docs/download-en.png)

**Enlarge a camera:** double-click it. Double-click again to return to the grid.

**Settings:** the gear sets the destination folder, folders by day, keeping the PC awake, closing to the system tray and the language. The list on the left collapses with the arrow at its top, and its edge can be dragged to change its width.

### Keyboard shortcuts

| Key | Action |
|---|---|
| Space | Play or pause |
| ← / → | Back or forward 10 seconds |
| Camera number | Show only that camera |
| 0 | Show all cameras |
| F | Full screen |
| M | Sound on or off |
| P | Save a picture |
| L | Collapse or expand the list |

## Help

### Common problems

| Problem | What to do |
|---|---|
| "Saving as MP4 needs ffmpeg" | Install ffmpeg as described in [Getting started](#getting-started) and try again, or download in the original format |
| The card is not found | Reconnect it and try again; click Cancel if Windows offers to format it |
| The folder shows no recordings | Check that it has `.dav` or `.264` files. Files that cannot be opened are listed under "Others", with the reason |
| "This video uses H.265" or "Video codec not supported" | The recording is not H.264; it can still be downloaded in the original format |
| The speaker icon is dimmed | The recording has no sound, or the speed is not 1× |

### Known limitations

- `.264` files usually hold a whole day, and downloading them in the original format saves the whole file. As `.mp4`, each hour becomes one file.
- Numbered files have no original file for each recording, so they are saved as `.264`, which Owlback opens.
- Above 8×, only key frames are shown.
- On the MVD 3204 GW card, the GPS track that iFleet 2 shows on its map, and the alarms, are not read yet.

## Tech stack

- **Server:** Python 3.12, standard library only (`http.server`, `ctypes`, `tkinter`)
- **Interface:** plain HTML, CSS and JavaScript, with video through Media Source Extensions
- **Video:** built-in readers for all the recorder formats, and an MP4 packager that does not re-encode
- **Sound:** built-in decoders (G.711 and IMA ADPCM), played with Web Audio
- **MP4 files:** ffmpeg, copying the video and converting only the sound to AAC

There is no framework, and no build step to run it from the source code.

```
Owlback.pyw            opens the window
owlback/formats/       recording formats: .dav (DHAV), SD card (DHFS 4.1), .264 and numbered files
owlback/audio.py       sound decoders
owlback/library.py     list of recordings
owlback/export.py      clips and downloads
owlback/mp4.py         MP4 packager
owlback/server.py      local server
web/                   interface: page, style and JavaScript modules
tests/                 tests
docs/                  screenshots, made from synthetic recordings
branding/              logo and icons
packaging/             the Windows installer
```

To run the tests (those that write MP4 also need ffmpeg and ffprobe):

```
py -3.12 -m unittest discover tests
```

They use small synthetic recordings and run on any PC, and on GitHub with every change. A few extra tests use private recordings and are skipped unless `OWLBACK_TEST_FOLDER` points to the reference folder, or a recorder card is connected.

The installer is made with PyInstaller and Inno Setup, and includes an LGPL build of ffmpeg. To build it, install Inno Setup (`winget install JRSoftware.InnoSetup`) and run:

```
powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -Version 1.0.0
```

It goes to `dist\`. Pushing a tag such as `v1.0.0` builds it on GitHub and attaches it to that release.

## To-do

- [x] Split the server and interface into smaller modules
- [x] Tests with synthetic recordings that run on any PC
- [x] Support for `.264` files and numbered `.dav` files
- [x] SD card of the MVD 3204 GW
- [x] List unsupported files with the reason
- [x] Sound in playback and in MP4 files
- [x] Interface in English
- [x] Settings, including keeping the PC awake during downloads and sorting files into folders by date
- [x] Save a snapshot of the current frame
- [x] Collapsible sidebar
- [x] Clearer instructions when ffmpeg is missing
- [x] Windows installer, with no Python to install and ffmpeg included
- [ ] Map tracker: show the vehicle's route on a map, from the location data that may be readable from the `.dav` files

## Suggestions

Ideas under consideration, not planned yet:

- Day timeline showing where each camera has gaps
- Bookmarks with notes
- SHA-256 report for files saved as evidence

Have another idea, or a recorder that is not on the list? [Open an issue](../../issues/new/choose) with the brand, the model and what happened. Please do not post licence plates, faces or locations.

## License

[MIT](LICENSE) © 2026 André Vinicius Muller. Free to use, modify and distribute, including commercially, as long as the copyright and license notice are kept. Provided "as is", without warranty.
