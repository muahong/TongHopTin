import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location('build_pages_site', ROOT/'scripts/build_pages_site.py')
site = importlib.util.module_from_spec(spec)
spec.loader.exec_module(site)

INDEX = '''<html><img src="images/aa11.jpg"><a href="https://x.vn/a.html">x</a>
<script>var t = '<img src="' + escapeHtml(m.img) + '">';</script>
<script id="articles-data">{"aa11": {"img": "images/aa11.jpg", "content": "articles/2026-12-19_r_edited/aa11"},
"bb22": {"img": "images/bb22.jpg", "content": "articles/2026-12-19_r_edited/bb22"},
"cc33": {"img": "", "content": "articles/../../secret"}}</script></html>'''


def test_required_files_lists_only_current_edition():
    files = site.required_files(INDEX)
    assert files == sorted(['.nojekyll', 'CNAME', 'index.html',
        'articles/2026-12-19_r_edited/aa11.json', 'articles/2026-12-19_r_edited/aa11.js',
        'articles/2026-12-19_r_edited/bb22.json', 'articles/2026-12-19_r_edited/bb22.js',
        'images/aa11.jpg', 'images/bb22.jpg'])


def test_copy_site_skips_history_and_reports_missing(tmp_path):
    docs = tmp_path/'docs'
    (docs/'articles/2026-12-19_r_edited').mkdir(parents=True)
    (docs/'articles/old').mkdir()
    (docs/'images').mkdir()
    (docs/'index.html').write_text(INDEX, encoding='utf-8')
    (docs/'CNAME').write_text('chuyenhay.com')
    for name in ('aa11.json', 'aa11.js', 'bb22.json', 'bb22.js'):
        (docs/'articles/2026-12-19_r_edited'/name).write_text('{}')
    (docs/'articles/old/zz.json').write_text('{}')
    (docs/'images/aa11.jpg').write_bytes(b'jpg')
    (docs/'images/old.jpg').write_bytes(b'jpg')
    (docs/'tonghoptin_2026-09-05.html').write_text('old snapshot')

    assert site.main(['--docs', str(docs), 'copy', str(tmp_path/'_site')]) == 0
    built = sorted(p.relative_to(tmp_path/'_site').as_posix() for p in (tmp_path/'_site').rglob('*') if p.is_file())
    assert 'images/old.jpg' not in built and 'articles/old/zz.json' not in built
    assert 'tonghoptin_2026-09-05.html' not in built
    assert 'images/aa11.jpg' in built and 'index.html' in built

    (docs/'articles/2026-12-19_r_edited/bb22.json').unlink()
    assert site.main(['--docs', str(docs), 'copy', str(tmp_path/'_site')]) == 1


def test_sparse_patterns_are_anchored():
    assert site.sparse_patterns(['images/a.jpg']) == ['/scripts/build_pages_site.py', '/docs/images/a.jpg']
