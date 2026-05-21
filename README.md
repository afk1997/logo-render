# Arham Video Processor

Local web app for preparing donor-ready animal treatment videos.

The app runs completely on your machine. It opens in Chrome, lets you choose video/logo/music/end-slide files, and uses FFmpeg to create final videos.

## What It Does

- Adds the Arham Always Care logo on top of each video.
- Removes the original video audio.
- Adds background music from the bundled MP3 files.
- Rotates music tracks in groups, defaulting to one MP3 per 3 videos.
- Adds a 3-second donor end slide after each video.
- Automatically adjusts CRF per file so each output stays under the target size, default `16 MB`.
- Saves outputs as `original-video-name_out.mp4`.

## Requirements

Install these on the computer before running the app:

- Python 3
- FFmpeg
- Google Chrome, recommended

### Install FFmpeg

macOS with Homebrew:

```bash
brew install ffmpeg
```

Windows:

Install FFmpeg from [ffmpeg.org](https://ffmpeg.org/download.html), then make sure `ffmpeg` and `ffprobe` are available in PATH.

## Run The App

### macOS

Double-click:

```text
Start Logo App.command
```

Chrome should open automatically. Keep the Terminal window open while processing.

### Windows

Double-click:

```text
Start Logo App.bat
```

If Windows blocks the file, choose the option to run it anyway after verifying the source.

## App Inputs

In the web UI, select:

- `Videos folder`: folder containing the source videos.
- `Logo file`: defaults to `assets/logo.png`.
- `End slide`: defaults to `assets/end-slide-donor-panel.jpg`.
- `Music folder`: defaults to `assets/music`.
- `Output folder`: where processed videos will be saved.

## Settings

- `Logo position`: where the logo appears on the video.
- `Logo size`: logo width as a percentage of video width.
- `Margin`: distance from the edge.
- `End slide seconds`: how long the donor panel appears after the video.
- `Starting CRF`: starting quality value. Lower is higher quality.
- `Auto fit under file size`: when enabled, the app searches for the best CRF under the target size.
- `Max file size MB`: target maximum size per output file, default `16`.
- `Videos per music track`: how many videos use one MP3 before switching to another, default `3`.
- `Output suffix`: text added before `.mp4`, default `_out`.
- `Speed`: FFmpeg encoder preset. Slower presets can make smaller files at the same CRF but take longer.

## Included Assets

```text
assets/logo.png
assets/end-slide-donor-panel.jpg
assets/music/A Minor Window.mp3
assets/music/Open Fields.mp3
```

## Command Line

You can also run the processor without the web UI:

```bash
python3 process_videos.py \
  --input /path/to/videos \
  --output /path/to/output \
  --logo assets/logo.png \
  --end-slide assets/end-slide-donor-panel.jpg \
  --music-dir assets/music
```

Disable automatic size fitting:

```bash
python3 process_videos.py --no-auto-fit-size
```

Change the per-file size target:

```bash
python3 process_videos.py --target-size-mb 16
```

## Validate

Run tests:

```bash
python3 -m unittest test_logo_batch.py test_web_logo_app.py
```

Run an end-to-end shell test:

```bash
./test_add_logo.sh
```

## Notes

- The `16 MB` target is per output video file, not cumulative.
- Auto-fit may encode a video several times while searching for the best quality under the target size.
- If even the highest CRF cannot fit under the target size, the app stops that file with an error.
