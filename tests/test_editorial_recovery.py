import json

import pytest

from scripts import build_editorial as builder


def copy(group, sources):
    return {'group': group, 'title': 'Tin', 'brief': 'Tom tat',
            'paragraphs': [{'text': 'Noi dung', 'sources': sources}]}


def test_invalid_cached_category_uses_shard_and_constrained_schema(tmp_path, monkeypatch):
    schemas = []
    def infer(folder, name, schema, *args, **kwargs):
        schemas.append(schema)
        return {'groups': [{'category': 'transportation', 'topic': 'A', 'articles': [0]},
                           {'category': 'invented', 'topic': 'B', 'articles': [1]}]}
    monkeypatch.setattr(builder, 'infer', infer)
    groups = builder.group_batch(tmp_path, 'group', [{'id': 'society'}, {'id': 'economy'}],
                                [{'id': 0}, {'id': 1}], ['A', 'B'], 'economy')
    assert [g['category'] for g in groups] == ['society', 'economy']
    assert schemas[0]['properties']['groups']['items']['properties']['category']['enum'] == ['society', 'economy']


def test_incomplete_cache_is_retained_and_only_failed_batch_is_rewritten(tmp_path, monkeypatch):
    expected = {47: [1], 48: [2]}
    bad = {'stories': [copy(47, [1])]}
    good = {'stories': [copy(47, [1]), copy(48, [2])]}
    builder.dump(tmp_path/'rewrite-010.json', bad)
    builder.dump(tmp_path/'rewrite-011.json', good)
    calls = []
    monkeypatch.setattr(builder, 'BACKENDS', {'codex': True, 'claude': False, 'used': set()})
    def answer(*args):
        calls.append(args[1])
        return good
    monkeypatch.setattr(builder, 'codex_call', answer)
    for name in ('rewrite-010', 'rewrite-011'):
        assert builder.infer(tmp_path, name, builder.COPY_SCHEMA, 'input',
                             check=lambda v: builder.check_copies(v, expected)) == good
    assert calls == ['rewrite-010']
    rejected = list(tmp_path.glob('rewrite-010.invalid-*.json'))
    assert len(rejected) == 1
    assert json.loads(rejected[0].read_text()) == bad


def test_invalid_fresh_answer_gets_one_bounded_retry(tmp_path, monkeypatch):
    expected = {0: [0], 1: [1]}
    responses = iter([{'stories': [copy(0, [0])]},
                      {'stories': [copy(0, [0]), copy(1, [1])]}])
    monkeypatch.setattr(builder, 'BACKENDS', {'codex': True, 'claude': False, 'used': set()})
    monkeypatch.setattr(builder, 'codex_call', lambda *args: next(responses))
    value = builder.infer(tmp_path, 'rewrite-000', builder.COPY_SCHEMA, 'input',
                          check=lambda v: builder.check_copies(v, expected))
    assert len(value['stories']) == 2
    assert len(list(tmp_path.glob('*.invalid-*.json'))) == 1


@pytest.mark.parametrize('stories', [[], [copy(0, [0]), copy(0, [0])],
                                   [copy(0, [0]), copy(2, [1])]])
def test_missing_duplicate_and_foreign_groups_are_rejected(stories):
    with pytest.raises(ValueError, match='Missing/duplicate'):
        builder.check_copies({'stories': stories}, {0: [0], 1: [1]})


def test_copy_repair_requires_all_and_only_its_sources():
    for sources in ([0], [0, 1, 999], []):
        with pytest.raises(ValueError, match='Citation coverage'):
            builder.check_copies({'stories': [copy(0, sources)]}, {0: [0, 1]}, citations=True)


def test_invalid_directory_cache_is_repaired_before_reuse(tmp_path, monkeypatch):
    stories=[{'category':'society'}, {'category':'economy'}]
    good={'day_brief':{'text':'Today', 'stories':[0,1]}, 'category_briefs':[
        {'category':'society', 'text':'Society', 'stories':[0]},
        {'category':'economy', 'text':'Economy', 'stories':[1]}]}
    bad=json.loads(json.dumps(good))
    bad['category_briefs'][0]['stories']=[1]
    builder.dump(tmp_path/'directory-briefs.json',bad)
    monkeypatch.setattr(builder,'BACKENDS',{'codex':True,'claude':False,'used':set()})
    monkeypatch.setattr(builder,'codex_call',lambda *args:good)
    assert builder.infer(tmp_path,'directory-briefs',{},'input',
                         check=lambda v:builder.check_rollup(v,stories))==good
    assert len(list(tmp_path.glob('*.invalid-*.json')))==1


def test_repeated_invalid_answers_stop_after_two_calls(tmp_path, monkeypatch):
    calls=[]
    monkeypatch.setattr(builder,'BACKENDS',{'codex':True,'claude':False,'used':set()})
    def invalid(*args):
        calls.append(True)
        return {'stories':[]}
    monkeypatch.setattr(builder,'codex_call',invalid)
    with pytest.raises(ValueError,match='Missing/duplicate'):
        builder.infer(tmp_path,'rewrite-000',builder.COPY_SCHEMA,'input',
                      check=lambda v:builder.check_copies(v,{0:[0]}))
    assert len(calls)==2
    assert not (tmp_path/'rewrite-000.json').exists()
