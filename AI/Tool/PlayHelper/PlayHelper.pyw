"""PlayHelper - 여러 작은 기능을 모아 둔 데스크톱 도우미 앱 (웹 화면).

구성 (AI/Tool/PlayHelper 폴더):
    PlayHelper.pyw   이 파일. 내 컴퓨터 안에서만 접속되는 작은 웹 서버를 켜고,
                     Edge '앱 모드' 창(주소창 없는 창)으로 화면을 연다.
    PlayHelper.html  화면 (HTML/CSS/JS 한 파일)
    PlayHelper.ico   아이콘 (바로가기 + 창 아이콘)

실행:   바탕화면이나 시작 메뉴의 'PlayHelper' 바로가기
        (바로가기 만들기: powershell -ExecutionPolicy Bypass -File make_shortcut.ps1)
개발용: ..\\.venv\\Scripts\\python PlayHelper.pyw --browser
        (기본 브라우저로 열고, 서버 로그를 콘솔에 출력. --no-open을 붙이면 서버만 켬)

창을 닫으면 서버도 몇 초 뒤 스스로 꺼진다. 이미 켜져 있을 때 다시 실행하면 창만 새로 연다.

기능 추가 방법:
    1. PlayHelper.html에 메뉴 항목과 화면(section)을 추가한다.
    2. 기능 코드는 PlayHelper/<분류>/<기능>/ 폴더에 두고 (예: Video/GIF/GIF.py),
       서버에서 처리할 일이 있으면 아래 Handler의 POST_ROUTES에 함수를 추가한다.

기능별 설명과 수정 요청 문서:
    - GIF: AI/Video/GIF.md
"""

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent          # AI/Tool/PlayHelper
# 기능 코드는 이 폴더 안 <분류>/<기능>/ 에 있다 (예: Video/GIF/GIF.py)
sys.path.insert(0, str(HERE / "Video" / "GIF"))
import GIF  # noqa: E402

APP_NAME = "PlayHelper"
HTML_FILE = HERE / "PlayHelper.html"
ICON_FILE = HERE / "PlayHelper.ico"
HOST, PORT = "127.0.0.1", 47821
URL = f"http://{HOST}:{PORT}/"
APP_DATA = Path(os.environ.get("LOCALAPPDATA", str(HERE))) / APP_NAME
UPLOAD_DIR = APP_DATA / "uploads"     # 화면에 끌어다 놓은 파일을 잠시 두는 곳 (변환 후 삭제)

IDLE_TIMEOUT = 180   # 화면 신호(heartbeat)가 이 시간(초) 동안 없으면 종료 (창이 최소화돼도 1분에 한 번은 옴)
CLOSE_GRACE = 8      # 창을 닫은 뒤 이 시간(초) 안에 다른 창 신호가 없으면 종료

VIDEO_TYPES = [("동영상 파일", "*.mp4 *.mkv *.mov *.avi *.webm *.wmv *.flv *.m4v *.ts *.gif"),
               ("모든 파일", "*.*")]


# ---------------------------------------------------------------- 작업(Job) 관리
class Job:
    """GIF 변환 한 건. 화면은 /api/jobs/<id>를 주기적으로 조회해 진행 상황을 그린다."""

    def __init__(self) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.status = "running"          # running / done / error
        self.log: list[str] = []
        self.progress = 0.0
        self.error: str | None = None
        self.output: Path | None = None

    def to_dict(self) -> dict:
        data = {"id": self.id, "status": self.status, "log": self.log,
                "progress": round(self.progress, 3), "error": self.error}
        if self.output:
            data["result"] = {"name": self.output.name, "path": str(self.output),
                              "folder": str(self.output.parent),
                              "size": self.output.stat().st_size,
                              "url": f"/api/jobs/{self.id}/file"}
        return data


JOBS: dict[str, Job] = {}


def running_jobs() -> int:
    return sum(1 for j in JOBS.values() if j.status == "running")


def run_gif_job(job: Job, options: dict) -> None:
    source = Path(options["source"])
    try:
        def on_progress(p: float) -> None:
            job.progress = p
        job.output = GIF.create_gif(**options, log=job.log.append, progress=on_progress)
        job.status = "done"
    except GIF.GifError as e:
        job.error, job.status = str(e), "error"
    except Exception:
        job.error, job.status = "예상하지 못한 오류가 났습니다.\n" + traceback.format_exc(), "error"
    finally:
        # 끌어다 놓아 임시로 올린 파일이면 지운다
        if UPLOAD_DIR in source.parents:
            shutil.rmtree(source.parent, ignore_errors=True)


def gif_options(body: dict) -> dict:
    """화면에서 받은 값을 create_gif() 인자로 바꾼다. 잘못되면 ValueError(사용자용 문구)."""
    def text(key: str) -> str:
        return str(body.get(key) or "").strip()

    start = GIF.parse_time(text("start") or "0")
    end_text = text("end")
    if not end_text and ":" in text("duration"):
        end_text = text("duration")   # 길이 칸에 "30:54"처럼 시각을 적었으면 끝 시간으로 본다
    end = GIF.parse_time(end_text) if end_text else None
    duration = None
    if end is None:
        try:
            duration = float(text("duration") or GIF.DEFAULT_DURATION)
        except ValueError:
            raise ValueError("길이(초)는 숫자로 입력하세요.") from None
    try:
        fps, width = int(body.get("fps", GIF.DEFAULT_FPS)), int(body.get("width", GIF.DEFAULT_WIDTH))
    except (TypeError, ValueError):
        raise ValueError("FPS와 가로 크기는 숫자로 입력하세요.") from None
    if not 1 <= fps <= 60 or not 16 <= width <= 4000:
        raise ValueError("FPS는 1~60, 가로 크기는 16~4000 사이여야 합니다.")
    return dict(source=text("source"), start=start, end=end, duration=duration, fps=fps,
                width=width, output_dir=Path(text("outDir") or GIF.OUTPUT_DIR))


# ---------------------------------------------------------------- 윈도우 기능 (파일 창, 탐색기)
DIALOG_LOCK = threading.Lock()


def ask_path(kind: str, initial: str = "") -> str:
    """윈도우 파일/폴더 선택 창을 띄워 고른 경로를 돌려준다 (취소하면 빈 문자열)."""
    import tkinter as tk
    from tkinter import filedialog
    with DIALOG_LOCK:
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)   # 앱 창 뒤에 숨지 않게
        try:
            if kind == "file":
                path = filedialog.askopenfilename(parent=root, title="동영상 파일 선택", filetypes=VIDEO_TYPES)
            else:
                path = filedialog.askdirectory(parent=root, title="저장 폴더 선택",
                                               initialdir=initial or str(GIF.OUTPUT_DIR))
        finally:
            root.destroy()
    return str(Path(path)) if path else ""


def reveal(path: Path, select: bool) -> None:
    if select and path.exists():
        subprocess.Popen(["explorer", "/select,", str(path)])
    else:
        target = path if path.is_dir() else path.parent
        target.mkdir(parents=True, exist_ok=True)
        os.startfile(str(target))


# ---------------------------------------------------------------- 웹 서버
class State:
    last_seen = time.time()
    closed_at: float | None = None


class Handler(BaseHTTPRequestHandler):
    server_version = APP_NAME

    # --- 공통 ---
    def log_message(self, fmt: str, *args) -> None:
        if sys.stderr:
            sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    def _host_ok(self) -> bool:
        # 다른 사이트가 이 서버에 접근하는 것(DNS rebinding 등)을 막는다
        return self.headers.get("Host") in (f"{HOST}:{PORT}", f"localhost:{PORT}")

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data: dict, code: int = 200) -> None:
        self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    # --- GET ---
    def do_GET(self) -> None:
        if not self._host_ok():
            return self._send(403, b"forbidden", "text/plain")
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            # 아이콘 주소에 수정 시각을 붙여, 아이콘을 바꾸면 창이 예전 아이콘(캐시)을 쓰지 않게 한다
            version = int(ICON_FILE.stat().st_mtime)
            html = HTML_FILE.read_text(encoding="utf-8").replace("/icon.ico", f"/icon.ico?v={version}")
            return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
        if path in ("/icon.ico", "/favicon.ico"):
            return self._send(200, ICON_FILE.read_bytes(), "image/x-icon")
        if path == "/api/ping":
            return self._json({"app": APP_NAME})
        if path == "/api/defaults":
            return self._json({"outDir": str(GIF.OUTPUT_DIR), "fps": GIF.DEFAULT_FPS,
                               "width": GIF.DEFAULT_WIDTH, "duration": GIF.DEFAULT_DURATION})
        parts = path.strip("/").split("/")
        if len(parts) >= 3 and parts[:2] == ["api", "jobs"] and parts[2] in JOBS:
            job = JOBS[parts[2]]
            if len(parts) == 3:
                return self._json(job.to_dict())
            if parts[3:] == ["file"] and job.output and job.output.exists():
                return self._send(200, job.output.read_bytes(), "image/gif")
        self._send(404, b"not found", "text/plain")

    # --- POST ---
    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if not self._host_ok():
            return self._send(403, b"forbidden", "text/plain")
        if path == "/api/bye":                 # 창을 닫을 때 (sendBeacon은 헤더를 못 붙임)
            State.closed_at = time.time()
            return self._send(204, b"", "text/plain")
        # 이 헤더는 다른 사이트에서 보낸 요청에는 붙을 수 없다 (CORS 사전 확인에서 막힘)
        if self.headers.get("X-PlayHelper") != "1":
            return self._send(403, b"forbidden", "text/plain")
        handler = self.POST_ROUTES.get(path)
        if not handler:
            return self._send(404, b"not found", "text/plain")
        try:
            handler(self)
        except ValueError as e:
            self._json({"error": str(e)}, 400)
        except Exception:
            self._json({"error": "서버 오류\n" + traceback.format_exc()}, 500)

    def api_heartbeat(self) -> None:
        State.last_seen = time.time()
        self._json({"ok": True, "running": running_jobs()})

    def api_pick_file(self) -> None:
        self._json({"path": ask_path("file")})

    def api_pick_folder(self) -> None:
        self._json({"path": ask_path("folder", self._read_json().get("initial", ""))})

    def api_upload(self) -> None:
        """끌어다 놓은 파일을 임시 폴더에 저장하고 그 경로를 돌려준다."""
        name = Path(parse_qs(urlparse(self.path).query).get("name", ["video"])[0]).name or "video"
        folder = UPLOAD_DIR / uuid.uuid4().hex[:12]
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / name
        remaining = int(self.headers.get("Content-Length") or 0)
        with open(target, "wb") as f:
            while remaining > 0:
                chunk = self.rfile.read(min(remaining, 1024 * 1024))
                if not chunk:
                    break
                f.write(chunk)
                remaining -= len(chunk)
        self._json({"path": str(target), "name": name})

    def api_gif(self) -> None:
        options = gif_options(self._read_json())
        if not options["source"]:
            raise ValueError("유튜브 주소나 동영상 파일을 넣어 주세요.")
        job = Job()
        JOBS[job.id] = job
        threading.Thread(target=run_gif_job, args=(job, options), daemon=True).start()
        self._json({"id": job.id})

    def api_open(self) -> None:
        body = self._read_json()
        what = body.get("what")
        if what == "folder":
            reveal(Path(body.get("path") or GIF.OUTPUT_DIR), select=False)
        else:
            job = JOBS.get(body.get("job", ""))
            if not job or not job.output:
                raise ValueError("결과 파일을 찾을 수 없습니다.")
            if what == "file":
                os.startfile(str(job.output))
            else:
                reveal(job.output, select=True)
        self._json({"ok": True})

    POST_ROUTES = {
        "/api/heartbeat": api_heartbeat,
        "/api/pick-file": api_pick_file,
        "/api/pick-folder": api_pick_folder,
        "/api/upload": api_upload,
        "/api/gif": api_gif,
        "/api/open": api_open,
    }


def watchdog(server: ThreadingHTTPServer) -> None:
    """창이 모두 닫히면 서버를 끈다. 변환 중에는 끄지 않는다."""
    while True:
        time.sleep(1)
        if running_jobs():
            continue
        now = time.time()
        closed = State.closed_at is not None and State.last_seen < State.closed_at \
            and now - State.closed_at > CLOSE_GRACE
        if closed or now - State.last_seen > IDLE_TIMEOUT:
            server.shutdown()
            return


# ---------------------------------------------------------------- 실행
def find_app_browser() -> str | None:
    """주소창 없는 '앱 모드' 창을 띄울 수 있는 브라우저 (Edge 우선, 없으면 Chrome)."""
    roots = [os.environ.get(k) for k in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    for rel in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
        for root in filter(None, roots):
            exe = Path(root) / rel
            if exe.exists():
                return str(exe)
    return None


def open_window(use_default_browser: bool) -> None:
    exe = None if use_default_browser else find_app_browser()
    if not exe:
        webbrowser.open(URL)
        return
    subprocess.Popen([exe, f"--app={URL}", f"--user-data-dir={APP_DATA / 'browser'}",
                      "--no-first-run", "--no-default-browser-check", "--window-size=1180,820"])


def already_running() -> bool:
    try:
        with urlopen(URL + "api/ping", timeout=1) as r:
            return json.loads(r.read()).get("app") == APP_NAME
    except Exception:
        return False


def show_error(message: str) -> None:
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, APP_NAME, 0x10)
    except Exception:
        print(message, file=sys.stderr)


def main() -> None:
    use_default_browser = "--browser" in sys.argv
    APP_DATA.mkdir(parents=True, exist_ok=True)
    if sys.stderr is None:  # pythonw로 실행하면 콘솔이 없다 → 오류는 파일로
        sys.stderr = open(APP_DATA / "error.log", "a", encoding="utf-8", buffering=1)
        Handler.log_message = lambda self, *a: None
    try:  # 파일 선택 창 글자가 흐릿하지 않게
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

    if already_running():
        open_window(use_default_browser)
        return
    try:
        server = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError:
        show_error(f"{PORT}번 포트를 다른 프로그램이 쓰고 있어서 PlayHelper를 켤 수 없습니다.")
        return

    shutil.rmtree(UPLOAD_DIR, ignore_errors=True)
    threading.Thread(target=watchdog, args=(server,), daemon=True).start()
    if "--no-open" not in sys.argv:   # --no-open: 서버만 켜기 (테스트용)
        open_window(use_default_browser)
    print(f"{APP_NAME}: {URL}")  # pythonw에서는 sys.stdout이 없어 아무것도 안 함
    server.serve_forever()
    shutil.rmtree(UPLOAD_DIR, ignore_errors=True)


if __name__ == "__main__":
    main()
