import json
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from football_news_bot import (
    EditedBulletin,
    EditedStory,
    NewsItem,
    build_video_prompt,
    clean_text,
    parse_editor_response,
    parse_feed,
    select_top_news,
)
from video_pipeline import REMOTION_ROOT, captions_from_alignment, render_remotion, scene_frames
from article_source import extract_article_content, validate_article_links


class FootballNewsBotTests(unittest.TestCase):
    def test_parse_rss_and_strip_html(self):
        xml = b"""<?xml version='1.0'?>
        <rss><channel><title>Nguon bong da</title><item>
        <title>Tran dau &amp; ket qua</title><link>https://example.com/news</link>
        <description><![CDATA[<p>Tin <b>moi</b> nhat</p>]]></description>
        <pubDate>Wed, 30 Sep 2026 08:00:00 GMT</pubDate>
        </item></channel></rss>"""
        items = parse_feed(xml, "https://example.com/rss")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].title, "Tran dau & ket qua")
        self.assertEqual(items[0].summary, "Tin moi nhat")
        self.assertEqual(items[0].source, "Nguon bong da")

    def test_parse_atom_link_and_date(self):
        xml = b"""<feed xmlns='http://www.w3.org/2005/Atom'><title>Atom</title>
        <entry><title>Football update</title><link href='https://example.com/a'/>
        <summary>Match news</summary><updated>2026-09-30T08:00:00Z</updated></entry></feed>"""
        items = parse_feed(xml, "https://example.com/atom")
        self.assertEqual(items[0].link, "https://example.com/a")
        self.assertEqual(items[0].published, datetime(2026, 9, 30, 8, tzinfo=timezone.utc))

    def test_select_five_newest_and_deduplicate(self):
        items = [
            NewsItem(f"Story {index}", f"https://example.com/{index}", "", "source", datetime(2026, 1, index, tzinfo=timezone.utc))
            for index in range(1, 7)
        ]
        items.append(items[-1])
        selected = select_top_news(items)
        self.assertEqual(len(selected), 5)
        self.assertEqual(selected[0].title, "Story 6")
        self.assertNotIn("Story 1", {item.title for item in selected})

    def test_clean_text_removes_markup_and_collapses_space(self):
        self.assertEqual(clean_text("<p>Hello&nbsp; <b>football</b></p>"), "Hello football")

    def test_editor_response_must_contain_five_stories(self):
        items = [
            NewsItem(f"Story {index}", f"https://example.com/{index}", "summary", "source", datetime.now(timezone.utc))
            for index in range(5)
        ]
        response = {
            "title": "Bản tin bóng đá",
            "intro": "Xin chào.",
            "stories": [{"headline": "Tin", "narration": "Lời dẫn."} for _ in range(5)],
            "outro": "Hẹn gặp lại.",
        }
        bulletin = parse_editor_response(json.dumps(response), items)
        self.assertEqual(len(bulletin.stories), 5)
        self.assertEqual(bulletin.stories[0].source_item, items[0])

    def test_video_prompt_requires_vietnamese_audio_and_preserves_sources(self):
        item = NewsItem("Headline", "https://example.com/story", "summary", "Nguồn tin", datetime.now(timezone.utc))
        bulletin = EditedBulletin(
            "Bản tin bóng đá",
            "Chào mừng.",
            [EditedStory(item, "Tiêu đề", "Lời dẫn đã biên tập.") for _ in range(5)],
            "Hẹn gặp lại.",
        )
        prompt = build_video_prompt(bulletin)
        self.assertIn("thuyết minh tiếng Việt", prompt)
        self.assertIn("phụ đề tiếng Việt", prompt)
        self.assertIn("Lời dẫn đã biên tập.", prompt)
        self.assertIn("https://example.com/story", prompt)

    def test_captions_follow_elevenlabs_character_alignment(self):
        alignment = {
            "characters": list("Tin hay."),
            "character_start_times_seconds": [0.0, 0.08, 0.16, 0.24, 0.32, 0.40, 0.48, 0.56],
            "character_end_times_seconds": [0.07, 0.15, 0.23, 0.31, 0.39, 0.47, 0.55, 0.65],
        }
        captions = captions_from_alignment(alignment)
        self.assertEqual(captions, [{"text": "Tin hay.", "start": 0.0, "end": 0.65}])

    def test_scene_duration_rounds_up_to_full_frames(self):
        self.assertEqual(scene_frames(1.01, fps=30), 31)

    def test_json_article_links_requires_exactly_five_unique_http_urls(self):
        links = [f"https://example.com/{index}" for index in range(5)]
        self.assertEqual(validate_article_links(links), links)
        with self.assertRaisesRegex(ValueError, "đúng 5"):
            validate_article_links(links[:4])
        with self.assertRaisesRegex(ValueError, "trùng"):
            validate_article_links([*links[:4], links[0]])
        with self.assertRaisesRegex(ValueError, "không hợp lệ"):
            validate_article_links([*links[:4], "not-a-url"])

    def test_article_extractor_returns_main_text_and_metadata_title(self):
        html = """<!doctype html><html><head><title>Trận đấu kịch tính</title></head>
        <body><header>Menu điều hướng</header><article><h1>Trận đấu kịch tính</h1>
        <p>Đội bóng đã có một trận đấu rất hấp dẫn trong khuôn khổ giải vô địch quốc gia.</p>
        <p>Bàn thắng quyết định được ghi ở những phút cuối sau một pha phối hợp đẹp mắt.</p>
        <p>Huấn luyện viên đánh giá cao tinh thần thi đấu và sự chuẩn bị của toàn đội.</p>
        </article><footer>Đăng ký nhận tin</footer></body></html>"""
        title, content = extract_article_content(html, "Tiêu đề dự phòng")
        self.assertEqual(title, "Trận đấu kịch tính")
        self.assertIn("Bàn thắng quyết định", content)
        self.assertNotIn("Menu điều hướng", content)

    @unittest.skipUnless(
        shutil.which("npm") and shutil.which("ffmpeg") and (REMOTION_ROOT / "node_modules").is_dir(),
        "Requires npm, FFmpeg, and installed Remotion dependencies.",
    )
    def test_remotion_renders_mp4_from_manifest_props_and_aligned_audio(self):
        public_jobs = REMOTION_ROOT / "public" / "jobs"
        public_jobs.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="render-smoke-", dir=public_jobs) as temporary:
            job_dir = Path(temporary)
            job_id = job_dir.name
            audio_dir = job_dir / "audio"
            audio_dir.mkdir()
            audio_path = audio_dir / "voice.mp3"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-f", "lavfi", "-i",
                    "anullsrc=channel_layout=stereo:sample_rate=44100", "-t", "0.5",
                    "-q:a", "9", "-acodec", "libmp3lame", str(audio_path),
                ],
                check=True,
                capture_output=True,
            )
            manifest_path = job_dir / "manifest.json"
            manifest_path.write_text(
                json.dumps(
                    {
                        "job_id": job_id,
                        "duration_in_frames": 15,
                        "scenes": [
                            {
                                "label": "MỞ ĐẦU",
                                "headline": "Bản tin bóng đá",
                                "narration": "Xin chào.",
                                "source": "",
                                "source_url": "",
                                "audio_file": f"jobs/{job_id}/audio/voice.mp3",
                                "duration_seconds": 0.5,
                                "duration_frames": 15,
                                "from_frame": 0,
                                "captions": [{"text": "Xin chào.", "start": 0.0, "end": 0.45}],
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            output_path = job_dir / "smoke.mp4"
            render_remotion(manifest_path, output_path)
            self.assertTrue(output_path.is_file())
            self.assertGreater(output_path.stat().st_size, 1000)


if __name__ == "__main__":
    unittest.main()