from __future__ import annotations

import argparse
import asyncio
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parent
DEFAULT_FEEDS = ROOT / "feeds.json"
DEFAULT_OUTPUT = ROOT / "output"
VOICE = "vi-VN-HoaiMyNeural"
WIDTH = 1280
HEIGHT = 720


@dataclass(frozen=True)
class NewsItem:
    title: str
    link: str
    summary: str
    source: str
    published: datetime


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def clean_text(value: str) -> str:
    parser = _TextExtractor()
    parser.feed(value)
    return re.sub(r"\s+", " ", html.unescape(" ".join(parser.parts))).strip()


def _child_text(element: ET.Element, *names: str) -> str:
    for child in element.iter():
        local_name = child.tag.rsplit("}", 1)[-1].lower()
        if local_name in names and child is not element:
            value = "".join(child.itertext()).strip()
            if value:
                return value
    return ""


def _entry_link(element: ET.Element) -> str:
    for child in element:
        if child.tag.rsplit("}", 1)[-1].lower() != "link":
            continue
        link = child.attrib.get("href") or (child.text or "").strip()
        if link:
            return link
    return ""


def _parse_date(value: str) -> datetime:
    if value:
        try:
            parsed = parsedate_to_datetime(value)
            return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed
        except (TypeError, ValueError, OverflowError):
            try:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
                return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed
            except ValueError:
                pass
    return datetime.min.replace(tzinfo=timezone.utc)


def parse_feed(xml_content: bytes, feed_url: str) -> list[NewsItem]:
    root = ET.fromstring(xml_content)
    feed_title = _child_text(root, "title") or urlparse(feed_url).netloc
    items: list[NewsItem] = []
    for entry in root.iter():
        if entry.tag.rsplit("}", 1)[-1].lower() not in {"item", "entry"}:
            continue
        title = clean_text(_child_text(entry, "title"))
        link = _entry_link(entry)
        summary = clean_text(_child_text(entry, "description", "summary", "encoded", "content"))
        date_text = _child_text(entry, "pubdate", "published", "updated", "date")
        if title and link:
            items.append(NewsItem(title, link, summary, feed_title, _parse_date(date_text)))
    return items


def select_top_news(items: list[NewsItem], limit: int = 5) -> list[NewsItem]:
    unique: dict[str, NewsItem] = {}
    for item in items:
        key = re.sub(r"\W+", " ", item.title.casefold()).strip()
        if key and key not in unique:
            unique[key] = item
    return sorted(unique.values(), key=lambda item: item.published, reverse=True)[:limit]


def fetch_news(feed_urls: list[str]) -> list[NewsItem]:
    items: list[NewsItem] = []
    for feed_url in feed_urls:
        request = urllib.request.Request(
            feed_url,
            headers={"User-Agent": "FootballNewsRoundup/1.0 (RSS reader)"},
        )
        with urllib.request.urlopen(request, timeout=25) as response:
            items.extend(parse_feed(response.read(), feed_url))
    selected = select_top_news(items)
    if len(selected) < 5:
        raise RuntimeError(f"Chỉ tìm được {len(selected)} tin hợp lệ; cần ít nhất 5 tin. Hãy thêm RSS vào feeds.json.")
    return selected


@dataclass(frozen=True)
class EditedStory:
    source_item: NewsItem
    headline: str
    narration: str


@dataclass(frozen=True)
class EditedBulletin:
    title: str
    intro: str
    stories: list[EditedStory]
    outro: str


def build_editor_request(items: list[NewsItem]) -> str:
    source_data = [
        {
            "title": item.title,
            "summary": item.summary,
            "source": item.source,
            "url": item.link,
            "published": item.published.isoformat(),
        }
        for item in items
    ]
    return json.dumps(
        {
            "task": "Biên tập bản tin bóng đá tiếng Việt từ đúng 5 tin dưới đây.",
            "rules": [
                "Chỉ sử dụng dữ kiện trong tiêu đề và tóm tắt RSS; không tự tra cứu hoặc bịa thêm thông tin.",
                "Viết lại tự nhiên để đọc thành tiếng, ngắn gọn, trung lập; giữ nguyên tên riêng, tỷ số và mốc thời gian.",
                "Nếu dữ kiện chưa đủ chắc chắn, diễn đạt có dẫn nguồn hoặc bỏ chi tiết đó.",
                "Không sao chép nguyên văn dài; mỗi tin chỉ cần một đoạn lời dẫn ngắn.",
                "Trả về JSON gồm title, intro, stories (đúng 5 phần tử, mỗi phần tử có headline và narration), outro.",
            ],
            "stories": source_data,
        },
        ensure_ascii=False,
    )


def parse_editor_response(content: str, items: list[NewsItem]) -> EditedBulletin:
    data = json.loads(content)
    story_data = data.get("stories")
    if not isinstance(story_data, list) or len(story_data) != 5 or len(items) != 5:
        raise ValueError("ChatGPT phải trả về đúng 5 tin đã biên tập.")
    stories: list[EditedStory] = []
    for source_item, edited in zip(items, story_data):
        headline = str(edited.get("headline", "")).strip()
        narration = str(edited.get("narration", "")).strip()
        if not headline or not narration:
            raise ValueError("Mỗi tin cần có headline và narration không rỗng.")
        stories.append(EditedStory(source_item, headline, narration))
    title = str(data.get("title", "Bản tin bóng đá: 5 tin đáng chú ý")).strip()
    intro = str(data.get("intro", "")).strip()
    outro = str(data.get("outro", "")).strip()
    if not title or not intro or not outro:
        raise ValueError("Kết quả biên tập cần có title, intro và outro.")
    return EditedBulletin(title, intro, stories, outro)


def edit_with_chatgpt(items: list[NewsItem], model: str) -> EditedBulletin:
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("Chưa đặt biến môi trường OPENAI_API_KEY.")
    from openai import OpenAI

    client = OpenAI(api_key=api_key)
    response = client.chat.completions.create(
        model=model,
        response_format={"type": "json_object"},
        messages=[
            {
                "role": "system",
                "content": "Bạn là biên tập viên bản tin thể thao tiếng Việt. Tuân thủ chính xác các quy tắc và chỉ dùng dữ kiện đầu vào.",
            },
            {"role": "user", "content": build_editor_request(items)},
        ],
    )
    content = response.choices[0].message.content
    if not content:
        raise RuntimeError("ChatGPT trả về nội dung rỗng.")
    return parse_editor_response(content, items)


def build_video_prompt(bulletin: EditedBulletin) -> str:
    story_sections = []
    for index, story in enumerate(bulletin.stories, start=1):
        story_sections.append(
            f"TIN {index}: {story.headline}\n"
            f"LỜI DẪN ĐỌC NGUYÊN VĂN: {story.narration}\n"
            f"NGUỒN THAM KHẢO: {story.source_item.source} - {story.source_item.link}"
        )
    stories_text = "\n\n".join(story_sections)
    return (
        "Tạo một video bản tin bóng đá tổng hợp gồm đúng 5 tin, sẵn sàng đăng YouTube.\n\n"
        "YÊU CẦU VIDEO\n"
        "- Khung hình ngang 16:9, Full HD 1920x1080, phong cách bản tin thể thao hiện đại, nhịp dựng rõ ràng.\n"
        "- Có thuyết minh tiếng Việt tự nhiên, phát âm rõ tên riêng và tỷ số, tốc độ vừa; không thay đổi lời dẫn bên dưới.\n"
        "- Hiển thị phụ đề tiếng Việt đồng bộ chính xác với lời đọc, giữ đúng dấu và không che nội dung chính.\n"
        "- Mở đầu bằng tiêu đề, lần lượt có phân đoạn cho 5 tin, kết thúc bằng lời chào ngắn.\n"
        "- Dùng hình minh họa bóng đá tự tạo hoặc có quyền sử dụng; không dùng lại cảnh truyền hình trận đấu, logo đội/giải đấu không được cấp phép, hay hình ảnh giả mạo sự kiện có thật.\n"
        "- Nhạc nền không lời, nhỏ hơn giọng đọc và có quyền sử dụng. Không tự thêm dữ kiện, tỷ số, trích dẫn hoặc lời bình ngoài kịch bản.\n"
        "- Ghi nguồn tham khảo ngắn trên màn hình phù hợp từng tin; đưa đầy đủ các URL nguồn vào phần mô tả video.\n"
        "- Xuất thành một tệp MP4 có cả hình và tiếng Việt; không chỉ trả về storyboard hoặc video câm.\n\n"
        f"TIÊU ĐỀ: {bulletin.title}\n"
        f"MỞ ĐẦU ĐỌC NGUYÊN VĂN: {bulletin.intro}\n\n"
        f"{stories_text}\n\n"
        f"KẾT THÚC ĐỌC NGUYÊN VĂN: {bulletin.outro}\n"
    )


def save_editorial_outputs(bulletin: EditedBulletin, output_dir: Path) -> tuple[Path, Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M")
    markdown_path = output_dir / f"ban-tin-bong-da-{timestamp}.md"
    prompt_path = output_dir / f"prompt-tao-video-{timestamp}.txt"
    json_path = output_dir / f"ban-tin-bong-da-{timestamp}.json"

    lines = [f"# {bulletin.title}", "", bulletin.intro, ""]
    for index, story in enumerate(bulletin.stories, start=1):
        lines.extend([
            f"## Tin {index}: {story.headline}",
            "",
            story.narration,
            "",
            f"Nguồn: {story.source_item.source} - {story.source_item.link}",
            "",
        ])
    lines.extend([bulletin.outro, ""])
    markdown_path.write_text("\n".join(lines), encoding="utf-8")
    prompt_path.write_text(build_video_prompt(bulletin), encoding="utf-8")
    json_path.write_text(
        json.dumps(
            {
                "title": bulletin.title,
                "intro": bulletin.intro,
                "stories": [
                    {
                        "headline": story.headline,
                        "narration": story.narration,
                        "source": story.source_item.source,
                        "url": story.source_item.link,
                    }
                    for story in bulletin.stories
                ],
                "outro": bulletin.outro,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return markdown_path, prompt_path, json_path


def narration_for(item: NewsItem) -> str:
    summary = item.summary or "Xem chi tiết tại đường dẫn nguồn được đính kèm trong phần mô tả."
    if len(summary) > 420:
        summary = summary[:417].rsplit(" ", 1)[0] + "..."
    return f"{item.title}. {summary}"


def write_script(items: list[NewsItem], output_path: Path) -> str:
    date_label = datetime.now().astimezone().strftime("%d/%m/%Y")
    lines = [f"# Bản tin bóng đá ngày {date_label}", "", "Điểm nhanh 5 tin bóng đá đáng chú ý.", ""]
    for index, item in enumerate(items, start=1):
        lines.extend([f"## Tin {index}: {item.title}", "", narration_for(item), "", f"Nguồn: {item.source} - {item.link}", ""])
    output_path.write_text("\n".join(lines), encoding="utf-8")
    return " ".join(["Chào mừng bạn đến với bản tin bóng đá. Sau đây là 5 tin đáng chú ý.", *[narration_for(item) for item in items], "Cảm ơn bạn đã theo dõi. Hẹn gặp lại trong bản tin tiếp theo."])


def _font(size: int):
    from PIL import ImageFont

    candidates = [
        Path("C:/Windows/Fonts/arial.ttf"),
        Path("C:/Windows/Fonts/segoeui.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return ImageFont.truetype(str(candidate), size=size)
    return ImageFont.load_default()


def _wrap(draw, text: str, font, max_width: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if current and draw.textlength(candidate, font=font) > max_width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def make_slide(path: Path, item: NewsItem | None, index: int = 0) -> None:
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (WIDTH, HEIGHT), "#102c26")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 18, HEIGHT), fill="#e9b949")
    draw.text((88, 62), "SÂN CỎ  |  BẢN TIN BÓNG ĐÁ", font=_font(27), fill="#e9b949")
    draw.line((88, 112, WIDTH - 88, 112), fill="#41645b", width=2)
    if item is None:
        draw.text((88, 204), "5 TIN NÓNG", font=_font(34), fill="#b7d9c7")
        title = "Điểm nhanh bóng đá hôm nay"
        summary = "Tin tức được tổng hợp từ các nguồn RSS, kèm liên kết tham khảo trong mô tả video."
        source = ""
    else:
        draw.text((88, 178), f"TIN {index:02d} / 05", font=_font(29), fill="#b7d9c7")
        title = item.title
        summary = item.summary or "Mở liên kết nguồn để xem đầy đủ thông tin."
        source = urlparse(item.link).netloc
    y = 245
    for line in _wrap(draw, title, _font(52), WIDTH - 176)[:4]:
        draw.text((88, y), line, font=_font(52), fill="#ffffff")
        y += 68
    y += 22
    for line in _wrap(draw, summary, _font(30), WIDTH - 176)[:4]:
        draw.text((88, y), line, font=_font(30), fill="#d7e3dc")
        y += 43
    if source:
        draw.text((88, HEIGHT - 72), f"Nguồn: {source}", font=_font(22), fill="#b7d9c7")
    image.save(path)


async def _synthesize(text: str, path: Path, voice: str) -> None:
    import edge_tts

    await edge_tts.Communicate(text, voice=voice).save(str(path))


def _run(command: list[str], cwd: Path | None = None) -> str:
    result = subprocess.run(command, cwd=cwd, check=True, capture_output=True, text=True)
    return result.stdout.strip()


def _duration(audio_path: Path) -> float:
    value = _run([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(audio_path),
    ])
    return float(value)


def _srt_time(seconds: float) -> str:
    milliseconds = round(seconds * 1000)
    hours, milliseconds = divmod(milliseconds, 3_600_000)
    minutes, milliseconds = divmod(milliseconds, 60_000)
    whole_seconds, milliseconds = divmod(milliseconds, 1000)
    return f"{hours:02}:{minutes:02}:{whole_seconds:02},{milliseconds:03}"


def create_media(items: list[NewsItem], output_dir: Path, voice: str) -> tuple[Path, Path, Path]:
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise RuntimeError("Cần cài FFmpeg và FFprobe, đồng thời thêm chúng vào PATH.")
    output_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now().astimezone().strftime("%Y%m%d-%H%M")
    script_path = output_dir / f"ban-tin-bong-da-{now}.md"
    write_script(items, script_path)
    segments = ["Chào mừng bạn đến với bản tin bóng đá. Sau đây là 5 tin đáng chú ý."]
    segments.extend(narration_for(item) for item in items)
    segments.append("Cảm ơn bạn đã theo dõi. Hẹn gặp lại trong bản tin tiếp theo.")
    video_path = output_dir / f"ban-tin-bong-da-{now}.mp4"
    podcast_path = output_dir / f"ban-tin-bong-da-{now}.mp3"
    subtitles_path = output_dir / f"ban-tin-bong-da-{now}.srt"

    with tempfile.TemporaryDirectory(prefix="football-news-") as temporary:
        work = Path(temporary)
        durations: list[float] = []
        audio_files: list[Path] = []
        clip_files: list[Path] = []
        for index in range(len(segments)):
            audio = work / f"audio-{index:02}.mp3"
            slide = work / f"slide-{index:02}.png"
            clip = work / f"clip-{index:02}.mp4"
            asyncio.run(_synthesize(segments[index], audio, voice))
            if index == 0 or index == len(segments) - 1:
                make_slide(slide, None)
            else:
                make_slide(slide, items[index - 1], index)
            duration = _duration(audio)
            _run([
                "ffmpeg", "-y", "-loop", "1", "-framerate", "25", "-i", str(slide),
                "-i", str(audio), "-c:v", "libx264", "-tune", "stillimage",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-shortest",
                "-movflags", "+faststart", str(clip),
            ])
            audio_files.append(audio)
            clip_files.append(clip)
            durations.append(duration)

        video_manifest = work / "video-list.txt"
        video_manifest.write_text("".join(f"file '{clip.name}'\n" for clip in clip_files), encoding="utf-8")
        _run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", video_manifest.name, "-c", "copy", str(video_path)], cwd=work)

        audio_manifest = work / "audio-list.txt"
        audio_manifest.write_text("".join(f"file '{audio.name}'\n" for audio in audio_files), encoding="utf-8")
        _run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", audio_manifest.name, "-c", "copy", str(podcast_path)], cwd=work)

        elapsed = 0.0
        subtitle_entries = []
        for index, (segment, duration) in enumerate(zip(segments, durations), start=1):
            subtitle_entries.append(f"{index}\n{_srt_time(elapsed)} --> {_srt_time(elapsed + duration)}\n{segment}\n")
            elapsed += duration
        subtitles_path.write_text("\n".join(subtitle_entries), encoding="utf-8")

    return video_path, podcast_path, script_path


def get_youtube_service(client_secrets: Path):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    scopes = [
        "https://www.googleapis.com/auth/youtube.upload",
        "https://www.googleapis.com/auth/youtube.readonly",
    ]
    token_path = ROOT / "youtube-token.json"
    credentials = Credentials.from_authorized_user_file(str(token_path), scopes) if token_path.exists() else None
    if credentials and credentials.expired and credentials.refresh_token:
        credentials.refresh(Request())
    has_required_scopes = credentials and set(scopes).issubset(set(credentials.scopes or []))
    if not credentials or not credentials.valid or not has_required_scopes:
        if not client_secrets.is_file():
            raise FileNotFoundError(
                f"Thiếu {client_secrets}. Tạo OAuth Desktop Client, bật YouTube Data API v3 và đặt file này trước khi chạy."
            )
        flow = InstalledAppFlow.from_client_secrets_file(str(client_secrets), scopes)
        credentials = flow.run_local_server(port=0)
        token_path.write_text(credentials.to_json(), encoding="utf-8")

    service = build("youtube", "v3", credentials=credentials)
    channels = service.channels().list(part="snippet", mine=True).execute().get("items", [])
    if not channels:
        raise RuntimeError(
            "Tài khoản Google đã xác thực chưa có YouTube channel. Tạo channel trong YouTube rồi chạy lại."
        )
    channel = channels[0]["snippet"]["title"]
    print(f"Kênh YouTube đích: {channel}")
    return service


def upload_to_youtube(
    video_path: Path,
    items: list[NewsItem],
    privacy: str,
    client_secrets: Path,
    service=None,
) -> str:
    from googleapiclient.http import MediaFileUpload

    service = service or get_youtube_service(client_secrets)
    source_lines = "\n".join(f"- {item.title}: {item.link}" for item in items)
    description = f"Bản tin bóng đá tổng hợp 5 tin, biên tập từ nội dung các bài viết nguồn.\n\nNguồn tham khảo:\n{source_lines}"
    request = service.videos().insert(
        part="snippet,status",
        body={
            "snippet": {
                "title": f"Bản tin bóng đá: 5 tin đáng chú ý {datetime.now().strftime('%d/%m/%Y')}",
                "description": description[:5000],
                "categoryId": "17",
                "tags": ["bóng đá", "tin bóng đá", "bản tin thể thao"],
            },
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False},
        },
        media_body=MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True),
    )
    response = request.execute()
    return response["id"]


def main() -> None:
    from video_pipeline import main as run_video_pipeline

    run_video_pipeline()


if __name__ == "__main__":
    main()