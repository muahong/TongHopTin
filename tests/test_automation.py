from datetime import datetime
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from tonghoptin import automation as auto


@pytest.mark.parametrize('hour,trigger,slot', [
    (7,'startup','2026-09-06-am'),(9,'morning','2026-09-06-am'),
    (20,'startup','2026-09-06-am'),(21,'startup','2026-09-06-pm'),
    (21,'evening','2026-09-06-pm'),(22,'morning','2026-09-06-pm'),
    (1,'evening','2026-09-05-pm')])
def test_shared_slots(hour, trigger, slot):
    assert auto.slot_key(datetime(2026,9,6,hour,tzinfo=auto.VN),trigger) == slot


def test_retry_after_push_failure_does_not_recollect_or_rewrite(tmp_path, monkeypatch):
    (tmp_path/'docs').mkdir();(tmp_path/'docs/index.html').write_bytes(b'edition')
    report=tmp_path/'report.json'
    report.write_text(json.dumps({'run_id':'test','articles':[{}],'sources':[],
                                 'start_date':'2026-09-06','end_date':'2026-09-06'}))
    state={'slot':'2026-09-06-am','status':'running'}
    pipeline=auto.Pipeline(tmp_path,tmp_path/'state.json',state)
    calls=[]
    monkeypatch.setattr(pipeline,'command',lambda name,*a,**k: calls.append(name) or 0)
    monkeypatch.setattr(pipeline,'backup',lambda: calls.append('backup'))
    def push(*a):
        calls.append('push');raise RuntimeError('offline')
    monkeypatch.setattr(pipeline,'git_publish',push)
    with pytest.raises(RuntimeError,match='offline'): pipeline.run(resume_report=report)
    assert state['status']=='failed' and not state.get('website_pushed')
    assert calls==['editorial','backup','push']
    monkeypatch.setattr(pipeline,'git_publish',lambda *a: calls.append('push-ok'))
    monkeypatch.setattr(auto.subprocess,'check_output',lambda *a,**k:b'commit')
    monkeypatch.setattr(auto,'published_file',lambda *a:b'edition')
    monkeypatch.setattr(auto,'verify_live',lambda *a,**k: {'verified':True})
    pipeline.run()
    assert calls==['editorial','backup','push','push-ok']
    assert state['status']=='success' and state['live']['verified']
    assert not {'error','failed_step','failed_at','backup_error'} & state.keys()


def test_failed_editorial_preserves_evidence_and_never_pushes_site(tmp_path,monkeypatch):
    report=tmp_path/'report.json';report.write_text(json.dumps({'run_id':'t','articles':[{}],'sources':[],
        'start_date':'2026-09-06','end_date':'2026-09-06'}))
    state={'slot':'2026-09-06-am'};p=auto.Pipeline(tmp_path,tmp_path/'state.json',state)
    def fail(*a,**k): raise RuntimeError('editorial failed')
    backup=[];monkeypatch.setattr(p,'command',fail)
    monkeypatch.setattr(p,'backup',lambda: backup.append(True))
    monkeypatch.setattr(p,'git_publish',lambda *a: pytest.fail('must not publish'))
    with pytest.raises(RuntimeError):p.run(resume_report=report)
    assert backup==[True] and state['status']=='failed'


def test_recovered_backup_clears_the_attempt_it_replaces(tmp_path,monkeypatch):
    """A stale backup_error made the state file claim the crawl history never
    reached the archive on a retry where it actually did."""
    report=tmp_path/'report.json';report.write_text(json.dumps({'run_id':'t','articles':[{}],'sources':[],
        'start_date':'2026-09-06','end_date':'2026-09-06'}))
    state={'slot':'2026-09-06-am','backup_error':'archive-push failed (128)'}
    p=auto.Pipeline(tmp_path,tmp_path/'state.json',state)
    def fail(*a,**k): raise RuntimeError('editorial failed')
    monkeypatch.setattr(p,'command',fail)
    monkeypatch.setattr(p,'backup',lambda: None)
    monkeypatch.setattr(p,'git_publish',lambda *a: pytest.fail('must not publish'))
    with pytest.raises(RuntimeError):p.run(resume_report=report)
    assert 'backup_error' not in state and state['archive_done'] is True
    assert json.loads((tmp_path/'state.json').read_text(encoding='utf-8')).get('backup_error') is None


def test_stale_website_is_failure(tmp_path,monkeypatch):
    class Response:
        def __enter__(self):return self
        def __exit__(self,*a):pass
        def read(self):return b'old edition'
    monkeypatch.setattr(auto,'urlopen',lambda *a,**k:Response())
    with pytest.raises(RuntimeError,match='does not match'):
        auto.verify_live(tmp_path,hashlib.sha256(b'new').hexdigest(),timeout=0)


def test_wrong_day_cannot_complete_current_slot(tmp_path,monkeypatch):
    report=tmp_path/'old.json'
    report.write_text(json.dumps({'articles':[{}],'start_date':'2026-09-05','end_date':'2026-09-05'}))
    pipeline=auto.Pipeline(tmp_path,tmp_path/'state.json',{'slot':'2026-09-06-am'})
    monkeypatch.setattr(pipeline,'backup',lambda:None)
    with pytest.raises(RuntimeError,match='dates do not match'):
        pipeline.run(resume_report=report)
    assert pipeline.state['status']=='failed' and not pipeline.state.get('report')


def test_script_entrypoint_without_pythonpath(tmp_path):
    import os,subprocess,sys
    env=dict(os.environ);env.pop('PYTHONPATH',None)
    script = str(auto.ROOT/'scripts/build_editorial.py')
    result=subprocess.run([sys.executable,'-c',
        f'import runpy; runpy.run_path({script!r}); import tonghoptin.editorial'],
        cwd=tmp_path,env=env,capture_output=True,text=True)
    assert result.returncode==0, result.stderr


def test_failed_model_output_is_not_cached(tmp_path,monkeypatch):
    from scripts import build_editorial as builder
    def fail(command,**kwargs):
        Path(command[command.index('--output-last-message')+1]).write_text('{"groups":[]}')
        return SimpleNamespace(returncode=1,stdout='',stderr='failed')
    monkeypatch.setattr(builder.subprocess,'run',fail)
    monkeypatch.setattr(builder,'codex_executable',lambda:'codex')
    monkeypatch.setitem(builder.BACKENDS,'codex',True)
    with pytest.raises(RuntimeError):builder.infer(tmp_path,'batch',builder.GROUP_SCHEMA,'input')
    assert not (tmp_path/'batch.json').exists()


def test_codex_discovered_without_desktop_path(tmp_path,monkeypatch):
    from scripts import build_editorial as builder
    exe=tmp_path/'OpenAI/Codex/bin/version/codex.exe';exe.parent.mkdir(parents=True);exe.touch()
    monkeypatch.setenv('LOCALAPPDATA',str(tmp_path));monkeypatch.setattr(builder.shutil,'which',lambda _:None)
    assert builder.codex_executable()==str(exe)


def test_pipeline_lock_blocks_another_process_and_releases(tmp_path):
    import subprocess,sys
    script = ('from pathlib import Path; from tonghoptin.archive import collection_lock; '
              f'lock=collection_lock(Path({str(tmp_path)!r})); lock.__enter__()')
    with auto.collection_lock(tmp_path):
        blocked=subprocess.run([sys.executable,'-c',script],cwd=auto.ROOT,capture_output=True)
        assert blocked.returncode != 0
    released=subprocess.run([sys.executable,'-c',script],cwd=auto.ROOT,capture_output=True)
    assert released.returncode == 0, released.stderr


def test_completed_slot_does_not_invoke_pipeline(tmp_path,monkeypatch):
    folder=tmp_path/'output/automation';folder.mkdir(parents=True)
    key=auto.slot_key(datetime.now(auto.VN),'startup')
    (folder/(key+'.json')).write_text(json.dumps({'status':'success'}))
    monkeypatch.setattr(auto,'ROOT',tmp_path)
    monkeypatch.setattr('sys.argv',['automation','--trigger','startup'])
    monkeypatch.setattr(auto.Pipeline,'run',lambda *a:pytest.fail('duplicate execution'))
    assert auto.main()==0


def test_live_index_and_assets_must_match(tmp_path,monkeypatch):
    body=b'{"content": "articles/run/hash"}<img src="images/abcd.jpg">'
    mapping={'https://chuyenhay.com/?verify='+hashlib.sha256(body).hexdigest()[:16]:body}
    for asset in ['articles/run/hash.json','articles/run/hash.js','images/abcd.jpg']:
        path=tmp_path/'docs'/asset;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'asset')
        mapping['https://chuyenhay.com/'+asset]=b'asset'
    class Response:
        def __init__(self,data):self.data=data
        def __enter__(self):return self
        def __exit__(self,*a):pass
        def read(self):return self.data
    monkeypatch.setattr(auto,'urlopen',lambda request,**k:Response(mapping[getattr(request,'full_url',request)]))
    result=auto.verify_live(tmp_path,hashlib.sha256(body).hexdigest(),timeout=0)
    assert len(result['assets_checked'])==3
    mapping['https://chuyenhay.com/articles/run/hash.json']=b'wrong'
    with pytest.raises(RuntimeError,match='asset mismatch'):
        auto.verify_live(tmp_path,hashlib.sha256(body).hexdigest(),timeout=0)


def test_published_bytes_use_git_newlines_not_windows_checkout(tmp_path):
    import subprocess
    def git(*args):
        return subprocess.run(['git',*args],cwd=tmp_path,check=True,capture_output=True)
    git('init')
    (tmp_path/'docs').mkdir()
    (tmp_path/'.gitattributes').write_text('* text=auto\n')
    (tmp_path/'docs/index.html').write_bytes(b'first\r\nsecond\r\n')
    git('add','.')
    git('-c','user.name=Test','-c','user.email=test@example.invalid','commit','-m','fixture')
    assert (tmp_path/'docs/index.html').read_bytes()==b'first\r\nsecond\r\n'
    assert auto.published_file(tmp_path,'HEAD','index.html')==b'first\nsecond\n'


def test_interrupted_state_recovery_preserves_resume_checkpoints(tmp_path):
    state={'status':'running','report':'saved.json','editorial_done':True}
    auto.save(tmp_path/'old.json',state)
    auto.save(tmp_path/'success.json',{'status':'success'})
    auto.save(tmp_path/'editorial-policy.json',{'2026-09-08':'claude'})
    with auto.collection_lock(tmp_path):auto.recover_interrupted_states(tmp_path)
    recovered=json.loads((tmp_path/'old.json').read_text())
    assert recovered['status']=='interrupted'
    assert recovered['report']=='saved.json' and recovered['editorial_done']
    assert json.loads((tmp_path/'success.json').read_text())['status']=='success'


def test_exhausted_codex_is_not_retried_for_later_batches(tmp_path,monkeypatch):
    from scripts import build_editorial as builder
    monkeypatch.setattr(builder,'BACKENDS',{'codex':True,'claude':True,'used':set()})
    calls=[]
    def exhausted(*args):
        calls.append('codex');raise builder.QuotaExhausted('usage limit')
    monkeypatch.setattr(builder,'codex_call',exhausted)
    monkeypatch.setattr(builder,'claude_call',lambda *args: {'groups':[]})
    for name in ('first','second'):
        assert builder.infer(tmp_path,name,builder.GROUP_SCHEMA,'test')=={'groups':[]}
    assert calls==['codex']


def test_claude_date_policy_never_checks_codex(tmp_path,monkeypatch):
    from scripts import build_editorial as builder
    folder=tmp_path/'output/automation';folder.mkdir(parents=True)
    today=datetime.now(auto.VN).date().isoformat()
    auto.save(folder/'editorial-policy.json',{today:'claude'})
    monkeypatch.setattr(builder,'ROOT',tmp_path)
    monkeypatch.setattr(builder,'BACKENDS',{'codex':True,'claude':False,'used':set()})
    monkeypatch.setattr(builder,'codex_signed_in',lambda:pytest.fail('Codex must remain unused'))
    monkeypatch.setattr(builder,'claude_signed_in',lambda:True)
    monkeypatch.setattr('sys.argv',['builder','--backends'])
    assert builder.main()==0
    assert builder.BACKENDS['codex'] is False


def test_command_heartbeat_records_a_slow_child(tmp_path,monkeypatch):
    class Child:
        pid=1234
        calls=0
        def wait(self,timeout=None):
            self.calls+=1
            if self.calls==1:raise auto.subprocess.TimeoutExpired('fixture',timeout)
            return 0
    monkeypatch.setattr(auto.subprocess,'Popen',lambda *a,**k:Child())
    pipeline=auto.Pipeline(tmp_path,tmp_path/'state.json',{})
    snapshots=[]
    original=pipeline.persist
    def persist():
        snapshots.append(dict(pipeline.state));original()
    monkeypatch.setattr(pipeline,'persist',persist)
    assert pipeline.command('slow',['fixture'],timeout=60)==0
    assert any(s.get('child_pid')==1234 and 'heartbeat_at' in s for s in snapshots)
    assert 'child_pid' not in pipeline.state
    assert pipeline.state['steps'][0]['returncode']==0


def test_stale_git_lock_is_cleared_but_fresh_lock_is_kept(tmp_path):
    import os, time
    lock = tmp_path/'.git'/'index.lock'
    lock.parent.mkdir()
    assert auto.clear_stale_git_lock(tmp_path) is False
    lock.touch()
    assert auto.clear_stale_git_lock(tmp_path) is False and lock.exists()
    old = time.time() - 3600
    os.utime(lock, (old, old))
    assert auto.clear_stale_git_lock(tmp_path) is True and not lock.exists()
