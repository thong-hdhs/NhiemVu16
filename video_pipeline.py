from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

from football_news_bot import (
    EditedBulletin,
    EditedStory,
    NewsItem,
    get_youtube_service,
    parse_editor_response,
    upload_to_youtube,
)
from article_source import fetch_article_links


ROOT = Path(__file__).resolve().parent
REMOTION_ROOT = ROOT / "remotion"
FPS = 30


def edit_with_gemini(items: list[NewsItem], model: str) -> EditedBulletin:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Chưa đặt biến môi trường GEMINI_API_KEY.")
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model,
        contents=[
            "Biên tập bản tin bóng đá bằng tiếng Việt từ toàn văn 5 bài báo sau. "
            "Chỉ dùng dữ kiện có trong nội dung bài, không bịa hoặc suy đoán. "
            "Giữ nguyên tên riêng, tỷ số, mốc thời gian; viết ngắn, trung lập, tự nhiên khi đọc thành tiếng. "
            "Trả đúng JSON có title, intro, stories (đúng 5 phần tử, mỗi phần tử có headline và narration), outro.\n\n"
            + json.dumps(
                [
                    {
                        "title": item.title,
                        "article_content": item.summary,
                        "source": item.source,
                        "url": item.link,
                        "published": item.published.isoformat(),
                    }
                    for item in items
                ],
                ensure_ascii=False,
            )
        ],
        config=types.GenerateContentConfig(response_mime_type="application/json"),
    )
    if not response.text:
        raise RuntimeError("Gemini trả về nội dung rỗng.")
    return parse_editor_response(response.text, items)


def captions_from_alignment(alignment: dict, max_chars: int = 42) -> list[dict]:
    characters = alignment.get("characters", [])
    starts = alignment.get("character_start_times_seconds", [])
    ends = alignment.get("character_end_times_seconds", [])
    if not characters or len(characters) != len(starts) or len(starts) != len(ends):
        raise ValueError("ElevenLabs alignment không có các mảng ký tự/thời gian hợp lệ.")

    text = "".join(characters)
    words = []
    for match in re.finditer(r"\S+", text):
        first, last = match.start(), match.end() - 1
        words.append({"text": match.group(), "start": starts[first], "end": ends[last]})

    captions: list[dict] = []
    pending: list[dict] = []
    pending_chars = 0
    for word in words:
        if pending and pending_chars + len(word["text"]) + 1 > max_chars:
            captions.append(_caption(pending))
            pending = []
            pending_chars = 0
        pending.append(word)
        pending_chars += len(word["text"]) + (1 if len(pending) > 1 else 0)
        if word["text"].endswith((".", "?", "!", ":")):
            captions.append(_caption(pending))
            pending = []
            pending_chars = 0
    if pending:
        captions.append(_caption(pending))
    return captions


def _caption(words: list[dict]) -> dict:
    return {
        "text": " ".join(word["text"] for word in words),
        "start": float(words[0]["start"]),
        "end": float(words[-1]["end"]),
    }


def scene_frames(duration_seconds: float, fps: int = FPS) -> int:
    if duration_seconds <= 0:
        raise ValueError("Audio phải có thời lượng dương.")
    return max(1, int(duration_seconds * fps + 0.999999))


def _request_elevenlabs(text: str, voice_id: str, api_key: str, model_id: str) -> dict:
    query = urllib.parse.urlencode({"output_format": "mp3_44100_128"})
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/with-timestamps?{query}"
    payload = json.dumps(
        {
            "text": text,
            "model_id": model_id,
            "voice_settings": {
                "stability": 0.55,
                "similarity_boost": 0.8,
                "style": 0.25,
                "use_speaker_boost": True,
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=payload,
        headers={"xi-api-key": api_key, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"ElevenLabs API lỗi {error.code}: {detail}") from error


def _write_markdown(bulletin: EditedBulletin, path: Path) -> None:
    lines = [f"# {bulletin.title}", "", bulletin.intro, ""]
    for index, story in enumerate(bulletin.stories, start=1):
        lines.extend(
            [
                f"## Tin {index}: {story.headline}",
                "",
                story.narration,
                "",
                f"Nguồn: {story.source_item.source} - {story.source_item.link}",
                "",
            ]
        )
    lines.extend([bulletin.outro, ""])
    path.write_text("\n".join(lines), encoding="utf-8")


def create_video_job(
    bulletin: EditedBulletin,
    job_id: str,
    voice_id: str,
    api_key: str,
    output_dir: Path,
    model_id: str = "eleven_multilingual_v2",
) -> tuple[Path, Path]:
    job_dir = REMOTION_ROOT / "public" / "jobs" / job_id
    audio_dir = job_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    script_path = output_dir / f"{job_id}.md"
    _write_markdown(bulletin, script_path)

    voice_segments: list[tuple[str, str, str, NewsItem | None]] = [
        ("MỞ ĐẦU", bulletin.title, bulletin.intro, None)
    ]
    voice_segments.extend(
        (story.headline, story.headline, story.narration, story.source_item)
        for story in bulletin.stories
    )
    voice_segments.append(("HẸN GẶP LẠI", bulletin.title, bulletin.outro, None))

    scenes = []
    cursor = 0
    for index, (label, headline, narration, source) in enumerate(voice_segments):
        result = _request_elevenlabs(narration, voice_id, api_key, model_id)
        audio_base64 = result.get("audio_base64")
        alignment = result.get("normalized_alignment") or result.get("alignment")
        if not audio_base64 or not alignment:
            raise RuntimeError("ElevenLabs không trả về audio hoặc alignment.")

        audio_name = f"segment-{index:02d}.mp3"
        audio_path = audio_dir / audio_name
        audio_path.write_bytes(base64.b64decode(audio_base64))
        captions = captions_from_alignment(alignment)
        aligned_duration = max((caption["end"] for caption in captions), default=0.0)
        duration = max(aligned_duration, _audio_duration(audio_path))
        frames = scene_frames(duration)
        scenes.append(
            {
                "label": label,
                "headline": headline,
                "narration": narration,
                "source": source.source if source else "",
                "source_url": source.link if source else "",
                "audio_file": f"jobs/{job_id}/audio/{audio_name}",
                "duration_seconds": duration,
                "duration_frames": frames,
                "from_frame": cursor,
                "captions": captions,
            }
        )
        cursor += frames

    manifest_path = job_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {"job_id": job_id, "title": bulletin.title, "fps": FPS, "duration_in_frames": cursor, "scenes": scenes},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return manifest_path, script_path


def _audio_duration(audio_path: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return float(result.stdout.strip())


def render_remotion(manifest_path: Path, output_path: Path) -> None:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not REMOTION_ROOT.joinpath("package.json").exists():
        raise RuntimeError(f"Không tìm thấy Remotion project tại {REMOTION_ROOT}.")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    props_path = manifest_path.parent / "render-props.json"
    props_path.write_text(
        json.dumps(
            {
                "jobId": manifest["job_id"],
                "durationInFrames": manifest["duration_in_frames"],
                "scenes": manifest["scenes"],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    command = [
        "npm",
        "exec",
        "--",
        "remotion",
        "render",
        "src/index.ts",
        "FootballNews",
        str(output_path.resolve()),
        f"--props={props_path.resolve()}",
    ]
    if os.name == "nt":
        windows_command = subprocess.list2cmdline(command)
        command = [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/s", "/c", windows_command]
    subprocess.run(command, cwd=REMOTION_ROOT, check=True)


def validate_runtime(skip_render: bool) -> None:
    if not shutil.which("ffprobe"):
        raise RuntimeError("Cần cài FFmpeg/FFprobe và thêm ffprobe vào PATH để đọc thời lượng audio.")
    if not skip_render:
        if not shutil.which("npm"):
            raise RuntimeError("Cần cài Node.js/npm để render video bằng Remotion.")
        if not (REMOTION_ROOT / "node_modules").is_dir():
            raise RuntimeError(f"Chưa cài Remotion. Chạy `npm install` trong {REMOTION_ROOT}.")


def main() -> None:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser(description="5 links JSON → Gemini → ElevenLabs → Remotion.")
    parser.add_argument("--links-config", type=Path, default=ROOT / "news_links.json")
    parser.add_argument("--output", type=Path, default=ROOT / "output")
    parser.add_argument("--model", default=os.environ.get("GEMINI_MODEL", "gemini-3.8-flash"))
    parser.add_argument("--voice-id", default=os.environ.get("ELEVENLABS_VOICE_ID"))
    parser.add_argument("--tts-model", default=os.environ.get("ELEVENLABS_MODEL", "eleven_multilingual_v2"))
    parser.add_argument("--skip-render", action="store_true", help="Chỉ tạo script/audio/manifest, không render MP4.")
    parser.add_argument("--no-upload", action="store_true", help="Chỉ tạo MP4, không tải lên YouTube.")
    parser.add_argument("--upload", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--privacy", choices=("private", "unlisted", "public"), default="public")
    parser.add_argument("--client-secrets", type=Path, default=ROOT / "client_secret.json")
    args = parser.parse_args()

    validate_runtime(args.skip_render)
    links_config = json.loads(args.links_config.read_text(encoding="utf-8"))
    article_links = links_config.get("article_links")
    if not isinstance(article_links, list):
        raise RuntimeError("news_links.json phải chứa một mảng `article_links`.")
    if not os.environ.get("GEMINI_API_KEY"):
        raise RuntimeError("Chưa đặt biến môi trường GEMINI_API_KEY.")
    elevenlabs_key = os.environ.get("ELEVENLABS_API_KEY")
    if not args.voice_id or not elevenlabs_key:
        raise RuntimeError("Cần đặt ELEVENLABS_API_KEY và ELEVENLABS_VOICE_ID.")

    items = fetch_article_links(article_links)
    should_upload = not args.no_upload and not args.skip_render
    youtube_service = get_youtube_service(args.client_secrets) if should_upload else None
    bulletin = edit_with_gemini(items, args.model)
    job_id = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
    manifest_path, script_path = create_video_job(
        bulletin,
        job_id,
        args.voice_id,
        elevenlabs_key,
        args.output,
        args.tts_model,
    )
    video_path = args.output / f"ban-tin-bong-da-{job_id}.mp4"
    if not args.skip_render:
        render_remotion(manifest_path, video_path)
    print(f"Kịch bản: {script_path}\nManifest: {manifest_path}")
    if not args.skip_render:
        print(f"Video: {video_path}")
    if should_upload:
        video_id = upload_to_youtube(video_path, items, args.privacy, args.client_secrets, youtube_service)
        print(f"YouTube: https://www.youtube.com/watch?v={video_id} ({args.privacy})")


if __name__ == "__main__":
    main()