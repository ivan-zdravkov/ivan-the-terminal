---
name: wii-media
description: Put TV series and films on a Wii SD card so they play in WiiMC on a 4:3 CRT - check what plays as-is, encode the rest (14:9 crop of 16:9, 640x480 H.264 High@3.0, 25/30 fps, stereo AAC), name episodes S01E01, catch holes in torrent downloads. Use when Ivan wants cartoons or a series on the Wii, a video won't play in WiiMC, or asks how to fit 16:9 on the CRT.
---

# Wii media (WiiMC)

Card layout: `movies/<Series>/Season N/S01E01 <Title>.<ext>` (pilot = `S01E00`, so it sorts first). The card's drive letter and the series already on it are in the overlay memory. Look before you add, and continue the existing numbering and names.

1. **Check:** `itt run wii-media check <folder>` prints problems only. Files with no problems are copied as-is: XviD/DivX AVI + MP3 at 640x480 (most BG-audio TV rips), and H.264 up to High@3.1 at ≤ 720x576 and ≤ 30 fps.
   - From a torrent, add `--holes`. Zero-filled 16 KB blocks mean unfinished pieces, so wait for the download. If they stay after it finishes, they're baked into the release: copy it anyway and say so.
2. **Plan names.** Map each source to `<Series>/Season N/SxxEyy <Title>.mp4` in a TSV (`source<TAB>destination`) in the scratchpad.
   - Drop release tags (`[Group]`, `720p`, `x265`) and `!`.
   - Episode order and season split come from the broadcast series (Wikipedia episode list or epguides), not the release's folders.
   - Files that play as-is keep their extension and are copied, not encoded.
3. **Dry run:** `itt run wii-media encode --plan plan.tsv` shows the filter for each file. Check that:
   - 16:9 gets `crop=…,scale=640:412,pad=640:480:0:34`, a 14:9 centre crop with thin bars, the UK broadcast compromise.
   - 4:3 gets `scale=640:480`.
   - 50/60 fps is halved (High@3.0 can't do 640x480 above ~30 fps).
   - Interlaced sources start with `yadif`.
4. **Encode:** add `--apply`. Run it in the background; each episode prints `ok …` as it finishes, about 20 s per 11-minute episode.
   - Outputs are written as `.part`, verified (640x480, level ≤ 3.0, ≤ 30 fps), then renamed.
   - Re-running skips files that are already there, so a stopped batch resumes.
   - If Ivan wants progress, tail the output file with a Monitor that matches `^(ok|FAIL)`.
5. **Options:**
   - `--fit 4:3`: crop the full width, nothing lost to bars. Only for content framed for 4:3 that was cropped to 16:9.
   - `--fit letterbox`: keep the whole 16:9 picture, with bigger bars.
   - `--lang bul`: pick the Bulgarian audio track when there are several.
6. **Verify:** `itt run wii-media check <card>/movies/<Series>` must say all play as-is. Then report the count per season and the free space.
   - Deleting from a removable card may be blocked for you. Hand Ivan the exact command, in bash syntax (`! rm -rf /f/...`), because `!` runs Bash.

## Why these settings

- WiiMC decodes H.264 in software. Beyond level 3.0 at 640x480 (more reference frames, no VBV, 50 fps), it stutters or won't open. Web-DL rips often carry ref=16 and bframes=8 even when they say "High": the profile name alone doesn't tell you.
- 640x480 with square pixels is exactly 4:3, so the Wii's 4:3 output shows it at the right shape on the CRT.
- AAC-LC stereo at 44.1/48 kHz is copied. Anything else (AC3, 5.1, Opus) becomes 160k stereo AAC.

Replaces: buying DVDs again for the Wii, and converter apps' device presets that get WiiMC's limits wrong.
