from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List, Optional

import logo_batch


APP_DIR = Path(__file__).resolve().parent
ASSETS_DIR = APP_DIR / "assets"
MUSIC_DIR = ASSETS_DIR / "music"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Add logo, music, and an end slide to videos.")
    parser.add_argument("--input", default=str(APP_DIR), help="Folder containing videos")
    parser.add_argument("--output", default=str(APP_DIR / "output"), help="Folder for processed videos")
    parser.add_argument("--logo", default=str(ASSETS_DIR / "logo.png"), help="Logo image file")
    parser.add_argument(
        "--end-slide",
        default=str(ASSETS_DIR / "end-slide-donor-panel.jpg"),
        help="Image shown after each video",
    )
    parser.add_argument("--music-dir", default=str(MUSIC_DIR), help="Folder containing MP3 files")
    parser.add_argument("--suffix", default="_out", help="Text appended before .mp4")
    parser.add_argument(
        "--position",
        default="top-right",
        choices=sorted(logo_batch.SUPPORTED_POSITIONS),
        help="Logo position",
    )
    parser.add_argument("--logo-width-percent", type=float, default=34, help="Logo width as percent of video width")
    parser.add_argument("--margin-percent", type=float, default=3.5, help="Logo margin as percent of video width")
    parser.add_argument("--end-slide-seconds", type=float, default=3.0, help="End slide duration")
    parser.add_argument("--music-group-size", type=int, default=3, help="Use each MP3 for this many videos before switching")
    parser.add_argument("--target-size-mb", type=float, default=16.0, help="Maximum output file size when auto-fit is enabled")
    parser.add_argument("--no-auto-fit-size", action="store_true", help="Disable automatic CRF search for target file size")
    parser.add_argument("--crf", type=int, default=20, help="H.264 quality; lower is better/larger")
    parser.add_argument("--preset", default="veryfast", help="FFmpeg speed preset")
    parser.add_argument("--audio-bitrate", default="160k", help="Output audio bitrate")
    parser.add_argument("--dry-run", action="store_true", help="Print planned work without processing")
    return parser


def settings_from_args(args: argparse.Namespace) -> logo_batch.BatchSettings:
    return logo_batch.BatchSettings(
        input_dir=Path(args.input).expanduser(),
        output_dir=Path(args.output).expanduser(),
        logo_file=Path(args.logo).expanduser(),
        end_slide_file=Path(args.end_slide).expanduser(),
        music_dir=Path(args.music_dir).expanduser(),
        suffix=args.suffix,
        position=args.position,
        logo_width_percent=args.logo_width_percent,
        margin_percent=args.margin_percent,
        end_slide_seconds=args.end_slide_seconds,
        music_group_size=args.music_group_size,
        auto_fit_size=not args.no_auto_fit_size,
        target_size_mb=args.target_size_mb,
        crf=args.crf,
        preset=args.preset,
        audio_bitrate=args.audio_bitrate,
    )


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    settings = settings_from_args(args)

    try:
        logo_batch.validate_settings(settings)

        if args.dry_run:
            ffprobe = logo_batch.find_executable("ffprobe")
            if not ffprobe:
                raise RuntimeError("FFprobe was not found. Please install FFmpeg and try again.")

            videos = logo_batch.discover_videos(settings.input_dir)
            tracks = logo_batch.load_audio_tracks(ffprobe, settings.music_dir)
            music_plan = logo_batch.build_music_plan(tracks, len(videos), group_size=settings.music_group_size)
            for index, video in enumerate(videos):
                width, _height = logo_batch.probe_video_dimensions(ffprobe, video)
                duration = logo_batch.probe_duration(ffprobe, video)
                final_duration = duration + settings.end_slide_seconds
                placement = logo_batch.calculate_placement(
                    video_width=width,
                    logo_width_percent=settings.logo_width_percent,
                    margin_percent=settings.margin_percent,
                    position=settings.position,
                )
                track = music_plan[index]
                print(f"Processing: {video.name}")
                print(f"  output: {logo_batch.output_path(settings.output_dir, video, settings.suffix).name}")
                print(f"  logo: {placement.logo_width}px wide, {placement.margin}px margin, {settings.position}")
                print(f"  music: {track.file.name}")
                print(f"  final length: {final_duration:.1f}s including {settings.end_slide_seconds:.1f}s end slide")
                if settings.auto_fit_size:
                    print(f"  target size: under {settings.target_size_mb:.1f} MB")

            print(f"Finished dry run. Found {len(videos)} video(s).")
            return 0

        def on_file_start(index, total, input_file, output_file, placement, music_track, final_duration):
            print(f"Processing {index}/{total}: {input_file.name}")
            print(f"  output: {output_file.name}")
            print(f"  logo: {placement.logo_width}px wide, {placement.margin}px margin, {settings.position}")
            print(f"  music: {music_track.file.name}")
            print(f"  final length: {final_duration:.1f}s including {settings.end_slide_seconds:.1f}s end slide")
            if settings.auto_fit_size:
                print(f"  target size: under {settings.target_size_mb:.1f} MB")

        processed = logo_batch.process_batch(settings, on_file_start=on_file_start)
        for item in processed:
            print(f"  final: {item.output_file.name} | CRF {item.crf} | {item.file_size_bytes / (1024 * 1024):.2f} MB")
        print(f"Finished. Processed {len(processed)} video(s) into: {settings.output_dir}")
        return 0
    except Exception as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
