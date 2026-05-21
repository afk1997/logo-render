from __future__ import annotations

import shutil
import subprocess
import random
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional


SUPPORTED_VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".avi", ".mkv"}
SUPPORTED_AUDIO_EXTENSIONS = {".mp3"}
SUPPORTED_POSITIONS = {"top-right", "top-left", "bottom-right", "bottom-left", "top-center"}


@dataclass(frozen=True)
class BatchSettings:
    input_dir: Path
    output_dir: Path
    logo_file: Path
    end_slide_file: Optional[Path] = None
    music_dir: Optional[Path] = None
    suffix: str = "_out"
    position: str = "top-right"
    logo_width_percent: float = 34
    margin_percent: float = 3.5
    end_slide_seconds: float = 3.0
    crf: int = 20
    preset: str = "veryfast"
    audio_bitrate: str = "160k"
    music_group_size: int = 3
    auto_fit_size: bool = True
    target_size_mb: float = 16.0
    min_crf: int = 16
    max_crf: int = 40


@dataclass(frozen=True)
class Placement:
    logo_width: int
    margin: int
    overlay_x: str
    overlay_y: str


@dataclass(frozen=True)
class AudioTrack:
    file: Path
    duration: float


@dataclass(frozen=True)
class ProcessedVideo:
    input_file: Path
    output_file: Path
    music_file: Path
    final_duration: float
    crf: int
    file_size_bytes: int


@dataclass(frozen=True)
class AutoFitResult:
    crf: int
    size_bytes: int


def discover_videos(input_dir: Path) -> list[Path]:
    return sorted(
        (
            path
            for path in input_dir.iterdir()
            if path.is_file() and path.suffix.lower() in SUPPORTED_VIDEO_EXTENSIONS
        ),
        key=lambda path: path.name.lower(),
    )


def discover_audio_files(music_dir: Path) -> list[Path]:
    return sorted(
        (
            path
            for path in music_dir.iterdir()
            if path.is_file() and path.suffix.lower() in SUPPORTED_AUDIO_EXTENSIONS
        ),
        key=lambda path: path.name.lower(),
    )


def output_path(output_dir: Path, input_file: Path, suffix: str) -> Path:
    return output_dir / f"{input_file.stem}{suffix}.mp4"


def calculate_placement(
    video_width: int,
    logo_width_percent: float,
    margin_percent: float,
    position: str,
) -> Placement:
    if position not in SUPPORTED_POSITIONS:
        raise ValueError(f"Unsupported position: {position}")

    logo_width = int(video_width * logo_width_percent / 100 + 0.5)
    logo_width = max(2, logo_width)
    if logo_width % 2 == 1:
        logo_width += 1

    margin = int(video_width * margin_percent / 100 + 0.5)
    margin = max(8, margin)

    if position == "top-right":
        overlay_x = f"W-w-{margin}"
        overlay_y = str(margin)
    elif position == "top-left":
        overlay_x = str(margin)
        overlay_y = str(margin)
    elif position == "bottom-right":
        overlay_x = f"W-w-{margin}"
        overlay_y = f"H-h-{margin}"
    elif position == "bottom-left":
        overlay_x = str(margin)
        overlay_y = f"H-h-{margin}"
    else:
        overlay_x = "(W-w)/2"
        overlay_y = str(margin)

    return Placement(
        logo_width=logo_width,
        margin=margin,
        overlay_x=overlay_x,
        overlay_y=overlay_y,
    )


def _common_executable_paths(name: str) -> list[Path]:
    names = [name]
    if not name.endswith(".exe"):
        names.append(f"{name}.exe")

    dirs = [
        Path("/opt/homebrew/bin"),
        Path("/usr/local/bin"),
        Path("/usr/bin"),
        Path.home() / "scoop" / "shims",
        Path("C:/ffmpeg/bin"),
        Path("C:/Program Files/ffmpeg/bin"),
    ]

    return [directory / candidate for directory in dirs for candidate in names]


def find_executable(
    name: str,
    extra_paths: Optional[Iterable[Path]] = None,
    which: Callable[[str], Optional[str]] = shutil.which,
) -> Optional[str]:
    for path in extra_paths or []:
        if path.exists():
            return str(path)

    found = which(name)
    if found:
        return found

    for path in _common_executable_paths(name):
        if path.exists():
            return str(path)

    return None


def probe_video_width(ffprobe_path: str, input_file: Path) -> int:
    width, _height = probe_video_dimensions(ffprobe_path, input_file)
    return width


def probe_video_dimensions(ffprobe_path: str, input_file: Path) -> tuple[int, int]:
    result = subprocess.run(
        [
            ffprobe_path,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "csv=s=x:p=0",
            str(input_file),
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or f"Could not read video width: {input_file}")

    try:
        width, height = result.stdout.strip().split("x", 1)
        return int(width), int(height)
    except ValueError as error:
        raise RuntimeError(f"Could not read video dimensions: {input_file}") from error


def probe_duration(ffprobe_path: str, media_file: Path) -> float:
    result = subprocess.run(
        [
            ffprobe_path,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "csv=p=0",
            str(media_file),
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or f"Could not read duration: {media_file}")

    try:
        return float(result.stdout.strip())
    except ValueError as error:
        raise RuntimeError(f"Could not read duration: {media_file}") from error


def load_audio_tracks(ffprobe_path: str, music_dir: Path) -> list[AudioTrack]:
    return [
        AudioTrack(file=audio_file, duration=probe_duration(ffprobe_path, audio_file))
        for audio_file in discover_audio_files(music_dir)
    ]


def select_audio_track(tracks: list[AudioTrack], required_duration: float) -> AudioTrack:
    if not tracks:
        raise RuntimeError("No MP3 files found in the selected music folder.")

    long_enough = [track for track in tracks if track.duration >= required_duration]
    if long_enough:
        return min(long_enough, key=lambda track: (track.duration, track.file.name.lower()))

    return max(tracks, key=lambda track: (track.duration, track.file.name.lower()))


def build_music_plan(
    tracks: list[AudioTrack],
    video_count: int,
    group_size: int = 3,
    shuffle: Callable[[list[AudioTrack]], None] = random.shuffle,
) -> list[AudioTrack]:
    if not tracks:
        raise RuntimeError("No MP3 files found in the selected music folder.")
    if video_count < 0:
        raise ValueError("Video count cannot be negative.")
    if group_size <= 0:
        raise ValueError("Music group size must be greater than 0.")

    plan: list[AudioTrack] = []
    ordered_tracks = list(tracks)
    cursor = len(ordered_tracks)

    while len(plan) < video_count:
        if cursor >= len(ordered_tracks):
            ordered_tracks = list(tracks)
            shuffle(ordered_tracks)
            cursor = 0

        track = ordered_tracks[cursor]
        cursor += 1

        for _ in range(group_size):
            if len(plan) >= video_count:
                break
            plan.append(track)

    return plan


def target_size_bytes(target_size_mb: float) -> int:
    return int(target_size_mb * 1024 * 1024)


def find_best_crf_under_target(
    target_bytes: int,
    min_crf: int,
    max_crf: int,
    encode_and_size: Callable[[int], int],
) -> AutoFitResult:
    if target_bytes <= 0:
        raise ValueError("Target size must be greater than 0.")
    if min_crf > max_crf:
        raise ValueError("Minimum CRF cannot be greater than maximum CRF.")

    best: Optional[AutoFitResult] = None
    low = min_crf
    high = max_crf

    while low <= high:
        crf = (low + high) // 2
        size_bytes = encode_and_size(crf)

        if size_bytes <= target_bytes:
            best = AutoFitResult(crf=crf, size_bytes=size_bytes)
            high = crf - 1
        else:
            low = crf + 1

    if not best:
        raise RuntimeError(f"Could not fit output under {target_bytes} bytes even at CRF {max_crf}.")

    return best


def build_ffmpeg_command(
    ffmpeg_path: str,
    input_file: Path,
    output_file: Path,
    settings: BatchSettings,
    placement: Placement,
    video_width: int,
    video_height: int,
    music_file: Path,
    final_duration: float,
    crf: Optional[int] = None,
) -> list[str]:
    if not settings.end_slide_file:
        raise ValueError("End slide file is required.")

    filter_complex = (
        f"[1:v]format=rgba,scale={placement.logo_width}:-1[logo];"
        f"[0:v][logo]overlay={placement.overlay_x}:{placement.overlay_y}:"
        "eof_action=repeat:format=auto,setsar=1,format=yuv420p[main];"
        f"[2:v]scale={video_width}:{video_height}:force_original_aspect_ratio=decrease,"
        f"pad={video_width}:{video_height}:(ow-iw)/2:(oh-ih)/2:color=white,"
        "setsar=1,format=yuv420p[end];"
        "[main][end]concat=n=2:v=1:a=0[v]"
    )

    return [
        ffmpeg_path,
        "-y",
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(input_file),
        "-i",
        str(settings.logo_file),
        "-loop",
        "1",
        "-t",
        f"{settings.end_slide_seconds:.3f}",
        "-i",
        str(settings.end_slide_file),
        "-stream_loop",
        "-1",
        "-i",
        str(music_file),
        "-filter_complex",
        filter_complex,
        "-map",
        "[v]",
        "-map",
        "3:a:0",
        "-c:v",
        "libx264",
        "-crf",
        str(settings.crf if crf is None else crf),
        "-preset",
        settings.preset,
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        settings.audio_bitrate,
        "-t",
        f"{final_duration:.3f}",
        "-movflags",
        "+faststart",
        str(output_file),
    ]


def run_ffmpeg_command(command: list[str]) -> None:
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "FFmpeg failed.")


def encode_output(
    ffmpeg_path: str,
    input_file: Path,
    output_file: Path,
    settings: BatchSettings,
    placement: Placement,
    video_width: int,
    video_height: int,
    music_file: Path,
    final_duration: float,
) -> AutoFitResult:
    if not settings.auto_fit_size:
        command = build_ffmpeg_command(
            ffmpeg_path=ffmpeg_path,
            input_file=input_file,
            output_file=output_file,
            settings=settings,
            placement=placement,
            video_width=video_width,
            video_height=video_height,
            music_file=music_file,
            final_duration=final_duration,
            crf=settings.crf,
        )
        run_ffmpeg_command(command)
        return AutoFitResult(crf=settings.crf, size_bytes=output_file.stat().st_size)

    target_bytes = target_size_bytes(settings.target_size_mb)
    candidate_paths: dict[int, Path] = {}

    with tempfile.TemporaryDirectory(prefix=".autofit-", dir=str(output_file.parent)) as temp_dir:
        temp_root = Path(temp_dir)

        def encode_and_size(crf: int) -> int:
            candidate = temp_root / f"{output_file.stem}.crf{crf}.mp4"
            command = build_ffmpeg_command(
                ffmpeg_path=ffmpeg_path,
                input_file=input_file,
                output_file=candidate,
                settings=settings,
                placement=placement,
                video_width=video_width,
                video_height=video_height,
                music_file=music_file,
                final_duration=final_duration,
                crf=crf,
            )
            run_ffmpeg_command(command)
            candidate_paths[crf] = candidate
            return candidate.stat().st_size

        result = find_best_crf_under_target(
            target_bytes=target_bytes,
            min_crf=settings.min_crf,
            max_crf=settings.max_crf,
            encode_and_size=encode_and_size,
        )

        best_path = candidate_paths[result.crf]
        if output_file.exists():
            output_file.unlink()
        shutil.move(str(best_path), str(output_file))
        return result


def validate_settings(settings: BatchSettings) -> None:
    if not settings.input_dir.is_dir():
        raise ValueError(f"Input folder not found: {settings.input_dir}")
    if not settings.logo_file.is_file():
        raise ValueError(f"Logo file not found: {settings.logo_file}")
    if not settings.end_slide_file or not settings.end_slide_file.is_file():
        raise ValueError(f"End slide file not found: {settings.end_slide_file}")
    if not settings.music_dir or not settings.music_dir.is_dir():
        raise ValueError(f"Music folder not found: {settings.music_dir}")
    if settings.position not in SUPPORTED_POSITIONS:
        raise ValueError(f"Unsupported position: {settings.position}")
    if settings.logo_width_percent <= 0:
        raise ValueError("Logo size must be greater than 0.")
    if settings.margin_percent < 0:
        raise ValueError("Margin cannot be negative.")
    if settings.end_slide_seconds <= 0:
        raise ValueError("End slide duration must be greater than 0.")
    if settings.music_group_size <= 0:
        raise ValueError("Music group size must be greater than 0.")
    if settings.target_size_mb <= 0:
        raise ValueError("Target size must be greater than 0.")
    if settings.min_crf > settings.max_crf:
        raise ValueError("Minimum CRF cannot be greater than maximum CRF.")


def process_batch(
    settings: BatchSettings,
    on_file_start: Optional[Callable[[int, int, Path, Path, Placement, AudioTrack, float], None]] = None,
    on_file_done: Optional[Callable[[int, int, Path, Path], None]] = None,
) -> list[ProcessedVideo]:
    validate_settings(settings)

    ffmpeg_path = find_executable("ffmpeg")
    ffprobe_path = find_executable("ffprobe")
    if not ffmpeg_path or not ffprobe_path:
        raise RuntimeError("FFmpeg or FFprobe was not found. Please install FFmpeg and try again.")

    videos = discover_videos(settings.input_dir)
    if not videos:
        raise RuntimeError(f"No videos found in: {settings.input_dir}")

    audio_tracks = load_audio_tracks(ffprobe_path, settings.music_dir)
    if not audio_tracks:
        raise RuntimeError(f"No MP3 files found in: {settings.music_dir}")

    settings.output_dir.mkdir(parents=True, exist_ok=True)
    processed: list[ProcessedVideo] = []
    total = len(videos)
    music_plan = build_music_plan(audio_tracks, total, group_size=settings.music_group_size)

    for index, input_file in enumerate(videos, start=1):
        video_width, video_height = probe_video_dimensions(ffprobe_path, input_file)
        video_duration = probe_duration(ffprobe_path, input_file)
        final_duration = video_duration + settings.end_slide_seconds
        music_track = music_plan[index - 1]
        placement = calculate_placement(
            video_width=video_width,
            logo_width_percent=settings.logo_width_percent,
            margin_percent=settings.margin_percent,
            position=settings.position,
        )
        destination = output_path(settings.output_dir, input_file, settings.suffix)

        if on_file_start:
            on_file_start(index, total, input_file, destination, placement, music_track, final_duration)

        encode_result = encode_output(
            ffmpeg_path=ffmpeg_path,
            input_file=input_file,
            output_file=destination,
            settings=settings,
            placement=placement,
            video_width=video_width,
            video_height=video_height,
            music_file=music_track.file,
            final_duration=final_duration,
        )

        processed.append(
            ProcessedVideo(
                input_file=input_file,
                output_file=destination,
                music_file=music_track.file,
                final_duration=final_duration,
                crf=encode_result.crf,
                file_size_bytes=encode_result.size_bytes,
            )
        )

        if on_file_done:
            on_file_done(index, total, input_file, destination)

    return processed
