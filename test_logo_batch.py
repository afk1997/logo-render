import shutil
import tempfile
import unittest
from pathlib import Path

import logo_batch


class LogoBatchTests(unittest.TestCase):
    def test_discovers_supported_videos_in_folder_only(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "first.mp4").write_text("")
            (root / "second.MOV").write_text("")
            (root / "notes.txt").write_text("")
            (root / "nested").mkdir()
            (root / "nested" / "hidden.mp4").write_text("")

            videos = logo_batch.discover_videos(root)

        self.assertEqual([video.name for video in videos], ["first.mp4", "second.MOV"])

    def test_discovers_supported_audio_in_folder_only(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "short.mp3").write_text("")
            (root / "long.MP3").write_text("")
            (root / "notes.txt").write_text("")
            (root / "nested").mkdir()
            (root / "nested" / "hidden.mp3").write_text("")

            audio_files = logo_batch.discover_audio_files(root)

        self.assertEqual([audio.name for audio in audio_files], ["long.MP3", "short.mp3"])

    def test_output_name_preserves_video_name_with_suffix(self):
        output = logo_batch.output_path(
            Path("/tmp/out"),
            Path("/tmp/in/WhatsApp Video 2026-05-21 at 19.42.02.mp4"),
            "_out",
        )

        self.assertEqual(output, Path("/tmp/out/WhatsApp Video 2026-05-21 at 19.42.02_out.mp4"))

    def test_calculates_top_right_overlay_from_percentages(self):
        placement = logo_batch.calculate_placement(
            video_width=478,
            logo_width_percent=34,
            margin_percent=3.5,
            position="top-right",
        )

        self.assertEqual(placement.logo_width, 164)
        self.assertEqual(placement.margin, 17)
        self.assertEqual(placement.overlay_x, "W-w-17")
        self.assertEqual(placement.overlay_y, "17")

    def test_calculates_bottom_right_overlay(self):
        placement = logo_batch.calculate_placement(
            video_width=478,
            logo_width_percent=34,
            margin_percent=3.5,
            position="bottom-right",
        )

        self.assertEqual(placement.overlay_x, "W-w-17")
        self.assertEqual(placement.overlay_y, "H-h-17")

    def test_builds_ffmpeg_command_with_no_stdin_and_optional_audio(self):
        settings = logo_batch.BatchSettings(
            input_dir=Path("/tmp/in"),
            output_dir=Path("/tmp/out"),
            logo_file=Path("/tmp/logo.png"),
            end_slide_file=Path("/tmp/end.jpg"),
            music_dir=Path("/tmp/music"),
            suffix="_out",
            position="top-right",
            logo_width_percent=34,
            margin_percent=3.5,
            end_slide_seconds=3,
            crf=20,
            preset="veryfast",
            audio_bitrate="160k",
        )
        placement = logo_batch.Placement(logo_width=164, margin=17, overlay_x="W-w-17", overlay_y="17")

        command = logo_batch.build_ffmpeg_command(
            ffmpeg_path="/usr/local/bin/ffmpeg",
            input_file=Path("/tmp/in/sample.mp4"),
            output_file=Path("/tmp/out/sample_out.mp4"),
            settings=settings,
            placement=placement,
            video_width=478,
            video_height=850,
            music_file=Path("/tmp/music/track.mp3"),
            final_duration=31.2,
        )

        self.assertIn("-nostdin", command)
        self.assertIn("-loop", command)
        self.assertIn("-stream_loop", command)
        self.assertIn("-map", command)
        self.assertNotIn("0:a?", command)
        self.assertIn("3:a:0", command)
        self.assertIn("-t", command)
        self.assertIn("31.200", command)
        filter_complex = command[command.index("-filter_complex") + 1]
        self.assertIn("[1:v]format=rgba,scale=164:-1[logo];[0:v][logo]overlay=W-w-17:17:eof_action=repeat:format=auto,setsar=1,format=yuv420p[main]", filter_complex)
        self.assertIn("[main][end]concat=n=2:v=1:a=0[v]", filter_complex)

    def test_builds_ffmpeg_command_with_crf_override(self):
        settings = logo_batch.BatchSettings(
            input_dir=Path("/tmp/in"),
            output_dir=Path("/tmp/out"),
            logo_file=Path("/tmp/logo.png"),
            end_slide_file=Path("/tmp/end.jpg"),
            music_dir=Path("/tmp/music"),
            crf=20,
        )

        command = logo_batch.build_ffmpeg_command(
            ffmpeg_path="/usr/local/bin/ffmpeg",
            input_file=Path("/tmp/in/sample.mp4"),
            output_file=Path("/tmp/out/sample_out.mp4"),
            settings=settings,
            placement=logo_batch.Placement(logo_width=164, margin=17, overlay_x="W-w-17", overlay_y="17"),
            video_width=478,
            video_height=850,
            music_file=Path("/tmp/music/track.mp3"),
            final_duration=31.2,
            crf=27,
        )

        self.assertEqual(command[command.index("-crf") + 1], "27")

    def test_find_best_crf_under_target_uses_lowest_fitting_crf(self):
        attempts = []
        sizes = {
            22: 18_000_000,
            25: 13_000_000,
            23: 17_000_000,
            24: 15_000_000,
        }

        result = logo_batch.find_best_crf_under_target(
            target_bytes=16_000_000,
            min_crf=22,
            max_crf=25,
            encode_and_size=lambda crf: attempts.append(crf) or sizes[crf],
        )

        self.assertEqual(result.crf, 24)
        self.assertEqual(result.size_bytes, 15_000_000)
        self.assertEqual(attempts, [23, 24])

    def test_target_size_is_per_output_file(self):
        self.assertEqual(logo_batch.target_size_bytes(16), 16 * 1024 * 1024)

    def test_find_best_crf_raises_when_no_candidate_fits(self):
        with self.assertRaisesRegex(RuntimeError, "Could not fit"):
            logo_batch.find_best_crf_under_target(
                target_bytes=16_000_000,
                min_crf=20,
                max_crf=21,
                encode_and_size=lambda _crf: 18_000_000,
            )

    def test_selects_shortest_audio_that_covers_final_duration(self):
        tracks = [
            logo_batch.AudioTrack(Path("long.mp3"), 157.0),
            logo_batch.AudioTrack(Path("short.mp3"), 137.0),
        ]

        selected = logo_batch.select_audio_track(tracks, required_duration=140.0)

        self.assertEqual(selected.file, Path("long.mp3"))

    def test_selects_longest_audio_when_all_tracks_are_too_short(self):
        tracks = [
            logo_batch.AudioTrack(Path("short.mp3"), 30.0),
            logo_batch.AudioTrack(Path("long.mp3"), 45.0),
        ]

        selected = logo_batch.select_audio_track(tracks, required_duration=60.0)

        self.assertEqual(selected.file, Path("long.mp3"))

    def test_music_plan_uses_each_shuffled_track_for_three_videos(self):
        tracks = [
            logo_batch.AudioTrack(Path("a.mp3"), 30.0),
            logo_batch.AudioTrack(Path("b.mp3"), 30.0),
        ]

        plan = logo_batch.build_music_plan(
            tracks,
            video_count=8,
            group_size=3,
            shuffle=lambda items: items.reverse(),
        )

        self.assertEqual(
            [track.file.name for track in plan],
            ["b.mp3", "b.mp3", "b.mp3", "a.mp3", "a.mp3", "a.mp3", "b.mp3", "b.mp3"],
        )

    def test_music_plan_uses_single_track_for_all_videos(self):
        tracks = [logo_batch.AudioTrack(Path("only.mp3"), 30.0)]

        plan = logo_batch.build_music_plan(
            tracks,
            video_count=7,
            group_size=3,
            shuffle=lambda _items: None,
        )

        self.assertEqual([track.file.name for track in plan], ["only.mp3"] * 7)

    def test_music_plan_shuffles_each_cycle_through_all_tracks(self):
        tracks = [
            logo_batch.AudioTrack(Path("a.mp3"), 30.0),
            logo_batch.AudioTrack(Path("b.mp3"), 30.0),
            logo_batch.AudioTrack(Path("c.mp3"), 30.0),
        ]
        calls = []

        def rotate(items):
            calls.append([track.file.name for track in items])
            first = items.pop(0)
            items.append(first)

        plan = logo_batch.build_music_plan(
            tracks,
            video_count=10,
            group_size=3,
            shuffle=rotate,
        )

        self.assertEqual(len(calls), 2)
        self.assertEqual(
            [track.file.name for track in plan],
            ["b.mp3", "b.mp3", "b.mp3", "c.mp3", "c.mp3", "c.mp3", "a.mp3", "a.mp3", "a.mp3", "b.mp3"],
        )

    def test_finds_executable_from_common_paths(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            fake_ffmpeg = Path(temp_dir) / "ffmpeg"
            fake_ffmpeg.write_text("#!/bin/sh\n")
            fake_ffmpeg.chmod(0o755)

            found = logo_batch.find_executable("ffmpeg", extra_paths=[fake_ffmpeg])

        self.assertEqual(found, str(fake_ffmpeg))

    def test_returns_none_when_executable_is_missing(self):
        self.assertIsNone(
            logo_batch.find_executable(
                "definitely-not-installed-arham-test",
                extra_paths=[],
                which=shutil.which,
            )
        )


if __name__ == "__main__":
    unittest.main()
