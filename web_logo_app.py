from __future__ import annotations

import json
import os
import platform
import socket
import subprocess
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlparse

import logo_batch


APP_DIR = Path(__file__).resolve().parent
ASSETS_DIR = APP_DIR / "assets"
MUSIC_DIR = ASSETS_DIR / "music"


def default_config(app_dir: Path = APP_DIR) -> dict:
    return {
        "inputDir": str(app_dir),
        "logoFile": str(app_dir / "assets" / "logo.png"),
        "endSlideFile": str(app_dir / "assets" / "end-slide-donor-panel.jpg"),
        "musicDir": str(app_dir / "assets" / "music"),
        "outputDir": str(app_dir / "output"),
        "suffix": "_out",
        "position": "top-right",
        "logoWidthPercent": 34.0,
        "marginPercent": 3.5,
        "endSlideSeconds": 3.0,
        "musicGroupSize": 3,
        "autoFitSize": True,
        "targetSizeMb": 16.0,
        "crf": 20,
        "preset": "veryfast",
    }


def json_response(payload: dict, status: int = 200) -> tuple[bytes, dict[str, str]]:
    body = json.dumps(payload, indent=2).encode("utf-8")
    return body, {
        "Status": str(status),
        "Content-Type": "application/json; charset=utf-8",
        "Content-Length": str(len(body)),
    }


def config_to_settings(config: dict) -> logo_batch.BatchSettings:
    return logo_batch.BatchSettings(
        input_dir=Path(config["inputDir"]).expanduser(),
        output_dir=Path(config["outputDir"]).expanduser(),
        logo_file=Path(config["logoFile"]).expanduser(),
        end_slide_file=Path(config["endSlideFile"]).expanduser(),
        music_dir=Path(config["musicDir"]).expanduser(),
        suffix=config.get("suffix") or "_out",
        position=config.get("position") or "top-right",
        logo_width_percent=float(config.get("logoWidthPercent", 34)),
        margin_percent=float(config.get("marginPercent", 3.5)),
        end_slide_seconds=float(config.get("endSlideSeconds", 3)),
        music_group_size=int(config.get("musicGroupSize", 3)),
        auto_fit_size=bool(config.get("autoFitSize", True)),
        target_size_mb=float(config.get("targetSizeMb", 16)),
        crf=int(config.get("crf", 20)),
        preset=config.get("preset") or "veryfast",
        audio_bitrate="160k",
    )


def choose_with_osascript(kind: str, prompt: str, default_path: str) -> str:
    if kind == "folder":
        script = """
on run argv
  set promptText to item 1 of argv
  set defaultPath to item 2 of argv
  set chosenItem to choose folder with prompt promptText default location (POSIX file defaultPath)
  return POSIX path of chosenItem
end run
"""
    else:
        script = """
on run argv
  set promptText to item 1 of argv
  set defaultPath to item 2 of argv
  set chosenItem to choose file with prompt promptText default location (POSIX file defaultPath)
  return POSIX path of chosenItem
end run
"""

    result = subprocess.run(
        ["/usr/bin/osascript", "-", prompt, default_path],
        input=script,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "Selection was cancelled.")
    return result.stdout.strip()


class JobManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._state = {
            "running": False,
            "done": False,
            "error": None,
            "progress": 0,
            "total": 0,
            "logs": [],
            "outputDir": "",
        }

    def start(
        self,
        settings: logo_batch.BatchSettings,
        runner: Callable = logo_batch.process_batch,
    ) -> dict:
        with self._lock:
            if self._state["running"]:
                return {"started": False, "message": "A job is already running."}

            self._state = {
                "running": True,
                "done": False,
                "error": None,
                "progress": 0,
                "total": 0,
                "logs": [],
                "outputDir": str(settings.output_dir),
            }

        self._thread = threading.Thread(target=self._run, args=(settings, runner), daemon=True)
        self._thread.start()
        return {"started": True}

    def wait(self, timeout: Optional[float] = None) -> None:
        if self._thread:
            self._thread.join(timeout=timeout)

    def status(self) -> dict:
        with self._lock:
            return {
                **self._state,
                "logs": list(self._state["logs"]),
            }

    def _append_log(self, text: str) -> None:
        with self._lock:
            logs = self._state["logs"]
            logs.append(text)
            if len(logs) > 500:
                del logs[: len(logs) - 500]

    def _run(self, settings: logo_batch.BatchSettings, runner: Callable) -> None:
        def on_file_start(index, total, input_file, output_file, placement, music_track, final_duration):
            with self._lock:
                self._state["total"] = total
            self._append_log(
                "\n".join(
                    [
                        f"Processing {index}/{total}: {input_file.name}",
                        f"  Output: {output_file.name}",
                        f"  Logo: {placement.logo_width}px wide, {placement.margin}px margin, {settings.position}",
                        f"  Music: {music_track.file.name}",
                        f"  Final length: {final_duration:.1f}s including {settings.end_slide_seconds:.1f}s end slide",
                        f"  Target size: under {settings.target_size_mb:.1f} MB" if settings.auto_fit_size else "  Auto size: off",
                        "",
                    ]
                )
            )

        def on_file_done(index, total, _input_file, output_file):
            with self._lock:
                self._state["progress"] = index
                self._state["total"] = total
            self._append_log(f"Finished: {output_file.name}\n")

        try:
            processed = runner(settings, on_file_start=on_file_start, on_file_done=on_file_done)
            for item in processed:
                self._append_log(
                    f"Final: {item.output_file.name} | CRF {item.crf} | {item.file_size_bytes / (1024 * 1024):.2f} MB"
                )
            self._append_log(f"Finished. Created {len(processed)} video(s).")
            with self._lock:
                self._state["done"] = True
                self._state["running"] = False
        except Exception as error:
            self._append_log(f"Error: {error}")
            with self._lock:
                self._state["error"] = str(error)
                self._state["running"] = False


JOB_MANAGER = JobManager()


class LogoRequestHandler(BaseHTTPRequestHandler):
    server_version = "ArhamLogoWeb/1.0"

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/":
            self._send_bytes(INDEX_HTML.encode("utf-8"), "text/html; charset=utf-8")
        elif path == "/app.css":
            self._send_bytes(APP_CSS.encode("utf-8"), "text/css; charset=utf-8")
        elif path == "/app.js":
            self._send_bytes(APP_JS.encode("utf-8"), "application/javascript; charset=utf-8")
        elif path == "/api/defaults":
            self._send_json(default_config())
        elif path == "/api/status":
            self._send_json(JOB_MANAGER.status())
        else:
            self._send_json({"error": "Not found"}, status=404)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            payload = self._read_json()
            if path == "/api/select":
                self._handle_select(payload)
            elif path == "/api/start":
                self._handle_start(payload)
            elif path == "/api/open-output":
                self._handle_open_output(payload)
            else:
                self._send_json({"error": "Not found"}, status=404)
        except Exception as error:
            self._send_json({"error": str(error)}, status=400)

    def log_message(self, format: str, *args) -> None:
        return

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def _handle_select(self, payload: dict) -> None:
        kind = payload.get("kind")
        if kind not in {"folder", "file"}:
            raise ValueError("Selection kind must be folder or file.")

        prompt = payload.get("prompt") or "Choose item"
        default_path = payload.get("defaultPath") or str(APP_DIR)
        default_item = Path(default_path).expanduser()
        if default_item.is_file():
            default_path = str(default_item.parent)

        if platform.system() != "Darwin":
            raise RuntimeError("Browse buttons are currently supported on macOS. Paste the path manually on this system.")

        selected = choose_with_osascript(kind, prompt, default_path)
        self._send_json({"path": selected})

    def _handle_start(self, payload: dict) -> None:
        settings = config_to_settings(payload)
        logo_batch.validate_settings(settings)
        result = JOB_MANAGER.start(settings)
        status = 200 if result["started"] else 409
        self._send_json(result, status=status)

    def _handle_open_output(self, payload: dict) -> None:
        output_dir = Path(payload.get("outputDir") or default_config()["outputDir"]).expanduser()
        output_dir.mkdir(parents=True, exist_ok=True)
        if platform.system() == "Darwin":
            subprocess.Popen(["open", str(output_dir)])
        elif platform.system() == "Windows":
            os.startfile(str(output_dir))  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(output_dir)])
        self._send_json({"ok": True})

    def _send_json(self, payload: dict, status: int = 200) -> None:
        body, headers = json_response(payload, status=status)
        self.send_response(status)
        for key, value in headers.items():
            if key != "Status":
                self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, body: bytes, content_type: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def open_browser(url: str) -> None:
    if platform.system() == "Darwin":
        result = subprocess.run(["open", "-a", "Google Chrome", url], capture_output=True, text=True, check=False)
        if result.returncode != 0:
            subprocess.Popen(["open", url])
    else:
        webbrowser.open(url)


def run_server() -> None:
    port = find_free_port()
    server = ThreadingHTTPServer(("127.0.0.1", port), LogoRequestHandler)
    url = f"http://127.0.0.1:{port}/"
    print(f"Local web UI running at {url}")
    print("Keep this Terminal window open while processing videos.")
    threading.Timer(0.4, lambda: open_browser(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


INDEX_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Arham Video Processor</title>
  <link rel="stylesheet" href="/app.css">
</head>
<body>
  <main class="shell">
    <header class="masthead">
      <div>
        <p class="eyebrow">Arham Always Care</p>
        <h1>Video Processor</h1>
      </div>
      <div class="status-pill" id="ffmpegStatus">Ready</div>
    </header>

    <section class="workspace">
      <div class="inputs">
        <div class="section-title">
          <h2>Files</h2>
          <p>Choose the source folders and assets. Paths stay on this machine.</p>
        </div>

        <label class="field">
          <span>Videos folder</span>
          <div class="picker-row">
            <input id="inputDir" type="text">
            <button data-pick="folder" data-target="inputDir" data-prompt="Choose the folder that contains the videos">Browse</button>
          </div>
        </label>

        <label class="field">
          <span>Logo file</span>
          <div class="picker-row">
            <input id="logoFile" type="text">
            <button data-pick="file" data-target="logoFile" data-prompt="Choose the logo image">Browse</button>
          </div>
        </label>

        <label class="field">
          <span>End slide</span>
          <div class="picker-row">
            <input id="endSlideFile" type="text">
            <button data-pick="file" data-target="endSlideFile" data-prompt="Choose the end slide image">Browse</button>
          </div>
        </label>

        <label class="field">
          <span>Music folder</span>
          <div class="picker-row">
            <input id="musicDir" type="text">
            <button data-pick="folder" data-target="musicDir" data-prompt="Choose the folder that contains MP3 files">Browse</button>
          </div>
        </label>

        <label class="field">
          <span>Output folder</span>
          <div class="picker-row">
            <input id="outputDir" type="text">
            <button data-pick="folder" data-target="outputDir" data-prompt="Choose the output folder">Browse</button>
          </div>
        </label>
      </div>

      <aside class="settings">
        <div class="section-title">
          <h2>Settings</h2>
          <p>Defaults are tuned for the sample portrait videos.</p>
        </div>

        <label class="field">
          <span>Logo position</span>
          <select id="position">
            <option value="top-right">Top right</option>
            <option value="top-left">Top left</option>
            <option value="top-center">Top center</option>
            <option value="bottom-right">Bottom right</option>
            <option value="bottom-left">Bottom left</option>
          </select>
        </label>

        <label class="range-field">
          <span>Logo size <strong id="logoSizeLabel">34%</strong></span>
          <input id="logoWidthPercent" type="range" min="10" max="60" step="1">
        </label>

        <label class="range-field">
          <span>Margin <strong id="marginLabel">3.5%</strong></span>
          <input id="marginPercent" type="range" min="0" max="10" step="0.5">
        </label>

        <div class="number-grid">
          <label class="field">
            <span>End slide seconds</span>
            <input id="endSlideSeconds" type="number" min="1" max="10" step="0.5">
          </label>

          <label class="field">
            <span>Starting CRF</span>
            <input id="crf" type="number" min="16" max="28" step="1">
          </label>
        </div>

        <label class="checkbox-field">
          <input id="autoFitSize" type="checkbox">
          <span>Auto fit under file size</span>
        </label>

        <label class="field">
          <span>Max file size MB</span>
          <input id="targetSizeMb" type="number" min="1" max="100" step="0.5">
        </label>

        <label class="field">
          <span>Videos per music track</span>
          <input id="musicGroupSize" type="number" min="1" max="20" step="1">
        </label>

        <div class="number-grid">
          <label class="field">
            <span>Output suffix</span>
            <input id="suffix" type="text">
          </label>

          <label class="field">
            <span>Speed</span>
            <select id="preset">
              <option>ultrafast</option>
              <option>superfast</option>
              <option selected>veryfast</option>
              <option>faster</option>
              <option>fast</option>
              <option>medium</option>
              <option>slow</option>
            </select>
          </label>
        </div>

        <button class="primary" id="startButton">Start Processing</button>
        <button class="secondary" id="openOutputButton">Open Output Folder</button>
      </aside>
    </section>

    <section class="progress-area">
      <div class="progress-top">
        <h2>Progress</h2>
        <span id="progressText">Waiting</span>
      </div>
      <progress id="progressBar" value="0" max="1"></progress>
      <pre id="logBox"></pre>
    </section>
  </main>
  <script src="/app.js"></script>
</body>
</html>
"""


APP_CSS = """
:root {
  color-scheme: light;
  --bg: #f4f0e7;
  --panel: #fffdf8;
  --ink: #1d2429;
  --muted: #64707a;
  --line: #d9d0c1;
  --accent: #b3262d;
  --accent-dark: #8f1e24;
  --field: #ffffff;
}

* { box-sizing: border-box; }

body {
  margin: 0;
  min-height: 100vh;
  background: var(--bg);
  color: var(--ink);
  font: 15px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
}

button, input, select { font: inherit; }

.shell {
  width: min(1180px, calc(100vw - 40px));
  margin: 0 auto;
  padding: 28px 0;
}

.masthead {
  display: flex;
  align-items: end;
  justify-content: space-between;
  gap: 20px;
  padding: 6px 0 22px;
  border-bottom: 1px solid var(--line);
}

.eyebrow {
  margin: 0 0 4px;
  color: var(--accent);
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  font-size: 12px;
}

h1, h2 { margin: 0; letter-spacing: 0; }
h1 { font-size: 34px; line-height: 1.05; }
h2 { font-size: 18px; }

.status-pill {
  min-width: 104px;
  text-align: center;
  border: 1px solid var(--line);
  border-radius: 999px;
  padding: 8px 14px;
  background: #fffaf1;
  color: var(--muted);
  font-weight: 700;
}

.workspace {
  display: grid;
  grid-template-columns: minmax(0, 1.4fr) minmax(320px, 0.8fr);
  gap: 22px;
  padding: 24px 0;
}

.inputs, .settings, .progress-area {
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 20px;
}

.section-title {
  margin-bottom: 16px;
}

.section-title p {
  margin: 4px 0 0;
  color: var(--muted);
}

.field, .range-field, .checkbox-field {
  display: grid;
  gap: 7px;
  margin-bottom: 14px;
  color: var(--muted);
  font-weight: 650;
}

.field span, .range-field span, .checkbox-field span {
  color: var(--ink);
}

.checkbox-field {
  display: flex;
  align-items: center;
  gap: 10px;
}

.checkbox-field input {
  width: 18px;
  height: 18px;
  min-width: 18px;
}

.picker-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 104px;
  gap: 8px;
}

input, select {
  width: 100%;
  height: 42px;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: var(--field);
  color: var(--ink);
  padding: 0 11px;
  min-width: 0;
}

input[type="range"] {
  height: 34px;
  padding: 0;
}

button {
  height: 42px;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: #f7f1e8;
  color: var(--ink);
  cursor: pointer;
  font-weight: 750;
}

button:hover { background: #efe5d7; }
button:disabled { opacity: 0.6; cursor: not-allowed; }

.primary {
  width: 100%;
  margin-top: 6px;
  background: var(--accent);
  border-color: var(--accent);
  color: white;
}

.primary:hover { background: var(--accent-dark); }

.secondary {
  width: 100%;
  margin-top: 10px;
}

.number-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}

.progress-area {
  padding: 18px 20px 20px;
}

.progress-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  margin-bottom: 10px;
}

#progressText {
  color: var(--muted);
  font-weight: 700;
}

progress {
  width: 100%;
  height: 14px;
  accent-color: var(--accent);
}

#logBox {
  min-height: 180px;
  max-height: 260px;
  overflow: auto;
  background: #191f24;
  color: #eef4f5;
  border-radius: 7px;
  padding: 14px;
  margin: 14px 0 0;
  white-space: pre-wrap;
  font: 13px/1.5 ui-monospace, SFMono-Regular, Menlo, monospace;
}

@media (max-width: 880px) {
  .workspace { grid-template-columns: 1fr; }
  .number-grid { grid-template-columns: 1fr; }
  .masthead { align-items: start; flex-direction: column; }
}
"""


APP_JS = """
const fields = [
  "inputDir", "logoFile", "endSlideFile", "musicDir", "outputDir",
  "suffix", "position", "logoWidthPercent", "marginPercent",
  "endSlideSeconds", "autoFitSize", "targetSizeMb", "musicGroupSize", "crf", "preset"
];

let polling = null;

const $ = (id) => document.getElementById(id);

async function request(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await response.json();
  if (!response.ok) {
    throw new Error(data.error || data.message || "Request failed");
  }
  return data;
}

function collectConfig() {
  const config = {};
  for (const id of fields) {
    const element = $(id);
    if (!element) continue;
    config[id] = element.type === "checkbox"
      ? element.checked
      : element.type === "number" || element.type === "range"
      ? Number(element.value)
      : element.value;
  }
  return config;
}

function setConfig(config) {
  for (const [key, value] of Object.entries(config)) {
    const element = $(key);
    if (!element) continue;
    if (element.type === "checkbox") {
      element.checked = Boolean(value);
    } else {
      element.value = value;
    }
  }
  syncLabels();
}

function syncLabels() {
  $("logoSizeLabel").textContent = `${Math.round(Number($("logoWidthPercent").value))}%`;
  $("marginLabel").textContent = `${Number($("marginPercent").value).toFixed(1)}%`;
}

function setRunning(isRunning) {
  $("startButton").disabled = isRunning;
  $("ffmpegStatus").textContent = isRunning ? "Running" : "Ready";
}

function appendLog(logs) {
  $("logBox").textContent = logs.join("\\n");
  $("logBox").scrollTop = $("logBox").scrollHeight;
}

async function pollStatus() {
  const status = await request("/api/status");
  $("progressBar").max = status.total || 1;
  $("progressBar").value = status.progress || 0;
  $("progressText").textContent = status.total
    ? `${status.progress || 0} / ${status.total}`
    : status.running ? "Starting" : "Waiting";
  appendLog(status.logs || []);

  if (!status.running) {
    setRunning(false);
    if (polling) {
      clearInterval(polling);
      polling = null;
    }
    if (status.error) {
      $("ffmpegStatus").textContent = "Error";
      alert(status.error);
    } else if (status.done) {
      $("ffmpegStatus").textContent = "Finished";
    }
  }
}

async function choosePath(button) {
  const target = button.dataset.target;
  const current = $(target).value;
  const data = await request("/api/select", {
    method: "POST",
    body: JSON.stringify({
      kind: button.dataset.pick,
      prompt: button.dataset.prompt,
      defaultPath: current || $("inputDir").value,
    }),
  });
  $(target).value = data.path;
}

async function startProcessing() {
  $("logBox").textContent = "";
  setRunning(true);
  $("ffmpegStatus").textContent = "Starting";
  const result = await request("/api/start", {
    method: "POST",
    body: JSON.stringify(collectConfig()),
  });
  if (!result.started) {
    throw new Error(result.message || "Could not start");
  }
  polling = setInterval(pollStatus, 800);
  await pollStatus();
}

async function openOutput() {
  await request("/api/open-output", {
    method: "POST",
    body: JSON.stringify({ outputDir: $("outputDir").value }),
  });
}

async function init() {
  const defaults = await request("/api/defaults");
  setConfig(defaults);

  $("logoWidthPercent").addEventListener("input", syncLabels);
  $("marginPercent").addEventListener("input", syncLabels);

  document.querySelectorAll("[data-pick]").forEach((button) => {
    button.addEventListener("click", async () => {
      try {
        await choosePath(button);
      } catch (error) {
        if (!String(error.message).includes("cancel")) alert(error.message);
      }
    });
  });

  $("startButton").addEventListener("click", async () => {
    try {
      await startProcessing();
    } catch (error) {
      setRunning(false);
      alert(error.message);
    }
  });

  $("openOutputButton").addEventListener("click", async () => {
    try {
      await openOutput();
    } catch (error) {
      alert(error.message);
    }
  });
}

init().catch((error) => alert(error.message));
"""


if __name__ == "__main__":
    run_server()
