![Owlback](branding/kit/png/github-social-preview.png)

**English** | [Português (Brasil)](README.pt-BR.md)

# Owlback

A modern viewer for Intelbras vehicle DVR recordings. It plays every camera in sync, reads the recorder's SD card directly, and saves footage as `.dav` or `.mp4`.

> Independent project, not affiliated with or endorsed by Intelbras.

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

**SD card**

- Reads the recorder's own card format (DHFS 4.1), which Windows does not recognise
- Shows the secondary (low-resolution) streams as separate cameras

**Saving**

- Export a clip to MP4, one file per camera, without re-encoding the video
- Download whole days, choosing the cameras, as `.dav` (original data) or `.mp4`
- Shows the estimated size and free disk space first
- Skips recordings already saved, so an interrupted download can be continued

**Safety**

- Recordings and cards are only opened for reading
- Existing files are never overwritten
- Runs entirely on your PC: the server only accepts local connections, protected by a key created each time it starts

## Compatibility

| Recorder or format | Status |
|---|---|
| MVD 3404 (G / W / GW) | Tested |
| MVD 1404 and MVD 5404 GW | Likely to work, not tested yet |
| Other recorders using `.dav` files in the DHAV format | May work |
| Intelbras SD card (DHFS 4.1) | Works, tested with one card |
| `.264` files and numbered `.dav` files (`0001.dav`) | Not supported yet |
| H.265 video | Not supported |

## Getting started

You need:

- **Windows**
- **[Python 3.12](https://www.python.org/downloads/)**; there are no packages to install
- **Microsoft Edge or Google Chrome**
- **[ffmpeg](https://ffmpeg.org/download.html)**, only for saving MP4. Put it on the `PATH` or at `C:\ffmpeg\bin\ffmpeg.exe`

Download this repository and double-click `Owlback.pyw`.

You can also start it from a terminal, in the project folder, and open the address it prints:

```
py -3.12 -m owlback "D:\Recordings"
```

The folder is optional. Owlback stops by itself shortly after you close its window, once any export or download has finished.

## Usage

The interface is in Portuguese for now, so the button names below are followed by their meaning.

**Open a folder:** click **Abrir pasta** (Open folder) and choose the folder with the `.dav` files. Subfolders are included. Then pick a day and a time in the list.

**Open an SD card:** connect the card and click **Carregar Cartão SD** (Load SD card).

> [!WARNING]
> Windows may offer to format the card because it does not recognise the format. Click **Cancel**: formatting erases the recordings.

**Watch:** **Reproduzir** (Play) starts and pauses all cameras together. Use **Velocidade** (Speed) to change the speed, **Ir para** (Go to) to jump to a date and time, and **Filtros** (Filters) to limit the days and cameras shown.

**Export a clip:** use **Marcar início** (Mark start) and **Marcar fim** (Mark end), then **Exportar MP4**. A clip can have up to 24 hours and may begin about 2 seconds before the marked start.

**Download whole days:** click **Baixar gravações** (Download recordings), choose the days, cameras and format, then **Baixar** (Download). **Alterar** (Change) sets the destination folder.

**Enlarge a camera:** double-click it. Double-click again to return to the grid.

### Keyboard shortcuts

| Key | Action |
|---|---|
| Space | Play or pause |
| ← / → | Back or forward 10 seconds |
| Camera number | Show only that camera |
| 0 | Show all cameras |
| F | Full screen |

## Help

### Common problems

| Problem | What to do |
|---|---|
| "ffmpeg não encontrado" (ffmpeg not found) | Install ffmpeg as described above, or download as `.dav` |
| The card is not found | Reconnect it and try again; click Cancel if Windows offers to format it |
| The folder shows no recordings | Check that it has `.dav` files. Files that cannot be opened are listed under "Outros" (Others), with the reason |
| "Codec de vídeo não suportado" (unsupported video codec) | The recording is not H.264; it can still be downloaded as `.dav` |

### Known limitations

- There is no sound yet, in playback or in MP4 files. Downloading as `.dav` keeps the original audio.
- Above 8×, only key frames are shown.

## Tech stack

- **Server:** Python 3.12, standard library only (`http.server`, `ctypes`, `tkinter`)
- **Interface:** plain HTML, CSS and JavaScript, with video through Media Source Extensions
- **Video:** built-in DHAV and DHFS 4.1 readers, and an MP4 packager that does not re-encode
- **MP4 files:** ffmpeg, in copy mode

There is no framework and no build step.

```
Owlback.pyw            opens the window
owlback/formats/       recording formats: .dav (DHAV) and SD card (DHFS 4.1)
owlback/library.py     list of recordings
owlback/export.py      clips and downloads
owlback/mp4.py         MP4 packager
owlback/server.py      local server
web/                   interface: page, style and JavaScript modules
tests/                 tests
branding/              logo and icons
```

To run the tests (those that write MP4 also need ffmpeg and ffprobe):

```
py -3.12 -m unittest discover tests
```

They use small synthetic recordings and run on any PC. A few extra tests use private recordings and are skipped unless `OWLBACK_TEST_FOLDER` points to the reference folder, or a recorder card is connected.

## To-do

- [x] Split the server and interface into smaller modules
- [x] Tests with synthetic recordings that run on any PC
- [ ] Support for `.264` files and numbered `.dav` files
- [ ] List unsupported files with the reason
- [ ] Sound in playback and in MP4 files
- [ ] Interface in English
- [ ] Settings, including keeping the PC awake during downloads and sorting files into folders by date
- [ ] Save a snapshot of the current frame
- [ ] Collapsible sidebar
- [ ] Clearer instructions when ffmpeg is missing

## Suggestions

Ideas under consideration, not planned yet:

- Day timeline showing where each camera has gaps
- Bookmarks with notes
- SHA-256 report for files saved as evidence
- Portable `.exe`, with no Python installation

Have another idea, or a recorder that is not on the list? Open an issue with the brand, the model and what happened. Please do not post licence plates, faces or locations.

## License

[MIT](https://opensource.org/license/mit) © 2026 André Vinicius Muller. Free to use, modify and distribute, including commercially, as long as the copyright and license notice are kept. Provided "as is", without warranty.
