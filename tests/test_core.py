"""Unit tests for core logic: dates, dedup, cache, cleaning, rendering."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from tonghoptin.cleaning import ContentCleaner
from tonghoptin.dedup import DedupDB, _normalize_title
from tonghoptin.models import Article, SiteConfig
from tonghoptin.orchestrator import CrawlOrchestrator
from datetime import date
from tonghoptin.scrapers.rss_base import parse_rss_pubdate
from tonghoptin.vietnamese import (
    now_vn,
    parse_vietnamese_date,
    tag_article_topics,
    score_article,
)


@pytest.mark.parametrize('site,extension,container', [
    ('tuoitre','htm','box-category-item'), ('cafebiz','chn','item-news')])
def test_listing_rejects_category_menus_but_keeps_article_ids(site,extension,container):
    from tonghoptin.scrapers import get_scraper_class
    domain=site+'.vn'
    scraper=get_scraper_class(domain)(SiteConfig(site,'https://'+domain,domain=domain),None,date(2026,9,8))
    links=[f'/thoi-su.{extension}', f'/media/the-thao.{extension}',
           f'/ban-tin-20260908070012345.{extension}', f'/tin-cu-123456.{extension}']
    html=''.join(f'<div class="{container}"><h3><a href="{url}">Tiêu đề bản tin hôm nay</a></h3></div>' for url in links)
    stubs=scraper.parse_article_listing(html,'Tin tức')
    assert [s.url for s in stubs]==['https://'+domain+url for url in links[2:]]


def make_article(url="https://example.vn/bai-viet-1.html", title="Tiêu đề bài viết",
                 published=None, **kwargs) -> Article:
    defaults = dict(
        url=url,
        title=title,
        source_site="example.vn",
        source_category="Thời sự",
        published_date=published or now_vn(),
        content_html="<p>Nội dung bài viết dài hơn hai trăm ký tự. " + "x" * 250 + "</p>",
        content_text="Nội dung bài viết dài hơn hai trăm ký tự. " + "x" * 250,
    )
    defaults.update(kwargs)
    return Article(**defaults)


# ---------- Vietnamese date parsing ----------

class TestDateParsing:
    def test_dmy_with_time(self):
        dt = parse_vietnamese_date("Thứ Bảy, 04/04/2026, 10:30 (GMT+7)")
        assert dt == datetime(2026, 4, 4, 10, 30)

    def test_dmy_only(self):
        assert parse_vietnamese_date("04/04/2026") == datetime(2026, 4, 4)

    def test_day_first_not_month_first(self):
        # 05/04 must be April 5th, not May 4th
        assert parse_vietnamese_date("05/04/2026") == datetime(2026, 4, 5)

    def test_iso(self):
        dt = parse_vietnamese_date("2026-04-04T10:30:00")
        assert dt is not None and (dt.year, dt.hour) == (2026, 10)

    def test_relative_hours(self):
        ref = datetime(2026, 4, 4, 12, 0)
        dt = parse_vietnamese_date("3 giờ trước", reference=ref)
        assert dt == datetime(2026, 4, 4, 9, 0)

    def test_garbage_returns_none(self):
        assert parse_vietnamese_date("not a date") is None
        assert parse_vietnamese_date("") is None


class TestRssPubdate:
    def test_standard_rfc2822(self):
        dt = parse_rss_pubdate("Sat, 04 Apr 2026 10:30:00 +0700")
        assert dt == datetime(2026, 4, 4, 10, 30)

    def test_utc_converted_to_vn(self):
        dt = parse_rss_pubdate("Sat, 04 Apr 2026 03:30:00 GMT")
        assert dt == datetime(2026, 4, 4, 10, 30)

    def test_malformed_short_offset(self):
        # "+07" must be +07:00, not 7 minutes
        dt = parse_rss_pubdate("Sat, 04 Apr 2026 10:30:00 +07")
        assert dt == datetime(2026, 4, 4, 10, 30)

    def test_colon_offset(self):
        dt = parse_rss_pubdate("Sat, 04 Apr 2026 10:30:00 +07:00")
        assert dt == datetime(2026, 4, 4, 10, 30)


# ---------- Topic tagging / scoring ----------

class TestTagging:
    def test_economy_tagged(self):
        topics = tag_article_topics("Lãi suất ngân hàng tăng mạnh", "")
        assert "Kinh tế" in topics

    def test_unknown_gets_khac(self):
        assert tag_article_topics("zzz", "yyy") == ["Khác"]

    def test_title_match_scores_double(self):
        assert score_article("Giá xăng dầu tăng", "") > score_article("Tin tức", "xăng tăng giá")


# ---------- Title normalization + dedup DB ----------

class TestNormalizeTitle:
    def test_diacritics_and_case(self):
        assert _normalize_title("Giá VÀNG tăng!") == _normalize_title("gia vang tang")

    def test_punctuation_collapsed(self):
        assert _normalize_title("A - B: C") == "a b c"


class TestDedupDB:
    @pytest.fixture
    def db(self, tmp_path):
        db = DedupDB(tmp_path / "test.db")
        yield db
        db.close()

    def test_first_sight_is_new(self, db):
        a = make_article()
        db.mark_articles([a])
        assert a.is_new is True

    def test_same_url_same_day_still_new(self, db):
        # First seen earlier today (another run) -> still today's news
        a1 = make_article()
        db.mark_articles([a1])
        a2 = make_article()
        db.mark_articles([a2])
        assert a2.is_new is True

    def test_same_title_different_url_is_rehash(self, db):
        a1 = make_article(url="https://a.vn/x.html", title="Cùng một tiêu đề")
        db.mark_articles([a1])
        a2 = make_article(url="https://b.vn/y.html", title="Cùng một tiêu đề")
        db.mark_articles([a2])
        assert a2.is_new is False

    def test_url_seen_yesterday_is_rehash(self, db):
        a1 = make_article()
        db.mark_articles([a1])
        # Backdate first_seen to yesterday
        yesterday = (now_vn() - timedelta(days=1)).isoformat()
        db._conn.execute("UPDATE seen_articles SET first_seen = ?", (yesterday,))
        db._conn.commit()
        a2 = make_article()
        db.mark_articles([a2])
        assert a2.is_new is False

    def test_content_cache_roundtrip(self, db):
        a = make_article(author="Ai Đó", hero_image_url="https://x.vn/i.jpg",
                         hero_image_path="images/abc.jpg")
        db.save_content_cache([a])
        cache = db.load_content_cache()
        assert a.url in cache
        restored = Article.from_cache_dict(cache[a.url])
        assert restored.title == a.title
        assert restored.content_html == a.content_html
        assert restored.author == "Ai Đó"
        assert restored.hero_image_path == "images/abc.jpg"
        assert restored.published_date == a.published_date

    def test_cache_expiry(self, db):
        a = make_article()
        db.save_content_cache([a])
        old = (now_vn() - timedelta(days=10)).isoformat()
        db._conn.execute("UPDATE article_cache SET cached_at = ?", (old,))
        db._conn.commit()
        assert db.load_content_cache(max_age_days=2) == {}
        db.prune()
        rows = db._conn.execute("SELECT COUNT(*) FROM article_cache").fetchone()
        assert rows[0] == 0


# ---------- URL normalization ----------

class TestUrlNormalization:
    def test_scheme_www_query_stripped(self):
        n = CrawlOrchestrator._normalize_url
        assert n("https://www.x.vn/a/?utm_source=zalo") == n("http://x.vn/a")

    def test_distinct_paths_stay_distinct(self):
        n = CrawlOrchestrator._normalize_url
        assert n("https://x.vn/a") != n("https://x.vn/b")


# ---------- Content cleaning ----------

class TestCleaning:
    def test_scripts_and_clutter_removed(self):
        cleaner = ContentCleaner("https://x.vn")
        html = (
            '<div><script>evil()</script><p>Giữ lại nội dung này.</p>'
            '<div class="related-news"><a href="/x">Tin liên quan</a></div></div>'
        )
        cleaned_html, text = cleaner.clean(html)
        assert "evil" not in cleaned_html
        assert "Tin liên quan" not in cleaned_html
        assert "Giữ lại nội dung này." in text

    def test_lazy_images_normalized_and_absolutized(self):
        cleaner = ContentCleaner("https://x.vn")
        html = '<div><p>t</p><img data-src="/img/a.jpg" src="data:image/gif;base64,x"></div>'
        cleaned_html, _ = cleaner.clean(html)
        assert 'src="https://x.vn/img/a.jpg"' in cleaned_html


# ---------- Renderer ----------

class TestRenderer:
    def test_render_digest_outputs(self, tmp_path):
        from tonghoptin.renderer import render_digest, BRAND_NAME

        articles = [
            make_article(url=f"https://example.vn/bai-{i}.html", title=f"Bài viết số {i}",
                         topics=["Kinh tế"], interest_score=5.0, final_score=5.0)
            for i in range(3)
        ]
        out = render_digest(articles, tmp_path, "2026-06-12_0800")

        html = out.read_text(encoding="utf-8")
        assert BRAND_NAME in html
        assert "Bài viết số 0" in html
        # Content must NOT be inlined in the page
        assert '"content_html":' not in html  # bodies remain external; overview carries brief excerpts

        # Per-article content files exist and carry the content
        for a in articles:
            content_dir = tmp_path / "articles" / "2026-06-12_0800"
            f = content_dir / f"{a.url_hash}.json"
            assert f.exists()
            data = json.loads(f.read_text(encoding="utf-8"))
            assert "Nội dung bài viết" in data["content_html"]

            # A JS sidecar makes the same body available to file:// pages,
            # where browser security rules prevent fetch() from reading JSON.
            sidecar = content_dir / f"{a.url_hash}.js"
            assert sidecar.exists()
            script = sidecar.read_text(encoding="utf-8")
            assert "window.__ttsmArticleContent" in script
            assert "Nội dung bài viết" in script

        # Markdown digest exists with brand
        md = (tmp_path / "tonghoptin_2026-06-12_0800.md").read_text(encoding="utf-8")
        assert BRAND_NAME in md
        assert '"content": "articles/2026-06-12_0800/' in html

    def test_duplicate_timestamp_never_overwrites_archive(self, tmp_path):
        from tonghoptin.renderer import render_digest

        articles = [make_article()]
        first = render_digest(articles, tmp_path, "2026-06-12_0800")
        original = first.read_text(encoding="utf-8")
        second = render_digest(articles, tmp_path, "2026-06-12_0800")

        assert first.name == "tonghoptin_2026-06-12_0800.html"
        assert second.name == "tonghoptin_2026-06-12_0800_2.html"
        assert first.read_text(encoding="utf-8") == original
        assert (tmp_path / "articles" / "2026-06-12_0800").is_dir()
        assert (tmp_path / "articles" / "2026-06-12_0800_2").is_dir()

    def test_publish_copies_versioned_article_snapshot(self, tmp_path, monkeypatch):
        from tonghoptin.cli import _publish_to_docs
        from tonghoptin.renderer import render_digest

        monkeypatch.chdir(tmp_path)
        output_dir = tmp_path / "output"
        articles = [make_article()]
        output_file = render_digest(articles, output_dir, "2026-06-12_0800")

        _publish_to_docs(output_file, output_dir, articles)

        article_id = articles[0].url_hash
        assert (tmp_path / "docs" / "index.html").exists()
        assert (
            tmp_path / "docs" / "articles" / "2026-06-12_0800" / f"{article_id}.json"
        ).exists()
        assert (
            tmp_path / "docs" / "articles" / "2026-06-12_0800" / f"{article_id}.js"
        ).exists()

    def test_cleanup_preserves_every_archive_and_asset(self, tmp_path):
        from tonghoptin.cli import _cleanup_output

        (tmp_path / "images").mkdir()
        (tmp_path / "articles" / "1999-01-01_0000").mkdir(parents=True)

        paths = [
            tmp_path / "tonghoptin_1999-01-01_0000.html",
            tmp_path / "tonghoptin_1999-01-01_0000.md",
            tmp_path / "images" / "historical.jpg",
            tmp_path / "articles" / "1999-01-01_0000" / "historical.json",
            tmp_path / "articles" / "1999-01-01_0000" / "historical.js",
        ]
        for path in paths:
            path.write_text("x", encoding="utf-8")

        _cleanup_output(tmp_path)

        assert all(path.exists() for path in paths)


class TestArchiveRepair:
    def test_multiline_markdown_title_is_recovered(self):
        from scripts.repair_archives import parse_markdown_articles

        markdown = """# Digest

---

## [Tiêu đề dòng một
Tiêu đề dòng hai](https://example.vn/bai-viet.html)

**Source**: Ví dụ · Thời sự | **Date**: 08:00 01/01
**Topics**: Xã hội | **Score**: 1 | **Reading**: 1 min

Nội dung cũ vẫn còn đầy đủ.

---
"""

        recovered = parse_markdown_articles(markdown)
        assert recovered == {
            "https://example.vn/bai-viet.html": "<p>Nội dung cũ vẫn còn đầy đủ.</p>"
        }

    def test_git_history_export_filename_is_unique_and_chronological(self):
        from scripts.export_html_history import archive_filename

        filename = archive_filename(
            "1234567890abcdef",
            "2026-04-04T22:05:28+07:00",
        )
        assert filename == "tonghoptin_2026-04-04_220528_git-1234567890.html"


# ---------- Content quality guards ----------

class TestGenericUrlHeuristic:
    def _scraper(self):
        from tonghoptin.scrapers.generic import GenericScraper
        from tonghoptin.models import SiteConfig
        cfg = SiteConfig(name="x", base_url="https://x.vn", domain="x.vn")
        return GenericScraper.__new__(GenericScraper), cfg

    def test_category_pages_rejected(self):
        from tonghoptin.scrapers.generic import GenericScraper
        g = GenericScraper.__new__(GenericScraper)
        # Real section pages that previously published footer-only "articles"
        assert not g._looks_like_article_url("/doanh-nhan-doanh-nghiep/")
        assert not g._looks_like_article_url("/doanh-nhan-doanh-nghiep/guong-mat-khoi-nghiep/")
        assert not g._looks_like_article_url("/chinh-phu-voi-doanh-nghiep")

    def test_real_articles_accepted(self):
        from tonghoptin.scrapers.generic import GenericScraper
        g = GenericScraper.__new__(GenericScraper)
        assert g._looks_like_article_url("/cac-ngan-hang-trung-uong-chau-a-doi-mat-ap-luc-giam-lai-suat/")
        assert g._looks_like_article_url("/u19-viet-nam-bi-loai-sau-khi-campuchia-hoa-australia-56109.html")
        assert g._looks_like_article_url("/2026/06/12/bai-viet-nao-do/")


class TestBoilerplateDrop:
    def test_repeated_content_dropped(self):
        footer = "Kinh tế Sài Gòn giữ bản quyền nội dung. " * 10
        arts = [
            make_article(url=f"https://x.vn/cat-{i}/", content_text=footer)
            for i in range(3)
        ] + [make_article(url="https://x.vn/bai-that.html",
                          content_text="Nội dung thật. " * 30)]
        kept = CrawlOrchestrator._drop_repeated_content(arts)
        assert len(kept) == 1
        assert kept[0].url == "https://x.vn/bai-that.html"

    def test_two_repeats_kept(self):
        # Two identical = could be a republished URL pair, not boilerplate
        text = "Nội dung trùng nhau dài. " * 20
        arts = [make_article(url=f"https://x.vn/a-{i}.html", content_text=text)
                for i in range(2)]
        assert len(CrawlOrchestrator._drop_repeated_content(arts)) == 2


class TestDanTriRedesign:
    def test_redesign_body_extracted(self):
        from tonghoptin.scrapers.dantri import DanTriScraper
        from bs4 import BeautifulSoup
        html = (
            '<html><body><section><article class="dt-flex dt-flex-col">'
            '<h1 class="dt-font-inter">Tiêu đề</h1>'
            '<div class="dt-flex">12/06/2026</div>'
            '<h2 class="dt-font-arial">Đây là sapo của bài viết.</h2>'
            '<div><p>Đoạn một của bài viết dài.</p><p>Đoạn hai dài hơn nữa '
            'với nhiều nội dung thực sự đáng đọc.</p>'
            + "<p>Nội dung thêm.</p>" * 10 +
            '</div></article></section></body></html>'
        )
        body = DanTriScraper._extract_redesign_body(BeautifulSoup(html, "lxml"))
        assert "sapo của bài viết" in body
        assert "Đoạn một" in body


# ---------- Base scraper date window ----------

class TestDateWindow:
    def test_strict_same_day_default(self):
        from tonghoptin.scrapers.generic import GenericScraper
        scraper = GenericScraper(SiteConfig("example", "https://example.vn"), None, date(2026, 6, 12))
        assert scraper.window_start == date(2026, 6, 12)
