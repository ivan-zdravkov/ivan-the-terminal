# wii-media

Cartoons and series for a Wii with [WiiMC](https://github.com/dborth/wiimc), played on a 4:3 CRT. The skill checks what WiiMC plays as-is and encodes the rest to one recipe that is known to play smoothly. It fits 16:9 onto a 4:3 screen the way UK broadcasters did, with a 14:9 centre crop and thin bars.

```text
itt run wii-media check "Downloads/Some Series"              # problems only; --holes for torrent downloads
itt run wii-media encode --plan plan.tsv                     # dry run: filter per file
itt run wii-media encode --plan plan.tsv --apply             # encode, verify, rename; re-run resumes
itt run wii-media encode "Downloads/Film.mkv" --out G:/movies/Films --fit letterbox --lang bul --apply
```

Needs FFmpeg (`ffmpeg` and `ffprobe` on PATH; on Windows `winget install Gyan.FFmpeg`). There's no config file.

## Output

| | |
|---|---|
| Video | H.264 High@3.0, CRF 21, ref 2, 3 B-frames, VBV 1000k/2000k, `yuv420p`, 640x480 square pixels |
| Frame rate | kept up to 30 fps; 50 → 25, 59.94 → 29.97, 60 → 30 |
| Picture | 16:9 → 14:9 centre crop, 640x412 + 34 px bars (`--fit 14:9`, default); `--fit 4:3` full crop; `--fit letterbox` whole picture; 4:3 fills the screen; anamorphic sources use their display aspect; interlaced → `yadif` |
| Audio | AAC-LC stereo 44.1/48 kHz copied; anything else → AAC 160k stereo 48 kHz; `--lang` picks the track |
| Container | MP4 with `+faststart`, no subtitles, data streams or metadata |

## Plays as-is (no encode)

| Source | Notes |
|---|---|
| XviD / DivX AVI + MP3, 640x480 | typical BG-audio TV rips |
| H.264 Baseline/Main/High up to level 3.1, ≤ 720x576, ≤ 30 fps, ≤ 4 reference frames | check the real settings: Web-DLs labelled "High" often use ref=16 |

## Card layout

| Path | Holds |
|---|---|
| `movies/<Series>/Season N/S01E01 <Title>.mp4` | episodes; the pilot is `S01E00` so it sorts first |
| `movies/<Film> (<Year>).mp4` | films |

FAT32 can't hold a file over 4 GB, and `check` says so.

## Plan file

One line per episode, `source<TAB>destination`. Lines starting with `#` are comments:

```text
D:/Downloads/Show/05 Some Title [Group].mkv	G:/movies/Show/Season 1/S01E05 Some Title.mp4
```

Replaces: buying DVDs again for the Wii, and converter apps' device presets that get WiiMC's limits wrong.
