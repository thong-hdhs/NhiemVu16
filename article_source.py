from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import urlparse

from football_news_bot import NewsItem


ARTICLE_CHAR_LIMIT = 12000


def validate_article_links(links: list[str]) -> list[str]:
    if len(links) != 5:
        raise ValueError(f"File JSON phải có đúng 5 link bài viết; hiện có {len(links)}.")

    validated: list[str] = []
    seen: set[str] = set()
    for value in links:
        link = str(value).strip()
        parsed = urlparse(link)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError(f"URL bài viết không hợp lệ: {link or '(trống)'}")
        normalized = link.rstrip("/").casefold()
        if normalized in seen:
            raise ValueError(f"Link bị trùng: {link}")
        seen.add(normalized)
        validated.append(link)
    return validated


def extract_article_content(downloaded: str, fallback_title: str = "") -> tuple[str, str]:
    import trafilatura

    content = trafilatura.extract(
        downloaded,
        include_comments=False,
        include_tables=False,
        favor_precision=True,
    )
    if not content:
        raise ValueError("không trích xuất được nội dung bài")
    if len(content) > ARTICLE_CHAR_LIMIT:
        content = content[:ARTICLE_CHAR_LIMIT].rsplit(" ", 1)[0]
    metadata = trafilatura.extract_metadata(downloaded)
    title = (metadata.title if metadata else None) or fallback_title
    return title, content


def fetch_article_links(links: list[str]) -> list[NewsItem]:
    import trafilatura

    articles: list[NewsItem] = []
    failures: list[str] = []
    published = datetime.min.replace(tzinfo=timezone.utc)

    for link in validate_article_links(links):
        source = urlparse(link).netloc.removeprefix("www.")
        try:
            downloaded = trafilatura.fetch_url(link)
            if not downloaded:
                raise ValueError("không tải được trang")
            title, content = extract_article_content(downloaded, link)
            articles.append(NewsItem(title, link, content, source, published))
        except Exception as error:
            failures.append(f"{link}: {error}")

    if failures:
        details = "\n".join(f"- {failure}" for failure in failures)
        raise RuntimeError(f"Không đọc được đủ 5 bài từ file JSON:\n{details}")
    return articles