"""GIF - 유튜브 영상이나 내 컴퓨터의 동영상 파일에서 특정 구간을 GIF로 만드는 도구.

PlayHelper 앱의 GIF 기능도 이 파일의 create_gif()를 사용한다.
기능 설명과 수정 요청은 AI/Video/GIF.md 에 있다.

준비 (처음 한 번, AI/Tool 폴더에서):
    py -m venv .venv
    .venv\\Scripts\\pip install -r requirements.txt

사용 예 (AI/Tool 폴더에서):
    .venv\\Scripts\\python PlayHelper\\Video\\GIF\\GIF.py "https://youtu.be/xxxx" --start 1:23 --end 1:30
    .venv\\Scripts\\python PlayHelper\\Video\\GIF\\GIF.py "C:\\Videos\\clip.mp4" --start 83 --duration 5
    .venv\\Scripts\\python PlayHelper\\Video\\GIF\\GIF.py "https://youtu.be/xxxx" -s 1:23 -d 4 --fps 15 --width 640
    전체 옵션: .venv\\Scripts\\python PlayHelper\\Video\\GIF\\GIF.py --help

결과물은 AI/Tool/output/Video/ 에 저장된다 (Git에는 올라가지 않음).

동작 방식:
    - 유튜브: yt-dlp로 영상의 실제 스트림 주소만 알아낸 뒤 (영상 전체를 받지 않음),
      ffmpeg가 그 주소에서 필요한 구간만 읽어 바로 GIF로 변환한다.
    - 동영상 파일: ffmpeg가 파일에서 필요한 구간만 읽어 GIF로 변환한다.

참고:
    - 유튜브 구조가 바뀌어 동작하지 않으면 yt-dlp를 업데이트한다:
      .venv\\Scripts\\pip install -U yt-dlp
    - 저작권이 있는 영상은 개인적인 용도로만 사용한다.
"""

import argparse
import re
import subprocess
import sys
import threading
from pathlib import Path
from typing import Callable

import imageio_ffmpeg
import yt_dlp

TOOL_DIR = Path(__file__).resolve().parents[3]   # AI/Tool
OUTPUT_DIR = TOOL_DIR / "output" / "Video"
DEFAULT_DURATION = 5.0
DEFAULT_FPS = 12
DEFAULT_WIDTH = 480
DEFAULT_MAX_HEIGHT = 720
LONG_GIF_WARNING = 30.0  # 이보다 길면 GIF 용량이 매우 커진다

# 창 없는 앱(pythonw)에서 ffmpeg를 부를 때 검은 콘솔 창이 깜빡이지 않게 한다.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class GifError(Exception):
    """사용자에게 그대로 보여줄 수 있는 오류."""


def parse_time(text: str) -> float:
    """'83', '83.5', '1:23', '01:02:03.5' 형식을 초 단위로 바꾼다."""
    parts = text.strip().split(":")
    if not 1 <= len(parts) <= 3:
        raise ValueError(f"시간 형식이 잘못됐습니다: {text}")
    try:
        numbers = [float(p) for p in parts]
    except ValueError:
        raise ValueError(f"시간 형식이 잘못됐습니다: {text}") from None
    if any(n < 0 for n in numbers):
        raise ValueError(f"시간은 음수일 수 없습니다: {text}")
    seconds = 0.0
    for n in numbers:
        seconds = seconds * 60 + n
    return seconds


def format_time(seconds: float) -> str:
    """파일 이름용: 83.5 -> '1m23.5s'"""
    minutes, sec = divmod(seconds, 60)
    return f"{int(minutes)}m{sec:g}s"


def safe_filename(name: str, limit: int = 50) -> str:
    name = re.sub(r'[\\/:*?"<>|\r\n]', "_", name).strip()
    return name[:limit] or "clip"


def is_local_file(source: str) -> bool:
    return Path(source.strip().strip('"')).is_file()


def get_youtube_stream(url: str, max_height: int) -> tuple[str, float | None, str, dict]:
    """(제목, 길이, 스트림 주소, 요청 헤더)를 가져온다. 영상은 받지 않는다."""
    # 오디오는 GIF에 필요 없으므로 영상 전용 스트림(bv)을 우선 고른다.
    # protocol^=http : 구간 탐색(seek)이 가능한 일반 파일 형태의 스트림만 고른다.
    fmt = (
        f"bv*[height<={max_height}][protocol^=http]"
        f"/b[height<={max_height}][protocol^=http]"
        "/bv*[protocol^=http]/b"
    )
    opts = {"quiet": True, "no_warnings": True, "noplaylist": True, "format": fmt}
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except yt_dlp.utils.DownloadError as e:
        raise GifError(f"영상 정보를 가져오지 못했습니다.\n{e}") from None

    chosen = info["requested_formats"][0] if info.get("requested_formats") else info
    return (info.get("title") or "clip", info.get("duration"),
            chosen["url"], chosen.get("http_headers", {}))


def get_file_duration(path: Path) -> float | None:
    """ffmpeg 출력의 'Duration: 00:01:02.34'를 읽어 길이(초)를 알아낸다."""
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    result = subprocess.run([ffmpeg, "-hide_banner", "-i", str(path)],
                            capture_output=True, text=True, encoding="utf-8",
                            errors="replace", creationflags=NO_WINDOW)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", result.stderr)
    if not m:
        return None
    h, mnt, s = m.groups()
    return int(h) * 3600 + int(mnt) * 60 + float(s)


def make_gif(input_src: str, headers: dict, start: float, duration: float,
             fps: int, width: int, out_path: Path,
             progress: Callable[[float], None] | None = None) -> None:
    """progress가 있으면 0.0~1.0 진행률을 수시로 알려준다."""
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()

    # 팔레트를 영상에 맞게 새로 만들어(palettegen) 적용(paletteuse)하면 GIF 화질이 크게 좋아진다.
    vf = (
        # min(...,iw): 원본보다 크게 늘리지 않는다 (늘리면 화질 이득 없이 용량만 커짐)
        f"fps={fps},scale='min({width},iw)':-1:flags=lanczos,"
        "split[a][b];[a]palettegen=stats_mode=diff[p];"
        "[b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle"
    )

    # -progress pipe:1 : 진행 상황(out_time_us=...)을 표준 출력으로 내보낸다.
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostats", "-progress", "pipe:1", "-y"]
    if headers:
        cmd += ["-headers", "".join(f"{k}: {v}\r\n" for k, v in headers.items())]
    cmd += [
        "-ss", f"{start:.3f}",      # -i 앞에 두면 해당 위치로 바로 건너뛴다 (빠름)
        "-t", f"{duration:.3f}",
        "-i", input_src,
        "-vf", vf,
        "-loop", "0",               # 0 = 무한 반복
        str(out_path),
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", errors="replace",
                            creationflags=NO_WINDOW)
    errors: list[str] = []
    reader = threading.Thread(target=lambda: errors.extend(proc.stderr), daemon=True)
    reader.start()
    for line in proc.stdout:
        key, _, value = line.strip().partition("=")
        if progress and key == "out_time_us" and value.isdigit():
            progress(min(int(value) / 1_000_000 / duration, 1.0))
    proc.wait()
    reader.join()
    if proc.returncode != 0:
        raise GifError("GIF 변환에 실패했습니다.\n" + "".join(errors).strip())
    if progress:
        progress(1.0)


def create_gif(source: str, start: float = 0.0, end: float | None = None,
               duration: float | None = None, fps: int = DEFAULT_FPS,
               width: int = DEFAULT_WIDTH, max_height: int = DEFAULT_MAX_HEIGHT,
               output: Path | None = None, output_dir: Path = OUTPUT_DIR,
               log: Callable[[str], None] = print,
               progress: Callable[[float], None] | None = None) -> Path:
    """source(유튜브 주소 또는 동영상 파일 경로)의 구간을 GIF로 만들고 저장 경로를 돌려준다.

    end와 duration 중 하나만 주거나 둘 다 생략한다 (생략하면 DEFAULT_DURATION초).
    실패하면 GifError를 일으킨다.
    """
    source = source.strip().strip('"')
    if not source:
        raise GifError("유튜브 주소나 동영상 파일을 입력하세요.")

    if end is not None:
        duration = end - start
    elif duration is None:
        duration = DEFAULT_DURATION
    if duration <= 0:
        raise GifError("끝 시간이 시작 시간보다 뒤여야 합니다.")
    if duration > LONG_GIF_WARNING:
        log(f"주의: {duration:g}초짜리 GIF는 용량이 매우 클 수 있습니다.")

    if is_local_file(source):
        path = Path(source)
        log("동영상 파일을 확인하는 중...")
        title, video_len, input_src, headers = path.stem, get_file_duration(path), str(path), {}
    else:
        if not re.match(r"https?://", source):
            raise GifError(f"파일을 찾을 수 없고, 인터넷 주소도 아닙니다:\n{source}")
        log("영상 정보를 가져오는 중...")
        title, video_len, input_src, headers = get_youtube_stream(source, max_height)

    if video_len and start >= video_len:
        raise GifError(f"시작 시간이 영상 길이({format_time(video_len)})보다 깁니다.")

    out_path = Path(output) if output else Path(output_dir) / (
        f"{safe_filename(title)}_{format_time(start)}-{format_time(start + duration)}.gif"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)

    log(f"제목: {title}")
    log(f"구간: {format_time(start)} ~ {format_time(start + duration)} ({duration:g}초)")
    log("GIF 만드는 중...")
    make_gif(input_src, headers, start, duration, fps, width, out_path, progress)

    size_mb = out_path.stat().st_size / 1024 / 1024
    log(f"완료: {out_path} ({size_mb:.1f} MB)")
    return out_path


def _time_arg(text: str) -> float:
    try:
        return parse_time(text)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from None


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="유튜브 영상이나 동영상 파일의 특정 구간을 GIF로 만듭니다.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    p.add_argument("source", help="유튜브 영상 주소 또는 동영상 파일 경로")
    p.add_argument("-s", "--start", type=_time_arg, default=0.0,
                   help="시작 시간 (예: 83, 1:23, 0:01:23.5)")
    length = p.add_mutually_exclusive_group()
    length.add_argument("-e", "--end", type=_time_arg, help="끝 시간 (예: 1:30)")
    length.add_argument("-d", "--duration", type=float,
                        help=f"길이(초). --end와 같이 쓸 수 없음. 둘 다 없으면 {DEFAULT_DURATION:g}초")
    p.add_argument("--fps", type=int, default=DEFAULT_FPS, help="초당 프레임 수 (높을수록 부드럽고 용량 큼)")
    p.add_argument("--width", type=int, default=DEFAULT_WIDTH, help="GIF 가로 크기(px). 세로는 비율 유지")
    p.add_argument("--max-height", type=int, default=DEFAULT_MAX_HEIGHT,
                   help="유튜브에서 받아올 원본 영상의 최대 세로 해상도")
    p.add_argument("-o", "--output", type=Path, help="저장할 파일 경로 (기본: output/영상제목_시작-끝.gif)")
    return p


def main() -> int:
    args = build_parser().parse_args()
    try:
        create_gif(args.source, args.start, args.end, args.duration,
                   args.fps, args.width, args.max_height, args.output)
    except GifError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
