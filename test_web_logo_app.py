import json
import tempfile
import threading
import unittest
from pathlib import Path

import web_logo_app


class WebLogoAppTests(unittest.TestCase):
    def test_default_config_uses_expected_assets(self):
        config = web_logo_app.default_config(Path("/tmp/app"))

        self.assertEqual(config["inputDir"], "/tmp/app")
        self.assertEqual(config["logoFile"], "/tmp/app/assets/logo.png")
        self.assertEqual(config["endSlideFile"], "/tmp/app/assets/end-slide-donor-panel.jpg")
        self.assertEqual(config["musicDir"], "/tmp/app/assets/music")
        self.assertEqual(config["outputDir"], "/tmp/app/output")
        self.assertEqual(config["position"], "top-right")
        self.assertEqual(config["endSlideSeconds"], 3.0)
        self.assertEqual(config["musicGroupSize"], 3)
        self.assertTrue(config["autoFitSize"])
        self.assertEqual(config["targetSizeMb"], 16.0)

    def test_json_response_sets_headers_and_body(self):
        body, headers = web_logo_app.json_response({"ok": True}, status=201)

        self.assertEqual(json.loads(body.decode("utf-8")), {"ok": True})
        self.assertEqual(headers["Content-Type"], "application/json; charset=utf-8")
        self.assertEqual(headers["Status"], "201")

    def test_job_manager_rejects_parallel_runs(self):
        manager = web_logo_app.JobManager()
        calls = []
        release = threading.Event()

        def runner(_settings, on_file_start=None, on_file_done=None):
            calls.append("run")
            release.wait(timeout=2)
            return []

        first = manager.start(web_logo_app.config_to_settings(self._valid_config()), runner=runner)
        second = manager.start(web_logo_app.config_to_settings(self._valid_config()), runner=runner)
        release.set()
        manager.wait(timeout=2)

        self.assertTrue(first["started"])
        self.assertFalse(second["started"])
        self.assertEqual(calls, ["run"])

    def test_config_to_settings_converts_paths_and_numbers(self):
        config = self._valid_config()
        settings = web_logo_app.config_to_settings(config)

        self.assertEqual(settings.input_dir, Path(config["inputDir"]))
        self.assertEqual(settings.logo_file, Path(config["logoFile"]))
        self.assertEqual(settings.end_slide_seconds, 3.0)
        self.assertEqual(settings.logo_width_percent, 34.0)
        self.assertEqual(settings.music_group_size, 3)
        self.assertTrue(settings.auto_fit_size)
        self.assertEqual(settings.target_size_mb, 16.0)

    def _valid_config(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            return {
                "inputDir": str(root / "videos"),
                "outputDir": str(root / "output"),
                "logoFile": str(root / "logo.png"),
                "endSlideFile": str(root / "end.jpg"),
                "musicDir": str(root / "music"),
                "suffix": "_out",
                "position": "top-right",
                "logoWidthPercent": 34,
                "marginPercent": 3.5,
                "endSlideSeconds": 3,
                "crf": 20,
                "preset": "veryfast",
                "musicGroupSize": 3,
                "autoFitSize": True,
                "targetSizeMb": 16,
            }


if __name__ == "__main__":
    unittest.main()
